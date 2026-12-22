"""Compare two stored local QA runs without sending any new prompts."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from ky_evals.local_inference import compare_qa_runs
from ky_evals.qa import evaluate
from examples.public_benchmark import write_json


def validated_report(path):
    report = json.loads(path.read_text(encoding="utf-8"))
    cases, outputs = report["cases"], report["outputs"]
    if cases.keys() != outputs.keys() or cases.keys() != set(report["sample_ids"]):
        raise ValueError("Report has incomplete or unmatched case IDs")
    digest = sha256(json.dumps(cases, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    if report.get("case_set_sha256", digest) != digest:
        raise ValueError("Report case digest mismatch")
    predictions = {key: row["answer"] for key, row in outputs.items() if row["status"] == "scored"}
    if evaluate(cases, predictions) != report["evaluation"]:
        raise ValueError("Recorded scores differ from independent rescoring")
    return dict(report, case_set_sha256=digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--min-exact-match", type=float, default=0.5)
    args = parser.parse_args()
    try:
        first, second = validated_report(args.baseline), validated_report(args.candidate)
        if first["provenance"] != second["provenance"]:
            raise ValueError("Run provenance differs")
        result = compare_qa_runs(first, second, args.min_exact_match)
        result["baseline_prompt_style"] = first["prompt_style"]
        result["candidate_prompt_style"] = second["prompt_style"]
        write_json(args.output, result)
        print(json.dumps(result, indent=2))
        return int(result["gate"]["decision"] != "pass")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
