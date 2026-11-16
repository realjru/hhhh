import io
import json
import os
from pathlib import Path
import queue
import shlex
import signal
import subprocess
import sys
import unittest
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1] / "plugins/task-trace"
sys.path.insert(0, str(PLUGIN))
import codex_bridge as bridge


class QueueOutput:
    def __init__(self):
        self.lines = queue.Queue()
        self.closed = False

    def readline(self, _limit=-1):
        return self.lines.get()

    def put(self, message):
        self.lines.put(json.dumps(message) + "\n")

    def close(self):
        self.closed = True
        self.lines.put("")


class FakeInput(io.StringIO):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def write(self, text):
        message = json.loads(text)
        self.owner.sent.append(message)
        self.owner.respond(message)
        return len(text)


class FakeProcess:
    pid = 99999999

    def __init__(self, handler=None, initialize=True, stubborn=False):
        self.stdout = QueueOutput()
        self.stdin = FakeInput(self)
        self.sent = []
        self.handler = handler or (lambda _message: {})
        self.initialize = initialize
        self.stubborn = stubborn
        self.returncode = None
        self.signals = []

    def respond(self, message):
        if "method" not in message or "id" not in message:
            return
        if message["method"] == "initialize":
            if self.initialize:
                self.stdout.put({"id": message["id"], "result": {"userAgent": "test"}})
            return
        answer = self.handler(message)
        if answer is None:
            return
        if "error" in answer:
            self.stdout.put({"id": message["id"], "error": answer["error"]})
        else:
            self.stdout.put({"id": message["id"], "result": answer})

    def send_signal(self, _pid, sig):
        self.signals.append(sig)
        if not self.stubborn or sig == signal.SIGKILL:
            self.returncode = -sig
            self.stdout.lines.put("")

    def terminate(self):
        self.send_signal(self.pid, signal.SIGTERM)

    def kill(self):
        self.send_signal(self.pid, signal.SIGKILL)

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("codex", timeout)
        return self.returncode


