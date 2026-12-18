import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class OfflineTest(unittest.TestCase):
    def invoke(self, *args):
        return subprocess.run([sys.executable, "-m", "ky_evals", *args],
                              text=True, capture_output=True)

    def test_plan_review_and_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "suite.json")
            plan = self.invoke("plan", "--k", "3", "--goal", "Find the policy")
            self.assertEqual(plan.returncode, 0, plan.stderr)
            self.assertEqual(json.loads(plan.stdout)["goal"], "Find the policy")
            path.write_text(plan.stdout, encoding="utf8")
            args = ("run", path, "examples/cases.jsonl", "examples/base.jsonl",
                    "examples/new.jsonl")
            run = self.invoke(*args)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["scored"], 2)
            self.assertEqual(report["total"], 3)
            self.assertEqual(report["rows"][0]["baseline"]["missing"], ["C"])
            self.assertEqual(report["means"]["delta"]["recall"], 0)
            self.assertEqual(report["regressions"]["recall"], ["refund"])
            self.assertEqual(len(report["sha256"]["cases"]), 64)
            self.assertEqual(self.invoke(*args).stdout, run.stdout)
            path.write_text('{"task":"invented"}', encoding="utf8")
            bad = self.invoke(*args)
            self.assertEqual(bad.returncode, 2)
            self.assertIn("plan", bad.stderr)
            self.assertNotIn("Traceback", bad.stderr)

    def test_invalid_cutoff(self):
        result = self.invoke("plan", "--goal", "x", "--k", "0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("positive", result.stderr)

    def test_precision_convention_is_visible(self):
        result = self.invoke("plan", "--goal", "retrieval", "--k", "3")
        self.assertIn("missing slots count as misses", json.loads(result.stdout)["precision_rule"])

    def test_jsonl_unicode_and_partial_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "suite.json")
            path.write_text(self.invoke("plan", "--goal", "docs", "--k", "3").stdout)
            labels = Path(folder, "labels")
            runs = Path(folder, "runs")
            for partial in (False, True):
                with self.subTest(partial=partial):
                    doc = "A" if partial else "A\u2028B"
                    case = dict(case_id="one", corpus="v1", relevant=[doc])
                    if partial:
                        case["complete"] = False
                    labels.write_text(json.dumps(case, ensure_ascii=False), encoding="utf8")
                    runs.write_text(json.dumps(dict(case_id="one", corpus="v1", ranked=[doc])))
                    result = self.invoke("run", path, labels, runs, runs)
                    if partial:
                        self.assertEqual(result.returncode, 2)
                        self.assertIn("complete", result.stderr)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(json.loads(result.stdout)["means"]["baseline"]["recall"], 1)
