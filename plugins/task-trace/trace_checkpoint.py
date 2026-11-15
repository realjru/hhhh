#!/usr/bin/env python3
"""Update this session's Task Trace card. Run by the AI working in the session.

    trace_checkpoint.py --harness claude-code --session <id> <<'JSON'
    {"status": "...", "work": [...], "trace": [...]}
    JSON

Two delivery paths, so a sandboxed or read-only host still works:
1. The harness's PreToolUse hook already saw this command (with its JSON) and
   the Task Trace service applies it. This script waits briefly for that
   outcome and reports it.
2. If no outcome is recorded (no hook, service stopped, or the hook path could not
   apply it), the script processes the queue and then applies it directly.
Both paths are idempotent: the same JSON is applied once.

Prints one short line for the AI. Never calls a model or the network.
"""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["TASK_TRACE_INTERNAL"] = "1"


def _say(message, code=0):
    print(message)
    return code


def _read_outcome(db_path, digest_value, harness, session, since):
    try:
        connection = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True, timeout=1)
    except sqlite3.Error:
        return None
    try:
        row = connection.execute("""SELECT outcome,errors_json,changes_json FROM trace_checkpoints
            WHERE delta_digest=? AND harness=? AND session_id=? AND created_at>=? ORDER BY created_at DESC LIMIT 1""",
                                 (digest_value, harness, session, since)).fetchone()
    except sqlite3.Error:
        return None
    finally:
        connection.close()
    return row


def _in_spool(directory, key):
    from checkpoint import digest
    from events import checkpoint_command
    try:
        paths = sorted((directory / "hook-spool").glob("hook_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:50]
    except OSError:
        return False
    for path in paths:
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found = checkpoint_command(envelope.get("payload") or {})
        if found and found.get("delta") is not None and digest(found["delta"]) == key:
            return True
    return False


def _report(outcome, errors, changes=None):
    if outcome in ("applied", "duplicate"):
        notes = (changes or {}).get("notes") or []
        if notes:
            # Advice only: the update is saved; apply it in the next one.
            return _say("Task Trace updated. Notes for your next update:\n- " + "\n- ".join(notes))
        return _say("Task Trace updated.")
    if outcome == "untracked":
        return _say("This task is not pinned and Task Trace only keeps cards for pinned tasks; skipped. Do not run this command in later turns.")
    if outcome == "disabled":
        return _say("The user turned off Task Trace AI upkeep; skipped. Do not run this command in later turns.")
    return _say("Task Trace rejected this update. Fix the following and run it once more (skip it if it still fails):\n- " + "\n- ".join(errors), 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--harness", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--data-dir")
    parser.add_argument("--wait", type=float, default=4.0, help="Seconds to wait for the hook path.")
    parser.add_argument("--file", help="Read the JSON from this file instead of stdin (then delete it); for shells without heredoc.")
    args = parser.parse_args(argv)
    if args.file:
        path = Path(args.file)
        try:
            with path.open(encoding="utf-8-sig") as handle:
                raw = handle.read(256 * 1024)
        except OSError as error:
            return _say("Task Trace: could not read %s (%s); write the JSON there first." % (path, error.strerror), 1)
        try:
            path.unlink()  # Never applied twice.
        except OSError:
            pass
        args.wait = 0  # No hook sees a file's contents: apply directly.
    else:
        raw = sys.stdin.read(256 * 1024)
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    try:
        delta = json.loads(text[start:end + 1]) if start >= 0 else None
    except ValueError as error:
        return _say("Task Trace: the JSON could not be parsed (%s); fix it and retry once." % error, 1)
    if not isinstance(delta, dict):
        return _say("Task Trace: expected a JSON object.", 1)

    from checkpoint import digest
    from settings import data_directory
    directory = data_directory(args.data_dir)
    db_path = directory / "task-trace.sqlite3"
    key = digest(delta)
    from store import _now
    import datetime
    # Only an outcome recorded for this very submission counts (the hook
    # sees the command moments before this script starts).
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=2)).isoformat(timespec="microseconds")
    deadline = time.monotonic() + max(0.0, args.wait)
    while True:
        row = _read_outcome(db_path, key, args.harness, args.session, since)
        if row is not None:
            return _report(row[0], json.loads(row[1] or "[]"), json.loads(row[2] or "{}"))
        if time.monotonic() >= deadline:
            break
        time.sleep(0.25)

    from settings import read_settings
    if not read_settings(directory)["ai"]["enabled"]:
        return _report("disabled", [])
    # No outcome yet: the service may be stopped, or the hook path could not apply it.
    # Process the queue here; if the update still has no outcome, apply it directly.
    try:
        from events import EventStore
        from settings import read_settings
        from store import Store
        from checkpoint import apply
        store = Store(directory)
        events = EventStore(store=store)
        # Drain everything queued so this session's current round is known.
        drain_deadline = time.monotonic() + 15
        while events.process_pending(limit=2000)["processed"] and time.monotonic() < drain_deadline:
            pass
        row = _read_outcome(db_path, key, args.harness, args.session, since)
        if row is not None:
            return _report(row[0], json.loads(row[1] or "[]"), json.loads(row[2] or "{}"))
        with store._transaction(write=True) as db:
            rows = db.execute("""SELECT t.task_id,c.node_id FROM capture_threads t
                LEFT JOIN capture_turns c ON c.turn_key=t.active_turn_key
                WHERE t.harness=? AND (t.session_id=? OR t.thread_id=?)""", (args.harness, args.session, args.session)).fetchall()
            if len(rows) != 1:
                return _say("Task Trace has not captured this session yet; skipped.")
            title_mode = read_settings(directory)["ai"]["title_mode"]
            result = apply(db, store, rows[0]["task_id"], delta, "direct", args.harness, args.session,
                           None, current_node=rows[0]["node_id"], title_mode=title_mode)
        return _report(result["outcome"], result["errors"], result.get("changes"))
    except (sqlite3.OperationalError, PermissionError, OSError):
        # A sandbox that cannot write the store can still read the spool: the hook captured
        # the command, and the service applies it.
        if _in_spool(directory, key):
            return _say("Task Trace update submitted.")
        return _say("Task Trace: this environment cannot write the local record; skipped.")


if __name__ == "__main__":
    raise SystemExit(main())
