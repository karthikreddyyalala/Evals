"""Run a versioned SQuAD sample against a locally hosted chat model."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median, quantiles

from ky_evals.local_inference import LocalChat, deterministic_sample, run_qa
from ky_evals.qa import squad_cases
from examples.public_benchmark import answer_benchmark, SOURCES, load_pinned, write_json

MODEL = {
    "alias": "smollm2-135m-instruct-q4_k_m",
    "repository": "bartowski/SmolLM2-135M-Instruct-GGUF",
    "revision": "09816acd5d99df7be770d85ea30822623dab342c",
    "file": "SmolLM2-135M-Instruct-Q4_K_M.gguf",
    "url": "https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/resolve/09816acd5d99df7be770d85ea30822623dab342c/SmolLM2-135M-Instruct-Q4_K_M.gguf",
    "sha256": "2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d",
    "license": "Apache-2.0",
}
RUNTIME = {
    "release": "b13597",
    "asset": "llama-b13597-bin-ubuntu-x64.tar.gz",
    "url": "https://github.com/ggml-org/llama.cpp/releases/tag/b13597",
    "sha256": "293962eee48528f6db337469c03056ab02c59c910e8951a18ba9022d304470d5",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--endpoint", default="http://127.0.0.1:18081")
    parser.add_argument("--size", type=int, default=48)
    parser.add_argument("--prompt-style", choices=("zero-shot", "one-shot"), default="zero-shot")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--runtime-archive", type=Path, required=True)
    args = parser.parse_args()
    try:
        for path, expected in ((args.weights, MODEL["sha256"]), (args.runtime_archive, RUNTIME["sha256"])):
            # Stream the digest rather than allocating the weight file in memory.
            digest = sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            if digest.hexdigest() != expected:
                raise ValueError(f"SHA-256 mismatch for {path.name}")
        cases = deterministic_sample(squad_cases(json.loads(load_pinned(args.dataset, SOURCES["squad.json"][1]))), args.size)
        client = LocalChat(args.endpoint, MODEL["alias"], prompt_style=args.prompt_style)
        report = run_qa(cases, client)
        baseline = answer_benchmark(cases)
        # Omit the answer-oracle from comparisons against actual inference.
        report["cases"] = cases
        report["baseline"] = {name: {"predictions": baseline["predictions"][name],
                                     "evaluation": baseline["reports"][name]}
                              for name in ("first_sentence", "lexical_sentence")}
        report["provenance"] = {"model": MODEL, "runtime": RUNTIME,
                                "dataset": dict(url=SOURCES["squad.json"][0], sha256=SOURCES["squad.json"][1]),
                                "note": "Weights and runtime archive verified locally; run with the recorded server configuration."}
        timings = [r["latency_ms"] for r in report["outputs"].values() if "latency_ms" in r]
        summary = dict(model=MODEL["alias"], prompt_style=args.prompt_style, size=len(cases), coverage=report["evaluation"]["coverage"],
                       means=report["evaluation"]["means"],
                       baseline={name: row["evaluation"]["means"] for name, row in report["baseline"].items()},
                       latency_ms={"median": median(timings) if timings else None,
                                   "p95": quantiles(timings, n=100, method="inclusive")[94] if len(timings)>1 else None},
                       total_prompt_tokens=sum(r.get("prompt_tokens", 0) for r in report["outputs"].values()),
                       total_completion_tokens=sum(r.get("completion_tokens", 0) for r in report["outputs"].values()))
        args.out.mkdir(parents=True, exist_ok=True)
        write_json(args.out/"live-qa-report.json", report)
        write_json(args.out/"live-qa-summary.json", summary)
        print(json.dumps(summary, indent=2))
        return int(summary["coverage"] != 1)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
