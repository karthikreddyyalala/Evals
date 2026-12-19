"""Generate reviewable retrieval probes from developer-declared topics."""

import hashlib
import json
from itertools import pairwise

_KINDS = {"direct", "multi_topic", "out_of_scope"}
_FIELDS = {"goal", "corpus", "kind", "query"}


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{field} must be nonblank trimmed text")
    return value


def _topics(values, field):
    if not isinstance(values, list):
        raise ValueError(f"{field} must be a list")
    normalized = set()
    for value in values:
        key = " ".join(_text(value, field).casefold().split())
        if key in normalized:
            raise ValueError(f"{field} contains a duplicate topic")
        normalized.add(key)
    return normalized


def _case_id(case):
    payload = json.dumps(case, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":")).encode("ascii")
    return "probe-" + hashlib.sha256(payload).hexdigest()


def generate(spec: dict) -> list[dict]:
    """Produce candidate queries. No relevance labels are inferred."""
    if not isinstance(spec, dict) or spec.keys() != {
        "goal", "corpus", "topics", "out_of_scope"
    }:
        raise ValueError("use case requires goal, corpus, topics and out_of_scope")
    goal = _text(spec["goal"], "goal")
    corpus = _text(spec["corpus"], "corpus")
    topics = _topics(spec["topics"], "topics")
    outside = _topics(spec["out_of_scope"], "out_of_scope")
    if not topics or topics & outside:
        raise ValueError("topics must be nonempty and disjoint from out_of_scope")

    def probe(kind, query):
        row = dict(goal=goal, corpus=corpus, kind=kind, query=query)
        return dict(case_id=_case_id(row), **row)

    return [
        *(probe("direct", f"What does the documentation say about {topic}?")
          for topic in spec["topics"]),
        *(probe("multi_topic", f"What does the documentation say about both {a} and {b}?")
          for a, b in pairwise(spec["topics"])),
        *(probe("out_of_scope", f"What does the documentation say about {topic}?")
          for topic in spec["out_of_scope"]),
    ]


def review_template(cases: list[dict], reviewer: str) -> list[dict]:
    """Create blank annotations bound to the exact probe identity."""
    _text(reviewer, "reviewer")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must be a nonempty list")
    seen = set()
    result = []
    for case in cases:
        if not isinstance(case, dict) or case.keys() != _FIELDS | {"case_id"}:
            raise ValueError("invalid probe schema")
        for key, value in case.items():
            _text(value, key)
        payload = {key: case[key] for key in _FIELDS}
        case_id = case["case_id"]
        if (case["kind"] not in _KINDS or case_id != _case_id(payload)
                or case_id in seen):
            raise ValueError("invalid or duplicate probe identity")
        seen.add(case_id)
        result.append(dict(case_id=case_id, corpus=case["corpus"],
                           reviewer=reviewer, relevant=None))
    return result
