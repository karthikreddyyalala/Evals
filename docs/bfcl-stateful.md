# Stateful tool execution benchmark

A successful tool call is not necessarily a successful task. An agent might pass the right arguments to a file simulator and still leave the requested file in the wrong directory. It might read useful information in an earlier turn and rely on that information later. This benchmark checks both the evolving state and the tool responses across the full conversation.

## Evidence

The 200 BFCL v4 `multi_turn_base` conversations were replayed for each of two archived models. There are 400 conversation-level verdicts, all scored. These are executions of simulated tools, using archived model outputs, not new model API requests.

| Model | Independent replay | Published BFCL | Agreement by case |
| --- | ---: | ---: | ---: |
| GPT-4.1-mini-2025-04-14-FC | 89/200 (44.5%) | 87/200 (43.5%) | 99.0% |
| Qwen3-8B-FC | 94/200 (47.0%) | 101/200 (50.5%) | 96.5% |

Switching from the first model to the second improved 32 conversations, regressed 27, and left 141 unchanged. A strict no-regression release policy blocks this switch.

The nine disagreements are not hidden. For Qwen3-8B, six archived passes fail the local strict XML decoding rule (mixed extra text or malformed wrappers) and one archived pass fails because the model calls a tool in a reference-empty turn. Two GPT-4.1-mini archived failures pass local replay. The archive reports Twitter simulator state differences in tweet mentions; the pinned simulator defines mutable list defaults and extends those lists in-place. Local dispatch copies omitted mutable defaults to avoid contamination between independent trajectories. The archive's exact original runtime and simulator revision are not established by this evidence, so the differences cannot be attributed conclusively to that bug.

## Method

1. Require matching prompt, reference, and prediction IDs. Validate the archive's failure-only records against its score summary and the pinned prompts, reference calls and raw model predictions.
2. Create independent reference and model simulator instances from identical initial scenarios. Copy scenario data so one trajectory cannot change the other.
3. Decode model calls from native JSON objects or strict XML-tagged JSON. Parse reference calls with Python AST and literal arguments. Never evaluate model or label text as code.
4. Execute only public, permitted methods on the eight pinned simulator classes, preserving state across turns. The simulator operations are in-memory; they do not send real messages, post to social media, trade assets, access external services, or control vehicles.
5. Compare public instance attributes after each relevant turn and require every reference response at that turn to appear in the cumulative model response multiset. Stop at the first failure. Require no calls on reference-empty turns.
6. Store per-conversation diagnostics, archived verdict, failure turn, attempted calls and execution errors without retaining raw response content or simulator state. Summarize paired improvements and regressions separately from aggregate accuracy.

This is an independent conservative replay. It is deliberately not the official BFCL decoder/checker, and its scores must not be presented as official leaderboard results. It covers the base category, not long-context, missing-parameter, or composite categories. The simulation compares tool execution outcomes rather than grading the final natural-language answer. The results are not a security audit, evidence of real-world task success, or a universal comparison of these models.

## Reproduce

Use a fresh Python environment and install the optional math simulator dependency.

```sh
python -m pip install . mpmath==1.3.0
python -m examples.bfcl_stateful runs/multi-data runs/multi-results --download
```

The download flag fetches only the files listed in the committed [source manifest](../examples/bfcl-stateful-sources.json). Inputs must match recorded SHA-256 hashes before the runner imports any simulator Python. The file hashes were independently checked against Git blob hashes at the pinned repository revisions. Without the flag, the runner uses already downloaded files and requires no network access. It copies the verified simulator code into a temporary package rather than importing arbitrary code from the data directory or calling the upstream evaluator.

Two separate executions of the benchmark in the same Python environment produced byte-identical summary and per-case JSON files. This is reproducibility evidence for the pinned inputs and tested environment, not a guarantee for all Python versions or future dates. The upstream simulators include date-dependent logic.

- `summary.json` contains aggregate scores, agreement, disagreement IDs, paired outcomes and the release gate.
- `per-case.json` contains all 400 verdicts and diagnostic counts.
- The compact [recorded summary](../examples/bfcl-stateful-summary.json) is checked in. Larger raw inputs and per-case outputs belong in retained benchmark artifacts, not Git history.

## Primary sources

- [Berkeley Function Calling Leaderboard](https://gorilla.cs.berkeley.edu/leaderboard.html)
- [Pinned BFCL v4 dataset and simulator source](https://github.com/ShishirPatil/gorilla/tree/6ea57973c7a6097fd7c5915698c54c17c5b1b6c8/berkeley-function-call-leaderboard/bfcl_eval)
- [Pinned December 16, 2025 model results and aggregate scores](https://github.com/HuanzhiMao/BFCL-Result/tree/cadd76a8dc62984e7bf15ecaf358f070bae745cc/2025-12-16)
