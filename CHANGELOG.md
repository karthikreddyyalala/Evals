# Changelog

## Unreleased

- Fixed a release gate bypass: with `--baseline`, a `custom` check or `judge` grader could be loosened by editing a helper it imports or a data file it reads. Imported project `.py` files are now covered, and the report names the file that differs.
- New optional `check_files` in `suite.json` covers the data files your checks read. Older versions reject a suite that has it.
- **Save a new baseline once** if a check or grader imports project files that the application does not, or if you add `check_files`. Other baselines work as before.
- Still not detected: undeclared data files, files the application also imports, imports made while running or found through `PYTHONPATH`, installed packages, model names from environment variables and hand-edited baselines.

## 0.3.0rc8

- The knowledge base adds 4 methods: whether the tests themselves are right, whether it did what it says it did, whether it could pass without doing the work, and agents that operate a browser or desktop. It adds 12 sources.
- The methods for grader checks, simulated users and cost now cover more risks. The knowledge base links to the awesome-evals list.
- The advisor now recommends `ky-evals mutate`.

## 0.3.0rc7

- Studio has a new interface. Every page shares one menu. A release result shows passed or blocked first, then why, and marks the conversation turn that caused it.
- Labels use plain words: Generate scenarios is now Draft my test cases, Accept and Reject are Keep and Skip, and Calibrate judge is Check grader. Must-pass conversations are typed as IDs separated by commas.
- Fonts and styles are included in the package, so Studio still works offline. Its content security policy no longer allows inline styles.

Decisions, commands and downloaded file formats are unchanged.

## 0.3.0rc6

- Fixed a release gate bypass: with `--baseline`, removing or weakening the case that catches a bug passed. Removed or changed cases, cases turned into drafts, dropped `critical` marks, looser limits and fewer trials now block, and the report names them. **If you mean the change, save a new baseline with `--out` and review it.**
- `--case` is for debugging: a partial run now exits 1, cannot be compared with a baseline and cannot be used as one.
- Changes to a custom check file, to `k` for `sources` checks and to a grader module are now detected.
- A baseline saved by an older version still loads. Its cases with `custom` or `sources` checks show as changed once, as do `judge` cases whose grader is `package.module:function` or whose baseline came from a checkout with Windows line endings. Save a new baseline.

## 0.3.0rc5

- Install with `pip install ky-evals`. The package was called `ky-retrieval-evals`, so run `pip uninstall ky-retrieval-evals` first if you installed an earlier version.
- Fixed false passes: `excludes` missed text that contained quotes, backslashes or line breaks in a structured reply, and text with invisible characters or separately stored accents. It also finds text in JSON inside a sentence or code fence. **Run your suite again if you use `excludes` to catch leaks.**
- Fixed a false pass where a custom check that edited its case made later trials pass.
- A cancelled request is one failed trial and no longer ends the run. A stopped tool is named even when a framework wraps the error.
- Reports are saved where you asked, even if the application changes folder.
- 40 and 40.0 now match. An AI grader may wrap its JSON in a code fence, and a reply of 0 is graded.
- Because matching changed, a case can differ from an older baseline when your application did not change. Save a new baseline after you review the difference.
- Added [how we test Evals](docs/testing.md), with bugs planted in our own code.

Commands, `import ky_evals` and report formats are unchanged.

## 0.3.0rc4

- `expect.judge` sends yes or no criteria to an AI grader you connect. Only a clear pass passes.
- `ky-evals check-judge` writes blank labels for people, then measures the grader against them.
- `variants` runs one expectation on several wordings and lists cases whose result changes.
- The knowledge base adds 7 methods and 9 sources, including rubrics, preference tests, generated code, simulated users and multi-agent handoffs. It now states what it does not cover.

Existing commands are unchanged. Reports from earlier versions still load and compare.

## 0.3.0rc3

- `ky-evals mutate` plants faults in a saved report and lists the ones your suite would miss. It suggests checks only after testing them on your recordings.
- Saved reports include an `input_digest`, so you can add a check and measure it on the same recording.

Existing commands are unchanged, and reports from 0.3.0rc2 still load.

## 0.3.0rc2

- `ky-evals init` drafts an evaluation suite from your project. `--example` creates a working one with a planted bug.
- `ky-evals test` runs reviewed cases on your real application, repeats trials, compares with a baseline and exits 1 when a release limit is broken.
- `@traced` records tool attempts in any framework and stops the tools a case forbids.
- A GitHub Action runs the same check on pull requests.
- `ky-evals advise` reads a project and explains what to test, with sources.
- A held-out study of the planner is registered and locked. It has no results yet, because it needs independent reviewers.

Existing commands and report formats are unchanged.

## 0.3.0rc1

First public release candidate. See the [release notes](https://github.com/karthikreddyyalala/Evals/releases/tag/v0.3.0rc1).
