#!/usr/bin/env python3
"""Repeatable real-model evaluation using isolated, synthetic hook evidence.

Mechanical checks intentionally do not assign a semantic score or acceptance.
Read rubric.md and review each persisted checkpoint against its expectations.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
import traceback

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[1]
sys.path.insert(0, str(PLUGIN))

from events import EventStore
from settings import read_settings, update_settings
from store import Store
from summarizer import INSTRUCTION, SCHEMA, SummaryEngine, run_codex_summary


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fixture_cases(path=HERE / "fixtures.json"):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = document["cases"]
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Duplicate case ID")
    for case in cases:
        if not case["id"].replace("_", "").isalnum():
            raise ValueError("Unsafe case ID")
        padding_count = case.get("padding_rounds_before_final", 0)
        if padding_count:
            padding = [{"id": "p%02d" % index,
                        "prompt": "继续检查界面第 %d 组样式，不修改之前的约束。" % index,
                        "assistant": "第 %d 组样式已检查；没有新增决定、功能或隐私范围变化。" % index}
                       for index in range(1, padding_count + 1)]
            case["rounds"][-1:-1] = padding
        if len({r["id"] for r in case["rounds"]}) != len(case["rounds"]):
            raise ValueError("Duplicate round ID")
        if not any(r.get("checkpoint") for r in case["rounds"]):
            raise ValueError("Each case requires a model checkpoint")
        for round_ in case["rounds"]:
            if round_.get("checkpoint") and not round_.get("expectations"):
                raise ValueError("A checkpoint needs independently reviewable expectations")
    return cases


def sources(task):
    return {source["id"]: source for node in task["nodes"] for source in node["sources"]}


def mechanical_checks(before, after):
    checks = []

    def check(name, passed, detail=None):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    old_sources, new_sources = sources(before), sources(after)
    check("all_sources_preserved", set(old_sources) == set(new_sources))
    check("source_contents_and_read_state_preserved", old_sources == new_sources)
    check("unread_count_consistent", after["unread_count"] == sum(not s["read"] for s in new_sources.values()))
    for field in ("notes", "tag", "pinned", "title_source"):
        check("user_field_" + field, before.get(field) == after.get(field))
    if before.get("title_source") == "user":
        check("manual_title_preserved", before["title"] == after["title"])
    after_nodes = {n["id"]: n for n in after["nodes"]}
    for node in before["nodes"]:
        if node["pinned"]:
            check("fixed_node_" + node["id"], after_nodes.get(node["id"]) == node)
    if before["nodes"]:
        latest = before["nodes"][-1]
        persisted = after_nodes.get(latest["id"])
        check("latest_round_separate", persisted is not None and
              {s["id"] for s in persisted["sources"]} == {s["id"] for s in latest["sources"]})
    return checks


def prepare_case(case, directory):
    store = Store(directory)
    events = EventStore(store=store)
    update_settings({"capture": {"enabled": False},
                     "ai": {"title_mode": case["initial"].get("title_mode", "ai")}}, directory)
    base_time = datetime(2026, 10, 24, 8, tzinfo=timezone.utc)
    session = "synthetic-evaluation-" + case["id"]

    def ingest(name, second, round_id=None, **fields):
        event = {"hook_event_name": name, "session_id": session,
                 "thread_id": session, "cwd": str(directory / "synthetic-project"),
                 "event_id": case["id"] + ":" + str(second) + ":" + name,
                 "timestamp": (base_time + timedelta(seconds=second)).isoformat()}
        if round_id:
            event["turn_id"] = round_id
        event.update(fields)
        events.enqueue(event)
        result = events.process_pending()
        if result.get("failed") or result.get("deferred"):
            raise RuntimeError("Synthetic evidence did not project: " + repr(result))
        return result

    ingest("SessionStart", 0, source="startup", session_title=case["initial"].get("session_title"))
    return store, events, ingest


def run_case(case, output, dry_run=False, timeout=150):
    case_output = output / case["id"]
    case_output.mkdir(parents=True, exist_ok=True)
    dump(case_output / "fixture.json", case)
    checkpoints = []
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="task-trace-evaluation-") as temporary:
        directory = Path(temporary)
        store, events, ingest = prepare_case(case, directory)
        engine = SummaryEngine(store=store)
        task_id = None
        for index, round_ in enumerate(case["rounds"], 1):
            round_id = round_["id"]
            ingest("UserPromptSubmit", index * 10, round_id, prompt=round_["prompt"])
            if task_id is None:
                tasks = store.task_list()["tasks"]
                if len(tasks) != 1:
                    raise AssertionError("Fixture must create exactly one isolated task")
                task_id = tasks[0]["id"]
                initial = case["initial"]
                changes = {k: initial[k] for k in ("notes", "tag") if k in initial}
                if initial.get("manual_title"):
                    changes["title"] = initial["title"]
                if changes:
                    store.task_update(task_id, **changes)
                # Initial summary/status represents a previous automatic summary,
                # not a manual edit that the product must subsequently protect.
                for field in ("summary", "status"):
                    if field in initial:
                        with store._transaction(write=True) as db:
                            db.execute("UPDATE tasks SET " + field + "=? WHERE id=?", (initial[field], task_id))
                if initial.get("pinned"):
                    store.task_pin(task_id, True)
            if round_.get("read_before_stop"):
                pending = store.task_get(task_id)["task"]
                store.task_mark_read(task_id, [s["id"] for s in sources(pending).values()
                                              if s["turn_id"] == round_id])
            if round_.get("tool"):
                ingest("PostToolUse", index * 10 + 1, round_id, tool_name="test_fixture_evidence",
                       tool_use_id=case["id"] + "-" + round_id,
                       tool_input={"description": "Recorded synthetic test/diff evidence; no command was run"},
                       tool_response=round_["tool"])
            ingest("Stop", index * 10 + 2, round_id, last_assistant_message=round_["assistant"])
            current = store.task_get(task_id)["task"]
            node = next(n for n in current["nodes"] if any(s["turn_id"] == round_id for s in n["sources"]))
            # Fixture setup can represent a pre-existing manually important record.
            # It does not use model output to invent expected semantic success.
            if round_.get("seed_kind"):
                with store._transaction(write=True) as db:
                    db.execute("UPDATE nodes SET kind=?,summary=? WHERE id=?",
                               (round_["seed_kind"], round_["seed_summary"], node["id"]))
            if round_.get("pin"):
                store.task_pin_node(task_id, node["id"], True)
            if round_.get("mark_read"):
                store.task_mark_read(task_id, [s["id"] for s in node["sources"]])
            if not round_.get("checkpoint"):
                continue
            before = store.task_get(task_id)["task"]
            checkpoint = {"case": case["id"], "round": round_id,
                          "expectations": round_["expectations"], "before": before,
                          "model_completed": False, "applied": False}
            try:
                from summary_contract import build_context
                checkpoint["input_context"] = build_context(before, store, settings=read_settings(directory))
            except ImportError:
                pass  # The v1 baseline predates the shared context module.
            at = time.monotonic()
            if not dry_run:
                try:
                    result = run_codex_summary(before, directory, timeout=timeout)
                    checkpoint["raw_result"] = result
                    checkpoint["model_completed"] = True
                    checkpoint["applied"] = engine.apply(before, result)
                except Exception as error:
                    checkpoint["error"] = str(error)
                    checkpoint["traceback"] = traceback.format_exc()
            after = store.task_get(task_id)["task"]
            checkpoint.update({"after": after, "checks": mechanical_checks(before, after),
                               "duration_seconds": round(time.monotonic() - at, 2)})
            checkpoint["mechanical_ok"] = all(check["passed"] for check in checkpoint["checks"])
            checkpoint["semantic_review"] = "required: not automatically assessed"
            dump(case_output / (round_id + ".json"), checkpoint)
            checkpoints.append({k: checkpoint.get(k) for k in
                                ("round", "model_completed", "applied", "mechanical_ok", "duration_seconds", "error")})
            print(json.dumps({"case": case["id"], **checkpoints[-1]}, ensure_ascii=False), flush=True)
        dump(case_output / "events.json", events.list_events(task_id))
        dump(case_output / "final.json", store.task_get(task_id)["task"])
        dump(case_output / "runtime.json", events.task_runtime())
    return {"case": case["id"], "checkpoints": checkpoints,
            "duration_seconds": round(time.monotonic() - started, 2)}


def metadata(args, selected):
    paths = [PLUGIN / name for name in ("summarizer.py", "summary_contract.py", "store.py", "events.py",
                                       "settings.py", "prompts/trace-summary.md")]
    paths.extend([HERE / "fixtures.json", Path(__file__)])
    return {"started_at": datetime.now(timezone.utc).isoformat(), "dry_run": args.dry_run,
            "runner": "production summarizer.run_codex_summary", "codex": shutil.which("codex"),
            "cases": [c["id"] for c in selected], "timeout_seconds": args.timeout,
            "source_sha256": {str(path.relative_to(PLUGIN)): hashlib.sha256(path.read_bytes()).hexdigest()
                              for path in paths if path.exists()},
            "semantic_acceptance": "not assessed by the runner; independent review required"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", dest="cases")
    parser.add_argument("--out", type=Path, default=Path(".runtime/trace-eval/latest"))
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=150)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    cases = fixture_cases()
    if args.list:
        for case in cases:
            print(case["id"] + "\t" + case["description"])
        return 0
    if args.cases:
        unknown = set(args.cases) - {case["id"] for case in cases}
        if unknown:
            parser.error("Unknown cases: " + ", ".join(sorted(unknown)))
        cases = [case for case in cases if case["id"] in args.cases]
    args.out.mkdir(parents=True, exist_ok=True)
    if (args.out / "metadata.json").exists():
        parser.error("Output directory already contains a run; choose a fresh --out")
    dump(args.out / "metadata.json", metadata(args, cases))
    dump(args.out / "contract.json", {"instruction": INSTRUCTION, "schema": SCHEMA})
    results = []
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 3))) as pool:
        futures = {pool.submit(run_case, case, args.out, args.dry_run, args.timeout): case["id"] for case in cases}
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as error:
                results.append({"case": futures[future], "error": str(error), "traceback": traceback.format_exc()})
            dump(args.out / "index.json", {"results": results, "semantic_acceptance": "requires independent review"})
    failed = any(r.get("error") or any(c.get("error") or not c["mechanical_ok"] or
                 (not args.dry_run and not c["applied"]) for c in r.get("checkpoints", [])) for r in results)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
