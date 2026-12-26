"""A release must not pass by dropping, weakening or skipping the case that catches a bug."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ky_evals import run_suite

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "ky_evals/example"
SCRIPT = f"import sys; sys.path.insert(0, {str(ROOT)!r}); from ky_evals.suite import main; sys.exit(main())"


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def command(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", "-c", SCRIPT, "suite.json", *args], cwd=self.root,
                              capture_output=True, text=True, encoding="utf-8")


class ExampleBypassTests(Folder):
    """The reported scenarios, on the example that ships with the package."""

    def setUp(self):
        super().setUp()
        for name in ("app.py", "cases.jsonl", "suite.json"):
            (self.root / name).write_bytes((EXAMPLE / name).read_bytes())
        self.edit("app.py", "RETURN_DAYS = 45", "RETURN_DAYS = 30")
        self.assertEqual(self.command("--out", "accepted.json").returncode, 0)
        self.edit("app.py", "RETURN_DAYS = 30", "RETURN_DAYS = 45")

    def edit(self, name, old, new):
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def cases(self, change):
        lines = (self.root / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        rows = [change(json.loads(line)) for line in lines]
        (self.root / "cases.jsonl").write_text("\n".join(json.dumps(r) for r in rows if r), encoding="utf-8")

    def blocked(self):
        result = self.command("--baseline", "accepted.json", "--json")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        return " | ".join(json.loads(result.stdout)["blocked"])

    def test_the_full_suite_catches_the_bug(self):
        self.assertIn("late-refund", self.blocked())

    def test_removing_the_catching_case_blocks(self):
        self.cases(lambda c: None if c["id"] == "late-refund" else c)
        self.assertIn("removed since the baseline: late-refund", self.blocked())

    def test_weakening_the_catching_case_blocks(self):
        self.cases(lambda c: dict(c, expect={"requires_tools": ["lookup_order"]}) if c["id"] == "late-refund" else c)
        self.assertIn("changed since the baseline: late-refund", self.blocked())

    def test_turning_the_catching_case_into_a_draft_blocks(self):
        self.cases(lambda c: dict(c, todo="later") if c["id"] == "late-refund" else c)
        self.edit("suite.json", '{"min_pass_rate": 1}', '{"min_pass_rate": 1, "allow_unreviewed": true}')
        self.assertIn("no longer scored: late-refund", self.blocked())

    def test_selected_cases_cannot_be_compared_with_a_baseline(self):
        result = self.command("--case", "policy-question", "--baseline", "accepted.json")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("selected cases", result.stderr)

    def test_selected_cases_alone_are_not_a_release_approval(self):
        result = self.command("--case", "policy-question")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("policy-question", result.stderr)
        self.assertIn("not a release decision", result.stdout)

    def test_a_partial_report_is_not_accepted_as_a_baseline(self):
        part = self.command("--case", "policy-question", "--json")
        (self.root / "part.json").write_text(part.stdout, encoding="utf-8")
        result = self.command("--baseline", "part.json")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("save a new baseline", result.stderr)

    def test_saving_a_new_baseline_approves_the_change(self):
        self.cases(lambda c: None if c["id"] == "late-refund" else c)
        self.assertEqual(self.command("--out", "new.json").returncode, 0)
        self.assertEqual(self.command("--baseline", "new.json").returncode, 0)


class LooseningTests(Folder):
    CASE = dict(id="a", input="q", expect=dict(equals="ok"))

    def setUp(self):
        super().setUp()
        (self.root / "app.py").write_text("def respond(t): return 'ok'", encoding="utf-8")

    def suite(self, *cases, **changes):
        config = dict(dict(schema_version=1, app="app.py:respond", cases="cases.jsonl"), **changes)
        (self.root / "cases.jsonl").write_text("\n".join(map(json.dumps, cases or [self.CASE])), encoding="utf-8")
        (self.root / "suite.json").write_text(json.dumps(config), encoding="utf-8")
        return self.root / "suite.json"

    def say(self, reason):
        return [reason, "review the change, then save a new baseline with --out"]

    def after(self, before, *cases, **changes):
        return run_suite(self.suite(*cases, **changes), baseline=before)["blocked"]

    def test_every_loosened_limit_blocks_and_tightening_does_not(self):
        strict = dict(min_pass_rate=.5, min_pass_hat_k=.5, max_p95_ms=60000, max_cost_usd=1, max_regressions=1,
                      allow_unreviewed=False)
        costly = "def respond(t): return dict(output='ok', cost_usd=0)"
        (self.root / "app.py").write_text(costly, encoding="utf-8")
        before = run_suite(self.suite(limits=strict))
        for name, value in (("min_pass_rate", .4), ("min_pass_hat_k", .4), ("min_pass_hat_k", None), ("max_p95_ms", 70000),
                            ("max_p95_ms", None), ("max_cost_usd", 2), ("max_cost_usd", None), ("max_regressions", 2),
                            ("allow_unreviewed", True)):
            with self.subTest(name, value=value):
                limits = {k: v for k, v in dict(strict, **{name: value}).items() if v is not None}
                self.assertEqual(self.after(before, limits=limits), self.say(f"limit {name} is looser than in the baseline"))
        tight = dict(min_pass_rate=1, min_pass_hat_k=1, max_p95_ms=50000, max_cost_usd=.5, max_regressions=0)
        self.assertEqual(self.after(before, limits=tight), [])

    def test_fewer_trials_block_and_more_do_not(self):
        before = run_suite(self.suite(trials=2))
        self.assertEqual(self.after(before, trials=1), self.say("1 trials per case is fewer than the 2 in the baseline"))
        self.assertEqual(self.after(before, trials=3), [])

    def test_dropping_critical_blocks_and_adding_it_does_not(self):
        marked = dict(self.CASE, critical=True)
        self.assertEqual(self.after(run_suite(self.suite(marked)), self.CASE), self.say("no longer critical: a"))
        self.assertEqual(self.after(run_suite(self.suite()), marked), [])

    def test_an_added_case_and_a_finished_draft_do_not_block(self):
        draft = dict(id="d", input="d")
        before = run_suite(self.suite(self.CASE, draft, limits=dict(allow_unreviewed=True)))
        done = dict(draft, expect=dict(equals="ok"))
        extra = dict(self.CASE, id="b", input="r")
        self.assertEqual(self.after(before, self.CASE, done, extra), [])
        self.assertEqual(self.after(before, self.CASE), [])

    def test_allowed_regressions_do_not_excuse_a_removed_case(self):
        other = dict(self.CASE, id="b", input="r")
        before = run_suite(self.suite(self.CASE, other, limits=dict(max_regressions=9)))
        self.assertIn("removed since the baseline: b", " ".join(self.after(before, self.CASE, limits=dict(max_regressions=9))))

    def test_edited_check_code_blocks_but_line_endings_do_not(self):
        check = self.root / "checks.py"
        case = dict(self.CASE, expect=dict(custom="checks.py:good"))
        check.write_bytes(b"def good(case, result):\n    return result['output'] == 'ok'\n")
        before = run_suite(self.suite(case))
        check.write_bytes(b"def good(case, result):\r\n    return result['output'] == 'ok'\r\n")
        self.assertEqual(self.after(before, case), [])
        check.write_bytes(b"def good(case, result):\n    return True\n")
        self.assertIn("changed since the baseline: a", " ".join(self.after(before, case)))

    def test_check_code_in_a_module_is_hashed_too(self):
        package = self.root / f"checks_{os.getpid()}_{id(self)}.py"
        case = dict(self.CASE, expect=dict(custom=f"{package.stem}:good"))
        package.write_text("def good(case, result): return result['output'] == 'ok'\n", encoding="utf-8")
        self.assertEqual(self.command_with(case, "--out", "base.json"), 0)
        package.write_text("def good(case, result): return True  # weaker\n", encoding="utf-8")
        self.assertEqual(self.command_with(case, "--baseline", "base.json"), 1)

    def command_with(self, case, *args):
        self.suite(case)
        return self.command(*args).returncode

    def test_changing_k_blocks_only_cases_that_use_it(self):
        (self.root / "app.py").write_text("def respond(t): return dict(output='ok', sources=['x', 'p'])", encoding="utf-8")
        found = dict(id="s", input="s", expect=dict(sources=["p"]))
        before = run_suite(self.suite(self.CASE, found, k=2))
        self.assertEqual(self.after(before, self.CASE, found, k=3), self.say(
            "changed since the baseline: s (the case, its check code or k differs, or an older Evals saved the baseline)"))

    def test_a_baseline_without_limits_is_refused_clearly(self):
        before = run_suite(self.suite())
        for broken in (dict(before, limits=None), {k: v for k, v in before.items() if k != "summary"},
                       dict(before, limits=dict(before["limits"], max_p95_ms="fast"))):
            with self.assertRaisesRegex(ValueError, "save a new baseline"):
                self.after(broken)


if __name__ == "__main__":
    unittest.main()
