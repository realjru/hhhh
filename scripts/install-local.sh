#!/bin/sh
set -eu
TASK_TRACE_REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
TASK_TRACE_REFRESH=0
case "${1-}" in
  "") ;;
  --refresh) TASK_TRACE_REFRESH=1; shift ;;
  -h|--help)
    printf '%s\n' '用法：sh scripts/install-local.sh [--refresh]' '安装兼容插件并合并用户 hooks；--refresh 刷新插件缓存，不改动 hook 信任。'
    exit 0 ;;
  *) printf '%s\n' '未知参数；使用 --help 查看用法。' >&2; exit 2 ;;
esac
if [ "$#" -gt 0 ]; then
  printf '%s\n' '参数过多。' >&2
  exit 2
fi
command -v codex >/dev/null 2>&1 || { printf '%s\n' '未找到 Codex CLI。' >&2; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else "需要 Python 3.9 或更新版本。")'
codex plugin marketplace add "$TASK_TRACE_REPO" --json
if [ "$TASK_TRACE_REFRESH" -eq 1 ]; then
  TASK_TRACE_INSTALLED=$(codex plugin list --marketplace inspiration-local --json)
  if printf '%s' "$TASK_TRACE_INSTALLED" | python3 -c 'import json,sys; data=json.load(sys.stdin); sys.exit(0 if any(p.get("pluginId")=="task-trace@inspiration-local" for p in data.get("installed", [])) else 1)'; then
    codex plugin remove task-trace@inspiration-local
  fi
fi
codex plugin add task-trace@inspiration-local --json
codex plugin list --marketplace inspiration-local --json
python3 - "$TASK_TRACE_REPO" <<'PY'
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
codex_directory = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
codex_directory.mkdir(parents=True, exist_ok=True)
destination = codex_directory / "hooks.json"
old = destination.read_text(encoding="utf-8") if destination.exists() else None
config = json.loads(old) if old is not None else {"hooks": {}}
if not isinstance(config, dict) or not isinstance(config.get("hooks", {}), dict):
    raise SystemExit("现有 hooks.json 格式不支持自动合并，未更改文件。")
hooks = config.setdefault("hooks", {})
template = json.loads((root / "plugins/task-trace/hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
command = shlex.quote(sys.executable) + " " + shlex.quote(str(root / "plugins/task-trace/collector.py"))
marker = "Task Trace: 保存本地事件"
for event, definitions in template.items():
    current = hooks.get(event, [])
    if not isinstance(current, list):
        raise SystemExit("现有 hook 事件配置不是数组，未更改文件：" + event)
    kept = []
    for group in current:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            raise SystemExit("现有 hook 分组格式不支持自动合并，未更改文件。")
        remaining = [handler for handler in group["hooks"]
                     if not (isinstance(handler, dict) and handler.get("type") == "command"
                             and handler.get("statusMessage") == marker)]
        if remaining:
            preserved = dict(group)
            preserved["hooks"] = remaining
            kept.append(preserved)
    kept.append({"hooks": [{"type": "command", "command": command,
                             "timeout": 3, "statusMessage": marker}]})
    hooks[event] = kept
new = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
if old != new:
    if old is not None:
        suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = destination.with_name("hooks.json.task-trace-backup-" + suffix)
        shutil.copy2(destination, backup)
        print("已备份原有 hook 配置：" + str(backup))
    fd, temporary = tempfile.mkstemp(prefix=".task-trace-hooks-", dir=str(codex_directory))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(new)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
print("已注册 %d 个 Task Trace 用户 hook：%s" % (len(template), destination))
print("未写入或修改 hook 信任记录。")
PY
printf '%s\n' \
  'Task Trace 0.2.0 兼容插件和独立组件的用户 hooks 已安装。' \
  '请在 Codex CLI 输入 /hooks，审核并信任 Task Trace 的当前 hook 定义；脚本没有代为授予信任。' \
  '独立组件：sh scripts/start-companion.sh（加 --open 可打开系统浏览器）' \
  '检查采集接入：python3 plugins/task-trace/codex_bridge.py --check-hooks'
