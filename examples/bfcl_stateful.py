"""Re-execute pinned BFCL v4 multi_turn_base simulations and preserve paired verdicts.

Run this example in a separate process. It imports only the checksum-verified
simulator sources listed in the committed manifest, never the upstream evaluator.
"""
import argparse
from collections import Counter
from hashlib import sha256
import importlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from ky_evals.stateful import archived_outcomes, replay
from ky_evals.tool_replay import records

MANIFEST = Path(__file__).with_name("bfcl-stateful-sources.json")
MODELS = ("gpt-4.1-mini-2025-04-14-FC", "Qwen_Qwen3-8B-FC")
CLASSES = {
    "GorillaFileSystem": "gorilla_file_system", "MathAPI": "math_api",
    "MessageAPI": "message_api", "TwitterAPI": "posting_api",
    "TicketAPI": "ticket_api", "TradingBot": "trading_bot",
    "TravelAPI": "travel_booking", "VehicleControlAPI": "vehicle_control",
}
PACKAGE = "bfcl_eval.eval_checker.multi_turn_eval.func_source_code"
LIMIT = 16 * 1024 * 1024


def verified_sources(directory, download=False):
    sources = json.loads(MANIFEST.read_text(encoding="utf-8"))
    result = {}
    for name, spec in sources.items():
        path = directory / name
        if not path.exists() and download:
            with urlopen(spec["url"], timeout=90) as response:
                raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT or sha256(raw).hexdigest() != spec["sha256"]:
                raise ValueError(f"Unverified download: {name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        raw = path.read_bytes()
        if len(raw) > LIMIT or sha256(raw).hexdigest() != spec["sha256"]:
            raise ValueError(f"Checksum mismatch: {name}")
        result[name] = raw
    return result


def load_factories(data, temporary):
    # The import namespace is isolated from installed packages and the input
    # directory. Only the verified Python bytes enter this temporary package.
    if any(name == "bfcl_eval" or name.startswith("bfcl_eval.") for name in sys.modules):
        raise ValueError("Run in a fresh Python process without installed BFCL imports")
    root = Path(temporary)
    module = root
    for part in PACKAGE.split("."):
        module = module / part
        module.mkdir()
        (module / "__init__.py").touch()
    for name, raw in data.items():
        if name.startswith("simulator/"):
            (module / Path(name).name).write_bytes(raw)
    sys.path.insert(0, str(root))
    try:
        return {name: getattr(importlib.import_module(f"{PACKAGE}.{filename}"), name)
                for name, filename in CLASSES.items()}
    finally:
        sys.path.pop(0)


def indexed(data, name, ids=None):
    rows = records(data[name].decode("utf-8"))
    result = {r["id"]: r for r in rows}
    if len(result) != len(rows) or (ids is not None and result.keys() != ids):
        raise ValueError(f"Duplicate or missing IDs: {name}")
    return result


def run(data, classes):
    import mpmath
    if mpmath.__version__ != "1.3.0":
        raise ValueError("Simulator replay requires mpmath==1.3.0")
    prompts = indexed(data, "prompts.json")
    ids = set(prompts)
    if len(ids) != 200:
        raise ValueError("Expected 200 multi_turn_base cases")
    labels = indexed(data, "labels.json", ids)
    model_results, detailed = {}, {}
    for model in MODELS:
        predictions = indexed(data, model + "-result.json", ids)
        score_rows = records(data[model + "-score.json"].decode("utf-8"))
        archived = archived_outcomes(score_rows, ids)
        archive_failures = {r["id"]: r for r in score_rows[1:]}
        for key, row in archive_failures.items():
            if row["prompt"] != prompts[key] or row["possible_answer"] != labels[key]["ground_truth"]:
                raise ValueError("Archived score uses different references")
            raw = row.get("model_result_raw", row.get("model_result"))
            if raw != predictions[key]["result"]:
                raise ValueError("Archived score uses different predictions")
            if row.get("model_name") != model:
                raise ValueError("Archived score uses a different model")
        verdicts = {}
        for key in sorted(ids):
            verdict = replay(prompts[key], labels[key]["ground_truth"], predictions[key]["result"], classes)
            verdicts[key] = dict(verdict, archived_passed=archived[key],
                                 archived_error=archive_failures.get(key, {}).get("error", {}).get("error_type"))
        detailed[model] = verdicts
        correct = sum(v["passed"] for v in verdicts.values())
        disagreement_ids = [key for key,v in verdicts.items() if v["passed"] != v["archived_passed"]]
        model_results[model] = dict(total=len(ids), scored=len(verdicts), passed=correct,
                                    accuracy=correct/len(ids), archived_passed=sum(archived.values()),
                                    archived_accuracy=sum(archived.values())/len(ids),
                                    agreement=(len(ids)-len(disagreement_ids))/len(ids),
                                    disagreement_ids=disagreement_ids,
                                    reasons=dict(Counter(v["reason"] for v in verdicts.values())))
    first, second = (detailed[m] for m in MODELS)
    improvements = sorted(key for key in ids if not first[key]["passed"] and second[key]["passed"])
    regressions = sorted(key for key in ids if first[key]["passed"] and not second[key]["passed"])
    summary = dict(benchmark="BFCL v4 multi_turn_base", archive_date="2025-12-16",
                   method="Independent direct-dispatch replay using checksum-verified BFCL simulators",
                   models=model_results, paired=dict(improved=improvements, regressed=regressions,
                                                     unchanged=len(ids)-len(improvements)-len(regressions)),
                   release_gate=dict(decision="block" if regressions else "pass",
                                     policy="No conversation-level regressions"))
    return summary, detailed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    data = verified_sources(args.directory, args.download)
    with TemporaryDirectory(prefix="bfcl-verified-") as temporary:
        classes = load_factories(data, temporary)
        summary, detailed = run(data, classes)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, content in (("summary.json", summary), ("per-case.json", detailed)):
        (args.output / name).write_text(json.dumps(content, indent=2, sort_keys=True, allow_nan=False)+"\n",
                                        encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
