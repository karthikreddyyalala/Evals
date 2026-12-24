"""Offline authoring and human review for the local release studio."""
from html import escape
import json

from . import run_ui, shell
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


STEPS = ("Describe your app", "Choose the cases", "Run the checks")


def _card(i, case, methods):
    links = ", ".join(f'<a target="_blank" rel="noreferrer" href="{escape(methods[k]["source"])}">{escape(k)}</a>'
                      for k in case["checks"])
    return f"""<fieldset class="case"><legend><b>{i+1}</b>{escape(case['risk'].capitalize())}</legend>
<blockquote><small>Customer asks</small>{escape(case['prompt'])}</blockquote>
<p><b>How to check it:</b> {escape(case['criterion'])} <span class="hint">Research behind this: {links}</span></p>
<div class="choice" role="radiogroup" aria-label="Decision for case {i+1}">
<label><input type="radio" required name="choice{i}" value="accept"><span>Keep</span></label>
<label><input type="radio" name="choice{i}" value="reject"><span>Skip</span></label></div>
<div class="pair"><div><label for="reason{i}">Why?</label>
<input required maxlength="1000" id="reason{i}" name="reason{i}" pattern=".*[^ ].*" placeholder="A short reason"></div>
<div class="proof"><label for="evidence{i}">Which policy or document says so?</label>
<textarea id="evidence{i}" name="evidence{i}" rows="1" aria-describedby="proof{i}" placeholder="refund-policy"></textarea>
<p id="proof{i}" class="hint">One name per line. Needed to keep a case.</p></div></div></fieldset>"""


def page():
    return shell.page("/design", "Test cases", f"""{shell.head("What should you test?",
    "Describe your app and Studio drafts the situations most likely to go wrong. You decide which ones matter.",
    shell.steps(STEPS, 1))}
<div class="bench"><form method="post" action="/draft" autocomplete="off" class="roomy">
<label for="goal">What does your app do?</label>
<textarea required id="goal" name="goal" maxlength="3000" rows="3">Search support policies, answer questions and process refunds.</textarea>
<label for="example">What might a customer ask it?</label>
<textarea id="example" name="example" required rows="3" maxlength="2404"
aria-describedby="examples-hint">Can I return order A?</textarea>
<p id="examples-hint" class="hint">One to three different questions, one per line, up to 800 characters each.</p>
<p class="label" id="kinds">What should be tested?</p><p class="hint">Leave these empty and Studio decides from your description.</p>
<div class="checks" role="group" aria-labelledby="kinds">
<label><input type="checkbox" name="retrieval"><span><b>Finding</b><small>It looks up the right documents</small></span></label>
<label><input type="checkbox" name="answers"><span><b>Answering</b><small>It says the right thing</small></span></label>
<label><input type="checkbox" name="actions"><span><b>Acting</b><small>It uses tools correctly</small></span></label></div>
<button>Draft my test cases</button></form>
<aside><h2>What you get</h2><p>Three cases for each kind of test and question, up to 27. They come from templates
on this computer, so no model is called.</p>
<p>New here? <a href="/try">Try three finished checks first</a>.</p>
<details><summary>Open a saved draft</summary>
<form method="post" action="/draft" id="import"><label for="draft-file">Draft file (draft.json)</label>
<input id="draft-file" type="file" accept=".json" required><input type="hidden" name="imported">
<button class="quiet">Open draft</button><p role="alert" class="error"></p></form></details></aside></div>""", "/review.js")


