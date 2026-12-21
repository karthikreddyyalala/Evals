import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ky_evals.registry import METRICS, describe
from ky_evals.workbench import catalog


class WorkbenchTests(unittest.TestCase):
    def test_catalog_tracks_registry(self):
        methods = catalog()
        for name in METRICS:
            self.assertEqual(methods[name]["definition"], describe(name)["definition"])
        for method in methods.values():
            for field in ("source", "requires", "limitations", "definition", "mode"):
                self.assertTrue(method[field])
        self.assertEqual(methods["groundedness"]["mode"], "observation")
        self.assertEqual(methods["release"]["mode"], "policy")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "ky_evals.workbench", *args],
                              capture_output=True, text=True)

    def test_lookup(self):
        self.assertIn("context", json.loads(self.cli("methods", "groundedness").stdout)["requires"])
        self.assertEqual(self.cli("methods", "unsupported").returncode, 2)

    def test_block_and_control(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "result")
            result = self.cli("run", out, "--families", "examples/families.jsonl")
            self.assertEqual(result.returncode, 1, result.stderr)
            read = lambda name: json.loads((out / name).read_text(encoding="utf8"))
            self.assertEqual(read("gate.json")["decision"], "block")
            self.assertEqual(read("uncertainty.json")["status"], "incomplete_coverage")
            self.assertIn("refund", (out / "dashboard.html").read_text(encoding="utf8"))
            self.assertEqual(read("report.json")["sha256"]["cases"], read("gate.json")["sha256"]["cases"])
            self.assertEqual(self.cli("run", out).returncode, 2)
            self.assertEqual(read("gate.json")["decision"], "block")
            passed = self.cli("run", Path(tmp, "control"), "--candidate", "examples/base.jsonl")
            self.assertEqual(passed.returncode, 0, passed.stderr)
            self.assertEqual(json.loads(passed.stdout)["decision"], "pass")

    def test_invalid_inputs_publish_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "bad")
            for flag in ("--families", "--policy", "--candidate"):
                result = self.cli("run", out, flag, "examples/suite.json")
                self.assertEqual(result.returncode, 2)
                self.assertFalse(out.exists())
                self.assertEqual(result.stdout, "")
