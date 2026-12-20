# Offline evaluation dashboard

The dashboard is a generated HTML report with local search, filters, per-case
score changes, retrieval evidence, and optional answer judgments. No web server,
account, external stylesheet, telemetry, or paid API is required.

From the repository root:

```sh
python -m ky_evals run examples/suite.json examples/cases.jsonl examples/base.jsonl examples/new.jsonl > report.json
python -m ky_evals.dashboard report.json > dashboard.html
```

Open dashboard.html in your browser. If the reproducible benchmark example is
available, use it to explore a larger dataset:

```sh
python -m examples.benchmark > benchmark.json
python -m ky_evals.dashboard benchmark.json --comparison candidate_to_regression > dashboard.html
```

The optional --judgments path accepts the JSONL output of the answer-judge
command when that module is available. The SDK is
`from ky_evals.dashboard import render_dashboard`, which returns HTML text.

## Reading the dashboard

- Scoring coverage is the proportion of cases with usable scores from both
  systems.
- A case is a regression if any selected metric dropped, even if another
  improved. An improvement has at least one increase and no decreases.
  Unchanged and excluded are distinct states.
- The paired metric chart shows means of the recorded usable scores, recomputed
  from case rows rather than trusting a supplied aggregate. They do not
  recalculate scores from original document rankings.
- Select any outcome or metric to inspect its case rows. Search case IDs and
  evidence text, sort by delta or case ID, and expand visible cases to see hit
  and missing document IDs. Press / to focus search.
- The theme toggle switches between dark and light appearances. Motion respects
  your browser's reduced-motion preference. The layout adapts to narrow screens.
- The optional answer judgment panel shows the recorded verdict, rationale and
  evidence IDs, including abstentions. It is an independent dataset and is not
  silently joined to retrieval cases. One judge and rubric are required per
  input file. The panel does not calibrate the judge or verify its citations.
- Input fingerprints are displayed as supplied, not authenticated.

All variable content is HTML-escaped. The static JavaScript filter uses text
and attribute operations, never interpolated HTML. A Content Security Policy
allows only the fixed script hash and local inline styling; the document has
no remote assets or network calls. Without JavaScript the complete report is
still readable and expandable. Keep reports local when they contain sensitive
queries, document identifiers, or judge explanations.

The dashboard is intentionally a standalone artifact rather than a hosted
service. It does not implement authentication, retention, tenant isolation,
or any production hosting controls.
