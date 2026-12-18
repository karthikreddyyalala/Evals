import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from ky_evals.__main__ import plan, replay
from ky_evals.report import render


class ReportTest(unittest.TestCase):
    def run_fixture(self, spec, unscored=False):
        with tempfile.TemporaryDirectory() as tmp:
            args = Namespace(plan=Path(tmp, "plan"), cases=Path("examples/cases.jsonl"),
                             baseline=Path("examples/base.jsonl"), candidate=Path("examples/new.jsonl"))
            args.plan.write_text(json.dumps(spec), encoding="utf8")
            if unscored:
                args.cases = Path(tmp, "cases")
                args.cases.write_text("".join(json.dumps(dict(json.loads(line), relevant=labels)) + "\n"
                    for line, labels in zip(Path("examples/cases.jsonl").read_text().splitlines(),
                                            [None, [], None])), encoding="utf8")
            return replay(args)

    def test_offline_report(self):
        report = self.run_fixture(plan("Refund policy", 3))
        html = render(report)
        for text in ["Refund policy", "2 / 3", "66.7%", "0.750", "refund", "Regression",
                     "Missing", "Recall@3", "Precision@3", "nDCG@3", "MRR@3",
                     "insufficient_evidence", "viewport", *report["sha256"].values()]:
            self.assertIn(text, html)
        self.assertNotRegex(html, r"(?i)<script|<link|<img|url\(|@import")

    def test_one_metric_and_hostile_text(self):
        payload = '<script>alert("x")</script>'
        data = self.run_fixture(plan(payload, 3, ["coverage"], ["ranked_ids", "complete_labels"]))
        data["rows"][0]["candidate"]["hits"].append(payload)
        data["sha256"][payload] = payload
        html = render(data)
        self.assertNotIn("<script>", html)
        self.assertGreaterEqual(html.count("&lt;script&gt;"), 4)
        self.assertIn("Recall@3", html)
        self.assertNotIn("MRR@", html)

    def test_no_scores(self):
        html = render(self.run_fixture(plan("No labels", 3), unscored=True))
        self.assertIn("No scored cases", html)
        self.assertIn("unanswerable", html)
        self.assertIn("0 / 3", html)
