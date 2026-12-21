"""Local provider configuration. The studio never dispatches model requests."""
from .providers import ENDPOINTS, KEYS, LIMITS, validate


def page(style):
    rows = []
    for i, default in enumerate(ENDPOINTS, 1):
        options = "".join(f'<option value="{p}" {"selected" if p == default else ""}>{label}</option>'
                          for p, label in zip(ENDPOINTS, ("OpenAI", "Anthropic", "Ollama")))
        rows.append(f"""<div class="pair"><label>Provider {i}<select name="provider{i}">{options}</select></label>
            <label>Model ID {i}<input name="model{i}" maxlength="128" spellcheck="false"
            placeholder="Leave blank to skip"></label></div>""")
    controls = "".join(f'<label>{label}<input type="number" name="{key}" required min="{low}" '
                       f'max="{high}" value="{value}"></label>'
                       for (key, (low, high)), label, value in zip(LIMITS.items(),
                       ("Requests total", "Tokens per reply", "Timeout (s)"), (12, 256, 60)))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Compare models · Evals</title><style>{style}
    main{{grid-template-columns:minmax(0,1.2fr) minmax(0,1fr)}}
    header a{{color:#bcfda4}}.pair,.caps{{display:grid;gap:12px;grid-template-columns:2fr 3fr}}
    .caps{{grid-template-columns:repeat(3,1fr)}}label,form{{min-width:0}}
    input,select{{min-height:44px}}.pair{{border-bottom:1px solid #dae0dd}}
    form h2:last-of-type{{margin-top:24px}}code{{display:block;background:#102f32;color:#bcfda4;
    padding:16px;border-radius:8px}}#ready:not(:empty){{padding:16px;background:#e0f6df;margin-top:16px}}
    #ready a{{display:block;padding:12px 0}}@media(max-width:520px){{.pair,.caps{{display:block}}}}
    #scores{{grid-column:1/-1}}.comparison{{overflow:auto;background:white;border-radius:10px}}
    .comparison table{{border-collapse:collapse;width:100%;text-align:left}}
    .comparison td,.comparison th,.comparison caption{{padding:14px;border-bottom:1px solid #dae0dd}}
    .comparison thead{{background:#143f39;color:white}}.comparison .different{{background:#fff0cd}}
    .comparison th{{min-width:120px;max-width:260px}}.comparison td{{white-space:nowrap}}
    </style><script defer src="/providers.js"></script></head>
    <body><header><i></i><a href="/dashboard">Overview</a> / Compare models<span>Offline setup</span></header>
    <main><form action="/providers" method="post" autocomplete="off">
    <h2>01 · Choose up to three models</h2>
    <p>Enter model IDs only. Leave unused rows empty. Keep API keys in your terminal.</p>
    {''.join(rows)}<h2>02 · Set limits</h2>{'<div class="caps">'+controls+'</div>'}
    <p>Each accepted prompt uses one request per model. Runs over the limit stop before sending.</p>
    <button>Prepare configuration ↓</button><p role="alert" tabindex="-1"></p>
    <section id="ready" tabindex="-1" aria-label="Configuration download"></section></form>
    <section><small>Answer evaluation / Exact match</small><h1>Compare models</h1>
    <p>Run the same prompts against each model. Compare exact matches, latency and token counts.</p>
    <h2>Start with reviewed answers</h2>
    <p><a href="/design">Design scenarios</a> and accept only answer cases. Save decisions.json,
    fill in the expected answers and choose Export expectations.</p>
    <h2>Preview before sending</h2>
    <p>Save providers.json beside the other two files. From that folder, run this offline preview
    with Evals installed.</p>
    <code>python -m ky_evals.providers decisions.json expected.json providers.json</code>
    <p>Check every prompt and destination. Append <strong style="display:inline;font:inherit">--send</strong>
    only when ready. Cloud requests may cost money. Verify Ollama uses a local model.</p>
    <h2>Already have a report?</h2>
    <label for="comparison-file">Open comparison.json</label>
    <input type="file" id="comparison-file" accept=".json,application/json">
    <p id="file-status" role="status"></p></section>
    <section id="scores" aria-label="Comparison results" tabindex="-1"></section></main></body></html>"""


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
            + " in your environment." if keys else "Check Ollama is running on port 11434.")
    return f'<div class="report">{download("providers", config)}{hint}</div>'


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
    if (current === revision) warning.textContent = "Reconnect to the studio and try again.";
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
    message.textContent = "Choose a file smaller than 8 MiB.";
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
    message.textContent = "Report loaded.";
    scores.innerHTML = html;
    scores.focus();
  } catch {
    if (selection === active) message.textContent = "Check the file and your Studio connection.";
  }
};
"""
