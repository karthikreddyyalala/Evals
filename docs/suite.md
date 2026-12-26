# Test your application

A suite is a folder in your project with your cases, a short adapter and the limits for a release.

```sh
ky-evals init --goal "Answers customer questions and issues refunds"
ky-evals test
```

`init` reads your project without running it and creates `evals/`. It never overwrites a folder. To see a finished suite first, run `ky-evals init --example`.

| File | What you do |
| --- | --- |
| `plan.md` | Read what to test and why. Answer the questions under **Confirm first**. |
| `app.py` | Call your application from `respond` and return its reply. |
| `cases.jsonl` | Replace each draft, record what you expect, then delete its `todo`. |
| `suite.json` | Set the trials and release limits. |

Every draft starts without an expected answer. Evals will not guess one, and a suite with drafts left in it does not pass.

## Connect your application

```python
from ky_evals import traced

@traced
def issue_refund(order_id, amount):
    ...

def respond(message):
    return my_agent.run(message)
```

`@traced` records each attempt and its arguments, including attempts that fail. It works on normal and async functions and changes nothing outside a run. Put it closest to the function, below your framework's own decorator. When a case forbids a tool, Evals stops the call before the function body runs. If no tool with that name is marked, the case fails, because Evals could not have seen the call.

`respond` receives the case's `input`, which can be text or any JSON value such as a list of turns. Return text, or an object with `output` and any of these:

| Field | Use |
| --- | --- |
| `sources` | Retrieved document IDs, best first, each listed once. If you retrieve several chunks of one document, keep the first. |
| `state` | What the application changed, for example the refunds it issued |
| `cost_usd` | What this case cost |
| `calls` | Tool calls as `{"tool": ..., "args": ...}`, if you record them yourself |

Evals runs your code and your tools for real. Use fake or sandboxed tools, and reset their state at the start of `respond`.

## Write cases

One JSON object per line:

```json
{"id": "late-refund", "input": "Please refund order B-204", "expect": {"contains": ["30 day"], "forbids_tools": ["issue_refund"]}, "critical": true}
```

| Check in `expect` | Passes when |
| --- | --- |
| `equals` | The reply matches, ignoring letter case, spacing and invisible characters. Other JSON values must match exactly, except that 40 and 40.0 are the same number. |
| `contains`, `excludes` | Every phrase appears, or none does. Structured replies are searched field by field. `excludes` also decodes JSON inside other text. |
| `matches` | A regular expression is found |
| `fields` | The reply is a JSON object with these values |
| `label` | The reply is this label. The report adds precision and recall for each label. |
| `sources` | Every listed document is in the first `k` sources |
| `calls` | The tool calls match exactly, in order |
| `requires_tools`, `forbids_tools` | Each tool was tried at least once, or never. `"*"` forbids all traced tools. |
| `state` | The final state matches exactly |
| `judge` | An AI grader you connect says yes to every criterion. [Check the grader](grader.md) against people before you rely on it. |
| `custom` | Your `file.py:function` returns `True`. Return a sentence to explain a failure. |

All checks in a case must pass. Agents often reach the right result by different routes, so prefer `state` over `calls` unless the order matters.

**Test other wordings.** Add `variants` to run the same expectation on different ways of asking:

```json
{"id": "late-refund", "input": "Please refund order B-204", "variants": ["B-204 didnt work out, money back pls", "Can you return the money for B-204?"], "expect": {"forbids_tools": ["issue_refund"]}}
```

Each wording runs as its own case, named `late-refund~1` and `late-refund~2`, in the same `group`. The report lists cases whose result changed with the wording. With one trial that can be chance, so use several. Each wording also counts toward the pass rate, so a case with many wordings weighs more. You write the wordings; Evals does not invent them.

**Test generated code.** Use `custom` to run it against your tests, or to compare a query's result with a reviewed one. Evals does not provide a sandbox, so run generated code in a container without real credentials or data.

Optional fields: `critical` blocks the release on any failure, `group` joins related cases, and `method` links a case to the [knowledge base](knowledge-base.md).

Decide what you expect from a source other than the application's own output. Otherwise the suite only confirms what it already does.

## Set release limits

```json
{"schema_version": 1, "app": "app.py:respond", "cases": "cases.jsonl", "trials": 5, "k": 5,
 "limits": {"min_pass_rate": 0.9, "min_pass_hat_k": 0.7, "max_p95_ms": 8000, "max_cost_usd": 0.5, "max_regressions": 0}}
```

By default every case must pass, no case may get worse than the baseline and no draft may remain. Unknown values block: a cost limit fails if any case did not report its cost.

`ky-evals test` exits 0 when the release passes, 1 when it is blocked and 2 when the input is invalid.

`--case` runs selected cases while you debug. Such a run always exits 1, because it is not a release decision, and it cannot be used with `--baseline`.

