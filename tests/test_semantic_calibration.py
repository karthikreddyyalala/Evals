from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ky_evals.pipeline import templates
from ky_evals.semantic import assess
from ky_evals.semantic_calibration import main
from tests.test_providers import fixture


class SemanticCalibrationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "report.json"
        self.labels = self.path.with_name("labels.json")
        plan, gold, _ = fixture()
        _, actual = templates(plan)
        actual["cases"] = dict.fromkeys(gold["cases"], "candidate")
        verdicts = iter(["pass", "abstain"])

        def judge(prompt):
            return json.dumps(dict(verdict=next(verdicts), rationale="private", evidence_ids=[]))

        self.report = assess(plan, gold, actual, judge, "demo", 2)
        self.path.write_text(json.dumps(self.report), encoding="utf8")

    def invoke(self, *paths):
        with redirect_stdout(StringIO()) as out:
            main([str(self.path), *map(str, paths)])
        return json.loads(out.getvalue())

    def test_blind_export_and_missed_failure(self):
        labels = self.invoke()
        self.assertEqual(labels, self.report["labels"])
        self.assertNotIn("private", json.dumps(labels))
        labels[0]["human"] = "fail"
        labels[1]["human"] = "pass"
        self.labels.write_text(json.dumps(labels[::-1]), encoding="utf8")
        result = self.invoke(self.labels)
        self.assertEqual(result["judge_id"], "demo")
        row = result["criteria"]["equivalence"]
        self.assertEqual(row["coverage"], 0.5)
        self.assertEqual(row["metrics"]["missed_failure_ids"], [labels[0]["case_id"]])
        self.assertEqual(row["unscored"], [labels[1]["case_id"]])

    def test_reject_mismatched_label_and_invalid_report(self):
        labels = self.invoke()
        labels[0]["case_sha256"] = "0" * 64
        self.labels.write_text(json.dumps(labels), encoding="utf8")
        for report, args in ((self.report, [self.labels]), (dict(self.report, schema_version=True), []), ({}, [])):
            self.path.write_text(json.dumps(report), encoding="utf8")
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                self.invoke(*args)
            self.assertEqual(exc.exception.code, 2)
