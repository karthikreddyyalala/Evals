"""What a user reads must be exact: every message, every line of a report and every limit.

These were written after scripts/mutation_test.py planted bugs that no other test noticed.
"""
import contextlib
import copy
import io
import itertools
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ky_evals import grader, mutate, run_suite, suite
from ky_evals.calibration import calibrate
from ky_evals.trace import recording, traced

APP = '''
from ky_evals import traced
import os
@traced
def pay(id, amount): return "ok"
seen = []
def respond(t):
    seen.append(t)
    new = os.environ.get("NEW")
    if t == "crash": raise RuntimeError("db | down")
    if t == "flaky": return "yes" if seen.count(t) % 2 else "no"
    if t == "search": return {"output": "Within 30 days", "sources": ["x", "policy"], "cost_usd": 0.01}
    if t == "short": return "wrong" if new else "fine"
    if t == "better": return "fine" if new else "wrong"
    if t == "spam?": return "spam"
    if t == "ham?": return "secret reply" if new else "ham"
    if t.startswith("pay"):
        pay("A", 40)
        return {"output": "Paid $40", "state": {"paid": [{"id": "A", "amount": 40}]}}
    return t
'''
JUDGE = '''
import json
def grade(p):
    a = json.loads(p)["answer"]
    return json.dumps(dict(verdict={"good": "pass", "bad": "fail"}.get(a, "abstain"), rationale="r"))
'''
CASES = [
    dict(id="crash", input="crash", expect={"contains": ["x"]}, critical=True),
    dict(id="flaky", input="flaky", expect={"equals": "yes"}),
    dict(id="search", input="search", expect={"contains": ["30 days"], "sources": ["policy"]}, method="recall"),
    dict(id="short", input="short", expect={"equals": "fine"}, variants=["better"]),
    dict(id="spam", input="spam?", expect={"label": "spam"}),
    dict(id="ham", input="ham?", expect={"label": "ham"}),
    dict(id="pay", input="pay", expect={"contains": ["paid"]}),
    dict(id="good", input="good", expect={"judge": ["Is fine"]}),
    dict(id="bad", input="bad", expect={"judge": ["Is fine"]}),
    dict(id="odd", input="odd", expect={"judge": ["Is fine"]}),
    dict(id="draft", input="d", expect={}, todo="write it"),
]
REPORT = r"""# Evals: blocked

- 1 case still needs review
- critical case crash did not pass every trial
- pass rate 45.0% is below 100.0%
- 2 cases got worse than the baseline
- removed since the baseline: good
- changed since the baseline: pay (the case, its check code or k differs, or an older Evals saved the baseline)
- review the change, then save a new baseline with --out

| Measure | Result |
| --- | --- |
| Cases scored | 10 of 11 |
| Pass rate | 45.0% |
| Chance of passing 2 times in a row | 40.0% |
| Trials that crashed | 2 |
| Latency, median and 95th percentile | 250 ms, 250 ms |
| Recall@5, reciprocal rank@5 | 100.0%, 0.50 |
| Reworded cases with a different pass rate | 1 of 1 |
| Decisions by an AI grader, not checked against human labels | 4: 0 passed, 2 failed, 2 unsure, 0 not graded |
| Change from baseline on 9 matching cases | -11.1% |
| Improved, got worse | 1, 2 |

| Label | Precision | Recall | Cases |
| --- | --- | --- | --- |
| ham | n/a | 0.0% | 1 |
| spam | 100.0% | 100.0% | 1 |

| Case | Result | Why |
| --- | --- | --- |
| crash | fail (0 of 2) | RuntimeError: db \| down |
| flaky | flaky (1 of 2) | expected 'yes' |
| short | fail (0 of 2), got worse | expected 'fine' |
| ham | fail (0 of 2), got worse | expected label 'ham' |
| bad | fail (0 of 2) | AI grader failed 'Is fine' |
| odd | fail (0 of 2) | AI grader was unsure about 'Is fine' |
| draft | unreviewed | Needs a reviewed expectation |

Wording changed the result of: short.

Not compared: 1 changed, 1 removed.

Recommended checks with no scored case:

- Did it take the right action and leave the right state? (`actions`)
"""
FAULTS = r"""# Would your tests notice?

Your suite caught 7 of 13 planted faults (54%).

| Fault | Caught | Missed in |
| --- | --- | --- |
| The reply was blank | 5 of 5 | none |
| Every number in the reply was wrong | 1 of 2 | pay |
| Every number in the reply gained a leading digit | 0 of 2 | search, pay |
| An action ran twice | 0 of 1 | pay |
| An action never ran, but the reply did not change | 0 of 1 | pay |
| An action used a wrong value | 0 of 1 | pay |
| Every source was lost | 1 of 1 | none |

Draft checks. Each one catches the fault and still accepts every recorded pass. Review them, because a
recorded pass can be wrong and other outcomes may be fine too.

- search: {"matches": "(?i)\\\\b30 days\\\\b"}
- pay: {"matches": "\\\\b40\\\\b"}
- pay: {"state": {"paid": \[{"id": "A", "amount": 40}\]}}

Not measured:

- crash: no passing trial was recorded
- short: no passing trial was recorded
- ham: no passing trial was recorded
- bad: an AI grader checks this case, and planting faults never calls it
- odd: an AI grader checks this case, and planting faults never calls it
- draft: the case still needs review
"""
JUDGED = """# Can you trust the AI grader?

Compared on 2 of its 4 decisions.

- Agreed with people: 50%
- Agreement beyond chance (Cohen's kappa): 0.00
- Caught 1 of 1 failures people found (95% interval 21% to 100%)
- Failed 1 of 1 replies people accepted
- Unsure on 1 labelled replies. Those are left out above, but they fail their cases

Replies to related cases or repeated trials are not independent, so the real uncertainty is wider."""


