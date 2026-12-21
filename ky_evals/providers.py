"""Preview or compare approved answer prompts across configured models."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
from time import perf_counter_ns
from urllib.request import ProxyHandler, Request, build_opener

from .conversations import _load
from .openai_adapter import _ENDPOINT, _MAX_RESPONSE_BYTES, _NoRedirect, _text_output
from .pipeline import _blank, _preflight, _suite, run

ENDPOINTS = {"openai": _ENDPOINT, "anthropic": "https://api.anthropic.com/v1/messages",
             "ollama": "http://127.0.0.1:11434/api/chat"}
KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
LIMITS = {"max_requests": (1, 30), "max_output_tokens": (16, 4096), "timeout_seconds": (1, 120)}


def validate(config):
    if (not isinstance(config, dict) or config.keys() != {"schema_version", "models", *LIMITS}
            or type(config["schema_version"]) is not int or config["schema_version"] != 1):
        raise ValueError("Use a version 1 providers file with only the documented fields.")
    for name, (low, high) in LIMITS.items():
        if type(config[name]) is not int or not low <= config[name] <= high:
            raise ValueError(f"{name} must be an integer from {low} to {high}.")
    models = config["models"]
    if not isinstance(models, list) or not 1 <= len(models) <= 3:
        raise ValueError("Enter one to three model IDs.")
    for i, item in enumerate(models):
        if (not isinstance(item, dict) or item.keys() != {"provider", "model"}
                or not isinstance(item["provider"], str) or item["provider"] not in ENDPOINTS
                or not isinstance(item["model"], str)
                or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,127}", item["model"])
                or item["model"].startswith("sk-") or "://" in item["model"]):
            raise ValueError(f"Check model {i+1}. Enter a provider and model ID only.")
        if item in models[:i]:
            raise ValueError(f"Model {i+1} duplicates an earlier selection.")


def preview(plan, gold, config):
    validate(config)
    suite = _suite(plan)
    cases = suite["accepted"]
    if any(c["task"] != "answers" for c in cases):
        raise ValueError("Select only answer cases. Use the application runner for other tasks.")
    _preflight(suite, gold, len(cases))
    count = len(cases) * len(config["models"])
    if count > config["max_requests"]:
        raise ValueError(f"Need {count} requests. Reduce the selection or raise max_requests.")
    return dict(**config, request_count=count, max_total_output_tokens=count*config["max_output_tokens"],
                prompts=[c["prompt"] for c in cases],
                destinations={m["provider"]: ENDPOINTS[m["provider"]] for m in config["models"]})


def _send(request, timeout):
    with build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=timeout) as result:
        raw = result.read(_MAX_RESPONSE_BYTES + 1)
        if result.status != 200 or len(raw) > _MAX_RESPONSE_BYTES:
            raise ValueError
    return _load(raw)


def _request(provider, model, prompt, cap, key):
    headers = {"Content-Type": "application/json"}
    if provider == "openai":
        headers["Authorization"] = f"Bearer {key}"
        data = dict(model=model, input=prompt, max_output_tokens=cap, store=False)
    else:
        data = dict(model=model, messages=[dict(role="user", content=prompt)])
        if provider == "anthropic":
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
            data.update(max_tokens=cap)
        else:
            data.update(stream=False, options=dict(num_predict=cap))
    return Request(ENDPOINTS[provider], data=json.dumps(data).encode(), headers=headers)


def _parse(provider, data):
    usage = data.get("usage") or {}
    if provider == "openai":
        text = _text_output(data)
    elif provider == "anthropic":
        block, = data["content"]
        if data["stop_reason"] != "end_turn" or data["role"] != "assistant" or block["type"] != "text":
            raise ValueError
        text = block["text"]
    else:
        msg = data["message"]
        if (data["done"] is not True or data["done_reason"] != "stop"
                or msg["role"] != "assistant" or msg.get("tool_calls")):
            raise ValueError
        text = msg["content"]
        usage = dict(input_tokens=data.get("prompt_eval_count"), output_tokens=data.get("eval_count"))
    if not isinstance(text, str) or not text.strip():
        raise ValueError
    counts = {k: usage.get(k) for k in ("input_tokens", "output_tokens")}
    if any(v is not None and (type(v) is not int or v < 0) for v in counts.values()):
        raise ValueError
    return text, counts


def compare(plan, gold, config, *, env=None, transport=_send):
    setup = preview(plan, gold, config)
    env = os.environ if env is None else env
    keys = {}
    for provider in setup["destinations"].keys() & KEYS.keys():
        if env.get("EVALS_ALLOW_REMOTE") != "1":
            raise ValueError("Cloud models require EVALS_ALLOW_REMOTE=1.")
        name = KEYS[provider]
        key = env.get(name, "")
        if not re.fullmatch(r"[!-~]+", key):
            raise ValueError(f"Set {name} in your environment.")
        keys[provider] = key

    suite = _suite(plan)
    reports = []
    for item in setup["models"]:
        provider = item["provider"]
        actual = _blank(suite, "observed")
        measurements = []
        for i, case in enumerate(suite["accepted"], 1):
            req = _request(provider, item["model"], case["prompt"], setup["max_output_tokens"],
                           keys.get(provider))
            try:
                start = perf_counter_ns()
                data = transport(req, setup["timeout_seconds"])
                elapsed = (perf_counter_ns() - start) / 1_000_000
                text, counts = _parse(provider, data)
            except Exception:
                raise ValueError(f"{provider} case {i} failed or returned incomplete text. "
                                 "Stopped without retry. Earlier calls may be billable.") from None
            actual["cases"][case["id"]] = text
            measurements.append(dict(latency_ms=round(elapsed, 3), **counts))
        report = run(plan, gold, actual)
        for row, metrics in zip(report["results"], measurements):
            row["metrics"].update(metrics)
        for key in ("input_tokens", "output_tokens"):
            counts = [m[key] for m in measurements]
            report[key] = None if None in counts else sum(counts)
        times = sorted(m["latency_ms"] for m in measurements)
        report["p95_ms"] = times[(95*len(times)-1)//100]
        reports.append(dict(**item, **report, passed=report["total"]-report["failed"]))
    return dict(schema_version=1, request_count=setup["request_count"], models=reports,
                decision="block" if any(r["failed"] for r in reports) else "pass")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("decisions", "expected", "providers"):
        parser.add_argument(name)
    parser.add_argument("--send", action="store_true", help="send prompts, potentially incurring charges")
    args = parser.parse_args()
    try:
        inputs = [_load(Path(path).read_bytes()) for path in (args.decisions, args.expected, args.providers)]
        result = (compare if args.send else preview)(*inputs)
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return int(result.get("decision") == "block")


if __name__ == "__main__":
    sys.exit(main())
