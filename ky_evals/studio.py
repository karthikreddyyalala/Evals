"""Local conversation release studio. Run python -m ky_evals.studio."""
import argparse
import base64
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from socketserver import TCPServer
from urllib.parse import parse_qsl

from .conversation_gate import decide
from . import shell, comparison_view, dashboard_ui, designer_ui, run_ui, provider_ui, calibration_ui, calibration_results
from .conversations import _load, audit, demo

DEFAULTS = dict(max_failed_sessions=0, max_p95_ms=500, max_cost_microusd=1000, max_tokens=500)
LABELS = dict(max_failed_sessions="Failed conversations", max_p95_ms="Reply time",
              max_cost_microusd="Total cost", max_tokens="Total tokens")
RULES = dict(calls=("Wrong steps", "The tool calls do not match the steps you approved."),
             state=("Wrong result", "The final data is not what you approved."),
             forbidden_tool=("Forbidden tool", "The assistant used a tool you do not allow. This always blocks a release."),
             critical_session=("Must-pass conversation failed", "You marked this conversation as one that has to pass."))
MODES = dict(refund=("Forbidden refund", "Breaks one of your rules"),
             slow=("Slow reply", "Right answer, too late"),
             clean=("Clean run", "Everything as approved"),
             custom=("My recordings", "Check two JSON files"))
MAX_BYTES = 8 * 1024 * 1024
SHOWN, DRAWN = 6, 100  # conversations drawn at once, and at most


def _evaluate(fields):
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
    return decide(before, after, policy), audit(after), after


def experiment(fields):
    return _evaluate(fields)[:2]


def _download(name, obj):
    payload = base64.b64encode(json.dumps(obj, indent=2, sort_keys=True).encode()).decode()
    return f'<a download="{name}.json" href="data:application/json;base64,{payload}">{shell.icon("down")}{name}.json</a>'


def _amount(key, value, sign=False):
    mark = ("-" if value < 0 else "+") if sign else ""
    value = abs(value) if sign else value
    if key == "max_cost_microusd":
        return f"{mark}${value // 10**6:,}.{value % 10**6:06}"
    return f"{mark}{value:,}" + (" ms" if key == "max_p95_ms" else "")


def _reason(item):
    key = item["rule"]
    if key in LABELS:
        return (f'<b>{LABELS[key]}</b> Measured {_amount(key, item["actual"])}. Your limit is '
                f'{_amount(key, item["limit"])}.')
    name, meaning = RULES[item.get("check", key)]
    where = f'Turn {item["turn"]} of ' if "turn" in item else ""
    new = " The version you trust did not do this." if key == "new_failure" else ""
    return f'<b>{name}</b> <span class="where">{where}{escape(item["id"])}</span> {meaning}{new}'


def _headline(decision, total):
    violations = decision["violations"]
    if not violations:
        failed = len(decision["failed"])
        if failed:
            return (f"No new problems. {failed} of {total} conversations failed before and still "
                    "fail, which your limits allow.")
        return "Every conversation did what you approved and stayed inside your limits."
    for rule, words in (("forbidden_tool", "The assistant used a tool it is not allowed to use, in"),
                        ("new_failure", "The assistant did something you did not approve, in"),
                        ("critical_session", "A conversation that must pass has failed:")):
        found = [v for v in violations if v["rule"] == rule]
        if found:
            where = f'turn {found[0]["turn"]} of ' if "turn" in found[0] else ""
            place = f'<strong>{where}{escape(found[0]["id"])}</strong>'
            others = len({(v["id"], v.get("turn")) for v in found}) - 1
            return f'{words} {place}{f", and {others} more" if others else ""}.'
    worst = violations[0]
    return (f'The answers were right, but <strong>{LABELS[worst["rule"]].lower()}</strong> went over your limit: '
            f'{_amount(worst["rule"], worst["actual"])} against {_amount(worst["rule"], worst["limit"])}.'
            if not decision["failed"] else _reason(worst))


