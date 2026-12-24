"""Local provider configuration. The studio never dispatches model requests."""
from . import shell
from .providers import ENDPOINTS, KEYS, LIMITS, validate


def page():
    rows = []
    for i, default in enumerate(ENDPOINTS, 1):
        options = "".join(f'<option value="{p}" {"selected" if p == default else ""}>{label}</option>'
                          for p, label in zip(ENDPOINTS, ("OpenAI", "Anthropic", "Ollama")))
        rows.append(f"""<div class="pair model"><div><label for="provider{i}">Company {i}</label>
<select id="provider{i}" name="provider{i}">{options}</select></div>
<div><label for="model{i}">Model name {i}</label><input id="model{i}" name="model{i}" maxlength="128" spellcheck="false"
autocapitalize="none" placeholder="Leave empty to skip"></div></div>""")
    controls = "".join(f'<div><label for="{key}">{label}</label><input type="number" id="{key}" name="{key}" required '
                       f'min="{low}" max="{high}" value="{value}"></div>'
                       for (key, (low, high)), label, value in zip(LIMITS.items(),
                       ("Requests in total", "Tokens per reply", "Seconds to wait"), (12, 256, 60)))
    return shell.page("/providers", "Compare models", f"""{shell.head("Which model answers best?",
    "Ask up to three models the same questions, then see exactly where they disagree. "
    "Studio prepares the run and shows the results. You start the run yourself, from a terminal.")}
<ol class="path">
<li><h2>Write the questions and right answers</h2>
<p><a href="/design">Write test cases</a> and keep only the Answering ones. Save <code>decisions.json</code>,
fill in what should happen, then choose Export expectations to get <code>expected.json</code>.</p></li>
<li><h2>Choose the models</h2>
<form action="/providers" method="post" autocomplete="off">{''.join(rows)}
<h3>Safety limits</h3><div class="caps">{controls}</div>
<p class="hint">Each question is one request per model. A run that would go over the total stops before sending anything.
Never type an API key here: it stays in your terminal.</p>
<button>Get the settings file</button><p role="alert" class="error" tabindex="-1"></p>
<div id="ready" tabindex="-1" role="region" aria-label="Settings file"></div></form></li>
<li><h2>Preview, then send</h2>
<p>Put the three files in one folder and run this there. It shows every question and where it would go, and sends nothing.</p>
<pre tabindex="0" aria-label="Command"><code>python -m ky_evals.providers decisions.json expected.json providers.json</code></pre>
<p>When it looks right, add <code>--send</code>. OpenAI and Anthropic may charge you for the requests.
For Ollama, check that the model runs on your computer.</p></li>
<li><h2>See who got it right</h2>
<label for="comparison-file">Results file (comparison.json)</label>
<input type="file" id="comparison-file" accept=".json,application/json">
<p id="file-status" class="hint" role="status">Your results appear here once you choose the file from step 3.</p>
<section id="scores" aria-label="Comparison results" tabindex="-1"></section></li></ol>""", "/providers.js")


def prepare(fields, download):
    names = {f"{key}{i}" for i in range(1, 4) for key in ("provider", "model")}
    if fields.keys() != names | LIMITS.keys():
        raise ValueError("Refresh the page and try again.")
    models = [dict(provider=fields[f"provider{i}"], model=fields[f"model{i}"].strip())
              for i in range(1, 4) if fields[f"model{i}"].strip()]
    if any(not fields[k].isascii() or not fields[k].isdigit() or len(fields[k]) > 4 for k in LIMITS):
        raise ValueError("Enter whole numbers for all three limits.")
    config = dict(schema_version=1, models=models, **{k: int(fields[k]) for k in LIMITS})
    validate(config)
    keys = sorted({KEYS[m["provider"]] for m in models if m["provider"] in KEYS})
    hint = ("For cloud runs set EVALS_ALLOW_REMOTE=1 and " + " and ".join(keys)
            + " in your environment." if keys else "Check that Ollama is running on port 11434.")
    return f'<div class="empty"><h3>Your settings are ready</h3><p>{hint}</p><p>{download("providers", config)}</p></div>'


SCRIPT = """
const form = document.querySelector("form");
const ready = document.querySelector("#ready");
const warning = document.querySelector("[role=alert]");
let revision = 0;
form.oninput = () => {
  revision++;
  ready.replaceChildren();
  warning.textContent = "";
};
form.onsubmit = async event => {
  event.preventDefault();
  form.oninput();
  const current = revision;
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const res = await fetch(form.action, {method:"POST", body:new URLSearchParams(new FormData(form))});
    const body = await res.text();
    if (current !== revision) return;
    if (res.ok) {
      ready.innerHTML = body;
      ready.querySelector("a").focus();
    } else {
      warning.textContent = body;
      warning.focus();
    }
  } catch {
    if (current === revision) warning.textContent = "Studio is not responding. Make sure it is still running, then try again.";
  } finally { button.disabled = false; }
};
"""

SCRIPT += """
const picker = document.querySelector("#comparison-file");
const scores = document.querySelector("#scores");
const message = document.querySelector("#file-status");
let selection = 0;
picker.onchange = async () => {
  const active = ++selection;
  const file = picker.files[0];
  scores.replaceChildren();
  message.textContent = "";
  if (!file) return;
  if (file.size > 8388608) {
    message.textContent = "Choose a file of up to 8 MB.";
    return;
  }
  message.textContent = "Checking results…";
  try {
    const body = new URLSearchParams({report:await file.text()});
    if (selection !== active) return;
    const response = await fetch("/comparison", {method:"POST", body});
    const html = await response.text();
    if (selection !== active) return;
    if (!response.ok) {
      message.textContent = html;
      return;
    }
    message.textContent = "Results loaded.";
    scores.innerHTML = html;
    scores.focus();
  } catch {
    if (selection === active) message.textContent = "Studio could not read that file. Make sure Studio is still running, then try again.";
  }
};
"""
