"""Deterministic retrieval scores for one query with binary relevance."""

from math import fsum, log2


def _check_ids(ids: list[str], field: str) -> None:
    if not isinstance(ids, list):
        raise ValueError(f"{field} must be a list")
    seen = set()
    for index, doc in enumerate(ids):
        if not isinstance(doc, str) or not doc.strip():
            raise ValueError(f"{field}[{index}] must be a nonblank string")
        if doc in seen:
            raise ValueError(f"{field}[{index}] duplicates an earlier ID")
        seen.add(doc)


def score(ranked: list[str], relevant: list[str] | None, k: int) -> dict:
    """Use k precision slots. Unknown and reviewed-empty labels remain unscored."""
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    _check_ids(ranked, "ranked")
    if relevant is None:
        return {"status": "insufficient_evidence"}
    _check_ids(relevant, "relevant")
    if not relevant:
        return {"status": "unanswerable"}

    top = ranked[:k]
    gold = set(relevant)
    ranks = [i for i, doc in enumerate(top, start=1) if doc in gold]
    hits = [top[i - 1] for i in ranks]
    found = set(hits)
    dcg = fsum(1 / log2(i + 1) for i in ranks)
    ideal = fsum(1 / log2(i + 1) for i in range(1, min(k, len(gold)) + 1))
    return {
        "status": "ok",
        "precision": len(hits) / k,
        "recall": len(hits) / len(gold),
        "rr": 1 / ranks[0] if ranks else 0.0,
        "ndcg": dcg / ideal,
        "hits": hits,
        "missing": [doc for doc in relevant if doc not in found],
    }
