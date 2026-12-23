# Public dataset validation

The support-policy demo checks deliberately planted mistakes. This run instead
uses published human-authored questions and evidence labels. No model API, API
key, or external package is necessary.

## Data and provenance

- [BEIR SciFact](https://github.com/beir-cellar/beir/wiki/Datasets-available)
  contains 5,183 abstracts and 300 labeled retrieval claims in its test split.
  These are the original SciFact development claims (the original hidden test
  labels are unavailable). The BEIR 339 claim–document associations are
  exactly the union of cited documents and annotated evidence from the
  [original SciFact release](https://github.com/allenai/scifact). The benchmark
  verifies all 300 claim texts and 339 associations against that release.
  Retrieval relevance does not imply that a document proves a claim.
  Unjudged abstracts get no credit under the benchmark convention.
- [Stanford SQuAD v1.1](https://rajpurkar.github.io/SQuAD-explorer/) development
  data contains 10,570 questions over 48 articles, with answer spans annotated
  by crowdworkers and additional references. Every answer offset is checked
  against the original context. This is development, not hidden test data.

The archive and JSON SHA-256 digests are recorded in the
[measured summary](../examples/public-benchmark-summary.json). A changed
download fails closed. SciFact claims/annotations use CC BY 4.0, and abstracts
are from S2ORC under ODC-By 1.0; see [dataset terms](https://github.com/allenai/scifact/blob/master/LICENSE.md).
BEIR's [dataset card](https://huggingface.co/datasets/BeIR/scifact) lists CC BY-SA 4.0.
SQuAD data is published under CC BY-SA 4.0. Dataset content remains outside this
repository; reports containing excerpts and predictions may carry dataset
attribution and redistribution obligations.

## Reproduce

From the repository root, download the original archives explicitly.

```sh
mkdir -p runs/public-data
curl -fL https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip -o runs/public-data/scifact.zip
curl -fL https://scifact.s3-us-west-2.amazonaws.com/release/latest/data.tar.gz -o runs/public-data/scifact.tar.gz
curl -fL https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v1.1.json -o runs/public-data/squad.json
python -m examples.public_benchmark runs/public-data runs/public-results
```

The runner verifies original bytes before parsing anything. It reads archive
members directly without unpacking paths. Run the Python command offline after
downloading. All outputs are deterministic; `summary.json` is the compact
measurement record, `retrieval.json` retains paired rankings and gate decisions,
`answers.json` contains predictions and per-question scores, and the two HTML
dashboards allow local inspection of retrieval changes. These outputs are
intended for local inspection.

## Measured retrieval results

The baseline counts distinct shared tokens. BM25 uses k1=1.2, b=0.75, indexed
document-length normalization, and positive inverse document frequency.
Both rank the same corpus (title + abstract); tied scores use ascending
document ID. No relevance labels are used by either retriever.

| At cutoff 10 | Word overlap | BM25 | BM25 with outage |
| --- | ---: | ---: | ---: |
| Precision | 0.0650 | 0.0873 | 0.0783 |
| Recall | 0.5969 | 0.7909 | 0.7109 |
| Reciprocal rank | 0.4569 | 0.6276 | 0.5708 |
| Binary nDCG | 0.4830 | 0.6617 | 0.5993 |

All 300 claims have published relevance labels. BM25 gains 19.40 percentage
points of recall, but recall falls for five claims. The deliberately strict
zero-regression release policy blocks it. A separate control removes all
retrieval results for every tenth claim by sorted ID (30 claims), regardless
of labels. Recall falls for 24 of those claims and the gate blocks the
outage. Empty rankings are measured misses, not excluded cases.

These are measurements of lightweight reference retrieval methods, not claims
of state-of-the-art performance. Claims sharing documents may be dependent;
these are descriptive averages over the fixed dataset.

## Measured answer results

The SQuAD-style scorer lowercases, removes ASCII punctuation and English
articles, collapses whitespace, and evaluates exact match and multiset token
F1 against all reference spans, taking each metric's maximum independently.
Every question stays in the denominator; omitted predictions score zero and
reduce coverage. Both actual predictors return whole sentences from the
provided context: first sentence, or the sentence with the greatest distinct
word overlap with the question (ties favor earlier sentences).

| Run | Coverage | Normalized EM | Token F1 |
| --- | ---: | ---: | ---: |
| First sentence | 100% | 0.0284% | 9.7546% |
| Lexical sentence | 100% | 0.2176% | 18.5711% |
| Reference-copy control | 100% | 100% | 100% |
| Missing-prediction control | 0% | 0% | 0% |

Sentence selection is a weak extractive baseline, not a language model.
The reference-copy control is an oracle used solely to check upper-bound
behavior and never reported as actual model performance. These scores do not
establish semantic correctness, safety, or factuality outside the references.
The original SQuAD v1.1 scoring script published in [Hugging Face Evaluate](https://github.com/huggingface/evaluate/blob/main/metrics/squad/compute_score.py)
independently agreed with all eight aggregate metric values across these four
runs (absolute tolerance 1e-12 on fractional scores). To reproduce the
optional comparison, download the script and explicitly opt in to executing
it. The runner checks its SHA-256 digest before use.

```sh
curl -fL https://raw.githubusercontent.com/huggingface/evaluate/main/metrics/squad/compute_score.py -o runs/public-data/reference.py
python -m examples.public_benchmark runs/public-data runs/public-results --reference-scorer runs/public-data/reference.py
```

Use any model's saved JSON mapping from question IDs to answer strings:

```sh
python -m ky_evals.qa runs/public-data/squad.json predictions.json > runs/qa-report.json
```

Unknown IDs or invalid spans fail validation. Incomplete coverage exits with
status 1 and retains scores. Complete coverage exits with status 0 regardless
of accuracy; apply a release threshold separately.

## Limits and follow-up

This validates the offline retrieval pipeline on one published scientific
retrieval split and the answer metric and prediction pipeline on one published
reading-comprehension split. Real LLM output comparisons, semantic judge
calibration on independent human judgments, agent action traces, load testing,
and deployment validation are separate follow-up tasks.
