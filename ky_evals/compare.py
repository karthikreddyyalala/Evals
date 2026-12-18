"""Paired comparison of two retrieval runs over a fixed set of cases."""

from collections.abc import Callable
from statistics import fmean

from .registry import METRICS


def _index(records: list[dict], name: str, field: str) -> dict[str, dict]:
    if not isinstance(records, list) or not records:
        raise ValueError(f"{name} must be a nonempty list")
    index = {}
    for pos, record in enumerate(records):
        path = f"{name}[{pos}]"
        if not isinstance(record, dict):
            raise ValueError(f"{path} must be an object")
        for key in ("case_id", "corpus"):
            if not isinstance(record.get(key), str) or not record[key].strip():
                raise ValueError(f"{path}.{key} must be a nonblank string")
        extra = record.keys() - {"case_id", "corpus", field}
        if extra:
            raise ValueError(f"{path} unknown fields {sorted(extra, key=str)}")
        case_id = record["case_id"]
        if case_id in index:
            raise ValueError(f"{path}.case_id duplicates {case_id!r}")
        if field not in record:
            raise ValueError(f"{path}.{field} is required")
        if not isinstance(record[field], list) and not (field == "relevant" and record[field] is None):
            raise ValueError(f"{path}.{field} must be a list of document IDs")
        index[case_id] = record
    return index


def _means(pairs: list[dict], metrics) -> dict | None:
    if not pairs:
        return None
    means = {
        name: {metric: fmean(row[name][metric] for row in pairs) for metric in metrics}
        for name in ("baseline", "candidate")
    }
    means["delta"] = {
        metric: means["candidate"][metric] - means["baseline"][metric]
        for metric in metrics
    }
    return means


def compare(cases: list[dict], baseline: list[dict], candidate: list[dict], k: int,
            *, scorer: Callable, metrics=METRICS) -> dict:
    """Average over pairs with two usable scores. Retain every row for inspection."""
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    metrics = tuple(metrics)
    if not metrics or any(m not in METRICS for m in metrics):
        raise ValueError("expected known metrics")
    labels = _index(cases, "cases", "relevant")
    runs = {
        "baseline": _index(baseline, "baseline", "ranked"),
        "candidate": _index(candidate, "candidate", "ranked"),
    }
    for name, run in runs.items():
        if labels.keys() != run.keys():
            missing = sorted(labels.keys() - run.keys())
            extra = sorted(run.keys() - labels.keys())
            raise ValueError(f"{name} case IDs differ: missing={missing}, extra={extra}")
        mismatches = [key for key in labels if labels[key]["corpus"] != run[key]["corpus"]]
        if mismatches:
            raise ValueError(f"{name} corpus mismatch for {mismatches}")

    rows = []
    for key, case in labels.items():
        row = {"case_id": key}
        for name, run in runs.items():
            try:
                result = scorer(run[key]["ranked"], case["relevant"], k)
                row[name] = {field: value for field, value in result.items()
                             if field not in METRICS or field in metrics}
            except ValueError as exc:
                raise ValueError(f"{name} case {key!r}: {exc}") from exc
        rows.append(row)
    pairs = [row for row in rows if all(row[name]["status"] == "ok" for name in runs)]
    return {
        "total": len(rows),
        "scored": len(pairs),
        "coverage": len(pairs) / len(rows),
        "rows": rows,
        "means": _means(pairs, metrics),
    }
