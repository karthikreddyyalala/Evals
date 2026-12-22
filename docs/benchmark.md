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

## External validation against NIST trec_eval

This independent scoring check uses the [NIST example files](https://github.com/usnistgov/trec_eval/tree/5a3423cf19024371c2ca8c666ac70d83b4a36b71/test).
It evaluates a supplied ranking against binary relevance judgments. The three
topics are a small interoperability check. They cannot establish performance
on a new domain or be compared directly to the synthetic example above.

From the Evals repository root, copy the original bytes into a fresh directory
with a POSIX shell and curl. The download is explicit. Both Python commands
work offline once the files are present.

```sh
dir=$(mktemp -d)
source_url=https://raw.githubusercontent.com/usnistgov/trec_eval/5a3423cf19024371c2ca8c666ac70d83b4a36b71/test
for file in qrels.test results.test out.test.aq; do
  curl -fsSL "$source_url/$file" -o "$dir/$file" || exit 1
done
python -m examples.trec_validation "$dir"
python -m ky_evals.trec "$dir/qrels.test" "$dir/results.test" --reference "$dir/out.test.aq"
```

The first command pins all three SHA-256 digests and requires 108 matches.
The second accepts other TREC files and reports the input hashes. Omit
`--reference` for scoring alone. A reference must include four-decimal
per-topic and macro results for all nine cutoffs. Missing, duplicated or
mismatched values return exit code 2.

| Cutoff | Precision | Recall | nDCG |
| ---: | ---: | ---: | ---: |
| 5 | 0.2667 | 0.0173 | 0.2768 |
| 10 | 0.3000 | 0.0317 | 0.3016 |
| 100 | 0.2467 | 0.4980 | 0.3916 |

Measured on 3,681 judgment rows and 1,500 ranking rows across topics
301–303. All 108 comparisons agreed at the published precision. This covers
three metrics at 5, 10, 15, 20, 30, 100, 200, 500 and 1,000 for three topics
and their unweighted mean.

Use whitespace-separated qrels (topic, iteration, document, 0 or 1) and
run rows (topic, Q0, document, rank, score, run tag). Scores determine order,
with descending document ID breaking ties. Unjudged documents earn zero
gain. The denominator for precision is the cutoff even for short rankings.
The importer requires one run tag, identical topic sets, unique documents
within each topic and at least one positive judgment per topic. Graded
judgments and topics named `all` are unsupported.
