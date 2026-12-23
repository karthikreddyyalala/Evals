"""Published agent results must follow from the recorded replies and the committed cases."""
import json
from pathlib import Path
import unittest

from ky_evals.suite import _compare, _failures, _load_suite, _loader, _summary

ROOT = Path(__file__).parent.parent
SUITE = ROOT / "examples/refund_agent/suite.json"


class RefundAgentTests(unittest.TestCase):
    def test_recorded_replies_reproduce_every_published_verdict(self):
        config, cases = _load_suite(SUITE, None)
        load, reports = _loader(SUITE.parent), []
        for name in ("short", "detailed"):
            report = json.loads((SUITE.parent / f"results/{name}.json").read_text(encoding="utf-8"))
            self.assertEqual([row["id"] for row in report["cases"]], [case["id"] for case in cases])
            for case, row in zip(cases, report["cases"]):
                for trial in row["trials"]:
                    with self.subTest(prompt=name, case=case["id"]):
                        self.assertEqual(trial["passed"], not _failures(case, trial, config["k"], load))
            self.assertEqual(_summary(report["cases"], cases, config), report["summary"])
            reports.append(report)
        change = _compare(reports[1]["cases"], cases, reports[0])
        guide = (ROOT / "docs/refund-agent.md").read_text(encoding="utf-8")
        low, high = change["group_interval_95"]
        for text in (f"{reports[0]['summary']['pass_rate']:.1%}", f"{reports[1]['summary']['pass_rate']:.1%}",
                     f"{reports[1]['summary']['pass_hat_k']['5']:.1%}", f"{low * 100:+.1f} to {high * 100:+.1f}",
                     f"{len(change['improved'])} cases improved and {len(change['regressed'])} got worse"):
            self.assertIn(text, guide)

    def test_published_grader_results_follow_from_the_recorded_verdicts(self):
        guide = (ROOT / "docs/grader.md").read_text(encoding="utf-8")
        for model in ("llama3.2:3b", "qwen2.5:7b"):
            rows = json.loads((SUITE.parent / f"results/grader-{model.replace(':', '-')}.json").read_text(encoding="utf-8"))["rows"]
            for check, wording in (("window", "strict"), ("window_plain", "plain")):
                pairs = [(r["truth"], r["verdict"]) for r in rows if r["check"] == check]
                caught, accepted = pairs.count(("fail", "fail")), pairs.count(("pass", "pass"))
                decided = [pair for pair in pairs if pair[1] in ("pass", "fail")]
                line = next(x for x in guide.splitlines() if x.startswith(f"| `{model}`, {wording}")).replace("*", "")
                self.assertEqual(line.split(" | ")[1:], [f"{caught} of 18", f"{accepted} of 9", str(len(pairs) - len(decided)),
                                                         f"{(caught + accepted) / len(decided):.0%} |"])


if __name__ == "__main__":
    unittest.main()
