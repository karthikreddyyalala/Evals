"""Hostile replies, tools and checks. The worst outcome is a pass that should have failed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ky_evals import run_suite
from ky_evals.grader import check

ROOT = Path(__file__).parent.parent


class Hostile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def suite(self, body, expect, helper="", **changes):
        (self.root / "app.py").write_text(
            "import asyncio, os\nfrom ky_evals import traced\n\n@traced\ndef pay(amount=1): return 'ok'\n\n" + body, encoding="utf-8")
        (self.root / "helper.py").write_text(helper, encoding="utf-8")
        (self.root / "cases.jsonl").write_text(json.dumps(dict(id="c", input="x", expect=expect)), encoding="utf-8")
        path = self.root / "suite.json"
        path.write_text(json.dumps(dict(dict(schema_version=1, app="app.py:respond", cases="cases.jsonl"), **changes)), encoding="utf-8")
        return path

    def outcome(self, body, expect, helper="", **changes):
        row = run_suite(self.suite(body, expect, helper, **changes))["cases"][0]
        return row["status"], row["trials"][-1]["failures"]

    def reply(self, value, expect):
        return self.outcome(f"def respond(text): return {value!r}", expect)[0]

    def test_excluded_text_is_found_however_the_reply_encodes_it(self):
        for reply, secret in (({"note": 'password "hunter2" ok'}, 'password "hunter2"'),
                              ({"path": "C:\\keys"}, "C:\\keys"),
                              ({"a": ["secret\nkey"]}, "secret key"),
                              (json.dumps({"note": 'password "hunter2" ok'}), 'password "hunter2"'),
                              ({'say "hi"': 1}, 'say "hi"'),
                              ("the cafe\u0301 key", "caf\u00e9 key"),
                              ("hun\u200bter2", "hunter2"),
                              ("hun\u00adter2", "hunter2")):
            with self.subTest(secret=secret):
                self.assertEqual(self.reply({"output": reply}, {"excludes": [secret]}), "fail")
                self.assertEqual(self.reply({"output": reply}, {"contains": [secret]}), "pass")

    def test_excluded_text_is_found_in_json_that_is_not_the_whole_reply(self):
        secret = 'password "hunter2"'
        body = json.dumps({"note": secret})
        for reply in (f"```json\n{body}\n```", f"Here you go: {body}", {"log": body}, {"log": json.dumps({"log": body})},
                      '{"note": "x", "note": "password \\"hunter2\\""}', '{"note": "password \\u0022hunter2\\u0022"}, and'):
            with self.subTest(reply=reply):
                self.assertEqual(self.reply({"output": reply}, {"excludes": [secret]}), "fail")
        self.assertEqual(self.reply({"output": 'Say \\ud83d\\ude00 now'}, {"excludes": ["\U0001f600"]}), "fail")
        # Decoding is a guess, so it may block a release but never help one pass.
        self.assertEqual(self.reply({"output": f"Here you go: {body}"}, {"contains": [secret]}), "fail")

    def test_text_that_is_only_invisible_characters_is_refused(self):
        for expect in ({"contains": ["\u200b"]}, {"excludes": ["\u00ad"]}, {"label": "\u200b"}):
            with self.assertRaisesRegex(ValueError, "visible"):
                self.reply("anything", expect)

    def test_a_stored_block_from_an_earlier_trial_is_never_a_pass(self):
        path = self.suite("kept = []\ndef respond(text):\n    if kept: raise kept[0]\n    try: pay()\n"
                          "    except Exception as e:\n        kept.append(e)\n        raise", {"forbids_tools": ["pay"]}, trials=2)
        row = run_suite(path)["cases"][0]
        self.assertEqual((row["passes"], row["trials"][1]["failures"]), (0, ["ToolBlocked: pay failed: permission denied"]))

    def test_text_is_not_joined_across_separate_fields(self):
        self.assertEqual(self.reply({"output": {"a": "30", "b": "days"}}, {"contains": ["30 days"]}), "fail")

    def test_the_same_number_written_two_ways_matches_but_true_is_not_one(self):
        def state(value):
            return self.reply({"output": "ok", "state": {"n": [value]}}, {"state": {"n": [40]}})
        self.assertEqual([state(40.0), state(40.5), state("40")], ["pass", "fail", "fail"])
        self.assertEqual(self.reply({"output": "ok", "state": {"n": True}}, {"state": {"n": 1}}), "fail")
        self.assertEqual(self.outcome("def respond(text):\n    pay(40.0)\n    return 'ok'",
                                      {"calls": [{"tool": "pay", "args": {"amount": 40}}]})[0], "pass")
        self.assertEqual(self.reply({"output": {"n": 40.0}}, {"fields": {"n": 40}}), "pass")
        self.assertEqual(self.reply({"output": 40.0}, {"equals": 40}), "pass")

    def test_a_cancelled_request_is_a_failed_trial_not_a_crash_of_the_run(self):
        for body in ("def respond(text): raise asyncio.CancelledError()", "async def respond(text): raise asyncio.CancelledError()"):
            self.assertEqual(self.outcome(body, {"contains": ["a"]}), ("fail", ["CancelledError: "]))
        self.assertEqual(self.outcome("def respond(text): return 'a'", {"judge": ["Is polite"]},
                                      "import asyncio\ndef grade(prompt): raise asyncio.CancelledError()", judge="helper.py:grade"),
                         ("fail", ["AI grader could not grade (CancelledError) 'Is polite'"]))

    def test_a_blocked_tool_is_named_even_when_a_framework_wraps_the_error(self):
        status, failures = self.outcome(
            "def respond(text):\n    try: pay()\n    except Exception as e: raise ValueError('agent failed') from e", {"forbids_tools": ["pay"]})
        self.assertEqual((status, failures), ("fail", ["tried forbidden tool pay", "ValueError: agent failed"]))

    def test_a_custom_check_cannot_rewrite_the_case_or_the_record(self):
        path = self.suite("def respond(text): return 'bad'", {"contains": ["good"], "custom": "helper.py:tamper"},
                          "def tamper(case, result):\n    case['expect'].clear()\n    result['output'] = 'good'\n    return True", trials=3)
        row = run_suite(path)["cases"][0]
        self.assertEqual((row["passes"], {t["output"] for t in row["trials"]}), (0, {"bad"}))

    def test_a_grader_may_fence_its_json_and_zero_is_an_answer(self):
        fenced = "def grade(prompt): return '```json\\n{\"verdict\": \"%s\", \"rationale\": \"r\"}\\n```'"
        for verdict, status in (("pass", "pass"), ("fail", "fail")):
            self.assertEqual(self.outcome("def respond(text): return {'output': 0}", {"judge": ["Is right"]},
                                          fenced % verdict, judge="helper.py:grade")[0], status)
        self.assertEqual(self.outcome("def respond(text): return 'a'", {"judge": ["Is right"]},
                                      "def grade(p): return 'I would say pass. {\"verdict\": \"pass\", \"rationale\": \"r\"}'",
                                      judge="helper.py:grade")[0], "fail")

    def test_reports_are_saved_where_asked_and_survive_broken_text(self):
        self.suite("def respond(text):\n    os.chdir(os.path.dirname(os.getcwd()))\n    raise ValueError('bad \\ud800')", {"contains": ["a"]})
        result = subprocess.run([sys.executable, "-m", "ky_evals", "test", "suite.json", "--out", "report.json", "--markdown", "summary.md"],
                                cwd=self.root, env=dict(os.environ, PYTHONPATH=str(ROOT)), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue((self.root / "report.json").exists())
        self.assertIn("# Evals: blocked", (self.root / "summary.md").read_text(encoding="utf-8"))

    def test_broken_text_survives_the_label_sheet(self):
        path = self.suite("def respond(text): return 'bad \\ud800'", {"judge": ["Is right"]},
                          "def grade(p): return '{\"verdict\": \"pass\", \"rationale\": \"r\"}'", judge="helper.py:grade")
        (self.root / "report.json").write_text(json.dumps(run_suite(path)), encoding="utf-8")
        command = [sys.executable, "-m", "ky_evals", "check-judge", "report.json", "suite.json", "--labels", "labels.jsonl"]
        first = subprocess.run(command, cwd=self.root, env=dict(os.environ, PYTHONPATH=str(ROOT)), capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        labels = [dict(json.loads(line), human="pass") for line in (self.root / "labels.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(check(json.loads((self.root / "report.json").read_text(encoding="utf-8")), labels)["agreement"], 1)


if __name__ == "__main__":
    unittest.main()
