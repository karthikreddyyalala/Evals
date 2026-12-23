"""Local conversation release studio. Run python -m ky_evals.studio."""
import argparse
import base64
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from socketserver import TCPServer
from urllib.parse import parse_qsl

from .conversation_gate import decide
from . import comparison_view, dashboard_ui, designer_ui, run_ui, provider_ui, calibration_ui, calibration_results
from .conversations import _load, audit, demo

DEFAULTS = dict(max_failed_sessions=0, max_p95_ms=500, max_cost_microusd=1000, max_tokens=500)
LABELS = dict(max_failed_sessions="Failed sessions", max_p95_ms="P95 latency (ms)",
              max_cost_microusd="Cost (µUSD)", max_tokens="Total tokens")
RULES = dict(calls="Tool sequence", state="State mismatch", forbidden_tool="Forbidden tool",
             critical_session="Critical session", new_failure="New failure")
MODES = dict(refund="Forbidden refund", slow="Slow response", clean="Clean run", custom="My recordings")
MAX_BYTES = 8 * 1024 * 1024


def experiment(fields):
    if fields.keys() != {*DEFAULTS, "mode", "critical", "baseline", "candidate"}:
        raise ValueError("unexpected form fields")
    mode = fields["mode"]
    if mode not in MODES:
        raise ValueError("unknown experiment")
    if mode == "custom":
        before, after = (_load(fields[k].encode()) for k in ("baseline", "candidate"))
    else:
        before, after = demo(), demo(mode == "refund")
        if mode == "slow":
            after[0]["turns"][1]["latency_ms"] = 840
    policy = dict(schema_version=1, critical_ids=_load(fields["critical"].encode()))
    for key in DEFAULTS:
        if not fields[key].isascii() or not fields[key].isdecimal():
            raise ValueError("invalid limit")
        policy[key] = int(fields[key])
    return decide(before, after, policy), audit(after)


def _download(name, obj):
    payload = base64.b64encode(json.dumps(obj, indent=2, sort_keys=True).encode()).decode()
    return f'<a download="{name}.json" href="data:application/json;base64,{payload}">↓ {name}.json</a>'


def _reason(item):
    key = item["rule"]
    if key in LABELS:
        return f'{LABELS[key]} · {item["actual"]:,} exceeds {item["limit"]:,}'
    parts = [RULES[key], escape(item["id"])]
    if "turn" in item:
        parts.append(f'Turn {item["turn"]}')
    if "check" in item:
        parts.append(RULES[item["check"]])
    return " · ".join(parts)


