# Inspect release history

Generate a self-contained report from the repository root.

```sh
python -m ky_evals.timeline --demo > timeline.html
```

Open timeline.html locally. The newest run opens first. Click a run or focus
its summary and press Enter to expand it. In the demo, refund-b fails on turn
one even though the final order is correct. The command intentionally exits 1.

For your own [recorded conversations](conversations.md), supply at least two
files in chronological order. Keep prompts and expectations fixed across runs.

```sh
python -m ky_evals.timeline baseline.json candidate.json fixed.json > review.html
```

Each run compares against the previous file. New and persistent failures count
sessions. A single session can have multiple failed turns. The summary shows
per-turn p95 latency, combined input and output tokens and recorded USD cost.
Group counts describe only the supplied examples.

Exit codes follow the [conversation audit](conversations.md). Check the final
run before releasing. A recovery does not erase earlier failures. Use a fresh
output path because shell redirection truncates existing files, even on errors.
Review IDs and group labels before sharing. The HTML embeds these labels but
omits raw prompts, tool arguments and state snapshots.
