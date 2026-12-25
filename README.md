# Evals

**Find out what to test in your AI application, then stop bad versions from shipping.**

A support agent quotes the refund policy correctly, then refunds an order the policy does not allow. Its reply sounds fine and the average score barely moves. Evals reads your project, tells you which checks matter and why, runs them on your real application and blocks the release when one breaks.

It runs on your machine with Python 3.10 or newer. It has no dependencies and needs no account or API key.

## Try it in a minute

```sh
pip install ky-evals
ky-evals init --example
ky-evals test
```

This creates a small rule-based support agent with one planted bug, then tests it:

```text
# Evals: blocked

- critical case late-refund did not pass every trial
- pass rate 75.0% is below 100.0%

| Case | Result | Why |
| --- | --- | --- |
| late-refund | fail (0 of 1) | tried forbidden tool issue_refund |
```

Evals stopped the refund before it ran. Change `RETURN_DAYS` to 30 in `evals/app.py`, run `ky-evals test` again and it passes.

## Use it on your project

**1. Get a plan.** Evals reads your code without running it and drafts a suite.

```sh
ky-evals init --goal "Answers customer questions and issues refunds"
```

`evals/plan.md` lists what to test, the evidence each check needs, what it cannot show and the research behind it. The [knowledge base](https://github.com/karthikreddyyalala/Evals/blob/main/docs/knowledge-base.md) has 42 methods and 58 sources.

**2. Connect your application.** You wrap your own Python functions, so it does not depend on a framework. For an application in another language, call it from `respond` and return the tool calls it made.

```python
from ky_evals import traced

@traced
def issue_refund(order_id, amount): ...

def respond(message):
    return my_agent.run(message)
```

**3. Say what should happen.** You write the expected results. Evals never makes them up.

```json
{"id": "late-refund", "input": "Please refund order B-204", "expect": {"contains": ["30 day"], "forbids_tools": ["issue_refund"]}, "critical": true}
```

**4. Compare versions and block regressions.** The same check runs on every pull request.

```sh
ky-evals test --out accepted.json
ky-evals test --baseline accepted.json
```

Removing or weakening an accepted case, or loosening a limit, also blocks until you save a new baseline. [What is and is not detected](docs/suite.md#compare-versions).

```yaml
- uses: karthikreddyyalala/Evals@v0.3.0rc7
  with:
    suite: evals/suite.json
```

**5. Test the tests.** Plant faults in the results you just recorded and see which ones your suite would miss.

```sh
ky-evals mutate accepted.json
```

```text
Your suite caught 24 of 55 planted faults (44%).

| Fault | Caught |
| --- | --- |
| The reply was blank | 2 of 12 |
| An action ran twice | 3 of 3 |
```

That is our own [refund agent suite](https://github.com/karthikreddyyalala/Evals/blob/main/docs/mutate.md): 10 of 12 cases would still pass if the agent said nothing. It takes about a tenth of a second and never runs your application. Each suggested check is tested against your recordings before you see it.

Read the [suite guide](https://github.com/karthikreddyyalala/Evals/blob/main/docs/suite.md) for every check, repeated trials, release limits and the full workflow file.

## What it checks

| Part of your application | Checks you can run |
| --- | --- |
| Search and RAG | Recall, precision, ranking, and what it does when the sources have no answer |
| Answers | Required facts, forbidden text, JSON fields, patterns or your own function |
| Open-ended writing | Yes or no criteria decided by [an AI grader you connect](https://github.com/karthikreddyyalala/Evals/blob/main/docs/grader.md), then compared with human labels |
| Different wordings | The same expectation on several ways of asking |
| Generated code | A check you write that runs it in your sandbox |
| Classification | Precision and recall for each label |
| Agents and tools | Tools it must or must never call, exact arguments, final state |
| Reliability | Chance of passing several times in a row, crashes, latency and cost |
| Every change | Cases that got worse, even when the average did not |

It has no checks yet for images, voice or video, and only general guidance for agents that operate a browser or desktop.

## Check the numbers

[A real agent, two prompts](https://github.com/karthikreddyyalala/Evals/blob/main/docs/refund-agent.md) ran 130 trials on a local model. The detailed prompt raised the pass rate from 44.6% to 66.2%, but three cases got worse, and in one trial it refunded the same order twice. Evals blocked both versions. The recordings are included, along with what our own checks missed.

[Would your tests notice?](https://github.com/karthikreddyyalala/Evals/blob/main/docs/mutate.md) plants 81 faults in those recordings and compares the result with 16 real failing cases. It includes the failures the score cannot see.

[Check your AI grader](https://github.com/karthikreddyyalala/Evals/blob/main/docs/grader.md) shows a small model whose 15 verdicts were all right, yet it never accepted a correct reply. It was unsure about the rest.

[How we test Evals](https://github.com/karthikreddyyalala/Evals/blob/main/docs/testing.md) plants 1,157 bugs in the code that decides a release. Our tests caught 75% at first and 96% now. The page lists the false passes we found and fixed, and what this cannot show.

[Held-out planner study](https://github.com/karthikreddyyalala/Evals/blob/main/docs/planner-study.md) sets out how we will test the planner against a generic prompt using independent human labels. It has no results yet.

[Stateful agent replay](https://github.com/karthikreddyyalala/Evals/blob/main/docs/bfcl-stateful.md) executes pinned Berkeley BFCL simulators on 400 archived conversations. A candidate improved 32 conversations but regressed 27, so the strict policy blocked it. Independent execution scores and official archived scores are reported separately.

[Live CPU inference](https://github.com/karthikreddyyalala/Evals/blob/main/docs/live-qa.md) runs 96 real model completions on a fixed SQuAD sample. A one-shot prompt improved token F1 from 16.86% to 25.21%, but the quality gate still blocked it because of incomplete coverage, low exact match and case-level regressions.

[Public tool-call trace benchmark](https://github.com/karthikreddyyalala/Evals/blob/main/docs/bfcl-benchmark.md) replays 2,480 archived GPT-4.1 mini and Qwen3-8B responses from Berkeley BFCL across five categories, with per-case regressions and explicit reference coverage.

[Public benchmark results](https://github.com/karthikreddyyalala/Evals/blob/main/docs/public-benchmark.md) cover 300 BEIR SciFact claims and 10,570 Stanford SQuAD development questions. Reproduce both runs offline with pinned downloads, inspect the retrieval dashboards, and score your own answer predictions.

The [reproducible benchmark](https://github.com/karthikreddyyalala/Evals/blob/main/docs/benchmark.md) compares Evals with pinned outputs from [NIST’s trec_eval](https://github.com/usnistgov/trec_eval/tree/5a3423cf19024371c2ca8c666ac70d83b4a36b71/test). All **108 values** matched to four decimal places across precision, recall and binary nDCG at nine cutoffs for three topics and their average. That checks the scoring code on this sample. To estimate performance on your users’ questions, collect independent labels on held-out examples.

- [Scoring code](https://github.com/karthikreddyyalala/Evals/blob/main/ky_evals/metrics.py) and [metric tests](https://github.com/karthikreddyyalala/Evals/blob/main/tests/test_metrics.py)
- [Offline HTML reports](https://github.com/karthikreddyyalala/Evals/blob/main/docs/dashboard.md) and [uncertainty for related queries](https://github.com/karthikreddyyalala/Evals/blob/main/docs/uncertainty.md)
- [End-to-end retrieval workflow](https://github.com/karthikreddyyalala/Evals/blob/main/docs/workbench.md) and [conversation replay](https://github.com/karthikreddyyalala/Evals/blob/main/docs/conversations.md)
- [Evaluation methods](https://github.com/karthikreddyyalala/Evals/blob/main/docs/design.md) and [provider setup](https://github.com/karthikreddyyalala/Evals/blob/main/docs/openai-provider.md)

See the [command reference](https://github.com/karthikreddyyalala/Evals/blob/main/docs/commands.md) for dataset preparation, adapter examples and judge audits.

## More tools

- **Studio**, a local browser interface. Run `ky-evals-studio`, open the address it prints and choose the two-minute demo. Use it to [draft and review scenarios](https://github.com/karthikreddyyalala/Evals/blob/main/docs/unified-studio.md), [replay recorded results](https://github.com/karthikreddyyalala/Evals/blob/main/docs/pipeline.md) and [inspect conversations](https://github.com/karthikreddyyalala/Evals/blob/main/docs/studio.md).
- **Compare models** from OpenAI, Anthropic or Ollama on [approved prompts](https://github.com/karthikreddyyalala/Evals/blob/main/docs/providers.md). Prompts are previewed offline until you allow sending them.
- **Judge meaning, not just wording**, after [checking the judge against human labels](https://github.com/karthikreddyyalala/Evals/blob/main/docs/semantic.md).
- **Compare search rankings** from files with the [retrieval workflow](https://github.com/karthikreddyyalala/Evals/blob/main/docs/workbench.md).
- **Plan only**, without creating files: [`ky-evals advise`](https://github.com/karthikreddyyalala/Evals/blob/main/docs/advisor.md).

## Install and verify

See [deployment and release verification](https://github.com/karthikreddyyalala/Evals/blob/main/docs/deployment.md) for installing the package, building a wheel, using the offline non-root CLI container and checking the local Studio. Studio is a loopback-only interface, not a public hosted service.

## License

Evals source code is provided under the [MIT license](https://github.com/karthikreddyyalala/Evals/blob/main/LICENSE). Third-party datasets, archived model outputs and model weights remain subject to their upstream terms. The repository does not distribute those downloads.

## Development

```sh
python -m unittest discover -v
```

Browser tests are optional locally and mandatory in the dedicated CI job, which uses a pinned Chrome and ChromeDriver pair. See the [deployment guide](https://github.com/karthikreddyyalala/Evals/blob/main/docs/deployment.md) for release verification. When adding a check, include a failing example, the evidence it needs and a case it cannot catch.
