# Does the planner choose the right evaluation areas?

**Status: 80 cases and all predictions are locked. No human labels have been collected, so there are no results.**

The planner reads a description of an AI application and decides whether to evaluate retrieval, answers, actions or a mix. This study compares those choices with independent human judgments on descriptions the project did not write.

It tests area selection only. The larger question in the [project plan](plan.md), whether assisted planning finds more defects or saves expert time, stays open. That needs experts building suites under a time limit.

## Protocol

These rules were committed before any held-out description was read.

**Cases.** Up to 1,000 repositories are listed for each GitHub topic `generative-ai` and `ai-assistant`, with 20 to 5,000 stars, excluding forks and archived projects. SHA-256 of the repository name sets the order, and each owner contributes one repository. The description is the first plain paragraph of 12 to 80 words in the README, copied verbatim. Repositories without one are skipped. The first 80 usable repositories form the sample.

**Areas.** Reviewers and the generic prompt receive the same three definitions, stored as `AREAS` in [the study runner](../examples/planner_study.py).

| Arm | What it does |
| --- | --- |
| Planner | Runs `ky_evals.design` on the description. A negated phrase that only raises a question counts as not selected. |
| Generic prompt | Asks a local `qwen2.5:7b` through Ollama at temperature 0 with a fixed seed. One attempt per case. An unusable reply counts as wrong. |
| Always all | Selects every area. It never misses an area, so the planner has to beat it on something else. |

**Labels.** Two people label every case independently. Neither may have written the planner, and neither may see any predictions or run the planner on the descriptions. They first decide whether the text describes an application, then answer yes or no for each area. After both sheets are complete, disagreements are settled by discussion or a third person. Agreed non-applications are excluded and listed.

**Primary measure.** The share of cases where the selected set of areas exactly matches the settled labels. The main comparison is planner minus generic prompt. Planner minus always all is secondary.

**Uncertainty.** A paired percentile bootstrap over cases, with 5,000 resamples and seed 0. We will say the planner is better only if the whole 95% interval is above zero, and worse only if it is entirely below. Anything else is inconclusive. Missed and unnecessary areas are reported per area, along with reviewer agreement and Cohen's kappa.

**Sample size.** Each paired difference is -1, 0 or 1. When two arms are about equally accurate and differ on a share *d* of cases, the interval extends roughly `1.96 × sqrt(d / n)` either side. With 60 scored cases and *d* = 0.3, that is about 14 percentage points. Smaller differences will probably be inconclusive.

**Changes.** The planner, prompt, cases and predictions are fixed once locked. Any later change needs a new sample. Results are published whichever arm wins.

## Amendment before labeling

The locked run produced 12 unusable generic replies out of 80. Ten were an empty object, `{}`, which may have meant that no area applies. Counting them as wrong could favor the planner. The registered rule remains the primary analysis. We added a `generic_prompt_lenient` arm that reads `{}` as an empty selection, built from the same saved replies, and will report both. This was decided from the reply format alone, before any labels existed.

This departs from the rule that locked predictions do not change, so it is recorded here. Adding the arm changed the predictions digest from `dabbf793fd7be3178dfc894e41ceabeb3a165370fe6002514672291d3efafb3f` to `f9d68fd13492f7c11d1c553c8bc79a226d20b073b08055da8797b0c1b44ede0c`. The replies and the three registered arms were compared and are identical. No model was run again. The first digest was never committed, so readers have to take that comparison on trust.

## Limits

- Open-source repositories with these topics do not represent private or enterprise applications.
- A README introduction may omit what an application does. Labels reflect the text, not the software.
- The generic model may have seen these READMEs in training. The planner's rules were written without them.
- The generic prompt reads the area definitions and the planner does not. That favors the prompt.
- Digests detect edits. They cannot prove that a reviewer is independent, or human.
- A small local model does not stand in for commercial models. That comparison needs credentials and a spending limit.
- Suites written or revised by human experts are not included yet.

## Label the cases

Commands run from the repository root. The lock file pins each source by commit and digest. Descriptions are downloaded because they belong to their authors.

```sh
python -m examples.planner_study fetch
python -m examples.planner_study template --reviewer "Reviewer one"
```

Give each reviewer their own CSV file and the three definitions, and nothing else. For each row, enter `yes` or `no` under `application`. If it is `yes`, fill in all three areas. If it is `no`, leave them blank. Notes are optional.

Whoever coordinates the study copies any disputed rows into a third sheet, sets `reviewer` to `consensus` and enters the settled labels. Scoring also needs the locked `predictions.json`, which stays with the coordinator until both sheets are finished.

```sh
python -m examples.planner_study score first.csv second.csv --adjudicated settled.csv
```

Scoring stops if a label is blank, a description or prediction changed, one person filled in both sheets, or a disagreement is unsettled.
