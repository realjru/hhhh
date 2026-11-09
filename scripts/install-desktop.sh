#!/bin/sh
set -eu
TASK_TRACE_REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec python3 - "$TASK_TRACE_REPO" "$@" <<'PY'
import argparse
from datetime import datetime
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import uuid

root = Path(sys.argv[1]).resolve()
parser = argparse.ArgumentParser(description="构建并安装 Task Trace 到 ~/Applications；不会启动应用或更改 hooks 信任。")
parser.add_argument("--skip-build", action="store_true", help="安装已经构建并签名的 .runtime/desktop/Task Trace.app")
args = parser.parse_args(sys.argv[2:])
if not args.skip_build:
    subprocess.run(["/bin/sh", str(root / "scripts/build-desktop.sh")], check=True)
source = root / ".runtime/desktop/Task Trace.app"
parent = Path.home() / "Applications"
destination = parent / source.name
bundle_id = "local.tasktrace.desktop"

def check_bundle(path):
    if path.is_symlink() or not path.is_dir():
        raise SystemExit("应用路径不是普通目录：" + str(path))
    try:
        with (path / "Contents/Info.plist").open("rb") as handle:
            metadata = plistlib.load(handle)
    except (OSError, ValueError, plistlib.InvalidFileException):
        raise SystemExit("无法确认应用身份，未覆盖：" + str(path))
    if metadata.get("CFBundleIdentifier") != bundle_id:
        raise SystemExit("该位置不是 Task Trace 应用，未覆盖：" + str(path))

check_bundle(source)
subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(source)], check=True)
parent.mkdir(parents=True, exist_ok=True)
if destination.exists() or destination.is_symlink():
    check_bundle(destination)
    running_path = str(destination / "Contents/MacOS/TaskTraceDesktop")
    processes = subprocess.check_output(["/bin/ps", "-axo", "args="], text=True)
    if any(line.strip() == running_path or line.strip().startswith(running_path + " ")
           for line in processes.splitlines()):
        raise SystemExit("Task Trace 正在运行。请从菜单栏退出应用，再运行安装脚本。")
stage = Path(tempfile.mkdtemp(prefix=".task-trace-install-", dir=str(parent)))
prepared = stage / source.name
backup = None
try:
    shutil.copytree(source, prepared, symlinks=True)
    check_bundle(prepared)
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(prepared)], check=True)
    if destination.exists():
        backups = parent / "Task Trace Backups"
        backups.mkdir(exist_ok=True)
        backup = backups / ("Task Trace-" + datetime.now().strftime("%Y%m%d-%H%M%S")
                            + "-" + uuid.uuid4().hex[:6] + ".app")
        destination.rename(backup)
    try:
        prepared.rename(destination)
    except BaseException:
        if backup is not None:
            backup.rename(destination)
        raise
finally:
    shutil.rmtree(stage, ignore_errors=True)
print("已安装：" + str(destination))
if backup is not None:
    print("上一版本备份：" + str(backup))
print("可从 Finder 打开 Task Trace。安装没有更改 hooks、信任状态或 Codex 后台服务。")
PY
