"""Plan, run and gate evaluations of AI applications."""
import argparse
import hashlib
from io import StringIO
import json
import sys
from pathlib import Path

from . import __version__
from .planning import recommend
from .registry import METRICS, describe


def plan(goal, k, dimensions=None, evidence=None):
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError("goal must be nonblank text")
    spec = {
        "task": "binary_document_retrieval_v1",
        "goal": goal,
        "precision_rule": "hits divided by k, missing slots count as misses",
        "k": k,
        "metrics": list(METRICS),
        "requires": "Complete document relevance labels and paired rankings",
        "limits": "Does not measure answer accuracy or faithfulness",
    }

    if dimensions is None and evidence is None:
        return spec
    if dimensions is None:
        raise ValueError("--evidence requires --dimension")
    if evidence is None:
        evidence = []
    selection = recommend(dimensions, evidence)
    spec.update(selection, task="binary_document_retrieval_v2",
                dimensions=dimensions, evidence=evidence,
                definitions={m: describe(m) for m in selection["metrics"]})
    return spec


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key {key}")
        obj[key] = value
    return obj


def parse_records(name, text):
    result = []
    for line_no, line in enumerate(StringIO(text), 1):
        try:
            result.append(json.loads(line, object_pairs_hook=unique_keys))
        except ValueError as error:
            raise ValueError(f"{name} line {line_no}: {error}") from error
    return result


def replay(args):
    from .compare import compare
    from .metrics import score

    hashes = {}

    def load(name):
        data = getattr(args, name).read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        return data.decode("utf-8")

    def records(name):
        return parse_records(name, load(name))

    spec = json.loads(load("plan"), object_pairs_hook=unique_keys)
    if not isinstance(spec, dict) or "goal" not in spec or "k" not in spec:
        raise ValueError("invalid retrieval plan")
    if spec != plan(spec["goal"], spec["k"], spec.get("dimensions"), spec.get("evidence")):
        raise ValueError("unsupported plan, regenerate with the plan command")
    if spec.get("blocked"):
        raise ValueError(f"blocked plan: {spec['blocked']}")
    report = compare(records("cases"), records("baseline"), records("candidate"),
                     spec["k"], scorer=score, metrics=spec["metrics"])
    regressions = {
        metric: [row["case_id"] for row in report["rows"]
                 if row["baseline"]["status"] == "ok"
                 and row["candidate"][metric] < row["baseline"][metric]]
        for metric in spec["metrics"]
    }
    return dict(report, plan=spec, version=__version__, sha256=hashes,
                regressions=regressions)


