import json
import subprocess
import sys
import unittest
from itertools import permutations

from examples.benchmark import benchmark
from ky_evals.diagnose import diagnose


def example(before, after, labels=("A",), metrics=("recall", "rr", "ndcg")):
    key = dict(case_id="q", corpus="v1")
    return diagnose([dict(key, relevant=None if labels is None else list(labels))],
                    [dict(key, ranked=before)], [dict(key, ranked=after)], 2, metrics=metrics)


class DiagnoseTests(unittest.TestCase):
    def test_dropped_below_cutoff(self):
        row = example(["A"], ["X", "Y", "A"])["failures"][0]
        self.assertEqual(row["changes"], [dict(document="A", before=1, after=3, kind="below_cutoff")])
        self.assertEqual(row["drops"]["recall"], 1)

    def test_missing_is_distinct_from_lower_rank(self):
        row = example(["A"], [])["failures"][0]
        self.assertEqual(row["changes"][0]["kind"], "absent_from_results")
        self.assertIsNone(row["changes"][0]["after"])

    def test_order_only_depends_on_selected_metric(self):
        self.assertEqual(example(["A"], ["X", "A"], metrics=["recall"])["failures"], [])
        row = example(["A"], ["X", "A"])["failures"][0]
        self.assertEqual(row["changes"][0]["kind"], "lower_in_top_k")
        self.assertEqual(row["drops"]["rr"], .5)

    def test_gains_and_losses_together(self):
        row = example(["A","X"], ["X","B"], ["A","B"])["failures"][0]
        self.assertEqual(row["gained"], ["B"])
        self.assertNotIn("recall", row["drops"])

    def test_unscored(self):
        for labels in (None, []):
            report = example([], [], labels)
            self.assertEqual(report["scored"], 0)
            self.assertEqual(report["failures"], [])
            self.assertEqual(len(report["excluded"]), 1)

    def test_bad_inputs(self):
        for metrics in ([], ["rr","rr"], ["fake"]):
            with self.assertRaises(ValueError):
                example([], [], metrics=metrics)
        with self.assertRaises(ValueError):
            example(["A"], ["X","Y","Y"])

    def test_every_drop_has_document_evidence(self):
        for before in permutations("ABXY"):
            for after in permutations("ABXY"):
                for row in example(list(before), list(after), "AB")["failures"]:
                    self.assertTrue(row["changes"])

    def test_planted_defect_and_control(self):
        data = benchmark()
        runs = data["runs"]
        result = diagnose(data["cases"], runs["candidate"], runs["regression"], 3)
        self.assertEqual(result["affected_documents"], [
            {"document":"refund", "corpus":data["cases"][0]["corpus"],
             "cases":["refund-direct","refund-paraphrase"]}])
        self.assertEqual(len(result["failures"]), 2)
        self.assertFalse(diagnose(data["cases"], runs["candidate"], runs["candidate"], 3)["failures"])

    def test_cli(self):
        command = [sys.executable, "-m", "ky_evals.diagnose", "examples/suite.json",
                   "examples/cases.jsonl", "examples/base.jsonl", "examples/new.jsonl"]
        result = subprocess.run(command, capture_output=True, check=True)
        report = json.loads(result.stdout)
        self.assertEqual(report["failures"][0]["changes"][0]["document"], "F")
        self.assertEqual(len(report["sha256"]), 4)
        bad = subprocess.run(command[:-1]+["examples/cases.jsonl"], capture_output=True)
        self.assertEqual((bad.returncode, bad.stdout), (2, b""))
