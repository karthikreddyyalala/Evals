import json
import os
import unittest
from unittest.mock import patch

from ky_evals.generation import generate_with_model
from ky_evals.openai_adapter import OpenAIAdapter, from_environment


def response(value):
    return {"status":"completed","output":[{"type":"reasoning","summary":[]},
            {"type":"message","role":"assistant","status":"completed",
             "content":[{"type":"output_text","text":json.dumps(value)}]}]}


class ProviderTests(unittest.TestCase):
    def adapter(self, transport, **kwargs):
        return OpenAIAdapter(api_key="test-only", model="configured-model", allow_network=True,
                             transport=transport, **kwargs)

    def test_generation_integration_and_wire_contract(self):
        calls = []
        def transport(payload, key, timeout):
            calls.append((payload, key, timeout))
            return response({"items":[{"slot":0,"query":"Can I cancel?"}]})
        adapter = self.adapter(transport, max_requests=1, max_output_tokens=500, timeout=7)
        spec = dict(goal="Support", corpus="v1", topics=["Cancellation"], out_of_scope=[])
        cases = generate_with_model(spec, adapter.complete_probes)
        self.assertEqual(cases[0]["query"], "Can I cancel?")
        payload,key,timeout = calls[0]
        self.assertEqual(key,"test-only")
        self.assertEqual(timeout,7)
        self.assertEqual(payload["model"],"configured-model")
        self.assertFalse(payload["store"])
        self.assertEqual(payload["max_output_tokens"],500)
        self.assertEqual(payload["text"]["format"]["type"],"json_schema")
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual(payload["text"]["format"]["schema"]["type"],"object")
        with self.assertRaisesRegex(ValueError,"request limit"):
            adapter.complete_probes("another")
        self.assertEqual(len(calls),1)

    def test_judge_schema_and_output(self):
        value = dict(verdict="abstain", rationale="Not enough evidence", evidence_ids=[])
        def transport(payload, *_):
            self.assertEqual(payload["text"]["format"]["schema"]["properties"]["verdict"]["enum"],
                             ["pass","fail","abstain"])
            return response(value)
        self.assertEqual(json.loads(self.adapter(transport).complete_judge("prompt")), value)

    def test_refusal_incomplete_malformed_results(self):
        invalid = [{"status":"incomplete"}, {"status":"completed","output":[]},
                   {"status":"completed","output":[{"type":"message","role":"assistant",
                    "status":"completed","content":[{"type":"refusal","refusal":"no"}]}]},
                   response({"items":"wrong"}), response({"items":[{"slot":True,"query":"hello"}]}),
                   response({"items":[],"extra":True})]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.adapter(lambda *_:value).complete_probes("prompt")

    def test_transport_errors_budget_and_no_secret_leak(self):
        def fail(*_):
            raise RuntimeError("secret test-only")
        adapter = self.adapter(fail, max_requests=1)
        with self.assertRaisesRegex(ValueError,"provider request failed") as error:
            adapter.complete_judge("prompt")
        self.assertNotIn("test-only",str(error.exception))
        self.assertEqual(adapter.requests_used,1)
        with self.assertRaisesRegex(ValueError,"request limit"):
            adapter.complete_judge("prompt")

    def test_opt_in_and_input_validation(self):
        with self.assertRaisesRegex(ValueError,"opt-in"):
            OpenAIAdapter(api_key="test-only",model="m",transport=lambda *_: self.fail("called"))
        with patch.dict(os.environ,{},clear=True), self.assertRaisesRegex(ValueError,"opt-in"):
            from_environment()
        with patch.dict(os.environ,{"EVALS_OPENAI_ALLOW_NETWORK":"1","OPENAI_API_KEY":"test-only",
                                    "EVALS_OPENAI_MODEL":"m","EVALS_OPENAI_MAX_REQUESTS":"2"},clear=True):
            adapter = from_environment()
            self.assertEqual(adapter.max_requests,2)
        adapter=self.adapter(lambda *_:self.fail("called"),max_input_chars=3)
        with self.assertRaisesRegex(ValueError,"input"):
            adapter.complete_judge("long")
        self.assertEqual(adapter.requests_used,0)

    def test_falsey_callable_transport_is_respected(self):
        class Transport:
            def __bool__(self):
                return False
            def __call__(self, *_):
                return response({"items":[]})
        with patch("ky_evals.openai_adapter._http_transport",
                   side_effect=AssertionError("must not call network")):
            self.assertEqual(self.adapter(Transport()).complete_probes("prompt"), "[]")

    def test_actual_http_transport_contract_without_network(self):
        from ky_evals.openai_adapter import _http_transport
        from unittest.mock import MagicMock
        opener=MagicMock()
        from email.message import Message
        reply = opener.open.return_value.__enter__.return_value
        reply.read.return_value = json.dumps(response({"items":[]})).encode()
        reply.status = 200
        reply.headers = Message()
        reply.headers["Content-Length"] = str(len(reply.read.return_value))
        with patch("ky_evals.openai_adapter.build_opener",return_value=opener):
            result=_http_transport({"model":"m"},"test-only",5)
        request=opener.open.call_args.args[0]
        self.assertEqual(request.full_url,"https://api.openai.com/v1/responses")
        self.assertEqual(request.get_header("Authorization"),"Bearer test-only")
        self.assertEqual(request.method,"POST")
        self.assertEqual(opener.open.call_args.kwargs["timeout"],5)
        self.assertEqual(result["status"],"completed")
