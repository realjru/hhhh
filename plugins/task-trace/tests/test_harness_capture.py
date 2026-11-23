import concurrent.futures
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collector import collect
from events import EventStore
from harnesses import canonical_harness
from settings import update_settings
from store import Store


class HarnessCaptureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.events = EventStore(self.directory)
        update_settings({"capture": {"history": "all"}}, self.directory)  # These tests follow the replies too.

    def payload(self, name, **fields):
        return {"hook_event_name": name, "session_id": "same-session", "cwd": str(self.directory), **fields}

    def capture(self, payload, harness="claude-code", **options):
        result = self.events.enqueue(payload, harness=harness, **options)
        processed = self.events.process_pending()
        self.assertEqual(processed["failed"], 0)
        return result

    def tasks(self):
        return [self.events.store.task_get(row["id"])["task"] for row in self.events.store.task_list()["tasks"]]

    def test_identical_session_payloads_are_isolated_by_harness(self):
        prompt = self.payload("UserPromptSubmit", prompt="same", transcript_path="/tmp/same-transcript")
        first = self.capture(prompt, "codex")
        second = self.capture(prompt, "claude-code")
        self.assertNotEqual(first["event_id"], second["event_id"])
        self.assertEqual(len(self.tasks()), 2)
        runtimes = self.events.task_runtime()
        self.assertEqual({row["harness"] for row in runtimes.values()}, {"codex", "claude-code"})
        for row in runtimes.values():
            self.assertEqual(row["session_id"], "same-session")
            self.assertTrue(row["source_key"].startswith(row["harness"] + ":"))
        self.capture(self.payload("Stop", last_assistant_message="Claude answer"))
        claude_id = next(key for key, row in runtimes.items() if row["harness"] == "claude-code")
        for task in self.tasks():
            excerpt = task["nodes"][0]["sources"][0]["excerpt"]
            self.assertEqual("Claude answer" in excerpt, task["id"] == claude_id)

    def test_session_only_lookup_does_not_match_another_harness(self):
        self.capture(self.payload("SessionStart", source="startup"), "claude-code")
        self.capture(self.payload("UserPromptSubmit", prompt="Codex only"), "codex")
        self.assertEqual(len(self.tasks()), 2)
        self.assertEqual(len(self.events.list_events()), 2)
        self.assertTrue(all(row["processing_state"] == "processed" for row in self.events.list_events()))

    def test_claude_prompt_id_is_stable_across_late_stop_and_duplicate_delivery(self):
        first = self.payload("UserPromptSubmit", prompt_id="p1", prompt="same")
        self.capture(first)
        self.capture(self.payload("UserPromptSubmit", prompt_id="p2", prompt="same"))
        stop = self.payload("Stop", prompt_id="p1", last_assistant_message="first")
        self.capture(stop)
        self.capture(stop)
        self.capture(first)
        task = self.tasks()[0]
        self.assertEqual(len(task["nodes"]), 2)
        self.assertEqual(self.events.task_runtime()[task["id"]]["runtime_state"], "running")
        by_round = {node["sources"][0]["turn_id"]: node["sources"][0] for node in task["nodes"]}
        self.assertIn("first", by_round["prompt:p1"]["excerpt"])
        self.assertNotIn("first", by_round["prompt:p2"]["excerpt"])
        self.assertIsNone(by_round["prompt:p1"]["chat_id"])

    def test_no_turn_id_identical_consecutive_rounds_survive_backlog_and_restart(self):
        prompt = self.payload("UserPromptSubmit", prompt="again")
        stop = self.payload("Stop", last_assistant_message="same answer")
        ids = []
        for _ in range(2):
            for payload in (prompt, stop):
                events = EventStore(self.directory)
                event = events.enqueue(payload, harness="claude-code")
                self.assertTrue(events.enqueue(payload, harness="claude-code")["duplicate"])
                ids.append(event["event_id"])
        self.assertEqual(len(set(ids)), 4)
        self.assertFalse((self.directory / "task-trace.sqlite3").exists())
        self.events.process_pending()
        task = self.tasks()[0]
        self.assertEqual(len(task["nodes"]), 2)
        for node in task["nodes"]:
            self.assertIn("again", node["sources"][0]["excerpt"])
            self.assertIn("same answer", node["sources"][0]["excerpt"])
            self.assertIsNone(node["sources"][0]["turn_id"])
        self.assertEqual(len(self.events.pending_summaries()), 2)

    def test_concurrent_duplicate_prompts_share_one_local_round(self):
        prompt = self.payload("UserPromptSubmit", prompt="parallel duplicate")
        def enqueue(_):
            return EventStore(self.directory).enqueue(prompt, harness="claude-code")["event_id"]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(enqueue, range(16)))
        self.assertEqual(len(set(ids)), 1)
        self.events.process_pending()
        self.assertEqual(len(self.tasks()[0]["nodes"]), 1)

    def test_raw_payload_preserved_and_cannot_spoof_harness_identity(self):
        payload = self.payload("UserPromptSubmit", prompt_id="claude-prompt", prompt="text", harness="codex", thread_id="fake-codex-id")
        raw = json.dumps(payload, ensure_ascii=False, indent=4) + "\n"
        collect(payload, raw_json=raw, data_dir=self.directory,
                config={"enabled": True, "scope": "all"}, environ={}, harness="claude-code")
        self.events.process_pending()
        event = self.events.list_events()[0]
        self.assertEqual(event["raw_json"], raw)
        self.assertEqual(event["payload"], payload)
        self.assertEqual(event["harness"], "claude-code")
        self.assertIsNone(event["thread_id"])
        self.assertIsNone(self.tasks()[0]["nodes"][0]["sources"][0]["chat_id"])

    def test_codex_child_rollout_attaches_to_unique_parent_session(self):
        self.capture(self.payload("UserPromptSubmit", transcript_path="/tmp/parent-rollout", prompt="parent", turn_id="t"), "codex")
        child = self.payload("PreToolUse", transcript_path="/tmp/child-rollout", agent_id="child", tool_name="Bash")
        self.capture(child, "codex")
        task = self.tasks()[0]
        runtime = self.events.task_runtime()[task["id"]]
        self.assertEqual(runtime["active_subagents"], 1)
        self.assertEqual(runtime["source_key"], "codex:transcript:" + str(Path("/tmp/parent-rollout").resolve()))
        self.assertEqual(self.events.list_events()[0]["processing_state"], "processed")
        self.assertEqual(self.events.list_events()[0]["payload"], child)

    def test_child_missing_parent_or_ambiguous_parent_stays_deferred(self):
        child = self.payload("SubagentStart", transcript_path="/tmp/child", agent_id="worker")
        self.events.enqueue(child, harness="codex")
        self.assertEqual(self.events.process_pending()["deferred"], 1)
        self.assertEqual(self.tasks(), [])
        for suffix in ("a", "b"):
            self.events.enqueue(self.payload("SessionStart", source="fork", transcript_path="/tmp/fork-" + suffix), harness="codex")
        self.events.process_pending()
        self.events.process_pending()
        self.assertEqual(len(self.tasks()), 2)
        self.assertEqual(next(row for row in self.events.list_events() if row["payload"] == child)["processing_state"], "deferred")

    def test_generic_stable_event_ids_are_namespaced_and_allow_transport_retry(self):
        payload = self.payload("UserPromptSubmit", event_id="delivery-1", turn_id="message-1", prompt="generic")
        first = self.capture(payload, "my-agent", format="generic")
        retried = self.capture(dict(payload, transport_attempt=2), "my-agent", format="generic")
        other = self.capture(payload, "opencode", format="generic")
        self.assertEqual(first["event_id"], retried["event_id"])
        self.assertNotEqual(first["event_id"], other["event_id"])
        self.assertEqual(len(self.tasks()), 2)
        self.assertEqual(len(self.events.list_events()), 2)

    def test_generic_response_does_not_complete_until_stop(self):
        self.capture(self.payload("UserPromptSubmit", turn_id="generation", prompt="request"), "custom", format="generic")
        self.capture(self.payload("AgentResponse", turn_id="generation", last_assistant_message="response"), "custom", format="generic")
        task = self.tasks()[0]
        self.assertEqual(self.events.task_runtime()[task["id"]]["runtime_state"], "running")
        self.assertEqual(self.events.pending_summaries(), [])
        self.capture(self.payload("Stop", turn_id="generation"), "custom", format="generic")
        self.assertIn("response", self.tasks()[0]["nodes"][0]["sources"][0]["excerpt"])
        self.assertEqual(len(self.events.pending_summaries()), 1)

    def test_generic_child_uses_parent_session_and_retains_original_child_evidence(self):
        self.capture(self.payload("UserPromptSubmit", event_id="start", turn_id="parent-turn", prompt="parent"), "opencode")
        child = self.payload("SubagentStart", event_id="start", session_id="child-session", parent_session_id="same-session", agent_id="child-session")
        self.capture(child, "opencode")
        self.assertEqual(len(self.tasks()), 1)
        row = self.events.list_events()[0]
        self.assertEqual(row["processing_state"], "processed")
        self.assertEqual(row["session_id"], "same-session")
        self.assertEqual(row["payload"]["session_id"], "child-session")
        self.assertEqual(self.events.task_runtime()[self.tasks()[0]["id"]]["active_subagents"], 1)

    def test_replayed_generic_prompt_does_not_reopen_or_replace_current_round(self):
        old = self.payload("UserPromptSubmit", event_id="prompt-old", prompt="first")
        self.capture(old, "custom")
        self.capture(self.payload("Stop", event_id="stop-old", last_assistant_message="one"), "custom")
        self.capture(self.payload("UserPromptSubmit", event_id="prompt-new", prompt="second"), "custom")
        self.capture(old, "custom")
        self.capture(self.payload("Stop", event_id="stop-new", last_assistant_message="two"), "custom")
        task = self.tasks()[0]
        self.assertEqual(len(task["nodes"]), 2)
        self.assertIn("one", task["nodes"][0]["sources"][0]["excerpt"])
        self.assertNotIn("two", task["nodes"][0]["sources"][0]["excerpt"])
        self.assertIn("two", task["nodes"][1]["sources"][0]["excerpt"])

    def test_claude_stop_failure_is_failure_not_success(self):
        self.capture(self.payload("UserPromptSubmit", prompt_id="p", prompt="work"))
        self.capture(self.payload("StopFailure", prompt_id="p", error="rate_limit", last_assistant_message="API Error"))
        task = self.tasks()[0]
        self.assertEqual(self.events.task_runtime()[task["id"]]["runtime_state"], "failed")
        self.assertIn("本轮错误", task["nodes"][0]["sources"][0]["excerpt"])
        self.assertEqual(self.events.pending_summaries(), [])

    def test_legacy_codex_spool_and_digest_remain_compatible(self):
        payload = self.payload("UserPromptSubmit", turn_id="legacy", prompt="old")
        result = self.events.enqueue(payload)
        expected = "hook_" + hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(result["event_id"], expected)
        path = self.events.spool_dir / (expected + ".json")
        envelope = json.loads(path.read_text())
        for key in ("harness", "format", "correlation_id"):
            envelope.pop(key)
        envelope["version"] = 1
        path.write_text(json.dumps(envelope))
        self.events.process_pending()
        original = self.tasks()[0]
        self.capture(payload, "codex")
        self.assertEqual(self.tasks()[0], original)
        self.assertEqual(self.events.list_events()[0]["harness"], "codex")

    def test_legacy_capture_tables_gain_codex_defaults_without_replacing_task(self):
        store = Store(self.directory)
        task = store.task_create("Existing task")["task"]
        with store._transaction(write=True) as connection:
            connection.execute("""CREATE TABLE capture_threads (
                source_key TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE, session_id TEXT,
                thread_id TEXT, transcript_path TEXT, cwd TEXT, runtime_state TEXT DEFAULT 'ready',
                last_event_at TEXT NOT NULL, active_turn_key TEXT, active_prompt_at TEXT,
                summary_state TEXT DEFAULT 'not_summarized')""")
            connection.execute("INSERT INTO capture_threads(source_key,task_id,session_id,last_event_at) VALUES (?,?,?,?)",
                               ("codex:session:same-session", task["id"], "same-session", "2026-01-01T00:00:00Z"))
        self.capture(self.payload("UserPromptSubmit", turn_id="new", prompt="continue"), "codex")
        self.assertEqual(len(self.tasks()), 1)
        self.assertEqual(self.tasks()[0]["id"], task["id"])
        self.assertEqual(self.events.task_runtime()[task["id"]]["harness"], "codex")

    def test_harness_id_is_safe_and_alias_is_canonical(self):
        self.assertEqual(canonical_harness("claude"), "claude-code")
        self.assertEqual(canonical_harness("gemini"), "gemini-cli")
        for invalid in ("../agent", "agent:other", "AGENT", "", None):
            with self.assertRaises(ValueError):
                canonical_harness(invalid)

    def test_legacy_claude_pending_event_backfills_payload_format(self):
        store = Store(self.directory)
        payload = self.payload("UserPromptSubmit", prompt_id="legacy-prompt", prompt="Claude prior schema")
        with store._transaction(write=True) as connection:
            connection.execute("""CREATE TABLE capture_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,event_id TEXT NOT NULL UNIQUE,
                raw_json TEXT NOT NULL,payload_json TEXT NOT NULL,event_name TEXT NOT NULL,
                source_key TEXT,session_id TEXT,thread_id TEXT,turn_id TEXT,agent_id TEXT,
                task_id TEXT,node_id TEXT,received_at TEXT NOT NULL,occurred_at TEXT NOT NULL,
                processing_state TEXT NOT NULL DEFAULT 'pending',error TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,harness TEXT NOT NULL DEFAULT 'codex')""")
            connection.execute("""INSERT INTO capture_events(event_id,raw_json,payload_json,event_name,received_at,occurred_at,harness)
                VALUES (?,?,?,?,?,?,?)""", ("legacy-claude", json.dumps(payload), json.dumps(payload), "UserPromptSubmit",
                    "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", "claude-code"))
        self.assertEqual(self.events.process_pending()["failed"], 0)
        self.assertEqual(self.tasks()[0]["nodes"][0]["sources"][0]["turn_id"], "prompt:legacy-prompt")
        self.assertEqual(self.events.list_events()[0]["format"], "claude-code")


if __name__ == "__main__":
    unittest.main()
