"""Shared page shell and the turn track that every Studio page draws with."""
from html import escape
from pathlib import Path

ASSETS = {"/studio.css": "text/css; charset=utf-8", "/geist.woff2": "font/woff2",
          "/geist-mono.woff2": "font/woff2"}
ICONS = {
    "ok": "M3.5 8.5l3 3 6-7", "bad": "M4 4l8 8M12 4l-8 8", "slow": "M8 4.8V8l2.2 1.4M14 8A6 6 0 1 1 2 8a6 6 0 0 1 12 0",
    "known": "M4 8h8", "none": "M4 8h8", "arrow": "M3 8h10M9 4l4 4-4 4", "down": "M8 2.5v8M4.5 7.5L8 11l3.5-3.5M3 13.5h10",
    "home": "M2.5 7.5L8 3l5.5 4.5M4 6.5V13h8V6.5", "demo": "M5 3.5v9l7-4.5z",
    "gate": "M12.5 2.5v11M2 8h7M6.5 5.5L9 8l-2.5 2.5", "cases": "M3 4h1M3 8h1M3 12h1M6.5 4H13M6.5 8H13M6.5 12H13",
    "models": "M3.5 13V8M8 13V3M12.5 13V6", "grader": "M8 2.5v11M4.5 13.5h7M3 5h10M3 5L1.5 9h3zM13 5l-1.5 4h3z",
}
# route, icon, words hidden on phones, name
MENU = (("/dashboard", "home", "", "Home"), ("/try", "demo", "", "Demo"),
        ("/", "gate", "", "Release"), ("/design", "cases", "Test ", "cases"),
        ("/providers", "models", "Compare ", "models"), ("/calibrate", "grader", "Check ", "grader"))
STATES = dict(ok="passed", bad="failed", slow="too slow", known="failed before too")


def asset(path):
    return Path(__file__).with_name("static").joinpath(path[1:]).read_bytes()


def icon(name):
    return f'<svg class="i" viewBox="0 0 16 16" aria-hidden="true"><path d="{ICONS[name]}"/></svg>'


def page(active, title, content, script=""):
    here = {active: ' aria-current="page"'}
    links = "".join(
        f'<a href="{url}"{here.get(url, "")}>{icon(mark)}'
        f'<span>{f"<i>{extra}</i>" if extra else ""}{name}</span></a>'
        for url, mark, extra, name in MENU)
    target = "#tools" if active == "/dashboard" else "#main"
    code = f'<script defer src="{script}"></script>' if script else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Evals Studio</title><link rel="stylesheet" href="/studio.css">{code}</head><body>
<a class="skip" href="{target}">Skip to {'the tools' if target == '#tools' else 'content'}</a>
<header class="side"><a class="brand" href="/dashboard"><svg viewBox="0 0 34 20" aria-hidden="true">
<path d="M2 10h20"/><circle cx="9" cy="10" r="4.5"/><path class="bar" d="M28 1v18"/></svg><b>Evals</b> Studio</a>
<nav aria-label="Studio">{links}</nav>
<p class="local">Runs only on this computer. It never calls a model or uploads your files.</p></header>
<main id="main" tabindex="-1">{content}</main></body></html>"""


def head(title, text, extra=""):
    return f'<header class="top"><h1>{title}</h1><p>{text}</p>{extra}</header>'


def problem(active, title, message, link, label):
    """A full page for errors that would otherwise replace the page with bare text."""
    return page(active, title, f"""{head(title, "Nothing was saved or changed.")}
<div class="notice" role="alert">{icon('bad')}<p>{message}</p></div>
<p><a class="button" href="{link}">{label}</a></p>""")


def line(name, stops, badge=""):
    """One conversation or check. Each stop is (state, label)."""
    items = "".join(f'<li data-state="{state}"><b>{icon(state)}</b><span>{label}'
                    f'<span class="vh"> {STATES[state]}</span></span></li>' for state, label in stops)
    return (f'<div class="line"><p>{escape(name)}{f"<small>{badge}</small>" if badge else ""}</p>'
            f'<ol>{items}</ol></div>')


def stage(passed, title, lede, lines, kicker="", extra="", level="h2"):
    """The verdict: every line runs to one gate, which is either open or shut."""
    return f"""<div class="stage" data-gate="{'open' if passed else 'shut'}">
{f'<p class="kicker">{kicker}</p>' if kicker else ''}
<{level} class="verdict"><b>{icon('ok' if passed else 'bad')}</b>{title}</{level}><p class="lede">{lede}</p>
<div class="track"><div class="lines">{lines}</div><div class="gate" aria-hidden="true"><i></i></div></div>{extra}</div>"""


def steps(names, current):
    state = [' class="done"'] * (current - 1) + [' aria-current="step"'] + [""] * (len(names) - current)
    items = "".join(f"<li{mark}>{name}</li>" for mark, name in zip(state, names))
    return f'<ol class="steps" aria-label="Progress">{items}</ol>'
