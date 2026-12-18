"""Compare recorded judge verdicts against independent human labels."""

from math import sqrt
from statistics import NormalDist


def _wilson(hits: int, n: int) -> list[float] | None:
    """Two-sided 95% Wilson score interval for independent binomial trials.

    https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm
    """
    if not n:
        return None
    z = NormalDist().inv_cdf(0.975)
    center = hits + z**2 / 2
    margin = z * sqrt(hits * (n - hits) / n + z**2 / 4)
    return [
        0.0 if hits == 0 else (center - margin) / (n + z**2),
        1.0 if hits == n else (center + margin) / (n + z**2),
    ]


def calibrate(records: list[dict]) -> dict:
    """Treat failure as positive. Undefined rates remain null on JSON export.

    Cohen's kappa uses the empirical marginal frequencies of both reviewers.
    https://scikit-learn.org/stable/modules/generated/sklearn.metrics.cohen_kappa_score.html
    """
    if not isinstance(records, list) or not records:
        raise ValueError("records must be a nonempty list")
    seen = set()
    missed = []
    tp = tn = fp = 0
    for i, row in enumerate(records):
        if not isinstance(row, dict) or row.keys() != {"case_id", "human", "judge"}:
            raise ValueError(f"records[{i}] requires exactly case_id, human and judge")
        case_id = row["case_id"]
        if not isinstance(case_id, str) or not case_id.strip() or case_id in seen:
            raise ValueError(f"records[{i}].case_id must be a unique nonblank string")
        seen.add(case_id)
        for field in ("human", "judge"):
            if row[field] not in ("pass", "fail"):
                raise ValueError(f"records[{i}].{field} must be pass or fail")
        if row["human"] == "fail":
            if row["judge"] == "fail":
                tp += 1
            else:
                missed.append(case_id)
        elif row["judge"] == "fail":
            fp += 1
        else:
            tn += 1

    fn = len(missed)
    n = len(records)
    actual, flagged = tp + fn, tp + fp
    # Scale both probabilities by n² before subtraction to keep counts exact.
    expected = actual * flagged + (n - actual) * (n - flagged)
    observed = (tp + tn) * n
    return {
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "failure_recall": tp / actual if actual else None,
        "failure_precision": tp / flagged if flagged else None,
        "agreement": (tp + tn) / n,
        "cohen_kappa": (observed - expected) / (n**2 - expected) if expected != n**2 else None,
        "failure_recall_wilson_95": _wilson(tp, actual),
        "missed_failure_ids": missed,
    }
