"""Source-backed definitions for the binary, per-query scorer."""

_IR = "https://nlp.stanford.edu/IR-book/pdf/irbookonlinereading.pdf#page=192"
_DEFINITIONS = {
    "precision": {
        "name": "Precision@K",
        "definition": "Count relevant documents in the first K positions and divide by K.",
        "limitations": "Empty slots count as misses. Ordering within the cutoff is ignored.",
        "source": _IR,
    },
    "recall": {
        "name": "Recall@K",
        "definition": "Divide relevant hits in the first K positions by all relevant documents.",
        "limitations": "Requires complete relevance labels and a nonempty relevant set.",
        "source": _IR,
    },
    "rr": {
        "name": "Reciprocal rank@K",
        "definition": "Use 1 / rank of the first relevant hit, starting at rank 1. "
                      "Score zero if there is no hit in the first K positions.",
        "limitations": "Ignores every relevant document after the first hit.",
        "source": "https://ir-measur.es/en/latest/measures.html",
    },
    "ndcg": {
        "name": "Binary nDCG@K",
        "definition": "Sum 1 / log2(rank + 1) over relevant hits at ranks 1 through K. "
                      "Divide by the ideal sum at ranks 1 through min(K, total relevant).",
        "limitations": "Binary labels give all relevant documents equal gain before discounting.",
        "source": "https://scikit-learn.org/stable/modules/generated/sklearn.metrics.ndcg_score.html",
    },
}
METRICS = tuple(_DEFINITIONS)


def describe(metric: str) -> dict[str, str]:
    """Return a fresh, JSON-safe description of a supported metric."""
    if metric not in METRICS:
        raise ValueError(f"unknown metric: {metric!r}")
    return {"version": "1.0.0", **_DEFINITIONS[metric]}
