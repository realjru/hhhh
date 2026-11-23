import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from events import EventStore
from settings import update_settings
from store import Store
from summarizer import SummaryEngine
from summary_bridge import prepare, submit
from summary_contract import build_context, own_event


class SummaryContractTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = temporary.name
        self.store = Store(self.directory)
        update_settings({"capture": {"history": "all"}}, self.directory)  # These tests follow the replies too.
        self.events = EventStore(store=self.store)
        self.serial = 0
        self.event("UserPromptSubmit", prompt="采用 SQLite，原因是需要事务；采用原生窗口，减少内存。")
        self.task_id = self.store.task_list()["tasks"][0]["id"]

    def event(self, name, harness="codex", session="same", turn="t1", **fields):
        self.serial += 1
        self.events.enqueue(dict(hook_event_name=name, session_id=session, turn_id=turn,
                                 event_id=str(self.serial), cwd="/synthetic", **fields), harness=harness)
        return self.events.process_pending()

    def task(self):
        return self.store.task_get(self.task_id)["task"]

    def request(self):
        return prepare("codex", "same", "t1", self.directory)

    @staticmethod
    def output(**extra):
        result = dict(schema_version=2, title="任务便签", title_reason="对象保持不变", summary="跨窗口任务便签",
                      status="设计已确定，等待实施", decisions=[], work_items=[], nodes=[], merges=[])
        result.update(extra)
        return result

    @staticmethod
    def ref(request, text, kind=None):
        for unit in request["context"]["evidence"]:
            if text in unit["text"] and (kind is None or unit["kind"] == kind):
                return {"id": unit["id"], "quote": text}
        raise AssertionError("Missing fixture evidence: " + text)

    def test_current_harness_prepare_exact_evidence_multi_decision_and_idempotent_submit(self):
        self.event("UserPromptSubmit", harness="claude-code", prompt="不能串入的另一项目")
        self.event("PostToolUse", tool_name="shell", tool_input={"command": "run_tests"}, tool_response="14 tests passed")
        self.event("PostToolUse", tool_name="shell", tool_input={"command": "python summary_bridge.py prepare"}, tool_response="do not echo")
        request = self.request()
        text = json.dumps(request["context"], ensure_ascii=False)
        self.assertNotIn("不能串入", text)
        self.assertNotIn("do not echo", text)
        self.assertIn("14 tests passed", text)
        self.assertIn("提交命令", request["prompt"])
        result = self.output(decisions=[
            dict(id="new:database", statement="采用 SQLite", rationale="需要事务", alternatives=[], supersedes=[], evidence=[self.ref(request, "采用 SQLite")]),
            dict(id="new:window", statement="采用原生窗口", rationale="减少内存", alternatives=[], supersedes=[], evidence=[self.ref(request, "采用原生窗口")]),
        ])
        saved = submit(request["token"], result, self.directory)["task"]
        self.assertEqual(len(saved["decisions"]), 2)
        again = submit(request["token"], result, self.directory)["task"]
        self.assertEqual(saved, again)
        different = dict(result, title="另一个标题")
        with self.assertRaisesRegex(ValueError, "已提交不同"):
            submit(request["token"], different, self.directory)

    def test_choice_reversal_preserves_old_reason_and_links_new_choice(self):
        first = self.request()
        result = self.output(decisions=[dict(id="new:db", statement="采用 SQLite", rationale="需要事务", alternatives=[], supersedes=[], evidence=[self.ref(first, "采用 SQLite")])])
        old = submit(first["token"], result, self.directory)["task"]["decisions"][0]
        self.event("UserPromptSubmit", turn="t2", prompt="改为 PostgreSQL，因为部署需要多用户远程访问。")
        second = self.request()
        result = self.output(decisions=[dict(id="new:remote-db", statement="改用 PostgreSQL", rationale="多用户远程访问", alternatives=[], supersedes=[old["id"]], evidence=[self.ref(second, "改为 PostgreSQL")])])
        task = submit(second["token"], result, self.directory)["task"]
        previous = next(d for d in task["decisions"] if d["id"] == old["id"])
        self.assertEqual(previous["rationale"], "需要事务")
        self.assertEqual(previous["status"], "superseded")
        self.assertEqual(len(task["decisions"]), 2)
        self.assertTrue(previous["superseded_by"])

    def test_done_item_requires_new_evidence_and_reason_to_reopen(self):
        self.event("PostToolUse", tool_name="test", tool_response="14 tests passed")
        first = self.request()
        result = self.output(work_items=[dict(id="new:tests", text="验证事务", state="done", reopen_reason="", evidence=[self.ref(first, "14 tests passed")])])
        work = submit(first["token"], result, self.directory)["task"]["work_items"][0]
        second = self.request()
        bad = self.output(work_items=[dict(id=work["id"], text=work["text"], state="todo", reopen_reason="", evidence=[self.ref(second, "14 tests passed")])])
        with self.assertRaisesRegex(ValueError, "重开"):
            submit(second["token"], bad, self.directory)
        self.assertEqual(self.task()["work_items"][0]["state"], "done")
        self.event("UserPromptSubmit", turn="t2", prompt="测试覆盖不完整，请增加并发测试重新验证。")
        third = self.request()
        good = self.output(work_items=[dict(id=work["id"], text=work["text"], state="todo", reopen_reason="用户要求增加并发测试", evidence=[self.ref(third, "请增加并发测试重新验证")])])
        submit(third["token"], good, self.directory)
        self.assertEqual(self.task()["work_items"][0]["state"], "todo")

    def test_unknown_or_nonliteral_evidence_is_atomic_and_manual_fields_stay(self):
        self.store.task_update(self.task_id, summary="人工背景", status="人工状态", notes="个人便签", title="个人任务名")
        first = self.request()
        baseline = self.task()
        bad = self.output(decisions=[dict(id="new:fake", statement="伪造决定", rationale="", alternatives=[], supersedes=[], evidence=[dict(id="source:other-task", quote="不存在")])])
        with self.assertRaises(ValueError):
            submit(first["token"], bad, self.directory)
        self.assertEqual(baseline, self.task())
        good = self.output(summary="AI 背景", status="AI 状态")
        submit(first["token"], good, self.directory)
        task = self.task()
        for field in ("summary", "status", "notes", "title"):
            self.assertEqual(task[field], baseline[field])

    def test_stale_tool_evidence_and_source_evidence_reject_without_partial_change(self):
        first = self.request()
        self.event("PostToolUse", tool_name="test", tool_response="test failed")
        baseline = self.task()
        with self.assertRaisesRegex(ValueError, "已变化"):
            submit(first["token"], self.output(), self.directory)
        self.assertEqual(self.task(), baseline)
        second = self.request()
        self.event("Stop", last_assistant_message="测试失败，尚未修复。")
        with self.assertRaisesRegex(ValueError, "已变化"):
            submit(second["token"], self.output(), self.directory)

    def test_harness_mode_manual_request_never_launches_background_model(self):
        calls = []
        engine = SummaryEngine(self.store, runner=lambda *args: calls.append(args))
        engine.queue(self.task_id, manual=True)
        self.assertEqual(engine.state()[self.task_id]["summary_state"], "awaiting_harness")
        self.assertFalse(engine.run_pending(delay=0))
        self.assertEqual(calls, [])

    def test_session_title_policy_keeps_persisted_title(self):
        update_settings({"ai": {"title_mode": "session"}}, self.directory)
        baseline = self.task()
        request = self.request()
        submit(request["token"], self.output(title="模型建议新标题"), self.directory)
        self.assertEqual(self.task()["title"], baseline["title"])

    def test_important_legacy_history_and_evidence_remain_complete(self):
        self.store.task_record_progress(self.task_id, "old-key", "保留隐私决定", "decision", {"chat_id": "same", "excerpt": "全部数据离线保存，因为客户合同禁止上传。"})
        for index in range(40):
            self.store.task_record_progress(self.task_id, "p%d" % index, "普通进展", "progress", {"chat_id": "same", "excerpt": "进展%d" % index})
        context = build_context(self.task(), self.store)
        self.assertGreater(context["omitted_progress_nodes"], 0)
        self.assertTrue(any("客户合同禁止上传" in e["text"] for e in context["evidence"]))

    def test_cold_catchup_links_same_batch_choices_and_rejects_cycles(self):
        self.event("UserPromptSubmit", turn="t2", prompt="改用 PostgreSQL 支持远程协作。")
        request = self.request()
        old = dict(id="new:old-db", statement="采用 SQLite", rationale="需要事务", alternatives=[], supersedes=[], evidence=[self.ref(request, "采用 SQLite")])
        new = dict(id="new:new-db", statement="改用 PostgreSQL", rationale="支持远程协作", alternatives=[], supersedes=["new:old-db"], evidence=[self.ref(request, "改用 PostgreSQL")])
        invalid = self.output(decisions=[dict(old, supersedes=["new:new-db"]), new])
        with self.assertRaisesRegex(ValueError, "成环|新的证据"):
            submit(request["token"], invalid, self.directory)
        self.assertEqual(self.task()["decisions"], [])
        # Reverse array order verifies links do not rely on insert ordering.
        result = submit(request["token"], self.output(decisions=[new, old]), self.directory)["task"]
        prior = next(d for d in result["decisions"] if d["statement"] == old["statement"])
        later = next(d for d in result["decisions"] if d["statement"] == new["statement"])
        self.assertEqual(prior["superseded_by"], later["id"])
        self.assertEqual(later["supersedes"], [prior["id"]])
        self.assertLess(prior["position"], later["position"])
        self.assertLess(prior["created_at"], later["created_at"])

    def test_bridge_filter_excludes_execution_not_development_evidence(self):
        self.assertTrue(own_event({"tool_input": {"command": "python3 /a/summary_bridge.py prepare --session s"}}))
        self.assertTrue(own_event({"tool_input": {"command": "python3 '/a b/summary_bridge.py' submit --token x"}}))
        self.assertFalse(own_event({"tool_input": {"command": "cat plugins/task-trace/summary_bridge.py"}, "tool_response": "summary_bridge.py prepare"}))
        self.assertFalse(own_event({"tool_input": {"command": "python3 -m unittest tests.test_summary_bridge"}}))
        self.assertFalse(own_event({"TASK_TRACE_INTERNAL": "1", "tool_input": {"command": "run-real-tests"}}))

    def test_node_tool_quote_cannot_be_reused_for_another_round(self):
        self.event("PostToolUse", tool_name="test", tool_response="14 tests passed")
        self.event("UserPromptSubmit", turn="t2", prompt="继续导出任务")
        request = self.request()
        node = request["context"]["nodes"][-1]
        result = self.output(nodes=[dict(node_id=node["node_id"], summary="测试通过", kind="milestone", evidence=[self.ref(request, "14 tests passed")])])
        with self.assertRaisesRegex(ValueError, "同一真实回合"):
            submit(request["token"], result, self.directory)

    def test_prepare_rejects_incomplete_projection_and_empty_evidence(self):
        with self.store._transaction(write=True) as db:
            db.execute("UPDATE capture_events SET processing_state='failed',attempts=99")
        with self.assertRaisesRegex(ValueError, "采集失败"):
            self.request()
        with self.store._transaction(write=True) as db:
            db.execute("UPDATE capture_events SET processing_state='applied'")
            db.execute("DELETE FROM sources")
            db.execute("DELETE FROM nodes")
        with self.assertRaisesRegex(ValueError, "尚无有效证据"):
            self.request()

    def test_corrected_source_does_not_erase_the_old_decision_evidence_snapshot(self):
        self.event("Stop", last_assistant_message="选择并实现 LRU 缓存，因为内存有上限。")
        first = self.request()
        result = self.output(decisions=[dict(id="new:cache", statement="采用 LRU 缓存", rationale="内存有上限", alternatives=[], supersedes=[], evidence=[self.ref(first, "选择并实现 LRU 缓存")])])
        original = submit(first["token"], result, self.directory)["task"]["decisions"][0]
        self.event("Stop", last_assistant_message="检查完成。")
        second = self.request()
        historical = second["context"]["decisions"][0]
        self.assertIn("@", historical["evidence"][0]["id"])
        retained = {key: historical[key] for key in ("id", "statement", "rationale", "alternatives", "supersedes")}
        retained["evidence"] = [{"id": e["id"], "quote": e["quote"]} for e in historical["evidence"]]
        submit(second["token"], self.output(decisions=[retained]), self.directory)
        self.assertEqual(self.task()["decisions"][0], original)

    def test_successful_managed_title_clears_old_suggestion_even_when_title_is_unchanged(self):
        for title in ("旧的自动生成的冗长任务名称", "Task Trace"):
            with self.subTest(previous_title=title):
                with self.store._transaction(write=True) as db:
                    db.execute("UPDATE tasks SET title=?,title_source='ai',suggestion_title='过时的长名称',suggestion_reason='旧建议理由' WHERE id=?", (title, self.task_id))
                request = self.request()
                saved = submit(request["token"], self.output(title="Task Trace"), self.directory)["task"]
                self.assertEqual(saved["title"], "Task Trace")
                self.assertEqual(saved["title_source"], "ai")
                self.assertIsNone(saved["topic_suggestion"])
                with self.store._transaction() as db:
                    self.assertIsNone(db.execute("SELECT suggestion_reason FROM tasks WHERE id=?", (self.task_id,)).fetchone()[0])

    def test_auto_milestone_can_shorten_but_manual_and_pinned_milestones_stay(self):
        node_id = self.task()["nodes"][0]["id"]
        for origin, pinned in (("capture", False), ("ai", False), ("manual", False), ("capture", True), ("ai", True)):
            with self.subTest(origin=origin, pinned=pinned):
                with self.store._transaction(write=True) as db:
                    db.execute("UPDATE nodes SET summary='旧的冗长里程碑说明',kind='milestone',summary_source=?,pinned=? WHERE id=?", (origin, int(pinned), node_id))
                before = self.task()["nodes"][0]
                request = self.request()
                result = self.output(nodes=[dict(node_id=node_id, summary="存储方案确定", kind="progress", evidence=[self.ref(request, "采用 SQLite")])])
                saved = submit(request["token"], result, self.directory)["task"]["nodes"][0]
                if origin == "manual" or pinned:
                    self.assertEqual(saved, before)
                else:
                    self.assertEqual(saved["summary"], "存储方案确定")
                    self.assertEqual(saved["kind"], "milestone")
                    self.assertEqual(saved["summary_source"], "ai")
                    self.assertEqual(saved["sources"], before["sources"])

    def test_concurrent_manual_milestone_edit_is_not_overwritten(self):
        node_id = self.task()["nodes"][0]["id"]
        with self.store._transaction(write=True) as db:
            db.execute("UPDATE nodes SET kind='milestone' WHERE id=?", (node_id,))
        request = self.request()
        with self.store._transaction(write=True) as db:
            db.execute("UPDATE nodes SET summary='我刚刚修改的里程碑',summary_source='manual' WHERE id=?", (node_id,))
        result = self.output(nodes=[dict(node_id=node_id, summary="AI 短摘要", kind="milestone", evidence=[self.ref(request, "采用 SQLite")])])
        saved = submit(request["token"], result, self.directory)["task"]["nodes"][0]
        self.assertEqual(saved["summary"], "我刚刚修改的里程碑")
        self.assertEqual(saved["summary_source"], "manual")


if __name__ == "__main__":
    unittest.main()
