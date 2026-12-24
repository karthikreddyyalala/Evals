"""One shell, one policy and a verdict that explains itself on every Studio page."""
from html import unescape
import http.client
import json
import re
from threading import Thread
import unittest
from urllib.parse import urlencode

from ky_evals.conversations import demo
from ky_evals.studio import DEFAULTS, results, server

PAGES = ("/dashboard", "/try", "/", "/design", "/providers", "/calibrate")
CSP = ("default-src 'none'; style-src 'self'; font-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def fields(mode="refund", **overrides):
    return {**{k: str(v) for k, v in DEFAULTS.items()}, "mode": mode,
            "critical": "[]", "baseline": "", "candidate": "", **overrides}


def custom(before, after, **overrides):
    return results(fields("custom", baseline=json.dumps(before), candidate=json.dumps(after), **overrides))


def text(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


class ShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server(0)
        cls.thread = Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join()

    def request(self, path, data=None, **headers):
        client = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=5)
        try:
            client.request("GET" if data is None else "POST", path, data and urlencode(data),
                           {"Content-Type": "application/x-www-form-urlencoded",
                            "Origin": f"http://127.0.0.1:{self.httpd.server_port}", **headers})
            response = client.getresponse()
            return response.status, response.headers, response.read()
        finally:
            client.close()

    def test_every_page_has_the_same_navigation_and_marks_where_you_are(self):
        menus = set()
        for path in PAGES:
            with self.subTest(path=path):
                page = self.request(path)[2].decode()
                nav = re.search(r'<nav aria-label="Studio">.*?</nav>', page, re.S).group()
                self.assertEqual(re.findall(r'href="([^"]+)"', nav), list(PAGES))
                self.assertEqual(re.findall(r'href="([^"]+)" aria-current="page"', nav), [path])
                menus.add(nav.replace(' aria-current="page"', ""))
                self.assertEqual(page.count("<h1"), 1)
        self.assertEqual(len(menus), 1)

    def test_strict_policy_and_nothing_inline_or_remote(self):
        for path in PAGES:
            with self.subTest(path=path):
                _, headers, body = self.request(path)
                page = body.decode()
                self.assertEqual(headers["Content-Security-Policy"], CSP)
                self.assertNotRegex(page, r"\sstyle=|<style|\son[a-z]+=|<script(?! defer src=\"/)")
                self.assertNotRegex(page, r'(?:src|href)="(?:https?:)?//')

    def test_assets_are_local_and_guarded(self):
        for path, kind in (("/studio.css", "text/css; charset=utf-8"), ("/geist.woff2", "font/woff2"),
                           ("/geist-mono.woff2", "font/woff2")):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual((status, headers["Content-Type"]), (200, kind))
                self.assertTrue(body)
                self.assertEqual(self.request(path, Host="example.org")[0], 403)
        css = self.request("/studio.css")[2].decode()
        self.assertNotRegex(css, r"https?:|data:|@import")
        for path in ("/GEIST-OFL.txt", "/static/studio.css", "/../studio.py", "/studio.css/../studio.py"):
            self.assertEqual(self.request(path)[0], 404)

    def test_errors_that_replace_the_page_keep_the_navigation(self):
        for path, data, status in (("/missing", None, 404), ("/draft", {"goal": "x"}, 400),
                                   ("/review", {"plan": "{}"}, 400)):
            with self.subTest(path=path):
                code, _, body = self.request(path, data)
                self.assertEqual(code, status)
                self.assertIn(b'<nav aria-label="Studio">', body)
                self.assertIn(b'role="alert"', body)

    def test_verdict_comes_before_the_limits(self):
        page = self.request("/")[2].decode()
        self.assertLess(page.index("Release blocked"), page.index('name="max_tokens"'))


class VerdictTests(unittest.TestCase):
    def test_guilty_turn_is_marked_and_explained(self):
        html = results(fields())
        self.assertEqual(len(re.findall(r'<li data-state="bad"', html)), 1)
        self.assertIn("Turn 1 of refund-b", text(html))
        self.assertIn("Can I get my money back for A?", text(html))
        self.assertIn("Not allowed", text(html))

    def test_every_violation_is_listed(self):
        page = text(results(fields(max_p95_ms="1", max_tokens="1", max_cost_microusd="1")))
        for reason in ("Failed conversations", "Reply time", "Total cost", "Total tokens",
                       "Forbidden tool", "Wrong steps"):
            self.assertIn(reason, page)

    def test_custom_recordings_never_show_their_text(self):
        rows = demo(True)
        rows[1]["turns"][0]["prompt"] = "SECRET prompt"
        rows[1]["turns"][0]["actual"][1]["args"] = {"card": "SECRET card"}
        before = demo()
        before[1]["turns"][0]["prompt"] = "SECRET prompt"
        html = custom(before, rows)
        self.assertIn("Turn 1 of refund-b", text(html))
        self.assertNotIn("SECRET", html)

    def test_limits_do_not_invent_a_guilty_turn(self):
        html = results(fields("clean", max_tokens="379"))
        self.assertIn("Release blocked", html)
        self.assertNotIn('data-state="bad"', html)
        self.assertIn("380", html)
        self.assertIn("379", html)

    def test_slow_turn_is_marked_only_when_it_breaks_the_limit(self):
        self.assertEqual(results(fields("slow")).count('data-state="slow"'), 1)
        self.assertNotIn('data-state="slow"', results(fields("slow", max_p95_ms="840")))

    def test_accepted_old_failure_is_not_blamed(self):
        rows = demo()
        rows[0]["turns"][1]["observed"] = {}
        html = custom(rows, rows, max_failed_sessions="1")
        self.assertIn("Release passed", html)
        self.assertNotIn('data-state="bad"', html)
        self.assertIn('data-state="known"', html)
        self.assertIn("Still failing", html)

    def test_costs_that_differ_never_look_equal(self):
        html = text(results(fields("clean", max_cost_microusd="599")))
        self.assertIn("$0.000600", html)
        self.assertIn("$0.000599", html)

    def test_many_conversations_put_failures_first(self):
        before, after = [], []
        for i in range(30):
            for rows, bad in ((before, False), (after, i == 29)):
                row = demo(bad)[1]
                row["id"] = f"c-{i:02}"
                rows.append(row)
        html = custom(before, after, max_cost_microusd="99999", max_tokens="99999")
        self.assertLess(html.index("c-29"), html.index("c-00"))
        self.assertIn("more conversations", html)


if __name__ == "__main__":
    unittest.main()