class BridgeTests(unittest.TestCase):
    def fake(self, handler=None, **kwargs):
        process = FakeProcess(handler, **kwargs)
        popen = patch.object(bridge.subprocess, "Popen", return_value=process)
        killpg = patch.object(bridge.os, "killpg", side_effect=process.send_signal,
                              create=True)
        self.addCleanup(popen.stop)
        self.addCleanup(killpg.stop)
        self.popen = popen.start()
        killpg.start()
        self.addCleanup(process.stdout.close)
        return process

    def assert_read_only(self, process):
        methods = [message.get("method") for message in process.sent]
        self.assertEqual(methods[:2], ["initialize", "initialized"])
        self.assertTrue(set(methods) <= bridge.AppServerClient.READ_METHODS | {"initialized", None})
        self.assertTrue(process.stdin.closed)
        self.assertTrue(process.stdout.closed)

    def test_hook_filter_and_exact_trust_metadata(self):
        hooks = [
            {"pluginId": "task-trace@inspiration-local", "enabled": True,
             "trustStatus": "trusted", "currentHash": "hash-a", "command": "collect"},
            {"pluginId": "task-trace@other", "enabled": True,
             "trustStatus": "modified", "currentHash": "hash-b"},
            {"pluginId": "task-trace-extra@local", "enabled": True},
            {"pluginId": None, "sourcePath": "/task-trace/hooks.json"},
        ]
        process = self.fake(lambda _message: {"data": [{"hooks": hooks, "errors": [], "warnings": []}]})
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "parent-secret", "TASK_TRACE_CODEX_TIMEOUT": "2"}):
            result = bridge.inspect_hooks(".")
        self.assertTrue(result["configured"])
        self.assertEqual(result["hook_count"], 2)
        self.assertEqual(result["trust"], "modified")
        self.assertEqual(result["definitions"][0]["currentHash"], "hash-a")
        command = self.popen.call_args.args[0]
        env = self.popen.call_args.kwargs["env"]
        self.assertIn("features.hooks=true", command)
        self.assertNotIn("features.plugins=false", command)
        self.assertNotIn("CODEX_THREAD_ID", env)
        self.assertEqual(env["TASK_TRACE_INTERNAL"], "1")
        self.assertEqual(process.sent[2]["params"]["cwds"], [os.path.abspath(".")])
        self.assert_read_only(process)

    def test_absent_and_discovery_error_are_distinct(self):
        process = self.fake(lambda _message: {"data": [{"hooks": [], "errors": [{"message": "bad config"}]}]})
        result = bridge.inspect_hooks()
        self.assertFalse(result["configured"])
        self.assertEqual(result["trust"], "unknown")
        self.assertTrue(result["errors"])
        self.assert_read_only(process)

    def test_global_collector_hook_is_identified_without_matching_other_commands(self):
        self.fake(lambda _message: {"data": [{"hooks": [
            {"source": "user", "command": "python3 " + shlex.quote(str(PLUGIN / "collector.py")),
             "trustStatus": "untrusted", "enabled": True},
            {"source": "user", "command": "python3 /elsewhere/collector.py",
             "trustStatus": "trusted", "enabled": True},
        ]}]})
        report = bridge.inspect_hooks()
        self.assertEqual(report["hook_count"], 1)
        self.assertEqual(report["trust"], "untrusted")

    def test_collector_inside_the_fail_open_guard_is_identified(self):
        """Hooks written since 0.7 wrap the collector in /bin/sh -c '…' so a missing Python fails open."""
        import harness_config
        guarded = harness_config.collector_command("codex", collector=PLUGIN / "collector.py", python="/usr/bin/python3")
        self.assertIn(harness_config.FAIL_OPEN, guarded)
        self.fake(lambda _message: {"data": [{"hooks": [
            {"source": "user", "command": guarded, "trustStatus": "untrusted", "enabled": True},
        ]}]})
        report = bridge.inspect_hooks()
        self.assertEqual(report["hook_count"], 1)
        self.assertEqual(report["trust"], "untrusted")

    def test_packaged_bridge_matches_explicit_source_collector_path_with_spaces(self):
        source_collector = "/Users/Test User/Work Project/plugins/task-trace/collector.py"
        packaged_directory = "/Applications/Task Trace.app/Contents/Resources/companion"
        expected = {"source": "user", "command": "python3 " + shlex.quote(source_collector),
                    "trustStatus": "trusted", "enabled": True}
        hooks = [expected,
                 {"source": "user", "command": "python3 " + shlex.quote(packaged_directory + "/collector.py"),
                  "trustStatus": "untrusted", "enabled": True},
                 {"source": "user", "command": "python3 /another-project/collector.py",
                  "trustStatus": "untrusted", "enabled": True}]
        process = self.fake(lambda _message: {"data": [{"hooks": hooks}]})
        with patch.object(bridge, "__file__", packaged_directory + "/codex_bridge.py"), \
                patch.dict(os.environ, {"TASK_TRACE_COLLECTOR_PATH": source_collector}):
            report = bridge.inspect_hooks()
        self.assertTrue(report["configured"])
        self.assertEqual(report["hook_count"], 1)
        self.assertEqual(report["trust"], "trusted")
        self.assertEqual(report["definitions"], [expected])
        self.assertEqual(self.popen.call_args.kwargs["env"]["TASK_TRACE_COLLECTOR_PATH"], source_collector)
        self.assert_read_only(process)

    def test_all_disabled_hooks_are_reported_as_disabled(self):
        self.fake(lambda _message: {"data": [{"hooks": [{
            "pluginId": "task-trace@local", "enabled": False, "trustStatus": "untrusted",
        }]}]})
        self.assertEqual(bridge.inspect_hooks()["trust"], "disabled")

    def test_history_uses_all_pages_and_keeps_metadata_separate(self):
        def handler(message):
            if message["method"] == "thread/read":
                return {"thread": {"id": "synthetic", "name": "Example", "turns": []}}
            params = message["params"]
            self.assertEqual(params["sortDirection"], "asc")
            self.assertEqual(params["itemsView"], "full")
            if "cursor" not in params:
                return {"data": [{"id": "turn-1", "items": [{"text": "Synthetic content"}]}], "nextCursor": "next"}
            return {"data": [{"id": "turn-2", "items": []}], "nextCursor": None}
        process = self.fake(handler)
        result = bridge.read_history("synthetic")
        self.assertNotIn("turns", result["thread"])
        self.assertEqual([turn["id"] for turn in result["turns"]], ["turn-1", "turn-2"])
        self.assertEqual(process.sent[4]["params"]["cursor"], "next")
        self.assert_read_only(process)

    def test_older_host_falls_back_to_include_turns(self):
        def handler(message):
            if message["method"] == "thread/turns/list":
                return {"error": {"code": -32601, "message": "Unknown method"}}
            turns = [{"id": "old-turn"}] if message["params"].get("includeTurns") else []
            return {"thread": {"id": "synthetic", "turns": turns}}
        process = self.fake(handler)
        result = bridge.read_history("synthetic")
        self.assertEqual(result["turns"], [{"id": "old-turn"}])
        self.assertTrue(process.sent[-1]["params"]["includeTurns"])
        self.assert_read_only(process)

    def test_missing_thread_error_is_not_hidden_as_fallback(self):
        process = self.fake(lambda message: (
            {"thread": {"id": "synthetic"}} if message["method"] == "thread/read"
            else {"error": {"code": -32000, "message": "Thread not found", "data": {"reason": "missing"}}}
        ))
        with self.assertRaises(bridge.BridgeRPCError) as caught:
            bridge.read_history("synthetic")
        self.assertEqual(caught.exception.code, -32000)
        self.assertEqual(caught.exception.data, {"reason": "missing"})
        self.assertEqual(len(process.sent), 4)
        self.assert_read_only(process)

    def test_repeated_page_cursor_fails_instead_of_looping(self):
        self.fake(lambda message: (
            {"thread": {"id": "synthetic"}} if message["method"] == "thread/read"
            else {"data": [{"id": "same"}], "nextCursor": "same"}
        ))
        with self.assertRaisesRegex(bridge.BridgeError, "repeated"):
            bridge.read_history("synthetic")

    def test_list_recent_returns_metadata_only_up_to_limit(self):
        def handler(message):
            self.assertEqual(message["method"], "thread/list")
            self.assertTrue(message["params"]["useStateDbOnly"])
            if "cursor" not in message["params"]:
                return {"data": [{"id": "new", "turns": [{"text": "omit"}]}], "nextCursor": "page-2"}
            return {"data": [{"id": "old"}], "nextCursor": None}
        process = self.fake(handler)
        self.assertEqual(bridge.list_recent_threads(2), [{"id": "new"}, {"id": "old"}])
        self.assert_read_only(process)

    def test_request_timeout_closes_and_reaps_process(self):
        process = self.fake(lambda _message: None, stubborn=True)
        with patch.dict(os.environ, {"TASK_TRACE_CODEX_TIMEOUT": "0.03"}):
            with self.assertRaises(bridge.BridgeTimeout):
                bridge.inspect_hooks()
        self.assertIn(signal.SIGTERM, process.signals)
        self.assertIn(signal.SIGKILL, process.signals)
        self.assert_read_only(process)

    def test_initialize_timeout_also_cleans_up(self):
        process = self.fake(initialize=False)
        with self.assertRaises(bridge.BridgeTimeout):
            bridge.AppServerClient(timeout=0.03)
        self.assertTrue(process.stdin.closed)
        self.assertTrue(process.stdout.closed)
        self.assertEqual(len(process.sent), 1)

    def test_eof_fails_promptly(self):
        process = self.fake()
        def handler(_message):
            process.stdout.lines.put("")
            return None
        process.handler = handler
        with self.assertRaisesRegex(bridge.BridgeError, "exited"):
            bridge.inspect_hooks()
        self.assert_read_only(process)

    def test_notifications_and_server_requests_do_not_trigger_actions(self):
        process = self.fake()
        def handler(message):
            process.stdout.put({"method": "some/notification", "params": {}})
            process.stdout.put({"method": "item/commandExecution/requestApproval", "id": "host-1", "params": {}})
            return {"data": []}
        process.handler = handler
        self.assertEqual(bridge.list_recent_threads(), [])
        rejection = next(message for message in process.sent if message.get("id") == "host-1")
        self.assertEqual(rejection["error"]["code"], -32601)
        self.assert_read_only(process)

    def test_mutations_are_rejected_before_sending(self):
        process = self.fake()
        with bridge.AppServerClient() as client:
            with self.assertRaises(ValueError):
                client.request("thread/resume", {"threadId": "synthetic"})
        self.assertEqual(len(process.sent), 2)
        self.assert_read_only(process)

    def test_bad_arguments_do_not_start_a_process(self):
        with patch.object(bridge.subprocess, "Popen") as popen:
            for value in [0, -1, True, 1001, "2"]:
                with self.assertRaises(ValueError):
                    bridge.list_recent_threads(value)
            with self.assertRaises(ValueError):
                bridge.read_history("")
            with self.assertRaises(ValueError):
                bridge.AppServerClient(timeout=float("nan"))
            popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
