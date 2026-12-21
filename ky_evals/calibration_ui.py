"""Local Studio form for blind labels and semantic judge agreement."""

from .calibration_results import example

def page(style):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Judge calibration · Evals</title><style>{style}
    main{{grid-template-columns:minmax(280px,1fr) minmax(0,2fr);gap:4vw}}
    header a{{color:#bcfda4}}form,input{{min-width:0}}
    label{{margin:22px 0 0}}input{{background:#f7f9f7;padding:6px}}
    input::file-selector-button{{background:#dcece5;color:#143f39;border:0;
    border-radius:4px;padding:9px;cursor:pointer;font-weight:600}}
    button[type=reset]{{margin-top:6px;background:white;color:#143f39;border:none}}
    button[type=reset]:hover{{background:#eef5f0}}
    #results:not(:empty){{margin-top:28px;padding-top:16px;border-top:2px solid #347561}}
    #results a{{display:inline-block;padding:12px 0}}code{{overflow-wrap:anywhere}}
    [role=alert]{{overflow-wrap:anywhere}}@media(max-width:400px){{form{{padding:16px}}}}
    .example{{background:#e4f1e8}}.example summary{{font-weight:650;padding:10px 0}}
    .example small{{display:block;margin-top:16px}}.example li{{padding-block:6px}}
    </style><script defer src="/calibrate.js"></script></head><body>
    <header><i></i><a href="/dashboard">Overview</a> / Calibration<span>Local only</span></header>
    <main><form method="post" action="/calibrate">
    <h2>Review files</h2><p>Files go only to this local Studio. No model calls.</p>
    <label for="report">Semantic report</label>
    <input id="report" name="report" type="file" required accept=".json,application/json"
    aria-describedby="report-help"><p id="report-help">Choose a completed judge report.</p>
    <label for="labels">Human labels (optional)</label>
    <input id="labels" name="labels" type="file" accept=".json,application/json"
    aria-describedby="labels-help"><p id="labels-help">Leave empty to get a blank template.</p>
    <button type="submit">Export blank labels</button><button type="reset">Clear files</button>
    <p role="status"></p><p role="alert" tabindex="-1"></p>
    <noscript>Enable JavaScript to read local files.</noscript></form>
    <section><small>Semantic review</small><h1>Judge calibration</h1>
    <p>Compare the judge’s decisions with an independent human review.
    Check how many cases both scored before interpreting agreement.</p>
    {example()}
    <details><summary>How to label cases independently</summary>
    <ol><li>Export blank labels. Give the reviewer the original questions, reference answers,
    responses and template. Keep the judge’s verdicts private.</li>
    <li>For each case, set <code>human</code> to <code>"pass"</code>, <code>"fail"</code>
    or <code>"abstain"</code>. Leave unreviewed cases as <code>null</code>.
    Keep all IDs and hashes unchanged.</li>
    <li>Select the completed labels alongside the same report and compare.</li></ol></details>
    <section id="results" aria-label="Calibration results" tabindex="-1"></section>
    </section></main></body></html>"""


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
  submit.textContent = labels.files.length ? 'Compare labels' : 'Export blank labels';
}
form.onchange = clearResults;
form.onreset = () => {
  clearResults();
  submit.textContent = 'Export blank labels';
};

async function read(file, name) {
  if (file.size > 8388608) throw new Error(name + ' exceeds 8 MiB.');
  try {
    const text = await file.text();
    JSON.parse(text);
    return text;
  } catch {
    throw new Error('Choose a readable JSON file for ' + name + '.');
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
      report: await read(report.files[0], 'semantic report'),
      labels: labelFile ? await read(labelFile, 'human labels') : ''
    });
    if (token !== revision) return;
    if (body.toString().length > 8388608) throw new Error('Encoded files exceed 8 MiB.');
    const response = await fetch('/calibrate', {method:'POST', body});
    const text = await response.text();
    if (token !== revision) return;
    if (!response.ok) throw new Error(text);
    results.innerHTML = text;
    results.focus();
  } catch (err) {
    if (token !== revision) return;
    error.textContent = err instanceof TypeError ? 'Reconnect to Studio and try again.' : err.message;
    error.focus();
  } finally {
    if (token === revision) {
      submit.disabled = false;
      notice.textContent = '';
    }
  }
};
"""
