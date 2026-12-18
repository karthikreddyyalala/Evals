"""Standalone retrieval comparison. All variable content is HTML text or numeric."""
from html import escape

_NAMES = {"precision": "Precision", "recall": "Recall", "rr": "RR", "ndcg": "nDCG"}

_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f6f5ed;color:#163631;font:16px/1.5 system-ui;overflow-wrap:anywhere}
main{width:min(1080px,92%);margin:3vw auto;padding-bottom:4rem}
header,section,aside{display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap}
header,small,code{font:600 13px/1.5 monospace}
header{letter-spacing:.11em;padding:1rem 0}
section{background:#113e39;color:white;padding:clamp(20px,4vw,48px);border-radius:20px;
background-image:radial-gradient(ellipse at top right,#21675b,transparent 65%)}
section>div{flex:3 1 280px}
h1{font:normal clamp(34px,5vw,62px)/1.08 Georgia,serif;letter-spacing:-.04em;margin:.4em 0}
h2{margin:2rem 0 .8rem;font-weight:600;letter-spacing:-.03em}
section small,strong{color:#d9fa94}strong{display:block;font-size:42px;line-height:1.25}
section>div+div{flex:1 1 156px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(223px,100%),1fr));gap:.75rem}
article,details{background:white;border:1px solid #d7ded4;border-radius:14px;padding:1.1rem;break-inside:avoid}
article b{font-size:19px}
.bar{height:8px;background:#edf1ed;border-radius:6px;overflow:hidden;margin:.3rem 0 .8rem}
i{display:block;height:100%;background:#92a1a7}
.green{background:#087a67}
span{font-variant-numeric:tabular-nums}
.up,.down{font-weight:650;color:#006858}
.down{color:#b63618}
details{margin:.6rem 0}
summary{cursor:pointer;font-weight:bold}
summary span{display:inline-block;margin-left:.75rem;font-size:.9rem}
table{width:100%;border-collapse:collapse;table-layout:fixed;margin:.8rem 0}
td,th{text-align:right;padding:.45rem .15rem;border-bottom:1px solid #dee6df;font-variant-numeric:tabular-nums}
th:first-child{text-align:left}
p{margin:.6rem 0}
code{display:block;padding:.4rem 0}
@media(max-width:540px){table{font-size:13px}details{padding:.8rem}}
@media print{section{background:none;color:black;padding:0}section small,strong{color:black}}
"""


def _delta(number):
    if not number:
        return "<span>Unchanged</span>"
    tone = "down" if number < 0 else "up"
    return f'<span class="{tone}">{number:+.3g}</span>'


def _card(means, metric, title):
    bars = ""
    for side, color in (("baseline", ""), ("candidate", "green")):
        value = means[side][metric]
        bars += (f"<aside>{side.title()}<span>{value:.3f}</span></aside>"
                 f'<div class="bar"><i class="{color}" style="width:{value:.3%}"></i></div>')
    return (f"<article><aside><b>{title}</b>{_delta(means['delta'][metric])}</aside>"
            f"{bars}</article>")


def _case(row, titles):
    base, new = row["baseline"], row["candidate"]
    label = escape(row["case_id"])
    if base["status"] != "ok":
        return f'<details><summary>{label}<span>{escape(base["status"])}</span></summary>Excluded from means.</details>'
    changes = []
    losses = []
    for metric, title in titles.items():
        a, b = base[metric], new[metric]
        if b < a:
            losses.append(title)
        changes.append(f"<tr><th>{title}</th><td>{a:.3f}</td><td>{b:.3f}</td><td>{_delta(b-a)}</td></tr>")
    badge = f'<span class="down">Regression · {", ".join(losses)}</span>' if losses else "<span>Scored</span>"
    evidence = ""
    for name, run in (("Baseline", base), ("Candidate", new)):
        hits = ", ".join(map(escape, run["hits"])) or "—"
        missing = ", ".join(map(escape, run["missing"])) or "—"
        evidence += f"<p><b>{name}</b> · Hits {hits} · Missing {missing}</p>"
    return (f'<details{" open" if losses else ""}><summary>{label}{badge}</summary>'
            "<table><thead><tr><th>Metric</th><th>Baseline</th><th>Candidate</th><th>Change</th></tr></thead>"
            f'<tbody>{"".join(changes)}</tbody></table>{evidence}</details>')


def render(report: dict) -> str:
    """Render a replay result without scripts, external resources or dependencies."""
    spec, means = report["plan"], report["means"]
    titles = {m: f"{_NAMES[m]}@{spec['k']:d}" for m in spec["metrics"]}
    cards = "".join(_card(means, m, ("M" if m == "rr" else "") + title)
                    for m, title in titles.items()) if means else "<p>No scored cases</p>"
    rows = "".join(_case(row, titles) for row in report["rows"])
    losses = set().union(*report["regressions"].values())
    hashes = "".join(f"<code>{escape(key)} · {escape(value)}</code>"
                     for key, value in sorted(report["sha256"].items()))
    rule = f'<p>Precision uses {escape(spec["precision_rule"])}.</p>' if "precision" in titles else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Retrieval comparison</title><style>{_STYLE}</style></head>
<body><main><header>KY / EVALS <small>RETRIEVAL REPORT · V{escape(report['version'])}</small></header>
<section><div><small>TOP {spec['k']:d} DOCUMENTS</small><h1>{escape(spec['goal'])}</h1>
{len(losses)} cases with lower scores · {report['total']-report['scored']:d} excluded</div>
<div><small>SCORING COVERAGE</small><strong>{report['coverage']:.1%}</strong>
{report['scored']:d} / {report['total']:d} cases scored</div></section>
<h2>Paired means</h2><div class="grid">{cards}</div>
<p>Change = candidate − baseline. Scores range from 0 to 1.</p>{rule}
<h2>Case evidence</h2>{rows}
<h2>Run details</h2><p>{escape(spec['requires'])}. {escape(spec['limits'])}.</p>
<details><summary>Input fingerprints · SHA-256</summary>{hashes}</details>
</main></body></html>"""
