# Plan an evaluation from an English description

Run these commands from the repository root using Python 3.10 or later.
They work offline and never invoke a tool in the trace.

```sh
python -m ky_evals.design plan "A support agent retrieves policies, answers questions and processes refunds."
python -m ky_evals.design methods
```

The first command matches three tasks and proposes eight checks. Each check
includes its matched phrase, evidence requirements, missing inputs, method
limitations, implementation and a reference. Review all matches and omissions.
The rules recognize a limited English vocabulary. Negation, conditionals,
multiple intents and ambiguous language may lead to mistakes. The output is
always a draft. Reviewers supply domain policy, labels and allowed actions.

## Run the retrieval portion

```sh
python -m ky_evals.design plan "Search support policies" --evidence ranked_ids --evidence complete_labels --evidence "matching corpus" > draft.json
python -c "import json; print(json.dumps(json.load(open('draft.json'))['retrieval_plan']))" > suite.json
python -m ky_evals.workbench run demo-result --plan suite.json
```

Inspect the plan before replay. The declarations produce a candidate suite.
The runner validates actual case IDs and corpus revisions. The demo intentionally
blocks the refund regression with exit 1. Replace all sample inputs for real
applications using the [workbench guide](workbench.md).

## Review atomic claims

Save this JSON as claims.json and run `python -m ky_evals.design claims < claims.json`.

```json
{"sources":["policy"],"rows":[
  {"id":"refund-window","verdict":"supported","sources":["policy"]},
  {"id":"fee","verdict":"unsupported","sources":[]},
  {"id":"exception","verdict":"unknown","sources":[]}
]}
```

One of two reviewed claims is supported. Review coverage is two of three.
With no reviewed claims, support is null. The evaluator validates citation IDs
and summarizes supplied judgments. It cannot read passages, verify truth,
extract claims or detect omitted claims. The review workflow draws on
[FActScore](https://aclanthology.org/2023.emnlp-main.741/). Its treatment of
unknowns is a project choice. [RAGAs](https://aclanthology.org/2024.eacl-demo.16/)
provides background for separating retrieval and generation. The repository
defines its own answer rubrics.

## Replay a recorded action

Save this JSON as trace.json and run `python -m ky_evals.design actions < trace.json`.

```json
{"expected":[],"actual":[{"tool":"refund","args":{"order":"A"}}],
 "target":{"refunded":false},"observed":{"refunded":false}}
```

Even though the final state matches, the unexpected attempted refund fails at
index zero. A pass requires both exact ordered calls and matching final state.
Object key order is ignored. Array order and JSON scalar types matter, including
integer versus decimal representations. Empty expected calls can represent a
refusal. Use complete, redacted traces. Missing events cannot be detected from
a truncated record. [τ-bench](https://arxiv.org/abs/2406.12045) motivates
checking end state. Exact trace matching is a stricter local convention and can
reject valid alternative paths.

Only action mismatch exits 1 here. Invalid CLI inputs exit 2. Successful analysis
exits 0. Claim and action results remain separate from the retrieval release gate.
