"""Deterministic fixture, not a general-purpose judge or an LLM."""

import json


def complete(prompt):
    row = json.loads(prompt)
    kind = row["criterion"]["evidence"]
    answer = row["answer"]
    evidence = row["evidence"]
    if kind == "reference":
        passed = answer == evidence
        ids = []
    elif kind == "context":
        ids = [p["id"] for p in evidence if answer and answer in p["text"]]
        passed = bool(ids)
    else:
        raise ValueError("fixture only supports reference and context")
    return json.dumps(dict(verdict="pass" if passed else "fail",
                           rationale="Fixture literal match." if passed else "Fixture mismatch.",
                           evidence_ids=ids))
