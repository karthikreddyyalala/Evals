import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import Mock

from ky_evals.pipeline import templates, run, collect
from ky_evals.scenarios import draft


def fixture():
    plan = draft("Search policies, answer questions and process refunds.", "Return order A?")
    for i, case in enumerate(plan["cases"]):
        case["review"] = dict(decision="accept" if i % 3 == 0 else "reject",
                              reason="Fixture scope", evidence=["policy-v2"])
    gold, actual = templates(plan)
    for doc, values in [(gold, [{"relevant":["A"], "k":2}, "Yes", {"calls":[], "state":{}}]),
                        (actual, [["B","A"], "Yes", {"calls":[], "state":{}}])]:
        for key, value in zip(doc["cases"], values):
            doc["cases"][key] = value
    return plan, gold, actual


class PipelineTests(unittest.TestCase):
    def test_reviewed_tasks_only(self):
        plan, gold, actual = fixture()
        self.assertEqual(list(gold["cases"]), [c["id"] for c in plan["cases"][::3]])
        self.assertTrue(all(v is None for v in templates(plan)[0]["cases"].values()))
        report = run(plan, gold, actual)
        self.assertEqual(report["decision"], "pass")
        self.assertEqual(report["results"][0]["metrics"]["rr"], 0.5)
        self.assertNotIn("Return order", json.dumps(report))

    def test_all_failures_and_no_raw_values(self):
        plan, gold, actual = fixture()
        first, second, third = actual["cases"]
        actual["cases"].update({first:["B"], second:"private answer",
            third:{"calls":[{"tool":"write", "args":{"note":"private"}}], "state":{"x":1}}})
        result = run(plan, gold, actual)
        self.assertEqual(result["decision"], "block")
        self.assertEqual(result["failed"], 3)
        self.assertEqual(result["results"][2]["issues"], ["calls", "state"])
        self.assertNotIn("private", json.dumps(result))

    def test_rejects_stale_missing_extra_and_swapped_inputs(self):
        plan, gold, actual = fixture()
        for invalid in (dict(actual, review_sha256="other"), dict(actual, cases={}),
                        dict(actual, cases=dict(actual["cases"], extra=[])), gold):
            with self.assertRaises(ValueError):
                run(plan, gold, invalid)
        plan["cases"][0]["review"]["reason"] = "different"
        with self.assertRaises(ValueError):
            run(plan, gold, actual)

    def test_empty_and_unreviewed_suites_fail_closed(self):
        plan, _, _ = fixture()
        for case in plan["cases"]:
            case["review"]["decision"] = "reject"
        with self.assertRaises(ValueError):
            templates(plan)
        plan["cases"][0]["review"] = None
        with self.assertRaises(ValueError):
            templates(plan)

    def test_preflight_and_prompt_isolation(self):
        plan, gold, actual = fixture()
        callback = Mock(side_effect=list(actual["cases"].values()))
        with self.assertRaises(ValueError):
            collect(plan, templates(plan)[0], callback, 3)
        with self.assertRaises(ValueError):
            collect(plan, gold, callback, 2)
        callback.assert_not_called()
        self.assertEqual(collect(plan, gold, callback, 3), actual)
        self.assertEqual([c.args for c in callback.call_args_list],
                         [(c["task"], c["prompt"]) for c in plan["cases"][::3]])

    def test_malformed_app_output_stops_before_next_case(self):
        plan, gold, _ = fixture()
        callback = Mock(return_value=["duplicate", "duplicate"])
        with self.assertRaisesRegex(ValueError, "case 1"):
            collect(plan, gold, callback, 3)
        callback.assert_called_once()

    def test_cli_exit_codes(self):
        plan, gold, actual = fixture()
        with TemporaryDirectory() as tmp:
            paths = [Path(tmp)/s for s in ("plan", "gold", "actual")]
            def execute():
                for path, obj in zip(paths, [plan, gold, actual]):
                    path.write_text(json.dumps(obj), encoding="utf-8")
                return subprocess.run([sys.executable, "-m", "ky_evals.pipeline", *paths], capture_output=True)
            self.assertEqual(execute().returncode, 0)
            actual["cases"][list(actual["cases"])[1]] = "No"
            self.assertEqual(execute().returncode, 1)
            gold["cases"].clear()
            self.assertEqual(execute().returncode, 2)
