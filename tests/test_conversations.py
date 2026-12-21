import json
import subprocess
import sys
import unittest
from copy import deepcopy

from ky_evals.conversations import audit, compare_runs, demo


class ConversationTests(unittest.TestCase):
    def test_clean_and_regression(self):
        before, after = demo(), demo(True)
        report = audit(after)
        self.assertEqual(report["failed"], ["refund-b"])
        self.assertEqual(report["issues"], [{"id":"refund-b", "turn":1,
                                            "rules":["calls","forbidden_tool"]}])
        self.assertEqual(report["groups"]["direct"]["rate"], 1)
        self.assertEqual(report["groups"]["paraphrase"]["rate"], 0)
        self.assertEqual(report["discordant_families"], ["refund"])
        self.assertEqual(compare_runs(before, after)["regressions"], ["refund-b"])
        self.assertEqual(compare_runs(after, before)["recoveries"], ["refund-b"])

    def test_correct_final_state_does_not_erase_earlier_failure(self):
        data = demo()
        data[0]["turns"][0]["observed"] = {"order":"wrong"}
        self.assertEqual(audit(data)["issues"][0]["rules"], ["state"])

    def test_history_requires_same_contract(self):
        for key in ("target","expected","forbidden"):
            changed = demo()
            changed[0]["turns"][0][key] = {"x":1} if key == "target" else (
                [] if key == "forbidden" else [{"tool":"find","args":{}}])
            with self.assertRaises(ValueError):
                compare_runs(demo(), changed)
        self.assertEqual(compare_runs(demo(), demo()[::-1])["regressions"], [])

    def test_cost_and_tail(self):
        data = demo()
        for i, row in enumerate(data):
            for j, turn in enumerate(row["turns"]):
                turn.update(input_tokens=10, output_tokens=5, cost_microusd=7, latency_ms=i*2+j)
        usage = audit(data)["usage"]
        self.assertEqual(usage, dict(input_tokens=40, output_tokens=20,
                                     cost_microusd=28, p95_ms=3, turns=4))

    def test_bad_inputs(self):
        for key, value in [("cost_microusd", True), ("input_tokens",-1),
                           ("latency_ms",None), ("turn",2), ("actual", [{}]),
                           ("forbidden",["a","a"])]:
            data = demo()
            data[0]["turns"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit(data)
        for bad in ([], demo()*2, [dict(demo()[0], turns=[])]):
            with self.assertRaises(ValueError):
                audit(bad)

    def test_no_false_comparison_and_no_mutation(self):
        data = demo()[:1]
        original = deepcopy(data)
        self.assertIsNone(audit(data)["family_agreement"])
        self.assertEqual(data, original)
        with self.assertRaises(ValueError):
            compare_runs(data, demo())

    def test_cli(self):
        def run(*args, payload=""):
            return subprocess.run([sys.executable, "-m", "ky_evals.conversations", *args],
                                  input=payload, text=True, capture_output=True)
        self.assertEqual(run("--demo").returncode, 1)
        self.assertEqual(run(payload=json.dumps(demo())).returncode, 0)
        bad = run(payload='[{"id":1,"id":2}]')
        self.assertEqual((bad.returncode,bad.stdout), (2,""))

    def test_history(self):
        from ky_evals.conversations import history
        timeline = history([demo(), demo(True), demo(True), demo()])
        self.assertEqual(timeline[1]["regressions"], ["refund-b"])
        self.assertEqual(timeline[2]["persistent_failures"], ["refund-b"])
        self.assertEqual(timeline[3]["recoveries"], ["refund-b"])
        with self.assertRaises(ValueError):
            history([demo(), demo()[:1]])

    def test_demo_is_independently_editable(self):
        data = demo()
        data[0]["turns"][0]["actual"][0]["args"]["order"] = "B"
        self.assertEqual(audit(data)["failed"], ["refund-a"])