def results(fields):
    decision, report = experiment(fields)
    passed = decision["decision"] == "pass"
    count = report["total"] - len(report["failed"])
    usage, delta = report["usage"], decision["usage_delta"]
    metrics = [
        ("Sessions passed", f'{count} / {report["total"]}', len(decision["recoveries"])-len(decision["regressions"])),
        ("P95 · ms", usage["p95_ms"], delta["p95_ms"]),
        ("Cost · µUSD", usage["cost_microusd"], delta["cost_microusd"]),
        ("Tokens", usage["input_tokens"] + usage["output_tokens"], delta["input_tokens"] + delta["output_tokens"]),
    ]
    cards = "".join(f'<div>{name}<strong>{value}</strong><small>{change:+,} vs baseline</small></div>'
                    for name, value, change in metrics)
    reasons = "".join(f"<li>{_reason(v)}</li>" for v in decision["violations"])
    issues = {}
    for item in report["issues"]:
        rules = " · ".join(RULES[r] for r in item["rules"])
        issues.setdefault(item["id"], []).append(f'<li>Turn {item["turn"]} — {rules}</li>')
    sessions = []
    for label, key in (("New failure", "regressions"), ("Still failing", "persistent_failures"),
                       ("Recovered", "recoveries")):
        for name in decision[key]:
            lines = "".join(issues.get(name, ["<li>All turns passed this run.</li>"]))
            sessions.append(f'<details open><summary>{escape(name)} <b>{label}</b></summary><ul>{lines}</ul></details>')
    groups = "".join(f'<div>{escape(name)} <b>{g["passed"]} / {g["total"]}</b>'
                     f'<meter aria-label="Passed sessions" max="{g["total"]}" value="{g["passed"]}"></meter></div>'
                     for name, g in sorted(report["groups"].items()))
    return f"""<div class="report">
    <small>{MODES[fields['mode']]} / {usage['turns']} turns</small>
    <h1 class="{'ok' if passed else 'stop'}">Release {'passed' if passed else 'blocked'}</h1>
    <div class="metrics">{cards}</div>
    <h2>Policy checks</h2><ul>{reasons or '<li>All limits and mandatory checks passed.</li>'}</ul>
    <h2>Session changes</h2>{''.join(sessions) or '<p>All sessions passed both runs.</p>'}
    <h2>Passes by group</h2><div class="groups">{groups}</div>
    <footer>{_download('decision', decision)} {_download('policy', decision['policy'])}</footer></div>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body):
        raw = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'self'")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _local(self):
        return self.headers.get_all("Host") == [f"127.0.0.1:{self.server.server_port}"]

    def do_GET(self):
        if not self._local():
            return self._send(403, "Local access only")
        if self.path == "/dashboard":
            return self._send(200, dashboard_ui.page(STYLE))
        if self.path == "/calibrate":
            return self._send(200, calibration_ui.page(STYLE))
        if self.path == "/providers":
            return self._send(200, provider_ui.page(STYLE))
        if self.path == "/try":
            return self._send(200, designer_ui.example_page(STYLE, _download))
        if self.path == "/design":
            return self._send(200, designer_ui.page(STYLE))
        if self.path in ("/studio.js", "/review.js", "/providers.js", "/calibrate.js"):
            data = {"/studio.js": SCRIPT, "/review.js": designer_ui.SCRIPT + run_ui.SCRIPT,
                    "/providers.js": provider_ui.SCRIPT, "/calibrate.js": calibration_ui.SCRIPT}[self.path].encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(data)
        if self.path != "/":
            return self._send(404, "Unknown page")
        self._send(200, page())

    def do_POST(self):
        if not self._local() or self.headers.get_all("Origin") != ["http://" + self.headers["Host"]]:
            return self._send(403, "Local access only")
        if self.path not in ("/", "/draft", "/review", "/run", "/providers", "/calibrate", "/comparison") or self.headers.get_content_type() != "application/x-www-form-urlencoded":
            return self._send(400, "Expected a studio form")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) > 1 or self.headers.get_all("Transfer-Encoding"):
            return self._send(400, "Ambiguous request framing")
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 <= length <= MAX_BYTES:
                return self._send(413, "Use smaller recordings. Encoded request limit is 8 MiB.")
            pairs = parse_qsl(self.rfile.read(length).decode(), keep_blank_values=True,
                              strict_parsing=True, errors="strict", max_num_fields={"/review": 82, "/run": 56, "/providers": 9}.get(self.path, 8))
            fields = dict(pairs)
            if len(fields) != len(pairs):
                raise ValueError("duplicate fields")
            if self.path == "/":
                body = results(fields)
            elif self.path == "/comparison":
                if fields.keys() != {"report"}:
                    raise ValueError("Expected one report")
                body = comparison_view.render(_load(fields["report"].encode()))
            elif self.path == "/calibrate":
                body = calibration_results.render(fields, _download)
            elif self.path == "/providers":
                try:
                    body = provider_ui.prepare(fields, _download)
                except ValueError as exc:
                    return self._send(400, escape(str(exc)))
            elif self.path == "/run":
                body = run_ui.execute(fields, _download)
            else:
                body = designer_ui.submit(self.path, fields, STYLE, _download)
            body.encode("utf-8")
        except run_ui.FieldError as exc:
            return self._send(400, str(exc))
        except (ValueError, RecursionError, OverflowError):
            if self.path == "/comparison":
                return self._send(400, "Choose a complete comparison.json from one provider run.")
            if self.path == "/calibrate":
                return self._send(400, "Check the completed semantic report and use labels exported from that same run.")
            if self.path == "/run":
                return self._send(400, "Invalid review. Open the approved set and check its case IDs.")
            if self.path != "/":
                return self._send(400, designer_ui.error(self.path))
            return self._send(400, "Check limits, critical IDs and matching conversation contracts.")
        self._send(200, body)


class LoopbackHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # HTTPServer normally calls socket.getfqdn(), which can block on
        # reverse DNS. This local-only server already knows its address.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def server(port):
    return LoopbackHTTPServer(("127.0.0.1", port), Handler)


STYLE = """
*{box-sizing:border-box}body{margin:0;color:#172f32;background:#f5f5ee;
font:16px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}
header{flex-wrap:wrap;padding:18px 5vw;background:#102f32;color:#fff;display:flex;align-items:center;gap:14px}
header span{margin-left:auto;color:#b2f6c4}header i{display:block;width:25px;height:24px;
background:repeating-linear-gradient(90deg,#bcfda4 0 5px,transparent 5px 9px);transform:skew(-16deg)}
main{max-width:1220px;padding:40px 4vw;margin:auto;display:grid;grid-template-columns:280px minmax(0,1fr);gap:5vw}
form{align-self:start;background:white;border:1px solid #dae0dd;padding:22px;border-radius:12px}
label{display:block;font-size:14px;font-weight:550;margin:12px 0}
input,select,button{display:block;width:100%;margin-top:5px;border:1px solid #adbcb5;
border-radius:6px;font:inherit;padding:9px;background:#fff;color:inherit}
button{background:#143f39;color:white;padding:12px;font-weight:650;cursor:pointer;margin-top:20px}
button:hover{background:#21604f}button:disabled{opacity:.6}
:focus-visible{outline:3px solid #0872a8;outline-offset:3px}
small,header span{font:600 12px/1.6 ui-monospace,monospace;letter-spacing:.06em;text-transform:uppercase}
h1{font-size:clamp(2.1rem,5vw,4rem);letter-spacing:-.06em;line-height:1.08;margin:12px 0 28px}
h2{font-size:18px;letter-spacing:-.03em;margin:26px 0 8px}form h2{margin:0}
.stop,[role=alert]{color:#a13823}.ok,a{color:#006148}
.metrics,.groups{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.metrics{grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;background:#d5ded8;border:1px solid #d5ded8}
.metrics div{background:#fff;padding:14px 10px;color:#506361;font-size:14px}
strong{display:block;color:#132f30;font-size:clamp(20px,2.4vw,32px);letter-spacing:-.04em}
.metrics small{font-size:11px;text-transform:none;letter-spacing:0}
section{min-width:0;overflow-wrap:anywhere}summary{cursor:pointer}b{float:right;font-size:14px}
details{background:white;padding:16px;border-left:3px solid #347561;margin:6px 0}
ul{padding-left:22px;margin:8px 0 0}li{padding:4px 0}li::marker{color:#6a8377}
meter{display:block;width:100%;height:16px}footer{display:flex;gap:20px;flex-wrap:wrap;margin:32px 0}
form p{font-size:13px;color:#475c59;margin:10px 0 0}a{font-weight:600}
@media(max-width:980px){.metrics{grid-template-columns:1fr 1fr}}
@media(max-width:750px){main{display:block;padding:24px 5vw}form{margin-bottom:24px}
.limits{display:grid;grid-template-columns:1fr 1fr;gap:0 10px}.limits label{min-width:0}
header span{display:none}header{gap:8px}input,button,select{font-size:16px;min-height:44px}.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(prefers-reduced-motion:no-preference){.report,details[open] ul{animation:enter .25s ease-out}
button{transition:background .18s}@keyframes enter{from{opacity:0;transform:translateY(6px)}}}
"""

SCRIPT = """
const form = document.querySelector('form');
const mode = form.elements.mode;
const files = document.querySelector('#files');
const report = document.querySelector('section');
const statusLine = document.querySelector('#status');
const submit = document.querySelector('button');
let revision = 0;
function changed() {
  revision++;
  files.hidden = mode.value !== 'custom';
  for (const file of files.querySelectorAll('input')) file.required = !files.hidden;
  report.replaceChildren();
  statusLine.textContent = 'Settings changed. Run the evaluation to refresh results.';
}
form.oninput = changed;
form.onreset = () => queueMicrotask(changed);
form.onsubmit = async event => {
  event.preventDefault();
  const current = ++revision;
  submit.disabled = true;
  statusLine.textContent = 'Evaluating…';
  report.replaceChildren();
  try {
    const data = new URLSearchParams(new FormData(form));
    for (const key of ['baseline','candidate']) {
      const file = document.getElementById(key).files[0];
      if (!files.hidden && (!file || file.size > 8388608)) throw Error('Choose two files under 8 MiB each.');
      data.set(key, files.hidden ? '' : await file.text());
    }
    if (current !== revision) return;
    const response = await fetch('/', {method:'POST', body:data});
    const html = await response.text();
    if (current !== revision) return;
    if (!response.ok) throw Error(html);
    report.innerHTML = html;
    statusLine.textContent = '';
    report.focus();
  } catch (error) {
    if (current === revision) statusLine.textContent = error.message;
  } finally { submit.disabled = false; }
};
if (mode.value !== 'refund' || Array.from(form.querySelectorAll('input')).some(i => i.value !== i.defaultValue)) changed();
"""


def page():
    defaults = {k: str(n) for k, n in DEFAULTS.items()}
    fields = dict(defaults, mode="refund", critical="[]", baseline="", candidate="")
    options = "".join(f'<option value="{k}">{v}</option>' for k, v in MODES.items())
    limits = "".join(f'<label>{LABELS[k]}<input name="{k}" type="number" min="0" required value="{n}"></label>'
                     for k, n in DEFAULTS.items())
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Evals · Release studio</title><style>{STYLE}</style>
    <script defer src="/studio.js"></script></head><body>
    <header><i></i><a href="/dashboard" style="color:#bcfda4">Overview</a> / Release studio <a href="/design" style="color:#bcfda4">Design scenarios →</a><a href="/providers" style="color:#bcfda4">Compare models</a>
    <a href="/calibrate" style="color:#bcfda4">Calibrate judge</a><span>● Local only</span></header>
    <main><form method="post" autocomplete="off"><h2>Experiment</h2>
    <label>Scenario<select name="mode">{options}</select></label>
    <div hidden id="files"><label>Baseline JSON<input type="file" id="baseline" accept=".json"></label>
    <label>Candidate JSON<input type="file" id="candidate" accept=".json"></label></div>
    <h2>Release limits</h2><div class="limits">{limits}</div>
    <label>Critical IDs · JSON array<input name="critical" required value="[]"></label>
    <button type="submit">Run evaluation →</button>
    <p>One µUSD is one millionth of a dollar. New failures and forbidden actions always block release.</p>
    <noscript>Enable JavaScript to load recordings.</noscript></form>
    <div><div id="status" role="alert"></div><section aria-label="Evaluation result" tabindex="-1">
    {results(fields)}</section></div></main></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with server(args.port) as httpd:
        print(f"Open http://127.0.0.1:{httpd.server_port}/dashboard", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
