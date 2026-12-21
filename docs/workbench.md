# From a use case to a release decision

Start in the repository root with Python 3.10 or later. The demo uses fictional
support queries and runs offline. No API key is needed.

```sh
python -m ky_evals.workbench methods recall
python -m ky_evals.workbench run demo-out --families examples/families.jsonl
```

The second command intentionally exits **1**. Inspect demo-out/gate.json for
the violated rules and open demo-out/dashboard.html to investigate refund.
Mean recall stays at 75%. One case gained a relevant document and another lost
one. The policy protects the refund case. The third case has incomplete labels,
so the uncertainty report withholds intervals.

Run a control using the same rankings on both sides.

```sh
python -m ky_evals.workbench run control-out --candidate examples/base.jsonl
```

The example control exits **0**. Exit **2** indicates invalid input or an I/O
problem. Use a new output folder under an existing parent each time. Keep
reports private when identifiers, goals or policy details are sensitive.

## How to choose a method

Run `python -m ky_evals.workbench methods` to list definitions, evidence,
limitations and source pointers. The catalog describes capabilities. Only
retrieval scores feed this release gate.

| Question | Method | Evidence |
|---|---|---|
| Did we retrieve all needed sources? | recall | Complete nonempty relevant IDs |
| How many requested slots were useful? | precision | Ranked IDs and reviewed relevance |
| How early was the first useful hit? | rr | One-based position of first relevant ID |
| Were useful documents near the top? | ndcg | Binary relevance and rank order |
| Does the answer agree with a reference? | correctness | Reviewed reference and rubric |
| Do retrieved passages support the claims? | groundedness | Passage text, IDs and rubric |
| How often does a judge miss failures? | calibration | Independent human labels |
| Does the judge repeat its verdicts? | stability | Repeated runs with a fixed judge and rubric |
| How much does the estimated change vary? | uncertainty | Independent scenario families |
| Does the change satisfy the agreed rules? | release | Explicit quality and coverage thresholds |

## Bring your own application

1. Describe topics and out-of-scope examples using examples/use_case.json.
   Use the README's generate or generate-model and collect commands to freeze
   queries and collect paired rankings from your application.
2. Have reviewers independently label relevance against the same corpus.
   Use review-template, audit and prepare. Generated queries require review.
3. Freeze a plan and set policy thresholds for the selected metrics before
   inspecting candidate results. Replace every demo input in the command below.

```sh
python -m ky_evals.workbench run my-run --plan suite.json --cases cases.jsonl --baseline baseline.jsonl --candidate candidate.jsonl --policy policy.json
```

The command reads each input once. It saves report.json, gate.json,
dashboard.html, methods.json and manifest.json. The manifest lists SHA-256
fingerprints for inputs and other outputs. Keep input files separately for
replay. Add --families for uncertainty.json. When ky_evals.diagnose is installed,
diagnostics.json groups score drops by document. A missing ID can result from
truncated rankings. Check system traces before assigning a root cause.

## Evidence and boundaries

- [Introduction to Information Retrieval, chapter 8](https://nlp.stanford.edu/IR-book/pdf/08eval.pdf)
  covers retrieval evaluation. See [the registry](../ky_evals/registry.py) for
  metric-specific references. Counting empty precision slots as misses and
  requiring complete labels are project conventions.
- [NIST on replicates in information retrieval](https://www.nist.gov/publications/using-replicates-information-retrieval-evaluation)
  provides background on comparing systems. The [family bootstrap](uncertainty.md)
  and ten-family minimum are local design choices.
- [Judging LLM-as-a-Judge](https://arxiv.org/abs/2306.05685) discusses judge
  bias. The [example rubric](../examples/answer_rubric.json) is a starting
  point for review. Answer judging is a separate observation workflow.
- [Release policy](release-gate.md) documents local thresholds. A passing
  control only validates this fixture. The sample is too small to establish
  production reliability.

The catalog contains method descriptions and provenance. Teams supply domain
facts, reviewed answers and labels. Agent tool use, latency, cost and
domain-specific compliance require additional evaluators.
