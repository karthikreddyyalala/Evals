"""Browser controls for replaying reviewed scenarios without executing application code."""
from html import escape
import json

from .conversations import _load
from .pipeline import RULES, _validate, run, templates
from .scenarios import draft, review

EXAMPLES = {
    "retrieval": ('{"relevant":["returns"],"k":2}', '["shipping","returns"]'),
    "answers": ("30 days", "14 days"),
    "actions": ('{"calls":[],"state":{"refund":false}}', '{"calls":[],"state":{"refund":false}}'),
}
HELP = {
    "retrieval": "Enter unique relevant IDs and a positive cutoff k. Supply the actual ranked IDs as a JSON list.",
    "answers": "Enter plain text. Spaces, case and punctuation count. This check cannot establish factual accuracy.",
    "actions": "Use JSON with calls and state. Each call needs a tool name and an args object.",
}


class FieldError(ValueError):
    pass


def demo_plan():
    plan = draft("Search policies, answer questions and process refunds.", "Can I return order A?")
    for i, case in enumerate(plan["cases"]):
        case["review"] = dict(decision="accept" if i % 3 == 0 else "reject",
                              reason="Synthetic example", evidence=["demo-policy"])
    return plan


def editor(plan, demo=False):
    cases = review(plan)["accepted"]
    if not cases:
        return '<h2>No cases selected</h2><p>Accept at least one case to run checks.</p>'
    cards = []
    for i, case in enumerate(cases):
        task = case["task"]
        fields = []
        for kind, sample in zip(("expected", "observed"), EXAMPLES[task]):
            name = f"{kind}{i}"
            value = escape(sample) if demo else ""
            required = "" if kind == "observed" and task == "answers" else "required"
            fields.append(f"""<div><label for="{name}">{kind.title()}</label>
            <textarea id="{name}" name="{name}" {required} rows="3" spellcheck="false"
            aria-describedby="hint{i} err-{name}" placeholder="{escape(sample)}">{value}</textarea>
            <div id="err-{name}" class="stop"></div></div>""")
        cards.append(f"""<fieldset class="test-case"><legend>{i+1:02} / {task}</legend>
        <h2>{RULES[task]}</h2><blockquote>{escape(case['prompt'])}</blockquote>
        <p id="hint{i}">{HELP[task]} Examples are fictional.</p>
        <div class="inputs">{''.join(fields)}</div></fieldset>""")
    export = ""
    if all(c["task"] == "answers" for c in cases):
        export = ('<p>Comparing models? Fill only the expected answers.</p>'
                  '<button name="export" value="expected">Export expectations</button>')
    return f"""<form action="/run" method="post" id="execute" autocomplete="off">
    <input type="hidden" name="plan" value="{escape(json.dumps(plan))}">
    <div class="toolbar"><span>{len(cases)} selected</span><button>Run checks →</button></div>
    {export}<p role="status"></p><div role="alert" tabindex="-1"></div>
    <section id="outcome" aria-label="Check results" tabindex="-1"></section>
    {''.join(cards)}<button>Run checks →</button></form>"""


def execute(fields, download):
    plan = _load(fields.get("plan", "").encode())
    gold, actual = templates(plan)
    keys = {"plan"}
    for i, case in enumerate(review(plan)["accepted"]):
        task = case["task"]
        for doc in (gold, actual):
            name = f"{doc['kind']}{i}"
            keys.add(name)
            try:
                raw = fields[name]
                value = raw if task == "answers" else _load(raw.encode())
                _validate(task, value, doc["kind"], i+1)
                doc["cases"][case["id"]] = value
            except (KeyError, ValueError, RecursionError):
                raise FieldError(f"{name}|Case {i+1} · Check the {doc['kind']} value. {HELP[task]}") from None
    if fields.get("export") == "expected" and fields.keys() == keys | {"export"}:
        if all(c["task"] == "answers" for c in review(plan)["accepted"]):
            return f'<footer>{download("expected", gold)} <a href="/providers">Compare models →</a></footer>'
    if fields.keys() != keys:
        raise ValueError("unexpected fields")
    report = run(plan, gold, actual)
    items = []
    for i, row in enumerate(report["results"]):
        detail = ", ".join(row["issues"]) or "Passed"
        if row["metrics"]:
            detail += f" · Recall@{row['metrics']['k']} {row['metrics']['recall']:.0%}"
        items.append(f'<li><a href="#observed{i}">{i+1:02} / {row["task"]}</a> · {detail}</li>')
    count, failed = report["total"], report["failed"]
    return f"""<div class="report"><h2 class="{'stop' if failed else 'ok'}">
    {count-failed} of {count} checks passed</h2><ul>{''.join(items)}</ul>
    <p>Save inputs only in a private location. They contain test data.</p>
    <footer>{download('report', report)} {download('expected', gold)} {download('observed', actual)}</footer></div>"""


