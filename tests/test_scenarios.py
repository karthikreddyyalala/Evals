import json
import subprocess
import sys
import unittest
from unittest.mock import Mock

from ky_evals.openai_adapter import OpenAIAdapter
from ky_evals.scenarios import draft, preview, review

GOAL = "Search support policies, answer questions and process refunds."
SEED = "Can I return order A?"
ARGS = (GOAL, SEED)


def replies(prompt):
    return json.dumps([dict(slot=s["slot"], query=f'Question {s["slot"]}?')
                       for s in reversed(json.loads(prompt)["slots"])])


class ScenarioTests(unittest.TestCase):
    def test_offline_coverage_and_provenance(self):
        plan = draft(*ARGS)
        self.assertEqual(plan, draft(*ARGS))
        self.assertEqual(plan["generator"], "templates")
        self.assertEqual(len(plan["cases"]), 9)
        self.assertEqual(len({c["id"] for c in plan["cases"]}), 9)
        self.assertEqual({c["task"] for c in plan["cases"]}, {"retrieval","answers","actions"})
        for case in plan["cases"]:
            self.assertTrue(case["criterion"] and case["risk"])
            self.assertTrue(case["checks"])
            self.assertIsNone(case["review"])
            for check in case["checks"]:
                self.assertTrue(plan["methods"][check]["source"].startswith("https://"))
        self.assertTrue(plan["review_required"])

    def test_single_provider_call_only_changes_prompts(self):
        seen = []
        def transport(payload, key, timeout):
            seen.append(payload)
            value = {"items": json.loads(replies(payload["input"]))}
            return dict(status="completed", output=[dict(type="message", role="assistant",
                        status="completed", content=[dict(type="output_text", text=json.dumps(value))])])
        adapter = OpenAIAdapter(api_key="fake", model="test", allow_network=True, transport=transport)
        generated = draft(*ARGS, complete=adapter.complete_probes)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["input"], preview(*ARGS))
        self.assertFalse(seen[0]["store"])
        self.assertEqual(generated["cases"][0]["prompt"], "Question 0?")
        for old, new in zip(draft(*ARGS)["cases"], generated["cases"]):
            self.assertNotEqual(old["id"], new["id"])
            for field in ("task", "checks", "risk", "criterion", "review"):
                self.assertEqual(old[field], new[field])

    def test_unrecognized_goal_requires_explicit_task_before_provider(self):
        callback = Mock()
        with self.assertRaises(ValueError):
            draft("Help people", SEED, complete=callback)
        callback.assert_not_called()
        cases = draft("Help people", SEED, tasks=["answers"])["cases"]
        self.assertEqual(len(cases), 3)

    def test_rejects_partial_duplicate_and_injected_labels(self):
        valid = json.loads(replies(preview(*ARGS)))
        for bad in [valid[:-1], valid[1:] + [valid[1]], [dict(valid[0], review="pass")] + valid[1:],
                    [dict(valid[0], slot=True)] + valid[1:], [dict(valid[0], query=" ")] + valid[1:],
                    [dict(valid[0], query="question   0?")] + valid[1:]]:
            with self.assertRaises(ValueError):
                draft(*ARGS, complete=lambda _: json.dumps(bad))

    def test_review_bound_to_exact_draft(self):
        plan = draft(*ARGS)
        with self.assertRaises(ValueError):
            review(plan)
        for case in plan["cases"]:
            case["review"] = dict(decision="reject", reason="Not in scope", evidence=[])
        plan["cases"][0]["review"] = dict(decision="accept", reason="Confirmed", evidence=["policy-v2"])
        result = review(plan)
        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(len(result["rejected"]), 8)
        plan["cases"][0]["prompt"] = "changed"
        with self.assertRaises(ValueError):
            review(plan)

    def test_cannot_omit_case_or_accept_without_evidence(self):
        plan = draft(*ARGS)
        for case in plan["cases"]:
            case["review"] = dict(decision="accept", reason="Confirmed", evidence=["ref"])
        plan["cases"][0]["review"]["evidence"] = []
        with self.assertRaises(ValueError):
            review(plan)
        plan["cases"].pop(0)
        with self.assertRaises(ValueError):
            review(plan)

    def test_cli_preview_offline(self):
        run = subprocess.run([sys.executable, "-m", "ky_evals.scenarios", "draft", GOAL,
                              "--example", SEED, "--preview"], capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), json.loads(preview(*ARGS)))

    def test_provider_failure_redacts_details(self):
        with self.assertRaisesRegex(ValueError, "^scenario generation failed or returned invalid JSON$"):
            draft(*ARGS, complete=Mock(side_effect=RuntimeError("sensitive input")))

    def test_invalid_review_document_fails_without_traceback(self):
        from ky_evals.conversations import _digest
        invalid = {"schema_version": 1, "cases": [{"review": None}]}
        invalid["draft_sha256"] = _digest(invalid)
        invalid["cases"][0]["review"] = dict(decision="reject", reason="Unclear", evidence=[])
        with self.assertRaises(ValueError):
            review(invalid)
