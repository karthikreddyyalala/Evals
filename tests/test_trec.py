import unittest

from ky_evals.trec import evaluate, verify

QRELS = "1 0 A 1\n1 0 B 0\n2 0 D 1"
RUN = "1 Q0 A 1 2 demo\n1 Q0 B 2 2 demo\n2 Q0 D 2 3 demo\n2 Q0 C 1 1 demo"


class TrecTests(unittest.TestCase):
    def test_scores_override_rank_and_break_ties_by_descending_id(self):
        data = evaluate(QRELS, RUN, [1, 5])
        self.assertEqual(data["1"]["P_1"], 0)
        self.assertEqual(data["2"]["P_1"], 1)
        self.assertEqual(data["all"]["P_5"], 0.2)
        self.assertEqual(data["all"]["recall_5"], 1)
        self.assertAlmostEqual(data["1"]["ndcg_cut_5"], 0.63093, places=5)

    def test_reject_ambiguous_inputs(self):
        for q, r in [(QRELS, RUN+"\n1 Q0 A 2 2 demo"), (QRELS+"\n1 0 A 0", RUN),
                     (QRELS, RUN.replace("2 demo", "nan demo")),
                     (QRELS, RUN.replace("3 demo", "3 other")),
                     (QRELS.replace("A 1", "A 2"), RUN), (QRELS, RUN.splitlines()[0]),
                     (QRELS.replace("D 1", "D 0"), RUN), ("", "")]:
            with self.assertRaises(ValueError):
                evaluate(q, r, [5])

    def test_reference_must_cover_every_cell(self):
        data = evaluate(QRELS, RUN, [5])
        lines = [f"{m} {q} {v:.4f}" for q, row in data.items() for m, v in row.items()]
        self.assertEqual(verify(data, "\n".join(lines)), 9)
        for bad in (lines[:-1], lines + lines[:1], lines[:-1] + ["ndcg_cut_5 all 0"]):
            with self.assertRaises(ValueError):
                verify(data, "\n".join(bad))

    def test_pinned_example_rejects_modified_input(self):
        from examples.trec_validation import validate
        with self.assertRaisesRegex(ValueError, "checksum"):
            validate({"qrels.test": b"modified", "results.test": b"", "out.test.aq": b""})
