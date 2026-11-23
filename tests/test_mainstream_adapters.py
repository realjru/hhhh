"""Official-schema fixtures; no installed harness, network, or real settings."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/task-trace"))
from mainstream_adapters import (adapt_event, configuration, default_config_path,
                                native_events, normalize_payload, config_patch, hook_output)


class CursorAdapterTests(unittest.TestCase):
    def event(self, name, generation="generation-1", **extra):
        return dict(hook_event_name=name, conversation_id="conversation-shared",
                    generation_id=generation, workspace_roots=["/tmp/project"],
                    transcript_path="/tmp/cursor-transcript.txt", **extra)

    def test_same_session_multiple_rounds_keep_actual_generation_and_text(self):
        rounds = []
        for generation, prompt, response in (
            ("generation-1", "同一句问题", "第一轮完整回答\n中文🙂"),
            ("generation-2", "同一句问题", "第二轮回答，内容不同"),
        ):
            fixtures = [self.event("beforeSubmitPrompt", generation, prompt=prompt),
                        self.event("afterAgentResponse", generation, text=response),
                        self.event("stop", generation, status="completed")]
            values = [adapt_event("cursor", item) for item in fixtures]
            self.assertEqual([v["hook_event_name"] for v in values],
                             ["UserPromptSubmit", "AgentResponse", "Stop"])
            self.assertTrue(all(v["session_id"] == "conversation-shared" for v in values))
            self.assertTrue(all(v["turn_id"] == generation for v in values))
            self.assertEqual(values[0]["prompt"], prompt)
            self.assertEqual(values[1]["last_assistant_message"], response)
            # The completion event must not blank the preceding message.
            self.assertNotIn("last_assistant_message", values[2])
            rounds.append(values[0]["turn_id"])
        self.assertNotEqual(*rounds)

    def test_multiple_assistant_messages_are_independent_nonterminal_evidence(self):
        text = "  已完成实现。\n\n```python\nprint('测试')\n```\n"
        for item in (text, "补充验证结果"):
            value = adapt_event("cursor", self.event("afterAgentResponse", text=item))
            self.assertEqual(value["last_assistant_message"], item)
            self.assertEqual(value["hook_event_name"], "AgentResponse")

    def test_stop_status_and_tool_failure_do_not_report_false_success(self):
        for status, expected in (("completed", "Stop"), ("aborted", "Interrupt"),
                                 ("error", "StopFailure"), ("unknown", "stop")):
            value = adapt_event("cursor", self.event("stop", status=status, error_message="错误详情"))
            self.assertEqual(value["hook_event_name"], expected)
        value = adapt_event("cursor", self.event("postToolUseFailure", is_interrupt=True))
        self.assertEqual(value["hook_event_name"], "PostToolUse")

    def test_missing_identity_never_uses_model_or_tool_ids(self):
        value = adapt_event("cursor", dict(hook_event_name="afterAgentResponse", text="结果",
            workspace_roots=["/tmp/a", "/tmp/b"], model="test-model", tool_use_id="tool-1"))
        self.assertNotIn("session_id", value)
        self.assertNotIn("turn_id", value)
        self.assertNotIn("thread_id", value)
        self.assertNotIn("cwd", value)

    def test_cwd_is_explicit_or_unambiguous_workspace_only(self):
        value = adapt_event("cursor", self.event("preToolUse", cwd="/tmp/real-project"))
        self.assertEqual(value["cwd"], "/tmp/real-project")
        fixture = self.event("beforeSubmitPrompt", prompt="a")
        fixture["workspace_roots"] = {"wrong": "shape"}
        self.assertNotIn("cwd", adapt_event("cursor", fixture))
        fixture["workspace_roots"] = [123]
        self.assertNotIn("cwd", adapt_event("cursor", fixture))

    def test_subagent_links_to_explicit_parent_not_its_own_conversation(self):
        value = adapt_event("cursor", self.event("subagentStart", parent_conversation_id="parent",
                                                subagent_id="worker-1", task="read project"))
        self.assertEqual(value["session_id"], "parent")
        self.assertEqual(value["agent_id"], "worker-1")
        self.assertEqual(value["hook_event_name"], "SubagentStart")
        self.assertNotIn("thread_id", value)

    def test_unknown_and_thought_events_are_not_assistant_answers(self):
        value = adapt_event("cursor", self.event("afterAgentThought", text="not public answer"))
        self.assertEqual(value["hook_event_name"], "afterAgentThought")
        self.assertNotIn("last_assistant_message", value)
        self.assertNotIn("afterAgentThought", native_events("cursor"))


class GeminiAdapterTests(unittest.TestCase):
    def event(self, name, **extra):
        return dict(hook_event_name=name, session_id="gemini-session", cwd="/tmp/gemini",
                    timestamp="2026-10-24T09:00:00Z", transcript_path="/tmp/session.json", **extra)

    def test_repeated_prompts_need_collector_round_correlation_not_fake_ids(self):
        turns = []
        for response in ("第一轮回答", "第二轮完整回答\n尾行"):
            start = adapt_event("gemini", self.event("BeforeAgent", prompt="继续"))
            stop = adapt_event("gemini", self.event("AfterAgent", prompt="继续", prompt_response=response))
            self.assertEqual(start["hook_event_name"], "UserPromptSubmit")
            self.assertEqual(stop["hook_event_name"], "Stop")
            self.assertEqual(stop["last_assistant_message"], response)
            self.assertEqual(start["session_id"], stop["session_id"])
            self.assertNotIn("turn_id", start)
            self.assertNotIn("turn_id", stop)
            turns.append(stop["last_assistant_message"])
        self.assertNotEqual(*turns)

    def test_response_retains_whitespace_unicode_and_does_not_stringify_objects(self):
        response = "\n  格式保留🧩\n\tcode\n"
        value = adapt_event("gemini-cli", self.event("AfterAgent", prompt_response=response))
        self.assertEqual(value["last_assistant_message"], response)
        self.assertNotIn("last_assistant_message", adapt_event("gemini", self.event("AfterAgent", prompt_response={"text": "wrong"})))

    def test_requests_and_model_chunks_never_become_round_ids_or_final_answers(self):
        value = adapt_event("gemini", self.event("AfterModel", request_id="model-request",
            prompt_id="not-documented", llm_response={"candidates": [{"content": "chunk"}]}))
        self.assertNotIn("turn_id", value)
        self.assertNotIn("last_assistant_message", value)
        self.assertNotIn("AfterModel", native_events("gemini"))

    def test_only_tool_permission_notifications_change_runtime(self):
        known = adapt_event("gemini", self.event("Notification", notification_type="ToolPermission"))
        unknown = adapt_event("gemini", self.event("Notification", notification_type="Info"))
        self.assertEqual(known["hook_event_name"], "PermissionRequest")
        self.assertEqual(unknown["hook_event_name"], "Notification")

    def test_standard_context_and_tool_lifecycle(self):
        for name, expected in (("SessionStart", "SessionStart"), ("SessionEnd", "SessionEnd"),
                               ("BeforeTool", "PreToolUse"), ("AfterTool", "PostToolUse")):
            value = adapt_event("gemini", self.event(name))
            self.assertEqual(value["hook_event_name"], expected)
            self.assertEqual(value["transcript_path"], "/tmp/session.json")
            self.assertEqual(value["timestamp"], "2026-10-24T09:00:00Z")
            self.assertNotIn("thread_id", value)


class AdapterConfigurationTests(unittest.TestCase):
    def test_every_default_event_has_pass_through_stdout(self):
        for format in ("cursor", "gemini"):
            for name in native_events(format):
                with self.subTest(format=format, name=name):
                    result = hook_output(format, {"hook_event_name": name})
                    expected = {"continue": True} if name == "beforeSubmitPrompt" else {}
                    self.assertEqual(result, expected)
                    self.assertNotIn("permission", result)
                    self.assertNotIn("followup_message", result)
                    self.assertEqual(json.loads(json.dumps(result)), expected)

    def test_official_configuration_shapes_and_exact_command(self):
        command = "'/opt/Python 3/python' '/tmp/plugin path/collector.py' --harness example --format cursor"
        cursor = configuration("cursor", command)
        self.assertEqual(cursor["version"], 1)
        self.assertEqual(tuple(cursor["hooks"]), native_events("cursor"))
        self.assertTrue(all(entries == [{"command": command}] for entries in cursor["hooks"].values()))
        self.assertNotIn("preToolUse", cursor["hooks"])
        self.assertNotIn("subagentStart", cursor["hooks"])
        gemini = configuration("gemini", command)
        self.assertEqual(tuple(gemini["hooks"]), native_events("gemini"))
        for name, groups in gemini["hooks"].items():
            hook = groups[0]["hooks"][0]
            self.assertEqual(hook["type"], "command")
            self.assertEqual(hook["command"], command)
            self.assertEqual(hook["timeout"], 5000)
            self.assertNotIn("async", hook)
            self.assertEqual(hook["name"], "task-trace-" + name)
        self.assertEqual(json.loads(json.dumps(gemini)), gemini)

    def test_inputs_are_not_mutated_and_aliases_match(self):
        payload = {"hook_event_name": "AfterAgent", "session_id": "session",
                   "prompt_response": "结果", "nested": {"unknown": [1, 2]}}
        before = copy.deepcopy(payload)
        self.assertEqual(normalize_payload("gemini", payload), adapt_event("gemini", payload))
        self.assertEqual(payload, before)
        self.assertEqual(config_patch("cursor", "cmd"), configuration("cursor", "cmd"))
        result = configuration("cursor", "cmd")
        result["hooks"]["stop"][0]["command"] = "changed"
        self.assertEqual(configuration("cursor", "cmd")["hooks"]["stop"][0]["command"], "cmd")

    def test_default_paths_do_not_require_installation(self):
        with patch("mainstream_adapters.Path.home", return_value=Path("/tmp/not-installed")):
            self.assertEqual(default_config_path("cursor"), Path("/tmp/not-installed/.cursor/hooks.json"))
            self.assertEqual(default_config_path("gemini"), Path("/tmp/not-installed/.gemini/settings.json"))

    def test_invalid_inputs_fail_without_guessing(self):
        for invalid in (None, [], "text"):
            with self.assertRaises(ValueError): adapt_event("cursor", invalid)
        with self.assertRaises(ValueError): adapt_event("cursor", {})
        with self.assertRaises(ValueError): adapt_event("other", {"hook_event_name": "Stop"})
        for invalid in (None, "", " ", 12):
            with self.assertRaises(ValueError): configuration("gemini", invalid)


class NativeProjectionTests(unittest.TestCase):
    """Real spool/SQLite projection, still only local fixtures and temp data."""
    def setUp(self):
        from events import EventStore
        self.directory = tempfile.TemporaryDirectory()
        self.events = EventStore(self.directory.name)
        __import__('settings').update_settings({"capture": {"history": "all"}}, self.directory.name)  # These tests follow the replies too.

    def tearDown(self):
        self.directory.cleanup()

    def drain(self):
        result = self.events.process_pending()
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["deferred"], 0)
        return result

    def test_cursor_multiple_messages_then_stop_and_next_generation(self):
        base = {"conversation_id": "conversation", "workspace_roots": ["/tmp/project"]}
        for generation in ("one", "two"):
            context = dict(base, generation_id=generation)
            for event in (
                dict(context, hook_event_name="beforeSubmitPrompt", prompt="继续"),
                dict(context, hook_event_name="afterAgentResponse", text=generation + " 回答一"),
                dict(context, hook_event_name="afterAgentResponse", text=generation + " 回答二"),
            ):
                self.events.enqueue(event, harness="cursor")
            self.drain()
            self.assertFalse(self.events.pending_summaries())
            self.events.enqueue(dict(context, hook_event_name="stop", status="completed"), harness="cursor")
            self.drain()
            for pending in self.events.pending_summaries():
                self.events.acknowledge_summary(pending["event_id"])
        tasks = self.events.store.task_list()["tasks"]
        self.assertEqual(len(tasks), 1)
        task = self.events.store.task_get(tasks[0]["id"])["task"]
        self.assertEqual(len(task["nodes"]), 2)
        excerpts = [node["sources"][0]["excerpt"] for node in task["nodes"]]
        for generation in ("one", "two"):
            self.assertTrue(any(generation + " 回答一" in text and generation + " 回答二" in text for text in excerpts))

    def test_gemini_identical_repeated_rounds_survive_spool_backlog_and_restart(self):
        from events import EventStore
        prompt = dict(hook_event_name="BeforeAgent", session_id="same-session", cwd="/tmp/project", prompt="继续")
        stop = dict(prompt, hook_event_name="AfterAgent", prompt_response="同一句回答")
        for _ in range(2):
            self.events.enqueue(prompt, harness="gemini-cli")
            self.events.enqueue(stop, harness="gemini-cli")
        self.events = EventStore(self.directory.name)
        self.drain()
        tasks = self.events.store.task_list()["tasks"]
        self.assertEqual(len(tasks), 1)
        task = self.events.store.task_get(tasks[0]["id"])["task"]
        self.assertEqual(len(task["nodes"]), 2)
        for node in task["nodes"]:
            self.assertIn("同一句回答", node["sources"][0]["excerpt"])
        self.assertEqual(len(self.events.list_events()), 4)


if __name__ == "__main__":
    unittest.main()
