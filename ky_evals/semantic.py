"""Review pipeline answers with a trusted judge. Exact checks remain authoritative.

Run python -m ky_evals.semantic decisions.json expected.json observed.json
for an offline count. Add --judge ky_evals.openai_adapter:complete_judge
--judge-id MODEL_VERSION --max-calls 10 to dispatch after configuring the
adapter. This shares questions, expected answers and observed answers.
Keep the report private because rationales may quote inputs. Give reviewers
only the labels and original examples for independent calibration.
"""
import argparse
import json
from pathlib import Path

from .adapters import load_adapter
from .conversations import _load
from .judge import VERDICTS, human_template, judge_answers
from .pipeline import _suite, run

RUBRIC = [dict(id="equivalence", evidence="reference", criterion=(
    "Does the answer preserve the reference meaning for this question? Accept paraphrases. "
    "Fail changed quantities, units, negations, conditions, missing required facts or "
    "unsupported material claims. Abstain if equivalence cannot be established."))]


def _prepare(plan, gold, actual):
    exact = run(plan, gold, actual)
    cases = []
    for case in _suite(plan)["accepted"]:
        if case["task"] != "answers":
            raise ValueError("Select only answers for semantic review.")
        key = case["id"]
        cases.append(dict(case_id=key, corpus="reviewed", question=case["prompt"],
                          reference=gold["cases"][key], answer=actual["cases"][key], context=[]))
    return exact, cases


def assess(plan, gold, actual, complete, judge_id, max_calls):
    exact, cases = _prepare(plan, gold, actual)
    if type(max_calls) is not int or not len(cases) <= max_calls <= 30:
        raise ValueError("Set max calls to cover every accepted answer, up to 30.")
    rows = judge_answers(cases, RUBRIC, complete, judge_id)
    counts = {v: sum(r["verdict"] == v for r in rows) for v in VERDICTS}
    return dict(schema_version=1, exact=exact, counts=counts, judgments=rows,
                labels=human_template(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("decisions", "expected", "observed"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--judge")
    parser.add_argument("--judge-id")
    parser.add_argument("--max-calls", type=int)
    args = parser.parse_args()
    try:
        inputs = [_load(p.read_bytes()) for p in (args.decisions, args.expected, args.observed)]
        if all(x is None for x in (args.judge, args.judge_id, args.max_calls)):
            exact, cases = _prepare(*inputs)
            result = dict(exact=exact, planned_calls=len(cases), rubric=RUBRIC)
        elif args.judge and args.judge_id and args.max_calls:
            result = assess(*inputs, load_adapter(args.judge), args.judge_id, args.max_calls)
        else:
            parser.error("Supply --judge, --judge-id and --max-calls together.")
    except (ValueError, OSError, ImportError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return int(result["exact"]["decision"] == "block")


if __name__ == "__main__":
    raise SystemExit(main())
