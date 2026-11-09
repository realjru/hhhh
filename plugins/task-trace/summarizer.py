"""Durable, bounded background summaries using the user's local Codex login."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time

from settings import read_settings
from store import Store, _now


from summary_contract import (SCHEMA, INSTRUCTION, build_context, validate_records, apply_records)

LEGACY_FIELDS = {"title", "title_reason", "summary", "status", "nodes", "merges"}


def source_fingerprint(task):
    content = sorted((s["id"], s["excerpt"]) for n in task["nodes"] for s in n["sources"])
    return hashlib.sha256(json.dumps(content, ensure_ascii=False).encode()).hexdigest()


def run_codex_summary(task, directory, timeout=150, cancel=None):
    binary = shutil.which("codex")
    if not binary:
        raise RuntimeError("未找到 Codex CLI；请安装并登录，或关闭 AI 归纳。")
    work = Path(directory) / "summary-work"
    work.mkdir(parents=True, exist_ok=True)
    # Same prompt, evidence and contract as in-session prepare/submit.
    payload = build_context(task, Store(directory), settings=read_settings(directory))
    with tempfile.TemporaryDirectory(prefix="request-", dir=str(work)) as temporary:
        schema = Path(temporary) / "schema.json"
        output = Path(temporary) / "result.json"
        schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
        command = [binary, "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
                   "--sandbox", "read-only", "--disable", "hooks", "--disable", "shell_tool",
                   "--disable", "apps", "--disable", "plugins", "--disable", "multi_agent",
                   "-c", 'web_search="disabled"', "-c", "tools.view_image=false",
                   "-c", 'model_reasoning_effort="low"', "--color", "never",
                   "--output-schema", str(schema), "-o", str(output), "-"]
        environment = os.environ.copy()
        environment["TASK_TRACE_INTERNAL"] = "1"
        environment.pop("CODEX_THREAD_ID", None)
        process = subprocess.Popen(command, cwd=str(work), env=environment,
                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        try:
            deadline = time.monotonic() + timeout
            input_text = INSTRUCTION + "\n<task_trace_evidence>\n" + json.dumps(payload, ensure_ascii=False) + "\n</task_trace_evidence>"
            while True:
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("服务已停止；可重新请求归纳。")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("AI 归纳超时；原始记录已保存，可稍后重试。")
                try:
                    process.communicate(input_text, timeout=min(1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    input_text = None
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            if process.stdin is not None:
                process.stdin.close()
        if process.returncode != 0 or not output.exists():
            raise RuntimeError("Codex 归纳失败，请检查 codex login status 或账户额度后重试。")
        return json.loads(output.read_text(encoding="utf-8"))


def run_background_summary(task, directory, cancel=None):
    """Default explicit runner: contract v3 through a local Codex or Claude Code CLI."""
    import background
    store = Store(directory)
    title_mode = read_settings(directory)["ai"].get("title_mode", "ai")
    with store._transaction() as db:
        prompt = background.build_input(db, store, task["id"], title_mode)
        row = db.execute("SELECT harness FROM capture_threads WHERE task_id=?", (task["id"],)).fetchone()
    choice = read_settings(directory)["ai"].get("background_runner", "auto")
    return background.run(prompt, directory, prefer=row["harness"] if row else None, cancel=cancel, choice=choice)


class SummaryEngine:
    def __init__(self, store=None, runner=None):
        self.store = store or Store()
        self.runner = runner or run_background_summary
        with self.store._transaction(write=True) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS summary_jobs (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(id),
                    state TEXT NOT NULL, requested_at REAL NOT NULL,
                    requested_hash TEXT NOT NULL, completed_hash TEXT,
                    error TEXT, lease_until REAL, last_success_at TEXT, manual INTEGER NOT NULL DEFAULT 0
                );
            """)
            if "manual" not in {r["name"] for r in db.execute("PRAGMA table_info(summary_jobs)")}:
                db.execute("ALTER TABLE summary_jobs ADD COLUMN manual INTEGER NOT NULL DEFAULT 0")
            if read_settings(self.store.data_dir)["ai"].get("summary_mode", "harness") == "harness":
                self._await_harness(db)

    # manual: 0 automatic, 1 explicit request, 2 explicit "summarize now" that
    # runs one background Codex job even in harness mode.
    NOW = 2

    @staticmethod
    def _await_harness(db):
        # A mode change transfers unfinished work; it never marks it complete.
        # Keep the old failure text and completed fingerprint for diagnostics.
        db.execute("""UPDATE summary_jobs SET state='awaiting_harness',lease_until=NULL,manual=0
            WHERE state IN ('queued','running','error') AND manual<2""")

    def queue(self, task_id, manual=False, now=False):
        task = self.store.task_get(task_id)["task"]
        fingerprint = source_fingerprint(task)
        harness_mode = read_settings(self.store.data_dir)["ai"].get("summary_mode", "harness") == "harness"
        waiting_state = "awaiting_harness" if harness_mode and not now else "queued"
        with self.store._transaction(write=True) as db:
            old = db.execute("SELECT * FROM summary_jobs WHERE task_id=?", (task_id,)).fetchone()
            if old and not manual and old["completed_hash"] == fingerprint:
                return False
            if old:
                # Running jobs keep their lease; newer evidence is queued after completion.
                state = "running" if old["state"] == "running" else waiting_state
                db.execute("UPDATE summary_jobs SET state=?,requested_at=?,requested_hash=?,error=NULL WHERE task_id=?",
                           (state, time.time(), fingerprint, task_id))
            else:
                db.execute("INSERT INTO summary_jobs(task_id,state,requested_at,requested_hash) VALUES (?,?,?,?)",
                           (task_id, waiting_state, time.time(), fingerprint))
            if manual or now:
                db.execute("UPDATE summary_jobs SET manual=MAX(manual,?) WHERE task_id=?", (self.NOW if now else 1, task_id))
        return True

    def state(self):
        harness_mode = read_settings(self.store.data_dir)["ai"].get("summary_mode", "harness") == "harness"
        with self.store._transaction() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM summary_jobs")]
        result = {}
        for row in rows:
            state = row["state"]
            if harness_mode and state in ("queued", "running", "error") and row["manual"] < self.NOW:
                state = "awaiting_harness"
            result[row["task_id"]] = {"summary_state": state,
                                      "summary_error": row["error"] if state == "error" else None,
                                      "last_summary_at": row["last_success_at"]}
        return result

    def run_pending(self, delay=3):
        # Task Trace never starts a model of its own: cards are kept only by
        # the AI already working in each monitored session, or by the person.
        return False

    def _run_pending_legacy(self, delay=3):
        ai = read_settings(self.store.data_dir)["ai"]
        background = ai.get("summary_mode", "harness") == "background"
        enabled = ai["enabled"] and background
        with self.store._transaction(write=True) as db:
            if background:
                db.execute("UPDATE summary_jobs SET state='queued' WHERE state='awaiting_harness'")
            else:
                self._await_harness(db)
            db.execute("UPDATE summary_jobs SET state='queued',lease_until=NULL WHERE state='running' AND lease_until<?", (time.time(),))
            capture_exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='capture_threads'").fetchone()
            gate = (" AND (manual>=1 OR task_id NOT IN (SELECT task_id FROM capture_threads WHERE runtime_state NOT IN ('awaiting_user','idle')))"
                    if capture_exists else "")
            # Harness mode only runs an explicit "summarize now" request.
            permitted = "(? OR manual>=1)" if background else "(? AND manual=2)"
            row = db.execute("SELECT * FROM summary_jobs WHERE state='queued' AND requested_at<=? AND " + permitted + gate + " ORDER BY requested_at LIMIT 1",
                             (time.time() - delay, enabled if background else True)).fetchone()
            if row is None:
                return False
            task_id = row["task_id"]
            db.execute("UPDATE summary_jobs SET state='running',lease_until=? WHERE task_id=?", (time.time() + 180, task_id))
        baseline = self.store.task_get(task_id)["task"]
        fingerprint = source_fingerprint(baseline)
        try:
            result = self.runner(baseline, self.store.data_dir)
            if isinstance(result, dict) and (result.get("schema_version") == 2 or set(result) == LEGACY_FIELDS):
                applied = self.apply(baseline, result)
            else:
                applied = self.apply_checkpoint(task_id, result)
            latest = source_fingerprint(self.store.task_get(task_id)["task"])
            with self.store._transaction(write=True) as db:
                db.execute("UPDATE summary_jobs SET state=?,completed_hash=?,lease_until=NULL,error=NULL,last_success_at=COALESCE(?,last_success_at),manual=? WHERE task_id=?",
                           ("ready" if applied and latest == fingerprint else "queued", fingerprint if applied else None,
                            _now() if applied else None, 0 if applied else row["manual"], task_id))
        except Exception as error:
            with self.store._transaction(write=True) as db:
                job = db.execute("SELECT requested_hash FROM summary_jobs WHERE task_id=?", (task_id,)).fetchone()
                state = "queued" if job["requested_hash"] != fingerprint else "error"
                if (read_settings(self.store.data_dir)["ai"].get("summary_mode", "harness") == "harness"
                        and row["manual"] < self.NOW):
                    state = "awaiting_harness"
                db.execute("UPDATE summary_jobs SET state=?,lease_until=NULL,error=? WHERE task_id=?",
                           (state, str(error)[:500], task_id))
        return True

    def apply_checkpoint(self, task_id, delta):
        """Background results go through the same validation as session checkpoints."""
        from checkpoint import apply as apply_v3
        title_mode = read_settings(self.store.data_dir)["ai"].get("title_mode", "ai")
        with self.store._transaction(write=True) as db:
            outcome = apply_v3(db, self.store, task_id, delta, "background", title_mode=title_mode)
        if outcome["outcome"] == "rejected":
            raise ValueError("AI 结果未通过校验：" + "；".join(outcome["errors"])[:400])
        return True

    def apply(self, baseline, result, context=None, submission_token=None):
        v2 = isinstance(result, dict) and result.get("schema_version") == 2
        context = context or build_context(baseline, self.store, settings=read_settings(self.store.data_dir))
        records = validate_records(result, context) if v2 else None
        if not isinstance(result, dict) or (not v2 and set(result) != LEGACY_FIELDS):
            raise ValueError("AI 返回结构不完整，未应用结果。")
        for field in ("title", "summary", "status", "title_reason"):
            if not isinstance(result[field], str) or len(result[field]) > 12000:
                raise ValueError("AI 返回文本无效，未应用结果。")
        if not result["title"].strip() or len(result["title"]) > 160:
            raise ValueError("AI 主题无效，未应用结果。")
        if not isinstance(result["nodes"], list) or not isinstance(result["merges"], list):
            raise ValueError("AI 路径格式无效。")
        known = {n["id"]: n for n in baseline["nodes"]}
        seen = set()
        for node in result["nodes"]:
            if not isinstance(node, dict) or node.get("node_id") not in known or node["node_id"] in seen:
                raise ValueError("AI 引用了未知或重复节点。")
            seen.add(node["node_id"])
            if node.get("kind") not in (("progress", "milestone") if v2 else ("progress", "decision", "milestone")) or not isinstance(node.get("summary"), str) or not node["summary"].strip() or len(node["summary"]) > 4000:
                raise ValueError("AI 节点内容无效。")
            evidence = node.get("evidence_source_ids")
            if not v2 and (not isinstance(evidence, list) or not evidence or not all(isinstance(e, str) for e in evidence) or not set(evidence).issubset({s["id"] for s in known[node["node_id"]]["sources"]})):
                raise ValueError("AI 节点缺少有效来源。")
        task_id = baseline["id"]
        with self.store._transaction(write=True) as db:
            if submission_token:
                token = db.execute("SELECT * FROM trace_submissions WHERE token=?", (submission_token,)).fetchone()
                digest = hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                if not token or token["task_id"] != task_id or token["expires_at"] < time.time():
                    raise ValueError("归纳 token 不存在或已过期，请重新 prepare")
                if token["applied_hash"]:
                    if token["applied_hash"] != digest:
                        raise ValueError("此 token 已提交不同结果，请重新 prepare")
                    return True
            current = self.store._full_task(db, task_id)
            if source_fingerprint(current) != source_fingerprint(baseline):
                return False  # New evidence arrived; run_pending queues a fresh summary.
            if submission_token:
                # Tool evidence can change before Stop updates the round source.
                # Ignore this bridge's own calls, but reject an obsolete result.
                latest_context = build_context(current, self.store, settings=read_settings(self.store.data_dir))
                event_units = lambda value: {e["id"]: e["text"] for e in value["evidence"] if e.get("kind") == "event"}
                if event_units(latest_context) != event_units(context):
                    return False
            edits = {}
            for field in ("summary", "status"):
                if field not in current.get("manual_fields", []) and current[field] == baseline[field]:
                    edits[field] = result[field]
            if context.get("title_policy") != "session" and current["title"] == baseline["title"]:
                if current["title_source"] == "ai" and (v2 or current["title"].startswith("待归纳任务")):
                    edits["title"] = result["title"]
                    edits["suggestion_title"] = None
                    edits["suggestion_reason"] = None
                elif result["title"] != current["title"]:
                    edits["suggestion_title"] = result["title"]
                    edits["suggestion_reason"] = result["title_reason"]
            if edits:
                db.execute("UPDATE tasks SET " + ",".join(k + "=?" for k in edits) + " WHERE id=?", list(edits.values()) + [task_id])
            if v2:
                # A concurrent ledger update requires re-preparing, not overwriting.
                if current.get("decisions", []) != baseline.get("decisions", []) or current.get("work_items", []) != baseline.get("work_items", []):
                    raise ValueError("决定或工作状态已更新，请重新 prepare")
                apply_records(db, task_id, records, _now())
            current_nodes = {n["id"]: n for n in current["nodes"]}
            for node in result["nodes"]:
                before = known[node["node_id"]]
                now = current_nodes.get(node["node_id"])
                editable = now and (now["kind"] == "progress" if not v2 else
                                   now["kind"] in ("progress", "milestone") and now.get("summary_source") != "manual")
                if editable and not now["pinned"] and now["summary"] == before["summary"]:
                    kind = "milestone" if now["kind"] == "milestone" else node["kind"]
                    db.execute("UPDATE nodes SET summary=?,kind=?,summary_source='ai' WHERE id=?", (node["summary"], kind, node["node_id"]))
            self.store._touch(db, task_id)
            # The source check, node edits and guarded merges share the same lock.
            latest_node = baseline["nodes"][-1]["id"] if baseline["nodes"] else None
            protected_sources = {e.get("source_id") for decision in current.get("decisions", []) + (records["decisions"] if records else []) for e in decision.get("evidence", [])}
            protected_nodes = {e.get("node_id") for decision in current.get("decisions", []) + (records["decisions"] if records else []) for e in decision.get("evidence", [])}
            for group in result["merges"][:5]:
                if not isinstance(group, dict):
                    continue
                ids = group.get("node_ids")
                if not isinstance(ids, list) or len(ids) < 2 or not all(isinstance(i, str) and i in known for i in ids) or len(set(ids)) != len(ids) or latest_node in ids:
                    continue
                if any(s["id"] in protected_sources for identifier in ids for s in known[identifier]["sources"]):
                    continue
                if set(ids) & protected_nodes:
                    continue
                if not isinstance(group.get("summary"), str) or not group["summary"].strip() or len(group["summary"]) > 4000:
                    continue
                try:
                    self.store._merge_progress(db, task_id, ids, group["summary"])
                except ValueError:
                    pass
            if submission_token:
                db.execute("UPDATE trace_submissions SET applied_hash=?,applied_at=? WHERE token=?", (digest, _now(), submission_token))
                fingerprint = source_fingerprint(current)
                db.execute("""INSERT INTO summary_jobs(task_id,state,requested_at,requested_hash,completed_hash,last_success_at)
                    VALUES (?,'ready',?,?,?,?) ON CONFLICT(task_id) DO UPDATE SET state='ready',completed_hash=excluded.completed_hash,
                    error=NULL,last_success_at=excluded.last_success_at,manual=0""", (task_id, time.time(), fingerprint, fingerprint, _now()))
        return True
