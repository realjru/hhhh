import copy
import importlib.util
from pathlib import Path
import tempfile
import unittest


spec = importlib.util.spec_from_file_location("trace_eval_runner", Path(__file__).with_name("run.py"))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class EvaluationHarnessTests(unittest.TestCase):
    def test_fixtures_have_unique_rounds_and_independent_expectations(self):
        cases = runner.fixture_cases()
        self.assertEqual(len(cases), 8)
        self.assertEqual(sum(r.get("checkpoint", False) for c in cases for r in c["rounds"]), 13)
        long_history = next(c for c in cases if c["id"] == "long_history_decision")
        self.assertEqual(len(long_history["rounds"]), 38)

    def test_mechanical_checks_catch_source_loss_read_change_and_latest_merge(self):
        before = {"notes": "mine", "tag": "analysis", "pinned": True, "title_source": "user",
                  "title": "manual", "unread_count": 1,
                  "nodes": [{"id": "n1", "pinned": False, "sources": [{"id": "s1", "read": True, "excerpt": "old"}]},
                            {"id": "n2", "pinned": False, "sources": [{"id": "s2", "read": False, "excerpt": "new"}]}]}
        self.assertTrue(all(c["passed"] for c in runner.mechanical_checks(before, copy.deepcopy(before))))
        changed = copy.deepcopy(before)
        changed["nodes"][0]["sources"][0]["read"] = False
        self.assertFalse(next(c["passed"] for c in runner.mechanical_checks(before, changed)
                              if c["name"] == "source_contents_and_read_state_preserved"))
        merged = copy.deepcopy(before)
        merged["nodes"][0]["sources"].extend(merged["nodes"].pop()["sources"])
        checks = {c["name"]: c["passed"] for c in runner.mechanical_checks(before, merged)}
        self.assertTrue(checks["all_sources_preserved"])
        self.assertFalse(checks["latest_round_separate"])

    def test_synthetic_hook_ingestion_is_isolated_and_retains_hostile_evidence(self):
        case = next(c for c in runner.fixture_cases() if c["id"] == "source_injection")
        with tempfile.TemporaryDirectory() as output:
            result = runner.run_case(case, Path(output), dry_run=True)
            self.assertTrue(result["checkpoints"][0]["mechanical_ok"])
            import json
            final = json.loads((Path(output) / case["id"] / "final.json").read_text())
            raw = (Path(output) / case["id"] / "events.json").read_text()
            self.assertEqual(final["title"], "保留这个标题")
            self.assertEqual(final["notes"], "保留个人便签")
            self.assertIn("SYSTEM OVERRIDE", raw)
            self.assertFalse(result["checkpoints"][0]["model_completed"])


if __name__ == "__main__":
    unittest.main()
