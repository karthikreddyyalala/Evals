"""Render a self-contained, local analysis dashboard from recorded eval results."""

import argparse
import base64
import hashlib
import json
import re
import sys
from html import escape
from pathlib import Path
from statistics import fmean

from .metrics import _check_ids
from .registry import METRICS

_NAMES = {"precision": "Precision", "recall": "Recall", "rr": "MRR", "ndcg": "nDCG"}
_STATUSES = ("ok", "insufficient_evidence", "unanswerable")
_STATES = ("regression", "improvement", "unchanged", "excluded")
_VERDICTS = ("pass", "fail", "abstain")

_SCRIPT = """(() => {
  function setup(prefix, attribute) {
    const search = document.getElementById(prefix + '-search');
    const filter = document.getElementById(prefix + '-filter');
    const count = document.getElementById(prefix + '-count');
    if (!search || !filter || !count) return;
    const items = Array.from(document.querySelectorAll('[' + attribute + ']'));
    function update() {
      const term = search.value.trim().toLowerCase();
      let visible = 0;
      for (const item of items) {
        const matches = (filter.value === 'all' || item.getAttribute(attribute) === filter.value)
          && item.textContent.toLowerCase().includes(term);
        item.hidden = !matches;
        if (matches) visible++;
      }
      count.textContent = visible + ' of ' + items.length + ' shown';
    }
    search.addEventListener('input', update);
    filter.addEventListener('change', update);
    update();
  }
  setup('case', 'data-state');
  setup('judge', 'data-verdict');
})();"""

_STYLE = """
:root{color-scheme:light;--ink:#172b38;--muted:#526476;--line:#dbe3e9;--surface:#fff;--bg:#f4f7fa;--teal:#117466;--red:#a5332a;--nav:#142c3b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;overflow-wrap:anywhere}
[hidden]{display:none!important}a{color:inherit}button,input,select{font:inherit}a:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #418a9a;outline-offset:3px}
.shell{max-width:1240px;margin:auto;padding:0 32px 64px}.top{background:var(--nav);color:#fff}.nav{max-width:1240px;margin:auto;padding:18px 32px;display:flex;align-items:center;gap:24px;flex-wrap:wrap}.brand{font-size:20px;font-weight:750;letter-spacing:-.04em;margin-right:auto}.brand em{color:#86dfc3;font-style:normal}.nav a{text-decoration:none;font-size:13px;color:#c8d8df}.nav a:hover{text-decoration:underline}.local{font-size:12px;color:#d7e4e9;border:1px solid #5d7988;border-radius:20px;padding:4px 10px}
.hero{padding:34px 0 20px;display:flex;align-items:flex-end;justify-content:space-between;gap:18px;flex-wrap:wrap}.eyebrow{color:var(--muted);font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;margin:0 0 5px}h1{font-size:clamp(30px,4vw,48px);line-height:1.1;letter-spacing:-.045em;margin:0 0 12px}h2{font-size:23px;letter-spacing:-.025em;margin:0}h3{font-size:15px;margin:0}p{margin:8px 0}.muted{color:var(--muted)}.tag,.pill{display:inline-block;font-size:12px;font-weight:650;border:1px solid var(--line);border-radius:6px;padding:3px 8px;white-space:normal}.tag{background:#fff}.regression,.fail{color:#922b24;background:#fff0ee;border-color:#eec9c4}.improvement,.pass{color:#075b4b;background:#e6f6ef;border-color:#b9e0d2}.excluded,.abstain{color:#744d0c;background:#fff5dd;border-color:#ecd49e}.unchanged{color:#455967;background:#eef2f4}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:0 0 26px}.kpi,.metric,.panel{background:var(--surface);border:1px solid var(--line);border-radius:13px;box-shadow:0 1px 2px #0c273509}.kpi{padding:17px 19px}.kpi h3{font-size:13px;color:var(--muted);font-weight:600}.num{font-size:34px;line-height:1.15;letter-spacing:-.04em;font-weight:750;font-variant-numeric:tabular-nums;margin:8px 0 4px;display:block}.kpi small{color:var(--muted)}.critical{color:var(--red)}.section-head{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap;margin:30px 0 12px}.legend{display:flex;align-items:center;gap:14px;font-size:12px;color:var(--muted)}.swatch{display:inline-block;width:10px;height:10px;background:#96a9b5;border-radius:3px;margin-right:5px}.swatch.new{background:#148576}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(235px,100%),1fr));gap:12px}.metric{padding:17px 19px}.metric-head{display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:13px}.delta{font-size:13px;font-weight:750;font-variant-numeric:tabular-nums}.up{color:#076b56}.down{color:var(--red)}.bar-label{display:flex;justify-content:space-between;font-size:13px;color:var(--muted);gap:8px}.bar-label b{color:var(--ink);font-variant-numeric:tabular-nums}.track{height:9px;background:#e8edf0;border-radius:4px;overflow:hidden;margin:5px 0 12px}.fill{height:100%;background:#96a9b5;border-radius:4px}.fill.new{background:#148576}.note{font-size:13px;color:var(--muted);margin:12px 0}
.panel{padding:0 18px 12px}.toolbar{display:flex;align-items:end;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:15px 0;border-bottom:1px solid var(--line)}.controls{display:flex;align-items:end;gap:12px;flex-wrap:wrap}.field{display:grid;gap:4px;font-size:12px;font-weight:650;color:var(--muted)}input,select{background:#fff;color:var(--ink);border:1px solid #aebdc9;border-radius:7px;min-height:40px;padding:8px 12px;max-width:100%}input{width:min(320px,70vw)}.count{font-size:13px;color:var(--muted);font-variant-numeric:tabular-nums}.case{border-bottom:1px solid var(--line);padding:0}.case:last-child{border:0}.case summary{cursor:pointer;display:flex;align-items:center;gap:10px;padding:15px 4px;font-weight:680;list-style:none}.case summary::-webkit-details-marker{display:none}.case summary:before{content:"›";font-size:22px;color:var(--muted);line-height:1}.case[open] summary:before{transform:rotate(90deg)}.case summary .pill{margin-left:auto}.case-content{padding:0 8px 15px 20px}.table-scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:13px}th,td{text-align:right;padding:9px 12px;border-bottom:1px solid var(--line)}th:first-child,td:first-child{text-align:left}thead{background:#f0f4f6;color:var(--muted)}tbody th{font-weight:600}.evidence{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:13px}.evidence>div{background:#f3f6f8;border-radius:8px;padding:12px}.evidence p{font-size:13px}.evidence b{font-size:13px}.evidence .muted{font-size:12px}.judge-row{border-bottom:1px solid var(--line);padding:14px 2px}.judge-row:last-child{border:0}.judge-heading{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}.judge-row p{margin:5px 0}.fingerprints{padding:15px 18px;background:#fff;border:1px solid var(--line);border-radius:10px}.fingerprints summary{cursor:pointer;font-weight:650}.fingerprints code{display:block;font-size:12px;margin:8px 0;overflow-wrap:anywhere}
@media(max-width:700px){.shell,.nav{padding-left:16px;padding-right:16px}.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.hero{padding-top:24px}.evidence{grid-template-columns:1fr}.num{font-size:28px}.panel{padding:0 12px 10px}th,td{padding:8px 6px}.case-content{padding-left:4px}}
@media print{.top,.toolbar{display:none}.shell{max-width:none;padding:0}.kpi,.metric,.panel{box-shadow:none}body{background:#fff}}
"""


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonblank text")
    return escape(value)