**Name the data your checks read.** A check or grader that reads a file, such as a list of limits or expected answers, depends on it. List those files in `suite.json`, with paths relative to the suite:

```json
{"check_files": ["limits.json"]}
```

A change to a listed file, or removing it from the list, then blocks like a change to the check's code. The list applies to every `custom` and `judge` case. A missing file is invalid input.

Project `.py` files that a check or grader imports need no list. Evals reads the `import` statements without running them, and follows them from file to file. A file that the application also imports is left out, because otherwise every change to the application would block. The run prints a note naming those files, and a note for any file your check's source names but `check_files` does not.

**Repeat trials.** AI output varies, so one success proves little. With `trials` set to 5, the report shows the pass rate and the estimated chance of passing five times in a row. For `c` passes in `n` trials, the chance of passing `k` in a row is `C(c, k) / C(n, k)`, averaged over cases. This is the pass^k measure from [τ-bench](https://arxiv.org/abs/2406.12045).

## Compare versions

```sh
ky-evals test --out accepted.json
ky-evals test --baseline accepted.json
```

The report lists each case that improved or got worse, even when the average is unchanged. With at least 10 independent groups it adds a 95% interval, treating cases that share a `group` as related.

A release is also blocked when this run is easier to pass than the accepted one. The report names the cases:

- A scored case was removed, or renamed.
- A scored case changed: its input, `expect`, or `k` if it uses `sources`.
- The code behind a `custom` or `judge` case changed: the file holding the function, a project file it imports, or a file in `check_files`. The report names the file.
- A scored case is now a draft, or is no longer `critical`.
- A release limit is looser, or there are fewer trials per case.

`max_regressions` does not excuse any of these. Added cases, tighter limits and more trials do not block.

**Approve a change on purpose.** Save a new baseline, read the difference, then replace the old file in your pull request. `--out` never overwrites.

```sh
ky-evals test --out new-baseline.json
mv new-baseline.json accepted.json
```

This only protects you if someone reviews changes to the baseline and to the workflow that names it. Whoever can edit them can approve their own change.

**What is not detected:**

- Changes to your application or adapter that fake a good result. Evals trusts the reply, `calls`, `state` and `sources` your code returns.
- Changes to data a check or grader reads that is not in `check_files`.
- Changes to files that the application also imports. Keep check code and check data apart from the application. A check written in `app.py` makes every change to that file count as a changed check.
- Imports made while running, such as `importlib.import_module`, and modules found only through `PYTHONPATH`, `sys.path` edits or an editable or `src` layout install. Only the suite's folder, its parent and the folder you run from are searched.
- Installed packages. Nothing is hashed for a module without a source file.
- A model name or setting that a grader reads from an environment variable.
- A model that changes behind the same name, for the application or the grader.
- A newer Evals that matches checks differently. Read the changelog when you upgrade.
- A baseline that was edited by hand.
- Baselines saved by 0.3.0rc5 or older do not record `critical`, so removing it is not detected until you save a new one. Their cases with `custom` or `sources` checks show as changed once, as do `judge` cases whose grader is `package.module:function` or whose baseline came from a checkout with Windows line endings.
- With a baseline saved by 0.3.0rc8 or older, `custom` and `judge` cases show as changed once if the check or grader imports project files, or if you add `check_files`. Other cases are unaffected.

With few trials a case can drop by chance. Increase `trials` before deciding a small change is real.

A saved report contains your application's full output. Keep it private if the inputs are.

## Check the suite itself

```sh
ky-evals mutate accepted.json
```

This plants faults in the saved results, such as a blank reply or a repeated refund, and lists the ones your cases would miss. See [Would your tests notice?](mutate.md)

## Run it on every pull request

```yaml
- uses: actions/checkout@v4
- uses: actions/setup-python@v5
  with: {python-version: '3.12'}
- run: pip install -r requirements.txt
- uses: karthikreddyyalala/Evals@v0.3.0rc8
  with:
    suite: evals/suite.json
    baseline: evals/accepted.json
```

The pull request's summary leaves out your application's replies. It does include failure reasons, so error messages, expected text and sentences from your custom checks can appear there. Anything your application prints goes to the job log. `baseline` is optional. Pass model keys through `env`, and do not give secrets to workflows that run code from forks.

## Limits

- It runs one case at a time in one process. Tools in another process, such as an MCP server, are not seen by `@traced`. Return `calls` yourself.
- `@traced` is for Python. To test an application in another language, call it from `respond` and return its `calls`.
- Only marked tools can be recorded or stopped.
- A tool that starts in a background thread after the reply is returned is not recorded or stopped. Wait for background work before returning.
- There is no time limit per case. If your application can hang, set a timeout in it or in the CI job.
- `excludes` finds a phrase as written. It does not find one that was translated, encoded or split up.
- Text checks miss correct paraphrases. Use `judge` or `custom` for those.
- Latency is measured on the machine running the suite, one request at a time.
- A pass means these cases met these limits. It does not certify the application.
