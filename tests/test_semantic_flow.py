"""Exercise the review and calibration commands without a provider account."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ky_evals.pipeline import templates
from tests.test_providers import fixture


def offline_judge(prompt):
    return json.dumps(dict(verdict="pass", evidence_ids=[], rationale="Synthetic verdict"))


class SemanticFlowTests(unittest.TestCase):
    def test_offline_review_and_calibration(self):
        with tempfile.TemporaryDirectory() as folder:
            def save(name, data):
                path = Path(folder, name)
                path.write_text(json.dumps(data), encoding="utf8")
                return str(path)

            def command(module, *args, code=0):
                result = subprocess.run([sys.executable, "-m", "ky_evals." + module, *args],
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, code, result.stderr)
                return json.loads(result.stdout)

            plan, gold, _ = fixture()
            _, observed = templates(plan)
            observed["cases"] = dict.fromkeys(gold["cases"], "different wording")
            files = [save("decisions.json", plan), save("expected.json", gold),
                     save("observed.json", observed)]
            preview = command("semantic", *files, code=1)
            self.assertEqual(preview["planned_calls"], 2)
            report = command("semantic", *files, "--judge", "tests.test_semantic_flow:offline_judge",
                             "--judge-id", "offline", "--max-calls", "2", code=1)
            self.assertEqual(report["exact"], preview["exact"])
            path = save("report.json", report)
            labels = command("semantic_calibration", path)
            self.assertEqual(labels, report["labels"])
            labels[0]["human"] = "fail"
            result = command("semantic_calibration", path, save("labels.json", labels))
            self.assertEqual(result["criteria"]["equivalence"]["coverage"], 0.5)