def _stops(states):
    """Fold long runs of passing turns so a long conversation stays readable."""
    stops, start = [], None
    for turn, state in enumerate([*states, None], 1):
        if state == "ok" and len(states) > 8:
            start = start or turn
            continue
        if start:
            stops.append(("ok", f"Turn {start}" if turn - start == 1 else f"Turns {start} to {turn - 1}"))
            start = None
        if state:
            stops.append((state, f"Turn {turn}"))
    return stops


def _call(call, forbidden=()):
    args = ", ".join(f"{escape(str(k))}: {escape(str(v))}" for k, v in call["args"].items())
    start, end = ('<li class="bad">', "<b>Not allowed</b></li>") if call["tool"] in forbidden else ("<li>", "</li>")
    return f'{start}<code>{escape(call["tool"])}({args})</code>{end}'


def _replay(item, limit=None):
    """Show what was said and done. Only for the built-in samples: recordings may be confidential."""
    time = f'<li class="bad"><code>{item["latency_ms"]:,} ms</code><b>Limit {limit:,} ms</b></li>' if limit else ""
    return f"""<blockquote><small>Customer said</small>{escape(item["prompt"])}</blockquote>
<div class="versus"><div><small>You approved</small><ul>{"".join(map(_call, item["expected"]))}</ul></div>
<div><small>The assistant did</small><ul>{"".join(_call(c, item["forbidden"]) for c in item["actual"])}{time}</ul></div></div>"""


def _bar(key, value, limit, change):
    scale = max(value, limit, 1) * 115
    over = value > limit
    same = "Same as before" if not change else f"{_amount(key, change, True)} from before"
    return f"""<li{' class="over"' if over else ''}><p>{LABELS[key]} <strong>{_amount(key, value)}</strong></p>
<svg viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true"><rect class="bed" width="100" height="6"/>
<rect class="fill" width="{value * 10000 / scale:.2f}" height="6"/>
<rect class="mark" x="{limit * 10000 / scale:.2f}" width=".7" height="6"/></svg>
<p><small>{'Over' if over else 'Within'} your limit of {_amount(key, limit)}</small><small>{same}</small></p></li>"""


def _verdict(fields, brief=False):
    """The stage and everything needed to explain it."""
    decision, report, rows = _evaluate(fields)
    sample, violations = fields["mode"] != "custom", decision["violations"]
    critical = {v["id"] for v in violations if v["rule"] == "critical_session"}
    issues = {(i["id"], i["turn"]): i["rules"] for i in report["issues"]}
    blamed = {(v["id"], v["turn"]) for v in violations if "turn" in v}
    blamed |= {place for place in issues if place[0] in critical}
    slow = next((v["limit"] for v in violations if v["rule"] == "max_p95_ms"), None)
    drawn, causes = [], []
    for row in rows:
        states = []
        for item in row["turns"]:
            place = row["id"], item["turn"]
            state = ("bad" if place in blamed else "known" if place in issues else
                     "slow" if slow is not None and item["latency_ms"] > slow else "ok")
            states.append(state)
            if state in ("bad", "slow"):
                causes.append((state != "bad", place, item))
        badge = next((label for key, label in (("regressions", "New failure"),
                      ("persistent_failures", "Still failing"), ("recoveries", "Fixed since last version"))
                      if row["id"] in decision[key]), "")
        rank = min(("bad", "slow", "known", "ok").index(s) for s in states)
        drawn.append((rank, row["id"], shell.line(row["id"], _stops(states), badge)))
    drawn = [html for *_, html in sorted(drawn)]
    lines = "".join(drawn[:SHOWN])
    if len(drawn) > SHOWN:
        extra = len(drawn) - DRAWN
        note = f"<p>{extra:,} more are not drawn. Every blocking reason is listed below.</p>" if extra > 0 else ""
        lines += (f'<details class="more"><summary>{len(drawn) - SHOWN:,} more conversations</summary>'
                  f'{"".join(drawn[SHOWN:DRAWN])}{note}</details>')
    cause = ""
    if causes and not brief:
        late, (name, turn), item = min(causes, key=lambda c: c[:2])
        if sample:
            detail = _replay(item, slow if late else None)
        else:
            detail = (f'<p>This reply took {item["latency_ms"]:,} ms.</p>' if late else
                      "".join(f"<p><b>{RULES[r][0]}</b> {RULES[r][1]}</p>" for r in issues[name, turn]))
            detail += "<p>Open your recording at this turn to read it. Studio does not show recorded text.</p>"
        cause = (f'<div class="cause"><h3>{shell.icon("slow" if late else "bad")}What went wrong in turn {turn} of '
                 f'{escape(name)}</h3>{detail}</div>')
    count = report["total"]
    kicker = (f'{MODES[fields["mode"]][0]} · {count:,} conversation{"s" * (count != 1)}, '
              f'{report["usage"]["turns"]:,} turns')
    passed = decision["decision"] == "pass"
    view = shell.stage(passed, f'Release {"passed" if passed else "blocked"}', _headline(decision, count),
                       lines, kicker, cause)
    return decision, report, view


