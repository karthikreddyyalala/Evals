# Offline reproducible benchmark

Run from the repository root:

```sh
python -m examples.benchmark > benchmark.json
```

This fictional support-search suite contains 12 policy documents and 24
queries, two related questions per policy. Each query has one author-assigned
relevant document. A baseline ranks documents by word overlap; a candidate
expands a hand-built synonym dictionary; a third retriever simulates an index
regression by omitting the refund document. All rankings are computed from
document text at run time. No model API or external corpus is used.

At cutoff 3 the current fixture reproduces these values:

| Retriever | Recall@3 | Reciprocal rank@3 |
|---|---:|---:|
| Baseline | 13/24 (54.17%) | 0.5417 |
| Candidate | 24/24 (100%) | 1.0000 |
| Planted regression | 22/24 (91.67%) | 0.9167 |

The candidate-to-regression comparison identifies refund-direct and
refund-paraphrase. The JSON contains corpus text, queries, labels, ranking
outputs, family assignments, per-case scores and regression IDs. Inspect
the recorded rankings before interpreting any aggregate.

The vocabulary and synonym mapping were deliberately constructed together.
Labels were assigned by the fixture author, not independently validated human
reviewers. This result demonstrates an evaluation pipeline's behavior on
controlled defects, not evidence of performance on unseen queries or of a
general-purpose search algorithm. Do not use these numbers as an external
benchmark claim. To validate real application performance, independently curate
held-out cases before tuning, collect full relevance labels, and compare on
the same frozen questions and corpus revision.

If the paired uncertainty module is installed, pass a nested comparison and
the benchmark family assignments to its SDK:

```python
from examples.benchmark import benchmark
from ky_evals.uncertainty import paired_uncertainty

result = benchmark()
summary = paired_uncertainty(
    result["comparisons"]["baseline_to_candidate"],
    result["families"],
    seed=42,
)
```

Any resulting interval describes this artificial fixture under the stated
family sampling assumptions; the curated scenarios are not a random sample.
