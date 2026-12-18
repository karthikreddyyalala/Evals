"""Requirements must map to justified metrics or explicit blockers."""

import unittest

from ky_evals.planning import recommend


class PlanningTests(unittest.TestCase):
    def test_preserves_request_order_and_ignores_extra_evidence(self):
        result = recommend(
            ["ranking", "first_hit", "coverage", "precision"],
            ["complete_labels", "ranked_ids", "latency"],
        )
        self.assertEqual(result, {
            "metrics": ["ndcg", "rr", "recall", "precision"],
            "blocked": {},
        })

    def test_unknown_dimension_never_uses_retrieval_as_a_proxy(self):
        result = recommend(["answer_quality", "first_hit"], ["ranked_ids", "complete_labels"])
        self.assertEqual(result["metrics"], ["rr"])
        self.assertEqual(list(result["blocked"]), ["answer_quality"])
        self.assertIn("unsupported", result["blocked"]["answer_quality"].lower())

    def test_lists_missing_evidence_for_every_requested_dimension(self):
        dimensions = ["coverage", "precision", "first_hit", "ranking"]
        for evidence in ([], ["ranked_ids"], ["complete_labels"], ["partial_labels"]):
            with self.subTest(evidence=evidence):
                result = recommend(dimensions, evidence)
                self.assertEqual(result["metrics"], [])
                self.assertEqual(list(result["blocked"]), dimensions)
                for explanation in result["blocked"].values():
                    for field in ("ranked_ids", "complete_labels"):
                        self.assertEqual(field in explanation, field not in evidence)

    def test_rejects_invalid_fields(self):
        with self.assertRaisesRegex(ValueError, "dimensions"):
            recommend([], [])
        for bad in (None, 0, "coverage", ("x",), [1], [[]], [""], ["  "], ["x", "x"]):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "dimensions"):
                    recommend(bad, [])
                with self.assertRaisesRegex(ValueError, "evidence"):
                    recommend(["coverage"], bad)
