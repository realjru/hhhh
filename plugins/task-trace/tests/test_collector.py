import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))
import collector
from events import EventStore


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.project = self.directory / "project"
        self.project.mkdir()
        self.data = self.directory / "data"
        self.payload = {"hook_event_name": "UserPromptSubmit", "session_id": "session", "thread_id": "thread", "turn_id": "turn", "cwd": str(self.project), "prompt": "真实输入"}
        self.config = {"enabled": True, "scope": "projects", "roots": [str(self.project)]}

    def collect(self, payload=None, config=None, environ=None):
        return collector.collect(payload or self.payload, data_dir=self.data,
                                 config=self.config if config is None else config,
                                 environ={} if environ is None else environ)

    def test_internal_process_is_ignored_before_reading_config_or_creating_files(self):
        result = collector.collect(self.payload, data_dir=self.data, environ={"TASK_TRACE_INTERNAL": "1"})
        self.assertEqual(result, {"captured": False, "reason": "internal_process"})
        self.assertFalse(self.data.exists())

    def test_disabled_and_outside_scope_do_not_capture(self):
        self.assertEqual(self.collect(config={"enabled": False, "scope": "all"})["reason"], "capture_disabled")
        outside = dict(self.payload, cwd=str(self.directory / "project-neighbor"))
        self.assertEqual(self.collect(outside)["reason"], "outside_project_scope")
        self.assertFalse(self.data.exists())

    def test_project_descendants_are_allowed_but_symlink_escape_is_not(self):
        child = self.project / "src"
        child.mkdir()
        self.assertTrue(self.collect(dict(self.payload, cwd=str(child)))["captured"])
        outside = self.directory / "outside"
        outside.mkdir()
        escape = self.project / "escape"
        escape.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.collect(dict(self.payload, cwd=str(escape)))["reason"], "outside_project_scope")

    def test_all_scope_captures_other_projects_without_models_or_database_locking(self):
        config = {"enabled": True, "scope": "all", "roots": []}
        payload = dict(self.payload, cwd=str(self.directory / "other"))
        result = self.collect(payload, config=config)
        self.assertTrue(result["captured"])
        self.assertFalse((self.data / "task-trace.sqlite3").exists())
        events = EventStore(self.data)
        events.process_pending()
        # Once processed, the event keeps its identifiers; the text lives with the turn (Settings: history).
        self.assertEqual(events.list_events()[0]["payload"], {k: v for k, v in payload.items() if k != "prompt"})

    def test_repeated_capture_is_idempotent_in_spool(self):
        self.assertFalse(self.collect()["duplicate"])
        self.assertTrue(self.collect()["duplicate"])
        self.assertEqual(len(list((self.data / "hook-spool").glob("hook_*.json"))), 1)

    def test_default_config_uses_shared_settings_module(self):
        settings = mock.Mock()
        settings.read_settings.return_value = {"capture": {"enabled": False, "scope": "all", "roots": []}}
        with mock.patch.dict(sys.modules, {"settings": settings}):
            result = collector.collect(self.payload, data_dir=self.data, environ={})
        self.assertEqual(result["reason"], "capture_disabled")
        settings.read_settings.assert_called_once_with(self.data)

    def test_hook_main_emits_only_harmless_json_even_on_invalid_input(self):
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["collector.py"]), mock.patch.object(sys, "stdin", io.StringIO("invalid")), mock.patch.object(sys, "stdout", output), mock.patch.object(sys, "stderr", errors), mock.patch.dict(os.environ, {"TASK_TRACE_INTERNAL": "0"}):
            self.assertEqual(collector.main(), 0)
        self.assertEqual(json.loads(output.getvalue()), {})
        self.assertIn("capture failed", errors.getvalue())

    def test_internal_cli_has_no_side_effects_and_does_not_block(self):
        environment = dict(os.environ, TASK_TRACE_INTERNAL="1", TASK_TRACE_DATA_DIR=str(self.data))
        completed = subprocess.run([sys.executable, str(PLUGIN_DIR / "collector.py")], input="invalid input ignored", text=True, capture_output=True, env=environment, timeout=3, check=True)
        self.assertEqual(json.loads(completed.stdout), {})
        self.assertEqual(completed.stderr, "")
        self.assertFalse(self.data.exists())

    def test_cursor_internal_prompt_has_valid_pass_through_output_without_capture(self):
        environment = dict(os.environ, TASK_TRACE_INTERNAL="1", TASK_TRACE_DATA_DIR=str(self.data))
        payload = {"hook_event_name": "beforeSubmitPrompt", "conversation_id": "cursor", "generation_id": "g", "prompt": "ignored"}
        completed = subprocess.run([sys.executable, str(PLUGIN_DIR / "collector.py"), "--harness", "cursor"],
                                   input=json.dumps(payload), text=True, capture_output=True, env=environment, timeout=3, check=True)
        self.assertEqual(json.loads(completed.stdout), {"continue": True})
        self.assertFalse(self.data.exists())

    def test_bundled_hooks_are_advisory_commands_without_trust_changes(self):
        manifest = json.loads((PLUGIN_DIR / "hooks" / "hooks.json").read_text())
        for name, groups in manifest["hooks"].items():
            for group in groups:
                for hook in group["hooks"]:
                    self.assertEqual(hook["type"], "command")
                    self.assertIn("collector.py", hook["command"])
                    self.assertNotIn("bypass", hook["command"])
                    self.assertLessEqual(hook["timeout"], 3)
                    self.assertNotIn("async", hook)


if __name__ == "__main__":
    unittest.main()
