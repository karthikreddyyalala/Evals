"""Offline authoring and human review for the local release studio."""
from html import escape
import json

from . import run_ui
from .conversations import _load
from .scenarios import CASES, batch, review, validate_draft


def _unreviewed(raw):
    plan = _load(raw.encode())
    validate_draft(plan)
    if any(c["review"] is not None for c in plan["cases"]):
        raise ValueError("expected an unreviewed draft")
    return plan


def _make(fields):
    if fields.keys() == {"imported"}:
        return _unreviewed(fields["imported"])
    tasks = [key for key in CASES if fields.get(key) == "on"]
    if fields.keys() != {"goal", "example", *tasks}:
        raise ValueError("unexpected input")
    requests = [line for line in fields["example"].splitlines() if line.strip()]
    return batch(fields["goal"], requests, tasks or None)


def _finish(fields):
    plan = _unreviewed(fields.get("plan", ""))
    required = {"plan"}
    for i, case in enumerate(plan["cases"]):
        required.update((f"choice{i}", f"reason{i}", f"evidence{i}"))
        ids = [line.strip() for line in fields.get(f"evidence{i}", "").splitlines() if line.strip()]
        case["review"] = dict(decision=fields.get(f"choice{i}"),
                              reason=fields.get(f"reason{i}"), evidence=ids)
    if fields.keys() != required:
        raise ValueError("missing or unexpected decisions")
    return plan, review(plan)


def _card(i, case, methods):
    links = " · ".join(f'<a target="_blank" rel="noreferrer" href="{escape(methods[k]["source"])}">'
                       f'{escape(k)}</a>' for k in case["checks"])
    return f"""<fieldset>
    <legend>{i+1:02} / {escape(case['task'])}</legend>
    <h2>{escape(case['risk'].capitalize())}</h2>
    <blockquote>{escape(case['prompt'])}</blockquote>
    <div>{escape(case['criterion'])}</div><p>Method references · {links}</p>
    <div class="pair"><label>Decision<select required name="choice{i}">
    <option value="">Choose…</option><option value="accept">Accept</option>
    <option value="reject">Reject</option></select></label>
    <label>Reason<input required maxlength="1000" name="reason{i}" pattern=".*[^ ].*"></label></div>
    <label>Evidence IDs · one per line, required to accept
    <textarea name="evidence{i}" rows="2"></textarea></label></fieldset>"""


