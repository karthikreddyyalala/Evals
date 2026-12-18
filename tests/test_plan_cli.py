import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class EvidencePlans(unittest.TestCase):
    def invoke(self, *args):
        return subprocess.run([sys.executable, "-m", "ky_evals", *args],
                              text=True, capture_output=True)

    def draft(self, *args):
        return self.invoke("plan", "--goal", "Support articles", "--k", "3",
                           "--dimension", "coverage", *args)

    def replay(self, plan):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "plan.json")
            path.write_text(json.dumps(plan), encoding="utf8")
            return self.invoke("run", path, "examples/cases.jsonl",
                               "examples/base.jsonl", "examples/new.jsonl")

    def test_select_only_requested_metrics(self):
        result = self.draft("--evidence", "ranked_ids", "--evidence", "complete_labels")
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual(plan["metrics"], ["recall"])
        self.assertIn("source", plan["definitions"]["recall"])
        run = self.replay(plan)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["means"]["baseline"], {"recall": 0.75})
        self.assertNotIn("precision", report["rows"][0]["candidate"])
        self.assertEqual(report["regressions"], {"recall": ["refund"]})
        plan["definitions"]["recall"]["version"] = "unknown"
        self.assertEqual(self.replay(plan).returncode, 2)

    def test_incomplete_request_never_runs_a_partial_suite(self):
        for options, blocked in [
            ([], "coverage"),
            (["--evidence", "ranked_ids", "--evidence", "complete_labels",
              "--dimension", "faithfulness"], "faithfulness")
        ]:
            with self.subTest(blocked=blocked):
                result = self.draft(*options)
                self.assertEqual(result.returncode, 0, result.stderr)
                plan = json.loads(result.stdout)
                self.assertIn(blocked, plan["blocked"])
                run = self.replay(plan)
                self.assertEqual(run.returncode, 2)
                self.assertIn("blocked", run.stderr)

    def test_evidence_alone_does_not_default_to_all_metrics(self):
        result = self.invoke("plan", "--goal", "x", "--k", "3", "--evidence", "ranked_ids")
        self.assertEqual(result.returncode, 2)
        self.assertIn("dimension", result.stderr)
