import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

from ky_evals.__main__ import replay
from ky_evals.dashboard import render_dashboard


def fixture():
    return replay(Namespace(plan=Path("examples/suite.json"), cases=Path("examples/cases.jsonl"),
                            baseline=Path("examples/base.jsonl"), candidate=Path("examples/new.jsonl")))


JUDGE = dict(case_id="refund", criterion="groundedness", judge_id="fixture-v1",
             verdict="abstain", status="missing_evidence", rationale="No passage",
             evidence_ids=[], case_sha256="a"*64, problem_sha256="b"*64, rubric_sha256="c"*64)


class DashboardTests(unittest.TestCase):
    def test_dashboard_contents_and_filter_controls(self):
        html = render_dashboard(fixture())
        for fragment in ('id="case-search"', 'id="case-filter"', 'id="case-count"',
                         'data-state="regression"', 'data-state="excluded"',
                         'Recall@3', '66.7%', '2 / 3', 'Input fingerprints',
                         'Excluded', 'insufficient_evidence'):
            self.assertIn(fragment, html)
        self.assertIn('aria-live="polite"', html)
        self.assertNotIn("http://", html)

    def test_actual_csp_and_escaping(self):
        hostile = '</script><img src=x onerror=alert(1)>'
        report = fixture()
        report["plan"]["goal"] = hostile
        report["rows"][0]["case_id"] = hostile
        report["rows"][0]["candidate"]["hits"].append(hostile)
        judge = dict(JUDGE, rationale=hostile)
        result = render_dashboard(report, [judge])
        self.assertNotIn(hostile, result)
        self.assertGreaterEqual(result.count("&lt;/script&gt;"), 4)
        script = re.search(r"<script>(.*?)</script>", result, re.S).group(1)
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + digest + "'", result)
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("unsafe-eval", result)

    def test_judge_section_and_validation(self):
        html = render_dashboard(fixture(), [JUDGE])
        for fragment in ('Answer judgments', 'groundedness', 'Abstain', 'No passage',
                         'fixture-v1', 'id="judge-filter"', 'data-verdict="abstain"'):
            self.assertIn(fragment, html)
        with self.assertRaises(ValueError):
            render_dashboard(fixture(), [dict(JUDGE, verdict="unknown")])
        with self.assertRaises(ValueError):
            render_dashboard(fixture(), [JUDGE, JUDGE])

    def test_invalid_reports_fail_closed(self):
        for mutation in ("nan", "duplicate", "unknown_status", "invalid_metric"):
            report = fixture()
            if mutation == "nan":
                report["rows"][0]["baseline"]["recall"] = float("nan")
            elif mutation == "duplicate":
                report["rows"].append(report["rows"][0])
            elif mutation == "unknown_status":
                report["rows"][0]["baseline"]["status"] = "maybe"
            else:
                report["plan"]["metrics"] = ["unknown"]
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                render_dashboard(report)

    def test_aggregate_is_recomputed_from_rows(self):
        report = fixture()
        original = render_dashboard(report)
        report.update(total=100, scored=100, coverage=1, means=None, regressions={})
        self.assertEqual(original, render_dashboard(report))

    @unittest.skipUnless(shutil.which("node"), "Node only needed for optional script behavior test")
    def test_filter_script_behavior(self):
        script = re.search(r"<script>(.*?)</script>", render_dashboard(fixture(), [JUDGE]), re.S).group(1)
        harness = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
function control(value='') {
  return {value, textContent:'', events:{}, addEventListener(name, fn){this.events[name]=fn;}};
}
function item(state, text) {
  return {hidden:false,textContent:text,getAttribute(){return state;}};
}
const elements = {
  'case-search':control(), 'case-filter':control('all'), 'case-count':control(),
  'judge-search':control(), 'judge-filter':control('all'), 'judge-count':control()
};
const cases = [item('regression','refund Missing A'),item('improvement','policy Hits B'),item('excluded','unknown')];
const judges = [item('abstain','no evidence'),item('pass','supported')];
global.document = {
  getElementById:id=>elements[id],
  querySelectorAll:s=>s==='[data-state]'?cases:judges
};
require('node:vm').runInThisContext(fs.readFileSync(0,'utf8'));
assert.equal(elements['case-count'].textContent,'3 of 3 shown');
elements['case-filter'].value='regression';
elements['case-filter'].events.change();
assert.deepEqual(cases.map(x=>x.hidden),[false,true,true]);
elements['case-search'].value='missing a';
elements['case-search'].events.input();
assert.equal(elements['case-count'].textContent,'1 of 3 shown');
elements['case-search'].value='absent';
elements['case-search'].events.input();
assert.equal(elements['case-count'].textContent,'0 of 3 shown');
elements['judge-filter'].value='abstain';
elements['judge-filter'].events.change();
assert.deepEqual(judges.map(x=>x.hidden),[false,true]);
assert.equal(elements['judge-count'].textContent,'1 of 2 shown');
"""
        subprocess.run(["node", "-e", harness], input=script, text=True, capture_output=True, check=True)

    def test_cli_benchmark_comparison(self):
        report = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            filename = Path(tmp, "benchmark.json")
            filename.write_text(json.dumps(dict(comparisons={"candidate": report})), encoding="utf8")
            result = subprocess.run([sys.executable, "-m", "ky_evals.dashboard", str(filename),
                                     "--comparison", "candidate"], capture_output=True, check=True)
            self.assertIn(b"<!doctype html>", result.stdout)
            bad = subprocess.run([sys.executable, "-m", "ky_evals.dashboard", str(filename),
                                  "--comparison", "missing"], capture_output=True)
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(bad.stdout, b"")
