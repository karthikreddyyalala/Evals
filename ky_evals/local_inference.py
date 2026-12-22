"""Run extractive QA against a loopback OpenAI-compatible chat server."""
from hashlib import sha256
from http.client import HTTPException
import json
import math
from time import perf_counter
from statistics import fmean
from urllib.parse import urlsplit
from urllib.request import (build_opener, HTTPRedirectHandler, ProxyHandler, Request)

from .qa import evaluate
from .tool_replay import loads

MAX_RESPONSE_BYTES = 1024 * 1024
SYSTEM_PROMPT = "Extract the shortest exact answer span from the supplied passage. Return only that span, with no explanation."
EXAMPLE = [
    {"role": "user", "content": "Passage:\nThe capital of Peru is Lima.\n\nQuestion: What is the capital of Peru?\nAnswer:"},
    {"role": "assistant", "content": "Lima"},
]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class LocalChat:
    """Local-only, no credentials, redirects or environment HTTP proxies."""

    def __init__(self, base_url, model, timeout=60, max_tokens=48, prompt_style="zero-shot"):
        try:
            url = urlsplit(base_url)
            valid = (url.scheme == "http" and url.hostname in ("127.0.0.1", "::1")
                     and url.netloc in (f"127.0.0.1:{url.port}", f"[::1]:{url.port}")
                     and url.port and url.path in ("", "/") and not url.query and not url.fragment)
        except (ValueError, TypeError, AttributeError):
            valid = False
        if not valid or not isinstance(model, str) or not model.strip():
            raise ValueError("Expected a literal loopback HTTP URL with port and a model identifier")
        if (type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0
                or type(max_tokens) is not int or not 1 <= max_tokens <= 512):
            raise ValueError("Invalid timeout or token limit")
        if prompt_style not in ("zero-shot", "one-shot"):
            raise ValueError("Invalid prompt style")
        self.prompt_style = prompt_style
        self.url = base_url.rstrip("/") + "/v1/chat/completions"
        self.model, self.timeout, self.max_tokens = model, timeout, max_tokens
        self.opener = build_opener(ProxyHandler({}), _NoRedirect())

    def complete(self, question, context):
        if not all(isinstance(t, str) and t.strip() for t in (question, context)):
            raise ValueError("Question and context must be nonempty strings")
        payload = {"model": self.model, "temperature": 0, "seed": 42,
                   "max_tokens": self.max_tokens, "stream": False,
                   "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                *(EXAMPLE if self.prompt_style == "one-shot" else []),
                                {"role": "user", "content": f"Passage:\n{context}\n\nQuestion: {question}\nAnswer:"}]}
        request = Request(self.url, data=json.dumps(payload).encode(), method="POST",
                          headers={"Content-Type": "application/json", "Accept": "application/json"})
        start = perf_counter()
        with self.opener.open(request, timeout=self.timeout) as response:
            lengths = response.headers.get_all("Content-Length", [])
            if lengths and (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit()
                            or int(lengths[0]) > MAX_RESPONSE_BYTES
                            or response.headers.get("Transfer-Encoding")):
                raise ValueError("Invalid response length")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if lengths and len(raw) != int(lengths[0]):
                raise ValueError("Incomplete response body")
        elapsed = round((perf_counter() - start) * 1000, 3)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("Response exceeds maximum size")
        data = loads(raw.decode("utf-8"))
        try:
            if data["model"] != self.model or len(data["choices"]) != 1:
                raise ValueError("Wrong response model or number of choices")
            choice = data["choices"][0]
            answer, finish = choice["message"]["content"], choice["finish_reason"]
            prompt, completion = data["usage"]["prompt_tokens"], data["usage"]["completion_tokens"]
            if (not isinstance(answer, str) or finish not in ("stop", "length")
                    or any(type(n) is not int or n < 0 for n in (prompt, completion))):
                raise ValueError("Invalid response content, finish reason or usage")
        except (KeyError, TypeError, IndexError) as exc:
            raise ValueError("Invalid chat completion") from exc
        return {"answer": answer.strip(), "status": "scored" if finish == "stop" else "truncated",
                "finish_reason": finish, "prompt_tokens": prompt,
                "completion_tokens": completion, "latency_ms": elapsed}


