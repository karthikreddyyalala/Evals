"""Measure repeatability of a fixed judge over identical evaluated cases."""

from collections import defaultdict

from .judge import _index


def judge_stability(runs):
    """Report verdict consistency, including abstentions, over >=2 recorded runs.

    Conditional agreement is unanimity across all runs, among cases that
    received a binary verdict on every run. It is not accuracy.
    """
    if not isinstance(runs, list) or len(runs) < 2:
        raise ValueError("at least two judgment runs are required")
    indexes = [_index(run) for run in runs]
    base = indexes[0]
    for index in indexes[1:]:
        if index.keys() != base.keys():
            raise ValueError("repeated judgment keys differ")
        for key, first in base.items():
            if any(first[k] != index[key][k] for k in (
                "case_sha256", "problem_sha256", "rubric_sha256", "judge_id"
            )):
                raise ValueError("repeated judgments must share identical cases, rubric and judge")
    grouped = defaultdict(list)
    for key in base:
        verdicts = [index[key]["verdict"] for index in indexes]
        grouped[key[1]].append(dict(case_id=key[0], verdicts=verdicts))
    result = {}
    for criterion, rows in grouped.items():
        binary = [r for r in rows if "abstain" not in r["verdicts"]]
        unanimous = sum(len(set(r["verdicts"])) == 1 for r in binary)
        result[criterion] = dict(
            total=len(rows), runs=len(runs),
            unanimous_binary=unanimous,
            unanimous_abstain=sum(set(r["verdicts"]) == {"abstain"} for r in rows),
            binary_coverage=len(binary) / len(rows),
            conditional_binary_agreement=unanimous / len(binary) if binary else None,
            unstable=[r["case_id"] for r in rows if len(set(r["verdicts"])) > 1],
            abstained=[r["case_id"] for r in rows if "abstain" in r["verdicts"]],
            rows=rows,
        )
    return result
