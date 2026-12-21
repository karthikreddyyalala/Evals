"""Check recorded conversations against a reviewed baseline and release policy."""
import argparse
import json
from pathlib import Path
import sys

from .conversations import _digest, _load, compare_runs
from .metrics import _check_ids


LIMITS = ("max_failed_sessions", "max_p95_ms", "max_cost_microusd", "max_tokens")


def _validate(policy, ids):
    keys = {"schema_version", "critical_ids", *LIMITS}
    if not isinstance(policy, dict) or policy.keys() != keys:
        raise ValueError(f"policy requires exactly {sorted(keys)}")
    if type(policy["schema_version"]) is not int or policy["schema_version"] != 1:
        raise ValueError("unsupported policy schema_version")
    for field in LIMITS:
        if type(policy[field]) is not int or policy[field] < 0:
            raise ValueError(f"{field} must be a nonnegative integer")
    _check_ids(policy["critical_ids"], "critical_ids")
    if set(policy["critical_ids"]) - ids:
        raise ValueError("unknown critical session ID")


def _failures(report):
    return {(issue["id"], issue["turn"], rule)
            for issue in report["issues"] for rule in issue["rules"]}


def decide(baseline, candidate, policy):
    """Block new turn failures even when session totals stay unchanged."""
    pair = compare_runs(baseline, candidate)
    _validate(policy, {row["id"] for row in baseline})
    before, after = pair["baseline"], pair["candidate"]
    usage = after["usage"]
    measured = dict(max_failed_sessions=len(after["failed"]), max_p95_ms=usage["p95_ms"],
                    max_cost_microusd=usage["cost_microusd"],
                    max_tokens=usage["input_tokens"] + usage["output_tokens"])
    violations = [dict(rule=key, actual=value, limit=policy[key])
                  for key, value in measured.items() if value > policy[key]]
    for key in sorted(set(policy["critical_ids"]).intersection(after["failed"])):
        violations.append(dict(rule="critical_session", id=key))
    known = _failures(before)
    for key, turn, rule in sorted(_failures(after)):
        if rule == "forbidden_tool":
            violations.append(dict(rule=rule, id=key, turn=turn))
        elif (key, turn, rule) not in known:
            violations.append(dict(rule="new_failure", id=key, turn=turn, check=rule))
    return dict(schema_version=1, decision="block" if violations else "pass",
                violations=violations, policy=policy, policy_sha256=_digest(policy),
                contract_sha256=after["contract_sha256"], baseline_sha256=before["run_sha256"],
                candidate_sha256=after["run_sha256"], usage=usage, failed=after["failed"],
                **{k: pair[k] for k in ("regressions", "recoveries", "persistent_failures", "usage_delta")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "candidate", "policy"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        result = decide(*(_load(path.read_bytes()) for path in (args.baseline, args.candidate, args.policy)))
    except (ValueError, OSError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return int(result["decision"] == "block")


if __name__ == "__main__":
    sys.exit(main())
