import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

from ky_evals.conversations import demo
from ky_evals.live import evaluate, example_session
from tests.test_conversation_gate import policy


class LiveTests(unittest.TestCase):
    def test_session_isolation_timing_and_no_baseline_leak(self):
        sessions = []
        def factory():
            session = Mock(side_effect=example_session())
            sessions.append(session)
            return session
        baseline = demo(True)
        ticks = iter([0, 1, 2, 1000002, 3, 4, 5, 2000006])
        result, rows = evaluate(baseline, policy(), factory, max_turns=4, clock=lambda: next(ticks))
        self.assertEqual(result["decision"], "pass")
        self.assertEqual(result["recoveries"], ["refund-b"])
        self.assertEqual(result["usage"]["p95_ms"], 3)
        self.assertEqual(len(sessions), 2)
        for row, session in zip(baseline, sessions):
            self.assertEqual([call.args for call in session.call_args_list],
                             [(t["prompt"],) for t in row["turns"]])
        self.assertEqual(baseline, demo(True))
        self.assertEqual(rows[0]["turns"][0]["latency_ms"], 1)

    def test_block_wrong_action(self):
        def factory():
            app = example_session()
            def respond(prompt):
                data = app(prompt)
                data["actual"].append({"tool": "refund", "args": {}})
                return data
            return respond
        result, _ = evaluate(demo(), policy(), factory, max_turns=4)
        self.assertEqual(result["decision"], "block")
        self.assertEqual(len([v for v in result["violations"] if v["rule"] == "forbidden_tool"]), 4)

    def test_preflight_before_app(self):
        bad = demo()
        del bad[-1]["turns"][-1]["actual"]
        for rows, rules, cap in [(bad, policy(), 4), (demo(), {}, 4), (demo(), policy(), 3)]:
            factory = Mock()
            with self.assertRaises(ValueError):
                evaluate(rows, rules, factory, max_turns=cap)
            factory.assert_not_called()

    def test_invalid_response_stops_immediately(self):
        valid = example_session()("Check refund eligibility for A")
        for change in ({"target": {}}, {"cost_microusd": False}, {"actual": [1]},
                       {"observed": {"secret": float("nan")}}, {"latency_ms": 0}):
            step = Mock(return_value=dict(valid, **change))
            with self.assertRaisesRegex(ValueError, "session 1, turn 1"):
                evaluate(demo(), policy(), lambda: step, max_turns=4)
            self.assertEqual(step.call_count, 1)

    def test_errors_redacted(self):
        for factory in (Mock(side_effect=RuntimeError("private")), lambda: None,
                        lambda: Mock(side_effect=RuntimeError("private"))):
            with self.assertRaises(ValueError) as exc:
                evaluate(demo(), policy(), factory, max_turns=4)
            self.assertNotIn("private", str(exc.exception))

    def test_cli_emits_decision_and_optional_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, obj in [("baseline", demo()), ("rules", policy(max_p95_ms=10000))]:
                (root/name).write_text(json.dumps(obj), encoding="utf-8")
            cmd = [sys.executable, "-m", "ky_evals.live", root/"baseline", root/"rules",
                   "--app", "ky_evals.live:example_session", "--max-turns", "4",
                   "--record", root/"record"]
            run = subprocess.run(cmd, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout)["decision"], "pass")
            self.assertNotIn(b"eligibility", run.stdout)
            self.assertEqual(len(json.loads((root/"record").read_bytes())), 2)
            repeat = subprocess.run(cmd, capture_output=True)
            self.assertEqual(repeat.returncode, 2)
            self.assertFalse(repeat.stdout)

    def test_shared_state_is_snapshotted(self):
        def factory():
            response = example_session()("A")
            def step(prompt):
                response["observed"]["order"] = "B" if "meant" in prompt else "A"
                return response
            return step
        _, rows = evaluate(demo(), policy(), factory, max_turns=4)
        self.assertEqual([t["observed"]["order"] for t in rows[0]["turns"]], ["A", "B"])

    def test_application_logs_do_not_corrupt_json(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"noisy.py").write_text(
                'import sys\nfrom ky_evals.live import example_session\n'
                'def start():\n    app = example_session()\n'
                '    def step(prompt):\n        sys.stdout.write(prompt)\n'
                '        sys.stderr.write(prompt)\n        return app(prompt)\n'
                '    return step\n', encoding="utf-8")
            for name, obj in [("baseline", demo()), ("rules", policy(max_tokens=0))]:
                (root/name).write_text(json.dumps(obj), encoding="utf-8")
            run = subprocess.run([sys.executable, "-m", "ky_evals.live", root/"baseline",
                                  root/"rules", "--app", "noisy:start", "--max-turns", "4"],
                                 capture_output=True, env=dict(os.environ, PYTHONPATH=tmp))
            self.assertEqual(run.returncode, 1, run.stderr)
            self.assertEqual(json.loads(run.stdout)["decision"], "block")
            self.assertNotIn(b"eligibility", run.stdout + run.stderr)
