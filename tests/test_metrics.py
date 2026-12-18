import unittest

from ky_evals.metrics import score


class RetrievalTests(unittest.TestCase):
    def test_rank_and_cutoff(self):
        result = score(["B", "C", "D", "A"], ["A", "C"], 3)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["hits"], ["C"])
        self.assertEqual(result["missing"], ["A"])
        self.assertEqual(result["precision"], 1 / 3)
        self.assertEqual(result["recall"], 1 / 2)
        self.assertEqual(result["rr"], 1 / 2)
        # Only the second rank hits, against two ideal hits at ranks 1 and 2.
        self.assertAlmostEqual(result["ndcg"], 0.6309297536 / 1.6309297536)

    def test_short_list_penalizes_empty_slots(self):
        result = score(["A"], ["A", "C"], 3)
        self.assertEqual(result["precision"], 1 / 3)
        self.assertEqual(result["recall"], 0.5)
        self.assertAlmostEqual(result["ndcg"], 1 / 1.6309297536)

    def test_ideal_ranking_truncates_at_k(self):
        result = score(["C", "A", "F"], ["A", "F", "C"], 2)
        self.assertEqual(result["hits"], ["C", "A"])
        self.assertEqual(result["missing"], ["F"])
        self.assertEqual(result["ndcg"], 1)
        self.assertEqual(result["rr"], 1)

    def test_no_hits(self):
        for ranked in ([], ["B", "A"]):
            result = score(ranked, ["A"], 1)
            for metric in ("precision", "recall", "rr", "ndcg"):
                self.assertEqual(result[metric], 0)

    def test_unscored_states_are_distinct(self):
        self.assertEqual(score([], None, 3), {"status": "insufficient_evidence"})
        self.assertEqual(score([], [], 3), {"status": "unanswerable"})

    def test_invalid_input_including_duplicates_after_cutoff(self):
        for field in ("ranked", "relevant"):
            for bad in ("A", ["A", "B", "A"], [""], ["  "], [1], [[]]):
                args = dict(ranked=["B"], relevant=["C"], k=1)
                args[field] = bad
                with self.subTest(**args), self.assertRaisesRegex(ValueError, field):
                    score(**args)
        for k in (True, False, -1, 0, 1.0, "2", None):
            with self.subTest(k=k), self.assertRaisesRegex(ValueError, "k"):
                score([], None, k)

    def test_order_and_cutoff_invariants(self):
        relevant = ["A", "C"]
        base = score(["A", "B"], relevant, 2)
        reordered = score(["B", "A"], relevant, 2)
        for metric in ("precision", "recall"):
            self.assertEqual(base[metric], reordered[metric])
        self.assertLess(reordered["ndcg"], base["ndcg"])
        self.assertEqual(base, score(["A", "B", "C"], relevant, 2))
        self.assertGreater(score(["A", "B", "C"], relevant, 3)["recall"], base["recall"])
