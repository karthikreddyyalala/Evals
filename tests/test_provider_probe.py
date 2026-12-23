import unittest
from unittest.mock import Mock

from ky_evals.provider_probe import run_probe


class ProviderProbeTests(unittest.TestCase):
    def test_preview_is_offline_and_fixed_one_request(self):
        transport = Mock(side_effect=AssertionError("network disallowed"))
        report = run_probe("openai", "configured-model", env={}, transport=transport)
        self.assertEqual(report["mode"], "preview")
        self.assertEqual(report["request_count"], 1)
        self.assertEqual(report["max_total_output_tokens"], 64)
        self.assertIn("Return only EVALS_OK", report["prompts"][0])
        transport.assert_not_called()

    def test_send_requires_explicit_remote_permission_and_key(self):
        transport = Mock()
        for env in ({}, {"EVALS_ALLOW_REMOTE": "1"}):
            with self.assertRaises(ValueError):
                run_probe("openai", "configured-model", send=True, env=env, transport=transport)
        transport.assert_not_called()

    def test_single_request_scores_exact_reference_and_no_retry(self):
        response = {"status":"completed", "usage":{"input_tokens":12, "output_tokens":3},
                    "output":[{"type":"message", "role":"assistant", "status":"completed",
                               "content":[{"type":"output_text", "text":"EVALS_OK"}]}]}
        transport = Mock(return_value=response)
        report = run_probe("openai", "configured-model", send=True, transport=transport,
                           env={"EVALS_ALLOW_REMOTE":"1", "OPENAI_API_KEY":"test-only"})
        self.assertEqual(report["mode"], "live")
        self.assertEqual(report["decision"], "pass")
        self.assertEqual(report["request_count"], 1)
        self.assertEqual(report["models"][0]["output_tokens"], 3)
        transport.assert_called_once()
        response["output"][0]["content"][0]["text"] = "wrong"
        self.assertEqual(run_probe("openai","configured-model",send=True,transport=transport,
                                   env={"EVALS_ALLOW_REMOTE":"1","OPENAI_API_KEY":"test-only"})["decision"],"block")
