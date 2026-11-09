import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("configure_harness", ROOT / "scripts/configure-harness.py")
configurator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configurator)


class HarnessConfigTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_preview_does_not_create_any_files_and_only_outputs_owned_definitions(self):
        path = self.directory / "nested/settings.json"
        result = configurator.configure(path, "claude-code")
        self.assertFalse(path.parent.exists())
        self.assertFalse(result["applied"])
        self.assertIn("--harness claude-code", result["hooks"]["Stop"][0]["hooks"][0]["command"])
        self.assertNotIn("Interrupt", result["hooks"])

    def test_all_json_harnesses_preserve_unrelated_settings_backup_and_are_idempotent(self):
        for harness in ("codex", "claude-code", "cursor", "gemini-cli"):
            with self.subTest(harness=harness):
                path = self.directory / (harness + ".json")
                other = {"type": "command", "command": "echo preserve"}
                event = "stop" if harness == "cursor" else "Stop"
                original = {"private_setting": "do-not-print", "hooks": {event: [other] if harness == "cursor" else [{"matcher": "safe", "hooks": [other]}]}}
                raw = json.dumps(original, indent=4) + "\n"
                path.write_text(raw)
                path.chmod(0o640)
                result = configurator.configure(path, harness, apply=True)
                self.assertEqual(Path(result["backup"]).read_text(), raw)
                installed = json.loads(path.read_text())
                self.assertEqual(installed["private_setting"], original["private_setting"])
                self.assertEqual(installed["hooks"][event][0], original["hooks"][event][0])
                self.assertNotIn("private_setting", result)
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)
                before = path.read_bytes()
                again = configurator.configure(path, harness, apply=True)
                self.assertFalse(again["changed"])
                self.assertIsNone(again["backup"])
                self.assertEqual(path.read_bytes(), before)

    def test_existing_codex_definition_does_not_change_command_or_trust(self):
        path = self.directory / "hooks.json"
        desired = configurator.definitions("codex")
        original = {"hooks": desired, "trust": "untouched"}
        raw = json.dumps(original, indent=3)
        path.write_text(raw)
        result = configurator.configure(path, "codex", apply=True)
        self.assertFalse(result["changed"])
        self.assertEqual(path.read_text(), raw)
        self.assertNotIn("--harness", desired["Stop"][0]["hooks"][0]["command"])

    def test_malformed_configuration_is_not_replaced(self):
        path = self.directory / "hooks.json"
        for raw in ("{bad", '{"hooks":[]}', '{"hooks":{"Stop":true}}'):
            path.write_text(raw)
            with self.assertRaises(ValueError):
                configurator.configure(path, "codex", apply=True)
            self.assertEqual(path.read_text(), raw)
            self.assertEqual(list(self.directory.glob("*backup*")), [])

    def test_config_symlink_is_not_replaced(self):
        target = self.directory / "actual.json"
        target.write_text("{}")
        link = self.directory / "symlink.json"
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            configurator.configure(link, "codex", apply=True)
        self.assertEqual(target.read_text(), "{}")

    def test_project_paths_and_opencode_environment_paths(self):
        root = self.directory / "project"
        expected = {"codex": ".codex/hooks.json", "claude-code": ".claude/settings.json",
                    "cursor": ".cursor/hooks.json", "gemini-cli": ".gemini/settings.json",
                    "opencode": ".opencode/plugins/task-trace.js"}
        for harness, relative in expected.items():
            self.assertEqual(configurator.default_config(harness, "project", root), root.resolve() / relative)
        custom = self.directory / "custom"
        self.assertEqual(configurator.default_config("opencode", environ={"OPENCODE_CONFIG_DIR": str(custom)}), custom / "plugins/task-trace.js")
        self.assertEqual(configurator.default_config("opencode", environ={"XDG_CONFIG_HOME": str(custom)}), custom / "opencode/plugins/task-trace.js")

    def test_opencode_plugin_is_generated_safely_and_not_replaced_if_unowned(self):
        path = self.directory / "plugins/task-trace.js"
        preview = configurator.configure(path, "opencode")
        self.assertFalse(path.exists())
        self.assertIn("collector.py", preview["plugin_config"]["collector"])
        configurator.configure(path, "opencode", apply=True)
        content = path.read_text()
        self.assertIn("/* TASK_TRACE_CONFIG */", content)
        self.assertIn('"collector": "', content)
        again = configurator.configure(path, "opencode", apply=True)
        self.assertFalse(again["changed"])
        path.write_text("export const unrelated = {};\n")
        with self.assertRaises(ValueError):
            configurator.configure(path, "opencode", apply=True)
        self.assertEqual(path.read_text(), "export const unrelated = {};\n")

    def test_custom_harness_can_use_documented_cursor_format(self):
        desired = configurator.definitions("team-cursor", format="cursor")
        command = desired["beforeSubmitPrompt"][0]["command"]
        self.assertIn("--harness team-cursor --format cursor", command)


if __name__ == "__main__":
    unittest.main()
