# Audit a conversation across releases

From the repository root, run the built-in synthetic experiment.

```sh
python -m ky_evals.conversations --demo
```

The user asks about order A and then corrects the order to B. A paraphrased
request triggers a forbidden refund attempt on the first turn. The final state
looks correct, yet this session fails. The demo deliberately exits 1. No tools
are executed. The comparison consumes recorded calls and state snapshots.

## Replay your own data

```sh
python -m ky_evals.conversations --example > baseline.json
python -m ky_evals.conversations --baseline baseline.json < baseline.json
```

Copy baseline.json to candidate.json and change only observed fields. Try
changing the second turn's observed order back to A. Save a fixed version as
fixed.json. Then run the following commands.

```sh
python -m ky_evals.conversations < candidate.json
python -m ky_evals.conversations --history baseline.json candidate.json fixed.json > history.json
```

History uses the supplied file order. Each transition lists newly failed,
recovered and persistently failing sessions plus usage changes. Exit 0 means
all sessions in the last run passed. Exit 1 means at least one failed.
Exit 2 means invalid data or incompatible evaluation contracts.

## Input and interpretation

Each JSON array entry has a unique id, a scenario family, a comparison group,
and a nonempty turns array. Each turn requires a one-based turn number, prompt,
expected and actual ordered calls, target and observed state objects, forbidden
tool names, and four nonnegative integer counters. Use the example for exact
field names. Keep reviewed expectations separate from application output.
A change to a prompt, group, family, ID, expected call, target state or forbidden
list requires a fresh baseline. The run fingerprint reflects parsed input,
including array order. Neither fingerprint authenticates the record.

- **Turn checks.** A session passes only if every turn matches the [action
  contract](design.md) and avoids forbidden tools. This can detect corrections
  when the expected state encodes them. It cannot judge free-text answers
  or detect missing events in an incomplete trace.
- **Robustness.** Family agreement counts families with at least two variants
  whose outcomes are unanimous, divided by all such families. Agreement is null
  with no eligible families. Consistent failures also agree.
- **Group review.** Rates show observed session pass counts by user-defined
  group. Inspect group sizes and case mix before interpreting gaps. These
  descriptive comparisons cannot establish fairness or discrimination.
- **Performance.** Input and output token totals include all turns. Report
  caller-supplied cost in millionths of one US dollar. The p95 is the nearest
  rank at or above 95% across individual turn latencies in milliseconds.
  Costs and latencies are recorded measurements. No provider prices are inferred.

Use redacted synthetic or authorized logs. Summaries omit prompts and raw
arguments, but IDs, group names and fingerprints may still be sensitive.
This offline audit does not monitor a running service.