def submit(path, fields, download):
    if path == "/draft":
        plan = _make(fields)
        count = len(plan["cases"])
        cards = "".join(_card(i, c, plan["methods"]) for i, c in enumerate(plan["cases"]))
        questions = "".join(f'<li>{escape(q)}</li>' for q in plan["questions"])
        source = "drafted by a model" if plan["generator"] == "model" else "drafted from templates"
        return shell.page("/design", "Choose cases", f"""{shell.head("Which cases matter for your app?",
        f"{count} cases, {source}. Keep the ones that could really happen and skip the rest.", shell.steps(STEPS, 2))}
<details class="asides"><summary>Questions to settle before you start</summary><ul class="plain">{questions}</ul>
<p class="goal"><b>Your app:</b> {escape(plan['goal'])}</p></details>
<form method="post" action="/review" id="review" autocomplete="off">
<input type="hidden" name="plan" value="{escape(json.dumps(plan))}">
<div class="toolbar"><output aria-live="polite">0 of {count} decided</output>
<progress aria-label="Cases decided" value="0" max="{count}"></progress></div>
{cards}<button>Save my choices</button><p role="alert" class="error"></p></form>
<div class="files"><h2>Finish later</h2><p>Save the draft now and open it again from the Test cases page.
Your choices so far are not included.</p>
<p>{download('draft', plan)} <a href="/design">Start over</a></p></div>""", "/review.js")
    plan, result = _finish(fields)
    count, skipped = len(result["accepted"]), len(result["rejected"])
    items = "".join(f'<li><b>{escape(c["risk"].capitalize())}</b> {escape(c["prompt"])}</li>' for c in result["accepted"])
    listing = f'<details class="asides"><summary>See the cases you kept</summary><ul class="plain">{items}</ul></details>' if items else ""
    return shell.page("/design", "Run checks", f"""{shell.head(f"You kept {count} test case{'s' * (count != 1)}",
    f"{skipped} skipped. Now write down what should happen in each one, then paste what your app did.", shell.steps(STEPS, 3))}
{listing}{run_ui.editor(plan)}
<div class="files"><h2>Keep your choices</h2><p><code>decisions.json</code> holds every choice and reason.
<code>reviewed.json</code> lists what you kept and skipped.</p>
<p>{download('decisions', plan)} {download('reviewed', result)}</p>
<p><a href="/design">Write another set</a> or <a href="/">check a release</a>.</p></div>""", "/review.js")


def error(path):
    message = ("Describe your app in a sentence and give one to three different questions, one per line, up to 800 "
               "characters each. If Studio cannot tell what to test, tick a box under the questions. An opened draft "
               "must be unchanged." if path == "/draft" else
               "Every case needs a choice and a reason. Each case you keep also needs at least one policy or document, "
               "with no repeats.")
    return shell.problem("/design", "Something is missing", message, "/design", "Back to test cases")


SCRIPT = """
const upload = document.querySelector('#import');
if (upload) upload.onsubmit = async event => {
  event.preventDefault();
  const file = upload.querySelector('[type=file]').files[0];
  const msg = upload.querySelector('[role=alert]');
  if (!file || file.size > 8388608) { msg.textContent='Choose a draft file of up to 8 MB.'; return; }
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
      const choice = card.querySelector('[type=radio]:checked')?.value;
      const reason = card.querySelector('[id^=reason]');
      const evidence = card.querySelector('textarea');
      const ids = evidence.value.split(/\\r?\\n/).map(s=>s.trim()).filter(Boolean);
      evidence.required = choice === 'accept';
      evidence.setCustomValidity(ids.length !== new Set(ids).size ? 'Remove the repeated name.' :
        evidence.required && !ids.length ? 'Name at least one policy or document.' : '');
      const ready = choice && reason.value.trim() && evidence.validity.valid;
      card.dataset.result = ready ? choice : '';
      if (ready) done++;
    }
    const bar = form.querySelector('progress');
    bar.value = done;
    form.querySelector('output').textContent = done + ' of ' + bar.max + ' decided';
  }
  form.oninput = refresh;
  refresh();
}
"""


def example_page(download):
    plan = run_ui.demo_plan()
    return shell.page("/try", "Demo", f"""{shell.head("Find the wrong answer",
    "This shop assistant was asked about returns. One of its three results is wrong. The data is synthetic.")}
<ol class="how"><li><b>Run the checks.</b> See which one fails.</li>
<li><b>Fix the answer.</b> In check 2, change 14 days to 30 days.</li>
<li><b>Run them again.</b> The gate opens.</li></ol>
{run_ui.editor(plan, demo=True)}
<div class="files"><h2>Next</h2><p>Write cases for your own app, or see how a whole release is checked.</p>
<p><a class="button" href="/design">Write my test cases</a> <a class="button quiet" href="/">Check a release</a></p>
<details><summary>Files behind this demo</summary><p>{download('decisions', plan)}</p></details></div>""", "/review.js")
