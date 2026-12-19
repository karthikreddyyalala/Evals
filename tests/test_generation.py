import json
import subprocess
import sys
import unittest
from pathlib import Path

from ky_evals.generation import generate, review_template


class GenerationTests(unittest.TestCase):
    def spec(self):
        return dict(goal="Find support policies", corpus="demo-v1",
                    topics=["refund eligibility", "cancellation fees"],
                    out_of_scope=["weather forecasts"])

    def test_risk_coverage_and_stable_ids(self):
        spec = self.spec()
        cases = generate(spec)
        self.assertEqual(cases, generate(spec))
        self.assertEqual([r["kind"] for r in cases],
                         ["direct", "direct", "multi_topic", "out_of_scope"])
        self.assertEqual(len({r["case_id"] for r in cases}), 4)
        self.assertTrue(all(r["corpus"] == spec["corpus"] for r in cases))
        self.assertIn("refund eligibility", cases[2]["query"])
        self.assertIn("cancellation fees", cases[2]["query"])
        self.assertTrue(all("relevant" not in r for r in cases))
        changed = generate(dict(spec, corpus="demo-v2"))
        self.assertTrue(set(r["case_id"] for r in cases).isdisjoint(
            r["case_id"] for r in changed))

    def test_single_topic_and_no_negative_topics(self):
        cases = generate(dict(goal="Search", corpus="v1", topics=["refund"],
                              out_of_scope=[]))
        self.assertEqual(len(cases), 1)

    def test_validation(self):
        spec = self.spec()
        for changes in ({"topics": []}, {"topics": ["refund", " REFUND "]},
                        {"topics": [" "]}, {"topics": "refund"},
                        {"out_of_scope": ["Refund eligibility"]},
                        {"corpus": ""}, {"goal": None}, {"unknown": True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                generate(dict(spec, **changes))

    def test_review_templates_are_unlabeled_and_compatible(self):
        from ky_evals.dataset import compile_cases
        cases = generate(self.spec())
        forms = review_template(cases, "r1") + review_template(cases, "r2")
        self.assertTrue(all(row["relevant"] is None for row in forms))
        self.assertTrue(all(row["relevant"] is None for row in compile_cases(forms)))
        for invalid in ([dict(cases[0], query="Changed")], cases + cases,
                        [dict(cases[0], relevant=["A"])]):
            with self.assertRaises(ValueError):
                review_template(invalid, "r1")
        with self.assertRaises(ValueError):
            review_template(cases, " ")


class GenerationCLI(unittest.TestCase):
    def test_generate_and_review(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "draft.jsonl")
            cmd = [sys.executable, "-m", "ky_evals"]
            run = subprocess.run(cmd + ["generate", "examples/use_case.json"],
                                 capture_output=True, check=True)
            path.write_bytes(run.stdout)
            forms = subprocess.run(cmd + ["review-template", str(path), "--reviewer", "r1"],
                                   capture_output=True, check=True)
            cases = [json.loads(l) for l in forms.stdout.splitlines()]
            self.assertEqual(len(cases), 4)
            self.assertTrue(all(r["relevant"] is None for r in cases))
