"""Run a trusted session factory on reviewed prompts and gate the resulting trace."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from time import perf_counter_ns

from .adapters import load_adapter
from .conversation_gate import _validate, decide
from .conversations import COUNTERS, _load, audit
from .design import actions


def example_session():
    """Synthetic order lookup with simulated usage. No provider or tool calls."""
    order = None

    def respond(prompt):
        nonlocal order
        for word in prompt.split():
            if word.rstrip(".?") in ("A", "B"):
                order = word.rstrip(".?")
        return dict(actual=[dict(tool="lookup", args={"order": order})],
                    observed={"order": order}, input_tokens=50, output_tokens=20,
                    cost_microusd=150)

    return respond


def _preflight(rows, policy, max_turns):
    audit(rows)
    _validate(policy, {row["id"] for row in rows})
    if type(max_turns) is not int or max_turns < sum(len(row["turns"]) for row in rows):
        raise ValueError("max_turns must cover every turn in the baseline")


def _snapshot(data):
    if not isinstance(data, dict) or data.keys() != {"actual", "observed", *COUNTERS}:
        raise ValueError("invalid response fields")
    for name in COUNTERS:
        if type(data[name]) is not int or data[name] < 0:
            raise ValueError("invalid usage counter")
    # Freeze mutable app state before the next turn and require finite JSON.
    frozen = _load(json.dumps(data, allow_nan=False).encode("utf-8"))
    actions([], frozen["actual"], {}, frozen["observed"])
    return frozen


def evaluate(baseline, policy, factory, *, max_turns, clock=perf_counter_ns):
    """Return the gate decision and a recording. Never retry an application action."""
    _preflight(baseline, policy, max_turns)
    rows = deepcopy(baseline)
    for index, row in enumerate(rows, 1):
        try:
            respond = factory()
            if not callable(respond):
                raise TypeError
        except Exception:
            raise ValueError(f"cannot start session {index}") from None
        for turn in row["turns"]:
            try:
                start = clock()
                response = respond(turn["prompt"])
                elapsed = clock() - start
                turn.update(_snapshot(response), latency_ms=(elapsed + 999999) // 1000000)
            except Exception:
                raise ValueError(f"application error at session {index}, turn {turn['turn']}") from None
    return decide(baseline, rows, policy), rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("policy", type=Path)
    parser.add_argument("--app", required=True, help="trusted module:session_factory")
    parser.add_argument("--max-turns", type=int, required=True)
    parser.add_argument("--record", type=Path, help="save sensitive trace to a new file")
    args = parser.parse_args()
    try:
        baseline, policy = (_load(p.read_bytes()) for p in (args.baseline, args.policy))
        _preflight(baseline, policy, args.max_turns)
        if args.record and args.record.exists():
            raise ValueError("recording already exists")
        with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink), redirect_stderr(sink):
            factory = load_adapter(args.app)
            result, rows = evaluate(baseline, policy, factory, max_turns=args.max_turns)
        if args.record:
            with args.record.open("x", encoding="utf-8") as out:
                json.dump(rows, out, allow_nan=False, indent=2)
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return int(result["decision"] == "block")


if __name__ == "__main__":
    sys.exit(main())
