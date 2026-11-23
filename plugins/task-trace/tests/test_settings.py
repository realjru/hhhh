import concurrent.futures
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock


PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))
from settings import DEFAULTS, read_settings, update_settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="task-trace-settings-test-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_defaults_enable_all_projects_and_are_returned_as_independent_copies(self):
        first = read_settings(self.directory)
        self.assertEqual(first, {"capture": {"enabled": True, "scope": "all", "roots": [], "history": "prompts"},
                                "ai": {"enabled": True, "title_mode": "ai", "summary_mode": "harness", "background_runner": "auto", "scope": "all", "language": ""}})
        first["capture"]["roots"].append("/must-not-leak")
        first["ai"]["enabled"] = False
        self.assertEqual(read_settings(self.directory), DEFAULTS)
        self.assertEqual(DEFAULTS["capture"]["roots"], [])

    def test_partial_updates_preserve_other_settings_and_normalize_unique_roots(self):
        root = self.directory / "project"
        expected_root = str(root.resolve())
        result = update_settings({"capture": {"scope": "projects", "roots": [str(root), str(root / ".." / "project")]}}, self.directory)
        self.assertEqual(result["capture"]["roots"], [expected_root])
        result = update_settings({"ai": {"enabled": False}}, self.directory)
        self.assertFalse(result["ai"]["enabled"])
        self.assertTrue(result["capture"]["enabled"])
        self.assertEqual(result["capture"]["scope"], "projects")
        self.assertEqual(result["capture"]["roots"], [expected_root])
        self.assertEqual(read_settings(self.directory), result)
        expanded = update_settings({"capture": {"roots": ["~/task-trace-test-project"]}}, self.directory)
        self.assertEqual(expanded["capture"]["roots"], [str((Path.home() / "task-trace-test-project").resolve())])

    def test_invalid_scope_roots_and_unknown_fields_leave_existing_file_unchanged(self):
        update_settings({"ai": {"enabled": False}}, self.directory)
        target = self.directory / "settings.json"
        before = target.read_bytes()
        invalid = [
            {"capture": {"scope": "somewhere"}}, {"capture": {"roots": ["relative/path"]}},
            {"capture": {"roots": [""]}}, {"capture": {"roots": [17]}},
            {"capture": {"roots": "not-an-array"}}, {"capture": {"roots": ["/tmp"] * 101}},
            {"capture": {"enabled": 1}}, {"ai": {"enabled": "true"}},
            {"capture": {"configured": True}}, {"ai": {"unknown": True}},
            {"ai": {"title_mode": "manual"}}, {"ai": {"title_mode": None}},
            {"ai": {"summary_mode": "automatic"}}, {"ai": {"summary_mode": False}},
            {"unknown": {}}, {"capture": None}, [],
        ]
        for changes in invalid:
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    update_settings(changes, self.directory)
                self.assertEqual(target.read_bytes(), before)

    def test_concurrent_partial_updates_merge_instead_of_overwriting_other_writers(self):
        barrier = threading.Barrier(6)
        updates = [
            {"capture": {"enabled": False}},
            {"capture": {"scope": "projects"}},
            {"capture": {"roots": [str(self.directory / "project")]}},
            {"ai": {"enabled": False}},
            {"ai": {"title_mode": "session"}},
            {"ai": {"summary_mode": "background", "background_runner": "auto", "scope": "all", "language": ""}},
        ]

        def write(changes):
            barrier.wait(timeout=5)
            return update_settings(changes, self.directory)

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(write, updates))
        self.assertEqual(read_settings(self.directory), {
            "capture": {"enabled": False, "scope": "projects", "roots": [str((self.directory / "project").resolve())], "history": "prompts"},
            "ai": {"enabled": False, "title_mode": "session", "summary_mode": "background", "background_runner": "auto", "scope": "all", "language": ""},
        })

    def test_legacy_settings_receive_new_defaults_without_rewriting_the_file(self):
        target = self.directory / "settings.json"
        original = '{"capture":{"enabled":false,"scope":"all","roots":[]},"ai":{"enabled":false}}'
        target.write_text(original, encoding="utf-8")
        result = read_settings(self.directory)
        self.assertEqual(result["ai"], {"enabled": False, "title_mode": "ai", "summary_mode": "harness", "background_runner": "auto", "scope": "all", "language": ""})
        self.assertFalse(result["capture"]["enabled"])
        self.assertEqual(target.read_text(encoding="utf-8"), original)

    def test_modes_round_trip_and_other_partial_changes_preserve_them(self):
        update_settings({"ai": {"title_mode": "session", "summary_mode": "background", "background_runner": "auto", "scope": "all", "language": ""}}, self.directory)
        result = update_settings({"capture": {"enabled": False}, "ai": {"enabled": False}}, self.directory)
        self.assertEqual(result["ai"], {"enabled": False, "title_mode": "session", "summary_mode": "background", "background_runner": "auto", "scope": "all", "language": ""})
        result = update_settings({"ai": {"title_mode": "ai", "summary_mode": "harness", "background_runner": "auto", "scope": "all", "language": ""}}, self.directory)
        self.assertEqual(read_settings(self.directory), result)
        self.assertFalse(result["ai"]["enabled"])

    def test_readers_never_observe_a_partial_settings_file_or_mixed_write(self):
        update_settings({}, self.directory)
        stop = threading.Event()
        started = threading.Barrier(3)

        def read_many():
            started.wait(timeout=5)
            observations = 0
            while not stop.is_set():
                value = read_settings(self.directory)
                self.assertEqual(value["capture"]["enabled"], value["ai"]["enabled"])
                observations += 1
            return observations

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            readers = [pool.submit(read_many) for _ in range(2)]
            started.wait(timeout=5)
            try:
                for index in range(30):
                    flag = bool(index % 2)
                    update_settings({"capture": {"enabled": flag}, "ai": {"enabled": flag}}, self.directory)
            finally:
                stop.set()
            self.assertGreater(sum(reader.result(timeout=5) for reader in readers), 0)

    def test_failed_atomic_replace_keeps_previous_file_and_cleans_temporary_file(self):
        expected = update_settings({"capture": {"enabled": False}}, self.directory)
        target = self.directory / "settings.json"
        before = target.read_bytes()
        with mock.patch("settings.os.replace", side_effect=OSError("simulated disk failure")):
            with self.assertRaisesRegex(OSError, "disk failure"):
                update_settings({"ai": {"enabled": False}}, self.directory)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(read_settings(self.directory), expected)
        self.assertEqual(list(self.directory.glob("settings-*")), [])

    def test_corrupt_settings_are_not_silently_reset_by_a_write(self):
        target = self.directory / "settings.json"
        target.write_text('{"capture":', encoding="utf-8")
        with self.assertRaises(json.JSONDecodeError):
            update_settings({"ai": {"enabled": False}}, self.directory)
        self.assertEqual(target.read_text(encoding="utf-8"), '{"capture":')


if __name__ == "__main__":
    unittest.main()
