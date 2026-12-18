"""Exercise pairing and aggregation independently of the retrieval formulas."""

import unittest

from ky_evals.compare import compare


def case(key, relevant):
    return {"case_id": key, "corpus": "v1", "relevant": relevant}


def run(key, ranked):
    return {"case_id": key, "corpus": "v1", "ranked": ranked}


def fake_score(ranked, relevant, k):
    if relevant is None:
        return {"status": "insufficient_evidence"}
    if not relevant:
        return {"status": "unanswerable"}
    quality = float(relevant[0] in ranked[:k])
    return dict(status="ok", precision=quality / 2, recall=quality,
                rr=quality / 4, ndcg=quality / 8, hits=[], missing=[])


class CompareTests(unittest.TestCase):
    def test_pairs_by_id_preserving_case_order_and_ignores_unscored_rows_in_means(self):
        cases = [case("b", ["B"]), case("a", ["A"]), case("c", None), case("d", [])]
        baseline = [run("a", []), run("c", []), run("d", []), run("b", ["B"])]
        candidate = [run("b", ["X", "B"]), run("d", []), run("c", []), run("a", ["A"])]
        report = compare(cases, baseline, candidate, 2, scorer=fake_score)
        self.assertEqual(report["total"], 4)
        self.assertEqual(report["scored"], 2)
        self.assertEqual(report["coverage"], 0.5)
        rows = report["rows"]
        self.assertEqual([row["case_id"] for row in rows], ["b", "a", "c", "d"])
        self.assertEqual(rows[0]["baseline"], fake_score(["B"], ["B"], 2))
        self.assertEqual(rows[1]["candidate"], fake_score(["A"], ["A"], 2))
        self.assertEqual(rows[2]["baseline"]["status"], "insufficient_evidence")
        self.assertEqual(rows[3]["candidate"]["status"], "unanswerable")
        half = dict(precision=.25, recall=.5, rr=.125, ndcg=.0625)
        full = dict(precision=.5, recall=1., rr=.25, ndcg=.125)
        self.assertEqual(report["means"], dict(baseline=half, candidate=full, delta=half))
        self.assertNotIn("pass", report)

    def test_regression_is_negative(self):
        report = compare([case("a", ["A"])], [run("a", ["A"])],
                         [run("a", ["X", "A"])], 1, scorer=fake_score)
        self.assertEqual(report["means"]["delta"]["recall"], -1)

    def test_no_evidence_has_no_means(self):
        results = [run("a", [])]
        report = compare([case("a", None)], results, results, 3, scorer=fake_score)
        self.assertEqual(report["coverage"], 0)
        self.assertIsNone(report["means"])

    def test_rejects_invalid_inputs_before_scoring(self):
        def unexpected(*args):
            self.fail("Invalid dataset reached the scorer")

        inputs = [[case("a", ["A"])], [run("a", [])], [run("a", [])]]
        for i, records in enumerate(inputs):
            record = records[0]
            field = "relevant" if i == 0 else "ranked"
            malformed = [None, [], {}, [1], [record, record], [{"case_id": "a", "corpus": "v1"}],
                         [dict(record, case_id=" ")], [dict(record, case_id=1)],
                         [dict(record, corpus="")], [dict(record, corpus="v2")],
                         [dict(record, case_id="unpaired")], [dict(record, **{field: "A"})]]
            for bad in malformed:
                args = inputs.copy()
                args[i] = bad
                with self.subTest(i=i, bad=bad), self.assertRaises(ValueError):
                    compare(*args, 1, scorer=unexpected)
        for k in (True, 0, -1, 1.5):
            with self.subTest(k=k), self.assertRaises(ValueError):
                compare(*inputs, k, scorer=unexpected)


class MetricSelectionTests(unittest.TestCase):
    def test_single_pass_selection_keeps_scores(self):
        runs = [run("a", ["A"])]
        report = compare([case("a", ["A"])], runs, runs, 1,
                         scorer=fake_score, metrics=iter(["rr"]))
        self.assertEqual(report["means"]["baseline"], {"rr": 0.25})
        self.assertEqual(report["rows"][0]["candidate"]["rr"], 0.25)