def results(fields):
    decision, report, view = _verdict(fields)
    usage, delta, policy = report["usage"], decision["usage_delta"], decision["policy"]
    measured = dict(
        max_failed_sessions=(len(report["failed"]), len(decision["regressions"]) - len(decision["recoveries"])),
        max_p95_ms=(usage["p95_ms"], delta["p95_ms"]),
        max_cost_microusd=(usage["cost_microusd"], delta["cost_microusd"]),
        max_tokens=(usage["input_tokens"] + usage["output_tokens"], delta["input_tokens"] + delta["output_tokens"]))
    bars = "".join(_bar(key, value, policy[key], change) for key, (value, change) in measured.items())
    reasons = [f"<li>{shell.icon('bad')}<p>{_reason(v)}</p></li>" for v in decision["violations"]]
    why = f'<h2>Why it was blocked</h2><ul class="why">{"".join(reasons[:SHOWN])}</ul>' if reasons else ""
    if len(reasons) > SHOWN:
        why += (f'<details><summary>{len(reasons) - SHOWN:,} more reasons</summary>'
                f'<ul class="why">{"".join(reasons[SHOWN:])}</ul></details>')
    groups = "".join(f'<li><p>{escape(name)} <strong>{g["passed"]:,} of {g["total"]:,} passed</strong></p>'
                     f'<meter aria-label="{escape(name)}: conversations passed" max="{g["total"]}" value="{g["passed"]}">'
                     '</meter></li>' for name, g in sorted(report["groups"].items()))
    return f"""{view}<div class="after"><div>{why}
<h2>Results by group</h2><ul class="groups">{groups}</ul></div>
<div><h2>Against your limits</h2><ul class="bars">{bars}</ul></div></div>
<div class="files"><h2>Keep the result</h2><p><code>decision.json</code> records this verdict.
<code>policy.json</code> holds your limits, so you can repeat the same check in CI.</p>
<p>{_download('decision', decision)} {_download('policy', policy)}</p></div>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body):
        raw = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; "
                         "font-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'self'")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _asset(self, kind, data):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _local(self):
        return self.headers.get_all("Host") == [f"127.0.0.1:{self.server.server_port}"]

    def do_GET(self):
        if not self._local():
            return self._send(403, "Local access only")
        if self.path == "/dashboard":
            return self._send(200, dashboard_ui.page(_verdict(SAMPLE, brief=True)[2]))
        if self.path == "/calibrate":
            return self._send(200, calibration_ui.page())
        if self.path == "/providers":
            return self._send(200, provider_ui.page())
        if self.path == "/try":
            return self._send(200, designer_ui.example_page(_download))
        if self.path == "/design":
            return self._send(200, designer_ui.page())
        if self.path in ("/studio.js", "/review.js", "/providers.js", "/calibrate.js"):
            return self._asset("text/javascript", {"/studio.js": SCRIPT, "/review.js": designer_ui.SCRIPT + run_ui.SCRIPT,
                    "/providers.js": provider_ui.SCRIPT, "/calibrate.js": calibration_ui.SCRIPT}[self.path].encode())
        if self.path in shell.ASSETS:
            return self._asset(shell.ASSETS[self.path], shell.asset(self.path))
        if self.path != "/":
            return self._send(404, shell.problem("", "Page not found", "There is no Studio page at this address.", "/dashboard", "Go to Home"))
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
                return self._send(413, "These files are too large. Studio accepts up to 8 MB at a time.")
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
                body = designer_ui.submit(self.path, fields, _download)
            body.encode("utf-8")
        except run_ui.FieldError as exc:
            return self._send(400, str(exc))
        except (ValueError, RecursionError, OverflowError):
            if self.path == "/comparison":
                return self._send(400, "This is not a complete comparison. Choose the comparison.json from one finished run.")
            if self.path == "/calibrate":
                return self._send(400, "These files do not belong together. Choose a finished grader report and marks made from that same report.")
            if self.path == "/run":
                return self._send(400, "These checks no longer match your saved choices. Go back to Test cases and start again.")
            if self.path != "/":
                return self._send(400, designer_ui.error(self.path))
            return self._send(400, "These could not be compared. Check that both files record the same "
                              "test conversations, every limit is a whole number of zero or more, and each must-pass "
                              "ID appears in the recordings.")
        self._send(200, body)


class LoopbackHTTPServer(ThreadingHTTPServer):
    # Each page loads its stylesheet, fonts and script at once. The default of 5 resets some.
    request_queue_size = 128

    def server_bind(self):
        # HTTPServer normally calls socket.getfqdn(), which can block on
        # reverse DNS. This local-only server already knows its address.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def server(port):
    return LoopbackHTTPServer(("127.0.0.1", port), Handler)


SCRIPT = """
const form = document.querySelector('#check');
const cost = document.querySelector('#cost');
const must = document.querySelector('#must');
const files = document.querySelector('#files');
const report = document.querySelector('#result');
const statusLine = document.querySelector('#status');
const submits = document.querySelectorAll('[type=submit]');
const waiting = document.querySelector('#waiting');
let revision = 0;
const mode = () => form.elements.mode.value;
function show(kind, title, words) {
  const view = waiting.content.cloneNode(true);
  view.querySelector('.stage').dataset.gate = kind;
  view.querySelector('.verdict').textContent = title;
  view.querySelector('.lede').textContent = words;
  if (kind === 'error') view.querySelector('.lede').setAttribute('role', 'alert');
  if (kind !== 'wait') view.querySelector('button').remove();
  report.replaceChildren(view);
}
function sync() {
  const dollars = Number(cost.value);
  form.elements.max_cost_microusd.value = cost.value.trim() === '' || dollars < 0 ? '' : String(Math.round(dollars * 1e6));
  const ids = must.value.trim();
  form.elements.critical.value = ids.startsWith('[') ? ids :
    JSON.stringify(ids.split(',').map(id => id.trim()).filter(Boolean));
}
function changed() {
  revision++;
  sync();
  statusLine.textContent = '';
  files.hidden = mode() !== 'custom';
  const chosen = ['baseline', 'candidate'].every(id => document.getElementById(id).files.length);
  if (!files.hidden && !chosen) show('empty', 'Add two recordings',
    'Choose the version you trust and the new version above. Studio compares them turn by turn.');
  else show('wait', 'Ready to check', 'Something changed, so the last result no longer applies.');
}
function reveal() {
  report.focus({preventScroll: true});
  report.scrollIntoView({block: 'start'});
}
async function check(focus) {
  sync();
  const current = ++revision;
  submits.forEach(b => b.disabled = true);
  statusLine.textContent = 'Checking…';
  show('busy', 'Checking…', 'Following each conversation turn by turn.');
  try {
    const data = new URLSearchParams(new FormData(form));
    for (const key of ['baseline','candidate']) {
      const file = document.getElementById(key).files[0];
      if (!files.hidden && (!file || file.size > 8388608)) throw Error('Choose two recordings of up to 8 MB each.');
      data.set(key, files.hidden ? '' : await file.text());
    }
    if (current !== revision) return;
    const response = await fetch('/', {method:'POST', body:data});
    const html = await response.text();
    if (current !== revision) return;
    if (!response.ok) throw Error(html);
    report.innerHTML = html;
    statusLine.textContent = focus ? '' : report.querySelector('.verdict').textContent;
    if (focus) reveal();
  } catch (error) {
    if (current !== revision) return;
    statusLine.textContent = '';
    show('error', 'Could not check', error instanceof TypeError ?
      'Studio is not responding. Make sure it is still running, then try again.' : error.message);
    if (focus) reveal();
  } finally { submits.forEach(b => b.disabled = false); }
}
document.addEventListener('input', event => {
  if (event.target.name === 'mode' && mode() !== 'custom') { files.hidden = true; check(false); }
  else changed();
});
form.onsubmit = event => { event.preventDefault(); check(true); };
form.addEventListener('invalid', event => {
  const box = event.target.closest('details');
  if (box) box.open = true;
}, true);
if (mode() !== 'refund' || Array.from(form.elements).some(i => i.type !== 'radio' && i.type !== 'hidden' && 'defaultValue' in i && i.value !== i.defaultValue)) changed();
"""

SAMPLE = dict({k: str(n) for k, n in DEFAULTS.items()}, mode="refund", critical="[]", baseline="", candidate="")


def page():
    options = "".join(f"""<label><input type="radio" name="mode" value="{k}" form="check"{' checked' * (k == 'refund')}>
