import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest

from ky_evals.local_inference import LocalChat, compare_qa_runs, deterministic_sample, run_qa


class Server(BaseHTTPRequestHandler):
    reply = None
    request = None

    def log_message(self, *args):
        pass

    def do_POST(self):
        type(self).request = (self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        status, headers, data = type(self).reply
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)


def valid_reply(text="Paris", finish="stop", model="local"):
    return (200, {"Content-Type": "application/json"}, json.dumps({
        "model": model, "choices": [{"message": {"content": text}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 2}
    }).encode())


class LocalInferenceTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.client = LocalChat(self.base, "local")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_actual_local_http_and_usage(self):
        Server.reply = valid_reply()
        output = self.client.complete("Where?", "Paris is the capital.")
        self.assertEqual(output["answer"], "Paris")
        self.assertEqual(output["prompt_tokens"], 12)
        self.assertEqual(output["completion_tokens"], 2)
        self.assertGreaterEqual(output["latency_ms"], 0)
        path, payload = Server.request
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(payload["temperature"], 0)
        self.assertEqual(payload["seed"], 42)
        self.assertIn("Paris is the capital.", payload["messages"][1]["content"])
        self.assertNotIn("references", payload)

    def test_one_shot_prompt_is_explicit_and_keeps_question_last(self):
        Server.reply = valid_reply()
        client = LocalChat(self.base, "local", prompt_style="one-shot")
        client.complete("Where?", "Paris is the capital.")
        messages = Server.request[1]["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertEqual(messages[2]["content"], "Lima")
        self.assertIn("Paris", messages[-1]["content"])
        with self.assertRaises(ValueError):
            LocalChat(self.base, "local", prompt_style="unknown")

    def test_reject_nonlocal_redirect_and_wrong_model(self):
        for url in ("https://127.0.0.1:1234", "http://example.com:1234",
                    "http://localhost:1234", "http://127.0.0.1:1234/x", "http://127.0.0.1:1234?x",
                    "http://user@127.0.0.1:1234"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                LocalChat(url, "local")
        Server.reply = (302, {"Location": "http://example.com"}, b"")
        with self.assertRaises(OSError):
            self.client.complete("Q", "C")
        Server.reply = valid_reply(model="other")
        with self.assertRaises(ValueError):
            self.client.complete("Q", "C")

    def test_missing_and_truncated_outputs_count_as_zero(self):
        cases = {"x":{"question":"Q","context":"C","references":["Paris"]}}
        Server.reply = valid_reply(finish="length")
        report = run_qa(cases, self.client)
        self.assertEqual(report["evaluation"]["coverage"], 0)
        self.assertEqual(report["evaluation"]["means"]["exact_match"], 0)
        self.assertEqual(report["outputs"]["x"]["status"], "truncated")
        Server.reply = (500, {}, b"error")
        report = run_qa(cases, self.client)
        self.assertEqual(report["outputs"]["x"]["status"], "error")
        self.assertEqual(report["evaluation"]["coverage"], 0)

    def test_interrupted_and_malformed_response_are_missing(self):
        cases = {"x":{"question":"Q","context":"C","references":["Paris"]}}
        for reply in ((200, {"Content-Length": "1000"}, valid_reply()[2]),
                      (200, {}, b'{"choices": invalid}')):
            with self.subTest(reply=reply):
                Server.reply = reply
                report = run_qa(cases, self.client)
                self.assertEqual(report["outputs"]["x"]["status"], "error")
                self.assertEqual(report["evaluation"]["coverage"], 0)

    def test_paired_gate_blocks_regressions_and_partial_coverage(self):
        cases = {"x":{"question":"Q","context":"C","references":["Paris"]}}
        Server.reply = valid_reply()
        baseline = run_qa(cases, self.client)
        Server.reply = valid_reply(finish="length")
        candidate = run_qa(cases, self.client)
        comparison = compare_qa_runs(baseline, candidate)
        self.assertEqual(comparison["gate"]["decision"], "block")
        self.assertEqual(comparison["metrics"]["exact_match"]["regressions"], ["x"])
        self.assertEqual(comparison["metrics"]["f1"]["regressions"], ["x"])
        self.assertEqual(compare_qa_runs(baseline, baseline)["gate"]["decision"], "pass")
        with self.assertRaises(ValueError):
            compare_qa_runs(baseline, dict(candidate, sample_ids=["other"]))

    def test_sample_is_independent_of_input_order(self):
        cases = {str(i): i for i in range(60)}
        first = deterministic_sample(cases, 24)
        self.assertEqual(len(first), 24)
        self.assertEqual(list(first), list(deterministic_sample(dict(reversed(list(cases.items()))), 24)))
        for n in (0, 61, True):
            with self.assertRaises(ValueError):
                deterministic_sample(cases, n)
