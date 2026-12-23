"""Setup must leave a runnable suite without inventing a single expected answer."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from ky_evals import run_suite
from ky_evals.init import main


def run(*args):
    with redirect_stdout(io.StringIO()) as out:
        code = main([str(arg) for arg in args])
    return code, out.getvalue()


class InitTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_drafts_cases_for_what_the_project_does(self):
        (self.root / "bot.py").write_text("import openai\nopenai.chat(tools=[1])", encoding="utf-8")
        code, out = run(self.root)
        self.assertFalse(code)
        folder = self.root / "evals"
        cases = [json.loads(line) for line in (folder / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertTrue({"correctness", "actions", "permissions"} <= {case["method"] for case in cases})
        self.assertNotIn("recall", {case["method"] for case in cases})
        self.assertTrue(all(case["todo"] and not case.get("expect") for case in cases))
        self.assertIn("bot.py:1", (folder / "plan.md").read_text(encoding="utf-8"))
        self.assertIn("ky-evals test", out)

        # Nothing has been reviewed, so the new suite must block instead of passing.
        report = run_suite(folder / "suite.json")
        self.assertFalse(report["passed"])
        self.assertEqual(report["summary"]["unreviewed"], len(cases))
        self.assertEqual(report["coverage"]["tested"], [])

    def test_never_overwrites(self):
        (self.root / "evals").mkdir()
        (self.root / "evals" / "mine.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(SystemExit) as stop, redirect_stdout(io.StringIO()):
            import contextlib
            with contextlib.redirect_stderr(io.StringIO()):
                main([str(self.root), "--goal", "Answers questions"])
        self.assertEqual(stop.exception.code, 2)
        self.assertEqual([p.name for p in (self.root / "evals").iterdir()], ["mine.txt"])
        run(self.root, "--goal", "Answers questions", "--dir", self.root / "checks")
        self.assertTrue((self.root / "checks" / "suite.json").exists())

    def test_asks_instead_of_guessing_when_nothing_is_recognized(self):
        import contextlib
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            main([str(self.root)])
        self.assertIn("--goal", err.getvalue())
        self.assertFalse((self.root / "evals").exists())

    def test_example_catches_the_planted_bug_and_passes_once_fixed(self):
        run(self.root, "--example")
        folder = self.root / "evals"
        report = run_suite(folder / "suite.json")
        self.assertFalse(report["passed"])
        failed = [case for case in report["cases"] if case["status"] != "pass"]
        self.assertEqual([case["id"] for case in failed], ["late-refund"])
        self.assertIn("forbidden tool issue_refund", failed[0]["trials"][0]["failures"][0])

        app = folder / "app.py"
        source = app.read_text(encoding="utf-8")
        self.assertEqual(source.count("RETURN_DAYS = 45"), 1)
        app.write_text(source.replace("RETURN_DAYS = 45", "RETURN_DAYS = 30"), encoding="utf-8")
        fixed = run_suite(folder / "suite.json", baseline=report)
        self.assertTrue(fixed["passed"], fixed["blocked"])
        self.assertEqual(fixed["comparison"]["improved"], ["late-refund"])


if __name__ == "__main__":
    unittest.main()
