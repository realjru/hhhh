#!/usr/bin/env python3
"""Runs inside the disposable lab container (see run.sh).

  lab.py install            install Task Trace hooks for every tool, using the app's own installer
  lab.py run <tool> <text>  one headless turn in that tool (only tools with a working model)
  lab.py report             what Task Trace recorded, per tool
  lab.py uninstall          remove the hooks and check each config is back to how it was
  lab.py tty <seconds> <prompt> -- <command…>
                            drive a tool's interactive UI: type the prompt, wait for the turn to end

Task Trace's plugin is mounted read-only at /opt/task-trace; its data lives in /lab/data.
"""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

PLUGIN = Path("/opt/task-trace")
DATA = Path(os.environ.get("TASK_TRACE_DATA_DIR", "/lab/data"))
SNAPSHOTS = Path("/lab/snapshots")
sys.path.insert(0, str(PLUGIN))

TOOLS = ["codex", "gemini-cli", "cursor", "opencode", "qwen-code", "codebuddy",
         "devin", "copilot-cli", "cline", "kiro", "junie", "amp", "kilo"]
BINARIES = {"codex": "codex", "gemini-cli": "gemini", "cursor": "cursor-agent", "opencode": "opencode",
            "qwen-code": "qwen", "codebuddy": "codebuddy",
            "devin": "devin", "copilot-cli": "copilot", "cline": "cline", "kiro": "kiro-cli",
            "junie": "junie", "amp": "amp", "kilo": "kilo"}


def _targets(harness):
    """Every file the installer may write for this tool."""
    import extra_harnesses
    from harness_config import default_config
    spec = extra_harnesses.SPECS.get(harness, {})
    if spec.get("shape") == "scripts":
        return [d / name for d in extra_harnesses.directories(harness) for name in spec["events"]]
    return [Path(default_config(harness))]


def install():
    from harness_config import configure, default_config
    from capabilities import hook_state
    from settings import update_settings
    # Cards for every session (nothing is pinned in a fresh lab), reply language English.
    update_settings({"ai": {"scope": "all", "language": "en"}}, DATA)
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    results = {}
    for harness in TOOLS:
        found = shutil.which(BINARIES[harness]) is not None
        before = {str(p): (p.read_text() if p.is_file() else None) for p in _targets(harness)}
        (SNAPSHOTS / (harness + ".json")).write_text(json.dumps(before))
        try:
            configure(default_config(harness), harness, apply=True,
                      collector=PLUGIN / "collector.py", python="/usr/bin/python3")
            state = hook_state(harness)
            results[harness] = {"binary": found, "state": state}
        except Exception as error:  # Recorded, the lab keeps going.
            results[harness] = {"binary": found, "state": "error", "error": str(error)[:200]}
    print(json.dumps(results, indent=1))


def uninstall():
    from harness_config import unconfigure, default_config
    results = {}
    for harness in TOOLS:
        try:
            unconfigure(default_config(harness), harness, apply=True)
            before = json.loads((SNAPSHOTS / (harness + ".json")).read_text())
            after = {str(p): (p.read_text() if p.is_file() else None) for p in _targets(harness)}
            same = all(_same(before[k], after.get(k)) for k in before)
            results[harness] = "restored" if same else "DIFFERS"
        except Exception as error:
            results[harness] = "error: " + str(error)[:200]
    print(json.dumps(results, indent=1))


def _same(before, after):
    if before == after:
        return True
    try:  # Same JSON content; Trae's required "version" may remain.
        a, b = json.loads(before or "{}"), json.loads(after or "{}")
        b.pop("version", None) if "version" not in a else None
        return a == b
    except ValueError:
        return False


def process():
    from events import EventStore
    store = EventStore(DATA)
    while store.process_pending().get("processed"):
        pass


def report():
    process()
    database = DATA / "task-trace.sqlite3"
    if not database.exists():
        print("{}")
        return
    db = sqlite3.connect(database)
    db.row_factory = sqlite3.Row
    out = {}
    for row in db.execute("""SELECT COALESCE(t.harness, '?') AS harness, e.event_name AS name, COUNT(*) AS n
                             FROM capture_events e LEFT JOIN capture_threads t USING(source_key) GROUP BY 1,2"""):
        out.setdefault(row["harness"], {"events": {}})["events"][row["name"]] = row["n"]
    for thread in db.execute("SELECT harness, task_id, cwd, session_id, origin FROM capture_threads"):
        item = out.setdefault(thread["harness"], {"events": {}})
        task = db.execute("SELECT title, summary, status, next_step FROM tasks WHERE id=?", (thread["task_id"],)).fetchone()
        nodes = db.execute("SELECT summary, summary_source FROM nodes WHERE task_id=? ORDER BY position", (thread["task_id"],)).fetchall()
        checkpoints = db.execute("SELECT outcome, errors_json FROM trace_checkpoints WHERE task_id=?", (thread["task_id"],)).fetchall()
        item.setdefault("sessions", []).append({
            "session": thread["session_id"], "cwd": thread["cwd"], "origin": thread["origin"],
            "title": task["title"], "goal": task["summary"], "status": task["status"], "next": task["next_step"],
            "points": [(n["summary"] or "")[:80] + " [" + n["summary_source"] + "]" for n in nodes],
            "checkpoints": [c["outcome"] + (" " + c["errors_json"] if c["errors_json"] not in (None, "[]") else "") for c in checkpoints],
        })
    errors = [dict(r) for r in db.execute("SELECT event_name, error, substr(raw_json,1,200) AS raw FROM capture_events WHERE error IS NOT NULL LIMIT 20")]
    if errors:
        out["_errors"] = errors
    print(json.dumps(out, indent=1, ensure_ascii=False))


def tty(argv):
    """Interactive UIs fire hooks that one-shot modes skip; type into a real terminal."""
    import pty, select, time
    seconds, prompt = float(argv[0]), argv[1]
    command = argv[argv.index("--") + 1:]
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp(command[0], command)
    output = bytearray()

    def pump(wait):
        end = time.time() + wait
        while time.time() < end:
            ready, _, _ = select.select([fd], [], [], 0.2)
            if ready:
                try:
                    output.extend(os.read(fd, 65536))
                except OSError:
                    return False
        return True

    pump(float(os.environ.get("LAB_TTY_START", "8")))  # Let the UI start (some update themselves first).
    for chunk in (prompt, "\r"):
        os.write(fd, chunk.encode())
        pump(0.5)
    database = DATA / "task-trace.sqlite3"
    start = time.time()

    def stops():
        process()  # No service runs in the lab: move queued hook events into the database first.
        return sqlite3.connect(database).execute(
            "SELECT COUNT(*) FROM capture_events WHERE event_name IN ('Stop','StopFailure')").fetchone()[0] if database.exists() else 0
    before = stops()
    while time.time() - start < seconds and stops() == before:
        if not pump(2):
            break
    pump(3)
    os.kill(pid, 15)
    Path("/lab/tty.log").write_bytes(bytes(output))
    print("turn ended" if stops() > before else "no turn end within %ds" % seconds)


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "report"
    if command == "tty":
        tty(sys.argv[2:])
    else:
        {"install": install, "uninstall": uninstall, "report": report, "process": process}[command]()
