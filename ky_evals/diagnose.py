"""Explain observed retrieval score drops using full submitted rankings.

Run python -m ky_evals.diagnose examples/suite.json examples/cases.jsonl
examples/base.jsonl examples/new.jsonl (all on one line). Exit 0 means the
analysis completed, even with failures. Invalid inputs exit 2. Use the same
reviewed inputs as the release gate and compare the four shared fingerprints.

Ranks are one-based. A null after rank means the ID is absent from the supplied
candidate list, which may itself be truncated. The suggested checks are
hypotheses. Determining a root cause requires further evidence from your system.
"""
import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

from .__main__ import parse_records, plan, unique_keys
from .compare import compare
from .metrics import score
from .registry import METRICS

CHECKS = {
    "absent_from_results": "Check result depth, filters and index membership.",
    "below_cutoff": "Inspect reranking scores and documents above the cutoff.",
    "lower_in_top_k": "Compare ordering, scoring signals and tie breaking.",
}


def diagnose(cases, baseline, candidate, k, *, metrics=METRICS):
    """Group regressions by corpus and document, retaining per-case evidence."""
    if isinstance(metrics, str):
        raise ValueError("expected a collection of metric names")
    metrics = tuple(metrics)
    if any(not isinstance(m, str) for m in metrics) or len(metrics) != len(set(metrics)):
        raise ValueError("expected unique metric names")
    result = compare(cases, baseline, candidate, k, scorer=score, metrics=metrics)
    runs = [{r["case_id"]: r for r in run} for run in (baseline, candidate)]
    failures, excluded = [], []
    affected = defaultdict(list)
    for row in sorted(result["rows"], key=lambda r: r["case_id"]):
        key = row["case_id"]
        old, new = row["baseline"], row["candidate"]
        if old["status"] != "ok":
            excluded.append(dict(case_id=key, reason=old["status"]))
            continue
        drops = {m: old[m] - new[m] for m in metrics if old[m] - new[m] > 1e-12}
        if not drops:
            continue
        corpus = runs[0][key]["corpus"]
        before, after = ({doc: i for i, doc in enumerate(run[key]["ranked"], 1)}
                         for run in runs)
        changes = []
        for doc in old["hits"]:
            rank = after.get(doc)
            if rank is None:
                kind = "absent_from_results"
            elif rank > k:
                kind = "below_cutoff"
            elif rank > before[doc]:
                kind = "lower_in_top_k"
            else:
                continue
            changes.append(dict(document=doc, before=before[doc], after=rank, kind=kind))
            affected[corpus, doc].append(key)
        previous = set(old["hits"])
        failures.append(dict(case_id=key, corpus=corpus, drops=drops, changes=changes,
                             gained=[doc for doc in new["hits"] if doc not in previous],
                             candidate_depth=len(after)))
    groups = [dict(corpus=c, document=d, cases=ids)
              for (c, d), ids in sorted(affected.items(), key=lambda x: (-len(x[1]), x[0]))]
    kinds = {change["kind"] for row in failures for change in row["changes"]}
    return dict(schema_version=1, k=k, metrics=list(metrics), total=result["total"],
                scored=result["scored"], excluded=excluded, failures=failures,
                affected_documents=groups, suggested_checks={s: CHECKS[s] for s in sorted(kinds)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    names = ("plan", "cases", "baseline", "candidate")
    for name in names:
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        raw = {name: getattr(args, name).read_bytes() for name in names}
        spec = json.loads(raw["plan"].decode("utf8"), object_pairs_hook=unique_keys)
        if not isinstance(spec, dict) or "goal" not in spec or "k" not in spec:
            raise ValueError("invalid retrieval plan")
        expected = plan(spec["goal"], spec["k"], spec.get("dimensions"), spec.get("evidence"))
        if spec != expected or expected.get("blocked"):
            raise ValueError("unsupported or blocked retrieval plan")
        records = [parse_records(name, raw[name].decode("utf8")) for name in names[1:]]
        report = diagnose(*records, spec["k"], metrics=spec["metrics"])
        report["sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in raw.items()}
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError) as exc:
        print(f"Invalid diagnostic input: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