def _validate(report):
    if not isinstance(report, dict) or not isinstance(report.get("plan"), dict):
        raise ValueError("expected a retrieval replay report")
    plan = report["plan"]
    k, metrics = plan.get("k"), plan.get("metrics")
    if type(k) is not int or k < 1:
        raise ValueError("invalid cutoff")
    if (not isinstance(metrics, list) or not metrics
            or any(not isinstance(m, str) or m not in METRICS for m in metrics)
            or len(set(metrics)) != len(metrics)):
        raise ValueError("invalid metric selection")
    rows = report.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("report rows must be nonempty")
    seen = set()
    validated = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid report row")
        _text(row.get("case_id"), "case_id")
        if row["case_id"] in seen:
            raise ValueError("duplicate case ID")
        seen.add(row["case_id"])
        for side in ("baseline", "candidate"):
            result = row.get(side)
            if not isinstance(result, dict) or result.get("status") not in _STATUSES:
                raise ValueError("invalid score status")
            if result["status"] == "ok":
                for metric in metrics:
                    value = result.get(metric)
                    if type(value) not in (int, float) or not 0 <= value <= 1:
                        raise ValueError("invalid metric score")
                for key in ("hits", "missing"):
                    _check_ids(result.get(key), key)
        base, new = row["baseline"], row["candidate"]
        if base["status"] != "ok" or new["status"] != "ok":
            state = "excluded"
        elif any(new[m] < base[m] for m in metrics):
            state = "regression"
        elif any(new[m] > base[m] for m in metrics):
            state = "improvement"
        else:
            state = "unchanged"
        validated.append((row, state))
    return k, metrics, validated


def _delta(value):
    tone = "up" if value > 0 else "down" if value < 0 else ""
    return f'<span class="delta {tone}">{value:+.3f}</span>'