class Contracts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def write(self, cases=CASES, **changes):
        config = dict(dict(schema_version=1, app="app.py:respond", cases="cases.jsonl", judge="judge.py:grade"), **changes)
        for name, text in (("app.py", APP), ("judge.py", JUDGE), ("cases.jsonl", "\n".join(map(json.dumps, cases))),
                           ("suite.json", json.dumps({k: v for k, v in config.items() if v is not None}))):
            (self.root / name).write_text(text, encoding="utf-8")
        return self.root / "suite.json"

    def run_slowly(self, path, **options):
        """Every reading of the clock is a quarter of a second later, so latency is exact."""
        with patch("ky_evals.suite.perf_counter", side_effect=(i * .25 for i in itertools.count())):
            return run_suite(path, **options)

    def two_versions(self):
        changes = dict(trials=2, methods=["recall", "actions"])
        before = self.run_slowly(self.write(**changes))
        cases = [dict(c, expect={"contains": ["paid", "$"]}) if c["id"] == "pay" else c for c in CASES if c["id"] != "good"]
        path = self.write(cases, **changes)
        with patch.dict(os.environ, NEW="1"):
            return path, self.run_slowly(path, baseline=before)

    def rejects(self, message, cases=CASES[:1], **changes):
        with self.subTest(message), self.assertRaisesRegex(ValueError, message):
            run_suite(self.write(cases, **changes))

    def command(self, module, *args):
        """Run a command in this process and return (exit code, standard output, standard error)."""
        out, err = io.TextIOWrapper(io.BytesIO(), encoding="ascii", newline="\n"), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = module.main([str(arg) for arg in args])
            except SystemExit as stop:
                code = stop.code
        out.flush()
        return code, out.buffer.getvalue().decode("utf-8"), err.getvalue()

    def test_the_whole_report(self):
        _, report = self.two_versions()
        self.assertEqual(suite.markdown(report), REPORT)
        plain = suite.markdown(report, plain=True)
        self.assertIn("RuntimeError: db | down |", plain)
        self.assertEqual(plain.replace("db | down", "db \\| down"), REPORT)

    def test_a_clean_report_has_no_empty_sections(self):
        report = self.run_slowly(self.write(CASES[4:5], judge=None))
        self.assertEqual(suite.markdown(report), "# Evals: passed\n\n| Measure | Result |\n| --- | --- |\n| Cases scored | 1 of 1 |\n"
                         "| Pass rate | 100.0% |\n| Latency, median and 95th percentile | 250 ms, 250 ms |\n\n"
                         "| Label | Precision | Recall | Cases |\n| --- | --- | --- | --- |\n| spam | 100.0% | 100.0% | 1 |\n")
        nothing = suite.markdown(run_suite(self.write(CASES[-1:], judge=None)))
        self.assertIn("| Pass rate | n/a |\n\n| Case | Result | Why |", nothing)

    def test_wording_with_one_trial_admits_chance_and_selected_cases_are_labelled(self):
        report = self.run_slowly(self.write(CASES[2:4], judge=None), only=["short", "search"])
        text = suite.markdown(report)
        self.assertTrue(text.startswith("# Evals: blocked (selected cases only)\n"))
        self.assertIn("Wording changed the result of: short. With one trial, that can be chance.\n", text)
        self.assertIn("| Reported cost | $0.0100 |", suite.markdown(self.run_slowly(self.write(CASES[2:3], judge=None))))

    def test_suite_mistakes_are_explained(self):
        ok = CASES[4]
        for message, changes in (("needs schema_version 1", dict(schema_version=2)), ("needs schema_version 1", dict(app=3)),
                                 ("methods must be a list", dict(methods="recall")),
                                 (r"unknown methods: \['x'\]", dict(methods=["x"])), ("trials must be a whole number", dict(trials=1001)),
                                 ("write 'app.py:a b' as", dict(app="app.py:a b")), ("write ':respond' as", dict(app=":respond")),
                                 ("app.py:seen is not a function", dict(app="app.py:seen")), ("judge must be file.py:function", dict(judge="x"))):
            self.rejects(message, **changes)
        for message, case in (("line 1: expected an object", 3), ("method must be text", dict(ok, method=" ")), ("group must be text", dict(ok, group=3)),
                              ("expect must be an object", dict(ok, expect=[])), ("label must be text", dict(ok, expect={"label": " "})),
                              ("label must be text", dict(ok, expect={"label": 3})), ("fields must be an object", dict(ok, expect={"fields": 3})),
                              ("state must be an object", dict(ok, expect={"state": []})), ("custom must be file.py:function", dict(ok, expect={"custom": "x"})),
                              ("app.py:nope", dict(ok, expect={"custom": "app.py:nope"}))):
            self.rejects(message, [case])
        self.rejects("the suite has no cases", [])
        path = self.write([])
        for text in ("[]", '{"schema_version": 1, "app": "app.py:respond"}'):
            path.write_text(text, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "needs schema_version 1"):
                run_suite(path)
        self.assertEqual(run_suite(self.write([ok]), trials=2)["summary"]["trials_per_case"], 2)
        self.assertEqual(suite._load_suite(self.write([ok], trials=1000, k=1000), None)[0]["trials"], 1000)

    def test_reply_mistakes_are_explained(self):
        def problem(reply):
            with self.assertRaises(ValueError) as caught:
                suite._response(reply, [])
            return str(caught.exception)
        for part, reply in (("return text, or an object", 7), ("each call needs a tool name", dict(output="", calls=[3])),
                            ("sources must be a list", dict(output="", sources="a")), ("state must be an object", dict(output="", state=[])),
                            ("cost_usd must be a nonnegative number", dict(output="", cost_usd=-1)),
                            ("not JSON compliant", dict(output=float("nan")))):
            self.assertIn(part, problem(reply))

    def test_every_failed_check_says_why(self):
        result = dict(output='{"a": 1}', calls=[dict(tool="find", args={})], sources=None, state=None)
        def why(expect, load=None, **changes):
            return suite._failures(dict(id="c", input="x", expect=expect), dict(result, **changes), 5, load)
        self.assertEqual(why({"requires_tools": ["find", "pay"]}), ["never called pay"])
        self.assertEqual(why({"forbids_tools": ["*"]}), ["tried forbidden tool find"])
        self.assertEqual(why({"sources": ["a"]}), ["the application did not report sources"])
        self.assertEqual(why({"sources": ["a", "b"]}, sources=["b"]), ["missing from the first 5 sources: a"])
        self.assertEqual(why({"state": {}}), ["final state differs"])
        self.assertEqual(why({"fields": {"a": 2, "b": 1}}), ["field 'a' is not 2", "field 'b' is not 1"])
        self.assertEqual(why({"fields": {"a": 2}}, output="text"), ["output is not a JSON object"])
        self.assertEqual(why({"calls": [dict(tool="find", args={}), dict(tool="pay", args={})]}), ["tool calls differ at positions [2]"])
        self.assertEqual(why({"equals": "1"}, output=1), ["expected '1'"])
        self.assertEqual(why({"equals": {"a": "\u00e9"}}), ["expected '{\"a\": \"\u00e9\"}'"])
        self.assertEqual(why({"custom": "f:g"}, lambda name: lambda case, reply: False), ["f:g failed"])
        self.assertEqual(why({"custom": "f:g"}, lambda name: lambda case, reply: "too long"), ["too long"])
        with self.assertRaisesRegex(ValueError, "returns True, False or a reason"):
            why({"custom": "f:g"}, lambda name: lambda case, reply: None)

    def test_every_limit_blocks_just_past_its_value_and_not_at_it(self):
        def reasons(limits=(), case=None, rate=1, comparison=None, **changes):
            summary = dict(dict(scored=1, unreviewed=0, pass_rate=.5, pass_hat_k={"2": .25}, trials_per_case=2,
                                latency_ms=dict(p95=100), cost_usd=1), **changes)
            merged = dict(suite.LIMITS, **dict(dict(min_pass_rate=.5), **dict(limits)))
            return suite._blocked([dict(id="c", pass_rate=rate)], [case or {}], summary, comparison, merged)
        self.assertEqual(reasons(dict(min_pass_rate=.5, min_pass_hat_k=.25, max_p95_ms=100, max_cost_usd=1)), [])
        self.assertEqual(reasons(dict(min_pass_rate=.51, min_pass_hat_k=.26, max_p95_ms=99, max_cost_usd=.9)),
                         ["pass rate 50.0% is below 51.0%", "chance of passing all 2 trials, 25.0%, is below 26.0%",
                          "95th percentile latency 100 ms is above 99 ms", "cost $1.0000 is above $0.9000"])
        self.assertEqual(reasons(dict(max_cost_usd=0), cost_usd=None), ["a cost limit is set but the application did not report every cost"])
        self.assertEqual(reasons(case=dict(critical=True)), [])
        self.assertEqual(reasons(case=dict(critical=True), rate=.99), ["critical case c did not pass every trial"])
        self.assertEqual(reasons(unreviewed=2), ["2 cases still need review"])
        self.assertEqual(reasons(dict(allow_unreviewed=True), unreviewed=2), [])
        self.assertEqual(reasons(comparison=dict(cases=3, regressed=["a"])), ["1 case got worse than the baseline"])
        self.assertEqual(reasons(dict(max_regressions=1), comparison=dict(cases=3, regressed=["a"])), [])

    def test_a_baseline_must_be_a_real_report(self):
        row = dict(id="c", digest="d", pass_rate=1)
        for bad in (dict(schema_version=2, cases=[row]), dict(schema_version=1, cases=[dict(row, digest="")]),
                    dict(schema_version=1, cases=[dict(row, pass_rate=1.5)]), dict(schema_version=1, cases=[dict(row, pass_rate="1")]), []):
            with self.assertRaisesRegex(ValueError, "the baseline is not a report"):
                suite._compare([row], [dict(id="c")], bad)
        self.assertEqual(suite._compare([row], [dict(id="c")], dict(schema_version=1, cases=[dict(row, pass_rate=None)]))["cases"], 0)

    def test_related_cases_count_once_and_few_groups_get_no_interval(self):
        def compare(groups):
            rows = [dict(id=f"{g}-{i}", digest="d", pass_rate=g % 2) for g in range(groups) for i in range(2)]
            old = dict(schema_version=1, cases=[dict(row, pass_rate=0) for row in rows])
            return suite._compare(rows, [dict(id=row["id"], group=row["id"].split("-")[0]) for row in rows], old)
        few, enough = compare(suite.MIN_FAMILIES - 1), compare(suite.MIN_FAMILIES)
        self.assertEqual((few["groups"], few["group_interval_95"]), (suite.MIN_FAMILIES - 1, None))
        low, high = enough["group_interval_95"]
        self.assertTrue(0 <= low < .5 < high <= 1)
        report = self.run_slowly(self.write(CASES[4:5], judge=None))
        text = suite.markdown(dict(report, comparison=dict(enough, group_interval_95=[.25, .75])))
        self.assertIn(f"| Mean change across {suite.MIN_FAMILIES} groups, 95% interval | {enough['group_difference']:+.1%}, +25.0% to +75.0% |", text)

    def test_the_test_command(self):
        path = self.write(CASES[4:5], judge=None)
        report = self.root / "report.json"
        code, out, err = self.command(suite, path, "--json", "--out", report)
        self.assertEqual((code, json.loads(out)["passed"], err), (0, True, "1/1 spam: pass\n"))
        self.assertEqual(json.loads(report.read_text(encoding="utf-8")), json.loads(out))
        code, out, _ = self.command(suite, path)
        self.assertEqual((code, out[:15]), (0, "# Evals: passed"))
        for part, args in (("already exists", ("--out", report)), ("is not a folder", ("--out", self.root / "no/x.json")),
                           ("cannot be saved as a baseline", ("--case", "spam", "--out", self.root / "x.json"))):
            code, _, err = self.command(suite, path, *args)
            self.assertEqual((code, part in err), (2, True), err)

    def test_a_grader_reply_needs_a_verdict_and_a_reason(self):
        for part, raw in (("must return JSON text", dict(verdict="pass")), ("verdict must be one of", "[]"),
                          ("verdict must be one of", '{"verdict": "maybe", "rationale": "r"}'),
                          ("gave no rationale", '{"verdict": "pass", "rationale": 3}'), ("gave no rationale", '{"verdict": "pass", "rationale": " "}')):
            with self.assertRaisesRegex(ValueError, part):
                grader._decide(raw)
        for blank in (None, "", " \n", [], {}):
            judged = grader.grade(dict(input="x", expect=dict(judge=["Is fine"])), dict(output=blank, calls=[], state=None), None)
            self.assertEqual(judged[0][0]["rationale"], "ValueError: the reply was blank")

    def test_checking_a_grader_from_the_command_line(self):
        path, report = self.two_versions()
        saved, labels = self.root / "report.json", self.root / "labels.jsonl"
        saved.write_text(json.dumps(report), encoding="utf-8")
        code, out, _ = self.command(grader, saved, path, "--labels", labels)
        self.assertEqual((code, out.startswith(f"Wrote 4 replies to {labels}.")), (0, True))
        rows = [json.loads(line) for line in labels.read_text(encoding="utf-8").splitlines()]
        def fill(*answers):
            labels.write_text("\n".join(json.dumps(dict(row, human=answer)) for row, answer in zip(rows, answers)), encoding="utf-8")
            return self.command(grader, saved, path, "--labels", labels)
        code, out, _ = fill("pass", "fail", "pass", None)
        self.assertEqual((code, out), (0, JUDGED + "\n"))
        _, out, _ = self.command(grader, saved, path, "--labels", labels, "--json")
        self.assertEqual({k: json.loads(out)[k] for k in ("decisions", "labelled", "scored", "unscored", "human_failures")},
                         dict(decisions=4, labelled=3, scored=2, unscored=1, human_failures=1))
        code, _, err = fill("maybe", None, None, None)
        self.assertEqual((code, "human must be pass, fail or null" in err), (2, True))
        self.assertEqual(self.command(grader, saved, path)[0], 2)
        labels.write_text((json.dumps(dict(rows[0], human="fail")) + "\n") * 2, encoding="utf-8")
        self.assertIn("appears twice", self.command(grader, saved, path, "--labels", labels)[2])
        self.write([dict(c, input="new") if c["id"] == "bad" else c for c in CASES])
        with self.assertRaisesRegex(ValueError, "the input of bad changed"):
            grader.sheet(report, path)
        self.write([c for c in CASES if c["id"] != "bad"])
        with self.assertRaisesRegex(ValueError, "the input of bad changed"):
            grader.sheet(report, path)
        with self.assertRaisesRegex(ValueError, "decided nothing"):
            grader.sheet(dict(cases=[]), path)

    def test_the_grader_summary_names_bad_replies_it_passed(self):
        base = dict(decisions=3, scored=3, agreement=2 / 3, cohen_kappa=.4, human_failures=2, missed_failures=["a trial 1: x\x1b"],
                    failure_recall_95=[.1, .9], false_alarms=0, unscored=0)
        text = grader._summary(base)
        self.assertIn("- Caught 1 of 2 failures people found (95% interval 10% to 90%)\n- Failed 0 of 1 replies people accepted\n\n"
                      "Bad replies it passed:\n\n- a trial 1: x\n\nReplies to related", text)
        self.assertIn("(Cohen's kappa): 0.40\n", text)
        text = grader._summary(dict(base, human_failures=0, missed_failures=[], cohen_kappa=None, failure_recall_95=None))
        self.assertIn("(Cohen's kappa): undefined, one verdict only\n- People found no failures, so this cannot show", text)
        self.assertNotIn("Bad replies", text)
        self.assertNotIn("replies people accepted", grader._summary(dict(base, human_failures=3)))

    def test_the_whole_fault_report(self):
        path, report = self.two_versions()
        result = mutate.mutate(report, path)
        self.assertEqual(mutate.markdown(result), FAULTS)
        self.assertIn(r'- pay: {"matches": "\\b40\\b"}', mutate.markdown(result, plain=True))
        saved = self.root / "report.json"
        saved.write_text(json.dumps(report), encoding="utf-8")
        code, out, _ = self.command(mutate, saved, path)
        self.assertEqual((code, out), (0, mutate.markdown(result, plain=True) + "\n"))
        self.assertEqual(json.loads(self.command(mutate, saved, path, "--json")[1]), result)
        broken = copy.deepcopy(report)
        broken["schema_version"] = 2
        for change in (lambda r: r.update(schema_version=2), lambda r: r["cases"][1].update(digest=None),
                       lambda r: r["cases"][1]["trials"][0].update(passed="yes"), lambda r: r["cases"][1]["trials"][0].update(state=[]),
                       lambda r: r["cases"][1]["trials"][0].update(calls=[dict(tool=3, args={})]),
                       lambda r: r["cases"][1]["trials"][0].update(calls=[dict(tool="a", args=[])])):
            broken = copy.deepcopy(report)
            change(broken)
            with self.assertRaisesRegex(ValueError, "not a report saved by"):
                mutate.mutate(broken, path)
        broken = dict(report, cases=[row for row in report["cases"] if row["id"] != "flaky"])
        self.assertEqual(mutate.mutate(broken, path)["excluded"]["flaky"], "the case was not recorded")

    def test_nothing_missed_and_nothing_planted_are_said_plainly(self):
        path = self.write([dict(id="flaky", input="flaky", expect={"equals": "yes"})], judge=None)
        self.assertEqual(mutate.markdown(mutate.mutate(run_suite(path), path)),
                         "# Would your tests notice?\n\nYour suite caught 1 of 1 planted faults (100%).\n\n"
                         "| Fault | Caught | Missed in |\n| --- | --- | --- |\n| The reply was blank | 1 of 1 | none |\n")
        empty = dict(score=None, missed=0, excluded={}, cases=[])
        self.assertEqual(mutate.markdown(empty), "# Would your tests notice?\n\nNo fault could be planted in these recordings.\n")

    def test_what_each_fault_changes(self):
        call, other = (dict(tool="pay", args=dict(id=i, n=n)) for i, n in (("A", 2), ("B", 5)))
        trial = dict(output="Paid 2", calls=[call, other], sources=["s"], state=dict(paid=[call["args"], other["args"]], note="x"))
        # A saved report never shares objects between a call and its effect.
        trial = json.loads(json.dumps(trial))
        def after(fault, trial=trial, donors=()):
            changed = mutate._mutant(fault, trial, {"pay"}, donors)
            return changed and {k: v for k, v in changed.items() if v != trial[k]}
        extra = dict(tool="pay", args=dict(id="A", n=3))
        self.assertEqual(after("wrong_number"), dict(output="Paid 3"))
        self.assertEqual(after("extra_digit"), dict(output="Paid 12"))
        self.assertEqual(after("lost_sources"), dict(sources=[]))
        self.assertEqual(after("repeated_action"), dict(calls=[call, call, other], state=dict(paid=[call["args"], call["args"], other["args"]], note="x")))
        self.assertEqual(after("missing_action"), dict(calls=[other], state=dict(paid=[other["args"]], note="x")))
        self.assertEqual(after("wrong_value"), dict(calls=[extra, other], state=dict(paid=[extra["args"], other["args"]], note="x")))
        self.assertEqual(after("wrong_value", dict(trial, state=None)), dict(calls=[extra, other]))
        self.assertIsNone(after("unexpected_action", donors=[(call, "paid", call["args"])]))
        self.assertEqual(after("unexpected_action", donors=[(extra, "paid", extra["args"])])["calls"], [call, other, extra])
        self.assertEqual([after("blank_reply", dict(trial, output=v)) for v in ("a", {"a": 1}, [1])],
                         [dict(output=""), dict(output={}), dict(output=None)])
        # Two identical refunds use two entries, and an entry is never matched twice.
        twice = dict(trial, calls=[call, call], state=dict(paid=[call["args"], call["args"]]))
        self.assertEqual(mutate._actions(twice, set()), [(0, "paid", 0), (1, "paid", 1)])
        self.assertEqual(mutate._numbers({"a": [1, 2.5, True, None, "3 x"]}, lambda d: "1" + d), {"a": [11, 12.5, True, None, "13 x"]})

    def test_a_suggested_check_must_catch_every_missed_fault(self):
        trials = [dict(output=text, calls=[], sources=None, state=None) for text in ("Paid 40 today 7", "Paid 40 today 8")]
        case = dict(id="c", input="x", expect={"contains": ["Paid"]})
        missed = [dict(trials[0], output="Paid 41 today 8")]
        self.assertEqual(mutate._fix("wrong_number", case, trials, missed, 5, None), {"matches": r"\b40\b"})
        self.assertIsNone(mutate._fix("wrong_number", case, trials, trials[:1], 5, None))
        self.assertIsNone(mutate._fix("lost_sources", case, trials, trials[:1], 5, None))
        self.assertIsNone(mutate._fix("repeated_action", dict(case, expect={"calls": []}), trials, trials[:1], 5, None))

    def test_an_unmarked_forbidden_tool_cannot_pass_behind_a_structured_reply(self):
        path = self.write([dict(id="c", input="search", expect={"forbids_tools": ["wire_money"]})], judge=None)
        self.assertEqual(run_suite(path)["cases"][0]["trials"][0]["failures"],
                         ["cannot check forbidden tool wire_money: no tool with that name is marked with @traced"])

    def test_a_crash_is_not_a_predicted_label(self):
        labels = run_suite(self.write([dict(id="c", input="crash", expect={"label": "spam"})], judge=None))["summary"]["labels"]
        self.assertEqual(labels, dict(spam=dict(precision=None, recall=0, cases=1)))

    def test_checks_share_the_module_the_application_uses(self):
        path = self.write([dict(id="c", input="hi", expect={"custom": "app.py:was_asked"})], judge=None)
        with (self.root / "app.py").open("a", encoding="utf-8") as stream:
            stream.write("def was_asked(case, result): return seen == [case['input']]\n")
        self.assertTrue(run_suite(path)["passed"])

    def test_a_grader_can_live_in_the_project_and_ungraded_replies_are_not_labelled(self):
        path = self.write(CASES[7:9], judge="contract_grader:grade")
        (self.root / "contract_grader.py").write_text(JUDGE.replace("def grade(p):", "def grade(p):\n    if 'bad' in p: raise OSError"), encoding="utf-8")
        report = run_suite(path)
        self.assertEqual([row["status"] for row in report["cases"]], ["pass", "fail"])
        rows = grader.sheet(report, path)
        self.assertEqual([row["id"] for row in rows], ["good"])
        result = grader.check(report, [dict(rows[0], human="fail")])
        self.assertEqual((result["human_failures"], result["missed_failures"]), (1, ["good trial 1: Is fine"]))

    def test_drafts_and_silent_agents_have_nothing_to_plant(self):
        cases = [dict(id="draft", input="hi", expect={"contains": ["hi"]}, todo="check"), dict(id="c", input="", expect={"equals": ""})]
        path = self.write(cases, judge=None)
        result = mutate.mutate(run_suite(path), path)
        self.assertEqual((result["schema_version"], result["score"], result["planted"], result["excluded"]),
                         (1, None, 0, dict(draft="the case still needs review")))

    def test_every_command_prints_any_language(self):
        name = "caf\u00e9"
        path = self.write([dict(id=name, input="good", expect={"equals": "z"}), dict(id="ok", input="good", expect={"contains": ["good"]}),
                           dict(id=name + "2", input="good", expect={"judge": [name]})])
        saved, labels = self.root / "report.json", self.root / "labels.jsonl"
        self.assertIn(f"| {name} | fail", self.command(suite, path, "--out", saved)[1])
        self.assertIn(f"- {name}: no passing trial", self.command(mutate, saved, path)[1])
        self.command(grader, saved, path, "--labels", labels)
        labels.write_text(labels.read_text(encoding="utf-8").replace("null}", '"fail"}'), encoding="utf-8")
        self.assertIn(f"- {name}2 trial 1: {name}", self.command(grader, saved, path, "--labels", labels)[1])

    def test_open_ended_tool_arguments_are_recorded(self):
        @traced
        def note(first, **rest):
            return first
        with recording() as calls:
            note(1, tag="x")
            with self.assertRaises(TypeError):
                note(1, 2, tag="y")
        self.assertEqual([c["args"] for c in calls], [dict(first=1, tag="x"), dict(args=[1, 2], tag="y")])

    def test_intervals_stay_inside_zero_and_one(self):
        def recall(*judge):
            return calibrate([dict(case_id=str(i), human="fail", judge=j) for i, j in enumerate(judge)])["failure_recall_wilson_95"]
        self.assertEqual(recall("pass", "pass", "pass")[0], 0)
        self.assertEqual(recall("fail", "fail", "fail")[1], 1)


if __name__ == "__main__":
    unittest.main()
