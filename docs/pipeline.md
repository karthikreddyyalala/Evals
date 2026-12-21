# Run accepted scenarios

Start the local studio with `python -m ky_evals.studio`. Open **Design
scenarios** and choose **Try three checks with sample data**. You can also
open [the local example](http://127.0.0.1:8765/try) on the default port.

1. Run the example. Two checks pass. Select the failed answer to jump to its
   observed value. The fixture expects 30 days and the sample says 14 days.
2. Change the fictional output to 30 days and rerun. All three checks pass.
   In real evaluations keep observed outputs unchanged and fix the application.
3. Download decisions.json, expected.json, observed.json and report.json.
   Replay the same inputs from the directory containing the downloads.

```sh
python -m ky_evals.pipeline decisions.json expected.json observed.json
```

For your own data, [review your scenarios](unified-studio.md) and enter the
expected and observed values below the review summary. Use a domain source
for the expectations. Only accepted prompts run. All inputs must match the
same review. Changing even a review reason requires fresh inputs.

## What each check measures

| Task | Expected | Observed | Passing condition |
| --- | --- | --- | --- |
| Retrieval | `{"relevant":["A"],"k":2}` | `["B","A"]` | All relevant IDs found within the cutoff |
| Answers | Plain text | Plain text | Exact equality including whitespace |
| Actions | `{"calls":[],"state":{}}` | Same shape | Ordered tools, arguments and final state match |

Document IDs must be unique. The relevant set must be nonempty and fit in
the cutoff. Precision, reciprocal rank and nDCG are reported separately.
Tool entries use `{"tool":"lookup","args":{"id":"A"}}`. Exact answer checks
cannot validate semantic equivalence, citations or factual accuracy. Use
independent review for those claims. These single-prompt checks supplement
the [conversation gate](conversation-gate.md), which handles multi-turn
state, forbidden actions and resource limits.

## Automate a trusted application

To prepare files without the browser, call `templates(plan)` from
`ky_evals.pipeline` with the parsed decisions.json. Fill the expected file's
cases by ID with the domain values above. Keep the IDs and fingerprints.
An application can supply the observed values in place of a file.

```sh
python -m ky_evals.pipeline decisions.json expected.json --app my_adapter:respond --max-cases 9
```

The local Python function receives two positional arguments, task and prompt.
Return one observed value in the corresponding format. The function receives
no reference values or reviewer details. It must isolate sessions and handle
timeouts, spending and side effects. The runner validates the entire expected
set before importing the adapter and never retries automatically. Only use
trusted modules in an isolated test environment. The browser never loads code
from the form.

Exit 0 means every check passed. Exit 1 means a mismatch. Exit 2 means input
or adapter error. Reports omit raw values but contain identifiers and hashes.
Store downloaded inputs privately. The server retains no history.
