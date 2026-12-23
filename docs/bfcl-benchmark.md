# Public tool-call trace benchmark

Evals checks recorded model outputs on five non-live categories from the
[Berkeley Function-Calling Leaderboard v4](https://github.com/ShishirPatil/gorilla/tree/6ea57973c7a6097fd7c5915698c54c17c5b1b6c8/berkeley-function-call-leaderboard).
The [BFCL public result archive](https://github.com/HuanzhiMao/BFCL-Result/tree/cadd76a8dc62984e7bf15ecaf358f070bae745cc/2025-12-16)
contains the December 16, 2025 model responses and failure logs. This benchmark
replays those actual recorded outputs; it does not call the models again or
execute any of the named functions.

## Reproduce

From the repository root:

```sh
python -m examples.bfcl_benchmark runs/bfcl-data runs/bfcl-results --download
```

The first run explicitly downloads 29 files from the pinned source revisions.
Each original byte sequence is verified against the SHA-256 digest recorded in
[the manifest](../examples/bfcl-sources.json). Subsequent runs can omit
`--download` and work offline. The runner verifies case IDs, published
counts, and archived failure evidence; every archived failure's original
prompt, recorded output, and (where present) answer alternatives match the
benchmark inputs. Dataset contents and recorded model outputs are kept out of
the Git repository. Check the upstream licenses and attribution requirements
before redistribution.

The report directory contains `summary.json` (metrics and paired changes),
`cases.json` (per-case strict results and published verdicts), and
`report.html` (local visual report).

## Scoring contract

- The strict checker accepts native lists of named function calls and
  JSON inside provider tool-call markers. Unknown tools, invalid JSON,
  unexpected parameters, multiple calls when only one is expected, and
  missing required parameters fail.
- JSON types and string values must match, with alternatives from the supplied
  answer file. Boolean values do not match integers. Arrays are ordered.
  Nested dictionary fields may specify alternatives. An optional argument may
  be omitted only when its labels allow the empty-string omission marker.
- Parallel calls are matched as an unordered multiset with a one-to-one
  bipartite matching. Duplicate or missing calls cannot satisfy distinct
  targets.
- Irrelevance checks whether the archive records a tool emission. Nonempty
  plain assistant text or an explicit empty call list counts as no call.
  Malformed tool markers, empty text, missing traces, and emitted calls fail.
  This does not score the factuality or helpfulness of the assistant text.
- Conflicting reference and schema keys are reported as invalid references.
  The three excluded cases are `parallel_multiple_12`,
  `parallel_multiple_26`, and `parallel_multiple_75`. They are excluded from
  strict accuracy, remain in the published accuracy, and block the example
  strict release gate. Missing predictions for valid references count as
  incorrect, with prediction coverage reported separately.

The strict evaluator deliberately uses narrower string, number, and schema
matching than the official BFCL AST checker. The published-score column is
reconstructed from the upstream summary and failure-only logs. It is not a
new execution of the official AST checker. Agreement rates measure where the
two judgment methods coincide.

For example, if an expected call is `math.call(n=1)`, an observed call with
`n=true` fails type checking even though Python compares `True == 1`.
With two possible calls accepting alternatives {1, 2} and {1}, observed
arguments 1 and 2 can both be matched without reusing a call.

## Measured results

1,240 cases per model, 2,480 recorded responses. The strict denominator is
1,237 per model. Both archives have complete prediction coverage. The
following are historical results on the selected categories, not overall
leaderboard scores.

| Category | Cases | GPT-4.1 mini strict | Qwen3-8B strict | GPT-4.1 mini published | Qwen3-8B published |
| --- | ---: | ---: | ---: | ---: | ---: |
| Simple Python | 400 | 86.75% | 93.75% | 91.00% | 95.50% |
| Multiple | 200 | 84.00% | 94.00% | 89.00% | 96.50% |
| Parallel | 200 | 87.50% | 89.50% | 91.00% | 92.00% |
| Parallel multiple | 200 (197 scored) | 67.01% | 78.17% | 82.00% | 89.00% |
| Irrelevance | 240 | 82.50% | 81.67% | 82.50% | 81.67% |
| All selected | 1,240 (1,237 scored) | 82.46% | 88.28% | 87.58% | 91.37% |

Across the 1,237 strictly scored cases, GPT-4.1 mini agrees with 1,171 archived
verdicts and Qwen3-8B agrees with 1,197. Across the paired strict results, Qwen
improves 113 cases, regresses 41, and leaves 1,083 unchanged; three cases have
invalid references. The strict example gate blocks the candidate despite the
higher aggregate. See [the exact measured summary](../examples/bfcl-benchmark-summary.json)
for the case IDs, failure reasons, token counts, and recorded latencies.
Archived timings reflect different providers and serving configurations and
are not a controlled latency comparison.

These data and scores are suitable for reproducible offline replay and
diagnostic comparison. Multi-turn agents, actual tool execution, downstream
state verification on a realistic environment, live inference, and
production deployment still require separate evaluation.
