"""Execute reviewed prompts against independent expectations and application outputs."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import json
import os
from pathlib import Path
import sys

from .adapters import load_adapter
from .conversations import _digest, _load
from .design import actions
from .metrics import _check_ids, score
from .scenarios import review

RULES = {
    "retrieval": "All relevant IDs in the top k",
    "answers": "Exact answer text",
    "actions": "Ordered calls and final state",
}


def _suite(plan):
    suite = review(plan)
    if not suite["accepted"]:
        raise ValueError("accept at least one scenario before running checks")
    return suite


def _blank(suite, kind):
    return dict(schema_version=1, kind=kind, review_sha256=suite["review_sha256"],
                cases={case["id"]: None for case in suite["accepted"]})


def templates(plan):
    suite = _suite(plan)
    return _blank(suite, "expected"), _blank(suite, "observed")


def _check_keys(suite, data, kind):
    expected = _blank(suite, kind)
    if (not isinstance(data, dict) or data.keys() != expected.keys()
            or type(data["schema_version"]) is not int or data["schema_version"] != 1
            or data["kind"] != kind or data["review_sha256"] != suite["review_sha256"]
            or not isinstance(data["cases"], dict) or data["cases"].keys() != expected["cases"].keys()):
        raise ValueError(f"{kind} file must match the review and all accepted case IDs")


def _validate(task, value, kind, index):
    try:
        if task == "answers":
            if not isinstance(value, str) or (kind == "expected" and not value.strip()):
                raise ValueError
        elif task == "actions":
            if not isinstance(value, dict) or value.keys() != {"calls", "state"}:
                raise ValueError
            actions(value["calls"], [], value["state"], {})
        elif kind == "expected":
            if not isinstance(value, dict) or value.keys() != {"relevant", "k"}:
                raise ValueError
            if score([], value["relevant"], value["k"])["status"] != "ok":
                raise ValueError
            if len(value["relevant"]) > value["k"]:
                raise ValueError
        else:
            _check_ids(value, "ranked")
        _digest(value)
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(f"invalid {kind} {task} data for case {index}") from None


def _preflight(suite, gold, limit):
    _check_keys(suite, gold, "expected")
    if type(limit) is not int or limit < len(suite["accepted"]):
        raise ValueError("max-cases must cover all accepted prompts")
    for index, case in enumerate(suite["accepted"], 1):
        _validate(case["task"], gold["cases"][case["id"]], "expected", index)


def collect(plan, gold, callback, limit):
    """Call a trusted adapter once per accepted prompt, withholding reviewer data."""
    suite = _suite(plan)
    _preflight(suite, gold, limit)
    output = _blank(suite, "observed")
    for index, case in enumerate(suite["accepted"], 1):
        try:
            value = deepcopy(callback(case["task"], case["prompt"]))
        except Exception:
            raise ValueError(f"application failed at case {index}") from None
        _validate(case["task"], value, "observed", index)
        output["cases"][case["id"]] = value
    return output


def run(plan, gold, actual):
    suite = _suite(plan)
    _preflight(suite, gold, len(suite["accepted"]))
    _check_keys(suite, actual, "observed")
    rows = []
    for index, case in enumerate(suite["accepted"], 1):
        key, task = case["id"], case["task"]
        ref, value = gold["cases"][key], actual["cases"][key]
        _validate(task, value, "observed", index)
        issues, metrics = [], {}
        if task == "retrieval":
            scores = score(value, ref["relevant"], ref["k"])
            metrics = {k: scores[k] for k in ("precision", "recall", "rr", "ndcg")}
            metrics["k"] = ref["k"]
            if scores["missing"]:
                issues.append("missing documents")
        elif task == "answers":
            if ref != value:
                issues.append("text mismatch")
        else:
            check = actions(ref["calls"], value["calls"], ref["state"], value["state"])
            if check["mismatched_indices"]:
                issues.append("calls")
            if not check["state_matches"]:
                issues.append("state")
        rows.append(dict(id=key, task=task, rule=RULES[task], issues=issues, metrics=metrics))
    failed = sum(bool(row["issues"]) for row in rows)
    return dict(schema_version=1, decision="block" if failed else "pass", failed=failed,
                total=len(rows), review_sha256=suite["review_sha256"], expected_sha256=_digest(gold),
                observed_sha256=_digest(actual), results=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("decisions", type=Path)
    parser.add_argument("expected", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("observed", nargs="?", type=Path)
    source.add_argument("--app", help="trusted module:function accepting task and prompt")
    parser.add_argument("--max-cases", type=int)
    args = parser.parse_args()
    try:
        plan, gold = (_load(p.read_bytes()) for p in (args.decisions, args.expected))
        if args.app is not None:
            _preflight(_suite(plan), gold, args.max_cases)
            with open(os.devnull, "w", encoding="utf8") as sink, redirect_stdout(sink), redirect_stderr(sink):
                actual = collect(plan, gold, load_adapter(args.app), args.max_cases)
        else:
            actual = _load(args.observed.read_bytes())
        result = run(plan, gold, actual)
    except (OSError, ValueError, RecursionError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(bool(result["failed"]))


if __name__ == "__main__":
    sys.exit(main())
