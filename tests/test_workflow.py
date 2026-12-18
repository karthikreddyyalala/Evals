import json
import subprocess
import sys
import unittest
from pathlib import Path


class Workflow(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "ky_evals", *args],
                              text=True, capture_output=True, encoding="utf8")

    def test_prepare(self):
        res = self.cli("prepare", "examples/annotations.jsonl")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual([json.loads(x) for x in res.stdout.splitlines()],
                         [json.loads(x) for x in Path("examples/cases.jsonl").read_text().splitlines()])

    def test_calibrate(self):
        res = self.cli("calibrate", "examples/judgments.jsonl")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("failure_recall_wilson_95", json.loads(res.stdout))

    def test_report_and_strict_gate(self):
        inputs = ("run", "examples/suite.json", "examples/cases.jsonl",
                  "examples/base.jsonl", "examples/new.jsonl")
        html = self.cli(*inputs, "--html")
        self.assertEqual(html.returncode, 0, html.stderr)
        self.assertIn("<html", html.stdout.lower())
        self.assertIn("refund", html.stdout)
        blocked = self.cli(*inputs, "--strict")
        self.assertEqual(blocked.returncode, 1, blocked.stderr)
        self.assertEqual(json.loads(blocked.stdout)["scored"], 2)

    def test_audit_cli(self):
        import hashlib
        path = Path("examples/annotations.jsonl")
        res = self.cli("audit", str(path))
        self.assertEqual(res.returncode, 0, res.stderr)
        audit = json.loads(res.stdout)
        self.assertEqual(audit["total"], 3)
        self.assertEqual(audit["ready"], 2)
        self.assertEqual(audit["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(audit["rows"][2]["status"], "disagreement")