def main():
    if sys.argv[1:2] == ["test"]:
        from .suite import main as run
        return run(sys.argv[2:])
    if sys.argv[1:2] == ["mutate"]:
        from .mutate import main as run
        return run(sys.argv[2:])
    if sys.argv[1:2] == ["check-judge"]:
        from .grader import main as run
        return run(sys.argv[2:])
    if sys.argv[1:2] == ["init"]:
        from .init import main as run
        return run(sys.argv[2:])
    if sys.argv[1:2] == ["advise"]:
        from .advise import main as run
        return run(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="add an evaluation suite to a project, or try --example")
    commands.add_parser("advise", help="read an AI project and suggest what to evaluate")
    commands.add_parser("test", help="run a suite against your application")
    commands.add_parser("mutate", help="plant faults in a saved report and see what the suite misses")
    commands.add_parser("check-judge", help="compare an AI grader with human labels")
    draft = commands.add_parser("plan", help="draft a retrieval suite")
    draft.add_argument("--goal", required=True)
    draft.add_argument("--k", type=int, required=True)
    draft.add_argument("--dimension", action="append",
                       help="repeat for coverage, precision, first_hit or ranking")
    draft.add_argument("--evidence", action="append",
                       help="repeat to declare ranked_ids and complete_labels")
    run = commands.add_parser("run", help="replay a reviewed plan")
    for name in ("plan", "cases", "baseline", "candidate"):
        run.add_argument(name, type=Path)
    run.add_argument("--html", action="store_true", help="emit standalone HTML")
    run.add_argument("--strict", action="store_true",
                      help="exit 1 for incomplete coverage or any per-case regression")
    for name, help_text in (("prepare", "compile reviewer annotations into cases"),
                            ("audit", "explain annotation readiness"),
                            ("calibrate", "audit recorded judge decisions")):
        commands.add_parser(name, help=help_text).add_argument("input", type=Path)
    commands.add_parser("generate", help="draft retrieval probes from a use case").add_argument("input", type=Path)
    for name, help_text in (("generate-model", "draft probes using a supplied model"),
                            ("collect", "collect live rankings using a supplied retriever")):
        adapter = commands.add_parser(name, help=help_text)
        adapter.add_argument("input", type=Path)
        adapter.add_argument("--adapter", required=True, help="trusted local module:function")
    template = commands.add_parser("review-template", help="create blank review annotations")
    template.add_argument("input", type=Path)
    template.add_argument("--reviewer", required=True)
    judge = commands.add_parser("judge", help="record answer judgments with a supplied model")
    judge.add_argument("input", type=Path)
    judge.add_argument("--rubric", type=Path, required=True)
    judge.add_argument("--adapter", required=True)
    judge.add_argument("--judge-id", required=True)
    commands.add_parser("judge-review", help="create blank human labels").add_argument("input", type=Path)
    for name in ("judge-calibrate", "judge-compare"):
        sub = commands.add_parser(name)
        sub.add_argument("first", type=Path)
        sub.add_argument("second", type=Path)
    stability = commands.add_parser("judge-stability", help="compare repeated judge runs on identical inputs")
    stability.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()
    status = 0
    try:
        if args.command == "plan":
            result = plan(args.goal, args.k, args.dimension, args.evidence)
        elif args.command == "run":
            result = replay(args)
            if args.strict and (result["scored"] != result["total"]
                                or any(result["regressions"].values())):
                status = 1
            if args.html:
                from .report import render
                sys.stdout.buffer.write(render(result).encode("utf8"))
                return status
        elif args.command == "judge-stability":
            from .stability import judge_stability
            result = judge_stability([parse_records(str(path), path.read_text(encoding="utf8"))
                                      for path in args.runs])
        elif args.command in ("judge-calibrate", "judge-compare"):
            from .judge import calibrate_answers, compare_answers
            first, second = (parse_records(str(path), path.read_text(encoding="utf8"))
                             for path in (args.first, args.second))
            result = (calibrate_answers(first, second) if args.command == "judge-calibrate"
                      else compare_answers(first, second))
        else:
            raw = args.input.read_bytes()
            if args.command in ("generate", "generate-model"):
                from .generation import generate, generate_with_model
                spec = json.loads(raw, object_pairs_hook=unique_keys)
                if args.command == "generate-model":
                    from .adapters import load_adapter
                    cases = generate_with_model(spec, load_adapter(args.adapter))
                else:
                    cases = generate(spec)
                for case in cases:
                    print(json.dumps(case))
                return 0
            rows = parse_records(args.command, raw.decode("utf8"))
            if args.command in ("judge", "judge-review"):
                from .judge import judge_answers, human_template
                if args.command == "judge":
                    from .adapters import load_adapter
                    rubric = json.loads(args.rubric.read_bytes(), object_pairs_hook=unique_keys)
                    output = judge_answers(rows, rubric, load_adapter(args.adapter), args.judge_id)
                else:
                    output = human_template(rows)
                for row in output:
                    print(json.dumps(row))
                return 0
            if args.command == "collect":
                from .adapters import collect_rankings, load_adapter
                for row in collect_rankings(rows, load_adapter(args.adapter)):
                    print(json.dumps(row))
                return 0
            if args.command == "review-template":
                from .generation import review_template
                for annotation in review_template(rows, args.reviewer):
                    print(json.dumps(annotation))
                return 0
            if args.command == "prepare":
                from .dataset import compile_cases
                for case in compile_cases(rows):
                    print(json.dumps(case))
                return 0
            if args.command == "audit":
                from .dataset import audit_cases
                result = dict(audit_cases(rows), sha256=hashlib.sha256(raw).hexdigest())
            else:
                from .calibration import calibrate
                result = calibrate(rows)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
