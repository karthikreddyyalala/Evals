import json
import subprocess
import sys
import unittest

from examples.benchmark import benchmark, search


class BenchmarkTests(unittest.TestCase):
    def test_real_rankings_and_expected_directions(self):
        result = benchmark()
        self.assertEqual(result, benchmark())
        labels = result["cases"]
        self.assertEqual(len(labels), 24)
        self.assertEqual(len({r["family"] for r in result["families"]}), 12)
        comparisons = result["comparisons"]
        improved = comparisons["baseline_to_candidate"]
        regressed = comparisons["candidate_to_regression"]
        self.assertEqual(improved["scored"], 24)
        self.assertGreater(improved["means"]["delta"]["recall"], 0)
        self.assertLess(regressed["means"]["delta"]["recall"], 0)
        self.assertEqual(regressed["regressions"]["recall"],
                         ["refund-direct", "refund-paraphrase"])
        self.assertEqual(result["runs"]["baseline"][0]["ranked"],
                         search(result["queries"][0]["query"], expand=False))

    def test_cli_and_no_live_service(self):
        run = subprocess.run([sys.executable, "-m", "examples.benchmark"],
                             capture_output=True, check=True)
        out = json.loads(run.stdout)
        self.assertEqual(out["fixture"], "synthetic_support_v1")
        self.assertEqual(out["comparisons"]["baseline_to_candidate"]["total"], 24)
        self.assertEqual(len(out["queries"]), 24)

    def test_search_is_not_hardcoded_case_id(self):
        self.assertIn("refund", search("refund window", expand=False))
        self.assertNotIn("refund", search("reimbursement", expand=False))
        self.assertIn("refund", search("reimbursement", expand=True))
        self.assertNotIn("refund", search("reimbursement", expand=True, omitted={"refund"}))
        self.assertEqual(search("unrelated astronomy"), [])
