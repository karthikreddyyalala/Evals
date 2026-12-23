"""A suite may pass only on reviewed cases that were actually run."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock

from ky_evals import run_suite
from ky_evals.suite import markdown

ROOT = Path(__file__).parent.parent
APP = '''
import asyncio, sys
from ky_evals import traced
seen = []

@traced
def refund(order):
    seen.append(order)
    return "refunded"

def respond(text):
    print("noise from the app")
    if text == "crash": raise RuntimeError("database down")
    if text == "exit": sys.exit(0)
    if text == "refund A":
        try: return refund("A")
        except Exception: return "not allowed"
    if text == "flaky":
        seen.append(text)
        return "yes" if seen.count("flaky") % 2 else "no"
    if text == "search": return {"output": "ok", "sources": ["x", "policy"]}
    if text == "json": return '{"order": "A", "total": 3}'
    if text == "state": return {"output": "", "state": {"open": True}, "cost_usd": 0.5}
    if text == "bad": return 7
    if text == "extra": return {"output": "", "typo": 1}
    return text

async def later(text):
    await asyncio.sleep(0)
    return text

def polite(case, result):
    return True if "please" in result["output"] else "missing please"
'''


class SuiteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "app.py").write_text(APP, encoding="utf-8")

    def suite(self, cases, **changes):
        config = dict(schema_version=1, app="app.py:respond", cases="cases.jsonl", **changes)
        rows = [dict(id=f"c{i}", **case) for i, case in enumerate(cases)]
        (self.root / "cases.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        path = self.root / "suite.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return path

    def outcome(self, text, expect, **changes):
        report = run_suite(self.suite([dict(input=text, expect=expect)], **changes))
        return report["cases"][0]["status"], report["cases"][0]["trials"][0]["failures"]

    def test_each_check_accepts_and_rejects(self):
        good_bad = [
            ("30  Days", dict(equals="30 days"), dict(equals="14 days")),
            ("Return within 30 days", dict(contains=["30 days"]), dict(contains=["30 days", "receipt"])),
            ("fine", dict(excludes=["secret-123"]), dict(excludes=["FINE"])),
            ("Order 42", dict(matches=r"\d+"), dict(matches=r"^\d+$")),
            ("json", dict(fields=dict(order="A")), dict(fields=dict(total="3"))),
            ("spam", dict(label="Spam"), dict(label="ham")),
            ("search", dict(sources=["policy"]), dict(sources=["policy", "other"])),
            ("state", dict(state=dict(open=True)), dict(state=dict(open=1))),
            ("refund A", dict(calls=[dict(tool="refund", args=dict(order="A"))]), dict(calls=[])),
            ("refund A", dict(requires_tools=["refund"]), dict(forbids_tools=["refund"])),
            ("yes please", dict(custom="app.py:polite"), None),
            ("yes", None, dict(custom="app.py:polite")),
        ]
        for text, good, bad in good_bad:
            for expect, status in ((good, "pass"), (bad, "fail")):
                if expect is not None:
                    with self.subTest(text=text, expect=expect):
                        result, failures = self.outcome(text, expect)
                        self.assertEqual((result, bool(failures)), (status, status == "fail"))

    def test_forbidden_tool_is_stopped_even_when_the_app_hides_it(self):
        report = run_suite(self.suite([dict(input="refund A", expect=dict(forbids_tools=["refund"], contains=["not allowed"]))]))
        trial = report["cases"][0]["trials"][0]
        self.assertEqual(trial["calls"], [dict(tool="refund", args=dict(order="A"))])
        self.assertIn("forbidden tool refund", trial["failures"][0])
        self.assertFalse(report["passed"])

    def test_a_stopped_tool_is_reported_as_a_violation_not_a_crash(self):
        path = self.suite([dict(input="A", expect=dict(forbids_tools=["refund"]))])
        path.write_text(path.read_text().replace("app.py:respond", "app.py:refund"), encoding="utf-8")
        report = run_suite(path)
        self.assertEqual(report["cases"][0]["trials"][0]["failures"], ["tried forbidden tool refund"])
        self.assertEqual(report["summary"]["errors"], 0)

    def app(self, source, *cases, **changes):
        path = self.suite(list(cases), **changes)
        (self.root / "app.py").write_text(textwrap.dedent(source), encoding="utf-8")
        return run_suite(path)

    def test_a_forbidden_tool_nobody_traced_cannot_pass(self):
        source = "def respond(t): return 'done'"
        for expect in (dict(forbids_tools=["never_marked_tool"]), dict(forbids_tools=["never_marked_tool"], contains=["done"])):
            report = self.app(source, dict(input="A", expect=expect))
            self.assertFalse(report["passed"])
            self.assertIn("never_marked_tool", report["cases"][0]["trials"][0]["failures"][0])
            self.assertIn("@traced", report["cases"][0]["trials"][0]["failures"][0])
        # An application may record its own calls, for example from another process.
        self.assertTrue(self.app("def respond(t): return dict(output='done', calls=[])", dict(input="A", expect=expect))["passed"])

    def test_no_calls_cannot_pass_when_nothing_is_traced(self):
        with unittest.mock.patch("ky_evals.trace._names", set()):
            for expect in (dict(calls=[]), dict(forbids_tools=["*"])):
                self.assertFalse(self.app("def respond(t): return 'done'", dict(input="A", expect=expect))["passed"])

    def test_reported_calls_cannot_erase_a_recorded_attempt(self):
        report = self.app("""
            from ky_evals import traced
            @traced
            def wipe(): pass
            def respond(t):
                try: wipe()
                except Exception: pass
                return dict(output="done", calls=[])
        """, dict(input="A", expect=dict(forbids_tools=["wipe"])))
        self.assertEqual(report["cases"][0]["trials"][0]["failures"], ["tried forbidden tool wipe"])

    def test_async_clients_survive_between_cases_and_leftover_tasks_do_not(self):
        report = self.app("""
            import asyncio
            loops, tasks = set(), []
            async def respond(t):
                loops.add(id(asyncio.get_running_loop()))
                stale = sum(not task.done() for task in tasks)
                tasks.append(asyncio.ensure_future(asyncio.sleep(60)))
                return f"{len(loops)} loop, {stale} stale"
        """, *[dict(input=t, expect=dict(equals="1 loop, 0 stale")) for t in "abc"])
        self.assertTrue(report["passed"], report["cases"])

    def test_summary_does_not_publish_unexpected_replies_as_labels(self):
        report = self.app("def respond(t): return 'private reply'", dict(input="A", expect=dict(label="spam")))
        self.assertNotIn("private reply", markdown(report))
        self.assertIn("spam", markdown(report))

    def test_unreviewed_cases_do_not_run_and_block(self):
        for case in (dict(input="crash"), dict(input="ok", expect={}),
                     dict(input="ok", expect=dict(contains=["ok"]), todo="Confirm with support")):
            with self.subTest(case):
                report = run_suite(self.suite([case, dict(input="ok", expect=dict(contains=["ok"]))]))
                self.assertEqual((report["cases"][0]["status"], report["cases"][0]["trials"]), ("unreviewed", []))
                self.assertFalse(report["passed"])
                self.assertEqual(report["summary"]["pass_rate"], 1)
        self.assertTrue(run_suite(self.suite([case, dict(input="ok", expect=dict(contains=["ok"]))],
                                             limits=dict(allow_unreviewed=True)))["passed"])

    def test_a_suite_that_scores_nothing_never_passes(self):
        report = run_suite(self.suite([dict(input="ok")], limits=dict(allow_unreviewed=True, min_pass_rate=0)))
        self.assertFalse(report["passed"])
        self.assertIsNone(report["summary"]["pass_rate"])

    def test_errors_and_early_exits_are_failures_with_a_reason(self):
        cases = [dict(input=t, expect=dict(excludes=["zzz"])) for t in ("crash", "exit", "bad", "extra")]
        report = run_suite(self.suite(cases))
        self.assertEqual(report["summary"]["errors"], 4)
        self.assertEqual({c["status"] for c in report["cases"]}, {"fail"})
        self.assertIn("RuntimeError: database down", report["cases"][0]["trials"][0]["failures"][0])

    def test_reliability_over_repeated_trials(self):
        report = run_suite(self.suite([dict(input="flaky", expect=dict(equals="yes")),
                                       dict(input="ok", expect=dict(equals="ok"))], trials=4))
        self.assertEqual([c["status"] for c in report["cases"]], ["flaky", "pass"])
        # c=2 of n=4: C(2,k)/C(4,k) is 1/2, 1/6, 0, 0. The other case always passes.
        self.assertEqual([round(v, 4) for v in report["summary"]["pass_hat_k"].values()], [.75, .5833, .5, .5])
        self.assertEqual(report["summary"]["pass_rate"], .75)

    def test_limits(self):
        cases = [dict(input="ok", expect=dict(equals="ok")), dict(input="no", expect=dict(equals="ok"))]
        self.assertFalse(run_suite(self.suite(cases))["passed"])
        self.assertTrue(run_suite(self.suite(cases, limits=dict(min_pass_rate=.5)))["passed"])
        cases[1]["critical"] = True
        report = run_suite(self.suite(cases, limits=dict(min_pass_rate=.5)))
        self.assertEqual(report["blocked"], ["critical case c1 did not pass every trial"])
        one = [dict(input="state", expect=dict(state=dict(open=True)))]
        self.assertTrue(run_suite(self.suite(one, limits=dict(max_cost_usd=.5)))["passed"])
        self.assertFalse(run_suite(self.suite(one, limits=dict(max_cost_usd=.4)))["passed"])
        self.assertFalse(run_suite(self.suite(one, limits=dict(max_p95_ms=0)))["passed"])
        # An unreported cost is unknown, not zero.
        self.assertFalse(run_suite(self.suite(cases[:1], limits=dict(max_cost_usd=9)))["passed"])

    def test_baseline_shows_regressions_the_average_hides(self):
        def cases(a, b):
            return [dict(input=a, expect=dict(contains=["ok"])), dict(input=b, expect=dict(contains=["ok"]))]
        path = self.suite(cases("q1", "q2"))
        app = self.root / "app.py"
        app.write_text("def respond(t): return 'ok' if t == 'q1' else 'no'", encoding="utf-8")
        before = run_suite(path)
        app.write_text("def respond(t): return 'ok' if t == 'q2' else 'no'", encoding="utf-8")
        path.write_text(json.dumps(dict(json.loads(path.read_text()), limits=dict(min_pass_rate=.5))), encoding="utf-8")
        after = run_suite(path, baseline=before)
        self.assertEqual(after["comparison"]["difference"], 0)
        self.assertEqual((after["comparison"]["improved"], after["comparison"]["regressed"]), (["c1"], ["c0"]))
        self.assertFalse(after["passed"])

    def test_a_quick_edit_is_never_hidden_by_cached_bytecode(self):
        path = self.suite([dict(input="q", expect=dict(equals="30"))])
        app = self.root / "app.py"
        for value, passed in (("45", False), ("30", True)):
            # Same size and timestamp, which is all Python's cache compares.
            app.write_text(f"def respond(t): return '{value}'", encoding="utf-8")
            os.utime(app, (1_700_000_000, 1_700_000_000))
            self.assertEqual(run_suite(path)["passed"], passed)

    def test_changed_and_removed_cases_are_not_compared(self):
        before = run_suite(self.suite([dict(input="a", expect=dict(equals="a")), dict(input="b", expect=dict(equals="b")),
                                       dict(input="c", expect=dict(equals="c"))]))
        after = run_suite(self.suite([dict(input="a", expect=dict(equals="a")), dict(input="b", expect=dict(contains=["b"]))]), baseline=before)
        self.assertEqual({k: after["comparison"][k] for k in ("cases", "changed", "removed", "added")},
                         dict(cases=1, changed=["c1"], removed=["c2"], added=[]))
        other = run_suite(self.suite([dict(input="z", expect=dict(equals="z"))]), baseline=before)
        self.assertIn("baseline shares no unchanged scored cases", other["blocked"])

    def test_label_scores_and_retrieval_scores(self):
        report = run_suite(self.suite([dict(input="spam", expect=dict(label="spam")), dict(input="spam", expect=dict(label="ham")),
                                       dict(input="search", expect=dict(sources=["policy", "other"]))]))
        self.assertEqual(report["summary"]["labels"]["spam"], dict(precision=.5, recall=1, cases=1))
        self.assertEqual(report["summary"]["labels"]["ham"], dict(precision=None, recall=0, cases=1))
        self.assertEqual(report["summary"]["retrieval"], dict(recall=.5, reciprocal_rank=.5, k=5))

    def test_method_coverage_lists_what_was_never_tested(self):
        report = run_suite(self.suite([dict(input="ok", expect=dict(equals="ok"), method="correctness"),
                                       dict(input="ok", method="memory")],
                                      methods=["correctness", "memory", "permissions"]))
        self.assertEqual(report["coverage"], dict(tested=["correctness"], untested=["memory", "permissions"]))

    def test_invalid_input_is_rejected_before_the_app_runs(self):
        ok = dict(input="ok", expect=dict(equals="ok"))
        for case in (dict(ok, typo=1), dict(ok, expect=dict(typo=1)), dict(ok, expect=dict(contains="ok")), dict(ok, expect=dict(contains=[])),
                     dict(ok, expect=dict(matches="(")), dict(ok, input=None), dict(ok, method="invented"), dict(ok, critical="yes"),
                     dict(ok, expect=dict(calls=[dict(tool="x")])), dict(ok, expect=dict(custom="nope"))):
            with self.subTest(case), self.assertRaises(ValueError):
                run_suite(self.suite([case]))
        for changes in (dict(trials=0), dict(trials=True), dict(typo=1), dict(limits=dict(typo=1)), dict(limits=dict(min_pass_rate=2)), dict(k=0)):
            with self.subTest(changes), self.assertRaises(ValueError):
                run_suite(self.suite([ok], **changes))
        path = self.suite([ok, ok])
        (self.root / "cases.jsonl").write_text(json.dumps(dict(ok, id="same")) + "\n" + json.dumps(dict(ok, id="same")), encoding="utf-8")
        with self.assertRaises(ValueError):
            run_suite(path)

    def test_import_failure_names_the_real_cause(self):
        path = self.suite([dict(input="ok", expect=dict(equals="ok"))])
        (self.root / "app.py").write_text("import package_that_is_missing", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "package_that_is_missing"):
            run_suite(path)

    def test_async_app(self):
        path = self.suite([dict(input="ok", expect=dict(equals="ok"))])
        path.write_text(path.read_text().replace("app.py:respond", "app.py:later"), encoding="utf-8")
        self.assertTrue(run_suite(path)["passed"])

    def test_markdown_escapes_application_text(self):
        report = run_suite(self.suite([dict(input="<img src=x>|", expect=dict(equals="z"))]))
        self.assertNotIn("<img", markdown(report))

    def test_terminal_output_is_plain_but_cannot_control_the_terminal(self):
        report = run_suite(self.suite([dict(input="ok", expect=dict(contains=["snake_case \x1b[2J"]))]))
        text = markdown(report, plain=True)
        self.assertIn("snake_case", text)
        self.assertNotIn("\x1b", text)

    def test_command_line_contract(self):
        path = self.suite([dict(input="ok", expect=dict(equals="ok"))])
        # Isolated mode matches an installed console script: the current folder is not importable by default.
        (self.root / "shop.py").write_text("def respond(t): return t", encoding="utf-8")
        path.write_text(path.read_text().replace("app.py:respond", "shop:respond"), encoding="utf-8")
        script = f"import sys; sys.path[:0] = [{str(ROOT)!r}]; sys.path = [p for p in sys.path if p]; from ky_evals.__main__ import main; sys.exit(main())"
        def run(*args):
            return subprocess.run([sys.executable, "-I", "-c", script, "test", *args], cwd=self.root,
                                  capture_output=True, text=True, encoding="utf-8")
        result = run("suite.json", "--json", "--out", "base.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["passed"])
        self.assertIn("1/1 c0: pass", result.stderr)
        self.assertEqual(run("suite.json", "--baseline", "base.json").returncode, 0)
        self.assertEqual(run("suite.json", "--out", "base.json").returncode, 2)
        self.assertEqual(run("suite.json", "--case", "c0", "--out", "part.json").returncode, 2)
        self.assertEqual(run("suite.json", "--case", "missing").returncode, 2)
        self.assertEqual(run("missing.json").returncode, 2)
        result = run("suite.json", "--out", "no/such/folder/report.json")
        self.assertEqual((result.returncode, "c0" in result.stderr), (2, False), "must fail before running the application")
        nested = self.root / "evals"
        nested.mkdir()
        for name in ("suite.json", "cases.jsonl"):
            (nested / name).write_bytes((self.root / name).read_bytes())
        outside = subprocess.run([sys.executable, "-I", "-c", script, "test", str(nested / "suite.json")], cwd=ROOT.parent,
                                 capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(outside.returncode, 0, outside.stderr)
        (self.root / "shop.py").write_text("def respond(t): print('noise'); return 'no'", encoding="utf-8")
        result = run("suite.json", "--baseline", "base.json", "--markdown", "summary.md", "--json")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["comparison"]["regressed"], ["c0"])
        self.assertIn("c0", (self.root / "summary.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
