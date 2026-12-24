"""Real-process release smoke checks (no browser, provider keys or network)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import http.client
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from ky_evals.studio import DEFAULTS, server


@contextmanager
def running_studio(command, timeout=90):
    """Wait for a real subprocess's banner without blocking on a stdout pipe."""
    with tempfile.TemporaryDirectory() as directory:
        stdout = Path(directory) / "stdout.log"
        stderr = Path(directory) / "stderr.log"
        with stdout.open("wb") as out, stderr.open("wb") as err:
            process = subprocess.Popen(command, stdout=out, stderr=err)
        try:
            deadline = time.monotonic() + timeout
            while True:
                status = process.poll()
                if status is not None:
                    raise RuntimeError(f"Studio exited with exit {status}: {stderr.read_text(errors='replace')[-1000:].strip()}")
                banner = stdout.read_bytes().split(b"\n", 1)
                if len(banner) == 2:
                    line = banner[0].rstrip(b"\r")
                    match = re.fullmatch(rb"Open http://127\.0\.0\.1:(\d+)/dashboard", line)
                    if not match or not 1 <= int(match[1]) <= 65535:
                        raise RuntimeError(f"Invalid Studio startup banner: {line[:200]!r}")
                    yield int(match[1])
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Studio startup timed out after {timeout}s; stderr: "
                                       f"{stderr.read_text(errors='replace')[-1000:].strip()}")
                time.sleep(min(.05, remaining))
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


class StudioStartupTests(unittest.TestCase):
    def test_loopback_server_does_not_resolve_dns(self):
        # Some runners delay or fail localhost reverse lookups. The app binds
        # an explicit IPv4 address and does not need a DNS-derived name.
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected DNS lookup")):
            with server(0) as studio:
                self.assertEqual(studio.server_name, "127.0.0.1")
                self.assertEqual(studio.server_address, ("127.0.0.1", studio.server_port))

    def test_delayed_banner_is_accepted(self):
        command = [sys.executable, "-c", "import time; time.sleep(.2); "
                   "print('Open http://127.0.0.1:12345/dashboard', flush=True); time.sleep(10)"]
        with running_studio(command, timeout=5) as port:
            self.assertEqual(port, 12345)

    def test_early_exit_reports_stderr(self):
        command = [sys.executable, "-c", "import sys; sys.stderr.write('startup failed\\n'); sys.exit(7)"]
        with self.assertRaisesRegex(RuntimeError, "exit 7.*startup failed"):
            with running_studio(command, timeout=5):
                self.fail("Unexpected ready signal")

    def test_no_banner_times_out_with_diagnostic(self):
        command = [sys.executable, "-c", "import time; time.sleep(10)"]
        with self.assertRaisesRegex(TimeoutError, "Studio startup timed out"):
            with running_studio(command, timeout=.1):
                self.fail("Unexpected ready signal")


class ReleaseHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        studio = running_studio([sys.executable, "-m", "ky_evals.studio", "--port", "0"])
        cls.port = studio.__enter__()
        cls.addClassCleanup(studio.__exit__, None, None, None)
        cls.host = f"127.0.0.1:{cls.port}"
        cls.origin = f"http://{cls.host}"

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
        status, headers, body = self.request("/studio.css")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/css; charset=utf-8"))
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
