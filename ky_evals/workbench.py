"""Explore evaluation methods and replay a reviewed retrieval experiment.

From the repository root run python -m ky_evals.workbench methods, or append
a method ID for details. Try python -m ky_evals.workbench run demo-out for
a deliberately blocked release. Use a fresh output directory for each run.
"""
import argparse
import hashlib
import json
import sys
import tempfile
from importlib.util import find_spec
from pathlib import Path

from . import __version__
from .__main__ import parse_records, replay, unique_keys
from .dashboard import render_dashboard
from .gate import evaluate_gate
from .registry import METRICS, describe
from .uncertainty import paired_uncertainty

DEFAULTS = dict(plan="suite.json", cases="cases.jsonl", baseline="base.jsonl",
                candidate="new.jsonl", policy="release-policy.json")


def catalog():
    """Keep source-backed metric definitions separate from project decisions."""
    methods = {m: dict(describe(m), mode="retrieval", requires=[
        "ranked_ids", "complete_labels", "positive cutoff", "matching corpus"
    ], implementation="ky_evals.metrics.score") for m in METRICS}

    def add(key, mode, definition, requires, limitations, source, implementation):
        methods[key] = dict(mode=mode, definition=definition, requires=requires,
                            limitations=limitations, source=source, implementation=implementation)

    add("correctness", "observation", "Compare an answer with a reviewed reference.",
        ["question", "answer", "reference", "rubric", "judge"],
        "A wrong or outdated reference can invalidate a verdict.",
        "examples/answer_rubric.json", "ky_evals.judge.judge_answers")
    add("groundedness", "observation", "Check whether retrieved passages support factual claims.",
        ["question", "answer", "context", "rubric", "judge"],
        "A passage may support a claim while containing an error.",
        "examples/answer_rubric.json", "ky_evals.judge.judge_answers")
    add("calibration", "audit", "Measure missed failures, false alarms and agreement with humans.",
        ["paired human and judge labels"], "Agreement depends on the sample and label quality.",
        "ky_evals/calibration.py", "ky_evals.calibration.calibrate")
    add("stability", "audit", "Measure verdict consistency and binary coverage.",
        ["two or more identical case sets", "fixed judge and rubric"],
        "A consistently wrong judge can be stable.",
        "ky_evals/stability.py", "ky_evals.stability.judge_stability")
    add("uncertainty", "estimate", "Bootstrap paired score differences by scenario family.",
        ["complete paired scores", "at least ten independent families"],
        "The family floor is a project rule. Results depend on the sampling design.",
        "docs/uncertainty.md", "ky_evals.uncertainty.paired_uncertainty")
    add("release", "policy", "Check coverage, score floors, regression budgets and critical cases.",
        ["reviewed retrieval report", "versioned thresholds"],
        "An observed pass applies only to the tested cases and chosen policy.",
        "docs/release-gate.md", "ky_evals.gate.evaluate_gate")
    if find_spec("ky_evals.diagnose"):
        add("diagnostics", "analysis", "Group score drops by affected document and rank change.",
            ["paired rankings", "labels", "cutoff"], "Submitted lists may be truncated.",
            "ky_evals/diagnose.py", "ky_evals.diagnose.diagnose")
    return methods


def _dump(value):
    return json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"


def run(args):
    """Read each input once and replay a private snapshot before publishing."""
    out = args.output.absolute()
    if out.exists() or out.is_symlink():
        raise ValueError("choose a new output directory")
    paths = {key: getattr(args, key) for key in DEFAULTS}
    if args.families:
        paths["families"] = args.families
    raw = {key: path.read_bytes() for key, path in paths.items()}
    policy = json.loads(raw["policy"].decode("utf8"), object_pairs_hook=unique_keys)
    fingerprints = {key: hashlib.sha256(data).hexdigest() for key, data in raw.items()}
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp)
        inputs = {}
        for name in ("plan", "cases", "baseline", "candidate"):
            inputs[name] = folder / name
            inputs[name].write_bytes(raw[name])
        report = replay(argparse.Namespace(**inputs))
        gate = evaluate_gate(report, policy)
        gate.update(policy=policy, scorer_version=__version__,
                    sha256=dict(report["sha256"], policy=fingerprints["policy"]))
        methods = catalog()
        files = {"report.json": _dump(report), "gate.json": _dump(gate),
                 "dashboard.html": render_dashboard(report), "methods.json": _dump(methods)}
        if args.families:
            families = parse_records("families", raw["families"].decode("utf8"))
            files["uncertainty.json"] = _dump(paired_uncertainty(report, families))
        if "diagnostics" in methods:
            from .diagnose import diagnose
            rows = [parse_records(k, raw[k].decode("utf8")) for k in ("cases", "baseline", "candidate")]
            details = diagnose(*rows, report["plan"]["k"], metrics=report["plan"]["metrics"])
            files["diagnostics.json"] = _dump(dict(details, sha256=report["sha256"]))
        staged = folder / "results"
        staged.mkdir()
        summary = dict(decision=gate["decision"], scored=report["scored"], total=report["total"],
                       violations=len(gate["violations"]), inputs=fingerprints, artifacts={},
                       scorer_version=__version__)
        for name, content in files.items():
            data = content.encode("utf8")
            (staged / name).write_bytes(data)
            summary["artifacts"][name] = hashlib.sha256(data).hexdigest()
        (staged / "manifest.json").write_bytes(_dump(summary).encode("utf8"))
        staged.rename(out)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("methods").add_argument("method", nargs="?", choices=list(catalog()))
    job = commands.add_parser("run", help="Replay paired retrieval results and write the evidence")
    job.add_argument("output", type=Path)
    for name, filename in DEFAULTS.items():
        job.add_argument("--" + name, type=Path, default=Path("examples") / filename)
    job.add_argument("--families", type=Path)
    args = parser.parse_args()
    if args.command == "methods":
        methods = catalog()
        print(_dump(methods[args.method] if args.method else methods), end="")
        return 0
    try:
        summary = run(args)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(_dump(summary), end="")
    return int(summary["decision"] == "block")


if __name__ == "__main__":
    sys.exit(main())
