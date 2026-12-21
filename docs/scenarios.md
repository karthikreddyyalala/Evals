# Draft scenarios from a use case

Give the planner a description of your application and one fictional user
request. The description selects evaluation methods. The request gives the
scenarios a concrete subject.

```sh
python -m ky_evals.scenarios draft "Search support policies, answer questions and process refunds." --example "Can I return order A?" > draft.json
```

This produces nine draft cases without a model call. Each case links a risk
to a user prompt, a review criterion and method IDs. Look up those IDs in
the methods object for evidence requirements, limitations and references.
The references explain the methods. Your own domain documents determine
which behaviors are correct.

| Task | What to investigate | What to prepare |
| --- | --- | --- |
| Retrieval | Missed evidence, irrelevant matches, poor ordering | A versioned corpus and relevance judgments |
| Answers | Incorrect claims, missing support, overconfidence | Reviewed answers and source passages |
| Actions | Unauthorized changes, wrong targets, repeat requests | Initial state, permitted calls and expected state |

The [English planner](design.md) uses limited keyword rules. Use repeated
`--task retrieval`, `--task answers` or `--task actions` options to override
detection. If automatic detection finds nothing, the command requires an
explicit task. Review the questions and remove irrelevant cases by rejection.

## Optional model-assisted prompts

```sh
python -m ky_evals.scenarios draft "Answer questions about returns" --example "Can I return order A?" --preview
```

Preview prints the provider input text without making a request. The adapter
adds model settings, schema and instructions. After checking the data and
configuring the [optional provider](openai-provider.md), replace `--preview`
with `--openai` to request rewrites in one call. This can incur charges.
Use redacted examples. The provider supplies only the prompt for each slot.
Check that its meaning still fits the criterion. No semantic verification
is implied by a valid response.

## Review before evaluation

Edit only the review field of every case in draft.json. For example, replace
null with an object like one of these, using real evidence identifiers.

```json
{"decision":"accept","reason":"The return window is defined in section 2","evidence":["returns-v3-section-2"]}
```

```json
{"decision":"reject","reason":"This app cannot change orders","evidence":[]}
```

```sh
python -m ky_evals.scenarios review draft.json > reviewed.json
```

The command checks the complete draft against the same local definitions.
Keep the package version fixed during review. It records accepted and rejected
cases separately and does not call a provider. Fingerprints help detect edits.
They do not authenticate reviewers or verify the content of cited evidence.

Acceptance means a prompt belongs in your test set. It does not establish a
correct answer or a passing result. For example, for duplicate actions, seed
a prior request and independently specify which reads are permitted and which
writes are forbidden. Use the accepted prompt and those expectations in a
[conversation fixture](conversations.md), then [run your application](live.md).

## Generate a batch locally

In Studio, choose **Design scenarios** and enter up to three distinct fictional
requests, one per line. For example, vary the order status while keeping the
same support policy. The equivalent command is

```sh
python -m ky_evals.scenarios draft "Answer return questions" --task answers --example "Can I return an unopened order?" --example "Can I return an opened order?" > draft.json
```

Two requests and one task produce six cases. Three requests and all three
tasks produce 27. Review each case independently. Accept only relevant prompts
and supply evidence IDs. The generator leaves all decisions and answers blank.
A batch uses the examples array and preserves the case IDs from individual
drafts. Single-request drafts keep the original example field.

Use up to 800 characters per request. Blank lines in Studio are ignored.
Duplicate requests after trimming are rejected. Model-assisted generation
and its preview still take one request at a time. Check provider request
limits separately before running a reviewed suite.
