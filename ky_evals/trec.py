"""Score a binary TREC run and optionally check trec_eval's four-decimal output."""
import argparse
from hashlib import sha256
import json
from math import fsum, isfinite
from pathlib import Path

from .metrics import score

CUTOFFS = (5, 10, 15, 20, 30, 100, 200, 500, 1000)


def _rows(text, width):
    for n, line in enumerate(text.splitlines(), 1):
        fields = line.split()
        if not fields:
            continue
        if len(fields) != width or fields[0] == "all":
            raise ValueError(f"Invalid {width}-column input at line {n}")
        yield fields


def evaluate(qrels, run, cutoffs=CUTOFFS):
    if not cutoffs or any(type(k) is not int or k < 1 for k in cutoffs):
        raise ValueError("Choose positive integer cutoffs")
    gold, rankings, tags = {}, {}, set()
    for query, _, doc, label in _rows(qrels, 4):
        labels = gold.setdefault(query, {})
        if label not in ("0", "1") or doc in labels:
            raise ValueError("Provide one binary judgment per topic and document")
        labels[doc] = label
    for query, _, doc, rank, raw, tag in _rows(run, 6):
        scores = rankings.setdefault(query, {})
        value = float(raw)
        if not isfinite(value) or doc in scores or int(rank) < 0:
            raise ValueError("Invalid score, rank or duplicate document")
        scores[doc] = value
        tags.add(tag)
    if len(tags) != 1 or rankings.keys() != gold.keys():
        raise ValueError("Provide one run covering exactly the judged topics")

    results = {}
    for query, labels in gold.items():
        relevant = [doc for doc in labels if labels[doc] == "1"]
        if not relevant:
            raise ValueError("Every topic needs a positive judgment")
        scores = rankings[query]
        ranked = sorted(scores, key=lambda doc: (scores[doc], doc), reverse=True)
        row = results[query] = {}
        for k in cutoffs:
            values = score(ranked[:k], relevant, k)
            for name, key in (("P", "precision"), ("recall", "recall"), ("ndcg_cut", "ndcg")):
                row[f"{name}_{k}"] = values[key]
    results["all"] = {key: fsum(r[key] for r in results.values()) / len(results)
                      for key in next(iter(results.values()))}
    return results


def verify(results, reference):
    expected = {(metric, topic): f"{value:.4f}" for topic, row in results.items()
                for metric, value in row.items()}
    seen = set()
    for line in reference.splitlines():
        fields = line.split()
        if not fields or fields[0] not in results["all"]:
            continue
        if len(fields) != 3:
            raise ValueError("Malformed reference row")
        metric, topic, value = fields
        key = metric, topic
        if key in seen or expected.get(key) != value:
            raise ValueError(f"Duplicate, unexpected or mismatched reference for {metric} / {topic}")
        seen.add(key)
    if seen != expected.keys():
        raise ValueError(f"Missing {len(expected) - len(seen)} reference values")
    return len(seen)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qrels", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    try:
        raw = {key: path.read_bytes() for key, path in vars(args).items() if path}
        results = evaluate(raw["qrels"].decode(), raw["run"].decode())
        checks = verify(results, raw["reference"].decode()) if args.reference else None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(schema_version=1, topics=len(results)-1, verified_values=checks,
                          sha256={k: sha256(v).hexdigest() for k, v in raw.items()},
                          scores=results), indent=2))


if __name__ == "__main__":
    main()
