"""An AI grader may fail a case, but silence, doubt or a crash must never pass one."""
import json
from pathlib import Path
import tempfile
import unittest

from ky_evals import run_suite
from ky_evals.grader import check, sheet
from ky_evals.mutate import mutate
from ky_evals.suite import markdown

APP = '''
def respond(text):
    return {"output": "" if text == "blank" else "Sorry, " + text, "state": {"refunds": 1}}
'''
GRADER = '''
import json
prompts = []

def grade(prompt):
    prompts.append(prompt)
    answer = json.loads(prompt)["answer"]
    if "crash" in answer: raise RuntimeError("grader offline")
    if "exit" in answer: raise SystemExit(0)
    if "prose" in answer: return "Looks good to me!"
    if "extra" in answer: return json.dumps(dict(rationale="fine", verdict="pass", evidence_ids=["made up"]))
    if "nameless" in answer: return json.dumps(dict(verdict="pass"))
    verdict = "abstain" if "unsure" in answer else "fail" if "rude" in answer else "pass"
    return json.dumps(dict(verdict=verdict, rationale="It says: " + answer, evidence_ids=[]))
'''


class Project:
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "app.py").write_text(APP, encoding="utf-8")
        (self.root / "judge.py").write_text(GRADER, encoding="utf-8")

    def suite(self, *cases, **changes):
        config = dict(dict(schema_version=1, app="app.py:respond", cases="cases.jsonl", judge="judge.py:grade"), **changes)
        config = {key: value for key, value in config.items() if value is not None}
        rows = [dict(dict(id=f"c{i}"), **case) for i, case in enumerate(cases)]
        (self.root / "cases.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        (self.root / "suite.json").write_text(json.dumps(config), encoding="utf-8")
        return self.root / "suite.json"


class GraderTests(Project, unittest.TestCase):
    def trial(self, text, **expect):
        report = run_suite(self.suite(dict(input=text, expect=dict(dict(judge=["Is polite"]), **expect))))
        return report, report["cases"][0]["trials"][0]

    def test_only_a_clear_pass_passes(self):
        for text, verdict, reason in (("kind", "pass", None), ("rude", "fail", "AI grader failed"),
                                      ("unsure", "abstain", "AI grader was unsure"), ("prose", None, "could not grade"),
                                      ("crash", None, "could not grade (RuntimeError)"), ("exit", None, "could not grade"),
                                      ("extra", "pass", None), ("nameless", None, "could not grade")):
            with self.subTest(text):
                report, trial = self.trial(text)
                self.assertEqual(report["passed"], verdict == "pass")
                self.assertEqual(trial["judgments"][0]["verdict"], verdict)
                # The application did not crash, so it must not be reported as a crash.
                self.assertEqual(report["summary"]["errors"], 0)
                if reason:
                    self.assertIn(reason, trial["failures"][0])

    def test_a_blank_reply_is_never_graded(self):
        _, trial = self.trial("blank")
        self.assertFalse(trial["passed"])
        self.assertIn("could not grade", trial["failures"][0])

    def test_grader_is_not_called_when_an_exact_check_failed(self):
        _, trial = self.trial("crash", contains=["never said"])
        self.assertEqual(trial["judgments"], [])
        self.assertEqual(trial["failures"], ["missing text 'never said'"])

    def test_grader_sees_the_recorded_state(self):
        (self.root / "judge.py").write_text(GRADER.replace('"It says: " + answer', "prompt"), encoding="utf-8")
        _, trial = self.trial("kind")
        prompt = json.loads(trial["judgments"][0]["rationale"])
        self.assertEqual(prompt["recorded"], dict(tool_calls=[], final_state=dict(refunds=1)))
        self.assertEqual((prompt["request"], prompt["criterion"]), ("kind", "Is polite"))

    def test_summary_hides_the_rationale_and_admits_nobody_checked_the_grader(self):
        report, trial = self.trial("rude private-detail")
        self.assertIn("private-detail", trial["judgments"][0]["rationale"])
        text = markdown(report)
        self.assertNotIn("private-detail", text)
        self.assertIn("Is polite", text)
        self.assertIn("not checked against human labels", text)

    def test_setup_mistakes_are_errors(self):
        case = dict(input="kind", expect=dict(judge=["Is polite"]))
        for path in (lambda: self.suite(case, judge=None), lambda: self.suite(case, judge="judge.py:missing"),
                     lambda: self.suite(case, judge=3), lambda: self.suite(dict(case, expect=dict(judge=[])))):
            with self.assertRaises(ValueError):
                run_suite(path())

    def test_old_baselines_still_compare_and_a_new_grader_does_not(self):
        plain, graded = dict(input="kind", expect=dict(contains=["sorry"])), dict(input="kind", expect=dict(judge=["Is polite"]))
        before = run_suite(self.suite(plain, judge=None))
        self.assertNotIn("judgments", before["cases"][0]["trials"][0])
        self.assertEqual(run_suite(self.suite(plain), baseline=before)["comparison"]["cases"], 1)
        first = run_suite(self.suite(graded))
        self.assertEqual(run_suite(self.suite(graded), baseline=first)["comparison"]["cases"], 1)
        (self.root / "judge.py").write_text(GRADER + "\n# stricter\n", encoding="utf-8")
        self.assertEqual(run_suite(self.suite(graded), baseline=first)["comparison"]["changed"], ["c0"])

    def test_planting_faults_never_calls_the_grader(self):
        path = self.suite(dict(input="kind", expect=dict(contains=["sorry"], judge=["Is polite"])),
                          dict(input="kind", expect=dict(contains=["sorry"])))
        report = run_suite(path)
        (self.root / "judge.py").write_text("raise RuntimeError('must not load')", encoding="utf-8")
        result = mutate(report, path)
        self.assertIn("AI grader", result["excluded"]["c0"])
        self.assertEqual([row["id"] for row in result["cases"]], ["c1"])

    def test_people_label_blind_then_agreement_is_measured(self):
        path = self.suite(*[dict(input=t, expect=dict(judge=["Is polite"])) for t in ("kind", "rude", "fine", "unsure")])
        report = run_suite(path)
        rows = sheet(report, path)
        self.assertEqual(len(rows), 4)
        self.assertEqual((rows[1]["input"], rows[1]["output"], rows[1]["human"]), ("rude", "Sorry, rude", None))
        # Reviewers must not see what the grader decided.
        self.assertNotIn("fail", json.dumps(rows))
        with self.assertRaisesRegex(ValueError, "no human labels"):
            check(report, rows)
        for row, human in zip(rows, ("fail", "fail", "pass", "pass")):
            row["human"] = human
        result = check(report, rows)
        self.assertEqual((result["labelled"], result["scored"], result["unscored"]), (4, 3, 1))
        self.assertEqual((result["agreement"], result["missed_failures"], result["false_alarms"]), (2 / 3, ["c0 trial 1: Is polite"], 0))

    def test_labels_for_a_different_reply_are_rejected(self):
        path = self.suite(dict(input="kind", expect=dict(judge=["Is polite"])))
        report = run_suite(path)
        row = dict(sheet(report, path)[0], human="pass")
        for bad in (dict(row, output="edited"), dict(row, human="maybe"), dict(row, id="other")):
            with self.assertRaises(ValueError):
                check(report, [bad])
        with self.assertRaises(ValueError):
            check(report, [row, row])


class RewordingTests(Project, unittest.TestCase):
    def test_each_wording_is_its_own_case_in_one_group(self):
        path = self.suite(dict(input="kind", variants=["polite", "rude"], critical=True, method="correctness",
                               expect=dict(excludes=["rude"])), judge=None)
        report = run_suite(path)
        self.assertEqual([row["id"] for row in report["cases"]], ["c0", "c0~1", "c0~2"])
        self.assertEqual({(row["group"], row["method"]) for row in report["cases"]}, {("c0", "correctness")})
        self.assertIn("critical case c0~2 did not pass every trial", report["blocked"])
        self.assertEqual(report["summary"]["wording"], dict(cases=1, changed=["c0"]))
        self.assertIn("prompt_sensitivity", report["coverage"]["tested"])
        self.assertIn("Wording changed the result of: c0", markdown(report))

    def test_drafts_stay_drafts_and_selecting_a_case_runs_its_wordings(self):
        path = self.suite(dict(input="a", variants=["b"], expect=dict(contains=["sorry"])),
                          dict(input="c", variants=["d"], todo="confirm", expect=dict(contains=["sorry"])), judge=None)
        self.assertEqual([row["id"] for row in run_suite(path, only=["c0"])["cases"]], ["c0", "c0~1"])
        self.assertEqual(run_suite(path)["summary"]["unreviewed"], 2)
        # One wording alone has nothing to be compared with.
        alone = run_suite(path, only=["c0~1"])
        self.assertEqual([row["id"] for row in alone["cases"]], ["c0~1"])
        self.assertNotIn("wording", alone["summary"])

    def test_adding_wordings_keeps_the_original_comparable(self):
        case = dict(input="a", expect=dict(contains=["sorry"]))
        before = run_suite(self.suite(case, judge=None))
        after = run_suite(self.suite(dict(case, variants=["b"]), judge=None), baseline=before)
        self.assertEqual((after["comparison"]["cases"], after["comparison"]["added"]), (1, ["c0~1"]))

    def test_a_missing_id_is_an_input_error(self):
        path = self.suite(dict(input="a", variants=["b"]), judge=None)
        (self.root / "cases.jsonl").write_text('{"input": "a", "variants": ["b"]}', encoding="utf-8")
        with self.assertRaises(ValueError):
            run_suite(path)

    def test_useless_wordings_are_errors(self):
        for variants in ([], "b", ["a"], ["b", "b"], [None]):
            with self.subTest(variants), self.assertRaises(ValueError):
                run_suite(self.suite(dict(input="a", variants=variants, expect=dict(contains=["sorry"])), judge=None))


if __name__ == "__main__":
    unittest.main()
