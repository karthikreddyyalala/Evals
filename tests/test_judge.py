import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ky_evals.judge import judge_answers, human_template, calibrate_answers, compare_answers

RUBRIC = [
    dict(id="correctness", criterion="Match the reviewed reference answer.", evidence="reference"),
    dict(id="groundedness", criterion="Support material claims using provided passages.", evidence="context"),
]
CASES = [dict(case_id="a", corpus="v1", question="When?", answer="30 days",
              reference="30 days", context=[dict(id="p1", text="Returns within 30 days.")])]


def complete(prompt):
    p = json.loads(prompt)
    return json.dumps(dict(verdict="pass", rationale="Supported",
                           evidence_ids=["p1"] if p["criterion"]["evidence"] == "context" else []))


class JudgeTests(unittest.TestCase):
    def run_judge(self, cases=CASES, callback=complete, rubric=RUBRIC, judge_id="model-v1"):
        return judge_answers(cases, rubric, callback, judge_id)

    def test_evidence_and_identity(self):
        rows = self.run_judge()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["evidence_ids"], ["p1"])
        self.assertEqual(rows, self.run_judge())
        changed = self.run_judge([dict(CASES[0], answer="60 days")])
        self.assertNotEqual(rows[0]["case_sha256"], changed[0]["case_sha256"])
        self.assertEqual(rows[0]["problem_sha256"], changed[0]["problem_sha256"])
        self.assertNotEqual(rows[0]["rubric_sha256"],
                            self.run_judge(rubric=RUBRIC[::-1])[0]["rubric_sha256"])

    def test_missing_evidence_abstains_without_model_call(self):
        cases = [dict(CASES[0], reference=None, context=[])]
        rows = self.run_judge(cases, lambda _: self.fail("should not call"))
        self.assertEqual([r["verdict"] for r in rows], ["abstain", "abstain"])
        self.assertEqual([r["status"] for r in rows], ["missing_evidence"] * 2)

    def test_malformed_model_response_rejected(self):
        for raw in ("not JSON", "[]", '{"verdict":"pass","verdict":"fail","rationale":"x","evidence_ids":[]}',
                    json.dumps(dict(verdict="maybe", rationale="x", evidence_ids=[])),
                    json.dumps(dict(verdict="pass", rationale="x", evidence_ids=["invented"])),
                    json.dumps(dict(verdict="pass", rationale="x", evidence_ids=[])),
                    json.dumps(dict(verdict="pass", rationale=" ", evidence_ids=[]))):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.run_judge(callback=lambda _: raw)

    def test_empty_answer_can_be_evaluated(self):
        cases = [dict(CASES[0], answer="")]
        rows = self.run_judge(cases, lambda _: json.dumps(
            dict(verdict="fail", rationale="No answer", evidence_ids=[])))
        self.assertEqual([r["verdict"] for r in rows], ["fail", "fail"])

    def test_validation_before_callback(self):
        for cases in ([], CASES * 2, [dict(CASES[0], context=[dict(id="p1", text="x")] * 2)],
                      [dict(CASES[0], reference=1)], [dict(CASES[0], answer=None)]):
            with self.subTest(cases=cases), self.assertRaises(ValueError):
                self.run_judge(cases, lambda _: self.fail("should validate first"))
        with self.assertRaises(ValueError):
            self.run_judge(rubric=RUBRIC * 2, callback=lambda _: self.fail("invalid rubric"))

    def test_human_calibration_coverage(self):
        rows = self.run_judge()
        human = human_template(rows)
        self.assertTrue(all(r["human"] is None for r in human))
        human[0]["human"] = "fail"
        out = calibrate_answers(human, rows)
        self.assertEqual(out["correctness"]["metrics"]["fn"], 1)
        self.assertEqual(out["groundedness"]["coverage"], 0)
        self.assertIsNone(out["groundedness"]["metrics"])
        for wrong in (human[:1], [dict(human[0], case_sha256="0"*64), human[1]]):
            with self.assertRaises(ValueError):
                calibrate_answers(wrong, rows)

    def test_comparison_keeps_regressions_and_abstentions(self):
        base = self.run_judge()
        candidate = self.run_judge([dict(CASES[0], answer="60 days")],
            lambda p: json.dumps(dict(verdict="fail" if json.loads(p)["criterion"]["id"] == "correctness" else "abstain",
                                      rationale="Not supported", evidence_ids=[])))
        report = compare_answers(base, candidate)
        self.assertEqual(report["correctness"]["regressions"], ["a"])
        self.assertEqual(report["groundedness"]["coverage"], 0)
        self.assertEqual(report["groundedness"]["unscored"], ["a"])
        with self.assertRaises(ValueError):
            compare_answers(base, self.run_judge([dict(CASES[0], question="Changed?")]))
        with self.assertRaises(ValueError):
            compare_answers(base, self.run_judge(judge_id="different"))

    def test_cli(self):
        cmd = [sys.executable, "-m", "ky_evals"]
        judge = subprocess.run(cmd + ["judge", "examples/answer_cases.jsonl", "--rubric",
                                      "examples/answer_rubric.json", "--adapter",
                                      "examples.answer_judge:complete", "--judge-id", "fixture-v1"],
                               capture_output=True, check=True)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "judgments.jsonl")
            path.write_bytes(judge.stdout)
            human = subprocess.run(cmd + ["judge-review", str(path)], capture_output=True, check=True)
            rows = [json.loads(line) for line in human.stdout.splitlines()]
            self.assertEqual(len(rows), 4)
            self.assertTrue(all(r["human"] is None for r in rows))
            report = subprocess.run(cmd + ["judge-compare", str(path), str(path)],
                                    capture_output=True, check=True)
            self.assertEqual(json.loads(report.stdout)["correctness"]["regressions"], [])
