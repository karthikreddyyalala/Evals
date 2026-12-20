import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ky_evals.uncertainty import paired_uncertainty


def fixture(deltas, groups=None):
    rows = [dict(case_id=str(i), baseline=dict(status="ok", recall=max(0, -d)),
                 candidate=dict(status="ok", recall=max(0, d))) for i, d in enumerate(deltas)]
    report = dict(rows=rows, plan=dict(metrics=["recall"]))
    families = [dict(case_id=str(i), family=str(i) if groups is None else groups[i])
                for i in range(len(rows))]
    return report, families


class UncertaintyTests(unittest.TestCase):
    def test_constant_delta(self):
        report, groups = fixture([0.25] * 10)
        result = paired_uncertainty(report, groups, samples=200, seed=42)
        self.assertEqual(result["metrics"]["recall"]["mean_family_delta"], .25)
        self.assertEqual(result["metrics"]["recall"]["interval_95"], [.25, .25])
        self.assertEqual(result["families"], 10)
        self.assertEqual(result["status"], "estimated")

    def test_equal_family_weight_and_small_sample(self):
        report, groups = fixture([1, 1, -1], ["same", "same", "other"])
        result = paired_uncertainty(report, groups)
        self.assertEqual(result["metrics"]["recall"]["mean_family_delta"], 0)
        self.assertEqual(result["status"], "too_few_families")
        self.assertIsNone(result["metrics"]["recall"]["interval_95"])

    def test_determinism_and_bounds(self):
        report, groups = fixture([1, -1] * 10)
        a = paired_uncertainty(report, groups, samples=200, seed=5)
        b = paired_uncertainty(dict(report, rows=report["rows"][::-1]), groups[::-1],
                               samples=200, seed=5)
        self.assertEqual(a, b)
        low, high = a["metrics"]["recall"]["interval_95"]
        self.assertLess(low, 0)
        self.assertGreater(high, 0)
        self.assertGreaterEqual(low, -1)
        self.assertLessEqual(high, 1)

    def test_incomplete_blocks_all_intervals_and_partial_family(self):
        report, groups = fixture([.5] * 12, ["same", "same"] + [str(i) for i in range(10)])
        report["rows"][0]["baseline"] = dict(status="insufficient_evidence")
        result = paired_uncertainty(report, groups)
        self.assertEqual(result["status"], "incomplete_coverage")
        self.assertEqual(result["incomplete_families"], ["same"])
        self.assertEqual(result["complete_families"], 10)
        self.assertIsNone(result["metrics"]["recall"]["interval_95"])

    def test_invalid_schema(self):
        report, groups = fixture([.5] * 10)
        for bad in (groups[:-1], groups + groups[:1], [dict(groups[0], family=" ")] + groups[1:]):
            with self.assertRaises(ValueError):
                paired_uncertainty(report, bad)
        for bad in (True, 0, 100001):
            with self.assertRaises(ValueError):
                paired_uncertainty(report, groups, samples=bad)
        report["rows"][0]["baseline"]["recall"] = float("nan")
        with self.assertRaises(ValueError):
            paired_uncertainty(report, groups)

    def test_cli(self):
        report, groups = fixture([.5] * 10)
        with tempfile.TemporaryDirectory() as directory:
            path, mapping = Path(directory, "report.json"), Path(directory, "families.jsonl")
            path.write_text(json.dumps(report))
            mapping.write_text("\n".join(map(json.dumps, groups)))
            result = subprocess.run([sys.executable, "-m", "ky_evals.uncertainty", str(path),
                                     str(mapping), "--samples", "200"], capture_output=True, check=True)
            self.assertEqual(json.loads(result.stdout)["status"], "estimated")
