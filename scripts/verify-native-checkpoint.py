#!/usr/bin/env python3
"""Opt-in real Codex hook/AI checkpoint smoke test; uses account quota.

Requires already installed and trusted Task Trace hooks. Never alters trust or
host configuration. Model-created files and Task Trace data stay in a temporary
workspace. Logs are kept in .runtime/evidence for inspection.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/task-trace"))
from events import EventStore


def main():
    binary = shutil.which("codex")
    if not binary:
        raise SystemExit("Codex CLI is required")
    work = Path(tempfile.mkdtemp(prefix="task-trace-native-checkpoint-"))
    evidence = ROOT / ".runtime/evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    stem = evidence / ("native-checkpoint-" + work.name.rsplit("-", 1)[-1])
    environment = dict(os.environ, TASK_TRACE_DATA_DIR=str(work / "data"))
    environment.pop("TASK_TRACE_INTERNAL", None)
    environment.pop("CODEX_THREAD_ID", None)
    command = [binary, "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "workspace-write",
               "--enable", "hooks", "--disable", "apps", "--disable", "plugins", "--disable", "multi_agent",
               "-c", 'approval_policy="never"', "-c", 'model_reasoning_effort="low"',
               "-c", 'web_search="disabled"', "-C", str(work), "--json", "-o", str(work / "final.txt"), "-"]
    report = {"directory": str(work), "log": str(stem.with_suffix(".jsonl"))}
    with stem.with_suffix(".jsonl").open("w") as output, stem.with_suffix(".stderr").open("w") as errors:
        process = subprocess.Popen(command, env=environment, stdin=subprocess.PIPE,
                                   stdout=output, stderr=errors, text=True, start_new_session=True)
        print(json.dumps(dict(report, pid=process.pid)), flush=True)
        try:
            process.communicate("在当前目录创建 status.txt，内容为 verified，并读取文件验证。采用纯文本文件，不引入任何依赖。最后简短回复完成情况。", timeout=240)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    inbox = EventStore(work / "data")
    drain = inbox.process_pending(limit=1000)
    tasks = [inbox.store.task_get(row["id"])["task"] for row in inbox.store.task_list()["tasks"]]
    with inbox.store._transaction() as db:
        submitted = db.execute("SELECT count(*) FROM trace_submissions WHERE applied_hash IS NOT NULL").fetchone()[0]
    report.update(exit_code=process.returncode, projection=drain, submissions=submitted, tasks=tasks)
    checks = {
        "agent_completed": process.returncode == 0,
        "requested_file_verified": (work / "status.txt").exists() and (work / "status.txt").read_text().strip() == "verified",
        "native_ai_submitted": submitted > 0,
        "one_real_session": len(tasks) == 1,
        "no_projection_failures": drain["failed"] == 0,
        "short_task_name": len(tasks) == 1 and len(tasks[0]["title"]) <= 48 and not tasks[0]["title"].startswith("待归纳"),
        "completion_preserved": len(tasks) == 1 and any(item["state"] == "done" for item in tasks[0]["work_items"]),
        "summary_survives_stop": len(tasks) == 1 and any(node.get("summary_source") == "ai" for node in tasks[0]["nodes"]),
    }
    report["checks"] = checks
    stem.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps({"report": str(stem.with_suffix(".json")), "checks": checks}, ensure_ascii=False))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
