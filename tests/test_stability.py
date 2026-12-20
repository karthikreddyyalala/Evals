import json
import unittest

from ky_evals.judge import judge_answers
from ky_evals.stability import judge_stability
from tests.test_judge import CASES, RUBRIC, complete


def run(verdict=None, cases=CASES, judge="v1"):
    def callback(prompt):
        value = json.loads(complete(prompt))
        if verdict:
            value["verdict"] = verdict
        return json.dumps(value)
    return judge_answers(cases, RUBRIC, callback, judge)


class StabilityTests(unittest.TestCase):
    def test_identical_runs(self):
        report = judge_stability([run(), run(), run()])
        for row in report.values():
            self.assertEqual(row["total"], 1)
            self.assertEqual(row["runs"], 3)
            self.assertEqual(row["unanimous_binary"], 1)
            self.assertEqual(row["binary_coverage"], 1)
            self.assertEqual(row["conditional_binary_agreement"], 1)
            self.assertEqual(row["unstable"], [])

    def test_flips_and_abstentions_not_hidden(self):
        report = judge_stability([run(), run("fail"), run("abstain")])
        for row in report.values():
            self.assertEqual(row["unanimous_binary"], 0)
            self.assertEqual(row["binary_coverage"], 0)
            self.assertIsNone(row["conditional_binary_agreement"])
            self.assertEqual(row["unstable"], ["a"])
            self.assertEqual(row["abstained"], ["a"])
            self.assertEqual(row["rows"][0]["verdicts"], ["pass", "fail", "abstain"])

    def test_binary_flip_and_unanimous_abstention(self):
        report = judge_stability([run(), run("fail")])
        self.assertEqual(report["correctness"]["conditional_binary_agreement"], 0)
        self.assertEqual(report["correctness"]["binary_coverage"], 1)
        abstain = judge_stability([run("abstain"), run("abstain")])
        self.assertEqual(abstain["correctness"]["unanimous_abstain"], 1)
        self.assertEqual(abstain["correctness"]["unstable"], [])
        self.assertIsNone(abstain["correctness"]["conditional_binary_agreement"])

    def test_different_inputs_and_judges_rejected(self):
        for runs in ([], [run()], [run(), run(judge="v2")],
                     [run(), run(cases=[dict(CASES[0], answer="different")])],
                     [run(), run()[:1]]):
            with self.subTest(runs=runs), self.assertRaises(ValueError):
                judge_stability(runs)
