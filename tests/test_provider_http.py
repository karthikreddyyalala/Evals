"""Exercise the wire protocol against a real loopback HTTP test server."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import unittest
from unittest.mock import patch

from ky_evals import providers, openai_adapter
from tests.test_providers import fixture, ENV


def responses(provider):
    if provider == "openai":
        return {"status": "completed", "usage": {"input_tokens": 10, "output_tokens": 2},
                "output": [{"type": "message", "role": "assistant", "status": "completed",
                            "content": [{"type": "output_text", "text": "private reference"}]}]}
    if provider == "anthropic":
        return {"stop_reason": "end_turn", "role": "assistant", "usage": {"input_tokens": 10, "output_tokens": 2},
                "content": [{"type": "text", "text": "different"}]}
    return {"done": True, "done_reason": "stop", "prompt_eval_count": 10, "eval_count": 2,
            "message": {"role": "assistant", "content": "private reference"}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, payload, dict(self.headers.items())))
        if self.path == "/redirect":
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/openai")
            self.end_headers()
            return
        provider = self.path.lstrip("/")
        body = json.dumps(responses(provider)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body) + (100 if self.server.short_read else 0)))
        self.end_headers()
        self.wfile.write(body)


class ProviderHTTPTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.calls = []
        self.server.short_read = False
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 3)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.endpoints = {name: self.base + "/" + name for name in providers.ENDPOINTS}

    def test_real_http_uses_correct_wire_contract_for_each_provider(self):
        with patch.dict(providers.ENDPOINTS, self.endpoints):
            result = providers.compare(*fixture(), env=ENV)
        self.assertEqual([r["passed"] for r in result["models"]], [2, 0, 2])
        self.assertEqual([r["output_tokens"] for r in result["models"]], [4, 4, 4])
        self.assertEqual(len(self.server.calls), 6)
        self.assertNotIn("private reference", json.dumps(result))
        for path, payload, headers in self.server.calls:
            headers = {name.lower(): value for name, value in headers.items()}
            self.assertNotIn("private", json.dumps(payload))
            if path == "/openai":
                self.assertEqual(headers["authorization"], "Bearer first-key")
                self.assertFalse(payload["store"])
                self.assertNotIn("x-api-key", headers)
            elif path == "/anthropic":
                self.assertEqual(headers["x-api-key"], "second-key")
                self.assertEqual(headers["anthropic-version"], "2023-06-01")
                self.assertNotIn("authorization", headers)
            else:
                self.assertFalse(payload["stream"])
                self.assertNotIn("authorization", headers)
                self.assertNotIn("x-api-key", headers)

    def test_complete_json_with_truncated_http_framing_is_rejected(self):
        self.server.short_read = True
        with patch.dict(providers.ENDPOINTS, self.endpoints):
            with self.assertRaisesRegex(ValueError, "case 1 failed"):
                providers.compare(*fixture(), env=ENV)
        self.assertEqual(len(self.server.calls), 1)

    def test_redirect_is_not_followed_or_retried(self):
        with patch.dict(providers.ENDPOINTS, dict(self.endpoints, openai=self.base + "/redirect")):
            with self.assertRaisesRegex(ValueError, "case 1 failed"):
                providers.compare(*fixture(), env=ENV)
        self.assertEqual([row[0] for row in self.server.calls], ["/redirect"])

    def test_structured_adapter_rejects_truncated_http_framing(self):
        self.server.short_read = True
        with patch.object(openai_adapter, "_ENDPOINT", self.base + "/openai"):
            with self.assertRaises(ValueError):
                openai_adapter._http_transport({"model": "dummy"}, "dummy-key", 5)
