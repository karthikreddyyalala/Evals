import json
import unittest
from pathlib import Path

from ky_evals.calibration import calibrate


def cases(*pairs):
    return [
        {"case_id": str(i), "human": human, "judge": judge}
        for i, (human, judge) in enumerate(pairs)
    ]


class CalibrationTests(unittest.TestCase):
    def test_fixture_with_both_error_types(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "judgments.jsonl"
        result = calibrate([json.loads(line) for line in path.read_text().splitlines()])
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertEqual([result[key] for key in ("tp", "tn", "fp", "fn")], [1, 3, 2, 1])
        self.assertEqual(result["missed_failure_ids"], ["case-2"])
        self.assertEqual(result["failure_precision"], 1 / 3)
        self.assertEqual(result["failure_recall"], 1 / 2)
        self.assertEqual(result["agreement"], 4 / 7)
        # Observed 28/49, chance agreement (2*3 + 5*4)/49.
        self.assertAlmostEqual(result["cohen_kappa"], 2 / 23)
        low, high = result["failure_recall_wilson_95"]
        self.assertAlmostEqual(low, 0.0945312)
        self.assertAlmostEqual(high, 0.9054688)

    def test_high_agreement_can_hide_missed_failures(self):
        result = calibrate(cases(*([("pass", "pass")] * 99), ("fail", "pass")))
        self.assertEqual(result["agreement"], 0.99)
        self.assertEqual(result["cohen_kappa"], 0)
        self.assertEqual(result["failure_recall"], 0)
        self.assertIsNone(result["failure_precision"])
        low, high = result["failure_recall_wilson_95"]
        self.assertEqual(low, 0)
        self.assertAlmostEqual(high, 0.7934507)

    def test_no_failures(self):
        result = calibrate(cases(("pass", "pass")))
        for key in ("cohen_kappa", "failure_recall", "failure_precision", "failure_recall_wilson_95"):
            self.assertIsNone(result[key])

    def test_perfect_and_opposite(self):
        good = calibrate(cases(("pass", "pass"), ("fail", "fail")))
        self.assertEqual(good["cohen_kappa"], 1)
        self.assertEqual(good["failure_recall_wilson_95"][1], 1)
        bad = calibrate(cases(("pass", "fail"), ("fail", "pass")))
        self.assertEqual(bad["cohen_kappa"], -1)

    def test_reject_bad_schema_and_ids(self):
        row = cases(("pass", "pass"))[0]
        for records in ([], None, [1], [row, row], [{}], [dict(row, extra=True)],
                        [dict(row, case_id=" ")], [dict(row, case_id=1)],
                        [dict(row, human=[])], [dict(row, judge="FAIL")]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                calibrate(records)
