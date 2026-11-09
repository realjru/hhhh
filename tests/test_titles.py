"""Session-title boundaries with real temporary storage and fake metadata RPC."""
import copy
import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/task-trace"))
from codex_bridge import BridgeError
from companion import Companion
from events import EventStore
from settings import update_settings
from store import Store
from titles import display_title, refresh_codex_titles


class FakeMetadataClient:
    def __init__(self, responses):
        self.responses = responses
        self.requests = []
        self.factory_arguments = []
        self.exited = False

    def factory(self, **kwargs):
        self.factory_arguments.append(kwargs)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.exited = True

    def request(self, method, params):
        self.requests.append((method, dict(params)))
        response = self.responses[params["threadId"]]
        if isinstance(response, Exception):
            raise response
        return copy.deepcopy(response)


def shown(task, mode):
    """display_title() without its added provenance marker."""
    result = display_title(task, mode)
    result.pop("title_display_source")
    return result


class DisplayTitleTests(unittest.TestCase):
    def test_manual_title_wins_in_both_modes(self):
        task = {"title": "我确认的名字", "title_source": "user", "session_title": "宿主名字"}
        for mode in ("ai", "session"):
            self.assertEqual(shown(task, mode), task)

    def test_switch_modes_does_not_mutate_ai_title_or_input(self):
        task = {"title": "AI 名字", "title_source": "ai", "ai_title": "AI 名字", "session_title": "会话名字"}
        original = copy.deepcopy(task)
        session = display_title(task, "session")
        self.assertEqual(session["title"], "会话名字")
        self.assertEqual(session["title_source"], "session")
        self.assertEqual(shown(task, "ai"), original)
        self.assertEqual(task, original)

    def test_missing_or_invalid_host_title_falls_back_to_ai(self):
        for title in (None, "", "  \n", 123, {"title": "invalid"}):
            with self.subTest(title=title):
                task = {"title": "保留原名", "title_source": "ai", "session_title": title}
                self.assertEqual(shown(task, "session"), task)


class SessionTitleIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="task-trace-titles-")
        self.addCleanup(self.temporary.cleanup)
        self.store = Store(self.temporary.name)
        self.events = EventStore(store=self.store)
        self.events.stats()
        self.tick = 0

    def emit(self, harness, session="session", name="UserPromptSubmit", **fields):
        self.tick += 1
        when = datetime.datetime(2026, 10, 24, tzinfo=datetime.timezone.utc) + datetime.timedelta(seconds=self.tick)
        payload = {"hook_event_name": name, "session_id": session, "turn_id": "turn-1",
                   "prompt": "准备项目", "cwd": "/tmp/project", "timestamp": when.isoformat(), **fields}
        self.events.enqueue(payload, harness=harness, format="generic" if harness not in ("codex", "claude-code") else None)
        result = self.events.process_pending()
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["deferred"], 0)
        return result

    def task_for(self, harness, session="session"):
        runtime = self.events.task_runtime()
        task_id = next(key for key, value in runtime.items() if value["harness"] == harness and value["session_id"] == session)
        return self.store.task_get(task_id)["task"]

    def test_companion_mode_toggle_round_trip_preserves_store_and_manual_name(self):
        self.emit("fixture-tool", session_title="宿主原名")
        task = self.task_for("fixture-tool")
        original_title = task["title"]
        app = Companion(self.temporary.name, hook_inspector=lambda **_: {})
        update_settings({"ai": {"title_mode": "session"}}, self.temporary.name)
        self.assertEqual(app.state()["tasks"][0]["title"], "宿主原名")
        detail = app.call({"name": "task_get", "arguments": {"task_id": task["id"]}})
        self.assertEqual(detail["structuredContent"]["task"]["title_source"], "session")
        self.assertEqual(self.store.task_get(task["id"])["task"]["title"], original_title)
        update_settings({"ai": {"title_mode": "ai"}}, self.temporary.name)
        self.assertEqual(app.state()["tasks"][0]["title"], original_title)
        self.store.task_update(task["id"], title="人工确认")
        update_settings({"ai": {"title_mode": "session"}}, self.temporary.name)
        self.assertEqual(app.state()["tasks"][0]["title"], "人工确认")
        self.emit("fixture-tool", name="Stop", last_assistant_message="完成", session_title="宿主后来改名")
        self.assertEqual(app.state()["tasks"][0]["title"], "人工确认")

    def test_host_rename_updates_session_metadata_and_ignores_late_old_title(self):
        self.emit("fixture-tool", session_title="最早标题")
        task = self.task_for("fixture-tool")
        self.emit("fixture-tool", name="PostToolUse", session_title="更新标题")
        self.emit("fixture-tool", name="Stop", last_assistant_message="完成", session_title="迟到旧标题",
                  timestamp="2026-10-24T00:00:01+00:00")
        runtime = self.events.task_runtime()[task["id"]]
        self.assertEqual(runtime["session_title"], "更新标题")
        restored = EventStore(store=Store(self.temporary.name))
        self.assertEqual(restored.task_runtime()[task["id"]]["session_title"], "更新标题")

    def test_child_session_title_does_not_replace_parent(self):
        self.emit("opencode", session="parent", session_title="父任务名字")
        self.emit("opencode", session="child", name="SubagentStart", parent_session_id="parent",
                  agent_id="child-agent", session_title="子会话名字")
        runtime = self.events.task_runtime()
        self.assertEqual(len(runtime), 1)
        self.assertEqual(next(iter(runtime.values()))["session_title"], "父任务名字")

    def test_same_session_id_is_isolated_across_harnesses(self):
        self.emit("codex", session_title="Codex 会话")
        self.emit("claude-code", prompt_id="prompt-1", session_title="Claude 会话")
        self.emit("opencode", session_title="OpenCode 会话")
        values = {item["harness"]: item["session_title"] for item in self.events.task_runtime().values()}
        self.assertEqual(values, {"codex": "Codex 会话", "claude-code": "Claude 会话", "opencode": "OpenCode 会话"})

    def test_native_cursor_and_gemini_explicit_session_title_survive_adaptation(self):
        for harness, event in (
            ("cursor", {"hook_event_name": "beforeSubmitPrompt", "conversation_id": "same", "generation_id": "g1",
                        "workspace_roots": ["/tmp/project"], "prompt": "任务", "session_title": "Cursor 名字"}),
            ("gemini-cli", {"hook_event_name": "BeforeAgent", "session_id": "same", "cwd": "/tmp/project",
                            "prompt": "任务", "session_title": "Gemini 名字"}),
        ):
            self.events.enqueue(event, harness=harness)
        result = self.events.process_pending()
        self.assertEqual(result["failed"], 0)
        values = {item["harness"]: item["session_title"] for item in self.events.task_runtime().values()}
        self.assertEqual(values, {"cursor": "Cursor 名字", "gemini-cli": "Gemini 名字"})

    def test_metadata_reads_only_captured_codex_identity_and_no_turns(self):
        self.emit("codex", session="codex-session", thread_id="verified-thread")
        self.emit("claude-code", session="claude-session", prompt_id="claude-prompt")
        self.emit("opencode", session="opencode-session")
        fake = FakeMetadataClient({"verified-thread": {"thread": {"id": "verified-thread", "name": "只读取得名字"}}})
        self.assertEqual(refresh_codex_titles(self.store, fake.factory), 1)
        self.assertEqual(fake.requests, [("thread/read", {"threadId": "verified-thread", "includeTurns": False})])
        self.assertEqual(fake.factory_arguments, [{"timeout": 15}])
        self.assertTrue(fake.exited)
        runtime = self.events.task_runtime()
        codex = next(item for item in runtime.values() if item["harness"] == "codex")
        self.assertEqual(codex["session_title"], "只读取得名字")
        self.assertTrue(all(item["session_title"] is None for item in runtime.values() if item["harness"] != "codex"))

    def test_metadata_without_captured_codex_never_starts_client(self):
        self.emit("opencode")
        factory = mock.Mock(side_effect=AssertionError("must not launch a client"))
        self.assertEqual(refresh_codex_titles(self.store, factory), 0)
        factory.assert_not_called()
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(refresh_codex_titles(Store(empty), factory), 0)
        factory.assert_not_called()

    def test_metadata_rename_replaces_only_host_title_and_changes_api_revision(self):
        self.emit("codex", session="session", session_title="第一次宿主名")
        task = self.task_for("codex")
        original = self.store.task_get(task["id"])["task"]
        app = Companion(self.temporary.name, hook_inspector=lambda **_: {})
        update_settings({"ai": {"title_mode": "session"}}, self.temporary.name)
        before = app.state()
        fake = FakeMetadataClient({"session": {"thread": {"id": "session", "name": "新宿主名"}}})
        self.assertEqual(refresh_codex_titles(self.store, fake.factory), 1)
        after = app.state()
        self.assertNotEqual(before["revision"], after["revision"])
        self.assertEqual(after["tasks"][0]["title"], "新宿主名")
        self.assertEqual(self.store.task_get(task["id"])["task"], original)

    def test_metadata_rejects_mismatched_identity_blank_and_excessive_title(self):
        self.emit("codex", session_title="保留名字")
        task = self.task_for("codex")
        for response in (
            {"thread": {"id": "another-thread", "name": "其他会话"}},
            {"thread": {"name": "缺少身份"}},
            {"thread": {"id": "session", "name": " "}},
            {"thread": {"id": "session", "name": "x" * 501}},
            {"thread": {"id": "session", "name": 123}},
        ):
            with self.subTest(response=response):
                fake = FakeMetadataClient({"session": response})
                self.assertEqual(refresh_codex_titles(self.store, fake.factory), 0)
                self.assertEqual(self.events.task_runtime()[task["id"]]["session_title"], "保留名字")

    def test_one_metadata_rpc_failure_keeps_previous_and_continues(self):
        self.emit("codex", session="bad", session_title="保留旧名")
        self.emit("codex", session="good")
        fake = FakeMetadataClient({"bad": BridgeError("not available"),
                                   "good": {"thread": {"id": "good", "name": "可用名字"}}})
        self.assertEqual(refresh_codex_titles(self.store, fake.factory), 1)
        values = {item["session_id"]: item["session_title"] for item in self.events.task_runtime().values()}
        self.assertEqual(values, {"bad": "保留旧名", "good": "可用名字"})

    def test_malformed_metadata_is_skipped_without_starving_remaining_sessions(self):
        self.emit("codex", session="bad", session_title="旧名字")
        self.emit("codex", session="good")
        for malformed in (None, [], {"thread": None}, {"thread": []}):
            with self.subTest(malformed=malformed):
                fake = FakeMetadataClient({"bad": malformed,
                                           "good": {"thread": {"id": "good", "name": "健康会话"}}})
                self.assertEqual(refresh_codex_titles(self.store, fake.factory), 1)
                self.assertEqual(self.events.task_runtime()[self.task_for("codex", "bad")["id"]]["session_title"], "旧名字")


if __name__ == "__main__":
    unittest.main()
