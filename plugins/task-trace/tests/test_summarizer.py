import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))
from settings import update_settings
from store import Store
from summarizer import SummaryEngine, source_fingerprint


@unittest.skip("0.7: Task Trace no longer starts its own model; kept for the legacy apply() path only")
class SummarizerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="task-trace-summary-test-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        update_settings({"ai": {"summary_mode": "background"}}, self.directory)
        self.store = Store(self.directory)
        self.task_id = self.store.task_create(
            "待归纳任务 · 测试", summary="原背景", status="原状态"
        )["task"]["id"]
        self.calls = []
        self.engine = SummaryEngine(self.store, runner=self.runner)

    def current(self):
        return self.store.task_get(self.task_id)["task"]

    def record(self, key, kind="progress", chat_id="chat-test"):
        return self.store.task_record_progress(
            self.task_id, key, "进展 " + key, kind,
            {"chat_id": chat_id, "turn_id": key, "excerpt": "原文 " + key},
        )["task"]

    def output(self, baseline, **changes):
        value = {
            "title": "归纳后的任务主题", "title_reason": "来源明确了目标",
            "summary": "AI 背景与目标", "status": "AI 当前状态",
            "nodes": [], "merges": [],
        }
        value.update(changes)
        return value

    def runner(self, baseline, directory):
        self.assertEqual(Path(directory), self.directory)
        self.calls.append(copy.deepcopy(baseline))
        return self.output(baseline)

    @staticmethod
    def node_output(node, **changes):
        value = {
            "node_id": node["id"], "summary": "经过归纳的节点", "kind": "progress",
            "evidence_source_ids": [node["sources"][0]["id"]],
        }
        value.update(changes)
        return value

    def test_duplicate_queues_have_one_job_and_completed_evidence_is_not_reprocessed(self):
        self.record("one")
        self.assertTrue(self.engine.queue(self.task_id))
        self.engine.queue(self.task_id)
        self.engine.queue(self.task_id)
        self.assertTrue(self.engine.run_pending(delay=0))
        self.assertFalse(self.engine.run_pending(delay=0))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.engine.state()[self.task_id]["summary_state"], "ready")
        self.assertFalse(self.engine.queue(self.task_id))
        with self.store._transaction() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM summary_jobs").fetchone()[0], 1)

    def test_automatic_jobs_wait_when_disabled_but_explicit_manual_job_runs(self):
        self.record("one")
        update_settings({"ai": {"enabled": False}}, self.directory)
        self.engine.queue(self.task_id)
        self.assertFalse(self.engine.run_pending(delay=0))
        self.assertEqual(self.calls, [])
        self.assertTrue(self.engine.queue(self.task_id, manual=True))
        self.assertTrue(self.engine.run_pending(delay=0))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.engine.state()[self.task_id]["summary_state"], "ready")
        self.record("two")
        self.engine.queue(self.task_id)
        self.assertFalse(self.engine.run_pending(delay=0), "manual permission must not leak to future automatic jobs")
        self.assertEqual(len(self.calls), 1)

    def test_user_fields_changed_during_runner_are_not_overwritten(self):
        self.record("one")

        def during_run(baseline, directory):
            self.store.task_update(
                self.task_id, title="我在运行中命名", notes="我的新便签",
                summary="我在运行中修改的背景", status="我在运行中修改的现状",
                tag="人工标签",
            )
            return self.output(baseline)

        self.engine.runner = during_run
        self.engine.queue(self.task_id)
        self.assertTrue(self.engine.run_pending(delay=0))
        task = self.current()
        self.assertEqual(task["title"], "我在运行中命名")
        self.assertEqual(task["title_source"], "user")
        self.assertEqual(task["notes"], "我的新便签")
        self.assertEqual(task["summary"], "我在运行中修改的背景")
        self.assertEqual(task["status"], "我在运行中修改的现状")
        self.assertEqual(task["tag"], "人工标签")
        self.assertIsNone(task["topic_suggestion"], "a stale result must not create a suggestion for a changed title")

    def test_existing_human_title_gets_suggestion_and_notes_are_never_generated(self):
        self.record("one")
        self.store.task_update(self.task_id, title="人工主题", notes="个人便签")
        before = self.current()
        self.assertTrue(self.engine.apply(before, self.output(before)))
        actual = self.current()
        self.assertEqual(actual["title"], "人工主题")
        self.assertEqual(actual["topic_suggestion"]["title"], "归纳后的任务主题")
        self.assertEqual(actual["notes"], "个人便签")

    def test_decisions_milestones_and_nodes_pinned_during_runner_are_protected(self):
        self.record("progress")
        self.record("decision", kind="decision")
        before = self.record("milestone", kind="milestone")
        original_sources = [source for node in before["nodes"] for source in node["sources"]]

        def during_run(baseline, directory):
            self.store.task_pin_node(self.task_id, baseline["nodes"][0]["id"], True)
            return self.output(baseline, nodes=[self.node_output(node) for node in baseline["nodes"]])

        self.engine.runner = during_run
        self.engine.queue(self.task_id)
        self.engine.run_pending(delay=0)
        after = self.current()
        for actual, expected in zip(after["nodes"], before["nodes"]):
            self.assertEqual(actual["summary"], expected["summary"])
            self.assertEqual(actual["kind"], expected["kind"])
        self.assertTrue(after["nodes"][0]["pinned"])
        self.assertEqual([s for n in after["nodes"] for s in n["sources"]], original_sources)

    def test_invalid_nodes_or_evidence_reject_the_entire_application(self):
        self.record("one")
        baseline = self.record("two")
        one, two = baseline["nodes"]
        cases = {
            "unknown_node": [self.node_output(one, node_id="does-not-exist")],
            "duplicate_node": [self.node_output(one), self.node_output(one)],
            "unknown_evidence": [self.node_output(one, evidence_source_ids=["missing-source"])],
            "other_nodes_evidence": [self.node_output(one, evidence_source_ids=[two["sources"][0]["id"]])],
            "empty_evidence": [self.node_output(one, evidence_source_ids=[])],
            "invalid_kind": [self.node_output(one, kind="invented")],
            "empty_node_summary": [self.node_output(one, summary=" ")],
        }
        for label, nodes in cases.items():
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    self.engine.apply(baseline, self.output(baseline, nodes=nodes))
                self.assertEqual(self.current(), baseline, "invalid output must not partially update the task")

    def test_new_sources_discard_stale_output_and_queue_a_fresh_run(self):
        self.record("one")
        invoked = []

        def during_run(baseline, directory):
            invoked.append(copy.deepcopy(baseline))
            if len(invoked) == 1:
                self.record("arrived-during-run")
            return self.output(baseline)

        self.engine.runner = during_run
        self.engine.queue(self.task_id)
        self.engine.run_pending(delay=0)
        current = self.current()
        self.assertEqual(current["summary"], "原背景")
        self.assertEqual(current["status"], "原状态")
        self.assertEqual(current["title"], "待归纳任务 · 测试")
        first_state = self.engine.state()[self.task_id]
        self.assertEqual(first_state["summary_state"], "queued")
        self.assertIsNone(first_state["last_summary_at"], "discarded output is not a successful summary")
        self.assertTrue(self.engine.run_pending(delay=0))
        self.assertEqual(len(invoked), 2)
        self.assertEqual(len(invoked[1]["nodes"]), 2)
        self.assertEqual(self.current()["summary"], "AI 背景与目标")
        self.assertEqual(self.engine.state()[self.task_id]["summary_state"], "ready")

    def test_apply_returns_false_for_changed_sources_without_mutating_new_task(self):
        baseline = self.record("one")
        after_new_source = self.record("two")
        self.assertFalse(self.engine.apply(baseline, self.output(baseline)))
        self.assertEqual(self.current(), after_new_source)

    def test_failed_runner_preserves_data_and_manual_retry_clears_error(self):
        baseline = self.record("one")

        def fail(baseline, directory):
            raise RuntimeError("模拟 Codex 额度暂不可用")

        self.engine.runner = fail
        self.engine.queue(self.task_id)
        self.assertTrue(self.engine.run_pending(delay=0))
        self.assertEqual(self.current(), baseline)
        failure = self.engine.state()[self.task_id]
        self.assertEqual(failure["summary_state"], "error")
        self.assertIn("额度", failure["summary_error"])
        self.assertFalse(self.engine.run_pending(delay=0))
        self.engine.runner = self.runner
        self.engine.queue(self.task_id, manual=True)
        self.assertTrue(self.engine.run_pending(delay=0))
        finished = self.engine.state()[self.task_id]
        self.assertEqual(finished["summary_state"], "ready")
        self.assertIsNone(finished["summary_error"])
        self.assertIsNotNone(finished["last_summary_at"])

    def test_harness_startup_transfers_legacy_unfinished_jobs_without_erasing_errors(self):
        baseline = self.record("one")
        for old_state in ("queued", "running", "error"):
            with self.subTest(old_state=old_state):
                self.engine.queue(self.task_id)
                with self.store._transaction(write=True) as db:
                    db.execute("UPDATE summary_jobs SET state=?,error=?,completed_hash='prior-evidence',lease_until=9999999999,manual=1 WHERE task_id=?",
                               (old_state, "服务已停止；可重新请求归纳。", self.task_id))
                update_settings({"ai": {"summary_mode": "harness"}}, self.directory)
                restarted = SummaryEngine(self.store, runner=self.runner)
                state = restarted.state()[self.task_id]
                self.assertEqual(state["summary_state"], "awaiting_harness")
                self.assertIsNone(state["summary_error"])
                self.assertIsNone(state["last_summary_at"])
                self.assertFalse(restarted.run_pending(delay=0))
                self.assertEqual(self.current(), baseline)
                with self.store._transaction() as db:
                    row = db.execute("SELECT * FROM summary_jobs WHERE task_id=?", (self.task_id,)).fetchone()
                    self.assertEqual(row["state"], "awaiting_harness")
                    self.assertEqual(row["error"], "服务已停止；可重新请求归纳。")
                    self.assertEqual(row["completed_hash"], "prior-evidence")
                    self.assertIsNone(row["lease_until"])
                    self.assertEqual(row["manual"], 0)
                update_settings({"ai": {"summary_mode": "background"}}, self.directory)
        self.assertEqual(self.calls, [])

    def test_harness_mode_switch_hides_old_error_before_worker_tick_and_keeps_ready_jobs(self):
        self.record("one")
        self.engine.queue(self.task_id)
        with self.store._transaction(write=True) as db:
            db.execute("UPDATE summary_jobs SET state='error',error='旧后台错误' WHERE task_id=?", (self.task_id,))
        update_settings({"ai": {"summary_mode": "harness"}}, self.directory)
        self.assertEqual(self.engine.state()[self.task_id]["summary_state"], "awaiting_harness")
        self.assertIsNone(self.engine.state()[self.task_id]["summary_error"])
        self.assertFalse(self.engine.run_pending(delay=0))
        with self.store._transaction(write=True) as db:
            db.execute("UPDATE summary_jobs SET state='ready',last_success_at='previous-success',error=NULL WHERE task_id=?", (self.task_id,))
        restarted = SummaryEngine(self.store)
        self.assertEqual(restarted.state()[self.task_id]["summary_state"], "ready")
        self.assertEqual(restarted.state()[self.task_id]["last_summary_at"], "previous-success")

    def test_shutdown_failure_after_mode_switch_waits_for_harness(self):
        baseline = self.record("one")
        def stopped(baseline, directory):
            update_settings({"ai": {"summary_mode": "harness"}}, directory)
            raise RuntimeError("服务已停止；可重新请求归纳。")
        self.engine.runner = stopped
        self.engine.queue(self.task_id)
        self.assertTrue(self.engine.run_pending(delay=0))
        self.assertEqual(self.current(), baseline)
        self.assertEqual(self.engine.state()[self.task_id]["summary_state"], "awaiting_harness")
        self.assertIsNone(self.engine.state()[self.task_id]["summary_error"])
        with self.store._transaction() as db:
            row = db.execute("SELECT state,error FROM summary_jobs WHERE task_id=?", (self.task_id,)).fetchone()
            self.assertEqual(row["state"], "awaiting_harness")
            self.assertIn("服务已停止", row["error"])

    def test_merge_preserves_source_ids_reads_and_keeps_latest_round_separate(self):
        for key in ("one", "two", "three", "latest"):
            self.record(key)
        baseline = self.current()
        first_source = baseline["nodes"][0]["sources"][0]["id"]
        baseline = self.store.task_mark_read(self.task_id, [first_source])["task"]
        sources = {source["id"]: source for node in baseline["nodes"] for source in node["sources"]}
        latest = copy.deepcopy(baseline["nodes"][-1])
        merges = [
            {"node_ids": [n["id"] for n in baseline["nodes"][:2]], "summary": "前两轮归纳"},
            {"node_ids": [n["id"] for n in baseline["nodes"][2:]], "summary": "不应合并最新轮"},
        ]
        self.engine.runner = lambda task, directory: self.output(task, merges=merges)
        self.engine.queue(self.task_id)
        self.engine.run_pending(delay=0)
        after = self.current()
        self.assertEqual(len(after["nodes"]), 3)
        self.assertEqual(after["nodes"][-1], latest)
        self.assertEqual({s["id"]: s for n in after["nodes"] for s in n["sources"]}, sources)
        self.assertEqual(after["unread_count"], 3)
        self.assertEqual(source_fingerprint(after), source_fingerprint(baseline))
        self.assertEqual(self.engine.state()[self.task_id]["summary_state"], "ready")
        self.assertFalse(self.engine.queue(self.task_id), "rearranging existing evidence must not queue another summary")

    def test_unexpected_merge_failure_rolls_back_field_and_node_updates_together(self):
        for key in ("one", "two", "latest"):
            self.record(key)
        baseline = self.current()
        result = self.output(
            baseline,
            nodes=[self.node_output(baseline["nodes"][0])],
            merges=[{"node_ids": [n["id"] for n in baseline["nodes"][:2]], "summary": "两轮归纳"}],
        )
        with mock.patch.object(self.store, "_merge_progress", side_effect=RuntimeError("simulated merge failure")):
            with self.assertRaisesRegex(RuntimeError, "merge failure"):
                self.engine.apply(baseline, result)
        self.assertEqual(self.current(), baseline, "summary fields and node edits must share the merge transaction")

    def test_fingerprint_ignores_node_order_grouping_read_flags_and_user_text(self):
        self.record("one")
        baseline = self.record("two")
        changed = copy.deepcopy(baseline)
        changed["nodes"].reverse()
        changed["title"] = "人工命名"
        changed["notes"] = "私人便签"
        for node in changed["nodes"]:
            node["summary"] = "新摘要"
            node["sources"][0]["read"] = True
        self.assertEqual(source_fingerprint(changed), source_fingerprint(baseline))
        changed["nodes"][0]["sources"][0]["excerpt"] = "真正变化的证据"
        self.assertNotEqual(source_fingerprint(changed), source_fingerprint(baseline))


if __name__ == "__main__":
    unittest.main()
