import json
import unittest
from unittest.mock import Mock
from ky_evals.pipeline import templates
from ky_evals.providers import compare, preview
from ky_evals.scenarios import draft


def fixture(goal="Answer support questions"):
    plan = draft(goal, "Refund order A?")
    for i, case in enumerate(plan["cases"]):
        case["review"] = dict(decision="accept" if i < 2 else "reject",
                              reason="private review", evidence=["private-doc"])
    gold, _ = templates(plan)
    gold["cases"] = dict.fromkeys(gold["cases"], "private reference")
    config = dict(schema_version=1, models=[dict(provider=p, model="test-v1")
                  for p in ("openai","anthropic","ollama")],
                  max_requests=6, max_output_tokens=256, timeout_seconds=20)
    return plan, gold, config


ENV = dict(OPENAI_API_KEY="first-key", ANTHROPIC_API_KEY="second-key", EVALS_ALLOW_REMOTE="1")


def response(request, timeout):
    usage = dict(input_tokens=10, output_tokens=2)
    if request.host == "api.openai.com":
        return dict(status="completed", usage=usage, output=[dict(type="message", role="assistant",
                    status="completed", content=[dict(type="output_text", text="private reference")])])
    if request.host == "api.anthropic.com":
        return dict(stop_reason="end_turn", role="assistant", usage=usage,
                    content=[dict(type="text", text="different")])
    return dict(done=True, done_reason="stop", prompt_eval_count=10, eval_count=2,
                message=dict(role="assistant", content="private reference"))


class ProviderTests(unittest.TestCase):
    def test_preview_needs_no_credentials(self):
        data = preview(*fixture())
        self.assertEqual(data["request_count"], 6)
        self.assertEqual(data["max_total_output_tokens"], 1536)
        self.assertNotIn("private", json.dumps(data))
        self.assertEqual(len(data["prompts"]), 2)

    def test_same_prompts_separate_credentials_and_no_raw_answers(self):
        calls = []
        def send(request, timeout):
            calls.append(request)
            self.assertEqual(timeout, 20)
            return response(request, timeout)
        report = compare(*fixture(), env=ENV, transport=send)
        self.assertEqual([r["passed"] for r in report["models"]], [2,0,2])
        self.assertEqual([r["output_tokens"] for r in report["models"]], [4,4,4])
        self.assertEqual(len(calls), 6)
        self.assertNotIn("private", json.dumps(report))
        for req in calls:
            body = json.loads(req.data)
            headers = dict((k.lower(),v) for k,v in req.header_items())
            self.assertNotIn("private", str(body))
            if req.host == "api.openai.com":
                self.assertFalse(body["store"])
                self.assertEqual(headers["authorization"], "Bearer first-key")
                self.assertNotIn("x-api-key", headers)
            elif req.host == "api.anthropic.com":
                self.assertEqual(headers["x-api-key"], "second-key")
                self.assertNotIn("authorization", headers)
            else:
                self.assertEqual(req.full_url, "http://127.0.0.1:11434/api/chat")
                self.assertFalse(body["stream"])
                self.assertEqual(body["options"]["num_predict"], 256)
                self.assertNotIn("key", str(headers))
        for i in range(2):
            self.assertEqual(json.loads(calls[i].data)["input"],
                             json.loads(calls[i+2].data)["messages"][0]["content"])

    def test_no_partial_calls_on_invalid_setup(self):
        for change in (dict(max_requests=5),dict(timeout_seconds=True),dict(schema_version=True),
                       dict(models=[]),dict(api_key="secret"),dict(max_output_tokens=-1),
                       dict(models=[dict(provider="custom", model="bad")])):
            plan, gold, config = fixture()
            send = Mock()
            with self.assertRaises(ValueError):
                compare(plan, gold, dict(config, **change), env=ENV, transport=send)
            send.assert_not_called()
        for env in ({},dict(ENV, EVALS_ALLOW_REMOTE="0"),dict(ENV, ANTHROPIC_API_KEY="")):
            with self.assertRaises(ValueError):
                compare(*fixture(), env=env, transport=send)
            send.assert_not_called()

    def test_local_only_and_missing_counts(self):
        plan, gold, config = fixture()
        config["models"] = config["models"][-1:]
        def local(req, timeout):
            data = response(req, timeout)
            data.pop("eval_count")
            return data
        result = compare(plan, gold, config, env={}, transport=local)
        self.assertIsNone(result["models"][0]["output_tokens"])

    def test_invalid_response_aborts_without_retry_or_disclosure(self):
        for provider, bad in (("openai", {"status":"incomplete"}), ("anthropic", {"stop_reason":"max_tokens"}),
                              ("ollama", {"done_reason":"length"})):
            plan, gold, config = fixture()
            config["models"] = [dict(provider=provider, model="test")]
            send = Mock(side_effect=lambda req,t: dict(response(req,t), **bad))
            with self.assertRaisesRegex(ValueError, "case 1"):
                compare(plan,gold,config,env=ENV,transport=send)
            self.assertEqual(send.call_count, 1)
        with self.assertRaises(ValueError) as caught:
            compare(*fixture(),env=ENV,transport=Mock(side_effect=RuntimeError("private")))
        self.assertNotIn("private", str(caught.exception))

    def test_reject_mixed_suites_and_duplicate_models(self):
        with self.assertRaisesRegex(ValueError, "answer"):
            preview(*fixture("Search documents"))
        plan, gold, config = fixture()
        config["models"][1] = config["models"][0]
        with self.assertRaises(ValueError):
            preview(plan, gold, config)

    def test_cli_preview_and_exit_status(self):
        import contextlib
        import io
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from ky_evals.providers import main
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder, f"{i}.json") for i in range(3)]
            for path, data in zip(paths, fixture()):
                path.write_text(json.dumps(data), encoding="utf-8")
            argv = ["providers", *map(str, paths)]
            out = io.StringIO()
            with patch("sys.argv", argv), patch("ky_evals.providers.compare") as send, contextlib.redirect_stdout(out):
                self.assertEqual(main(), 0)
                send.assert_not_called()
                self.assertEqual(json.loads(out.getvalue())["request_count"], 6)
            with patch("sys.argv", argv + ["--send"]), patch("ky_evals.providers.compare") as send, contextlib.redirect_stdout(out):
                send.return_value = {"decision": "block"}
                self.assertEqual(main(), 1)
                send.assert_called_once()

    def test_latency_and_token_accounting(self):
        from unittest.mock import patch
        plan, gold, config = fixture()
        config["models"] = config["models"][:1]
        with patch("ky_evals.providers.perf_counter_ns", side_effect=[0, 2500000, 3000000, 4000000]):
            row = compare(plan, gold, config, env=ENV, transport=response)["models"][0]
        self.assertEqual(row["input_tokens"], 20)
        self.assertEqual(row["p95_ms"], 2.5)
        self.assertEqual(row["results"][1]["metrics"]["latency_ms"], 1)
