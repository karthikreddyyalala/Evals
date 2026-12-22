"""Offline entry points for the local evaluation studio."""
from html import escape

from .run_ui import EXAMPLES

TOOLS = (
    ("/design", "Design scenarios", "Start with a user request or import a draft. Choose which cases to test."),
    ("/providers", "Compare models", "Set up a run or open comparison.json to see where models disagree."),
    ("/calibrate", "Calibrate judge", "Compare a judge’s verdicts with human labels and inspect missed failures."),
    ("/", "Check a release", "Replay two conversation recordings to compare failures, latency and cost."),
)

CSS = """
.skip{position:absolute;top:6px;left:5vw;padding:12px 20px;background:white;
transform:translateY(-150%);z-index:2}.skip:focus{transform:none}
main{display:block;max-width:1160px;overflow-wrap:anywhere}
.intro{display:grid;grid-template-columns:1.15fr 1fr;gap:5vw;align-items:center;margin-bottom:36px}
h1{text-wrap:balance;max-width:15ch;margin-bottom:18px}
p{margin:0;max-width:46ch;color:#425d5b}
.demo{background:#143f39;border-radius:16px;color:white;padding:clamp(20px,3vw,32px);
background-image:radial-gradient(ellipse at top right,#235c4f,transparent 68%)}
.demo small{color:#bcfda4}.demo h2{font-size:21px;line-height:1.25;margin:14px 0 12px}
.answer{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:4px 18px}
.answer strong{font-size:clamp(28px,3vw,38px);color:white}
.demo details{background:none;padding:0;border:none;border-block:1px solid #609786;margin:14px 0 20px}
.demo summary{min-height:48px;padding:12px 0;font-weight:600;color:#bcfda4}
.demo details p{color:#e1f3ee;padding:10px 0 18px}.demo details strong{color:#bcfda4}
.demo a{background:#bcfda4;color:#143f39;padding:13px 18px;border-radius:8px;display:flex;
align-items:center;justify-content:space-between;text-decoration:none;gap:8px}
.demo a:hover{background:#deffd1}.demo :focus-visible{outline-color:white}
#tools{scroll-margin-top:18px}
nav{margin-top:12px;border-top:1px solid #a6bcb4}
nav a{display:grid;grid-template-columns:32px 1fr 2fr auto;align-items:center;gap:18px;
text-decoration:none;padding:21px 12px;border-bottom:1px solid #c1d1ca;color:inherit}
nav a:hover,nav a:focus-visible{background:#fff}
nav small{color:#466461}nav strong{font-size:21px}nav span{font-weight:400;color:#425d5b}
nav em{font:24px system-ui;color:#006148}
@media(max-width:750px){
.intro{grid-template-columns:1fr;gap:22px}h1{max-width:none;margin-bottom:14px}
nav a{grid-template-columns:1fr auto;gap:6px;padding:16px 6px}
nav small{display:none}nav span{grid-column:1}nav em{grid-area:1/2}}
@media(prefers-reduced-motion:no-preference){
.demo,.demo details[open] .answer{animation:enter .24s ease-out}
nav a,.demo a{transition:background-color .18s}
nav em,.demo a span{transition:transform .18s}
nav a:is(:hover,:focus-visible) em,.demo a:is(:hover,:focus-visible) span{transform:translateX(4px)}}
"""


def page(style):
    expected, observed = map(escape, EXAMPLES["answers"])
    links = "".join(
        f'<a href="{url}"><small aria-hidden="true">{index:02}</small><strong>{title}</strong>'
        f'<span>{description}</span><em aria-hidden="true">→</em></a>'
        for index, (url, title, description) in enumerate(TOOLS, 1)
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Evaluation dashboard · Evals</title><style>{style}{CSS}</style></head>
    <body><a class="skip" href="#tools">Skip to evaluation tools</a>
    <header><i aria-hidden="true"></i>Evals / Studio<span>Local workspace</span></header>
    <main><div class="intro"><section><small>Evaluation dashboard</small>
    <h1>Would you ship this answer?</h1>
    <p>Check what your assistant retrieved, what it told the customer and whether
    it took the right action. Try all three checks without an API key.</p></section>
    <section class="demo"><small>Sample case · Returns</small>
    <h2>How long do I have to return my order?</h2>
    <div class="answer">Assistant answer<strong>{observed}</strong></div>
    <details><summary>Compare with the policy</summary>
    <div class="answer">Return window<strong>{expected}</strong></div>
    <p>The assistant gave the customer less time than the policy allows.
    Run the demo, correct the answer and rerun the checks.</p></details>
    <a href="/try">Try the 2-minute demo <span aria-hidden="true">→</span></a></section></div>
    <h2 id="tools" tabindex="-1">Evaluation tools</h2><nav aria-labelledby="tools">{links}</nav>
    </main></body></html>"""
