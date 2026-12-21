# Evals · Test AI applications

Turn a use case into reviewed scenarios, check application outputs and investigate release failures.

## Try Studio in two minutes

From the repository root with Python 3.10 or newer, run

```sh
python -m ky_evals.studio
```

Open the printed [Studio overview](http://127.0.0.1:8765/dashboard). Try the three-case
demo, run the checks and follow the failed case to its observed answer. Change the
answer to match the reference and rerun. The demo uses synthetic data and needs no API key.

- [Design and review scenarios](docs/unified-studio.md)
- [Compare models](docs/providers.md)
- [Check a judge against human labels](docs/semantic.md)
- [Investigate a release decision](docs/studio.md)

## Compare retrieval systems

**Two search systems can have identical averages and fail different users.** This Python tool compares ranked document IDs case by case. The example catches a refund regression even though both versions have 75% mean recall.

### Run the retrieval example

Use Python 3.10+ from this directory. No install, external service, model or API key is needed.

```sh
python -m unittest discover -v
python -m ky_evals run examples/suite.json examples/cases.jsonl examples/base.jsonl examples/new.jsonl
```

To make your own plan, run the following in a UTF-8 shell, inspect the JSON, then use the saved path as the first argument to run.

```sh
python -m ky_evals plan --goal "Find relevant support articles" --k 3 > suite.json
```

Without dimension flags the original four-metric plan is generated. The goal documents intent. Only explicit dimensions select metrics. Confirm that document retrieval is your task. All four metrics use the same cutoff. Use JSON Lines with exactly the keys below, one object per line.

| File | Example line |
|---|---|
| Reviewed labels | `{"case_id":"policy","corpus":"demo-v1","relevant":["A","C"]}` |
| Baseline | `{"case_id":"policy","corpus":"demo-v1","ranked":["A","B","D"]}` |
| Candidate | `{"case_id":"policy","corpus":"demo-v1","ranked":["C","A","D"]}` |

Include every case once in each file. The corpus revision must match across all three records per case. IDs are exact, nonblank strings. Duplicate document IDs are errors even beyond the cutoff. Convert chunk rankings to document rankings upstream if necessary. Only supply a nonempty list of relevant IDs when labels are complete. The program cannot tell if you omitted a relevant document.

- Use JSON null for missing or partial labels. An empty relevance list means reviewed and unanswerable. Both are excluded from averages and shown separately in rows.
- A run with no usable evidence returns null means. Coverage is scored pairs divided by all pairs. No quality verdict is issued. By default exit 0 means execution completed, even with regressions. Invalid input exits 2.
- Keep reports local if IDs or goals are sensitive. Input hashes identify bytes, not label quality. All files are read into memory.

## Lesson 1 · read the output

| Case | Baseline recall@3 | Candidate recall@3 | Explanation |
|---|---:|---:|---|
| policy | 1/2 | 2/2 | Found C |
| refund | 2/2 | 1/2 | Lost F |
| unreviewed | — | — | No labels |

Coverage is 2/3. Compare the two scored rows before looking at the mean. The refund case appears in regressions.recall even though the mean difference is zero.

For the first baseline row A is the single relevant hit. Precision is 1/3 because we requested three slots. Recall is 1/2 because two documents were relevant. Reciprocal rank (rr) is 1 because A was first. Binary NDCG divides the sum of 1/log2(rank+1) over hits by the same sum under an ideal ranking, placing all possible hits first. Ranks start at 1. No hits gives zero for all four measures on an answerable query. The arithmetic mean of rr is MRR at the cutoff. Means give every scored query equal weight. Delta is candidate minus baseline.

**Exercise** — Move A to third position in a copy of the baseline file. Which two scores should stay fixed? Check your prediction by rerunning. See [the scoring code](ky_evals/metrics.py), [its tests](tests/test_metrics.py) and [the project plan](docs/plan.md).

## Development

Write a small failing test, run it, implement the behavior and rerun the suite before refactoring. Keep changes to metric definitions versioned. For a new evaluator, document the formula, evidence required, reference examples, failure modes and limits. See [Stanford IR chapter 8](https://nlp.stanford.edu/IR-book/pdf/irbookonlinereading.pdf#page=192) for retrieval foundations.

This preview does not test generated answers, connect to a live application, certify deployment readiness or infer requirements from prose.

## Phase 2 · select checks from evidence

For a support assistant, ask two separate questions. Did search find the necessary articles? Did a useful article appear early? Only the first question needs recall. The second needs reciprocal rank.

```sh
python -m ky_evals plan --goal "Find support articles quickly" --k 3 --dimension coverage --dimension first_hit --evidence ranked_ids --evidence complete_labels > reviewed.json
python -m ky_evals run reviewed.json examples/cases.jsonl examples/base.jsonl examples/new.jsonl
```

| Requirement flag | Selected measure | Blind spot |
|---|---|---|
| coverage | Recall@K | Ignores ordering inside K |
| first_hit | Reciprocal rank@K | Ignores later useful results |
| precision | Precision@K | Missing slots lower the score |
| ranking | Binary nDCG@K | All relevant items have equal gain |

The generated plan includes definitions, versions, limitations and source links. Inspect it before replay. The runner regenerates the expected plan and rejects differences. This detects inconsistent definitions but does not authenticate the plan or prove human approval.

Try removing `--evidence complete_labels` or adding `--dimension faithfulness`. The planner explains each blocker. A blocked draft cannot run, even when some checks are supported. Declaring complete labels means they are available for the scored subset. Unknown cases still require explicit null labels. Report coverage measures the fraction of cases scored, distinct from the coverage requirement measuring document recall.

See [metric definitions](ky_evals/registry.py), [decision rules](ky_evals/planning.py) and [integration tests](tests/test_plan_cli.py). The guided planner uses explicit inputs. It does not infer that a policy answer is correct from a retrieval score.

## Phase 3 · prepare a dataset

Two reviewers can disagree about which sources are necessary. To preserve that uncertainty, compile the annotations before comparing runs.

```sh
python -m ky_evals prepare examples/annotations.jsonl > cases.jsonl
python -m ky_evals run examples/suite.json cases.jsonl examples/base.jsonl examples/new.jsonl --html > report.html
```

Open report.html locally. It includes case-level differences and hashes, so review IDs and the goal before sharing. Each JSONL annotation has case_id, corpus, reviewer and relevant fields. Two or more distinct reviewer IDs must agree on the complete set. A single review, disagreement or missing labels produces null. Empty sets mean the reviewers explicitly found no relevant documents. IDs are supplied by the caller and do not authenticate a reviewer.

Add `--strict` to run for an opt-in CI check. Exit 1 flags any selected score decreasing on any case or incomplete coverage, including unanswerable cases. Exit 2 means invalid input. This policy is deliberately conservative, and the demo triggers it. Use a separate answerability suite if abstention is the intended behavior.

## Phases 4–5 · audit an existing judge

```sh
python -m ky_evals calibrate examples/judgments.jsonl
```

Record one human decision and one judge decision per independent case. Both labels must be pass or fail. Failure is the positive class. Of two human-identified failures in this synthetic fixture, the judge catches one and misses case-2. Recall is 1/2. Only one of its three flags was a true failure, so precision is 1/3. The very wide 95% Wilson interval illustrates why two failures cannot establish reliable detection. The interval assumes independent trials. Cohen's kappa measures agreement adjusted for expected chance agreement. Undefined quantities are JSON null.

This is an offline audit of recorded verdicts. It neither calls a model nor trains one. Keep calibration examples separate from held-out tests and version the judge and rubric externally. The project plan describes future capabilities. All examples here are fictional.

### Inspect label readiness before scoring

```sh
python -m ky_evals audit examples/annotations.jsonl
```

The audit shows each case's review count, readiness reason and the SHA-256 of the annotation file. The fictional fixture has two ready cases and one disagreement. A reviewed empty set counts as ready for its separate unanswerable status. It is still excluded from retrieval means. Readiness checks agreement and completeness as declared by reviewers. It does not establish that their labels are factually correct. Resolve disagreements through independent review before scoring. When several blockers apply, the audit reports too few reviews first, then incomplete review, then disagreement.

## Generate candidate retrieval tests

Describe one use case, its corpus revision, topics that the application should
cover, and topics that the developer suspects are outside its scope.

```sh
python -m ky_evals generate examples/use_case.json > probes.jsonl
python -m ky_evals review-template probes.jsonl --reviewer r1 > review-r1.jsonl
python -m ky_evals review-template probes.jsonl --reviewer r2 > review-r2.jsonl
```

The example generates four candidate queries: two direct questions, one combined
question and one possible out-of-scope question. The generator is deterministic
and uses adjacent topic pairs rather than every possible combination. The goal
is stored as context; the user supplies the domain topics. This is a first
template-based generator, with no LLM calls. Review its language and coverage.

Each ID fingerprints the exact query, goal, kind and corpus revision. Regenerate
if the intended question or corpus changes. Use the query manifest to retrieve
documents and record ranked IDs under the corresponding case IDs. Two reviewers
independently inspect the corpus and fill their annotation files with complete
relevant document IDs, a reviewed empty list, or null when uncertain. Combine
the reviewed files, then use `audit` and `prepare` to produce the scoring cases.
All blank templates start with null, including out-of-scope candidates. The
generator does not know whether a topic actually has relevant documents.

The example corpus is fictional. These probes establish initial coverage of
declared topics. They do not constitute a representative production benchmark.

## Connect your model and retrieval application

The generator accepts an explicit Python callback instead of depending on a
specific model provider. Your callback receives a JSON prompt string and returns
JSON text. The model proposes queries only; it cannot supply labels or change the
scenario metadata. Each requested scenario must have exactly one unique query.
The collector runs the same frozen probes against a retrieval callback which
returns unique document IDs in ranking order.

Try the offline example from the repository root:

```sh
python -m ky_evals generate-model examples/use_case.json --adapter examples.adapters:complete > probes.jsonl
python -m ky_evals collect probes.jsonl --adapter examples.adapters:retrieve > baseline.jsonl
python -m ky_evals review-template probes.jsonl --reviewer r1 > review-r1.jsonl
```

The example completion is a deterministic stand-in, not a live LLM. The example
retriever ranks a small fictional corpus by word overlap. For your own project,
create an importable Python module with two functions:

```python
from ky_evals.generation import generate_with_model
from ky_evals.adapters import collect_rankings

# model_complete(prompt: str) -> str: call your chosen model and return JSON text.
# retrieve(query: str, corpus: str) -> list[str]: call your application,
# using the identified corpus revision, and return document IDs in ranked order.
probes = generate_with_model(use_case, model_complete)
baseline = collect_rankings(probes, retrieve)
```

Use the same probes with a second retriever to create a candidate run. Independently
review the probes and their relevance labels, then use the existing prepare,
plan and run commands. Keep the corpus revision fixed across both runs. Archive
the probes, adapter versions, model name, generation settings, and both ranking
files for reproducibility. Model output can vary even with the same prompt.

Only load adapter modules you trust: importing a Python module executes its code.
Your callbacks manage credentials, timeouts, retries, quotas, and any external
transmission of the use case or queries. No provider SDK or API key is required
by Evals itself. The collector validates all probe identities before invoking
retrieval, respects ranking order, and stops on failure without writing partial
JSONL to stdout. External callback side effects cannot be rolled back.

Schema validation cannot prove that a model preserved the intended topic, that
the application retrieved from the stated corpus revision, or that labels are
correct. Review generated questions and evidence before interpreting scores.

## Evaluate generated answers (observation mode)

Retrieval scores and answer quality measure different things. A model can
produce an incorrect answer even when the correct passage was retrieved.
This workflow evaluates each answer against a versioned, user-defined rubric.

```sh
python -m ky_evals judge examples/answer_cases.jsonl --rubric examples/answer_rubric.json --adapter examples.answer_judge:complete --judge-id fixture-v1 > judgments.jsonl
python -m ky_evals judge-review judgments.jsonl > humans.jsonl
python -m ky_evals judge-calibrate humans.jsonl judgments.jsonl
python -m ky_evals judge-compare judgments.jsonl judgments.jsonl
```

The fixture is a simple literal-match demonstration, not a real LLM judge.
Use a trusted callback returning JSON with verdict (pass, fail or abstain),
rationale and evidence_ids. The CLI does not transmit data by itself. Your
callback may transmit questions, answers and evidence to your model provider;
use synthetic or authorized redacted inputs, set provider timeouts and budgets,
and record the exact judge model and prompt settings in judge-id.

A rubric is an ordered JSON list of unique criterion IDs, criterion text and
evidence type: reference (independently reviewed answer), context (retrieved
passages) or question (question itself, e.g. responsiveness). A case contains
case_id, corpus, question, answer, reference (text or null), and context (a
list of passages with unique id and text). The judge sees only the selected
evidence type. Missing required evidence creates an abstention without a model
call. An empty generated answer is valid and can be evaluated. A context-based
pass must cite an existing passage ID; this checks identity, not entailment.

Human review templates contain fingerprints and blank labels. Reviewers should
independently read the original case and rubric without seeing the judge verdict
or rationale, then fill human with pass, fail, abstain or null. Calibration
requires the same case and rubric fingerprints, reports binary agreement and
failure detection separately for each criterion, and explicitly reports unscored
cases and coverage. Do not interpret perfect agreement on a small fixture as
evidence of production reliability. Use independent held-out reviewed examples.

Compare two judgment files produced by the same judge and rubric over the same
case IDs, questions, corpus revision and reference answers. Answers and retrieved
passages may differ. Pass-to-fail transitions are regressions and fail-to-pass
transitions improvements; a pair containing an abstention is unscored.
There is no automatic release gate for model judgments. Keep the complete
original cases, rubric, and judgment manifests; fingerprints detect mismatches,
not authenticated provenance or omitted entire cases.

Model judgments are imperfect, and prompt instructions do not guarantee
resistance to malicious evidence. Validate rationale quality, citation support,
judge bias and stability before using the results to influence release decisions.
The evidence design draws on [ARES](https://arxiv.org/abs/2311.09476) (separate
faithfulness and relevance dimensions) and [Judging LLM-as-a-Judge](https://arxiv.org/abs/2306.05685)
(judge biases and limitations).

### Check repeated judge stability

Execute the same fixed case manifest, rubric and judge configuration on separate
calls, saving each run. For example:

```sh
python -m ky_evals judge-stability judgments-1.jsonl judgments-2.jsonl judgments-3.jsonl
```

The report lists each case's verdict sequence, unanimous binary verdict count,
unanimous abstentions, cases with changing verdicts, and binary coverage. Its
conditional binary agreement is the fraction of fully binary-scored cases with
unanimous verdicts across all supplied runs; it is null if no case qualifies.
A perfectly consistent judge can still be consistently wrong. Run human
calibration separately. Replaying copies of the same file proves nothing about
repeatability, and the engine cannot prove the supplied runs were independent.
Fingerprints must match exactly, including the answer and retrieved passages.
