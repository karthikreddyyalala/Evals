"""Paired, equally weighted scenario-family percentile bootstrap intervals."""

import argparse
import json
from collections import defaultdict
from math import isfinite
from pathlib import Path
from random import Random
from statistics import fmean

from .registry import METRICS

MIN_FAMILIES = 10
STATUSES = ("ok", "insufficient_evidence", "unanswerable")


def _index(rows, name):
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{name} must be a nonempty list")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"invalid {name} row")
        key = row.get("case_id")
        if not isinstance(key, str) or not key.strip() or key in result:
            raise ValueError(f"{name} requires unique nonblank IDs")
        result[key] = row
    return result


def _percentile(values, p):
    ordered = sorted(values)
    pos = (len(ordered) - 1) * p
    left = int(pos)
    return ordered[left] + (pos - left) * (ordered[min(left + 1, len(ordered)-1)] - ordered[left])


def bootstrap_intervals(rows, samples, seed):
    """Percentile 95% intervals for column means, resampling whole rows."""
    rng, n = Random(seed), len(rows)
    distributions = [[] for _ in rows[0]]
    for _ in range(samples):
        selected = [rows[rng.randrange(n)] for _ in range(n)]
        for i, values in enumerate(distributions):
            values.append(fmean(row[i] for row in selected))
    return [[_percentile(values, .025), _percentile(values, .975)] for values in distributions]


def paired_uncertainty(report, families, *, samples=5000, seed=0):
    """Resample independent families, retaining the paired system differences.

    Complete families are equally weighted. Incomplete coverage or fewer than
    MIN_FAMILIES families blocks interval estimation as a conservative policy.
    """
    if type(samples) is not int or not 100 <= samples <= 100000:
        raise ValueError("samples must be an integer from 100 to 100000")
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    if not isinstance(report, dict) or not isinstance(report.get("plan"), dict):
        raise ValueError("expected a retrieval replay report")
    metrics = report["plan"].get("metrics")
    if (not isinstance(metrics, list) or not metrics
            or any(not isinstance(m, str) or m not in METRICS for m in metrics)
            or len(set(metrics)) != len(metrics)):
        raise ValueError("expected unique registered retrieval metrics")
    rows = _index(report.get("rows"), "report")
    mapping = _index(families, "families")
    if rows.keys() != mapping.keys():
        raise ValueError("family mapping must match every report case")
    groups = defaultdict(list)
    for case_id in sorted(rows):
        assignment = mapping[case_id]
        if assignment.keys() != {"case_id", "family"}:
            raise ValueError("invalid family assignment schema")
        family = assignment["family"]
        if not isinstance(family, str) or not family.strip():
            raise ValueError("family must be nonblank text")
        scores = []
        for side in ("baseline", "candidate"):
            value = rows[case_id].get(side)
            if not isinstance(value, dict) or value.get("status") not in STATUSES:
                raise ValueError(f"invalid {side} score")
            if value["status"] == "ok":
                for metric in metrics:
                    score = value.get(metric)
                    if type(score) not in (int, float) or not 0 <= score <= 1 or not isfinite(score):
                        raise ValueError(f"invalid {side} {metric} score")
                scores.append(value)
        delta = (tuple(scores[1][m] - scores[0][m] for m in metrics)
                 if len(scores) == 2 else None)
        groups[family].append(delta)

    incomplete = sorted(name for name, group in groups.items() if None in group)
    complete = [tuple(fmean(row[i] for row in group) for i in range(len(metrics)))
                for name, group in sorted(groups.items()) if name not in incomplete]
    n = len(complete)
    status = ("incomplete_coverage" if incomplete else
              "too_few_families" if n < MIN_FAMILIES else "estimated")
    intervals = (bootstrap_intervals(complete, samples, seed) if status == "estimated"
                 else [None] * len(metrics))
    return dict(
        method="paired_family_percentile_bootstrap", status=status,
        weighting="equal_family", families=len(groups), complete_families=n,
        incomplete_families=incomplete, samples=samples, seed=seed,
        metrics={
            metric: dict(mean_family_delta=fmean(row[i] for row in complete) if n else None,
                         interval_95=intervals[i])
            for i, metric in enumerate(metrics)
        },
    )


def main():
    from .__main__ import parse_records, unique_keys

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("families", type=Path)
    parser.add_argument("--samples", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_text(encoding="utf8"), object_pairs_hook=unique_keys)
        families = parse_records("families", args.families.read_text(encoding="utf8"))
        result = paired_uncertainty(report, families, samples=args.samples, seed=args.seed)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
