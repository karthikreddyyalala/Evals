"""Draft an evaluation from English or score a recorded claim review or action trace."""
import argparse
import json
import re
import sys

from .__main__ import plan, unique_keys
from .metrics import _check_ids
from .workbench import catalog

_RAG = "https://aclanthology.org/2024.eacl-demo.16/"
_FACT = "https://aclanthology.org/2023.emnlp-main.741/"
_TOOL = "https://arxiv.org/abs/2406.12045"
_PATTERNS = {
    "retrieval": r"retriev(?:e[sd]?|al|ing)|search(?:es|ing)?|rag|rank(?:s|ing)?|finds? documents",
    "answers": r"answers?|answering|chatbots?|question answering|rag|groundedness|hallucinations?|summari[sz](?:e[sd]?|ing|ation)",
    "actions": r"tools?|function calls?|calls? (?:an? )?api|(?:process(?:es)?|issue[sd]?|send[s]?|approve[s]?) refunds?|book[s]? (?:flights?|tickets?)",
}
_METHODS = {"retrieval": ("recall","precision","rr","ndcg"),
            "answers": ("correctness","groundedness","claims"), "actions": ("actions",)}
_NEGATION = re.compile(r"\b(?:no|never|without|not|cannot|\w+n['’]t)\b", re.I)


def knowledge():
    """Research links explain the motivation. Scoring conventions are local."""
    methods = catalog()
    for key in ("correctness", "groundedness"):
        methods[key]["rubric"] = methods[key]["source"]
        methods[key]["source"] = _RAG
    methods["claims"] = dict(mode="review", source=_FACT,
        definition="Fraction of reviewed atomic claims marked supported, alongside review coverage.",
        requires=["claim_reviews", "source_ids"], implementation="ky_evals.design.claims",
        limitations="Requires independent claim labels. Source IDs alone cannot establish entailment.")
    methods["actions"] = dict(mode="trace", source=_TOOL,
        definition="Compare ordered tool calls, exact arguments and final state with a reviewed fixture.",
        requires=["expected_calls", "actual_calls", "target_state", "observed_state"],
        implementation="ky_evals.design.actions",
        limitations="Strict ordering rejects alternative valid paths. Only recorded events are checked.")
    return {key: methods[key] for keys in _METHODS.values() for key in keys}


def design(goal, evidence=(), k=3):
    if not isinstance(goal, str) or not goal.strip() or type(k) is not int or k < 1:
        raise ValueError("provide a nonblank goal and positive integer cutoff")
    methods = knowledge()
    available = list(evidence)
    _check_ids(available, "evidence")
    allowed = {e for m in methods.values() for e in m["requires"]} - {"positive cutoff"}
    if set(available) - allowed:
        raise ValueError(f"unknown evidence, choose from {sorted(allowed)}")
    tasks, checks, questions = {}, [], []
    for clause in re.split(r"[,.;!?\n]|\b(?:but|however)\b", goal, flags=re.I):
        for task, pattern in _PATTERNS.items():
            match = re.search(r"\b(?:" + pattern + r")\b", clause, re.I)
            if not match:
                continue
            if _NEGATION.search(clause[:match.start()]):
                questions.append(f"Does the negated phrase '{clause.strip()}' exclude {task}?")
                continue
            tasks.setdefault(task, match.group())
    if not tasks:
        questions.append("What should the system retrieve, answer or change?")
    supplied = set(available) | {"positive cutoff"}
    for task, matched in tasks.items():
        for key in _METHODS[task]:
            method = methods[key]
            missing = [e for e in method["requires"] if e not in supplied]
            checks.append(dict(method, id=key, matched=matched, missing=missing))
    suite = None
    if "retrieval" in tasks:
        if {"ranked_ids", "complete_labels", "matching corpus"} <= supplied:
            suite = plan(goal, k, ["coverage", "precision", "first_hit", "ranking"],
                         ["ranked_ids", "complete_labels"])
        questions.append("Do both rankings and labels refer to the same corpus revision?")
    if "answers" in tasks:
        questions.append("Who will review reference answers and evidence for each factual claim?")
    if "actions" in tasks:
        questions.append("Which actions are allowed, and what state should remain after a refusal?")
    return dict(version=1, goal=goal, tasks=list(tasks), review_required=True,
                declared_evidence=available, checks=checks, questions=questions, retrieval_plan=suite)


def claims(rows, sources):
    _check_ids(sources, "sources")
    if not isinstance(rows, list):
        raise ValueError("expected a list of claim reviews")
    groups = {"supported": [], "unsupported": [], "unknown": []}
    seen = []
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"id","verdict","sources"}:
            raise ValueError("expected id, verdict and sources per claim")
        verdict = row["verdict"]
        if not isinstance(verdict, str) or verdict not in groups:
            raise ValueError("invalid verdict")
        _check_ids(row["sources"], "claim sources")
        if set(row["sources"]) - set(sources) or (verdict == "supported" and not row["sources"]):
            raise ValueError("supported claims need citations and all IDs must exist")
        groups[verdict].append(row["id"])
        seen.append(row["id"])
    _check_ids(seen, "claim IDs")
    reviewed = len(rows) - len(groups["unknown"])
    return dict(groups, total=len(rows), reviewed=reviewed,
                coverage=reviewed / len(rows) if rows else None,
                support_on_reviewed=len(groups["supported"]) / reviewed if reviewed else None)


def _canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def actions(expected, actual, target, observed):
    for calls in (expected, actual):
        if not isinstance(calls, list):
            raise ValueError("expected lists of tool calls")
        for call in calls:
            if (not isinstance(call, dict) or call.keys() != {"tool","args"}
                    or not isinstance(call["args"], dict)):
                raise ValueError("each call needs a tool name and args object")
            _check_ids([call["tool"]], "tool")
    if not isinstance(target, dict) or not isinstance(observed, dict):
        raise ValueError("states must be objects")
    differences = [i for i in range(max(len(expected), len(actual)))
                   if i >= min(len(expected), len(actual)) or _canonical(expected[i]) != _canonical(actual[i])]
    state = _canonical(target) == _canonical(observed)
    return dict(passed=not differences and state, mismatched_indices=differences, state_matches=state)


def _reject_constant(value):
    raise ValueError(f"invalid JSON number {value}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    draft = commands.add_parser("plan")
    draft.add_argument("goal")
    draft.add_argument("--evidence", action="append", default=[])
    draft.add_argument("--k", type=int, default=3)
    commands.add_parser("methods")
    for name in ("claims","actions"):
        commands.add_parser(name, help="read one JSON object from standard input")
    args = parser.parse_args()
    try:
        if args.command == "plan":
            result = design(args.goal, args.evidence, args.k)
        elif args.command == "methods":
            result = knowledge()
        else:
            data = json.load(sys.stdin, object_pairs_hook=unique_keys, parse_constant=_reject_constant)
            fields = {"rows","sources"} if args.command == "claims" else {"expected","actual","target","observed"}
            if not isinstance(data, dict) or data.keys() != fields:
                raise ValueError(f"expected {sorted(fields)}")
            result = (claims if args.command == "claims" else actions)(**data)
        print(json.dumps(result, indent=2, allow_nan=False))
        return int(result.get("passed") is False)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
