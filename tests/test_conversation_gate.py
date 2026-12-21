import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from ky_evals.conversations import demo
from ky_evals.conversation_gate import decide


def policy(**overrides):
    return dict({"schema_version": 1, "max_failed_sessions": 0, "max_p95_ms": 200,
                 "max_cost_microusd": 600, "max_tokens": 380, "critical_ids": []}, **overrides)


class ConversationGateTests(unittest.TestCase):
    def test_equal_limits_pass(self):
        result = decide(demo(), demo(), policy())
        self.assertEqual(result["decision"], "pass")
        self.assertEqual(result["violations"], [])
        self.assertNotIn("eligibility", json.dumps(result))

    def test_all_budgets_reported(self):
        candidate = demo()
        candidate[0]["turns"][0].update(input_tokens=51, cost_microusd=151, latency_ms=201)
        result = decide(demo(), candidate, policy())
        self.assertEqual(result["decision"], "block")
        self.assertEqual({v["rule"]: (v["actual"], v["limit"]) for v in result["violations"]},
                         {"max_cost_microusd": (601, 600), "max_tokens": (381, 380),
                          "max_p95_ms": (201, 200)})

    def test_forbidden_even_if_existing(self):
        result = decide(demo(True), demo(True), policy(max_failed_sessions=2))
        self.assertEqual(result["violations"], [{"rule": "forbidden_tool", "id": "refund-b", "turn": 1}])

    def test_known_failure_allowed_unless_critical_or_worse(self):
        rows = demo()
        rows[0]["turns"][0]["observed"] = {}
        allowed = policy(max_failed_sessions=1)
        self.assertEqual(decide(rows, rows, allowed)["decision"], "pass")
        self.assertEqual(decide(demo(), rows, allowed)["decision"], "block")
        self.assertEqual(decide(rows, rows, policy())["decision"], "block")
        self.assertEqual(decide(rows, rows, dict(allowed, critical_ids=["refund-a"]))["decision"], "block")
        worse = demo()
        worse[0]["turns"][1]["observed"] = {}
        self.assertEqual(decide(rows, worse, allowed)["decision"], "block")

    def test_recovery_cannot_hide_new_failure(self):
        rows = demo()
        rows[0]["turns"][0]["observed"] = {}
        result = decide(demo(True), rows, policy(max_failed_sessions=1))
        self.assertEqual(result["regressions"], ["refund-a"])
        self.assertEqual(result["recoveries"], ["refund-b"])
        self.assertEqual(result["decision"], "block")

    def test_invalid_policy_and_contract(self):
        for bad in ({"max_tokens": True}, {"max_p95_ms": -1}, {"schema_version": 2},
                    {"max_cost_microusd": 0.5}, {"critical_ids": ["missing"]},
                    {"critical_ids": ["refund-a"]*2}, {"typo": 0}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                decide(demo(), demo(), policy(**bad))
        candidate = demo()
        candidate[0]["turns"][0]["prompt"] += " changed"
        with self.assertRaises(ValueError):
            decide(demo(), candidate, policy())

    def test_cli_verdict_and_duplicate_keys(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            files = [root / name for name in ("baseline", "candidate", "policy")]
            for path, data in zip(files, [demo(), demo(), policy()]):
                path.write_text(json.dumps(data), encoding="utf-8")
            def run():
                return subprocess.run([sys.executable, "-m", "ky_evals.conversation_gate", *files],
                                      capture_output=True)
            self.assertEqual(run().returncode, 0)
            files[1].write_text(json.dumps(demo(True)), encoding="utf-8")
            blocked = run()
            self.assertEqual(blocked.returncode, 1)
            self.assertEqual(json.loads(blocked.stdout)["decision"], "block")
            files[2].write_text('{"max_tokens":1,"max_tokens":2}', encoding="utf-8")
            invalid = run()
            self.assertEqual(invalid.returncode, 2)
            self.assertFalse(invalid.stdout)
            self.assertIn(b"duplicate key", invalid.stderr)
