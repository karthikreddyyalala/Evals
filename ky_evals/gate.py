"""Evaluate a versioned release policy against paired retrieval scores."""
import argparse
import hashlib
import json
import sys
from math import isfinite
from pathlib import Path
from statistics import fmean

from .__main__ import replay, unique_keys
from .registry import METRICS

# Scores are floating-point ratios; equality within this absolute tolerance is
# treated as equality for score comparisons (not coverage or counts).
EPSILON = 1e-12
STATUSES = {"ok", "insufficient_evidence", "unanswerable"}
RULES = {"min_candidate_mean", "max_mean_drop", "max_case_drop", "max_regressed_cases"}


def _keys(value, keys, name):
    if not isinstance(value, dict) or value.keys() != keys:
        raise ValueError(f"{name} requires exactly {sorted(keys)}")


def _ratio(value, name):
    if type(value) not in (int, float) or not 0 <= value <= 1 or not isfinite(value):
        raise ValueError(f"{name} must be a finite number between zero and one")
    return value


def _count(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


def _id(value):
    return isinstance(value, str) and bool(value.strip())


def _validated_policy(policy, metrics):
    _keys(policy, {"schema_version", "min_coverage", "min_scored_cases", "critical_cases", "metrics"}, "policy")
    if type(policy["schema_version"]) is not int or policy["schema_version"] != 1:
        raise ValueError("unsupported policy schema_version")
    _ratio(policy["min_coverage"], "min_coverage")
    _count(policy["min_scored_cases"], "min_scored_cases", 1)
    critical = policy["critical_cases"]
    if not isinstance(critical, list) or not all(_id(x) for x in critical) or len(critical) != len(set(critical)):
        raise ValueError("critical_cases must contain unique nonblank case IDs")
    _keys(policy["metrics"], set(metrics), "policy metrics")
    for metric in metrics:
        rules = policy["metrics"][metric]
        _keys(rules, RULES, metric)
        for rule in RULES - {"max_regressed_cases"}:
            _ratio(rules[rule], f"{metric}.{rule}")
        _count(rules["max_regressed_cases"], f"{metric}.max_regressed_cases")


def evaluate_gate(report, policy):
    """Return deterministic decision and evidence; never trust report aggregates.

    SDK callers must supply scores from a trusted replay. The CLI replays the
    raw rankings and labels itself, rather than accepting a supplied report.
    """
    if not isinstance(report, dict) or not isinstance(report.get("plan"), dict):
        raise ValueError("expected a retrieval replay report")
    metrics = report["plan"].get("metrics")
    if (not isinstance(metrics, list) or not metrics
            or any(not isinstance(m, str) or m not in METRICS for m in metrics)
            or len(set(metrics)) != len(metrics)):
        raise ValueError("report requires unique registered retrieval metrics")
    _validated_policy(policy, metrics)
    rows = report.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("report requires nonempty rows")
    seen, scored = set(), {}
    for row in rows:
        if not isinstance(row, dict) or not _id(row.get("case_id")) or row["case_id"] in seen:
            raise ValueError("report requires unique nonblank case IDs")
        case = row["case_id"]
        seen.add(case)
        sides = []
        for side in ("baseline", "candidate"):
            value = row.get(side)
            if not isinstance(value, dict) or not isinstance(value.get("status"), str) or value["status"] not in STATUSES:
                raise ValueError(f"{case}: invalid {side} status")
            if value["status"] == "ok":
                for metric in metrics:
                    _ratio(value.get(metric), f"{case}.{side}.{metric}")
                sides.append(value)
        if len(sides) == 2:
            scored[case] = sides

    violations = []

    def block(rule, actual, limit, **context):
        violations.append(dict(rule=rule, actual=actual, limit=limit, **context))

    n = len(scored)
    coverage = n / len(seen)
    if coverage < policy["min_coverage"]:
        block("min_coverage", coverage, policy["min_coverage"])
    if n < policy["min_scored_cases"]:
        block("min_scored_cases", n, policy["min_scored_cases"])
    for case in sorted(policy["critical_cases"]):
        if case not in seen:
            block("critical_missing", False, True, case_id=case)
        elif case not in scored:
            block("critical_unscored", False, True, case_id=case)

    observed = {}
    for metric in metrics:
        rules = policy["metrics"][metric]
        data = [(case, a[metric], b[metric]) for case, (a, b) in sorted(scored.items())]
        regressions = [(case, a - b) for case, a, b in data if a - b > EPSILON]
        delta = fmean(b - a for _, a, b in data) if n else None
        candidate_mean = fmean(b for _, _, b in data) if n else None
        worst = max((drop for _, drop in regressions), default=0) if n else None
        observed[metric] = dict(baseline_mean=fmean(a for _, a, _ in data) if n else None,
                                candidate_mean=candidate_mean, mean_delta=delta,
                                worst_case_drop=worst, regressed_cases=[case for case, _ in regressions])
        if not n:
            continue
        if candidate_mean + EPSILON < rules["min_candidate_mean"]:
            block("min_candidate_mean", candidate_mean, rules["min_candidate_mean"], metric=metric)
        if -delta > rules["max_mean_drop"] + EPSILON:
            block("max_mean_drop", -delta, rules["max_mean_drop"], metric=metric)
        if len(regressions) > rules["max_regressed_cases"]:
            block("max_regressed_cases", len(regressions), rules["max_regressed_cases"], metric=metric)
        for case, drop in regressions:
            if drop > rules["max_case_drop"] + EPSILON:
                block("max_case_drop", drop, rules["max_case_drop"], metric=metric, case_id=case)
            if case in policy["critical_cases"]:
                block("critical_regression", drop, 0, metric=metric, case_id=case)

    return dict(schema_version=1, decision="block" if violations else "pass",
                total_cases=len(seen), scored_cases=n, coverage=coverage,
                metrics=observed, violations=violations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("policy", "plan", "cases", "baseline", "candidate"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        raw = args.policy.read_bytes()
        policy = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
        report = replay(args)
        decision = evaluate_gate(report, policy)
        decision["sha256"] = dict(report["sha256"], policy=hashlib.sha256(raw).hexdigest())
        decision["policy"] = policy
        decision["scorer_version"] = report["version"]
        print(json.dumps(decision, indent=2, sort_keys=True, allow_nan=False))
        return int(decision["decision"] == "block")
    except (ValueError, OSError) as exc:
        print(f"Invalid gate input: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
