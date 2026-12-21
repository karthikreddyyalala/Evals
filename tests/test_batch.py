import json
import subprocess
import sys
import unittest

from ky_evals.scenarios import batch, draft, review, validate_draft
from ky_evals.conversations import _digest
from tests import test_designer_ui as ui


class BatchTests(unittest.TestCase):
    def test_independent_cases(self):
        result = batch(ui.GOAL, ["First?", "Second?"], ["answers"])
        self.assertEqual(result["cases"], [c for s in ["First?", "Second?"]
                         for c in draft(ui.GOAL, s, ["answers"])["cases"]])
        validate_draft(result)
        with self.assertRaises(ValueError):
            review(result)
        result["cases"].pop()
        result.pop("draft_sha256")
        result["draft_sha256"] = _digest(result)
        with self.assertRaises(ValueError):
            validate_draft(result)

    def test_limits(self):
        for inputs in ([], ["A", " A "], ["A", " "], ["A", "B", "C", "D"], "AB"):
            with self.assertRaises(ValueError):
                batch(ui.GOAL, inputs)
        self.assertEqual(batch(ui.GOAL, ["A"]), draft(ui.GOAL, "A"))

    def test_cli(self):
        args = [sys.executable, "-m", "ky_evals.scenarios", "draft", ui.GOAL,
                "--example", "A", "--example", "B"]
        self.assertEqual(json.loads(subprocess.check_output(args)), batch(ui.GOAL, ["A", "B"]))
        self.assertEqual(subprocess.run(args + ["--preview"], capture_output=True).returncode, 2)


class BatchStudioTests(unittest.TestCase):
    setUpClass = classmethod(ui.DesignerTests.setUpClass.__func__)
    tearDownClass = classmethod(ui.DesignerTests.tearDownClass.__func__)
    request = ui.DesignerTests.request
    download = ui.DesignerTests.download

    def test_full_review(self):
        fields = dict(goal=ui.GOAL, example="A\r\nB\r\nC", retrieval="on", answers="on", actions="on")
        code, body = self.request("/draft", fields)
        self.assertEqual(code, 200)
        plan = self.download(body, "draft")
        self.assertEqual(len(plan["cases"]), 27)
        form = dict(plan=json.dumps(plan))
        for i in range(27):
            form.update({f"choice{i}":"accept", f"reason{i}":"Relevant", f"evidence{i}":"policy"})
        code, body = self.request("/review", form)
        self.assertEqual(code, 200)
        self.assertEqual(len(self.download(body, "reviewed")["accepted"]), 27)
        self.assertEqual(self.request("/draft", dict(fields, example="A\nB\nC\nD"))[0], 400)
