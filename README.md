# Evals

A support assistant finds the right return policy. It tells the customer they have **14 days** to return an order. The policy says **30 days**.

Which part broke? Evals lets you check what an application retrieved, what it said, and what it actually did. You can replay recorded outputs in a local browser or run the same checks from Python.

## Get an evaluation plan for your project

Point Evals at an AI project. It reads the code without running it, then writes a checklist of what to test before production, with a source for every method. No API key is needed and nothing leaves your machine.

```sh
pip install git+https://github.com/karthikreddyyalala/Evals
ky-evals-advise path/to/project --goal "Answers customer questions and issues refunds" > evaluation-plan.md
```

The plan cites the lines that led to each suggestion, asks about what it could not tell and marks which checks Evals can run for you. Read [how the advisor works](docs/advisor.md) or browse the [knowledge base](docs/knowledge-base.md).

## Try the refund example

From the repository root, run this with Python 3.10 or newer. The demo uses fictional data and the Python standard library. You don’t need an API key.

```sh
python -m ky_evals.studio
```

1. Open the [Studio overview](http://127.0.0.1:8765/dashboard) and choose the [two-minute demo](http://127.0.0.1:8765/try).
2. Select **Run checks**. Two of three checks pass. The search found the policy and the assistant left the refund untouched.
3. Follow the failed answer link. In **Observed**, replace `14 days` with `30 days` and run the checks again. All three pass.

You just changed a recording. To check a fix in your application, [capture a fresh run](docs/live.md) and keep the expected answer the same. Stop Studio with Ctrl+C.

## Test your own application

| What you want to know | Where to start |
| --- | --- |
| Which cases should I test? | [Draft scenarios](docs/scenarios.md), then [review them in Studio](docs/unified-studio.md). Choose which prompts belong in the suite and record the evidence for each decision. |
| Did the application take the right action? | [Replay a reviewed suite](docs/pipeline.md) to check tool arguments, call order and final state. |
| Which model handles these prompts best? | [Compare up to three models](docs/providers.md) on exact matches, latency and reported token counts. Open the saved comparison in Studio to see where they disagree. |
| Is a paraphrase acceptable? | [Review meaning and calibrate the judge](docs/semantic.md) against independent human labels. The judge’s verdict leaves the exact check unchanged. |
| Can I ship this change? | [Inspect a conversation in Studio](docs/studio.md) and define [release limits](docs/conversation-gate.md) for the failures, latency and costs you can tolerate. |

The provider CLI previews prompts offline by default. Sending prompts to OpenAI or Anthropic requires `--send`, `EVALS_ALLOW_REMOTE=1` and credentials. Check what a local Ollama server forwards before using private inputs. Only load adapters you trust. They run Python code and can contact external services.

## A regression the average hides

Run the included retrieval comparison from the repository root.

```sh
python -m ky_evals run examples/suite.json examples/cases.jsonl examples/base.jsonl examples/new.jsonl
```

| Query | Baseline recall@3 | Candidate recall@3 | Change |
| --- | ---: | ---: | --- |
| Policy | 1/2 | 2/2 | Found document C |
| Refund | 2/2 | 1/2 | Lost document F |
| Unreviewed | — | — | No labels |
| **Mean** | **75%** | **75%** | **No change** |

Look at `regressions.recall` in the output. The improvement on one query cancels out the loss on the other. Only two of the three queries have labels, so coverage is 2/3.

For your own data, keep one JSON object per line. Match the case ID and corpus revision across all three files.

| File | Example record |
| --- | --- |
| [Labels](examples/cases.jsonl) | `{"case_id":"policy","corpus":"demo-v1","relevant":["A","C"]}` |
| [Baseline](examples/base.jsonl) | `{"case_id":"policy","corpus":"demo-v1","ranked":["A","B","D"]}` |
| [Candidate](examples/new.jsonl) | `{"case_id":"policy","corpus":"demo-v1","ranked":["C","A","D"]}` |

Use `null` for unknown or partial relevance labels and `[]` when a reviewer found no relevant documents. Both stay out of the mean. A normal `run` exits successfully even when a score drops. Add `--strict` to exit 1 on any per-case regression or incomplete coverage, or define a [custom release policy](docs/release-gate.md).

## Check the numbers

[Held-out planner study](docs/planner-study.md) sets out how we will test the planner against a generic prompt using independent human labels. It has no results yet.

[Stateful agent replay](docs/bfcl-stateful.md) executes pinned Berkeley BFCL simulators on 400 archived conversations. A candidate improved 32 conversations but regressed 27, so the strict policy blocked it. Independent execution scores and official archived scores are reported separately.

[Live CPU inference](docs/live-qa.md) runs 96 real model completions on a fixed SQuAD sample. A one-shot prompt improved token F1 from 16.86% to 25.21%, but the quality gate still blocked it because of incomplete coverage, low exact match and case-level regressions.

[Public tool-call trace benchmark](docs/bfcl-benchmark.md) replays 2,480 archived GPT-4.1 mini and Qwen3-8B responses from Berkeley BFCL across five categories, with per-case regressions and explicit reference coverage.

[Public benchmark results](docs/public-benchmark.md) cover 300 BEIR SciFact claims and 10,570 Stanford SQuAD development questions. Reproduce both runs offline with pinned downloads, inspect the retrieval dashboards, and score your own answer predictions.

The [reproducible benchmark](docs/benchmark.md) compares Evals with pinned outputs from [NIST’s trec_eval](https://github.com/usnistgov/trec_eval/tree/5a3423cf19024371c2ca8c666ac70d83b4a36b71/test). All **108 values** matched to four decimal places across precision, recall and binary nDCG at nine cutoffs for three topics and their average. That checks the scoring code on this sample. To estimate performance on your users’ questions, collect independent labels on held-out examples.

- [Scoring code](ky_evals/metrics.py) and [metric tests](tests/test_metrics.py)
- [Offline HTML reports](docs/dashboard.md) and [uncertainty for related queries](docs/uncertainty.md)
- [End-to-end retrieval workflow](docs/workbench.md) and [conversation replay](docs/conversations.md)
- [Evaluation methods](docs/design.md) and [provider setup](docs/openai-provider.md)

See the [command reference](docs/commands.md) for dataset preparation, adapter examples and judge audits.

## Install and verify

See [deployment and release verification](docs/deployment.md) for installing the package, building a wheel, using the offline non-root CLI container and checking the local Studio. Studio is a loopback-only interface, not a public hosted service.

## License

Evals source code is provided under the [MIT license](LICENSE). Third-party datasets, archived model outputs and model weights remain subject to their upstream terms. The repository does not distribute those downloads.

## Development

```sh
python -m unittest discover -v
```

Browser tests are optional locally and mandatory in the dedicated CI job, which uses a pinned Chrome and ChromeDriver pair. See the [deployment guide](docs/deployment.md) for release verification. When adding a check, include a failing example, the evidence it needs and a case it cannot catch.
