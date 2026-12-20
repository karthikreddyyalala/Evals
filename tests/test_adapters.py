import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ky_evals.generation import generate, generate_with_model, review_template
from ky_evals.adapters import collect_rankings


SPEC = dict(goal="Search support", corpus="v1", topics=["refund", "fees"],
            out_of_scope=["weather"])
ANSWERS = [{"slot": i, "query": q} for i, q in enumerate(
    ["Can I get my money back?", "How much will I pay?", "Refunds and fees?",
     "Will it rain?"])]


class AdapterTests(unittest.TestCase):
    def test_model_preserves_slots_and_identity(self):
        def complete(prompt):
            payload = json.loads(prompt)
            self.assertEqual(payload["use_case"], SPEC)
            self.assertEqual(len(payload["slots"]), 4)
            return json.dumps(ANSWERS[::-1])

        cases = generate_with_model(SPEC, complete)
        self.assertEqual([c["query"] for c in cases], [a["query"] for a in ANSWERS])
        self.assertEqual([c["kind"] for c in cases],
                         [c["kind"] for c in generate(SPEC)])
        self.assertEqual(cases, generate_with_model(SPEC, complete))
        self.assertTrue(all(r["relevant"] is None for r in review_template(cases, "r1")))

    def test_invalid_model_outputs(self):
        invalid = [None, "not json", "{}", json.dumps(ANSWERS[:-1]),
                   json.dumps(ANSWERS + ANSWERS[:1]),
                   json.dumps([dict(ANSWERS[0], slot=True), *ANSWERS[1:]]),
                   json.dumps([dict(ANSWERS[0], slot=1), *ANSWERS[1:]]),
                   json.dumps([dict(ANSWERS[0], query=" "), *ANSWERS[1:]]),
                   json.dumps([dict(ANSWERS[0], relevant=["A"]), *ANSWERS[1:]]),
                   json.dumps([dict(ANSWERS[0], query=ANSWERS[1]["query"].upper()), *ANSWERS[1:]]),
                   json.dumps(ANSWERS).replace('"slot": 0', '"slot": 1, "slot": 0')]
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                generate_with_model(SPEC, lambda _: raw)

    def test_model_failure_and_invalid_spec(self):
        def fail(_):
            raise RuntimeError("provider error")
        with self.assertRaisesRegex(ValueError, "model callback failed"):
            generate_with_model(SPEC, fail)
        with self.assertRaisesRegex(ValueError, "topics"):
            generate_with_model(dict(SPEC, topics=[]), fail)

    def test_retrieval_and_comparison(self):
        from ky_evals.compare import compare
        from ky_evals.metrics import score
        cases = generate(SPEC)
        calls = []
        def retrieve(query, corpus):
            calls.append((query, corpus))
            return ["a", "b"]

        run = collect_rankings(cases, retrieve)
        self.assertEqual(calls, [(c["query"], c["corpus"]) for c in cases])
        self.assertEqual(run, [dict(case_id=c["case_id"], corpus="v1",
                                    ranked=["a", "b"]) for c in cases])
        labels = [dict(case_id=c["case_id"], corpus="v1", relevant=["a"]) for c in cases]
        self.assertEqual(compare(labels, run, run, 2, scorer=score)["coverage"], 1)
        self.assertIsNot(run[0]["ranked"], run[1]["ranked"])

    def test_invalid_retrieval(self):
        cases = generate(SPEC)
        for invalid in (None, "a", ["a", "a"], [" "], [1]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, cases[0]["case_id"]):
                collect_rankings(cases, lambda *_: invalid)
        with self.assertRaisesRegex(ValueError, "identity"):
            collect_rankings([cases[0], dict(cases[1], query="changed")],
                             lambda *_: self.fail("must validate all before invoking callbacks"))
        self.assertEqual(collect_rankings(cases, lambda *_: [])[0]["ranked"], [])
        def fail(*_):
            raise RuntimeError("network error")
        with self.assertRaisesRegex(ValueError, cases[0]["case_id"]):
            collect_rankings(cases, fail)

    def test_cli_example(self):
        cmd = [sys.executable, "-m", "ky_evals"]
        generation = subprocess.run(cmd + ["generate-model", "examples/use_case.json",
                                    "--adapter", "examples.adapters:complete"],
                                    capture_output=True, check=True)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "probes.jsonl")
            path.write_bytes(generation.stdout)
            run = subprocess.run(cmd + ["collect", str(path), "--adapter",
                                 "examples.adapters:retrieve"], capture_output=True, check=True)
            rows = [json.loads(line) for line in run.stdout.splitlines()]
            self.assertEqual(len(rows), 4)
            self.assertTrue(all(isinstance(r["ranked"], list) for r in rows))
            invalid = subprocess.run(cmd + ["collect", str(path), "--adapter", "missing:func"],
                                     capture_output=True)
            self.assertEqual(invalid.returncode, 2)
            self.assertEqual(invalid.stdout, b"")
