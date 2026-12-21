"""Local report rendering for the Studio calibration form."""
from html import escape

from .conversations import _load
from .judge import human_template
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
    {download("calibration", result)}</div>"""
