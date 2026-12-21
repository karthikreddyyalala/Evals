# From a use case to a reviewed test set

Run `python -m ky_evals.studio` and open the printed address. Choose **Design
scenarios** or visit [the local designer](http://127.0.0.1:8765/design).

## Try an order support assistant

1. Keep the sample description and question. Select **Generate scenarios**.
   The nine cases cover retrieval, answers and actions. For a narrower suite,
   choose individual tasks before generating.
2. Inspect the prompts and criteria. Each method links to a reference.
   The reference explains the evaluation approach. Your own policy determines
   the expected behavior.
3. For each case, choose Accept or Reject and explain why. For accepted
   cases, enter one supporting evidence ID per line. For example, accept
   the duplicate action case if the app processes refunds and you have a
   documented rule for handling retries. Reject it for a read-only FAQ bot.
4. Select **Validate decisions**. Download decisions.json to preserve the
   annotated draft and reviewed.json for the accepted and rejected groups.
   You can reproduce the latter with the same package version.

```sh
python -m ky_evals.scenarios review decisions.json > reproduced.json
```

**Configure release limits** opens the [release studio](studio.md). A reviewed
test set still needs independent expectations and application observations.
For action scenarios, define allowed calls and state, then record a baseline
and candidate with the [application runner](live.md). Use the recordings for
release checks. Do not use reviewed.json as a recording.

## Import model suggestions

The browser generates local templates only. For optional model rewrites,
follow the [scenario CLI guide](scenarios.md), preview the provider input and
save the generated JSON. Choose **Import a draft from the CLI** and open the
unreviewed file. The importer validates the draft against local definitions
and rejects preselected decisions. Importing and reviewing never call a model.

The server keeps no review database. Save downloads before leaving the page.
Downloads contain prompts, decisions and evidence IDs. Use fictional examples
or authorized data. Opening a method reference visits an external site.