def deterministic_sample(cases, size):
    """Select by SHA-256 of stable case ID, without inspecting answers."""
    if type(size) is not int or not 1 <= size <= len(cases):
        raise ValueError("Invalid sample size")
    keys = sorted(cases, key=lambda k: (sha256(k.encode()).hexdigest(), k))[:size]
    return {key: cases[key] for key in keys}


def run_qa(cases, client):
    if not cases:
        raise ValueError("Expected at least one case")
    outputs, predictions = {}, {}
    for key, case in cases.items():
        try:
            item = client.complete(case["question"], case["context"])
        except (OSError, ValueError, HTTPException, RecursionError) as exc:
            item = {"status": "error", "error_type": type(exc).__name__, "message": str(exc)}
        outputs[key] = item
        if item["status"] == "scored":
            predictions[key] = item["answer"]
    return {"model": client.model, "seed": 42, "temperature": 0,
            "max_tokens": client.max_tokens, "system_prompt": SYSTEM_PROMPT,
            "prompt_style": client.prompt_style,
            "example_messages": EXAMPLE if client.prompt_style == "one-shot" else [],
            "sample_method": "SHA-256 ascending case ID", "sample_ids": list(cases),
            "case_set_sha256": sha256(json.dumps(cases, sort_keys=True, ensure_ascii=False,
                                                 allow_nan=False).encode("utf-8")).hexdigest(),
            "outputs": outputs, "evaluation": evaluate(cases, predictions)}


def compare_qa_runs(baseline, candidate, min_exact_match=0.5):
    """Paired quality gate for the same independently labeled sample."""
    if (type(min_exact_match) not in (int, float)
            or not math.isfinite(min_exact_match) or not 0 <= min_exact_match <= 1):
        raise ValueError("Invalid exact match floor")
    ids = baseline["sample_ids"]
    if (not ids or len(set(ids)) != len(ids) or ids != candidate["sample_ids"]
            or baseline["case_set_sha256"] != candidate["case_set_sha256"]):
        raise ValueError("QA runs must use the same cases and reference revision")
    first, second = baseline["evaluation"], candidate["evaluation"]
    if first["rows"].keys() != set(ids) or second["rows"].keys() != set(ids):
        raise ValueError("QA runs must report all sample IDs")
    metrics = {}
    for name in ("exact_match", "f1"):
        delta = {}
        for key in ids:
            before, after = first["rows"][key][name], second["rows"][key][name]
            if any(type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 1
                   for n in (before, after)):
                raise ValueError("Invalid case score")
            delta[key] = after - before
        metrics[name] = {"baseline_mean": first["means"][name], "candidate_mean": second["means"][name],
                         "improvements": [key for key in ids if delta[key] > 1e-12],
                         "regressions": [key for key in ids if delta[key] < -1e-12],
                         "unchanged": sum(abs(v) <= 1e-12 for v in delta.values())}
    for run in (first, second):
        if any(row.get("status") not in ("scored", "missing") for row in run["rows"].values()):
            raise ValueError("Invalid QA row status")
        actual_coverage = sum(row["status"] == "scored" for row in run["rows"].values()) / len(ids)
        if run["coverage"] != actual_coverage:
            raise ValueError("QA coverage differs from row statuses")
        if any(abs(run["means"][name] - fmean(row[name] for row in run["rows"].values())) > 1e-12
               for name in ("exact_match", "f1")):
            raise ValueError("QA mean differs from row scores")
    failures = []
    if second["coverage"] != 1:
        failures.append("incomplete_candidate_coverage")
    if second["means"]["exact_match"] < min_exact_match:
        failures.append("candidate_exact_match_below_floor")
    if any(row["regressions"] for row in metrics.values()):
        failures.append("case_regression")
    return {"sample_size": len(ids), "case_set_sha256": baseline["case_set_sha256"], "metrics": metrics,
            "baseline_coverage": first["coverage"], "candidate_coverage": second["coverage"],
            "gate": {"decision": "block" if failures else "pass", "failures": failures,
                     "policy": {"min_coverage": 1, "min_exact_match": min_exact_match,
                                "allow_case_regressions": False}}}
