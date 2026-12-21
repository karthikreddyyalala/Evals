import unittest

from ky_evals.comparison_view import render
from ky_evals.providers import compare
from tests.test_providers import ENV, fixture, response


class ComparisonViewTests(unittest.TestCase):
    def setUp(self):
        self.report = compare(*fixture(), env=ENV, transport=response)

    def test_side_by_side(self):
        html = render(self.report)
        self.assertIn('2 / 2', html)
        self.assertIn('0 / 2', html)
        self.assertIn('P95 latency', html)
        self.assertIn('Input tokens', html)
        self.assertNotIn('private reference', html)
        self.assertIn('2 disagreements', html)

    def test_incompatible_or_misleading_report(self):
        model = self.report["models"][1]
        for key, value in [('review_sha256', 'wrong'), ('passed', 2), ('results', []),
                           ('p95_ms', -1), ('input_tokens', True)]:
            old = model[key]
            model[key] = value
            with self.assertRaises(ValueError):
                render(self.report)
            model[key] = old

    def test_missing_counts(self):
        model = self.report["models"][0]
        model["results"][0]["metrics"]["output_tokens"] = None
        model["output_tokens"] = None
        self.assertIn("Unavailable", render(self.report))
