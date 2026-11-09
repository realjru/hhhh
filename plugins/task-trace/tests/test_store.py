import concurrent.futures
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))
from store import Store, StoreError


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.store = Store(self.directory)
        self.task = self.store.task_create("任务恢复", tag="讨论决策中", summary="减少上下文切换")["task"]
        self.task_id = self.task["id"]

    def record(self, event_key, kind="progress", chat_id="chat-a", **extra):
        arguments = {
            "task_id": self.task_id, "event_key": event_key,
            "summary": "进展 " + event_key, "kind": kind,
            "source": {"chat_id": chat_id, "turn_id": event_key, "excerpt": "原文 " + event_key},
        }
        arguments.update(extra)
        return self.store.task_record_progress(**arguments)["task"]

    def test_empty_store_has_no_sample_data_and_uses_wal(self):
        other = Store(self.directory / "empty")
        self.assertEqual(other.task_list(), {"tasks": []})
        connection = sqlite3.connect(str(other.db_path))
        self.addCleanup(connection.close)
        self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_task_fields_and_user_title_survive_reopen(self):
        task = self.store.task_update(self.task_id, title="我的任务", notes="回来先检查状态", status="等待选择")["task"]
        self.assertEqual(task["title_source"], "user")
        self.assertEqual(Store(self.directory).task_get(self.task_id)["task"], task)
        summary = self.store.task_list()["tasks"][0]
        self.assertEqual(summary["title"], "我的任务")
        self.assertEqual(summary["unread_count"], 0)
        self.assertEqual(summary["node_count"], 0)

    def test_legacy_database_migrates_concurrently_without_changing_task_content(self):
        directory = self.directory / "legacy"
        directory.mkdir()
        connection = sqlite3.connect(str(directory / "task-trace.sqlite3"))
        connection.executescript("""
            CREATE TABLE tasks (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, title_source TEXT NOT NULL,
                tag TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
                suggestion_title TEXT, suggestion_reason TEXT,
                revision INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO tasks (id,title,title_source,notes,revision,created_at,updated_at)
            VALUES ('legacy','原来的任务','user','不可丢失的便签',7,'2026-01-01','2026-01-02');
            PRAGMA user_version=1;
        """)
        connection.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            migrated = list(executor.map(lambda _: Store(directory).task_get("legacy")["task"], range(4)))
        self.assertTrue(all(task == migrated[0] for task in migrated))
        task = migrated[0]
        self.assertIs(task["pinned"], False)
        self.assertEqual((task["title"], task["title_source"], task["notes"], task["revision"], task["updated_at"]),
                         ("原来的任务", "user", "不可丢失的便签", 7, "2026-01-02"))
        pinned = Store(directory).task_pin("legacy", True)["task"]
        self.assertEqual(Store(directory).task_get("legacy")["task"], pinned)
        with sqlite3.connect(str(directory / "task-trace.sqlite3")) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 4)

    def test_task_pin_is_persistent_idempotent_and_independent_of_nodes_and_reads(self):
        before = self.record("one")
        node_id = before["nodes"][0]["id"]
        self.assertIs(before["pinned"], False)
        pinned = self.store.task_pin(self.task_id, True)["task"]
        self.assertIs(pinned["pinned"], True)
        self.assertEqual(pinned["nodes"], before["nodes"])
        self.assertEqual(pinned["unread_count"], before["unread_count"])
        self.assertEqual(pinned["revision"], before["revision"] + 1)
        self.assertEqual(self.store.task_pin(self.task_id, True)["task"], pinned)
        self.assertEqual(Store(self.directory).task_get(self.task_id)["task"], pinned)
        self.store.task_pin_node(self.task_id, node_id, True)
        unpinned = self.store.task_pin(self.task_id, False)["task"]
        self.assertFalse(unpinned["pinned"])
        self.assertTrue(unpinned["nodes"][0]["pinned"])
        for invalid in (0, 1, "true", None):
            with self.assertRaises(StoreError):
                self.store.task_pin(self.task_id, invalid)
        with self.assertRaises(StoreError):
            self.store.task_pin("missing", True)
        self.assertEqual(self.store.task_get(self.task_id)["task"], unpinned)

    def test_task_list_orders_pinned_first_then_latest_update_and_returns_booleans(self):
        ids = [self.task_id] + [self.store.task_create(str(index))["task"]["id"] for index in range(3)]
        self.store.task_pin(ids[0], True)
        self.store.task_pin(ids[1], True)
        with self.store._transaction(write=True) as connection:
            for index, task_id in enumerate(ids):
                connection.execute("UPDATE tasks SET updated_at=? WHERE id=?", ("2026-01-0%d" % (index + 1), task_id))
        tasks = self.store.task_list()["tasks"]
        self.assertEqual([task["id"] for task in tasks], [ids[1], ids[0], ids[3], ids[2]])
        self.assertEqual([task["pinned"] for task in tasks], [True, True, False, False])
        self.assertTrue(all(type(task["pinned"]) is bool for task in tasks))

    def test_ai_summary_preserves_task_pin_changes_made_during_generation(self):
        from summarizer import SummaryEngine
        baseline = self.record("one")
        engine = SummaryEngine(self.store)
        result = {"title": "归纳主题", "title_reason": "明确目标", "summary": "归纳背景",
                  "status": "归纳状态", "nodes": [], "merges": []}
        self.store.task_pin(self.task_id, True)
        self.assertTrue(engine.apply(baseline, result))
        baseline = self.store.task_get(self.task_id)["task"]
        self.assertTrue(baseline["pinned"])
        self.store.task_pin(self.task_id, False)
        self.assertTrue(engine.apply(baseline, result))
        self.assertFalse(self.store.task_get(self.task_id)["task"]["pinned"])
        with self.assertRaises(StoreError):
            self.store.task_update(self.task_id, pinned=True)

    def test_merge_preserves_every_source_and_independent_read_state(self):
        self.record("one")
        self.record("two")
        before = self.record("three")
        first_source_id = before["nodes"][0]["sources"][0]["id"]
        before = self.store.task_mark_read(self.task_id, [first_source_id])["task"]
        all_sources = [source for node in before["nodes"] for source in node["sources"]]
        merged = self.store.task_merge_progress(
            self.task_id, [node["id"] for node in before["nodes"]], "覆盖三轮的进展"
        )["task"]
        self.assertEqual(len(merged["nodes"]), 1)
        self.assertEqual(merged["nodes"][0]["sources"], all_sources)
        self.assertEqual(merged["unread_count"], 2)
        self.assertEqual([source["read"] for source in merged["nodes"][0]["sources"]], [True, False, False])
        reread = self.store.task_get(self.task_id)["task"]
        self.assertEqual(reread, merged, "Reading the task must not mark original rounds read")
        partially_read = self.store.task_mark_read(self.task_id, [all_sources[1]["id"]])["task"]
        self.assertEqual(partially_read["unread_count"], 1)
        next_round = self.record("four")
        again = self.store.task_merge_progress(
            self.task_id, [node["id"] for node in next_round["nodes"]], "覆盖四轮"
        )["task"]
        self.assertEqual(len(again["nodes"][0]["sources"]), 4)
        self.assertEqual(again["unread_count"], 2)
        self.assertEqual(again["nodes"][0]["sources"][0]["id"], first_source_id)

    def test_idempotent_retry_after_merge_does_not_overwrite_user_state(self):
        self.record("event-1", status="AI 原状态")
        before = self.record("event-2")
        self.store.task_mark_read(self.task_id, [before["nodes"][0]["sources"][0]["id"]])
        self.store.task_merge_progress(self.task_id, [node["id"] for node in before["nodes"]], "人工决定的合并摘要")
        expected = self.store.task_update(self.task_id, title="人工标题", notes="个人便签", status="人工新状态")["task"]
        actual = self.record(
            "event-1", kind="milestone", summary="不应覆盖", status="过期 AI 状态",
            source={"excerpt": "不应替换原文", "chat_id": "different-chat"},
        )
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual["nodes"]), 1)
        self.assertEqual(actual["unread_count"], 1)

    def test_decision_milestone_and_pinned_nodes_are_protected(self):
        for important in ("decision", "milestone", "pinned"):
            with self.subTest(important=important):
                task_id = self.store.task_create("保护 " + important)["task"]["id"]
                for index, kind in enumerate(("progress", "progress" if important == "pinned" else important)):
                    task = self.store.task_record_progress(
                        task_id, str(index), "节点", kind, {"excerpt": "原文"}
                    )["task"]
                if important == "pinned":
                    task = self.store.task_pin_node(task_id, task["nodes"][1]["id"], True)["task"]
                with self.assertRaises(StoreError):
                    self.store.task_merge_progress(task_id, [node["id"] for node in task["nodes"]], "不可合并")
                self.assertEqual(self.store.task_get(task_id)["task"], task)

    def test_merge_cannot_skip_nodes_or_cross_an_important_node(self):
        self.record("one")
        self.record("decision", kind="decision")
        before = self.record("two")
        with self.assertRaises(StoreError):
            self.store.task_merge_progress(self.task_id, [before["nodes"][0]["id"], before["nodes"][2]["id"]], "跳过决定")
        self.assertEqual(self.store.task_get(self.task_id)["task"], before)

    def test_merge_rejects_mixed_chats_and_duplicate_node_ids(self):
        self.record("one")
        before = self.record("two", chat_id="chat-b")
        ids = [node["id"] for node in before["nodes"]]
        for selection in (ids, [ids[0], ids[0]]):
            with self.assertRaises(StoreError):
                self.store.task_merge_progress(self.task_id, selection, "不合法")
        self.assertEqual(self.store.task_get(self.task_id)["task"], before)

    def test_merge_requires_known_nonblank_chat_id_for_every_source(self):
        cases = {
            "missing": ({}, {}),
            "explicit_null": ({"chat_id": None}, {"chat_id": None}),
            "empty": ({"chat_id": ""}, {"chat_id": ""}),
            "whitespace": ({"chat_id": " \t\n"}, {"chat_id": " \t\n"}),
            "unicode_whitespace": ({"chat_id": "\u3000"}, {"chat_id": "\u3000"}),
            "known_and_missing": ({"chat_id": "chat-a"}, {}),
            "known_and_blank": ({"chat_id": "chat-a"}, {"chat_id": " "}),
        }
        for label, sources in cases.items():
            with self.subTest(case=label):
                task_id = self.store.task_create("来源校验 " + label)["task"]["id"]
                for index, source_fields in enumerate(sources):
                    source = dict(source_fields, excerpt="原文")
                    task = self.store.task_record_progress(
                        task_id, str(index), "临时进展", "progress", source
                    )["task"]
                before = self.store.task_mark_read(
                    task_id, [task["nodes"][0]["sources"][0]["id"]]
                )["task"]
                with self.assertRaisesRegex(StoreError, "same known chat or captured session"):
                    self.store.task_merge_progress(
                        task_id, [node["id"] for node in before["nodes"]], "不可证明同源"
                    )
                self.assertEqual(self.store.task_get(task_id)["task"], before)

    def test_mark_read_is_atomic_and_cannot_read_another_tasks_source(self):
        before = self.record("one")
        source_id = before["nodes"][0]["sources"][0]["id"]
        other_id = self.store.task_create("另一个任务")["task"]["id"]
        other = self.store.task_record_progress(other_id, "one", "独立事件", "progress", {"excerpt": "原文"})["task"]
        other_source_id = other["nodes"][0]["sources"][0]["id"]
        with self.assertRaises(StoreError):
            self.store.task_mark_read(self.task_id, [source_id, other_source_id])
        self.assertEqual(self.store.task_get(self.task_id)["task"], before)
        self.assertEqual(self.store.task_get(other_id)["task"], other)

    def test_pin_and_read_are_independent(self):
        task = self.record("one")
        node = task["nodes"][0]
        pinned = self.store.task_pin_node(self.task_id, node["id"], True)["task"]
        self.assertEqual(pinned["unread_count"], 1)
        read = self.store.task_mark_read(self.task_id, [node["sources"][0]["id"]])["task"]
        self.assertTrue(read["nodes"][0]["pinned"])
        self.assertEqual(read["unread_count"], 0)
        self.assertEqual(self.store.task_mark_read(self.task_id, [node["sources"][0]["id"]])["task"], read)

    def test_topic_suggestions_never_silently_replace_a_user_title(self):
        self.store.task_update(self.task_id, title="用户命名")
        suggested = self.store.task_suggest_topic(self.task_id, "AI 建议", "任务目标发生变化")["task"]
        self.assertEqual(suggested["title"], "用户命名")
        self.assertEqual(suggested["title_source"], "user")
        dismissed = self.store.task_resolve_topic(self.task_id, False)["task"]
        self.assertEqual(dismissed["title"], "用户命名")
        self.assertIsNone(dismissed["topic_suggestion"])
        self.store.task_suggest_topic(self.task_id, "可接受建议", "新证据")
        accepted = self.store.task_resolve_topic(self.task_id, True)["task"]
        self.assertEqual(accepted["title"], "可接受建议")
        self.assertEqual(accepted["title_source"], "user")
        self.assertIsNone(accepted["topic_suggestion"])
        self.store.task_suggest_topic(self.task_id, "旧建议", "旧理由")
        edited = self.store.task_update(self.task_id, title="重新人工命名")["task"]
        self.assertIsNone(edited["topic_suggestion"])

    def test_source_text_sql_html_and_commands_are_inert_data(self):
        marker = self.directory / "must-not-exist"
        payload = "'; DROP TABLE tasks; -- <script>alert('x')</script> $(touch %s)" % marker
        task = self.record("hostile-event", source={"excerpt": payload, "url": "javascript:alert(1)"}, summary=payload)
        source = task["nodes"][0]["sources"][0]
        self.assertEqual(source["excerpt"], payload)
        self.assertEqual(source["url"], "javascript:alert(1)")
        self.assertEqual(task["nodes"][0]["summary"], payload)
        self.assertFalse(marker.exists())
        self.assertEqual(len(self.store.task_list()["tasks"]), 1)

    def test_concurrent_connections_serialize_writes_and_duplicate_events(self):
        self.store.task_update(self.task_id, notes="不可丢失的人工便签")

        def write(index):
            store = Store(self.directory)
            store.task_record_progress(self.task_id, "round-%d" % index, "进展", "progress", {"excerpt": str(index)})
            store.task_record_progress(self.task_id, "shared-retry", "共享重试", "progress", {"excerpt": "只写一次"})

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(write, range(24)))
        task = Store(self.directory).task_get(self.task_id)["task"]
        self.assertEqual(len(task["nodes"]), 25)
        self.assertEqual(task["unread_count"], 25)
        self.assertEqual(task["revision"], 27)
        self.assertEqual(task["notes"], "不可丢失的人工便签")
        source_ids = [source["id"] for node in task["nodes"] for source in node["sources"]]
        self.assertEqual(len(set(source_ids)), 25)

    def test_fresh_process_reads_and_updates_the_same_persistent_database(self):
        self.record("one")
        environment = dict(os.environ, TASK_TRACE_DATA_DIR=str(self.directory), PYTHONPATH=str(PLUGIN_DIR))
        code = "from store import Store; import json,sys; print(json.dumps(Store().task_update(sys.argv[1], notes='from another process')))"
        result = subprocess.run([sys.executable, "-c", code, self.task_id], env=environment, capture_output=True, text=True, check=True)
        from_process = json.loads(result.stdout)["task"]
        self.assertEqual(self.store.task_get(self.task_id)["task"], from_process)
        self.assertEqual(from_process["notes"], "from another process")
        self.assertEqual(from_process["unread_count"], 1)

    def test_invalid_input_does_not_partially_mutate_the_task(self):
        before = self.store.task_get(self.task_id)["task"]
        for operation in (
            lambda: self.store.task_update(self.task_id, title="", notes="must not be saved"),
            lambda: self.store.task_record_progress(self.task_id, "", "summary", "progress", {"excerpt": "source"}),
            lambda: self.store.task_record_progress(self.task_id, "event", "summary", "progress", {"read": True, "excerpt": "source"}),
            lambda: self.store.task_update(self.task_id, title_source="ai"),
        ):
            with self.assertRaises(StoreError):
                operation()
        self.assertEqual(self.store.task_get(self.task_id)["task"], before)


if __name__ == "__main__":
    unittest.main()
