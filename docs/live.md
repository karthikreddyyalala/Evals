# Evaluate a running application

The runner calls your Python application once per prompt, captures its actions
and state, and compares them with a reviewed baseline. Start with this local
example. It uses simulated token and cost counters and makes no external calls.

Save the following as policy.json in an empty working directory after installing
the package, or work from the repository root.

```json
{
  "schema_version": 1,
  "critical_ids": ["refund-a"],
  "max_failed_sessions": 0,
  "max_tokens": 380,
  "max_cost_microusd": 600,
  "max_p95_ms": 1000
}
```

```sh
python -m ky_evals.conversations --example > baseline.json
python -m ky_evals.live baseline.json policy.json --app ky_evals.live:example_session --max-turns 4 --record candidate.json > decision.json
python -m ky_evals.timeline baseline.json candidate.json > timeline.html
```

Open timeline.html to inspect both runs. The synthetic app should pass. Lower
max_tokens to 279 and rerun the second command without --record. The same app
uses 280 tokens and now exits 1. See the [gate rules](conversation-gate.md).

## Connect your own agent

Create an importable module such as support.py. Supply a zero-argument factory
that starts a fresh test session and returns a synchronous function. Adapt this
example to your application's response format.

```python
def start():
    from my_service import new_test_session
    session = new_test_session()

    def respond(prompt):
        result = session.send(prompt)
        return {
            "actual": result.tool_calls,
            "observed": result.state_snapshot,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "cost_microusd": result.cost_microusd,
        }

    return respond
```

Use --app support:start with a [baseline](conversations.md) for your own task.
Each call receives only the current prompt. Keep conversation history in the
session. Return ordered calls with tool and args fields, a JSON state object
and nonnegative integer counters for this turn alone. The runner times the
callback in milliseconds rounded up, excluding session creation. Check the
recorded state against your application's source of truth.

## Operating limits

- Use trusted Python code and isolated test accounts with simulated tools.
  An adapter can execute code, send data and incur charges. The gate evaluates
  effects after execution. It cannot prevent or undo them.
- Set provider timeouts, spending limits and retry behavior in your adapter.
  The turn cap rejects oversized suites before importing the adapter. It does
  not count internal model calls. The runner never retries. Invalid responses
  stop execution. Exit 2 signals invalid input or a runner error.
- Standard Python output streams are muted during CLI adapter execution.
  This does not isolate subprocesses, other logs or network activity.
- By default only the decision goes to stdout. It contains IDs and usage.
  Optional --record writes prompts, expectations, arguments and observed state
  to a new file. Use a private directory. Existing recordings are never replaced.
