# EvalForge | Architecture and learning plan

**Planning draft 0.1 · 18 December 2026 · Karthik Reddy Yalala**

**Product promise** — Describe what your AI application must do, show what evidence it records, and get a runnable evaluation plan that explains each result and identifies what it cannot measure.

EvalForge is a working title. [An existing package](https://pypi.org/project/evalforge/) occupies the Python distribution name. Check the final project, package, import and command names before publishing. This document specifies planned work. It contains no measured product results.

## 01 / The first user journey

A developer changes the ranking algorithm in a document search assistant. The new answers sound better. Did the right sources actually move into the first three results?

1. Describe the requirement in plain English. “For policy questions, return the relevant policy documents in the first three results.”
2. Supply two recorded runs and an independently reviewed list of relevant document IDs for each question. The offline tutorial will include a small fictional corpus and labels, so anyone can try it without an account, GPU or API key.
3. Confirm the unit of evaluation, document versus chunk, the cutoff, the source of labels and which failures matter. The planner proposes checks and lists unsupported claims. A human reviews the plan before running it.
4. Inspect each baseline and candidate result side by side. Drill down to missing IDs, changed ranks, evidence coverage and the exact metric definition.
5. Export the reviewed plan, machine-readable results and a readable report. Replay the same suite locally or in continuous integration.

**First release boundary** — Document retrieval with binary relevance. A successful retrieval score cannot establish factual correctness, answer usefulness or safety. A question without answerable evidence needs a separate abstention test. A second application, Crucible, will test whether the design generalizes to interview decisions.

## 02 / Architecture decisions

Use a modular Python package in one process. A command-line interface and a Python SDK call the same library. Keep network access out of the scoring path. A file-based run bundle makes the first version portable and easy to inspect. Add a database or workers only when shared runs, concurrency or measured workloads justify them.

| Component | Responsibility | Failure behavior |
|---|---|---|
| Input adapters | Convert versioned JSON Lines records into typed cases. Validate IDs, ranks, cutoff and corpus revision. | Reject invalid records with a field path. Never repair data silently. |
| Requirements planner | Map a supported use case and declared evidence to checks. Begin with a guided template. Later allow an optional model to populate that template from prose. | Ask for missing information. An unknown metric cannot execute. |
| Metric registry | Define metric ID, version, source, formula, assumptions, examples, limits and executable function. | Only reviewed definitions run by default. Never execute generated code. |
| Suite compiler | Bind the approved requirements to a versioned run plan. Check required evidence and label scope. | Mark unsupported criteria explicitly. Never silently substitute a proxy. |
| Runner | Score each case with pure functions. Keep target responses separate from reviewer labels. | Distinguish missing evidence, undefined scores, invalid inputs and internal errors. |
| Comparison and policy | Pair runs by case and corpus revision. Apply user-approved release rules after scoring. | No automatic pass with missing required evidence. No threshold means report only. |
| Report and provenance | Write per-case results, aggregate denominators, excluded cases, plan digest, dataset digest and software version. | Flag mismatches. Show IDs by default and keep sensitive content out of logs. |

**Two separate paths.** The planning path chooses what to measure. The scoring path consumes a frozen plan. A model may help draft a plan later. Changing the planning model must never change a previously frozen deterministic score.

**Proposed layout** — src/core for records and validation, src/metrics for reviewed functions, src/planning for requirements, src/runner for execution, src/reporting for output, tests for examples and invariants, examples for synthetic fixtures, docs for sources and decision records. Final import name pending.

## 03 / First lesson and acceptance fixture

A metric turns observations into a number. A release rule turns that number into a decision. A product owner may care more about a missed cancellation policy than a missed amenities page. The same formula still applies.

For a positive integer K, let R be the complete set of relevant document IDs for this question and T the first K unique ranked documents in the submitted list. Require unique inputs. Reject duplicates before slicing. For this product, missing result slots count as misses in precision. This convention must be visible in the report.

- Precision@K = size of the intersection of T and R divided by K.
- Recall@K = size of the intersection of T and R divided by the size of R.
- If relevance labels are absent or incomplete, neither exact score is available under this contract. A reviewed empty R gives undefined recall. Report it separately. Do not mix unanswerable cases into the answerable-case comparison.

The base definitions come from [Introduction to Information Retrieval, chapter 8](https://nlp.stanford.edu/IR-book/pdf/irbookonlinereading.pdf#page=192). The input rules and short-list treatment are our explicit design decisions.

### Hand calculation

A fictional policy question needs two documents, A and C. K is 3.

| Run | Ranked IDs | Hits | Precision@3 | Recall@3 | Missing |
|---|---|---|---|---|---|
| Baseline | A, B, D | A | 1/3 | 1/2 | C |
| Candidate | C, A, D | C, A | 2/3 | 2/2 | None |

At K = 1 both runs have one hit. This illustrates why the cutoff belongs in the requirement. The example demonstrates arithmetic only. It cannot establish an overall improvement.

### Test contract before implementation

| Input or change | Expected behavior |
|---|---|
| Empty retrieval with complete nonempty labels | Both scores are zero |
| One result A, K = 3, R = {A, C} | Precision 1/3, recall 1/2 |
| Duplicate result A, A, C or nonpositive K | Invalid input |
| Missing relevance list | Insufficient evidence with missing field identified |
| Reviewed empty relevance set | Recall undefined, separate unanswerable case |
| Same IDs reordered inside the cutoff | Precision and recall unchanged |
| Append results beyond K | Both scores unchanged |
| Increase K on fixed valid ranking | Recall cannot decrease |
| Different corpus revisions or missing paired cases | Block release comparison and list differences |
| One required result missing from 100 cases | Surface 99/100 coverage. Never claim a full pass. |

**Exercise for Karthik** — If R = {A, C, F} and results are B, C, F, A, compute both metrics at K = 2 and K = 4. Explain why returning more results can help recall without necessarily helping precision. Then write a test for missing labels. See the answer at the end.

## 04 / The actual research question

Can assisted evaluation planning detect more known defects than a generic prompt while reducing the time an expert spends designing a suite?

- Compare a human-authored suite, a generic prompt, the reviewed registry planner and the planner with human revision. Give each the same requirements, data access and time budget.
- Separate development examples, calibration examples and a locked test set by scenario family. Prevent paraphrases or different versions of the same case from crossing splits.
- Have reviewers independently label representative cases before inspecting the system verdict. Document disagreements, adjudication rules and changes to the rubric. Freeze the rubric before the final run.
- Include real reviewed failures where permission allows. Seed controlled defects such as dropping a required document or swapping two ranks at the cutoff. Report seeded and observed failures separately.
- Measure missed failures, false alarms on correct behavior, requirement coverage, reviewer time, cost and the fraction of cases the evaluator cannot score. Define a failure as the positive class.
- Compare systems on the same cases. Report raw counts, paired differences and uncertainty. For enough independent scenario families, bootstrap the paired differences by family. With a tiny sample, show case counts and avoid broad claims. Select sample size from a pilot and desired precision.
- In later judge-based tasks, test order changes, added irrelevant verbosity, repeated calls and agreement with independent reviewers. Record model, prompt and rubric versions. A judge under calibration runs in observation mode before it can influence releases.
- Publish negative results and known limits. A passing suite means the observed cases met the agreed requirements. It cannot guarantee future behavior.

## 05 / Build and learning sequence

Advance when the exit check works. Timing depends on access to labels and reviewers.

| Milestone | Learn and implement | Exit check |
|---|---|---|
| 1. Score one query | Sets, rankings, denominators, typed records and tests | Reproduce the fixture and edge cases by hand and in Python |
| 2. Run two versions | File formats, validation, pairing, aggregation and reproducibility | Offline command explains a planted regression and incomplete coverage |
| 3. Generate a plan | Translate requirements to evidence, select metrics, review and freeze the plan | A retrieval request produces runnable checks. An answer-quality request asks for new evidence |
| 4. Publish an alpha | Packaging, documentation, CI, licensing and accessible reports | A new user installs in a clean environment and runs the offline demo without credentials |
| 5. Extend to Crucible | Error analysis, classification, human agreement and judge calibration | Compare FOLLOW_UP decisions with held-out human labels and disclose false positives and negatives |
| 6. Validate the product | Experimental design, uncertainty and reproducibility | Publish a reproducible comparison against manual and generic-prompt baselines |
| 7. Evaluate deployment needs | Privacy, access control, cost, reliability and monitoring | Document load tests and data controls before considering a hosted deployment |

**Teaching format for every change** — Explain the user problem, derive the concept with a tiny example, discuss alternatives, implement the smallest function, inspect each new dependency, test a failure, then answer an interview question. Keep a decision log with evidence, rejected alternatives and conditions for reconsideration.

## 06 / Public release and enterprise boundaries

Proposed license for original code is Apache-2.0, subject to checking dependency and dataset terms. Keep employer material and real interview transcripts out of examples. Ship synthetic cases, an accessible text report, a quickstart, API examples, contributor guide, changelog, security reporting instructions and a reproducible test command. Check Linux, macOS and Windows installations in CI. Publish source and a Python package under an available name after release review.

Keep raw traces local by default. Make any external judge opt-in with a payload preview, redaction and spending limit. Treat model-generated plans as untrusted data. For hosted use, design tenant isolation, permissions, retention and deletion policies, audit logs, backups and recovery tests before accepting customer data. None of these controls is currently implemented or certified.

## 07 / Evidence and reading order

1. [Stanford IR textbook, chapter 8](https://nlp.stanford.edu/IR-book/pdf/irbookonlinereading.pdf#page=192) — derive the first metrics.
2. [Evals for AI Engineers](https://ai-evals.com/) — follow the authors’ error-analysis and monitoring syllabus.
3. [Who Validates the Validators?](https://arxiv.org/abs/2404.12272) — study EvalGen and how viewing outputs can change criteria. Record every rubric revision.
4. [Judging LLM-as-a-Judge](https://arxiv.org/abs/2306.05685) — design bias probes before using automated judges.
5. [Ask DoorDash evaluation engineering](https://careersatdoordash.com/blog/building-ask-doordash-part-three-evaluation/) — distinguish evaluator faults from application failures.
6. [Airbnb production classifier benchmark](https://airbnb.tech/ai-ml/frontier-quality-at-1-of-the-cost-a-production-benchmark-of-llm-classifiers/) — study the impact of false positives on business decisions.
7. [OpenAI evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices) — plan continuous testing and feedback.

**Exercise answer** — At K = 2, C is the only hit, so precision is 1/2 and recall 1/3. At K = 4, all three relevant documents appear, so precision is 3/4 and recall 1. Adding an irrelevant fifth result would reduce precision to 3/5 while leaving recall at 1.
