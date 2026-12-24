"""Local Studio form for blind labels and semantic judge agreement."""

from . import shell
from .calibration_results import example


def page():
    return shell.page("/calibrate", "Check grader", f"""{shell.head("Can you trust your AI grader?",
    "A grader is an AI that marks your app's answers. Compare its marks with a person's to see how often it lets a mistake through.")}
<div class="bench"><div><section id="results" aria-label="Grader results" tabindex="-1"></section>{example()}</div>
<form method="post" action="/calibrate"><h2>Check your own grader</h2>
<label for="report">Grader's report</label>
<input id="report" name="report" type="file" required accept=".json,application/json" aria-describedby="report-help">
<p id="report-help" class="hint">The finished JSON report from the grader.</p>
<label for="labels">A person's marks (optional)</label>
<input id="labels" name="labels" type="file" accept=".json,application/json" aria-describedby="labels-help">
<p id="labels-help" class="hint">None yet? Leave this empty and get a blank sheet to fill in.</p>
<button type="submit">Get a blank sheet</button><button type="reset" class="quiet">Clear files</button>
<p role="status" class="hint"></p><p role="alert" class="error" tabindex="-1"></p>
<details><summary>How to mark fairly</summary>
<ol class="plain"><li>Give the person the questions, right answers, app answers and the blank sheet.
Do not show them the grader's marks.</li>
<li>For each case, set <code>human</code> to <code>"pass"</code>, <code>"fail"</code> or <code>"abstain"</code>
(cannot tell). Leave unfinished cases as <code>null</code>, and do not change any ID or hash.</li>
<li>Choose the finished sheet here with the same report.</li></ol></details>
<noscript><p>Turn on JavaScript to open files.</p></noscript></form></div>""", "/calibrate.js")


SCRIPT = """
const form = document.querySelector('form');
const report = document.getElementById('report');
const labels = document.getElementById('labels');
const results = document.getElementById('results');
const submit = form.querySelector('[type=submit]');
const notice = form.querySelector('[role=status]');
const error = form.querySelector('[role=alert]');
let revision = 0;

function clearResults() {
  revision++;
  results.replaceChildren();
  notice.textContent = error.textContent = '';
  submit.disabled = false;
  submit.textContent = labels.files.length ? 'Compare the marks' : 'Get a blank sheet';
}
form.onchange = clearResults;
form.onreset = () => {
  clearResults();
  submit.textContent = 'Get a blank sheet';
};

async function read(file, name) {
  if (file.size > 8388608) throw new Error(name + ' is larger than 8 MB.');
  try {
    const text = await file.text();
    JSON.parse(text);
    return text;
  } catch {
    throw new Error('Choose a JSON file for ' + name + '.');
  }
}

form.onsubmit = async event => {
  event.preventDefault();
  clearResults();
  const token = revision;
  const labelFile = labels.files[0];
  submit.disabled = true;
  notice.textContent = 'Checking files…';
  try {
    const body = new URLSearchParams({
      report: await read(report.files[0], "the grader\\'s report"),
      labels: labelFile ? await read(labelFile, "the person\\'s marks") : ''
    });
    if (token !== revision) return;
    if (body.toString().length > 8388608) throw new Error('Together these files are larger than 8 MB.');
    const response = await fetch('/calibrate', {method:'POST', body});
    const text = await response.text();
    if (token !== revision) return;
    if (!response.ok) throw new Error(text);
    results.innerHTML = text;
    results.focus();
  } catch (err) {
    if (token !== revision) return;
    error.textContent = err instanceof TypeError ? 'Studio is not responding. Make sure it is still running, then try again.' : err.message;
    error.focus();
  } finally {
    if (token === revision) {
      submit.disabled = false;
      notice.textContent = '';
    }
  }
};
"""
