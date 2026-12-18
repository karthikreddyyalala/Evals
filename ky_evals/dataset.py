"""Compile binary relevance judgments without resolving disagreements by vote."""

from .metrics import _check_ids


_FIELDS = {"case_id", "corpus", "reviewer", "relevant"}


def compile_cases(records: list[dict]) -> list[dict]:
    """Require two or more reviewers and unanimous complete labels per case.

    A null label withholds judgment. An empty list explicitly marks the case
    unanswerable. Reviewer IDs must be stable identifiers supplied by the caller.
    """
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

    cases = []
    for case_id, by_reviewer in votes.items():
        distinct = set(by_reviewer.values())
        labels = None
        if len(by_reviewer) >= 2 and len(distinct) == 1 and None not in distinct:
            labels = sorted(distinct.pop())
        cases.append({"case_id": case_id, "corpus": corpora[case_id], "relevant": labels})
    return cases
