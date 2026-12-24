"""Browser controls for replaying reviewed scenarios without executing application code."""
from html import escape
import json

from . import shell
from .conversations import _load
from .pipeline import RULES, _validate, run, templates
from .scenarios import draft, review

EXAMPLES = {
    "retrieval": ('{"relevant":["returns"],"k":2}', '["shipping","returns"]'),
    "answers": ("30 days", "14 days"),
    "actions": ('{"calls":[],"state":{"refund":false}}', '{"calls":[],"state":{"refund":false}}'),
}
HELP = {
    "retrieval": 'List the documents your app must find ("relevant") and how many results count ("k"). '
                 "Then paste the document IDs it returned, best first.",
    "answers": "Plain text, compared exactly: spaces, capitals and punctuation count. It cannot tell whether the "
               "expected answer is true.",
    "actions": 'List the tool calls in order ("calls") and the final data ("state"). '
               'Each call needs a "tool" name and an "args" object.',
}
# What a person is asking, a short label for the track, and what each issue means.
NAMES = {"retrieval": ("Did it find the right information?", "Finding"),
         "answers": ("Did it say the right thing?", "Answering"),
         "actions": ("Did it do the right thing?", "Acting")}
ISSUES = {"missing documents": "It missed a document it needed", "text mismatch": "The answer is different",
          "calls": "It used the wrong tools or details", "state": "The final data is wrong"}
SIDES = {"expected": "What should happen", "observed": "What your app did"}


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
        return ('<div class="empty"><h3>No cases selected</h3><p>Keep at least one case to run checks.</p>'
                '<a class="button" href="/design">Choose cases again</a></div>')
    cards = []
    for i, case in enumerate(cases):
        task = case["task"]
        fields = []
        for kind, sample in zip(SIDES, EXAMPLES[task]):
            name = f"{kind}{i}"
            value = escape(sample) if demo else ""
            required = "" if kind == "observed" and task == "answers" else "required"
            fields.append(f"""<div><label for="{name}">{SIDES[kind]}</label>
<textarea id="{name}" name="{name}" {required} rows="2" spellcheck="false"
aria-describedby="hint{i} err-{name}" placeholder="{escape(sample)}">{value}</textarea>
<p id="err-{name}" class="error"></p></div>""")
        cards.append(f"""<fieldset class="test-case"><legend><b>{i+1}</b>{NAMES[task][0]}</legend>
<blockquote><small>Customer asks</small>{escape(case['prompt'])}</blockquote>
<div class="pair">{''.join(fields)}</div>
<details><summary>How this is checked</summary><p id="hint{i}" class="hint"><b>{RULES[task]}.</b> {HELP[task]}</p></details>
</fieldset>""")
    export = ""
    if all(c["task"] == "answers" for c in cases):
        export = ('<div class="notice plain"><p>Comparing models? Fill in only what should happen, then export it.</p>'
                  '<button class="quiet" name="export" value="expected">Export expectations</button></div>')
    count = f'{len(cases)} check{"s" * (len(cases) != 1)}'
    return f"""<form action="/run" method="post" id="execute" autocomplete="off">
<input type="hidden" name="plan" value="{escape(json.dumps(plan))}">
<div class="toolbar"><p><strong>{count}</strong> <span role="status">Ready to run</span></p><button>Run checks</button></div>
<div role="alert" class="error" tabindex="-1"></div>
<section id="outcome" aria-label="Check results" tabindex="-1"></section>
{export}{''.join(cards)}<button>Run checks</button></form>"""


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
                raise FieldError(f"{name}|This value could not be read. {HELP[task]}") from None
    if fields.get("export") == "expected" and fields.keys() == keys | {"export"}:
        if all(c["task"] == "answers" for c in review(plan)["accepted"]):
            return (f'<div class="empty"><h3>Your expected answers are ready</h3><p>Save the file, then set up the models.</p>'
                    f'<p>{download("expected", gold)} <a class="button" href="/providers">Compare models</a></p></div>')
    if fields.keys() != keys:
        raise ValueError("unexpected fields")
    report = run(plan, gold, actual)
    items, stops = [], []
    for i, row in enumerate(report["results"]):
        failed = bool(row["issues"])
        stops.append(("bad" if failed else "ok", f"{i+1}. {NAMES[row['task']][1]}"))
        detail = (". ".join(f"{ISSUES[issue]} <small>({issue})</small>" for issue in row["issues"])
                  if failed else "Matches what you expected")
        if row["metrics"]:
            detail += (f". Found {row['metrics']['recall']:.0%} of what it needed "
                       f"<small>(recall@{row['metrics']['k']})</small>")
        link = f' <a href="#observed{i}">Go to check {i+1}</a>' if failed else ""
        items.append(f'<li data-case="{i}" data-state="{"bad" if failed else "ok"}">'
                     f'{shell.icon("bad" if failed else "ok")}<p>{i+1}. {detail}.{link}</p></li>')
    count, failed = report["total"], report["failed"]
    lede = ("Everything matched what you expected." if not failed else
            f"{failed} check{'s' * (failed != 1)} did not match what you expected.")
    view = shell.stage(not failed, f"{count-failed} of {count} checks passed", lede,
                       shell.line("Your checks", stops), extra=f'<ul class="found">{"".join(items)}</ul>')
    return f"""{view}<div class="files"><h3>Keep the result</h3>
<p>These files contain your test data, so save them somewhere only you can read.</p>
<p>{download('report', report)} {download('expected', gold)} {download('observed', actual)}</p></div>"""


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
    for (const card of runner.querySelectorAll('[data-result]')) delete card.dataset.result;
    for (const field of runner.querySelectorAll('[aria-invalid]')) {
      field.removeAttribute('aria-invalid');
      document.getElementById('err-'+field.id).textContent = '';
    }
  }
  runner.addEventListener('invalid', event => { statusLine.textContent = 'Fill in every box first'; }, true);
  runner.oninput = () => { clear(); statusLine.textContent = 'Something changed. Run the checks again.'; };
  runner.onsubmit = async event => {
    event.preventDefault();
    clear();
    const token = revision;
    const payload = new URLSearchParams(new FormData(runner));
    if (event.submitter?.name === 'export') payload.set('export', 'expected');
    const controls = runner.querySelectorAll('button');
    controls.forEach(b=>b.disabled=true);
    statusLine.textContent = 'Checking…';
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
      const cards = runner.querySelectorAll('.test-case');
      for (const row of result.querySelectorAll('[data-case]')) cards[row.dataset.case].dataset.result = row.dataset.state;
      if (result.querySelector('.stage')) statusLine.textContent = 'Finished';
      result.focus();
    } catch {
      if (token === revision) {
        statusLine.textContent = '';
        warning.textContent = 'Studio is not responding. Make sure it is still running, then try again. Your text is still here.';
        warning.focus();
      }
    } finally { controls.forEach(b=>b.disabled=false); }
  };
}
"""
