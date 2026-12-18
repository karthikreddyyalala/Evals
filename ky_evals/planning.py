"""Map declared retrieval requirements to checks supported by the evidence."""

from .metrics import _check_ids


_METRIC_BY_DIMENSION = {
    "coverage": "recall",
    "precision": "precision",
    "first_hit": "rr",
    "ranking": "ndcg",
}
_REQUIRED = ("ranked_ids", "complete_labels")


def recommend(dimensions: list[str], evidence: list[str]) -> dict:
    """Propose checks for review. Actual labels still need per-case validation."""
    _check_ids(dimensions, "dimensions")
    _check_ids(evidence, "evidence")
    if not dimensions:
        raise ValueError("dimensions must be a nonempty list")

    missing = [field for field in _REQUIRED if field not in evidence]
    metrics = []
    blocked = {}
    for dimension in dimensions:
        if dimension not in _METRIC_BY_DIMENSION:
            blocked[dimension] = "Unsupported dimension for binary document retrieval."
        elif missing:
            blocked[dimension] = "Missing evidence: " + ", ".join(missing)
        else:
            metrics.append(_METRIC_BY_DIMENSION[dimension])
    return {"metrics": metrics, "blocked": blocked}
