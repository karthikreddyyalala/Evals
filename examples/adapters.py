"""Offline example: model-shaped fixture and a real local keyword retriever."""

import json
import re

DOCUMENTS = {
    "refund": "refund eligibility and refund conditions",
    "cancellation": "cancellation fees and cancellation policy",
    "contact": "support contact and operating hours",
}


def complete(prompt):
    """Deterministic stand-in for a model; accepts the example use case."""
    request = json.loads(prompt)
    if request["use_case"]["corpus"] != "demo-v1":
        raise ValueError("unknown corpus")
    return json.dumps([
        {"slot": slot["slot"], "query": slot["query"].replace(
            "What does the documentation say about", "Can you explain")}
        for slot in request["slots"]
    ])


def retrieve(query, corpus):
    """Return document IDs in descending word-overlap order."""
    if corpus != "demo-v1":
        raise ValueError("unknown corpus")
    words = set(re.findall(r"\w+", query.casefold()))
    scores = [(len(words & set(re.findall(r"\w+", content))), doc)
              for doc, content in DOCUMENTS.items()]
    return [doc for hits, doc in sorted(scores, key=lambda row: (-row[0], row[1]))
            if hits]
