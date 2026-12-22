import base64
from http.client import HTTPConnection
import json
import re
from threading import Thread
import unittest
from urllib.parse import urlencode

from ky_evals.scenarios import draft, review
from ky_evals.studio import server

GOAL = "Answer customer questions"
EXAMPLE = "Can I return order A?"


class DesignerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = server(0)
        cls.thread = Thread(target=cls.service.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.service.shutdown()
        cls.service.server_close()
        cls.thread.join()

    def request(self, path, fields=None, origin=None):
        conn = HTTPConnection("127.0.0.1", self.service.server_port, timeout=5)
        try:
            headers = {"Origin": origin or f"http://127.0.0.1:{self.service.server_port}",
                       "Content-Type": "application/x-www-form-urlencoded"}
            conn.request("GET" if fields is None else "POST", path,
                         None if fields is None else urlencode(fields), headers)
            response = conn.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, response.read().decode()
        finally:
            conn.close()

    def download(self, page, name):
        match = re.search(fr'download="{name}.json" href="data:application/json;base64,([^"]+)"', page)
        self.assertIsNotNone(match)
        return json.loads(base64.b64decode(match.group(1)))

    def test_navigation(self):
        self.assertIn('href="/design"', self.request("/")[1])
        status, page = self.request("/design")
        self.assertEqual(status, 200)
        self.assertIn('href="/"', page)
        self.assertIn('action="/draft"', page)
        self.assertIn('src="/review.js"', page)
        self.assertEqual(self.request("/review.js")[0], 200)

    def test_draft_matches_cli_and_escapes_user_text(self):
        example = "<script>alert(1)</script>"
        status, page = self.request("/draft", dict(goal=GOAL, example=example))
        self.assertEqual(status, 200)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn(example, page)
        self.assertEqual(self.download(page, "draft"), draft(GOAL, example))
        self.assertEqual(page.count("<fieldset"), 3)
        self.assertIn("https://aclanthology.org/", page)

    def test_manual_task_override(self):
        status, page = self.request("/draft", dict(goal="Help", example=EXAMPLE,
                                                  retrieval="on", actions="on"))
        self.assertEqual(status, 200)
        self.assertEqual(page.count("<fieldset"), 6)

    def test_review_matches_cli(self):
        plan = draft(GOAL, EXAMPLE)
        fields = {"plan": json.dumps(plan)}
        for i, case in enumerate(plan["cases"]):
            choice = "accept" if i == 0 else "reject"
            fields.update({f"choice{i}": choice, f"reason{i}": "Test reason",
                           f"evidence{i}": "doc-a\ndoc-b" if i == 0 else ""})
            case["review"] = dict(decision=choice, reason="Test reason",
                                  evidence=["doc-a","doc-b"] if i == 0 else [])
        status, page = self.request("/review", fields)
        self.assertEqual(status, 200)
        self.assertEqual(self.download(page, "reviewed"), review(plan))
        self.assertEqual(self.download(page, "decisions"), plan)
        fields["evidence0"] = ""
        self.assertEqual(self.request("/review", fields)[0], 400)

    def test_fail_closed(self):
        for fields in ({"goal":"unknown", "example":"private"},
                       {"goal":GOAL, "example":"private", "openai":"on"},
                       [("goal", GOAL),("goal", GOAL),("example","private")]):
            status, page = self.request("/draft", fields)
            self.assertEqual(status, 400)
            self.assertNotIn("private", page)
        self.assertEqual(self.request("/draft", {}, "https://example.org")[0], 403)
        self.assertEqual(self.request("/review", {"plan":"{}"})[0], 400)

    def test_import_model_draft_and_reject_changed_criteria(self):
        def rewrite(prompt):
            return json.dumps([dict(slot=x["slot"], query=f'Question {x["slot"]}?')
                               for x in json.loads(prompt)["slots"]])
        plan = draft(GOAL, EXAMPLE, complete=rewrite)
        status, page = self.request("/draft", {"imported": json.dumps(plan)})
        self.assertEqual(status, 200)
        self.assertIn("Question 0?", page)
        plan["cases"][0]["criterion"] = "untrusted"
        self.assertEqual(self.request("/draft", {"imported": json.dumps(plan)})[0], 400)

    def test_nine_case_form_round_trip(self):
        from html import unescape
        status, page = self.request("/draft", dict(goal="Search policies, answer questions and process refunds.",
                                                   example="What about A & B's orders?"))
        self.assertEqual(status, 200)
        fields = {"plan": unescape(re.search('name="plan" value="([^"]+)"', page).group(1))}
        for i in range(9):
            fields.update({f"choice{i}": "accept", f"reason{i}": "Relevant",
                           f"evidence{i}": "policy-v2"})
        status, result = self.request("/review", fields)
        self.assertEqual(status, 200)
        self.assertEqual(len(self.download(result, "reviewed")["accepted"]), 9)
        self.assertEqual(self.request("/review", dict(fields, extra="forged"))[0], 400)

    def test_review_rejects_prepopulated_decisions_and_duplicate_evidence(self):
        plan = draft(GOAL, EXAMPLE)
        plan["cases"][0]["review"] = dict(decision="accept", reason="preselected", evidence=["ref"])
        self.assertEqual(self.request("/draft", {"imported": json.dumps(plan)})[0], 400)
        plan["cases"][0]["review"] = None
        fields = {"plan": json.dumps(plan)}
        for i in range(3):
            fields.update({f"choice{i}": "accept", f"reason{i}": "Relevant",
                           f"evidence{i}": "same\r\n same "})
        self.assertEqual(self.request("/review", fields)[0], 400)

    def test_run_form_matches_cli_and_reports_specific_error(self):
        from ky_evals.pipeline import run
        plan = draft(GOAL, EXAMPLE)
        fields = {"plan": json.dumps(plan)}
        for i in range(3):
            fields.update({f"choice{i}": "accept" if i == 0 else "reject",
                           f"reason{i}": "Confirmed", f"evidence{i}": "doc-1"})
        status, page = self.request("/review", fields)
        self.assertEqual(status, 200)
        decisions = self.download(page, "decisions")
        self.assertIn('action="/run"', page)
        self.assertIn('for="expected0"', page)
        self.assertIn("Exact answer text", page)
        data = dict(plan=json.dumps(decisions), expected0="Yes", observed0="No")
        status, page = self.request("/run", data)
        self.assertEqual(status, 200)
        gold = self.download(page, "expected")
        actual = self.download(page, "observed")
        self.assertEqual(self.download(page, "report"), run(decisions, gold, actual))
        self.assertIn("text mismatch", page)
        status, page = self.request("/run", dict(data, expected0="  "))
        self.assertEqual(status, 400)
        self.assertIn("expected0", page)

    def test_three_task_demo_and_origin(self):
        status, page = self.request("/try")
        self.assertEqual(status, 200)
        self.assertIn("Synthetic", page)
        self.assertEqual(page.count('class="test-case"'), 3)
        self.assertIn('role="status"', page)
        self.assertEqual(self.request("/run", {}, "https://example.org")[0], 403)
        self.assertEqual(self.request("/run", {"plan":"{}"})[0], 400)

    def test_rejected_suite_has_no_run_form(self):
        plan = draft(GOAL, EXAMPLE)
        fields = {"plan": json.dumps(plan)}
        for i in range(3):
            fields.update({f"choice{i}": "reject", f"reason{i}": "Out of scope", f"evidence{i}": ""})
        status, page = self.request("/review", fields)
        self.assertEqual(status, 200)
        self.assertNotIn('action="/run"', page)
        self.assertIn("No cases selected", page)

    def test_provider_setup(self):
        self.assertIn('/providers', self.request('/')[1])
        self.assertIn('providers.js', self.request('/providers')[1])
        fields = dict(provider1="openai", model1="test", provider2="anthropic", model2="",
                      provider3="ollama", model3="local:8b", max_requests="10",
                      max_output_tokens="256", timeout_seconds="60")
        status, body = self.request('/providers', fields)
        self.assertEqual(status, 200)
        config = self.download(body, 'providers')
        self.assertEqual(config['models'], [dict(provider='openai', model='test'),
                                            dict(provider='ollama', model='local:8b')])
        self.assertEqual(config['max_requests'], 10)
        self.assertIn('OPENAI_API_KEY', body)
        self.assertNotIn('ANTHROPIC_API_KEY', body)
        for edit in (dict(model1="sk-test"), dict(model1="<bad>"), dict(timeout_seconds="0"),
                     dict(model1="", model3=""), dict(api_key="private")):
            code, error = self.request('/providers', dict(fields, **edit))
            self.assertEqual(code, 400)
            self.assertNotIn('private', error)
            self.assertNotIn('<bad>', error)

    def test_export_without_scoring(self):
        from tests.test_providers import fixture
        plan, gold, _ = fixture()
        fields = dict(plan=json.dumps(plan), expected0="private reference", expected1="private reference",
                      observed0="", observed1="", export="expected")
        code, body = self.request('/run', fields)
        self.assertEqual(code, 200)
        self.assertEqual(self.download(body, "expected"), gold)
        self.assertNotIn('report.json', body)
        self.assertIn('/providers', body)

    def test_calibration_round_trip(self):
        from ky_evals.pipeline import templates
        from ky_evals.semantic import assess
        from tests.test_providers import fixture
        plan, gold, _ = fixture()
        _, actual = templates(plan)
        actual["cases"] = dict.fromkeys(gold["cases"], "candidate")
        report = assess(plan, gold, actual, lambda _: json.dumps(dict(
            verdict="pass", rationale="hidden rationale", evidence_ids=[])), "<demo>", 2)
        fields = dict(report=json.dumps(report), labels="")
        self.assertIn('/calibrate', self.request('/')[1])
        self.assertIn('/calibrate.js', self.request('/calibrate')[1])
        self.assertEqual(self.request('/calibrate.js')[0], 200)
        self.assertEqual(self.request('/calibrate', fields, 'https://example.org')[0], 403)
        code, page = self.request('/calibrate', fields)
        self.assertEqual(code, 200)
        self.assertNotIn("hidden rationale", page)
        labels = self.download(page, "labels")
        self.assertEqual(labels, report["labels"])
        fields["labels"] = json.dumps(labels)
        self.assertIn("No scored pairs", self.request('/calibrate', fields)[1])
        labels[0]["human"] = "fail"
        fields["labels"] = json.dumps(labels)
        code, page = self.request('/calibrate', fields)
        self.assertEqual(code, 200)
        self.assertNotIn("<demo>", page)
        self.assertIn("50%", page)
        data = self.download(page, "calibration")
        self.assertEqual(data["criteria"]["equivalence"]["metrics"]["fn"], 1)
        labels[0]["case_sha256"] = "0" * 64
        fields["labels"] = json.dumps(labels)
        self.assertEqual(self.request('/calibrate', fields)[0], 400)
        self.assertEqual(self.request('/calibrate', dict(fields, report="{}"))[0], 400)

    def test_calibration_example(self):
        page = self.request('/calibrate')[1]
        self.assertIn('Try the return policy example', page)
        self.assertIn('Synthetic', page)
        self.assertIn('2 of 3 pairs scored', page)
        self.assertIn('Agreement 50.0%', page)
        self.assertIn('Missed failures 1', page)
        self.assertNotIn('download=', page)

    def test_dashboard_round_trips(self):
        status, page = self.request('/dashboard')
        self.assertEqual(status, 200)
        for route in ('/try', '/design', '/providers', '/calibrate', '/'):
            with self.subTest(route=route):
                self.assertIn(f'href="{route}"', page)
                code, view = self.request(route)
                self.assertEqual(code, 200)
                self.assertIn('href="/dashboard"', view)
        self.assertEqual(self.request('/dashboard', {})[0], 400)

    def test_comparison_upload(self):
        from tests.test_providers import ENV, fixture, response
        from ky_evals.providers import compare
        self.assertIn('comparison-file', self.request('/providers')[1])
        fields = dict(report=json.dumps(compare(*fixture(), env=ENV, transport=response)))
        code, body = self.request('/comparison', fields)
        self.assertEqual(code, 200)
        self.assertIn('2 disagreements', body)
        self.assertEqual(self.request('/comparison', dict(report='{}'))[0], 400)
        self.assertEqual(self.request('/comparison', fields, 'https://example.org')[0], 403)
