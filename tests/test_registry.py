import json
import unittest

from ky_evals.metrics import score
from ky_evals.registry import METRICS, describe


class RegistryTests(unittest.TestCase):
    def test_matches_scored_metrics(self):
        self.assertEqual(METRICS, ("precision", "recall", "rr", "ndcg"))
        result = score(["A"], ["A"], 1)
        self.assertEqual(set(METRICS), result.keys() - {"status", "hits", "missing"})

    def test_definitions_are_portable_and_complete(self):
        for metric in METRICS:
            with self.subTest(metric=metric):
                info = describe(metric)
                self.assertEqual(json.loads(json.dumps(info)), info)
                for key in ("name", "definition", "limitations", "source", "version"):
                    self.assertTrue(info[key].strip())
                self.assertTrue(info["source"].startswith("https://"))

    def test_caller_cannot_change_future_reports(self):
        info = describe("precision")
        info["name"] = "corrupted"
        self.assertEqual(describe("precision")["name"], "Precision@K")

    def test_unsupported_metric(self):
        with self.assertRaisesRegex(ValueError, "unknown metric"):
            describe("accuracy")
