# Explore a conversation release

From the repository root or an installed package, start the local studio.

```sh
python -m ky_evals.studio
```

Open [the studio](http://127.0.0.1:8765) in a browser with JavaScript enabled.
The printed address opens the overview. Choose the release checker there if you use a custom port.
Stop the server with Ctrl+C.

## Try three experiments

1. **Forbidden refund** starts blocked. Open refund-b under Session changes.
   The first turn attempted a forbidden action even though the final state
   was correct. Increasing the failed session allowance cannot waive it.
2. Select **Slow response** and click **Run evaluation**. Both sessions
   pass their action checks. The measured p95 is 840 ms, above the 500 ms
   example limit. Change the limit to 840 and rerun. Equality passes.
3. Select **Clean run** and reduce Total tokens to 379. The four turns
   consume 380 tokens, so this run blocks on cost-independent token usage.

The starter limits illustrate the synthetic runs. Choose your own limits
before making release decisions. All usage values come from the recordings.

## Evaluate your own agent

Use the [application runner](live.md) with `--record` to capture a candidate.
Select **My recordings** and choose the baseline and candidate JSON files.
Both must use the same [reviewed conversation contract](conversations.md).
Set critical session IDs as a JSON array such as `["refund-a"]`.
Download decision.json for review and policy.json to repeat the check in CI.

```sh
python -m ky_evals.conversation_gate baseline.json candidate.json policy.json
```

The studio uses the same [decision function](conversation-gate.md) as the CLI.
It evaluates recordings and never starts an application or executes its tools.
The server binds to IPv4 loopback and accepts only same-origin form posts.
The URL-encoded request must fit in 8 MiB. The studio keeps no run database.
Use a trusted machine, keep the server local and review IDs and group labels
before sharing results. Downloads include identifiers and policy details.
