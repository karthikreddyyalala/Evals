# Plan an evaluation for your project

This prints a plan. To create a suite you can run as well, use [`ky-evals init`](suite.md).

```sh
python -m ky_evals.advise path/to/project --goal "What it does" > evaluation-plan.md
```

Add `--json` for structured output. Use `--area` to add something the scan missed: `retrieval`, `answers`, `classification`, `actions` or `conversation`. You can leave out the folder and describe the application instead.

## How it decides

1. **Read the code.** It parses Python, JavaScript and TypeScript for known AI packages, direct model API calls and tools passed to a model. Each finding keeps its file and line. Project code is never imported or run.
2. **Read your description.** Simple English rules match what you say the application does. Negated phrases become questions.
3. **Choose methods.** Each area maps to entries in the [knowledge base](knowledge-base.md), ordered from first steps to monitoring after release.

If it finds nothing, it asks what the application does and suggests no methods.

## What it cannot tell you

- An import shows that a package is present, not how it is used. Test and example folders count too.
- It recognizes a fixed list of packages and phrases. Your own wrappers and unusual wording can be missed, so answer the questions under **Confirm first**.
- Notebooks and files over 1 MB are listed as unread. Files using syntax newer than your Python are read line by line and listed too.
- Speech and image packages are named, but there are no methods for them yet.
- Methods marked **Guidance only** describe what to measure. You need another tool or your own code to run them.
- A finished checklist is not proof that a system is safe or ready.

The rules have not been measured against expert plans. A separate held-out study will test the older description-only planner, not this scanner.

## Add a method

Edit `ky_evals/playbook.py`, then run `python -m ky_evals.advise --catalog > docs/knowledge-base.md`. Tests require a question, a definition, the evidence it needs, a blind spot and at least one source.
