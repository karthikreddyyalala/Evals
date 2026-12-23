# Run an actual local model through an evaluation

This experiment compares two prompt strategies for the same 135-million-parameter model on a fixed 48-question sample of SQuAD v1.1. Unlike archived agent replay, these predictions were generated during the experiment by a CPU inference server. No model API credentials were used. All sample IDs were chosen before inference by sorting the SHA-256 of the question ID, without reading reference answers.

| Strategy | Coverage | Exact match | Token F1 | Median latency |
| --- | ---: | ---: | ---: | ---: |
| Lexical sentence heuristic | 48/48 | 0% | 16.08% | Not measured |
| Zero-shot | 42/48 | 0% | 16.86% | 404 ms |
| One-shot | 45/48 | 8.33% | 25.21% | 406 ms |

Both live configurations use the same pinned weights, deterministic temperature and seed, and a 48-token output limit. One-shot adds a single unrelated example about Lima; it does not show the model any target reference answers. All 96 requests returned a completion; six zero-shot and three one-shot completions reached the output limit, so those cases count as missing and receive zero. No retries, answer extraction from explanatory prose, or post-hoc filtering inflated coverage.

The one-shot configuration improved F1 on 17 cases, regressed on 11, and left 20 unchanged. It answered four more questions exactly, but the paired release gate blocked it. The example policy requires complete coverage, no per-case regression and at least 50% exact match. The floor is an illustrative use-case decision, not an industry standard. A higher mean does not by itself justify deployment.

The sampled result is a smoke benchmark, not a model leaderboard or general performance estimate. The quantized 135M model is intentionally small and its absolute QA scores are poor. Latency describes this CPU, configuration and workload only. Training overlap with the public SQuAD data is unknown.

## Reproduce locally

Download the exact SQuAD development set and verified model and runtime files from the URLs in [the benchmark runner](../examples/live_qa_benchmark.py). The runner checks each file's SHA-256 before inference. Extract the trusted llama.cpp release archive and start the server on loopback.

```sh
llama-server --model model.gguf --alias smollm2-135m-instruct-q4_k_m \
  --host 127.0.0.1 --port 18081 --ctx-size 2048 --threads 4 \
  --threads-batch 4 --parallel 1 --no-webui --gpu-layers 0
```

Run each configuration from the repository checkout. Restart the server between configurations for a fresh process.

```sh
python -m examples.live_qa_benchmark --dataset squad.json \
  --weights model.gguf --runtime-archive llama-b13597-bin-ubuntu-x64.tar.gz \
  --prompt-style zero-shot --out runs/live-results/zero-shot
python -m examples.live_qa_benchmark --dataset squad.json \
  --weights model.gguf --runtime-archive llama-b13597-bin-ubuntu-x64.tar.gz \
  --prompt-style one-shot --out runs/live-results/one-shot
python -m examples.compare_live_qa runs/live-results/zero-shot/live-qa-report.json \
  runs/live-results/one-shot/live-qa-report.json runs/live-results/paired.json
```

The inference command exits 1 on incomplete coverage; the comparison exits 1 on policy failure. Both persist results before exiting. The comparator verifies that sample IDs, reference data, provenance and per-case scores agree with the stored records before applying its gate. Each report retains model answers, finish reasons, latency, reported input/output token usage, references and scores. The [recorded summary](../examples/live-qa-summary.json) includes the paired gate result and case IDs.

The benchmark client permits only a literal loopback IP and port, disables redirects and proxies, limits response size, and checks the returned model identifier and usage. It assumes that the local server is trusted and actually loaded the verified files; the HTTP identifier alone cannot attest model identity. Do not use this as an authenticated remote-serving system.

## Primary sources

- [Stanford SQuAD](https://rajpurkar.github.io/SQuAD-explorer/) for dataset and answer scoring.
- [SmolLM2 model card](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) and [pinned GGUF conversion](https://huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF/tree/09816acd5d99df7be770d85ea30822623dab342c).
- [Pinned llama.cpp release b13597](https://github.com/ggml-org/llama.cpp/releases/tag/b13597).
