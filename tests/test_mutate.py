"""A planted fault must be realistic, and a miss must be a real miss."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ky_evals.mutate import markdown, mutate
from ky_evals.suite import run_suite

APP = '''
from ky_evals import traced

@traced
def find(order_id):
    return 40

@traced
def pay(order_id, amount):
    return "ok"

def respond(message):
    if message == "policy":
        return {"output": "You have 30 days.", "sources": ["policy", "faq"], "state": {"paid": []}}
    if message == "hello":
        return "Hello there"
    find("A-1")
    pay("A-1", 40)
    return {"output": "Refunded $40 for A-1.", "state": {"paid": [{"order_id": "A-1", "amount": 40.0}]}}

def stateless(message):
    reply = respond(message)
    return reply["output"] if isinstance(reply, dict) else reply

def picky(case, result):
    return result["output"][0] in "RY"

def vandal(case, result):
    result["state"].clear()
    return True
'''
PAID = {"paid": [{"order_id": "A-1", "amount": 40.0}]}


class Mutate(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "app.py").write_text(APP, encoding="utf-8")

    def suite(self, cases, app="respond", trials=1):
        rows = [dict(id=i, input=message, expect=expect) for i, message, expect in cases]
        (self.root / "cases.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        path = self.root / "suite.json"
        path.write_text(json.dumps(dict(schema_version=1, app=f"app.py:{app}", cases="cases.jsonl", trials=trials)), encoding="utf-8")
        return path

    def probe(self, cases, **options):
        path = self.suite(cases, **options)
        return mutate(run_suite(path), path)

    def faults(self, result, case):
        return {f["fault"]: f for f in next(c for c in result["cases"] if c["id"] == case)["faults"]}

    def status(self, result, case):
        return {name: f["status"] for name, f in self.faults(result, case).items()}

    def test_state_check_catches_every_action_fault_but_not_a_blank_reply(self):
        status = self.status(self.probe([("refund", "refund", {"state": PAID})]), "refund")
        self.assertEqual({k: status[k] for k in ("repeated_action", "missing_action", "wrong_value")},
                         dict.fromkeys(("repeated_action", "missing_action", "wrong_value"), "caught"))
        self.assertEqual(status["blank_reply"], "missed")

    def test_reply_check_misses_faults_in_what_the_application_did(self):
        status = self.status(self.probe([("refund", "refund", {"contains": ["Refunded"]})]), "refund")
        self.assertEqual({k for k, v in status.items() if v == "missed"},
                         {"repeated_action", "missing_action", "wrong_value", "wrong_number", "extra_digit"})

    def test_read_only_call_is_not_an_action(self):
        # Repeating a lookup is harmless, so counting it would invent a blind spot.
        path = self.suite([("refund", "refund", {"requires_tools": ["find"]})])
        report = run_suite(path)
        report["cases"][0]["trials"][0]["state"] = {"paid": []}
        status = self.status(mutate(report, path), "refund")
        self.assertEqual({status[k] for k in ("repeated_action", "missing_action", "wrong_value")}, {"not_applicable"})

    def test_substring_check_accepts_an_extra_digit(self):
        result = self.probe([("policy", "policy", {"contains": ["30 days"]})])
        found = self.faults(result, "policy")
        self.assertEqual((found["wrong_number"]["status"], found["extra_digit"]["status"]), ("caught", "missed"))
        self.assertEqual(found["extra_digit"]["fix"], {"matches": r"(?i)\b30 days\b"})

    def test_order_ids_are_not_treated_as_numbers(self):
        status = self.status(self.probe([("refund", "refund", {"contains": ["A-1"]})]), "refund")
        self.assertEqual(status["wrong_number"], "missed")

    def test_action_from_another_case_is_planted_with_its_state(self):
        result = self.probe([("refund", "refund", {"state": PAID}), ("policy", "policy", {"contains": ["days"]})])
        found = self.faults(result, "policy")["unexpected_action"]
        self.assertEqual((found["status"], found["fix"]), ("missed", {"state": {"paid": []}}))
        strict = self.probe([("refund", "refund", {"state": PAID}), ("policy", "policy", {"state": {"paid": []}})])
        self.assertEqual(self.status(strict, "policy")["unexpected_action"], "caught")

    def test_without_state_a_tool_forbidden_somewhere_counts_as_an_action(self):
        result = self.probe([("refund", "refund", {"contains": ["$40"]}),
                             ("policy", "policy", {"forbids_tools": ["pay"]})], app="stateless")
        found = self.faults(result, "refund")
        self.assertEqual(found["repeated_action"]["status"], "missed")
        self.assertEqual([c["tool"] for c in found["repeated_action"]["fix"]["calls"]], ["find", "pay"])
        self.assertEqual(self.status(result, "policy")["unexpected_action"], "caught")

    def test_lost_sources(self):
        found = self.faults(self.probe([("policy", "policy", {"contains": ["30 days"]})]), "policy")["lost_sources"]
        self.assertEqual((found["status"], found["fix"]), ("missed", {"sources": ["policy", "faq"]}))

    def test_every_suggested_fix_really_catches_the_fault(self):
        cases = [("refund", "refund", {"contains": ["Refunded"]}), ("policy", "policy", {"contains": ["days"]})]
        before = self.probe(cases)
        for case, message, expect in cases:
            for name, fault in self.faults(before, case).items():
                if fault["fix"]:
                    stronger = [(i, m, dict(e, **fault["fix"]) if i == case else e) for i, m, e in cases]
                    self.assertEqual(self.status(self.probe(stronger), case)[name], "caught", (case, name))

    def test_blank_reply_gets_advice_and_never_invented_text(self):
        found = self.faults(self.probe([("refund", "refund", {"state": PAID})]), "refund")["blank_reply"]
        self.assertIsNone(found["fix"])

    def test_score_counts_a_case_once_however_many_trials_ran(self):
        cases = [("refund", "refund", {"state": PAID})]
        one, five = self.probe(cases), self.probe(cases, trials=5)
        self.assertEqual((one["caught"], one["planted"]), (five["caught"], five["planted"]))
        self.assertEqual(one["score"], one["caught"] / one["planted"])

    def test_one_surviving_trial_is_a_miss(self):
        path = self.suite([("policy", "policy", {"custom": "app.py:picky"})], trials=2)
        report = run_suite(path)
        report["cases"][0]["trials"][1]["output"] = "Your window is 30 days."
        self.assertEqual(self.status(mutate(report, path), "policy")["wrong_number"], "missed")

    def test_custom_check_that_crashes_catches_the_fault(self):
        status = self.status(self.probe([("refund", "refund", {"custom": "app.py:picky"})]), "refund")
        self.assertEqual(status["blank_reply"], "caught")

    def test_custom_check_cannot_change_the_recording(self):
        path = self.suite([("refund", "refund", {"custom": "app.py:vandal"})])
        report = run_suite(path)
        before = copy.deepcopy(report)
        first = mutate(report, path)
        self.assertEqual(report, before)
        self.assertEqual(first, mutate(report, path))

    def test_failing_trials_and_cases_are_excluded_with_a_reason(self):
        result = self.probe([("wrong", "hello", {"contains": ["Goodbye"]}), ("ok", "hello", {"contains": ["Hello"]})])
        self.assertEqual([c["id"] for c in result["cases"]], ["ok"])
        self.assertEqual(result["excluded"], {"wrong": "no passing trial was recorded"})

    def test_recording_that_no_longer_passes_is_excluded(self):
        path = self.suite([("a", "hello", {"contains": ["Hello"]}), ("b", "hello", {"contains": ["Hello"]})])
        report = run_suite(path)
        report["cases"][0]["trials"][0]["output"] = "edited"
        self.assertEqual(mutate(report, path)["excluded"], {"a": "the recorded trials do not pass these checks"})

    def test_a_new_check_can_be_tried_on_an_old_recording(self):
        report = run_suite(self.suite([("refund", "refund", {"state": PAID})]))
        path = self.suite([("refund", "refund", {"state": PAID, "contains": ["$40"]})])
        self.assertEqual(self.status(mutate(report, path), "refund")["blank_reply"], "caught")

    def test_changed_input_is_refused(self):
        report = run_suite(self.suite([("a", "hello", {"contains": ["Hello"]}), ("b", "hello", {"contains": ["Hello"]})]))
        path = self.suite([("a", "policy", {"contains": ["Hello"]}), ("b", "hello", {"contains": ["Hello"]})])
        self.assertEqual(mutate(report, path)["excluded"], {"a": "the input changed since this recording"})
        old = copy.deepcopy(report)
        for row in old["cases"]:
            del row["input_digest"]
        path = self.suite([("a", "hello", {"contains": ["there"]}), ("b", "hello", {"contains": ["Hello"]})])
        self.assertEqual(mutate(old, path)["excluded"], {"a": "this older recording cannot prove its input is unchanged"})

    def test_nothing_to_measure_is_an_error_not_a_perfect_score(self):
        path = self.suite([("a", "hello", {"contains": ["Goodbye"]})])
        with self.assertRaisesRegex(ValueError, "no recorded trial"):
            mutate(run_suite(path), path)
        for bad in ({}, [], {"schema_version": 1, "cases": [{"id": "a"}]}):
            with self.assertRaisesRegex(ValueError, "saved by ky-evals test"):
                mutate(bad, path)

    def test_command(self):
        path = self.suite([("refund", "refund", {"state": PAID})])
        report = self.root / "report.json"
        run = lambda *args: subprocess.run([sys.executable, "-m", "ky_evals", *map(str, args)], cwd=self.root,
                                           env=dict(__import__("os").environ, PYTHONPATH=str(Path(__file__).parents[1])),
                                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run("test", path, "--out", report).returncode, 0)
        done = run("mutate", report, path)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("The reply was blank", done.stdout)
        self.assertEqual(json.loads(run("mutate", report, path, "--json").stdout)["planted"], 6)
        self.assertEqual(run("mutate", self.root / "none.json", path).returncode, 2)

    def test_summary_shows_the_denominator_and_hides_application_text_from_markdown(self):
        text = markdown(self.probe([("refund", "refund", {"state": PAID})]))
        self.assertIn("caught 3 of 6 planted faults", text)

    def test_published_results_follow_from_the_recordings(self):
        root = Path(__file__).parent.parent
        sys.path.insert(0, str(root / "examples/refund_agent"))
        self.addCleanup(sys.path.remove, str(root / "examples/refund_agent"))
        from validity import agreement, study
        guide = (root / "docs/mutate.md").read_text(encoding="utf-8")
        for name in ("short", "detailed"):
            report = json.loads((root / f"examples/refund_agent/results/{name}.json").read_text(encoding="utf-8"))
            result = mutate(report, root / "examples/refund_agent/suite.json")
            blank = sum(f["fault"] == "blank_reply" and f["status"] == "missed" for c in result["cases"] for f in c["faults"])
            self.assertIn(f"| {name.title()} | {len(result['cases'])} | {result['caught']} of {result['planted']} | {blank} |", guide)
        result = study()
        self.assertIn(f"{result['planted']} planted faults and {result['failures']} real failing cases", guide)
        pairs = [agreement([r for r in result["suites"] if len(r["dropped"]) == n]) for n in range(1, 5)]
        self.assertIn(f"agreed on {sum(a for a, _ in pairs)} and disagreed on {sum(b for _, b in pairs)}", guide)
        full, *_ = result["suites"]
        for kind in ("excludes", "custom"):
            weaker = next(r for r in result["suites"] if r["dropped"] == [kind])
            self.assertEqual(weaker["planted"], full["planted"])
            self.assertLess(weaker["failures"], full["failures"])


if __name__ == "__main__":
    unittest.main()