<span><b>{name}</b><small>{about}</small></span></label>""" for k, (name, about) in MODES.items())
    return shell.page("/", "Release check", f"""{shell.head("Is this version safe to release?",
    "Studio compares recorded conversations from a new version of your AI assistant with the version you trust. "
    "If it did something you never approved, the gate stays shut.")}
<h2 id="pick">Try a sample, or check your own recordings</h2>
<div class="pick" role="radiogroup" aria-labelledby="pick">{options}</div>
<div id="files" class="pair" hidden><div><label for="baseline">The version you trust</label>
<input type="file" id="baseline" accept=".json" aria-describedby="files-help"></div>
<div><label for="candidate">The new version</label>
<input type="file" id="candidate" accept=".json" aria-describedby="files-help"></div>
<p id="files-help" class="hint">Two JSON recordings of the same test conversations.</p>
<button type="submit" form="check">Check my recordings</button></div>
<div class="bench"><div><p id="status" class="vh" role="status"></p>
<section id="result" aria-label="Verdict" tabindex="-1">{results(SAMPLE)}</section></div>
<form method="post" id="check" autocomplete="off"><h2>Your limits</h2>
<p class="hint">Going over any of these blocks the release.</p>
<label for="failed">Conversations allowed to fail</label>
<input id="failed" name="max_failed_sessions" type="number" min="0" required value="{DEFAULTS['max_failed_sessions']}">
<label for="speed">Slowest reply time, in ms</label>
<input id="speed" name="max_p95_ms" type="number" min="0" required value="{DEFAULTS['max_p95_ms']}" aria-describedby="speed-help">
<p id="speed-help" class="hint">Measured at p95: 95 of every 100 replies must be at least this fast.</p>
<label for="cost">Total cost, in dollars</label>
<input id="cost" type="number" min="0" step="0.000001" required value="{DEFAULTS['max_cost_microusd'] / 10**6}">
<input type="hidden" name="max_cost_microusd" value="{DEFAULTS['max_cost_microusd']}">
<label for="tokens">Total tokens</label>
<input id="tokens" name="max_tokens" type="number" min="0" required value="{DEFAULTS['max_tokens']}" aria-describedby="token-help">
<p id="token-help" class="hint">Tokens are the word pieces a model reads and writes.</p>
<label for="must">Must-pass conversations</label>
<input id="must" spellcheck="false" placeholder="refund-a, refund-b" aria-describedby="must-help">
<p id="must-help" class="hint">Optional. IDs separated by commas. If one fails, the release is blocked.</p>
<input type="hidden" name="critical" value="[]">
<button type="submit">Check again</button>
<p class="hint">New mistakes and forbidden tools always block, whatever the limits.</p>
<noscript><p>Turn on JavaScript to check your own recordings.</p></noscript></form></div>
<template id="waiting"><div class="stage" data-gate="wait"><h2 class="verdict"></h2><p class="lede"></p>
<button type="submit" form="check">Run the check</button>
<div class="track"><div class="lines"><div class="line"><ol><li data-state="none"></li><li data-state="none"></li>
<li data-state="none"></li></ol></div></div><div class="gate" aria-hidden="true"><i></i></div></div></div></template>""", "/studio.js")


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
