"""Offline entry points for the local evaluation studio."""

TOOLS = (
    ("/design", "Design scenarios", "Describe your app, review suggested tests and define expected results."),
    ("/providers", "Compare models", "Configure up to three models and preview the command to run them."),
    ("/calibrate", "Calibrate judge", "Compare a judge’s verdicts with human labels and inspect missed failures."),
    ("/", "Check a release", "Replay two conversation recordings and check for regressions, cost and latency."),
)

CSS = """
main{display:block;max-width:1120px;overflow-wrap:anywhere}
.intro{display:grid;grid-template-columns:1.2fr 1fr;gap:4vw;align-items:center;margin-bottom:36px}
p{margin:0;max-width:48ch;color:#425d5b}
.demo{background:#143f39;border-radius:14px;color:white;padding:clamp(22px,3vw,36px)}
.demo small{color:#bcfda4}.demo h2{font-size:26px;line-height:1.15;margin:16px 0 10px}
.demo p{color:#e1f3ee}.demo a{display:inline-block;background:#bcfda4;color:#143f39;
padding:13px 18px;border-radius:7px;margin-top:24px;text-decoration:none}
.demo a:hover{background:#deffd1}.demo a:focus-visible{outline-color:white}
nav{margin-top:12px;border-top:1px solid #a6bcb4}
nav a{display:grid;grid-template-columns:32px 1fr 2fr auto;align-items:center;gap:18px;
text-decoration:none;padding:21px 12px;border-bottom:1px solid #c1d1ca;color:inherit}
nav a:hover,nav a:focus-visible{background:#fff}
nav small{color:#466461}nav strong{font-size:21px}nav span{font-weight:400;color:#425d5b}
nav em{font:24px system-ui;color:#006148}
@media(max-width:750px){
.intro{grid-template-columns:1fr;gap:22px}h1{margin-bottom:14px}
nav a{grid-template-columns:1fr auto;gap:6px;padding:16px 6px}
nav small{display:none}nav span{grid-column:1}nav em{grid-area:1/2}}
@media(prefers-reduced-motion:no-preference){
.demo{animation:enter .3s ease-out}nav a,.demo a{transition:background .2s}
nav em{transition:transform .2s}nav a:is(:hover,:focus-visible) em{transform:translateX(4px)}}
"""


def page(style):
    links = "".join(
        f'<a href="{url}"><small aria-hidden="true">{index:02}</small><strong>{title}</strong>'
        f'<span>{description}</span><em aria-hidden="true">→</em></a>'
        for index, (url, title, description) in enumerate(TOOLS, 1)
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Evaluation dashboard · Evals</title><style>{style}{CSS}</style></head>
    <body><header><i aria-hidden="true"></i>Evals / Studio<span>Local workspace</span></header>
    <main><div class="intro"><section><small>Evaluation dashboard</small>
    <h1>What should your AI get right?</h1>
    <p>Start with a real user question. Check what your app retrieved, how it answered
    and which actions it took.</p></section>
    <section class="demo"><small>Fictional example · No API key</small>
    <h2>Catch a refund policy mistake</h2>
    <p>Run three checks, find the wrong return window and correct the answer. Run them again to verify the fix.</p>
    <a href="/try">Try the 2-minute demo <span aria-hidden="true">→</span></a></section></div>
    <h2 id="tools">Evaluation tools</h2><nav aria-labelledby="tools">{links}</nav>
    </main></body></html>"""
