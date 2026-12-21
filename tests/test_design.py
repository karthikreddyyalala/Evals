import json
import subprocess
import sys
import unittest

from ky_evals.design import design, claims, actions, knowledge

GOAL = "A support agent retrieves policies, answers questions and processes refunds."


class DesignTests(unittest.TestCase):
    def test_mixed_request(self):
        draft = design(GOAL)
        self.assertEqual(set(draft["tasks"]), {"retrieval", "answers", "actions"})
        self.assertIsNone(draft["retrieval_plan"])
        self.assertIsNone(design(GOAL, ["ranked_ids", "complete_labels"])["retrieval_plan"])
        self.assertTrue(draft["review_required"])
        for check in draft["checks"]:
            self.assertTrue(check["missing"])
            self.assertTrue(check["source"].startswith("https://"))
            self.assertIn(check["matched"], GOAL)
        self.assertIn("actions", knowledge())

    def test_export_requires_explicit_evidence(self):
        d = design(GOAL, ["ranked_ids", "complete_labels", "matching corpus"], k=5)
        self.assertEqual(d["retrieval_plan"]["k"], 5)
        self.assertFalse(d["retrieval_plan"]["blocked"])
        self.assertTrue(next(c for c in d["checks"] if c["id"] == "actions")["missing"])

    def test_unknown_negation_and_boundaries(self):
        for goal in ("A music synthesizer", "No tool calls", "Does not process refunds", "A storage unit"):
            self.assertFalse(design(goal)["checks"])
            self.assertTrue(design(goal)["questions"])
        self.assertNotIn("actions", design("Answers questions but never issues refunds")["tasks"])

    def test_invalid(self):
        for args in [("",), ("RAG", ["fake"]), ("RAG", [], True), ("RAG", ["context", "context"])]:
            with self.assertRaises(ValueError):
                design(*args)

    def test_claim_support_and_unknowns(self):
        rows = [{"id":"a","verdict":"supported","sources":["p"]},
                {"id":"b","verdict":"unsupported","sources":[]},
                {"id":"c","verdict":"unknown","sources":[]}]
        report = claims(rows, ["p"])
        self.assertEqual(report["support_on_reviewed"], .5)
        self.assertEqual(report["coverage"], 2/3)
        self.assertIsNone(claims(rows[2:], [])["support_on_reviewed"])
        self.assertIsNone(claims([], [])["coverage"])
        for bad in (rows*2, [dict(rows[0], sources=[])], [dict(rows[0], sources=["bogus"])]):
            with self.assertRaises(ValueError):
                claims(bad, ["p"])

    def test_extra_and_wrong_actions(self):
        a = {"tool":"refund","args":{"amount":1}}
        self.assertTrue(actions([a], [a], {"done":True}, {"done":True})["passed"])
        for actual in ([], [a,a], [dict(a,args={"amount":True})]):
            self.assertFalse(actions([a], actual, {}, {})["passed"])
        self.assertFalse(actions([], [], {"done":False}, {"done":0})["passed"])
        self.assertTrue(actions([], [], {}, {})["passed"])
        with self.assertRaises(ValueError):
            actions([], [{}], {}, {})

    def test_cli_and_replay(self):
        cmd = [sys.executable, "-m", "ky_evals.design"]
        def run(*args, data=""):
            return subprocess.run([*cmd,*args], input=data, capture_output=True, text=True)
        result = run("plan", GOAL, "--evidence", "ranked_ids", "--evidence", "complete_labels", "--evidence", "matching corpus")
        suite = json.loads(result.stdout)["retrieval_plan"]
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "suite.json")
            path.write_text(json.dumps(suite), encoding="utf8")
            replay = subprocess.run([sys.executable, "-m", "ky_evals", "run", path,
                                     "examples/cases.jsonl", "examples/base.jsonl", "examples/new.jsonl"],
                                    capture_output=True)
            self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertEqual(run("actions", data='{"expected":[],"actual":[],"target":{},"observed":{"x":1}}').returncode, 1)
        for data in ('{"expected":[],"expected":[]}', '{}', 'null', '{"rows":[],"sources":[NaN]}'):
            self.assertEqual(run("claims", data=data).returncode, 2)
