import subprocess
import sys
import unittest

from ky_evals.conversations import demo
from ky_evals.timeline import render


class TimelineTests(unittest.TestCase):
    def test_transition_and_latest_verdict(self):
        page = render([demo(), demo(True), demo(True), demo()])
        for label in ("1 new", "1 persistent", "1 recovered", "Turn 1", "2 of 2 passed",
                      "200 ms", "$0.000600", "380 tokens"):
            self.assertIn(label, page)
        self.assertIn('<details open>', page)
        self.assertEqual(page.count('<summary>'), 4)

    def test_redacted_and_escaped(self):
        rows = demo(True)
        rows[0]["group"] = "<script>alert(1)</script>"
        rows[0]["turns"][0]["prompt"] = "private question"
        page = render([rows, rows])
        self.assertIn("&lt;script&gt;", page)
        for value in ("<script>", "private question", "Check refund eligibility"):
            self.assertNotIn(value, page)

    def test_refuse_changed_contract(self):
        rows = demo()
        rows[0]["turns"][0]["prompt"] += " changed"
        with self.assertRaises(ValueError):
            render([demo(), rows])

    def test_demo_cli(self):
        proc = subprocess.run([sys.executable, "-m", "ky_evals.timeline", "--demo"],
                              capture_output=True)
        self.assertEqual(proc.returncode, 1)
        self.assertTrue(proc.stdout.startswith(b"<!doctype html>"))
        self.assertFalse(proc.stderr)
