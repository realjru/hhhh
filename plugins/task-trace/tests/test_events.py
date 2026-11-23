import concurrent.futures
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))
from events import EventStore
from settings import update_settings
from store import Store


class EventTests(unittest.TestCase):
    def setUp(self):
        # Fixtures use fixed 2026-10-18 times; liveness here is about ordering, not age.
        stale = mock.patch.object(EventStore, "STALE_SECONDS", 10 ** 9)
        stale.start()
        self.addCleanup(stale.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.events = EventStore(self.directory)
        update_settings({"capture": {"history": "all"}}, self.directory)  # These tests follow the replies too.

    def payload(self, name, minute=0, **overrides):
        payload = {
            "hook_event_name": name, "thread_id": "real-thread-a", "session_id": "session-a",
            "turn_id": "turn-a", "cwd": str(self.directory / "project"),
            "timestamp": "2026-10-18T09:%02d:00Z" % minute,
        }
        payload.update(overrides)
        return payload

    def apply(self, name, minute=0, **overrides):
        self.events.enqueue(self.payload(name, minute, **overrides))
        result = self.events.process_pending()
        self.assertEqual(result["failed"], 0)
        return result

    def only_task(self):
        tasks = self.events.store.task_list()["tasks"]
        self.assertEqual(len(tasks), 1)
        return self.events.store.task_get(tasks[0]["id"])["task"]

    def test_fast_spool_survives_restart_and_preserves_exact_raw_event(self):
        payload = self.payload("UserPromptSubmit", prompt="帮我实现这个工具")
        raw = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        queued = self.events.enqueue(payload, raw_json=raw)
        self.assertFalse((self.directory / "task-trace.sqlite3").exists(), "Collection must not wait on the main database")
        restarted = EventStore(self.directory)
        result = restarted.process_pending()
        self.assertEqual(result["processed"], 1)
        self.assertEqual(restarted.list_events()[0]["raw_json"], raw)
        self.assertEqual(restarted.list_events()[0]["event_id"], queued["event_id"])
        self.assertEqual(restarted.stats()["pending_count"], 0)
        self.assertEqual(list(restarted.spool_dir.glob("hook_*.json")), [])

    def test_prompt_creates_one_node_and_new_stop_content_becomes_unread(self):
        self.apply("SessionStart", turn_id=None, source="startup")
        self.apply("UserPromptSubmit", 1, prompt="分析实现方案")
        initial = self.only_task()
        self.assertEqual(initial["title"], "分析实现方案")
        self.assertEqual(initial["nodes"][0]["summary"], "分析实现方案")
        self.assertEqual(len(initial["nodes"]), 1)
        node, source = initial["nodes"][0], initial["nodes"][0]["sources"][0]
        self.events.store.task_mark_read(initial["id"], [source["id"]])
        self.apply("PreToolUse", 2, tool_name="Bash", tool_use_id="call-1", tool_input={"command": "echo test"})
        result = self.apply("Stop", 3, last_assistant_message="已经检查，建议采用事件队列。")
        final = self.only_task()
        self.assertEqual(result["completed_task_ids"], [final["id"]])
        self.assertEqual(len(final["nodes"]), 1)
        self.assertEqual(final["nodes"][0]["id"], node["id"])
        final_source = final["nodes"][0]["sources"][0]
        self.assertEqual(final_source["id"], source["id"])
        self.assertFalse(final_source["read"])
        self.assertEqual(final["unread_count"], 1)
        self.assertIn("分析实现方案", final_source["excerpt"])
        self.assertIn("已经检查", final_source["excerpt"])
        self.assertEqual(final["nodes"][0]["summary"], "分析实现方案")
        self.assertEqual(len(self.events.list_events(final["id"])), 4)
        self.assertEqual(self.events.task_runtime()[final["id"]]["runtime_state"], "awaiting_user")

    def test_each_user_turn_gets_one_node_and_duplicate_delivery_is_idempotent(self):
        event = self.payload("UserPromptSubmit", 1, prompt="第一轮")
        self.events.enqueue(event)
        self.events.process_pending()
        before = self.only_task()
        self.events.enqueue(event)
        self.events.process_pending()
        self.assertEqual(self.only_task(), before)
        self.apply("UserPromptSubmit", 2, turn_id="turn-b", prompt="第二轮")
        task = self.only_task()
        self.assertEqual(len(task["nodes"]), 2)
        self.assertEqual(task["unread_count"], 2)
        self.assertEqual(self.events.stats()["received_count"], 2)

    def test_same_directory_never_merges_distinct_tasks(self):
        self.apply("UserPromptSubmit", prompt="一", thread_id="thread-one")
        self.apply("UserPromptSubmit", prompt="二", thread_id="thread-two", session_id="session-two")
        self.assertEqual(len(self.events.store.task_list()["tasks"]), 2)

    def test_same_session_forks_use_transcript_identity_and_never_fake_navigation(self):
        for index in (1, 2):
            self.apply("SessionStart", index, thread_id=None, source="fork" if index == 2 else "startup",
                       transcript_path=str(self.directory / ("fork-%d.jsonl" % index)))
            self.apply("UserPromptSubmit", index, thread_id=None, prompt="分支 %d" % index,
                       transcript_path=str(self.directory / ("fork-%d.jsonl" % index)))
        tasks = self.events.store.task_list()["tasks"]
        self.assertEqual(len(tasks), 2)
        for item in tasks:
            task = self.events.store.task_get(item["id"])["task"]
            self.assertEqual(len(task["nodes"]), 1)
            source = task["nodes"][0]["sources"][0]
            self.assertIsNone(source["chat_id"])
            self.assertIsNone(source["url"])
        result = self.apply("Stop", 3, thread_id=None, last_assistant_message="无法区分来源")
        self.assertEqual(result["deferred"], 1)
        self.assertEqual(result["task_ids"], [])

    def test_later_real_thread_id_binds_an_existing_transcript_without_duplicate_task(self):
        transcript = str(self.directory / "source.jsonl")
        self.apply("UserPromptSubmit", 1, thread_id=None, transcript_path=transcript, prompt="已有来源")
        before = self.only_task()
        self.apply("Stop", 2, thread_id="verified-thread", transcript_path=transcript, last_assistant_message="完成")
        after = self.only_task()
        self.assertEqual(after["id"], before["id"])
        self.assertEqual(after["nodes"][0]["sources"][0]["chat_id"], "verified-thread")

    def test_subagents_attach_to_parent_without_changing_main_turn_state(self):
        self.apply("UserPromptSubmit", 1, prompt="主任务")
        self.apply("SubagentStart", 2, agent_id="agent-one", agent_type="reviewer", turn_id="child-turn-one")
        self.apply("SubagentStart", 2, agent_id="agent-two", agent_type="builder", turn_id="child-turn-two")
        result = self.apply("SubagentStop", 3, agent_id="agent-one", turn_id="child-turn-one", last_assistant_message="子任务完成")
        task = self.only_task()
        self.assertEqual(result["completed_task_ids"], [])
        self.assertEqual(len(task["nodes"]), 1)
        runtime = self.events.task_runtime()[task["id"]]
        self.assertEqual(runtime["runtime_state"], "running")
        self.assertEqual(runtime["active_subagents"], 1)
        self.assertEqual(task["status"], "")
        self.assertEqual(len(self.events.list_events(task["id"])), 4)

    def test_subagent_arriving_before_parent_is_durable_and_retried(self):
        first = self.apply("SubagentStart", 2, agent_id="agent-one", turn_id="child-turn")
        self.assertEqual(first["deferred"], 1)
        self.assertEqual(self.events.store.task_list()["tasks"], [])
        self.apply("UserPromptSubmit", 1, prompt="迟到的父任务")
        task = self.only_task()
        self.assertEqual(len(self.events.list_events(task["id"])), 2)
        self.assertEqual(self.events.task_runtime()[task["id"]]["active_subagents"], 1)

    def test_stop_before_prompt_and_late_tool_event_do_not_reopen_a_completed_turn(self):
        self.apply("Stop", 4, last_assistant_message="最终结果")
        before = self.only_task()
        source_id = before["nodes"][0]["sources"][0]["id"]
        self.events.store.task_mark_read(before["id"], [source_id])
        self.apply("UserPromptSubmit", 1, prompt="迟到的请求")
        self.apply("PreToolUse", 2, tool_use_id="late-tool", tool_name="Bash")
        after = self.only_task()
        self.assertEqual(len(after["nodes"]), 1)
        self.assertEqual(after["nodes"][0]["summary"], "迟到的请求")
        self.assertFalse(after["nodes"][0]["sources"][0]["read"])
        self.assertIn("迟到的请求", after["nodes"][0]["sources"][0]["excerpt"])
        self.assertEqual(self.events.task_runtime()[after["id"]]["runtime_state"], "awaiting_user")

    def test_old_turn_stop_does_not_override_a_new_turn_running_state(self):
        self.apply("UserPromptSubmit", 1, prompt="旧轮")
        self.apply("UserPromptSubmit", 4, turn_id="turn-new", prompt="新轮")
        self.apply("Stop", 2, last_assistant_message="旧轮迟到的回复")
        task = self.only_task()
        self.assertEqual(self.events.task_runtime()[task["id"]]["runtime_state"], "running")
        self.assertEqual(len(task["nodes"]), 2)
        self.apply("Interrupt", 5, turn_id="turn-new")
        self.assertEqual(self.events.task_runtime()[task["id"]]["runtime_state"], "interrupted")

    def test_late_tool_evidence_does_not_overwrite_an_already_summarized_node(self):
        self.apply("UserPromptSubmit", 1, prompt="需要归纳")
        self.apply("Stop", 3, last_assistant_message="冗长的原始回复")
        task = self.only_task()
        with self.events.store._transaction(write=True) as connection:
            connection.execute("UPDATE nodes SET summary=? WHERE id=?", ("已经提炼的摘要", task["nodes"][0]["id"]))
        self.apply("PostToolUse", 2, tool_name="Bash", tool_use_id="late-evidence")
        self.assertEqual(self.only_task()["nodes"][0]["summary"], "已经提炼的摘要")

    def test_stop_preserves_pinned_important_and_manually_merged_summaries(self):
        self.apply("UserPromptSubmit", 1, prompt="一")
        first = self.only_task()
        self.events.store.task_pin_node(first["id"], first["nodes"][0]["id"], True)
        self.apply("Stop", 2, last_assistant_message="不应覆盖已保留摘要")
        self.assertEqual(self.only_task()["nodes"][0]["summary"], first["nodes"][0]["summary"])
        self.events.store.task_pin_node(first["id"], first["nodes"][0]["id"], False)
        self.apply("UserPromptSubmit", 3, turn_id="turn-b", prompt="二")
        second = self.only_task()
        merged = self.events.store.task_merge_progress(first["id"], [node["id"] for node in second["nodes"]], "人工合并的两轮摘要")["task"]
        self.apply("Stop", 4, turn_id="turn-b", last_assistant_message="第二轮最终结果")
        final = self.only_task()
        self.assertEqual(final["nodes"][0]["summary"], "人工合并的两轮摘要")
        self.assertEqual(final["nodes"][0]["id"], merged["nodes"][0]["id"])
        self.assertEqual(len(final["nodes"][0]["sources"]), 2)
        self.assertIn("第二轮最终结果", final["nodes"][0]["sources"][1]["excerpt"])

    def test_unknown_or_unidentifiable_events_do_not_create_ghost_tasks(self):
        for payload in (
            {"hook_event_name": "Unexpected", "session_id": "session", "cwd": str(self.directory)},
            {"hook_event_name": "UserPromptSubmit", "prompt": "没有来源", "cwd": str(self.directory)},
            {"hook_event_name": "Stop", "session_id": "session", "cwd": str(self.directory)},
        ):
            self.events.enqueue(payload)
        self.events.process_pending()
        self.assertEqual(self.events.store.task_list()["tasks"], [])
        events = self.events.list_events()
        self.assertEqual(len(events), 3)
        self.assertTrue(all(event["processing_state"] == "ignored" and event["error"] for event in events))

    def test_concurrent_collectors_and_processors_preserve_all_events_once(self):
        prompt = self.payload("UserPromptSubmit", 1, prompt="并发任务")

        def enqueue(index):
            events = EventStore(self.directory)
            events.enqueue(prompt)
            events.enqueue(self.payload("PostToolUse", 2, tool_use_id="tool-%d" % index, tool_name="Bash"))

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(enqueue, range(20)))
        self.assertEqual(len(list(self.events.spool_dir.glob("hook_*.json"))), 21)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: EventStore(self.directory).process_pending(), range(3)))
        self.assertEqual(sum(result["failed"] for result in results), 0)
        task = self.only_task()
        self.assertEqual(len(task["nodes"]), 1)
        self.assertEqual(len(self.events.list_events(task["id"])), 21)
        self.assertEqual(self.events.stats()["pending_count"], 0)

    def test_failed_projection_rolls_back_task_changes_and_can_retry_after_restart(self):
        self.events.enqueue(self.payload("UserPromptSubmit", 1, prompt="原子更新"))
        original = self.events._project

        def fail_after_project(connection, event):
            original(connection, event)
            raise RuntimeError("simulated crash before commit")

        with mock.patch.object(self.events, "_project", side_effect=fail_after_project):
            self.assertEqual(self.events.process_pending()["failed"], 1)
        self.assertEqual(self.events.store.task_list()["tasks"], [])
        restarted = EventStore(self.directory)
        self.assertEqual(restarted.process_pending()["processed"], 1)
        self.assertEqual(len(self.only_task()["nodes"]), 1)

    def test_captured_shell_and_html_text_are_only_evidence(self):
        marker = self.directory / "not-created"
        hostile = "$(touch %s) <script>fetch('/secret')</script>" % marker
        self.apply("UserPromptSubmit", 1, prompt=hostile)
        self.apply("Stop", 2, last_assistant_message=hostile)
        self.assertFalse(marker.exists())
        task = self.only_task()
        self.assertIn(hostile, task["nodes"][0]["sources"][0]["excerpt"])
        self.assertEqual(self.events.list_events()[0]["payload"]["last_assistant_message"], hostile)

    def test_summary_outbox_survives_crash_between_projection_and_job_queue(self):
        self.apply("UserPromptSubmit", 1, prompt="可靠归纳")
        self.apply("SubagentStop", 2, agent_id="reviewer", last_assistant_message="子任务完成")
        self.assertEqual(self.events.pending_summaries(), [])
        stop = self.payload("Stop", 3, last_assistant_message="主回合完成")
        event_id = self.events.enqueue(stop)["event_id"]
        self.events.process_pending()
        task_id = self.only_task()["id"]
        restarted = EventStore(self.directory)
        self.assertEqual(restarted.process_pending()["completed_task_ids"], [])
        self.assertEqual(restarted.pending_summaries(), [{"task_id": task_id, "event_id": event_id}])
        # A second crash after job queueing but before ack leaves a replayable outbox entry.
        self.assertEqual(EventStore(self.directory).pending_summaries(), restarted.pending_summaries())
        self.assertTrue(restarted.acknowledge_summary(event_id))
        self.assertFalse(restarted.acknowledge_summary(event_id))
        self.assertEqual(EventStore(self.directory).pending_summaries(), [])
        self.assertEqual(restarted.list_events()[0]["payload"], stop)

    def test_prompt_without_turn_id_has_stable_source_and_later_binds_real_turn(self):
        prompt = self.payload("UserPromptSubmit", 1, turn_id=None, prompt="旧版载荷没有回合ID")
        self.events.enqueue(prompt)
        self.events.process_pending()
        initial = self.only_task()
        original_source = initial["nodes"][0]["sources"][0]
        self.assertIsNone(original_source["turn_id"])
        self.events.store.task_mark_read(initial["id"], [original_source["id"]])
        self.apply("PreToolUse", 2, turn_id=None, tool_name="Bash", tool_use_id="first-tool")
        self.apply("Stop", 3, turn_id="verified-turn", last_assistant_message="真实回合已补全")
        final = self.only_task()
        self.assertEqual(len(final["nodes"]), 1)
        final_source = final["nodes"][0]["sources"][0]
        self.assertEqual(final_source["id"], original_source["id"])
        self.assertEqual(final_source["turn_id"], "verified-turn")
        self.assertFalse(final_source["read"])
        self.assertIn("旧版载荷", final_source["excerpt"])
        self.apply("PostToolUse", 2, turn_id="verified-turn", tool_name="Bash", tool_use_id="first-tool")
        self.assertEqual(len(self.only_task()["nodes"]), 1)

    def test_offline_backlog_without_turn_ids_keeps_each_rounds_answer(self):
        for name, minute, fields in (
            ("UserPromptSubmit", 1, {"prompt": "第一轮请求"}),
            ("Stop", 2, {"last_assistant_message": "第一轮回答"}),
            ("UserPromptSubmit", 3, {"prompt": "第二轮请求"}),
            ("Stop", 4, {"last_assistant_message": "第二轮回答"}),
        ):
            self.events.enqueue(self.payload(name, minute, turn_id=None, **fields))
        result = EventStore(self.directory).process_pending()
        self.assertEqual(result["failed"], 0)
        task = self.only_task()
        self.assertEqual(len(task["nodes"]), 2)
        self.assertIn("第一轮请求", task["nodes"][0]["sources"][0]["excerpt"])
        self.assertIn("第一轮回答", task["nodes"][0]["sources"][0]["excerpt"])
        self.assertNotIn("第二轮回答", task["nodes"][0]["sources"][0]["excerpt"])
        self.assertIn("第二轮请求", task["nodes"][1]["sources"][0]["excerpt"])
        self.assertIn("第二轮回答", task["nodes"][1]["sources"][0]["excerpt"])
        self.assertEqual(len(self.events.pending_summaries()), 2)

    def test_missing_turn_late_stop_matches_event_time_not_current_active_round(self):
        self.apply("UserPromptSubmit", 1, turn_id=None, prompt="旧请求")
        self.apply("UserPromptSubmit", 3, turn_id=None, prompt="新请求")
        self.apply("Stop", 2, turn_id=None, last_assistant_message="迟到的旧回答")
        task = self.only_task()
        self.assertIn("迟到的旧回答", task["nodes"][0]["sources"][0]["excerpt"])
        self.assertNotIn("迟到的旧回答", task["nodes"][1]["sources"][0]["excerpt"])
        self.assertEqual(self.events.task_runtime()[task["id"]]["runtime_state"], "running")

    def test_hook_runtime_never_overwrites_ai_or_user_execution_summary(self):
        self.apply("UserPromptSubmit", 1, prompt="状态分离")
        task_id = self.only_task()["id"]
        for label, offset in (("人工执行概要", 2), ("AI执行概要", 8)):
            self.events.store.task_update(task_id, status=label)
            for name, increment, fields in (
                ("UserPromptSubmit", 0, {"prompt": "下一轮"}),
                ("PreToolUse", 1, {"tool_name": "Bash", "tool_use_id": label}),
                ("Stop", 2, {"last_assistant_message": "本轮回复"}),
                ("SessionEnd", 3, {}),
            ):
                self.apply(name, offset + increment, turn_id="turn-" + label, **fields)
                self.assertEqual(self.only_task()["status"], label)

    def test_subagent_worktree_does_not_change_parent_project(self):
        main_cwd = str(self.directory / "project-main")
        self.apply("UserPromptSubmit", 1, cwd=main_cwd, prompt="父任务")
        self.apply("SubagentStart", 2, parent_thread_id="real-thread-a", agent_id="worker", cwd=str(self.directory / "worktrees" / "worker"))
        task = self.only_task()
        self.assertEqual(self.events.task_runtime()[task["id"]]["cwd"], str(Path(main_cwd).resolve()))

    def test_only_changed_source_in_a_merged_node_becomes_unread(self):
        self.apply("UserPromptSubmit", 1, prompt="第一轮")
        self.apply("UserPromptSubmit", 2, turn_id="turn-b", prompt="第二轮")
        task = self.only_task()
        task = self.events.store.task_merge_progress(task["id"], [node["id"] for node in task["nodes"]], "合并摘要")["task"]
        ids = [source["id"] for source in task["nodes"][0]["sources"]]
        self.events.store.task_mark_read(task["id"], ids)
        self.apply("Stop", 3, turn_id="turn-b", last_assistant_message="第二轮新回答")
        changed = self.only_task()
        self.assertEqual([source["read"] for source in changed["nodes"][0]["sources"]], [True, False])
        self.events.store.task_mark_read(task["id"], ids)
        # A different hook delivery with identical evidence must not reset read state.
        self.apply("Stop", 4, turn_id="turn-b", last_assistant_message="第二轮新回答")
        self.assertEqual(self.only_task()["unread_count"], 0)


if __name__ == "__main__":
    unittest.main()
