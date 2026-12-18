"""Label compilation needs independent reviewers and complete agreement."""

import unittest

from ky_evals.dataset import compile_cases


def review(reviewer, labels, case_id="a"):
    return dict(case_id=case_id, corpus="v1", reviewer=reviewer, relevant=labels)


class DatasetTests(unittest.TestCase):
    def test_preserves_case_order_and_sorts_agreed_ids(self):
        records = [
            review("one", ["C", "A"], "b"), review("one", []),
            review("two", []), review("two", ["A", "C"], "b"),
        ]
        self.assertEqual(compile_cases(records), [
            dict(case_id="b", corpus="v1", relevant=["A", "C"]),
            dict(case_id="a", corpus="v1", relevant=[]),
        ])
        self.assertEqual(records[0]["relevant"], ["C", "A"])

    def test_requires_two_complete_reviews_and_unanimity_even_with_more(self):
        for votes in (([],), (["A"],), ([], ["A"]), (None, None),
                      (["A"], ["A"], None), (["A"], ["A"], ["B"])):
            with self.subTest(votes=votes):
                records = [review(str(i), vote) for i, vote in enumerate(votes)]
                self.assertEqual(compile_cases(records), [
                    dict(case_id="a", corpus="v1", relevant=None),
                ])

    def test_duplicate_reviewer_or_mismatched_corpus_rejected(self):
        first = review("one", ["A"])
        for second in (first, review("one", []), review(" one ", ["A"]),
                       dict(review("two", []), corpus="v2")):
            with self.subTest(second=second), self.assertRaises(ValueError):
                compile_cases([first, second])

    def test_strict_schema(self):
        valid = review("r", ["A"])
        for records in ([], None, {}, [1], [dict(valid, extra=False)]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                compile_cases(records)
        for field in valid:
            incomplete = valid.copy()
            del incomplete[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                compile_cases([incomplete])
            invalid = (["A", "A"], [" "], [1], "A") if field == "relevant" else ("", " ", 1, None)
            for value in invalid:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    compile_cases([{**valid, field: value}])