def _shell(style, content):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Scenario designer · Evals</title><style>{style}{CSS}{run_ui.CSS}</style>
    <script defer src="/review.js"></script></head><body>
    <header><i></i><a href="/dashboard">Overview</a> / Scenarios <a href="/">Release studio →</a><span>● Local only</span></header>
    <main class="report">{content}</main></body></html>"""


def page(style):
    return _shell(style, """<small>01 / Define the application</small><h1>Design scenarios</h1>
    <p><a href="/try">Try three checks with sample data →</a></p>
    <form method="post" action="/draft" autocomplete="off">
    <label>What does your application do?
    <textarea required name="goal" maxlength="3000" rows="3">Search support policies, answer questions and process refunds.</textarea></label>
    <label>Example user requests<textarea name="example" required rows="3" maxlength="2404"
    aria-describedby="examples-hint">Can I return order A?</textarea></label>
    <p id="examples-hint">Enter 1–3 different requests, one per line, up to 800 characters each.
    Each selected task adds three checks per request. Review up to 27 checks.</p>
    <h2>What should we test?</h2><p>Leave all unchecked for automatic detection.</p>
    <div class="checks"><label><input type="checkbox" name="retrieval"> Retrieval</label>
    <label><input type="checkbox" name="answers"> Answers</label>
    <label><input type="checkbox" name="actions"> Tool actions</label></div>
    <button>Generate scenarios →</button><p>Uses local templates. No model calls.</p></form>
    <details><summary>Import a draft from the CLI</summary>
    <form method="post" action="/draft" id="import">
    <label>Unreviewed draft.json<input type="file" accept=".json" required></label>
    <input type="hidden" name="imported"><button>Open draft</button><p role="alert"></p></form>
    </details>""")


def submit(path, fields, style, download):
    if path == "/draft":
        plan = _make(fields)
        cards = "".join(_card(i, c, plan["methods"]) for i, c in enumerate(plan["cases"]))
        questions = "".join(f'<li>{escape(q)}</li>' for q in plan["questions"])
        return _shell(style, f"""<small>02 / Review · {escape(plan['generator'])}</small>
        <h1>Review scenarios</h1><p>{escape(plan['goal'])}</p><ul>{questions}</ul>
        <footer><a href="/design">← Start over</a>{download('draft', plan)}</footer>
        <form method="post" action="/review" id="review" autocomplete="off">
        <input type="hidden" name="plan" value="{escape(json.dumps(plan))}">
        <div class="progress"><output aria-live="polite">0 of {len(plan['cases'])} reviewed</output>
        <progress aria-label="Review progress" value="0" max="{len(plan['cases'])}"></progress></div>
        {cards}<button>Validate decisions →</button><p role="alert"></p></form>""")
    plan, result = _finish(fields)
    count = len(result["accepted"])
    items = "".join(f'<li>{escape(c["risk"])} · {escape(c["prompt"])}</li>' for c in result["accepted"])
    return _shell(style, f"""<small>03 / Review complete</small><h1>{count} accepted</h1>
    <p>{len(result['rejected'])} rejected · {len(plan['cases'])} reviewed</p>
    <ul>{items}</ul><footer>{download('decisions', plan)} {download('reviewed', result)}</footer>
    <h2>Run selected checks</h2>
    <p>Enter independent expectations and the outputs from your application. These checks
    use the rules shown below. Release limits apply separately to recorded conversations.</p>
    {run_ui.editor(plan)}
    <footer><a href="/design">Design another set</a><a href="/">Configure release limits →</a></footer>""")


def error(path):
    message = ("Check the use case and example. Use 1–3 distinct lines of up to 800 characters each. Select a task manually or import an unchanged draft."
               if path == "/draft" else
               "Check every decision and reason. Accepted cases require unique evidence IDs.")
    return f'<p role="alert">{message}</p><a href="/design">Start over</a>'


CSS = """
header a{color:#bcfda4}main{display:block;max-width:860px}form{margin-bottom:20px}
textarea{display:block;resize:vertical;font:inherit;color:inherit;border:1px solid #adbcb5;
border-radius:6px;width:100%;padding:10px;margin-top:6px}
.checks,.progress{display:flex;align-items:center;gap:18px;flex-wrap:wrap}
input[type=checkbox]{display:inline;width:auto;accent-color:#12614e}
fieldset{border:0;padding:14px 0 24px;min-width:0;overflow-wrap:anywhere}
legend{color:#166349;font:600 13px monospace;text-transform:uppercase}
blockquote{margin:14px 0;background:#f0f5f0;padding:16px;border-left:3px solid #16735d}
.pair{display:grid;grid-template-columns:1fr 2fr;gap:12px}
.progress{position:sticky;top:0;background:#143f39;color:white;padding:14px;
margin-bottom:24px;border-radius:6px}progress{accent-color:#bcfda4;flex:1}
input,select,textarea{scroll-margin-top:110px}main{overflow-wrap:anywhere}
@media(max-width:540px){.pair{display:block}header span{display:none}form{padding:14px}}
"""

SCRIPT = """
const upload = document.querySelector('#import');
if (upload) upload.onsubmit = async event => {
  event.preventDefault();
  const file = upload.querySelector('[type=file]').files[0];
  const msg = upload.querySelector('[role=alert]');
  if (!file || file.size > 8388608) { msg.textContent='Select a smaller JSON draft.'; return; }
  try {
    upload.elements.imported.value = await file.text();
    if (file === upload.querySelector('[type=file]').files[0]) upload.submit();
  } catch { msg.textContent='Could not read that file.'; }
};
const form = document.querySelector('#review');
if (form) {
  function refresh() {
    let done = 0;
    for (const card of form.querySelectorAll('fieldset')) {
      const select = card.querySelector('select');
      const reason = card.querySelector('input');
      const evidence = card.querySelector('textarea');
      const ids = evidence.value.split(/\\r?\\n/).map(s=>s.trim()).filter(Boolean);
      evidence.required = select.value === 'accept';
      evidence.setCustomValidity(ids.length !== new Set(ids).size ? 'Remove duplicate IDs.' :
        evidence.required && !ids.length ? 'Provide at least one evidence ID.' : '');
      if (select.value && reason.value.trim() && evidence.validity.valid) done++;
    }
    const bar = form.querySelector('progress');
    bar.value = done;
    form.querySelector('output').textContent = done + ' of ' + bar.max + ' reviewed';
  }
  form.oninput = refresh;
  refresh();
}
"""


def example_page(style, download):
    plan = run_ui.demo_plan()
    return _shell(style, f"""<small>Synthetic example / 3 checks</small><h1>Find the mismatch</h1>
    <p>Run the checks, follow the failed answer link and change 14 days to 30 days.
    Rerun to see the difference. This example uses fictional data.</p>
    <footer><a href="/design">Design your own →</a>{download('decisions', plan)}</footer>
    {run_ui.editor(plan, demo=True)}""")