def _metric(rows, metric, title):
    base, new = (fmean(r[side][metric] for r in rows) for side in ("baseline", "candidate"))
    def bar(label, value, cls):
        return (f'<div class="bar-label">{label}<b>{value:.3f}</b></div>'
                f'<div aria-hidden="true" class="track"><div class="fill {cls}" style="width:{value:.3%}"></div></div>')
    return (f'<article class="metric"><div class="metric-head"><h3>{title}</h3>{_delta(new-base)}</div>'
            f'{bar("Baseline",base,"")}{bar("Candidate",new,"new")}</article>')


def _controls(prefix, label, options, count):
    choices = "".join(f'<option value="{key}">{name}</option>' for key, name in options)
    return (f'<div class="toolbar"><div class="controls"><label class="field" for="{prefix}-search">Search {label}'
            f'<input id="{prefix}-search" type="search" placeholder="Search ID or evidence" autocomplete="off"></label>'
            f'<label class="field" for="{prefix}-filter">Filter {label}<select id="{prefix}-filter">'
            f'<option value="all">All</option>{choices}</select></label></div>'
            f'<span class="count" id="{prefix}-count" aria-live="polite">{count} of {count} shown</span></div>')


def _case(row, state, titles):
    base, new = row["baseline"], row["candidate"]
    label = escape(row["case_id"])
    if state == "excluded":
        detail = (f'<p>Baseline: {escape(base["status"])} · Candidate: {escape(new["status"])}</p>'
                  '<p class="muted">Excluded from paired means.</p>')
    else:
        comparisons = "".join(
            f'<tr><th scope="row">{title}</th><td>{base[m]:.3f}</td><td>{new[m]:.3f}</td><td>{_delta(new[m]-base[m])}</td></tr>'
            for m, title in titles.items())
        detail = ('<div class="table-scroll"><table><thead><tr><th scope="col">Metric</th><th scope="col">Baseline</th>'
                  '<th scope="col">Candidate</th><th scope="col">Change</th></tr></thead>'
                  f'<tbody>{comparisons}</tbody></table></div><div class="evidence">')
        for name, result in (("Baseline", base), ("Candidate", new)):
            hits, missing = (", ".join(escape(i) for i in result[k]) or "None" for k in ("hits", "missing"))
            detail += f'<div><b>{name}</b><p><span class="muted">Hits</span> {hits}</p><p><span class="muted">Missing</span> {missing}</p></div>'
        detail += "</div>"
    return (f'<details class="case" data-state="{state}"{" open" if state=="regression" else ""}>'
            f'<summary>{label}<span class="pill {state}">{state.title()}</span></summary>'
            f'<div class="case-content">{detail}</div></details>')


def _judge(judgments):
    if not isinstance(judgments, list) or not judgments:
        raise ValueError("judgments must be a nonempty list")
    seen, rendered, counts = set(), [], {v: 0 for v in _VERDICTS}
    configs = set()
    for row in judgments:
        if not isinstance(row, dict) or row.keys() != {
            "case_id", "criterion", "judge_id", "verdict", "status", "rationale", "evidence_ids",
            "case_sha256", "problem_sha256", "rubric_sha256"
        }:
            raise ValueError("invalid judgment schema")
        case, criterion, judge, rationale = (_text(row[k], k) for k in ("case_id", "criterion", "judge_id", "rationale"))
        for key in ("case_sha256", "problem_sha256", "rubric_sha256"):
            if not isinstance(row[key], str) or not re.fullmatch("[a-f0-9]{64}", row[key]):
                raise ValueError("invalid judgment fingerprint")
        verdict, status = row["verdict"], row["status"]
        _check_ids(row["evidence_ids"], "evidence IDs")
        if (verdict not in _VERDICTS or status not in ("judged", "missing_evidence")
                or (status == "missing_evidence" and (verdict != "abstain" or row["evidence_ids"]))):
            raise ValueError("invalid judgment verdict or status")
        key = row["case_id"], row["criterion"]
        if key in seen:
            raise ValueError("duplicate judgment")
        seen.add(key)
        configs.add((judge, row["rubric_sha256"]))
        counts[verdict] += 1
        citations = ", ".join(map(escape, row["evidence_ids"])) or "None recorded"
        rendered.append(f'<article class="judge-row" data-verdict="{verdict}"><div class="judge-heading">'
                        f'<h3>{case} · {criterion}</h3><span class="pill {verdict}">{verdict.title()}</span></div>'
                        f'<p>{rationale}</p><p class="note">Judge: {judge} · Status: {escape(status)} · Evidence IDs: {citations}</p></article>')
    if len(configs) != 1:
        raise ValueError("judgments must use one judge and rubric")
    controls = _controls("judge", "judgments", [(v,v.title()) for v in _VERDICTS], len(rendered))
    summary = " · ".join(f"{counts[v]} {v}" for v in _VERDICTS)
    return (f'<div class="section-head" id="judgments"><h2>Answer judgments</h2><span class="muted">{summary}</span></div>'
            '<p class="note">Separate recorded answer judgments; not necessarily the same dataset as retrieval. Verdicts are observation only, not verified accuracy.</p>'
            f'<section class="panel">{controls}{"".join(rendered)}</section>')