CSS = """
.inputs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
.inputs textarea{font:16px/1.55 monospace;background:#fafbf9}
.inputs label{margin-bottom:4px}.inputs .stop{font-size:14px}
textarea[aria-invalid=true]{border:2px solid #a13823}
.toolbar{display:flex;align-items:center;justify-content:space-between;gap:12px;
background:#143f39;color:white;padding:12px 16px;border-radius:10px}
.toolbar button{margin:0;background:#bcfda4;color:#12342c;width:auto}
.toolbar button:hover{background:#d8ffca}
.test-case{padding:8px 0 12px;margin:26px 0 0;border-top:1px solid #cdd9d5}
.test-case legend{padding-right:12px}
#outcome:not(:empty){padding:18px;background:#f3f6f1;border-radius:8px;margin-top:16px}
#outcome footer{margin:12px 0 0}#outcome li{padding:7px 0}
button,select,input:not([type=checkbox]),summary{min-height:44px}
a:focus-visible,button:focus-visible{outline:3px solid #0872a8;box-shadow:0 0 0 4px white}
header a:focus-visible,.toolbar button:focus-visible{outline-color:white}
@media(max-width:620px){.inputs{grid-template-columns:minmax(0,1fr);gap:6px}
header{flex-wrap:wrap;gap:8px}input,select,textarea,button{font-size:16px}
.toolbar{padding:10px}footer a{padding:8px 0}.progress{position:static}}
"""

SCRIPT = """
const runner = document.querySelector('#execute');
if (runner) {
  const statusLine = runner.querySelector('[role=status]');
  const warning = runner.querySelector('[role=alert]');
  const result = runner.querySelector('#outcome');
  let revision = 0;
  function clear() {
    revision++;
    result.replaceChildren();
    warning.textContent = '';
    for (const field of runner.querySelectorAll('[aria-invalid]')) {
      field.removeAttribute('aria-invalid');
      document.getElementById('err-'+field.id).textContent = '';
    }
  }
  runner.oninput = () => { clear(); statusLine.textContent = 'Inputs changed. Run checks to refresh.'; };
  runner.onsubmit = async event => {
    event.preventDefault();
    clear();
    const token = revision;
    const payload = new URLSearchParams(new FormData(runner));
    if (event.submitter?.name === 'export') payload.set('export', 'expected');
    const controls = runner.querySelectorAll('button');
    controls.forEach(b=>b.disabled=true);
    statusLine.textContent = 'Checking selected cases…';
    try {
      const response = await fetch('/run', {method:'POST', body:payload});
      const body = await response.text();
      if (token !== revision) return;
      statusLine.textContent = '';
      if (!response.ok) {
        const [id, hint] = body.split('|');
        const field = runner.elements.namedItem(id);
        if (field && hint && field.tagName === 'TEXTAREA') {
          field.setAttribute('aria-invalid','true');
          document.getElementById('err-'+id).textContent = hint;
          field.focus();
        } else { warning.textContent = body; warning.focus(); }
        return;
      }
      result.innerHTML = body;
      result.focus();
    } catch {
      if (token === revision) {
        statusLine.textContent = '';
        warning.textContent = 'Cannot reach the studio. Reconnect and retry. Your inputs are still here.';
        warning.focus();
      }
    } finally { controls.forEach(b=>b.disabled=false); }
  };
}
"""
