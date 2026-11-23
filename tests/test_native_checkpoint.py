"""A real local checkpoint arrives before the host emits its final Stop hook.

No model, host client, or user data is used: all evidence is explicit fixtures in
one temporary Store, and submit uses the same strict v2 contract as a native AI.
"""
import copy
import datetime
from pathlib import Path
import sys
import tempfile
import unittest

PLUGIN = Path(__file__).resolve().parents[1] / "plugins/task-trace"
sys.path.insert(0, str(PLUGIN))
from events import EventStore
from store import Store
from summary_bridge import prepare, submit


class NativeCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="native-checkpoint-")
        self.addCleanup(self.temporary.cleanup)
        self.store = Store(self.temporary.name)
        self.events = EventStore(store=self.store)
        __import__('settings').update_settings({"capture": {"history": "all"}}, self.temporary.name)  # These tests follow the replies too.
        self.tick = 0
        self.session = "native-session"
        self.turn = "turn-1"
        self.prompt = "采用本地 SQLite 保存任务记录，因为需要离线访问。请实现并验证。"
        self.final = "已实现本地记录，离线测试通过。来源中保留这段最终回复；它不应覆盖已归纳的短摘要。"

    def emit(self, name, **fields):
        self.tick += 1
        when = datetime.datetime(2026, 10, 24, tzinfo=datetime.timezone.utc) + datetime.timedelta(seconds=self.tick)
        payload = {"hook_event_name": name, "session_id": self.session, "turn_id": self.turn,
                   "cwd": "/tmp/native-checkpoint-project", "timestamp": when.isoformat(), **fields}
        self.events.enqueue(payload, harness="opencode", format="generic")
        outcome = self.events.process_pending()
        self.assertEqual(outcome["failed"], 0, self.events.list_events())
        self.assertEqual(outcome["deferred"], 0)
        return outcome

    def seed_and_submit(self):
        self.emit("UserPromptSubmit", prompt=self.prompt)
        self.emit("PostToolUse", tool_name="shell", tool_input={"command": "fixture-test"},
                  tool_response={"exit_code": 0, "stdout": "SQLite 保存实现完成；离线读写测试通过。"})
        bundle = prepare("opencode", self.session, self.turn, self.temporary.name)
        context = bundle["context"]
        node = context["nodes"][-1]
        source = next(unit for unit in context["evidence"] if unit["kind"] == "source")
        tool = next(unit for unit in context["evidence"] if unit["kind"] == "event")
        result = {
            "schema_version": 2, "title": "离线任务记录", "title_reason": "本轮目标",
            "summary": "用本地 SQLite 保存任务，支持离线访问。", "status": "已实现保存并通过离线读写测试。",
            "decisions": [{"id": "new:local-sqlite", "statement": "采用本地 SQLite 保存任务记录",
                           "rationale": "需要离线访问", "alternatives": [],
                           "evidence": [{"id": source["id"], "quote": "采用本地 SQLite 保存任务记录，因为需要离线访问。"}],
                           "supersedes": []}],
            "work_items": [{"id": "new:offline-storage", "text": "实现并验证离线保存", "state": "done",
                            "evidence": [{"id": tool["id"], "quote": "SQLite 保存实现完成；离线读写测试通过。"}],
                            "reopen_reason": ""}],
            "nodes": [{"node_id": node["node_id"], "summary": "离线保存已验证", "kind": "progress",
                       "evidence": [{"id": tool["id"], "quote": "SQLite 保存实现完成；离线读写测试通过。"}]}],
            "merges": [],
        }
        outcome = submit(bundle["token"], result, self.temporary.name)
        self.assertTrue(outcome["ok"])
        return outcome["task_id"], outcome["task"]

    def test_final_stop_preserves_checkpoint_and_updates_original_source_as_unread(self):
        task_id, before = self.seed_and_submit()
        node = before["nodes"][0]
        source_id = node["sources"][0]["id"]
        self.assertEqual(node["summary"], "离线保存已验证")
        self.assertEqual(node["summary_source"], "ai")
        decisions = copy.deepcopy(before["decisions"])
        work_items = copy.deepcopy(before["work_items"])
        self.store.task_mark_read(task_id, [source_id])
        self.assertEqual(self.store.task_get(task_id)["task"]["unread_count"], 0)

        self.emit("Stop", last_assistant_message=self.final)
        after = self.store.task_get(task_id)["task"]
        self.assertEqual(len(after["nodes"]), 1)
        after_node = after["nodes"][0]
        self.assertEqual(after_node["id"], node["id"])
        self.assertEqual(after_node["summary"], "离线保存已验证")
        self.assertEqual(after_node["summary_source"], "ai")
        self.assertEqual(after["decisions"], decisions)
        self.assertEqual(after["work_items"], work_items)
        self.assertEqual(after["title"], before["title"])
        self.assertEqual(after["summary"], before["summary"])
        self.assertEqual(after["status"], before["status"])
        source = after_node["sources"][0]
        self.assertEqual(source["id"], source_id)
        self.assertIn(self.prompt, source["excerpt"])
        self.assertIn(self.final, source["excerpt"])
        self.assertFalse(source["read"])
        self.assertEqual(after["unread_count"], 1)
        self.assertEqual(self.events.task_runtime()[task_id]["runtime_state"], "awaiting_user")

    def test_subsequent_raw_turn_updates_its_own_node_without_reverting_the_checkpoint(self):
        task_id, before = self.seed_and_submit()
        first_id = before["nodes"][0]["id"]
        self.emit("Stop", last_assistant_message=self.final)
        self.turn = "turn-2"
        self.emit("UserPromptSubmit", prompt="继续检查导出格式。")
        self.emit("Stop", last_assistant_message="导出格式检查完成。")
        task = self.store.task_get(task_id)["task"]
        self.assertEqual(len(task["nodes"]), 2)
        self.assertEqual(task["nodes"][0]["id"], first_id)
        self.assertEqual(task["nodes"][0]["summary"], "离线保存已验证")
        self.assertEqual(task["nodes"][1]["summary"], "继续检查导出格式。")
        self.assertEqual(task["nodes"][1]["summary_source"], "capture")
        self.assertEqual(task["decisions"], before["decisions"])
        self.assertEqual(task["work_items"], before["work_items"])

    def test_repeated_final_content_keeps_read_receipt_and_checkpoint(self):
        task_id, before = self.seed_and_submit()
        self.emit("Stop", last_assistant_message=self.final)
        source_id = before["nodes"][0]["sources"][0]["id"]
        self.store.task_mark_read(task_id, [source_id])
        self.emit("Stop", last_assistant_message=self.final)
        task = self.store.task_get(task_id)["task"]
        self.assertEqual(task["nodes"][0]["summary"], "离线保存已验证")
        self.assertTrue(task["nodes"][0]["sources"][0]["read"])
        self.assertEqual(task["unread_count"], 0)
        self.assertEqual(task["decisions"], before["decisions"])


if __name__ == "__main__":
    unittest.main()
