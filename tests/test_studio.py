import http.client
import json
from threading import Thread
import unittest
from urllib.parse import urlencode

from ky_evals.conversations import demo
from ky_evals.conversation_gate import decide
from ky_evals.studio import experiment, server, DEFAULTS


def form(mode="refund", **overrides):
    return {**{k: str(v) for k, v in DEFAULTS.items()}, "mode": mode,
            "critical": "[]", "baseline": "", "candidate": "", **overrides}


class StudioTests(unittest.TestCase):
    def test_matches_cli_and_finds_bad_turn(self):
        result, report = experiment(form())
        expected = decide(demo(), demo(True), dict(DEFAULTS, schema_version=1, critical_ids=[]))
        self.assertEqual(result, expected)
        self.assertEqual(report["issues"], [
            dict(id="refund-b", turn=1, rules=["calls", "forbidden_tool"])])

    def test_threshold_boundary(self):
        self.assertEqual(experiment(form("clean", max_tokens="380"))[0]["decision"], "pass")
        blocked, _ = experiment(form("clean", max_tokens="379"))
        self.assertEqual(blocked["violations"], [dict(rule="max_tokens", actual=380, limit=379)])
        self.assertEqual(experiment(form("slow"))[0]["violations"][0]["rule"], "max_p95_ms")

    def test_import_and_critical_session(self):
        rows = demo()
        rows[0]["turns"][1]["observed"] = {}
        data = json.dumps(rows)
        result, _ = experiment(form("custom", baseline=data, candidate=data,
                                    critical='["refund-a"]', max_failed_sessions="1"))
        self.assertEqual(result["violations"], [dict(rule="critical_session", id="refund-a")])

    def test_incompatible_or_invalid_inputs(self):
        rows = demo()
        rows[0]["turns"][0]["prompt"] = "changed"
        for params in [form("custom", baseline=json.dumps(demo()), candidate=json.dumps(rows)),
                       form("custom", baseline='[{"a":1,"a":2}]', candidate="[]"),
                       form(max_tokens="-1"), form("other"), form(critical='["unknown"]')]:
            with self.assertRaises(ValueError):
                experiment(params)


class StudioHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server(0)
        cls.thread = Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.origin = "http://127.0.0.1:%d" % cls.httpd.server_port

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join()

    def request(self, data=None, **headers):
        client = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        try:
            client.request("GET" if data is None else "POST", "/", data,
                           {"Content-Type": "application/x-www-form-urlencoded",
                            "Origin": self.origin, **headers})
            response = client.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, response.read().decode()
        finally:
            client.close()

    def test_local_render_and_policy_edit(self):
        status, page = self.request()
        self.assertEqual(status, 200)
        for label in ("Release blocked", "refund-b", "Turn 1", "Forbidden tool", "decision.json"):
            self.assertIn(label, page)
        status, page = self.request(urlencode(form("clean")))
        self.assertEqual(status, 200)
        self.assertIn("Release passed", page)

    def test_no_remote_origin_or_duplicate_fields(self):
        self.assertEqual(self.request(Host="example.org")[0], 403)
        self.assertEqual(self.request("", Origin="https://example.org")[0], 403)
        self.assertEqual(self.request(urlencode(form()) + "&mode=clean")[0], 400)
        # Reject at the headers without racing a body write against socket close on Windows.
        self.assertEqual(self.request("", **{"Content-Length": "99999999"})[0], 413)

    def test_html_escaping_and_redaction(self):
        rows = demo(True)
        rows[1]["id"] = "<script>alert(1)</script>"
        data = json.dumps(rows)
        status, page = self.request(urlencode(form("custom", baseline=data, candidate=data)))
        self.assertEqual(status, 200)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("eligibility", page)
        status, page = self.request(urlencode(form("custom", baseline="private", candidate=data)))
        self.assertEqual(status, 400)
        self.assertNotIn("private", page)

    def test_download_matches_gate_and_script_is_served(self):
        import base64
        import re
        _, page = self.request()
        for name, expected in (("decision", experiment(form())[0]),
                               ("policy", experiment(form())[0]["policy"])):
            match = re.search(fr'download="{name}.json" href="data:application/json;base64,([^"]+)"', page)
            self.assertIsNotNone(match)
            self.assertEqual(json.loads(base64.b64decode(match.group(1))), expected)
        client = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        try:
            client.request("GET", "/studio.js")
            response = client.getresponse()
            self.assertEqual(response.getheader("Content-Type"), "text/javascript")
            self.assertIn(b"form.onsubmit", response.read())
        finally:
            client.close()
