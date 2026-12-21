"""Local report rendering for the Studio calibration form."""
from html import escape
import json

from .conversations import _load
from .judge import human_template, judge_answers
from .semantic import RUBRIC
from .semantic_calibration import _judgments, summary


def render(fields, download):
    if fields.keys() != {"report", "labels"}:
        raise ValueError("Unexpected fields")
    rows = _judgments(_load(fields["report"].encode()))
    if not fields["labels"]:
        labels = human_template(rows)
        return f"""<div class="report"><h2>{len(labels)} blank labels</h2>
        <p>Review the original cases independently. Set each human field to
        pass, fail or abstain. Leave unfinished labels null.</p>
        {download("labels", labels)}</div>"""
    result = summary(rows, _load(fields["labels"].encode()))
    return _scorecard(result, download("calibration", result))


def _scorecard(result, link=""):
    sections = []
    for key, group in result["criteria"].items():
        metrics = group["metrics"]
        detail = "No scored pairs"
        if metrics:
            detail = f"Agreement {metrics['agreement']:.1%} · Missed failures {metrics['fn']}"
            if metrics["missed_failure_ids"]:
                detail += "<ul>" + "".join(
                    f"<li>{escape(case)}</li>" for case in metrics["missed_failure_ids"]) + "</ul>"
        sections.append(f"""<section><h2>{escape(key)}</h2>
        <strong>{group['coverage']:.0%} coverage</strong>
        <p>{group['scored']} of {group['total']} pairs scored</p>{detail}</section>""")
    return f"""<div class="report"><small>Judge · {escape(result['judge_id'])}</small>
    {''.join(sections)}<p>Agreement excludes abstentions and missing labels.</p>
    {link}</div>"""


def example():
    """Use the same scorer as uploaded reports with three scripted decisions."""
    samples = [
        ("duration", "Thirty days.", "pass", "pass"),
        ("wrong-unit", "30 weeks.", "pass", "fail"),
        ("uncertain", "It depends.", "abstain", "fail"),
    ]
    cases = [dict(case_id=key, corpus="demo", question="How long is the return window?",
                  reference="30 days.", answer=answer, context=[])
             for key, answer, _, _ in samples]
    decisions = {answer: verdict for _, answer, verdict, _ in samples}

    def scripted(prompt):
        return json.dumps(dict(verdict=decisions[json.loads(prompt)["answer"]],
                               evidence_ids=[], rationale="Scripted example"))

    rows = judge_answers(cases, RUBRIC, scripted, "scripted-demo")
    labels = human_template(rows)
    human = {key: label for key, _, _, label in samples}
    for row in labels:
        row["human"] = human[row["case_id"]]
    items = "".join(f"<li>“{answer}” · Judge {verdict} · Human {label}</li>"
                    for _, answer, verdict, label in samples)
    return f"""<details class="example"><summary>Try the return policy example</summary>
    <small>Synthetic data · Scripted verdicts</small>
    <h2>How long is the return window?</h2>
    <p>The policy allows 30 days. Which mistake did the judge miss?</p>
    <ol>{items}</ol>{_scorecard(summary(rows, labels))}
    <p>The judge accepted weeks instead of days. It abstained on the third answer,
    leaving two scored pairs. Only one of those pairs agreed.</p></details>"""
