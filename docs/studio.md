# Explore a conversation release

From the repository root or an installed package, start the local studio.

```sh
python -m ky_evals.studio
```

Open the printed address in a browser with JavaScript enabled. **Home** shows
what Studio does and a sample result. Choose **Release** in the menu to check a
version. Stop the server with Ctrl+C.

## Read the result

Each conversation is a line of numbered turns that leads to a gate. An open gate
means the release passed. A striped barrier means it is blocked. The turn that
caused the problem is marked, and the line after it is dashed. The reasons are
listed below in plain words. Problems that belong to the whole run, such as
total cost, have no guilty turn, so none is marked.

## Try three experiments

Choosing a sample checks it straight away.

1. **Forbidden refund** starts blocked. In refund-b, the first turn attempted
   a forbidden action even though the final state was correct. Raising
   **Conversations allowed to fail** cannot waive it.
2. Select **Slow reply**. Both conversations pass their action checks. The
   measured p95 is 840 ms, above the 500 ms example limit. Change **Slowest
   reply time** to 840 and choose **Check again**. Equality passes.
3. Select **Clean run**, reduce **Total tokens** to 379 and choose **Check
   again**. The four turns use 380 tokens, so this run is blocked.

The starter limits illustrate the synthetic runs. Choose your own limits
before making release decisions. All usage values come from the recordings.

## Evaluate your own agent

Use the [application runner](live.md) with `--record` to capture a candidate.
Select **My recordings** and choose the baseline and candidate JSON files.
Both must use the same [reviewed conversation contract](conversations.md).
Under **Must-pass conversations**, enter IDs separated by commas, such as
`refund-a, refund-b`. Your recordings show IDs, turn numbers and rules only,
never the text of a prompt or tool call.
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
