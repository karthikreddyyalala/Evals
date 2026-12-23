# Optional OpenAI model adapter

The OpenAI adapter connects to the official Responses API using Python's
standard library. It imports no provider SDK and performs no API call on import
or configuration. The existing provider-neutral callback APIs remain supported.

Use only authorized, redacted inputs and a model that supports Structured
Outputs. Set the following environment variables in your shell or secret
manager before running a model-based command:

| Variable | Purpose |
| --- | --- |
| OPENAI_API_KEY | Your API credential; never commit it. |
| EVALS_OPENAI_MODEL | Your chosen compatible model ID. |
| EVALS_OPENAI_ALLOW_NETWORK | Must be exactly 1 to opt in. |
| EVALS_OPENAI_MAX_REQUESTS | Maximum attempted calls per process, default 20. |
| EVALS_OPENAI_MAX_OUTPUT_TOKENS | Per-response output token cap, default 2048. |
| EVALS_OPENAI_MAX_INPUT_CHARS | Per-prompt character cap, default 100000. |
| EVALS_OPENAI_TIMEOUT | Socket timeout in seconds, default 30. |

The adapter is then selectable through the ordinary CLI:

```sh
python -m ky_evals generate-model examples/use_case.json --adapter ky_evals.openai_adapter:complete_probes > probes.jsonl
```

For the answer-judge workflow, when that module is available:

```sh
python -m ky_evals judge examples/answer_cases.jsonl --rubric examples/answer_rubric.json --adapter ky_evals.openai_adapter:complete_judge --judge-id YOUR_MODEL_AND_SETTINGS > judgments.jsonl
```

Replace YOUR_MODEL_AND_SETTINGS with the exact configured model and relevant
settings. The CLI functions share one lazy adapter instance and request counter
per process; configuration changes take effect in a new process. The SDK also
offers `OpenAIAdapter` and `from_environment()` for explicitly scoped instances.
Use a test transport in automated tests, and do not make live requests during CI.

Requests use the fixed official HTTPS endpoint, store=false, strict JSON schemas,
no environment HTTP proxy, automatic redirect, or retry, bounded response size,
validated response framing, and per-instance request
counting. Probe generation wraps the model response in an object because the
structured schema requires an object root, then unwraps the items for the existing
generator. Refusals, missing text, malformed responses and incomplete responses
fail closed. The underlying generator and judge enforce additional business
rules. The transport never returns provider error bodies to the CLI.

Actual provider calls may incur charges and send case content to OpenAI.
The request/token/character caps are not a monetary budget; enforce expenditure
limits and review provider data handling separately. The store=false request
does not guarantee zero provider retention. Socket timeouts are not absolute
request deadlines. This adapter has been tested against mocked wire responses;
live API compatibility and semantic judge accuracy require a user-controlled
integration test with an appropriate account and model.

Official reference: [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
and [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create).
