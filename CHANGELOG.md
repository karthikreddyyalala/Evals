# Changelog

## 0.3.0rc5

- Install with `pip install ky-evals`. The package was called `ky-retrieval-evals`, so run `pip uninstall ky-retrieval-evals` first if you installed an earlier version.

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
