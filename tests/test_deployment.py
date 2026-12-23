"""Real-process release smoke checks (no browser, provider keys or network)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import queue
import re
import subprocess
import sys
import threading
import unittest
from urllib.parse import urlencode

from ky_evals.studio import DEFAULTS


class ReleaseHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "ky_evals.studio", "--port", "0"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        cls.addClassCleanup(cls.stop)
        ready = queue.Queue()
        reader = threading.Thread(target=lambda: ready.put(cls.process.stdout.readline()), daemon=True)
        reader.start()
        line = ready.get(timeout=15)
        reader.join(timeout=1)
        match = re.fullmatch(r"Open http://127\.0\.0\.1:(\d+)/dashboard\n", line)
        if not match:
            raise RuntimeError("Studio did not print its loopback address")
        cls.port = int(match[1])
        cls.host = f"127.0.0.1:{cls.port}"
        cls.origin = f"http://{cls.host}"

    @classmethod
    def stop(cls):
        if cls.process.poll() is None:
            cls.process.terminate()
        try:
            cls.process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
            cls.process.communicate(timeout=10)

    def request(self, path="/", body=None, headers=None):
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)) as client:
            client.request("GET" if body is None else "POST", path, body, headers or {})
            response = client.getresponse()
            raw = response.read()
            self.assertEqual(int(response.getheader("Content-Length")), len(raw))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, dict(response.getheaders()), raw.decode("utf-8")

    def form(self, mode):
        return urlencode({**DEFAULTS, "mode": mode, "baseline": "", "candidate": "", "critical": "[]"})

    def test_public_local_pages_have_restrictive_headers(self):
        for path in ("/", "/dashboard", "/design", "/try", "/providers", "/calibrate"):
            with self.subTest(path=path):
                status, headers, page = self.request(path)
                self.assertEqual(status, 200)
                self.assertIn("<html", page)
                self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
                self.assertIn("form-action 'self'", headers["Content-Security-Policy"])
        for path in ("/studio.js", "/review.js", "/providers.js", "/calibrate.js"):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Content-Type"], "text/javascript")
                self.assertTrue(body.strip())
        self.assertEqual(self.request("/nonexistent")[0], 404)

    def test_concurrent_requests_are_isolated(self):
        headers = {"Content-Type": "application/x-www-form-urlencoded", "Origin": self.origin}
        jobs = ["clean", "refund", "slow"] * 12

        def evaluate(mode):
            status, _, page = self.request(body=self.form(mode), headers=headers)
            return status, "Release passed" in page, "Release blocked" in page

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(evaluate, jobs))
        for mode, result in zip(jobs, results):
            self.assertEqual(result, (200, mode == "clean", mode != "clean"))
        self.assertIn("Release blocked", self.request()[2])

    def test_origin_host_and_request_bounds(self):
        headers = {"Content-Type": "application/x-www-form-urlencoded", "Origin": self.origin}
        self.assertEqual(self.request(headers={"Host": "attacker.invalid"})[0], 403)
        self.assertEqual(self.request(body="", headers={"Content-Type": headers["Content-Type"]})[0], 403)
        self.assertEqual(self.request(body="", headers={**headers, "Origin": "https://attacker.invalid"})[0], 403)
        self.assertEqual(self.request(body="", headers={**headers, "Content-Length": "99999999"})[0], 413)
        self.assertEqual(self.request(body="", headers={**headers, "Content-Type": "application/json"})[0], 400)

    def test_ambiguous_http_framing_rejected(self):
        body = self.form("clean").encode()

        def post(extra):
            with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
                client.putrequest("POST", "/")
                client.putheader("Origin", self.origin)
                client.putheader("Content-Type", "application/x-www-form-urlencoded")
                client.putheader("Content-Length", str(len(body)))
                client.putheader(*extra)
                client.endheaders(body)
                response = client.getresponse()
                response.read()
                return response.status

        self.assertEqual(post(("Content-Length", str(len(body)))), 400)
        self.assertEqual(post(("Transfer-Encoding", "chunked")), 400)


if __name__ == "__main__":
    unittest.main()
