"""Compile binary relevance judgments without resolving disagreements by vote."""

from .metrics import _check_ids


_FIELDS = {"case_id", "corpus", "reviewer", "relevant"}


def _review_groups(records: list[dict]) -> tuple[dict, dict]:
    """Validate the annotation schema and group votes by case."""
    if not isinstance(records, list) or not records:
        raise ValueError("annotations must be a nonempty list")

    corpora = {}
    votes = {}
    for i, record in enumerate(records):
        path = f"annotations[{i}]"
        if not isinstance(record, dict) or record.keys() != _FIELDS:
            raise ValueError(f"{path} requires exactly case_id, corpus, reviewer, relevant")
        for key in ("case_id", "corpus", "reviewer"):
            value = record[key]
            if not isinstance(value, str) or not value or value != value.strip():
                raise ValueError(f"{path}.{key} must be a nonempty, trimmed string")

        case_id, corpus, reviewer = record["case_id"], record["corpus"], record["reviewer"]
        if corpora.setdefault(case_id, corpus) != corpus:
            raise ValueError(f"{path}.corpus conflicts with earlier review of {case_id!r}")
        by_reviewer = votes.setdefault(case_id, {})
        if reviewer in by_reviewer:
            raise ValueError(f"{path}.reviewer duplicates an earlier review of {case_id!r}")
        labels = record["relevant"]
        if labels is not None:
            _check_ids(labels, f"{path}.relevant")
        by_reviewer[reviewer] = None if labels is None else frozenset(labels)

    return corpora, votes


def _status(by_reviewer: dict) -> str:
    if len(by_reviewer) < 2:
        return "too_few_reviews"
    distinct = set(by_reviewer.values())
    if None in distinct:
        return "incomplete_review"
    if len(distinct) != 1:
        return "disagreement"
    return "agreed" if next(iter(distinct)) else "unanswerable"


def compile_cases(records: list[dict]) -> list[dict]:
    """Require at least two reviewers and unanimous complete labels."""
    corpora, votes = _review_groups(records)
    cases = []
    for case_id, by_reviewer in votes.items():
        status = _status(by_reviewer)
        labels = (sorted(next(iter(by_reviewer.values())))
                  if status in ("agreed", "unanswerable") else None)
        cases.append({"case_id": case_id, "corpus": corpora[case_id], "relevant": labels})
    return cases


def audit_cases(records: list[dict]) -> dict:
    """Explain why labels are or are not ready, without exposing reviewer IDs."""
    corpora, votes = _review_groups(records)
    counts = dict.fromkeys(("agreed", "unanswerable", "too_few_reviews",
                           "incomplete_review", "disagreement"), 0)
    rows = []
    for case_id, reviewers in votes.items():
        status = _status(reviewers)
        counts[status] += 1
        rows.append(dict(case_id=case_id, corpus=corpora[case_id],
                         status=status, review_count=len(reviewers)))
    ready = counts["agreed"] + counts["unanswerable"]
    return dict(total=len(rows), ready=ready, ready_fraction=ready / len(rows),
                counts=counts, rows=rows)
