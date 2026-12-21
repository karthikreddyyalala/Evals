import json
import unittest
from unittest.mock import Mock

from tests.test_providers import fixture
from ky_evals.pipeline import templates
from ky_evals.semantic import assess


class SemanticTests(unittest.TestCase):
    def test_paraphrase_cannot_override_gate(self):
        plan, gold, _ = fixture()
        _, actual = templates(plan)
        actual["cases"] = dict.fromkeys(gold["cases"], "candidate")
        judge = Mock(side_effect=[json.dumps(dict(verdict=v, rationale="reason", evidence_ids=[]))
                                  for v in ("pass", "abstain")])
        data = assess(plan, gold, actual, judge, "demo", 2)
        self.assertEqual(data["exact"]["decision"], "block")
        self.assertEqual(data["counts"], {"pass": 1, "fail": 0, "abstain": 1})
        self.assertEqual(len(data["labels"]), 2)
        self.assertNotIn("private review", str(judge.call_args_list))
        self.assertEqual(json.loads(judge.call_args.args[0])["evidence"], "private reference")

    def test_preflight(self):
        plan, gold, _ = fixture()
        _, actual = templates(plan)
        actual["cases"] = dict.fromkeys(gold["cases"], "candidate")
        judge = Mock()
        for cap in (1, True, 31):
            with self.assertRaises(ValueError):
                assess(plan, gold, actual, judge, "demo", cap)
        with self.assertRaises(ValueError):
            assess(plan, gold, templates(plan)[1], judge, "demo", 2)
        judge.assert_not_called()