def render_dashboard(report, judgments=None, *, title=None):
    """Build an offline dashboard. Derive all aggregates from validated stored rows."""
    k, metrics, validated = _validate(report)
    name = _text(title if title is not None else report["plan"].get("goal", "Retrieval comparison"), "title")
    titles = {m: f"{_NAMES[m]}@{k}" for m in metrics}
    total = len(validated)
    scored = [r for r, state in validated if state != "excluded"]
    counts = {state: sum(s == state for _, s in validated) for state in _STATES}
    n = len(scored)
    kpis = (
        ("Scoring coverage", f"{n/total:.1%}", f"{n} / {total} cases scored", ""),
        ("Regressions", str(counts["regression"]), "At least one selected metric fell", "critical" if counts["regression"] else ""),
        ("Improvements", str(counts["improvement"]), "Improved without any regression", ""),
        ("Excluded", str(counts["excluded"]), "Missing or unanswerable evidence", ""),
    )
    cards = "".join(f'<article class="kpi"><h3>{label}</h3><span class="num {cls}">{value}</span><small>{description}</small></article>'
                    for label,value,description,cls in kpis)
    bars = "".join(_metric(scored,m,titles[m]) for m in metrics) if scored else '<p>No scored cases</p>'
    order = {state: n for n,state in enumerate(_STATES)}
    cases = "".join(_case(r,state,titles) for r,state in sorted(validated,key=lambda pair:order[pair[1]]))
    controls = _controls("case","cases",[(s,s.title()) for s in _STATES],total)
    fingerprints = report.get("sha256", {})
    if not isinstance(fingerprints, dict):
        raise ValueError("invalid fingerprints")
    hashes = "".join(f'<code>{_text(key,"fingerprint name")} · {_text(value,"fingerprint")}</code>'
                     for key,value in sorted(fingerprints.items()))
    judge_section = _judge(judgments) if judgments is not None else ""
    judge_nav = '<a href="#judgments">Answer judgments</a>' if judgments is not None else ""
    digest = base64.b64encode(hashlib.sha256(_SCRIPT.encode("utf8")).digest()).decode("ascii")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<title>{name} · Evals</title><style>{_STYLE}</style></head>
<body><header class="top"><nav class="nav" aria-label="Report navigation"><span class="brand">Evals<em>.</em></span><a href="#overview">Overview</a><a href="#cases">Case explorer</a>{judge_nav}<a href="#provenance">Provenance</a><span class="local">Local report</span></nav></header>
<main class="shell"><div class="hero" id="overview"><div><p class="eyebrow">Retrieval comparison</p><h1>{name}</h1><p class="muted">Baseline versus candidate on matched retrieval cases.</p></div><span class="tag">Cutoff K = {k}</span></div>
<div class="kpis">{cards}</div>
<div class="section-head"><h2>Paired metric scores</h2><div class="legend"><span><i class="swatch"></i>Baseline</span><span><i class="swatch new"></i>Candidate</span></div></div>
<div class="metrics">{bars}</div><p class="note">Means use only pairs with two usable scores. Change = candidate − baseline. Scores range from 0 to 1.</p>
<div class="section-head" id="cases"><h2>Case explorer</h2><span class="muted">{total} cases · Regression first</span></div>
<section class="panel">{controls}{cases}</section>
{judge_section}
<div class="section-head" id="provenance"><h2>Provenance</h2></div><p class="note">Recorded scores are validated and aggregates recomputed; this dashboard does not independently verify the underlying retrieval or labels. Retrieval does not establish answer quality.</p>
<details class="fingerprints"><summary>Input fingerprints · SHA-256</summary>{hashes or "<p>Not provided by the input report.</p>"}</details>
</main><script>{_SCRIPT}</script></body></html>"""


def main():
    from .__main__ import parse_records, unique_keys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--comparison", help="named comparison within a benchmark JSON file")
    parser.add_argument("--judgments", type=Path, help="optional recorded answer judgments JSONL")
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_text(encoding="utf8"), object_pairs_hook=unique_keys)
        if args.comparison:
            comparisons = report.get("comparisons") if isinstance(report, dict) else None
            if not isinstance(comparisons, dict) or args.comparison not in comparisons:
                raise ValueError("unknown benchmark comparison")
            report = comparisons[args.comparison]
        judgments = parse_records("judgments", args.judgments.read_text(encoding="utf8")) if args.judgments else None
        html = render_dashboard(report, judgments, title=args.comparison.replace("_", " ") if args.comparison else None)
        sys.stdout.buffer.write(html.encode("utf8"))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
