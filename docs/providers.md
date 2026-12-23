# Compare model answers

Use this for short outputs with a single correct spelling, such as routing labels or extracted IDs.
A paraphrase, an extra space or different case counts as a mismatch. For retrieval and tool outcomes
use the application runner. This command sends a single user prompt without tools or context.

## Offline setup

1. Run `python -m ky_evals.studio`. Open **Design scenarios**, select answers and review the cases.
   Keep at least one answer and reject any non-answer cases. Save **decisions.json**.
2. Enter independent expected answers. Choose **Export expectations** and save **expected.json**.
   Editing the review requires a new matching expectations file.
3. Open **Compare models**. Enter up to three distinct provider/model pairs. Use IDs available
   to your account or installed locally. Blank rows are ignored. Save **providers.json**.

Example for an Ollama installation with this model available

```json
{
  "schema_version": 1,
  "models": [{"provider": "ollama", "model": "llama3.2:3b"}],
  "max_requests": 12,
  "max_output_tokens": 256,
  "timeout_seconds": 60
}
```

Run the preview in the folder with all three files, using an environment with Evals installed.

```sh
python -m ky_evals.providers decisions.json expected.json providers.json
```

The preview prints the actual prompts, destinations, request count and requested output ceiling.
Keep it private. Each model gets every accepted prompt in order, once. The whole run must fit
1–30 requests. Each response can request 16–4096 output tokens. Socket timeout is 1–120 seconds.
These controls do not limit input costs, total charges or elapsed time.

## Explicit dispatch

Review prompts for sensitive information and confirm permission before sending. Keep credentials
in environment variables. Cloud calls also require `EVALS_ALLOW_REMOTE=1`.

| Provider | API contract | Credential |
| --- | --- | --- |
| openai | [Responses](https://developers.openai.com/api/reference/resources/responses/methods/create), store disabled | OPENAI_API_KEY |
| anthropic | [Messages](https://platform.claude.com/docs/en/api/messages/create), version 2023-06-01 | ANTHROPIC_API_KEY |
| ollama | [Chat](https://docs.ollama.com/api/chat), loopback port 11434, streaming disabled | None |

Verify that the Ollama server runs a local model and does not forward prompts. The client disables
proxies and redirects. Review notes, evidence IDs and reference answers stay out of the request body.
Providers can still retain prompts under their own policies.

```sh
python -m ky_evals.providers decisions.json expected.json providers.json --send > comparison.json
```

Exit 0 means preview or all passed, 1 means at least one mismatch, and 2 indicates invalid setup
or execution failure. A failed call stops the run without retries or a partial report.
Earlier requests may still incur charges. Only complete single text replies are supported.
Truncation, structured refusals and unexpected content stop the run.

The report includes per-case results and hashes for replay checks, without raw answers.
P95 is the nearest-rank 95th percentile of client round-trip times including network overhead.
A missing token count makes that total null. Tokenizers and usage reporting differ between providers.
One run is a snapshot. Repeat on representative cases before drawing conclusions.

## Inspect a saved comparison

Open **Compare models** in Studio and select **Open comparison.json**. The
local viewer checks case order, review and reference fingerprints, counts,
timings and token totals for consistency. It cannot authenticate a file's
origin. The table highlights cases where models differ on exact match.
Models that all fail a case can still produce different answers. An
unavailable token count means at least one case lacked usage data.

## One-request connectivity check

Run a fixed synthetic answer case without providing your own evaluation data.
This is a connectivity and exact-match smoke check, not a model quality benchmark.
Replace `MODEL_ID` with an available model in your account or local installation.

```sh
python -m ky_evals.provider_probe openai MODEL_ID
```

The default previews one request with a 64-token output ceiling and makes no
network calls. With the appropriate API key already set in your environment and
`EVALS_ALLOW_REMOTE=1`, explicitly dispatch one request:

```sh
python -m ky_evals.provider_probe openai MODEL_ID --send
```

Use `anthropic` or `ollama` to check another provider. You can adjust the
output cap or socket timeout. The result contains the request count, normalized
token measurement, elapsed time, exact-match result and digests. It does not
contain the API key or raw reply. A real cloud request may incur charges;
the probe does not retry or run automatically in CI.

The OpenAI Responses and Claude Messages payloads and Ollama Chat contract are
tested against a local HTTP fixture. This validates our serialization, HTTP
request, auth header selection, response parsing and scoring. It is distinct
from authenticated testing against a deployed service. The fixture uses dummy
credentials and cannot validate model availability, production quotas or billing.
