# Release gates

An evaluation estimates retrieval quality. A release policy states the team's
tolerance for regressions. Keep these separate: a flat average can hide a large
failure for an important customer query.

Run the example gate in a local shell or a CI step:

```sh
python -m ky_evals.gate examples/release-policy.json examples/suite.json examples/cases.jsonl examples/base.jsonl examples/new.jsonl > gate.json
```

The deliberately flawed candidate exits 1. To see a passing control, use the
baseline file for both rankings. A valid blocked or passing decision is emitted
as JSON. Exit 0 is pass, 1 is blocked by policy, 2 is invalid or unreadable input.
A CI job should fail on any nonzero exit code and retain gate.json for review.

## Policy schema version 1

| Field | Meaning |
|---|---|
| min_coverage | Minimum proportion of all cases scored on both sides |
| min_scored_cases | Minimum count of scored pairs (at least one) |
| critical_cases | Exact case IDs: each must be present, scored, and never regress on any selected metric |
| metrics | Exactly the registered metrics selected by the frozen plan |
| min_candidate_mean | Absolute quality floor for the candidate's mean |
| max_mean_drop | Maximum allowed baseline mean minus candidate mean |
| max_case_drop | Maximum permitted drop on any scored pair |
| max_regressed_cases | Maximum number of regressed pairs for that metric |

Score thresholds are in [0, 1]; counts are nonnegative integers. All constraints
must pass. Score comparisons use a 1e-12 absolute tolerance to ignore floating
point noise; coverage and counts are compared directly. Cases are equally
weighted. Mean delta is the mean of paired candidate-minus-baseline differences.
Excluded cases never contribute to a quality score; coverage and minimum count
still apply. Missing or excluded critical cases block.

The example thresholds are illustrative, not recommended universal tolerances.
Establish them using domain risk, reviewed examples and a frozen test set before
evaluating a candidate. Set min_coverage to 1 for complete scored coverage;
intentionally unanswerable cases need a separate suite.

## Why this is useful

In the toy report, refund recall drops from 1 to 0.5 while policy recall improves
from 0.5 to 1. Mean delta is zero, but refund is critical, so the gate blocks.
The result includes each violated rule, observed value, threshold and relevant
case ID. It also includes the scorer version, full policy and SHA-256 of all
five source files. The command replays raw inputs; it does not trust aggregate
metrics in a saved report. The SDK function evaluate_gate accepts trusted replay
scores and recomputes aggregates from rows, not from original rankings.

This is a deterministic rule for the observed dataset, not statistical proof,
judge calibration, authenticated provenance or a guarantee of safety. Protect
labels and policy with code review; the caller can change them. No external
dependencies, secrets, or network access are required.
