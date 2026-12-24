"""Local report rendering for the Studio calibration form."""
from html import escape
import json

from . import shell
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
        return f"""<div class="empty"><h2>{len(labels)} blank labels</h2>
<p>Give this sheet to a person who has not seen the grader's marks. They set each <code>human</code> field to
pass, fail or abstain. Then choose it here with the same report.</p><p>{download("labels", labels)}</p></div>"""
    result = summary(rows, _load(fields["labels"].encode()))
    return _scorecard(result, download("calibration", result))


def _scorecard(result, link=""):
    sections = []
    for key, group in result["criteria"].items():
        metrics = group["metrics"]
        detail = '<div><p class="big">No scored pairs</p><p class="hint">Nothing was marked by both yet.</p></div>'
        if metrics:
            missed = "".join(f"<li><code>{escape(case)}</code></li>" for case in metrics["missed_failure_ids"])
            detail = f"""<div><p class="big">Agreement {metrics['agreement']:.1%}</p>
<p class="hint">How often both gave the same mark.</p></div>
<div class="{'missed' if metrics['fn'] else ''}"><p class="big">Missed failures {metrics['fn']}</p>
<p class="hint">Wrong answers the grader let through.</p>{f'<ul>{missed}</ul>' if missed else ''}</div>"""
        sections.append(f"""<div class="score"><h3>{escape(key.capitalize())}</h3><div class="tallies">{detail}
<div><p class="big">{group['coverage']:.0%} coverage</p>
<p class="hint">{group['scored']} of {group['total']} pairs scored by both.</p></div></div></div>""")
    title = "<h2>How your grader did</h2>" if link else ""
    return f"""<div class="scorecard">{title}<p class="hint">Grader: {escape(result['judge_id'])}</p>
{''.join(sections)}<p class="hint">Agreement leaves out cases either side skipped.</p>{f"<p>{link}</p>" if link else ""}</div>"""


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
    words = {"pass": ("ok", "Pass"), "fail": ("bad", "Fail"), "abstain": ("none", "Skipped")}

    def mark(verdict):
        state, word = words[verdict]
        return f'<td><span class="{state}">{shell.icon(state)}{word}</span></td>'

    def outcome(judge, person):
        return "Skipped" if judge == "abstain" else "Agreed" if judge == person else "<strong>Mistake missed</strong>"

    items = "".join(f'<tr{" class=different" if judge != person and judge != "abstain" else ""}>'
                    f'<th scope="row">{answer}</th>{mark(judge)}{mark(person)}<td>{outcome(judge, person)}</td></tr>'
                    for _, answer, judge, person in samples)
    return f"""<section class="sample"><h2>Try the return policy example</h2>
<p>Synthetic data. A customer asks how long the return window is. The right answer is 30 days.
Which mistake did the grader miss?</p>
<div class="comparison marks" tabindex="0" role="region" aria-label="Example marks"><table>
<thead><tr><th scope="col">App's answer</th><th scope="col">Grader</th><th scope="col">Person</th>
<th scope="col">Result</th></tr></thead><tbody>{items}</tbody></table></div>
<details class="example"><summary>See this grader's score</summary>{_scorecard(summary(rows, labels))}
<p>It accepted weeks instead of days, so one of the two cases both marked was wrong.
A grader that misses mistakes like this should not decide a release.</p></details></section>"""
