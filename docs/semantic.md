# Review answer meaning alongside exact checks

A return policy says “30 days.” An answer says “Thirty days.” Exact comparison
blocks the change. A judge can flag this pair as equivalent for human review.
The exact result still controls the exit code.

## Try the workflow offline

Use an empty directory with Evals installed and a POSIX shell. This example
creates synthetic files and a scripted judge that recognizes one pair. It
tests the workflow without measuring any model's accuracy.

```sh
python - <<'PY'
import json
from pathlib import Path
from ky_evals.pipeline import templates
from ky_evals.scenarios import draft

plan = draft("Answer support questions", "How long do I have to return an order?", ["answers"])
for i, case in enumerate(plan["cases"]):
    case["review"] = dict(decision="accept" if i == 0 else "reject",
                          reason="Test concise answers only", evidence=["demo-policy"])
expected, observed = templates(plan)
key = plan["cases"][0]["id"]
expected["cases"][key] = "30 days."
observed["cases"][key] = "Thirty days."
for name, data in [("decisions", plan), ("expected", expected), ("observed", observed)]:
    Path(name + ".json").write_text(json.dumps(data), encoding="utf-8")
PY

cat > demo_judge.py <<'PY'
import json

def review(prompt):
    item = json.loads(prompt)
    known = (item["evidence"], item["answer"]) == ("30 days.", "Thirty days.")
    return json.dumps(dict(verdict="pass" if known else "abstain",
                           rationale="Same duration." if known else "Unknown pair.",
                           evidence_ids=[]))
PY

python -m ky_evals.semantic decisions.json expected.json observed.json || test "$?" = 1
python -m ky_evals.semantic decisions.json expected.json observed.json \
  --judge demo_judge:review --judge-id demo-v1 --max-calls 1 > report.json || test "$?" = 1

python - <<'PY'
import json
from pathlib import Path

report = json.loads(Path("report.json").read_text(encoding="utf-8"))
assert report["exact"]["decision"] == "block"
assert report["counts"]["pass"] == 1
Path("labels.json").write_text(json.dumps(report["labels"], indent=2), encoding="utf-8")
PY
```

The first command previews the rubric and planned call count. Both commands
return 1 for this deliberate mismatch. Exit 2 indicates invalid input or a
handled execution error. Keep the exit code intact in real release checks.

## Collect independent labels

Give a reviewer the question, reference, observed answer, rubric and
`labels.json`. Withhold `report.json` because it reveals verdicts and may quote
private input. Reviewers should decide before reading the judge's rationale.

Edit only the `human` field on each row. Use `"pass"` for equivalent meaning,
`"fail"` for material changes such as “30 hours” and `"abstain"` when uncertain.
Keep every ID and fingerprint unchanged. For this synthetic exercise set
`human` to `"pass"` and run the offline comparison.

```sh
python -m ky_evals.semantic_calibration report.json labels.json
```

Expect one scored pair and full coverage. Inspect coverage alongside agreement.
Only pairs where both reviewers choose pass or fail count toward agreement.
A single pair cannot establish judge reliability. Include known failures
and inspect missed failure IDs before relying on a judge.

## Use your own examples

Export matching decisions, expected and observed files from the
[reviewed pipeline](pipeline.md). Accept only answer cases. Preview first.
Choose a trusted Python adapter, record its version and set the call cap to
cover all accepted answers, up to 30. The adapter receives the question,
reference and observed answer. A cloud adapter may transmit these and incur
charges. The scripted demo stays local.

## Compare labels in Studio

Run `python -m ky_evals.studio` and open **Check grader**. Select a completed
semantic report and choose **Get a blank sheet**. Share only the template and original
examples with your reviewer. After independent review, select the completed
labels alongside the same report and choose **Compare the marks**. Compare coverage, agreement and missed
failures, then download the calibration JSON. Processing stays on the local
Studio server. Changing either file clears the previous results.
