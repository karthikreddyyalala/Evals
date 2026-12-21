"""Explore recorded conversation runs in a self-contained HTML report."""
import argparse
from html import escape
from pathlib import Path
import sys

from .conversations import _load, demo, history

HEAD = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Conversation history | Evals</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f6f0;color:#162c32;
font:16px/1.55 system-ui;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{max-width:920px;margin:auto;padding:6vw 4vw}
small,b{font:600 14px monospace;letter-spacing:.05em}
h1{font-size:clamp(2rem,6vw,4rem);letter-spacing:-.055em;line-height:1.1;margin:.35em 0}
details{background:white;border-top:1px solid #cdd6d4;padding:1.2em}
summary{cursor:pointer}summary:hover,summary:focus-visible{color:#075ba1}
strong{color:#006854}.fail{color:#a33218}
meter{width:100%;height:1em;display:block;margin:.6em 0}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:1rem}
h2{font-size:1rem;margin:1em 0 .3em}ul{margin:0;padding-left:1.2em}
@media(prefers-reduced-motion:no-preference){details[open] section{animation:reveal .2s ease-out}
@keyframes reveal{from{opacity:0;transform:translateY(-4px)}}}
</style><main><small>EVALS / CONVERSATIONS</small><h1>Release history</h1>
<p>Newest first. Expand a run to inspect failed turns and group results.</p>"""


def _panel(entry, latest):
    report = entry["report"]
    total = report["total"]
    passed = total - len(report["failed"])
    usage = report["usage"]
    dollars, fraction = divmod(usage["cost_microusd"], 1_000_000)
    tokens = usage["input_tokens"] + usage["output_tokens"]
    changes = []
    for field, label in (("regressions", "new"), ("persistent_failures", "persistent"),
                         ("recoveries", "recovered")):
        ids = entry.get(field, [])
        if ids:
            changes.append(f"<li>{len(ids)} {label} — {escape(', '.join(ids))}</li>")
    groups = "".join(f'<li>{escape(key)} · {g["passed"]}/{g["total"]} passed</li>'
                     for key, g in sorted(report["groups"].items()))
    issues = "".join(f'<li>{escape(i["id"])} · Turn {i["turn"]} · '
                     f'{escape(", ".join(i["rules"]).replace("_", " "))}</li>'
                     for i in report["issues"])
    fallback = "Baseline" if entry["run"] == 1 else "No failures or recoveries"
    return f"""<details{' open' if latest else ''}><summary>
    <b>RUN {entry['run']:02d}</b> · <strong class="{'fail' if issues else 'pass'}">
    {passed} of {total} passed</strong>
    <meter aria-label="Sessions passed" min="0" max="{total}" value="{passed}"></meter>
    {usage['p95_ms']} ms p95 · {tokens:,} tokens · ${dollars}.{fraction:06d}</summary>
    <section><div><h2>Changes</h2><ul>{''.join(changes) or f'<li>{fallback}</li>'}</ul></div>
    <div><h2>Failed turns</h2><ul>{issues or '<li>None</li>'}</ul></div>
    <div><h2>Groups</h2><ul>{groups}</ul></div></section></details>"""


def _page(entries):
    panels = (_panel(e, e is entries[-1]) for e in reversed(entries))
    return HEAD + "".join(panels) + "</main></html>"


def render(runs):
    return _page(history(runs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("files", nargs="*", type=Path, help="JSON runs, oldest first")
    args = parser.parse_args()
    if args.demo and args.files:
        parser.error("choose --demo or supply files")
    try:
        runs = [demo(), demo(True)] if args.demo else (_load(p.read_bytes()) for p in args.files)
        entries = history(runs)
        sys.stdout.buffer.write(_page(entries).encode("utf-8"))
        return int(bool(entries[-1]["report"]["failed"]))
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
