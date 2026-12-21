# Decide whether to release an agent

Run from the repository root. Generate a synthetic [baseline](conversations.md)
and a candidate that attempts a forbidden refund.

```sh
python -m ky_evals.conversations --example > baseline.json
python -c "import json; from ky_evals.conversations import demo; print(json.dumps(demo(True)))" > candidate.json
```

Save this example as policy.json. These limits fit the four synthetic turns.
Choose your own budgets before evaluating a real candidate.

```json
{
  "schema_version": 1,
  "critical_ids": ["refund-a"],
  "max_failed_sessions": 0,
  "max_tokens": 380,
  "max_cost_microusd": 600,
  "max_p95_ms": 200
}
```

```sh
python -m ky_evals.conversation_gate baseline.json candidate.json policy.json > decision.json
```

The result blocks release. Look for refund-b on turn 1. To see a passing
decision, use baseline.json for both runs. To explore changes visually,
generate a [timeline](timeline.md) from the same files.

## Read the decision

- **Exit 0** means the supplied policy passed. **Exit 1** means at least one
  rule blocked release. **Exit 2** means invalid input or incompatible runs.
  Require exit 0 in CI. Keep the baseline and policy under independent review.
- Every forbidden tool attempt and every failed critical session blocks.
  Every newly failing combination of session ID, turn and check also blocks.
  A recovery elsewhere cannot offset it. A different wrong value on an
  already failing check can still count as the same failure.
- Setting max_failed_sessions above zero allows existing noncritical failures
  within that count. Zero requires a clean candidate. All limits are inclusive.
- Cost is the total recorded in millionths of a US dollar. Tokens combine
  input and output across all turns. Latency is the nearest-rank 95th
  percentile of individual turns. The gate trusts these recorded counters.
- The JSON contains session IDs, the policy, input fingerprints and usage
  changes. Review identifiers before sharing. The command does not deploy
  anything or verify that a recording is complete.
