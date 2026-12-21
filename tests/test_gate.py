import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ky_evals.gate import evaluate_gate


def fixture():
    def row(name, before, after, status="ok"):
        return {"case_id": name, "baseline": {"status": status, "recall": before},
                "candidate": {"status": status, "recall": after}}
    return {"plan": {"metrics": ["recall"]}, "rows": [
        row("refund", 1, .5), row("policy", .5, 1), row("unknown", None, None, "insufficient_evidence")]}


def policy():
    return {"schema_version": 1, "min_coverage": .6, "min_scored_cases": 2,
            "critical_cases": ["refund"],
            "metrics": {"recall": {"min_candidate_mean": .7, "max_mean_drop": 0,
                                    "max_case_drop": .5, "max_regressed_cases": 1}}}


class GateTests(unittest.TestCase):
    def test_flat_mean_does_not_hide_critical_regression(self):
        result = evaluate_gate(fixture(), policy())
        self.assertEqual(result["decision"], "block")
        self.assertEqual(result["metrics"]["recall"]["mean_delta"], 0)
        self.assertEqual([v["rule"] for v in result["violations"]], ["critical_regression"])

    def test_relaxed_policy_passes_and_does_not_trust_aggregates(self):
        p = policy()
        p["critical_cases"] = []
        r = fixture()
        r.update(coverage=1, scored=100, means={"recall": 1})
        result = evaluate_gate(r, p)
        self.assertEqual(result["decision"], "pass")
        self.assertEqual(result["coverage"], 2/3)
        self.assertEqual(result["scored_cases"], 2)
        self.assertEqual(result["metrics"]["recall"]["regressed_cases"], ["refund"])

    def test_rules_and_missing_critical(self):
        p = policy()
        p.update(min_coverage=1, min_scored_cases=3, critical_cases=["unknown", "missing"])
        p["metrics"]["recall"].update(min_candidate_mean=.9, max_case_drop=.4, max_regressed_cases=0)
        result = evaluate_gate(fixture(), p)
        self.assertEqual({v["rule"] for v in result["violations"]},
                         {"min_coverage", "min_scored_cases", "critical_unscored", "critical_missing",
                          "min_candidate_mean", "max_case_drop", "max_regressed_cases"})

    def test_no_scores_can_never_pass(self):
        r = fixture()
        r["rows"] = r["rows"][2:]
        p = policy()
        p.update(min_coverage=0, min_scored_cases=1, critical_cases=[])
        result = evaluate_gate(r, p)
        self.assertEqual(result["decision"], "block")
        self.assertIsNone(result["metrics"]["recall"]["candidate_mean"])

    def test_mean_drop_and_boundaries(self):
        r = fixture()
        r["rows"][1]["candidate"]["recall"] = .5
        p = policy()
        p["critical_cases"] = []
        p["metrics"]["recall"].update(min_candidate_mean=.5, max_mean_drop=.25)
        self.assertEqual(evaluate_gate(r,p)["decision"], "pass")
        p["metrics"]["recall"]["max_mean_drop"] = .24
        self.assertEqual(evaluate_gate(r,p)["violations"][0]["rule"], "max_mean_drop")

    def test_reject_invalid_policy_and_report(self):
        for field, value in [("schema_version", True), ("min_coverage", float("nan")),
                             ("min_scored_cases", 0), ("critical_cases", ["x","x"]),
                             ("metrics", {}), ("extra", 1)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                evaluate_gate(fixture(), dict(policy(), **{field:value}))
        for x in (True, float("inf"), -1, 1.1):
            r = fixture()
            r["rows"][0]["candidate"]["recall"] = x
            with self.assertRaises(ValueError):
                evaluate_gate(r, policy())
        r = fixture()
        r["rows"].append(copy.deepcopy(r["rows"][0]))
        with self.assertRaises(ValueError):
            evaluate_gate(r, policy())

    def test_cli_replays_frozen_inputs_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "policy.json")
            p = policy()
            p["metrics"] = {m: dict(p["metrics"]["recall"], min_candidate_mean=0)
                            for m in ("precision", "recall", "rr", "ndcg")}
            path.write_text(json.dumps(p), encoding="utf8")
            args = [sys.executable, "-m", "ky_evals.gate", str(path), "examples/suite.json",
                    "examples/cases.jsonl", "examples/base.jsonl", "examples/new.jsonl"]
            r = subprocess.run(args, capture_output=True)
            self.assertEqual(r.returncode, 1, r.stderr)
            result = json.loads(r.stdout)
            self.assertEqual(result["decision"], "block")
            self.assertEqual(set(result["sha256"]), {"policy", "plan", "cases", "baseline", "candidate"})
            path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf8")
            r = subprocess.run(args, capture_output=True)
            self.assertEqual(r.returncode, 2)
            self.assertEqual(r.stdout, b"")


if __name__ == "__main__":
    unittest.main()
