#!/bin/sh
set -eu
TASK_TRACE_REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec python3 - "$TASK_TRACE_REPO" "$@" <<'PY'
import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

root = Path(sys.argv[1]).resolve()
parser = argparse.ArgumentParser(description="只停止此仓库启动并记录的 Task Trace 组件。")
parser.parse_args(sys.argv[2:])
runtime = root / ".runtime"
pidfile = runtime / "companion.pid"
metadata = runtime / "companion-process.json"
entry = root / "plugins/task-trace/companion.py"
if not runtime.exists():
    print("没有此仓库记录的组件进程。")
    raise SystemExit(0)


def identity(pid):
    try:
        command = subprocess.run(["ps", "-p", str(pid), "-o", "args="],
                                 capture_output=True, text=True, timeout=2)
        started = subprocess.run(["ps", "-p", str(pid), "-o", "lstart="],
                                 capture_output=True, text=True, timeout=2)
        return command.stdout.strip(), started.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit("无法核验进程身份；为避免停止其他应用，本次未发送停止信号。")


def clear_record():
    pidfile.unlink(missing_ok=True)
    metadata.unlink(missing_ok=True)


with (runtime / "companion.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        print("没有有效的组件进程记录；未停止任何进程。")
        raise SystemExit(0)
    if pid <= 1:
        raise SystemExit("进程记录无效；未发送停止信号。")
    command, started = identity(pid)
    if not command:
        clear_record()
        print("组件已停止；已清理过期记录。")
        raise SystemExit(0)
    try:
        previous = json.loads(metadata.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    if (str(entry) not in command or previous.get("pid") != pid
            or not previous.get("started") or previous["started"] != started):
        raise SystemExit("PID 对应的进程与组件记录不一致；未停止任何进程。")
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        clear_record()
        print("组件已停止。")
        raise SystemExit(0)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        current, current_started = identity(pid)
        if not current or current_started != started:
            clear_record()
            print("Task Trace 已停止。数据和采集设置已保留。")
            raise SystemExit(0)
        time.sleep(0.2)
    raise SystemExit("组件尚未退出，已保留进程记录。请检查 .runtime/companion.log；本脚本不会强行结束其他进程。")
PY
