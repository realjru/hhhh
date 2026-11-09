#!/bin/sh
set -eu
TASK_TRACE_REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec python3 - "$TASK_TRACE_REPO" "$@" <<'PY'
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener
import webbrowser

root = Path(sys.argv[1]).resolve()
parser = argparse.ArgumentParser(description="启动 Task Trace 独立组件；默认只显示地址。")
parser.add_argument("--port", type=int, default=62679)
parser.add_argument("--open", action="store_true", help="用系统默认浏览器打开组件")
args = parser.parse_args(sys.argv[2:])
if not 1 <= args.port <= 65535:
    parser.error("端口必须在 1–65535 之间")
if sys.version_info < (3, 9):
    raise SystemExit("需要 Python 3.9 或更新版本。")
entry = root / "plugins/task-trace/companion.py"
if not entry.is_file():
    raise SystemExit("未找到 companion.py；请先完成或更新组件文件。")
os.umask(0o077)
runtime = root / ".runtime"
runtime.mkdir(exist_ok=True)
pidfile = runtime / "companion.pid"
metadata = runtime / "companion-process.json"
logfile = runtime / "companion.log"
directory = Path(os.environ.get("TASK_TRACE_DATA_DIR") or
                 Path.home() / "Library/Application Support/TaskTrace").expanduser().resolve()
url = "http://127.0.0.1:%d" % args.port
opener = build_opener(ProxyHandler({}))


def process_identity(pid):
    try:
        command = subprocess.run(["ps", "-p", str(pid), "-o", "args="],
                                 capture_output=True, text=True, timeout=2)
        started = subprocess.run(["ps", "-p", str(pid), "-o", "lstart="],
                                 capture_output=True, text=True, timeout=2)
        return command.stdout.strip(), started.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "", ""


def health():
    try:
        with opener.open(url + "/api/health", timeout=0.8) as response:
            data = json.loads(response.read(16384))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return None


def ours(data):
    return (isinstance(data, dict) and data.get("service") == "task-trace"
            and data.get("version") == "0.6.0"
            and type(data.get("pid")) is int and data["pid"] > 1)


def save(pid):
    _command, started = process_identity(pid)
    pidfile.write_text(str(pid) + "\n", encoding="utf-8")
    metadata.write_text(json.dumps({"pid": pid, "port": args.port, "url": url,
                                   "entry": str(entry), "started": started,
                                   "data_dir": str(directory), "version": "0.6.0"},
                                  ensure_ascii=False, indent=2), encoding="utf-8")


def show(reused=False):
    print(("Task Trace 已在运行：" if reused else "Task Trace 已启动：") + url)
    print("日志：" + str(logfile))
    print("停止：sh scripts/stop-companion.sh")
    if args.open:
        webbrowser.open(url, new=2)


def remove_own_record(pid):
    try:
        if int(pidfile.read_text().strip()) == pid:
            pidfile.unlink()
            metadata.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


with (runtime / "companion.lock").open("a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    current = health()
    if ours(current):
        command, started = process_identity(current["pid"])
        if str(entry) in command:
            try:
                previous = json.loads(metadata.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = {}
            if (previous.get("pid") == current["pid"]
                    and previous.get("started") == started
                    and previous.get("data_dir") != str(directory)):
                raise SystemExit("已有实例使用另一个数据目录；请先停止它，再用目标 TASK_TRACE_DATA_DIR 启动。")
            save(current["pid"])
        show(reused=True)
        raise SystemExit(0)

    try:
        old_pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        old_pid = None
    if old_pid and old_pid > 1:
        command, _started = process_identity(old_pid)
        if str(entry) in command:
            raise SystemExit("记录中的组件进程仍在运行，但当前端口的健康检查未通过；请检查日志或先运行停止脚本。")
        remove_own_record(old_pid)

    with socket.socket() as probe:
        probe.settimeout(1)
        occupied = probe.connect_ex(("127.0.0.1", args.port)) == 0
    if occupied:
        old_preview = False
        if shutil.which("lsof"):
            result = subprocess.run(["lsof", "-nP", "-iTCP:%d" % args.port,
                                     "-sTCP:LISTEN", "-t"], capture_output=True, text=True, timeout=3)
            old_preview = any("preview.py" in process_identity(pid)[0]
                              for pid in result.stdout.split() if pid.isdigit())
        if old_preview:
            raise SystemExit("端口 %d 被旧 preview.py 占用。请在旧预览终端按 Ctrl-C，或核实并停止其进程后重试；本脚本不会结束旧服务。" % args.port)
        raise SystemExit("端口 %d 已被其他服务或不同版本组件占用；未停止任何进程。请先处理该服务，或使用 --port 指定其他端口。" % args.port)

    environment = dict(os.environ)
    environment["PYTHONUNBUFFERED"] = "1"
    with logfile.open("ab") as log:
        process = subprocess.Popen([sys.executable, "-u", str(entry), "--port", str(args.port),
                                    "--data-dir", str(directory)], cwd=str(root), env=environment,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                   start_new_session=True, close_fds=True)
    save(process.pid)
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        current = health()
        if ours(current) and current["pid"] == process.pid:
            show()
            raise SystemExit(0)
        time.sleep(0.2)
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
    remove_own_record(process.pid)
    raise SystemExit("组件未能通过健康检查。详情见 " + str(logfile))
PY
