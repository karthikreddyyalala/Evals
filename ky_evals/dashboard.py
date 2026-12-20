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
  const root = document.documentElement;
  if (root) root.setAttribute('data-enhanced','true');
  function setup(prefix, attribute) {
    const search = document.getElementById(prefix + '-search');
    const filter = document.getElementById(prefix + '-filter');
    const count = document.getElementById(prefix + '-count');
    if (!search || !filter || !count) return;
    const items = Array.from(document.querySelectorAll('[' + attribute + ']'));
    const empty = document.getElementById(prefix + '-empty');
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
      if (empty) empty.hidden = visible !== 0;
      if (prefix === 'case' && document.getElementById('case-metric')) {
        for (const link of document.querySelectorAll('[data-select-outcome]')) {
          const active = filter.value === link.getAttribute('data-select-outcome');
          link.setAttribute('aria-current',active ? 'true' : 'false');
        }
      }
    }
    search.addEventListener('input', update);
    filter.addEventListener('change', update);
    const reset = document.getElementById(prefix + '-reset');
    if (reset) reset.addEventListener('click', () => {search.value='';filter.value='all';update();});
    update();
    return {items,search,filter,update};
  }
  const cases = setup('case','data-state');
  setup('judge','data-verdict');
  const theme = document.getElementById('theme-toggle');
  if (theme && root) theme.addEventListener('click', () => {
    const light = root.getAttribute('data-theme') === 'dark';
    root.setAttribute('data-theme', light ? 'light' : 'dark');
    theme.setAttribute('aria-pressed',light ? 'true' : 'false');
    theme.textContent = light ? 'Dark mode' : 'Light mode';
  });
  const metric = document.getElementById('case-metric');
  const sort = document.getElementById('case-sort');
  const list = document.getElementById('case-list');
  if (cases && metric && sort && list) {
    const order = new Map(cases.items.map((item,i) => [item,i]));
    function sortRows() {
      const selected = metric.value;
      const rows = [...cases.items];
      rows.sort((a,b) => {
        if (sort.value === 'name') return a.getAttribute('data-case-name').localeCompare(b.getAttribute('data-case-name')) || order.get(a)-order.get(b);
        if (sort.value === 'delta') {
          const da = a.getAttribute('data-delta-'+selected), db = b.getAttribute('data-delta-'+selected);
          if (da === '' || db === '') return (da === '' ? 1 : 0)-(db === '' ? 1 : 0) || order.get(a)-order.get(b);
          return Number(da)-Number(db) || order.get(a)-order.get(b);
        }
        return order.get(a)-order.get(b);
      });
      for (const row of rows) list.appendChild(row);
    }
    function updateMetric() {
      for (const cell of document.querySelectorAll('[data-case-metric]')) cell.hidden = cell.getAttribute('data-case-metric') !== metric.value;
      for (const link of document.querySelectorAll('[data-select-metric]')) link.setAttribute('aria-current',link.getAttribute('data-select-metric') === metric.value ? 'true':'false');
      sortRows();
    }
    metric.addEventListener('change', updateMetric);
    sort.addEventListener('change',sortRows);
    for (const link of document.querySelectorAll('[data-select-outcome]')) link.addEventListener('click', () => {
      cases.filter.value=link.getAttribute('data-select-outcome');cases.search.value='';cases.update();
    });
    for (const link of document.querySelectorAll('[data-select-metric]')) link.addEventListener('click', () => {
      metric.value=link.getAttribute('data-select-metric');sort.value='delta';updateMetric();
    });
    const expand=document.getElementById('case-expand'),collapse=document.getElementById('case-collapse');
    if(expand) expand.addEventListener('click',()=>{for(const row of cases.items)if(!row.hidden)row.open=true;});
    if(collapse) collapse.addEventListener('click',()=>{for(const row of cases.items)if(!row.hidden)row.open=false;});
    document.addEventListener('keydown',event=>{
      const target=event.target;
      if(event.key==='/' && !event.ctrlKey && !event.metaKey && !event.altKey && !['INPUT','SELECT','TEXTAREA'].includes(target.tagName) && !target.isContentEditable){
        event.preventDefault();cases.search.focus();
      }
      if(event.key==='Escape' && target===cases.search){cases.search.value='';cases.update();}
    });
    updateMetric();
  }
})();"""

_STYLE = """
:root{
 color-scheme:dark;--bg:#101113;--panel:#181a1d;--panel2:#1d2023;--surface:#222529;
 --ink:#f1f2f3;--muted:#a1a7ae;--line:#30343a;--strong-line:#42474e;--accent:#9ee6ba;
 --accent-bg:#20382c;--bad:#ff9388;--bad-bg:#392320;--warn:#e6c276;--warn-bg:#362d20;
 --neutral:#a9b1bb;--neutral-bg:#272c32;--baseline:#79828d;--candidate:#82d9b0;
 --ring-reg:#ed8279;--ring-improve:#82d9b0;--ring-flat:#737d89;--ring-excluded:#d6ab65;
 --sidebar:218px;--mono:ui-monospace,SFMono-Regular,Consolas,"Liberation Mono",monospace;
}
:root[data-theme=light]{color-scheme:light;--bg:#f5f5f4;--panel:#fff;--panel2:#f8f8f7;--surface:#efefed;--ink:#202325;--muted:#626a70;--line:#dedfdd;--strong-line:#bfc4c6;--accent:#126541;--accent-bg:#e7f4e9;--bad:#a42f27;--bad-bg:#fbe8e5;--warn:#81550c;--warn-bg:#fff0d7;--neutral:#4d5966;--neutral-bg:#edf0f1;--baseline:#818d99;--candidate:#198b61;--ring-reg:#bd5045;--ring-improve:#198b61;--ring-flat:#9aa3ab;--ring-excluded:#bb862b}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:24px}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 Inter,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-feature-settings:"tnum";overflow-wrap:anywhere;transition:background .18s,color .18s}
[hidden]{display:none!important}:root:not([data-enhanced]) .js-only{display:none!important}
a{color:inherit;text-decoration:none}button,input,select{font:inherit;color:inherit}button{cursor:pointer}button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.side{position:fixed;inset:0 auto 0 0;width:var(--sidebar);background:var(--panel);border-right:1px solid var(--line);padding:24px 16px;display:flex;flex-direction:column;z-index:2}
.brand{display:flex;align-items:center;gap:10px;padding:0 7px 26px;font-size:24px;font-weight:740;letter-spacing:-1.5px}.brand-mark{display:grid;place-items:center;width:32px;height:32px;background:var(--accent);color:var(--bg);border-radius:7px;font:800 20px/1 var(--mono);letter-spacing:-2px}.brand-text{color:var(--ink)}
.side .nav{display:grid;gap:4px}.nav a{display:flex;align-items:center;gap:10px;padding:10px 11px;border-radius:6px;color:var(--muted);font-size:13px;font-weight:550;transition:background .16s,color .16s}.nav a:hover,.nav a:focus-visible{color:var(--ink);background:var(--surface)}.nav-icon{font:16px/1 var(--mono);width:20px;display:inline-grid;place-items:center;color:var(--muted)}.nav-label{font:600 10px/1.2 var(--mono);letter-spacing:.09em;text-transform:uppercase;color:var(--muted);padding:0 11px 6px}.side-footer{margin-top:auto;border-top:1px solid var(--line);padding:14px 9px 0;color:var(--muted);font-size:12px}.local-dot{display:inline-block;width:7px;height:7px;background:var(--accent);border-radius:50%;margin-right:7px}
.app{margin-left:var(--sidebar);min-width:0}.topbar{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:17px clamp(18px,3vw,40px);border-bottom:1px solid var(--line);background:var(--bg)}.breadcrumb{color:var(--muted);font-size:13px}.breadcrumb b{color:var(--ink);font-weight:600}.button{background:var(--panel);border:1px solid var(--strong-line);padding:7px 11px;min-height:34px;border-radius:6px;font-size:12px;font-weight:600;transition:background .16s,border-color .16s,transform .16s}.button:hover{background:var(--surface);border-color:var(--muted)}.button:active{transform:translateY(1px)}
.shell{max-width:1440px;margin:auto;padding:28px clamp(18px,3vw,40px) 60px}.hero{display:flex;justify-content:space-between;gap:16px;align-items:flex-end;margin:0 0 23px}.hero h1{font-size:clamp(26px,3.1vw,40px);letter-spacing:-.045em;line-height:1.15;margin:0 0 7px;font-weight:650}.hero p{margin:0;color:var(--muted)}.cutoff{font:12px/1.3 var(--mono);border:1px solid var(--line);color:var(--muted);background:var(--panel);padding:8px 12px;border-radius:6px;white-space:nowrap}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border:1px solid var(--line);border-radius:10px;background:var(--panel);overflow:hidden;margin-bottom:22px}.kpi{min-width:0;padding:18px 20px;border-right:1px solid var(--line);display:block;transition:background .18s}.kpi:last-child{border-right:0}.kpi:hover,.kpi[aria-current=true]{background:var(--panel2)}.kpi:focus-visible{outline-offset:-3px}.kpi h3{margin:0;font-size:12px;color:var(--muted);font-weight:600}.num{font-size:clamp(25px,3vw,36px);font-weight:630;line-height:1.1;letter-spacing:-.055em;margin:10px 0 5px;display:block;font-variant-numeric:tabular-nums}.kpi small{color:var(--muted);font-size:12px}.critical{color:var(--bad)}.positive{color:var(--accent)}
.overview-grid{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(250px,1fr);gap:14px;align-items:stretch}.panel{border:1px solid var(--line);border-radius:10px;background:var(--panel);overflow:hidden}.panel-head{padding:17px 19px 14px;display:flex;align-items:center;justify-content:space-between;gap:8px;border-bottom:1px solid var(--line);flex-wrap:wrap}h2{font-size:16px;font-weight:650;letter-spacing:-.02em;margin:0}.panel-head small,.muted,.note{color:var(--muted)}.legend{display:flex;align-items:center;gap:13px;color:var(--muted);font-size:11px}.swatch{display:inline-block;width:9px;height:9px;border-radius:2px;background:var(--baseline);margin-right:5px}.swatch.new{background:var(--candidate)}
.chart{padding:12px 19px 15px}.chart-scale{display:grid;grid-template-columns:92px minmax(0,1fr) 57px 67px;gap:9px;align-items:center;color:var(--muted);font:10px var(--mono);margin:0 0 4px}.ticks{display:flex;justify-content:space-between}.metric-row{display:grid;grid-template-columns:92px minmax(0,1fr) 57px 67px;gap:9px;align-items:center;padding:10px 0;border-bottom:1px solid var(--line);transition:background .16s}.metric-row:last-of-type{border-bottom:0}.metric-row:hover,.metric-row[aria-current=true]{background:var(--panel2)}.metric-name{font-size:13px;font-weight:600}.bar-pair{display:grid;gap:4px;background:repeating-linear-gradient(90deg,transparent,transparent calc(25% - 1px),var(--line) calc(25% - 1px),var(--line) 25%)}.track{height:9px;border-radius:2px;overflow:hidden}.fill{height:100%;border-radius:2px;background:var(--baseline);transform-origin:left;animation:grow .7s cubic-bezier(.2,.7,.2,1) both}.fill.new{background:var(--candidate);animation-delay:.12s}.metric-values{display:grid;gap:2px;font:11px/1.15 var(--mono);color:var(--muted);text-align:right}.metric-values strong{font-weight:600;color:var(--ink)}.delta{font:600 12px var(--mono);white-space:nowrap;color:var(--muted);text-align:right}.up{color:var(--accent)}.down{color:var(--bad)}
.outcome-body{padding:14px 18px 16px;display:grid;grid-template-columns:142px minmax(0,1fr);gap:14px;align-items:center}.ring{width:132px;height:132px;border-radius:50%;background:conic-gradient(var(--ring-reg) 0% var(--r1),var(--ring-improve) var(--r1) var(--r2),var(--ring-flat) var(--r2) var(--r3),var(--ring-excluded) var(--r3) 100%);display:grid;place-items:center;animation:appear .5s ease-out both}.ring-inner{width:98px;height:98px;border-radius:50%;background:var(--panel);display:flex;align-items:center;justify-content:center;flex-direction:column}.ring-inner b{font-size:32px;font-weight:650;line-height:1.1;letter-spacing:-.06em}.ring-inner span{font-size:11px;color:var(--muted)}.outcome-list{display:grid;gap:2px}.outcome-item{display:grid;grid-template-columns:9px minmax(0,1fr) auto;gap:8px;align-items:center;padding:8px 0;border-bottom:1px solid var(--line);font-size:12px}.outcome-item:last-child{border:0}.outcome-item:hover{color:var(--accent)}.outcome-item b{font:600 12px var(--mono)}.dot{width:8px;height:8px;border-radius:2px;background:var(--ring-flat)}.dot.regression{background:var(--ring-reg)}.dot.improvement{background:var(--ring-improve)}.dot.excluded{background:var(--ring-excluded)}
.section-head{margin:28px 0 11px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.section-head h2{font-size:20px}.section-head .muted{font-size:12px}.note{font-size:12px;margin:10px 0}.toolbar{display:flex;flex-wrap:wrap;align-items:end;gap:10px;padding:14px 16px;border-bottom:1px solid var(--line)}.controls{display:flex;align-items:end;gap:9px;flex-wrap:wrap;flex:1;min-width:0}.field{display:grid;gap:4px;color:var(--muted);font-size:11px;font-weight:550}.search-field{flex:1;min-width:160px;max-width:300px}.search-wrap{position:relative}.search-wrap input{width:100%;padding-right:30px}.shortcut{position:absolute;right:8px;top:8px;border:1px solid var(--strong-line);border-radius:4px;padding:0 5px;font:11px/18px var(--mono);pointer-events:none;color:var(--muted)}input,select{background:var(--bg);border:1px solid var(--strong-line);border-radius:6px;min-height:35px;padding:7px 9px;max-width:100%;font-size:12px}input::placeholder{color:var(--muted)}.count{font:11px var(--mono);white-space:nowrap;color:var(--muted);margin:0 0 10px auto}.actions{display:flex;gap:6px;flex-wrap:wrap;padding:8px 16px;border-bottom:1px solid var(--line);align-items:center}.actions .button{min-height:28px;padding:4px 8px}.actions .muted{margin-right:auto;font-size:11px}
.table-heading,.case summary{display:grid;grid-template-columns:minmax(135px,1.5fr) minmax(93px,.7fr) minmax(0,1.3fr) 20px;gap:10px;align-items:center;padding:10px 16px}.table-heading{background:var(--panel2);border-bottom:1px solid var(--line);font-size:11px;color:var(--muted);font-weight:600}.case{border-bottom:1px solid var(--line)}.case:last-child{border:0}.case summary{cursor:pointer;list-style:none;min-height:50px;transition:background .16s}.case summary::-webkit-details-marker{display:none}.case summary:hover,.case[open] summary{background:var(--panel2)}.case[open] summary{border-bottom:1px solid var(--line)}.case-id{font:600 12px/1.5 var(--mono);overflow-wrap:anywhere}.pill{display:inline-flex;align-items:center;gap:5px;padding:3px 7px;border-radius:5px;font-size:11px;line-height:1.35;font-weight:600;width:max-content;max-width:100%}.pill:before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor;flex:none}.pill.regression,.pill.fail{color:var(--bad);background:var(--bad-bg)}.pill.improvement,.pill.pass{color:var(--accent);background:var(--accent-bg)}.pill.excluded,.pill.abstain{color:var(--warn);background:var(--warn-bg)}.pill.unchanged{color:var(--neutral);background:var(--neutral-bg)}.case-values{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;text-align:right;align-items:center;font:12px var(--mono)}.case-values .base{color:var(--muted)}.chevron{font-size:17px;color:var(--muted);text-align:center;transition:transform .2s}.case[open] .chevron{transform:rotate(90deg)}
.case-content{padding:13px 18px 18px;animation:expand .22s ease-out both}.table-scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:12px}th,td{text-align:right;padding:8px 11px;border-bottom:1px solid var(--line)}th:first-child,td:first-child{text-align:left}thead{background:var(--panel2);color:var(--muted)}tbody th{font-weight:600}.evidence{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:13px}.evidence>div{background:var(--panel2);border:1px solid var(--line);border-radius:7px;padding:12px}.evidence p{font-size:12px;margin:6px 0}.evidence b{font-size:12px}.evidence .muted{font:11px var(--mono)}.empty{text-align:center;padding:32px 16px;color:var(--muted)}
.judge-row{padding:14px 16px;border-bottom:1px solid var(--line)}.judge-row:last-child{border:0}.judge-heading{display:flex;justify-content:space-between;align-items:center;gap:10px}.judge-row h3{font:600 13px var(--mono);margin:0}.judge-row p{font-size:13px;margin:6px 0}.judge-row .note{font:11px/1.6 var(--mono)}.fingerprints{padding:15px 18px;background:var(--panel);border:1px solid var(--line);border-radius:8px}.fingerprints summary{cursor:pointer;font-weight:600}.fingerprints code{display:block;font:11px/1.6 var(--mono);margin:8px 0;overflow-wrap:anywhere}.animate{animation:enter .42s cubic-bezier(.2,.75,.2,1) both}.delay-1{animation-delay:.06s}.delay-2{animation-delay:.12s}
@keyframes enter{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:translateY(0)}}@keyframes grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}@keyframes appear{from{opacity:0;transform:scale(.97)}to{opacity:1;transform:scale(1)}}@keyframes expand{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:translateY(0)}}
@media(max-width:1160px){.overview-grid{grid-template-columns:1fr}.outcome-body{grid-template-columns:142px minmax(0,1fr)}.outcome-list{grid-template-columns:1fr 1fr;gap:0 18px}.outcome-item:nth-last-child(2){border:0}.kpi{padding:16px}}
@media(max-width:800px){:root{--sidebar:0px}.side{position:static;width:100%;padding:10px 13px;flex-direction:row;align-items:center;gap:8px;overflow-x:auto;border-right:0;border-bottom:1px solid var(--line)}.brand{padding:0;flex:none;font-size:19px}.brand-mark{width:27px;height:27px;font-size:17px}.side .nav{display:flex;flex:none;gap:3px}.nav a{padding:7px 8px;white-space:nowrap;font-size:12px}.nav-icon,.nav-label,.side-footer{display:none}.topbar{padding:10px 15px}.shell{padding:20px 15px 40px}.hero{align-items:flex-start;flex-wrap:wrap}.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.kpi:nth-child(2){border-right:0}.kpi:nth-child(-n+2){border-bottom:1px solid var(--line)}.table-heading,.case summary{grid-template-columns:minmax(0,1fr) minmax(0,1fr) 15px;gap:8px}.table-heading .case-values,.case summary .case-values{grid-column:1 / 3;grid-row:2;text-align:left}.case summary .chevron,.table-heading .chevron{grid-column:3;grid-row:1 / 3}.case summary{padding:12px}.table-heading{padding:8px 12px}.case summary .pill{justify-self:end}.evidence{grid-template-columns:1fr}.count{margin:0 0 0 auto}.chart-scale,.metric-row{grid-template-columns:74px minmax(0,1fr) 49px 54px;gap:5px}.metric-name{font-size:12px}.chart{padding:12px}}
@media(max-width:480px){.outcome-body{grid-template-columns:1fr;justify-items:center}.outcome-list{width:100%;grid-template-columns:1fr 1fr}.search-field{max-width:100%;flex-basis:100%}.toolbar{padding:12px}.chart-scale,.metric-row{grid-template-columns:67px minmax(0,1fr) 45px 51px}.metric-values,.delta{font-size:10px}.ticks{font-size:9px}.ring{width:122px;height:122px}.ring-inner{width:92px;height:92px}}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
@media print{.side,.topbar,.toolbar,.actions{display:none}.app{margin:0}.shell{max-width:none;padding:0}:root{color-scheme:light;--bg:#fff;--panel:#fff;--panel2:#eee;--ink:#111;--muted:#444;--line:#ccc;--accent:#126541;--bad:#a42f27}.animate,.fill,.ring{animation:none}}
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


def _metric(rows, metric, title, default):
    base, new = (fmean(r[side][metric] for r in rows) for side in ("baseline", "candidate"))
    return (f'<a href="#cases" class="metric-row" data-select-metric="{metric}" '
            f'aria-current="{str(metric == default).lower()}" aria-label="{title}: baseline {base:.3f}, candidate {new:.3f}; inspect cases">'
            f'<span class="metric-name">{title}</span>'
            f'<span class="bar-pair" aria-hidden="true"><span class="track"><span class="fill" style="display:block;width:{base:.3%}"></span></span>'
            f'<span class="track"><span class="fill new" style="display:block;width:{new:.3%}"></span></span></span>'
            f'<span class="metric-values"><span>{base:.3f}</span><strong>{new:.3f}</strong></span>{_delta(new-base)}</a>')


def _controls(prefix, label, options, count, titles=None, default=None):
    choices = "".join(f'<option value="{key}">{name}</option>' for key, name in options)
    extra = ""
    if titles:
        selections = "".join(f'<option value="{key}"{" selected" if key == default else ""}>{name}</option>'
                             for key, name in titles.items())
        extra = (f'<label class="field" for="case-metric">Metric<select id="case-metric">{selections}</select></label>'
                 '<label class="field" for="case-sort">Sort<select id="case-sort"><option value="outcome">Outcome</option>'
                 '<option value="delta">Largest loss</option><option value="name">Case name</option></select></label>')
    shortcut = '<span aria-hidden="true" class="shortcut">/</span>' if prefix == "case" else ""
    return (f'<div class="toolbar js-only"><div class="controls"><label class="field search-field" for="{prefix}-search">Search {label}'
            f'<span class="search-wrap"><input id="{prefix}-search" type="search" placeholder="Case ID or evidence" autocomplete="off">{shortcut}</span></label>'
            f'<label class="field" for="{prefix}-filter">Outcome<select id="{prefix}-filter">'
            f'<option value="all">All</option>{choices}</select></label>{extra}'
            f'<button type="button" class="button" id="{prefix}-reset">Clear</button></div>'
            f'<span class="count" id="{prefix}-count" aria-live="polite">{count} of {count} shown</span></div>')


def _case(row, state, titles, default):
    base, new = row["baseline"], row["candidate"]
    label = escape(row["case_id"])
    attrs, summaries = [], []
    for metric, title in titles.items():
        hidden = "" if metric == default else " hidden"
        if state == "excluded":
            attrs.append(f'data-delta-{metric}=""')
            summaries.append(f'<span class="case-values" data-case-metric="{metric}"{hidden}><span>—</span><span>—</span><span>—</span></span>')
        else:
            a, b = base[metric], new[metric]
            attrs.append(f'data-delta-{metric}="{b-a:.17g}"')
            summaries.append(f'<span class="case-values" data-case-metric="{metric}"{hidden}>'
                             f'<span class="base"><span class="sr-only">Baseline {title}: </span>{a:.3f}</span>'
                             f'<span><span class="sr-only">Candidate {title}: </span>{b:.3f}</span>{_delta(b-a)}</span>')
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
            detail += f'<div><b>{name}</b><p><span class="muted">HITS</span> {hits}</p><p><span class="muted">MISSING</span> {missing}</p></div>'
        detail += "</div>"
    return (f'<details class="case" data-state="{state}" data-case-name="{label}" {" ".join(attrs)}>'
            f'<summary><span class="case-id">{label}</span><span class="pill {state}">{state.title()}</span>'
            f'{"".join(summaries)}<span class="chevron" aria-hidden="true">›</span></summary>'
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
            f'<section class="panel">{controls}{"".join(rendered)}<p class="empty" id="judge-empty" hidden>No matching judgments.</p></section>')


def render_dashboard(report, judgments=None, *, title=None):
    """Build an offline dashboard. Derive all aggregates from validated stored rows."""
    k, metrics, validated = _validate(report)
    name = _text(title if title is not None else report["plan"].get("goal", "Retrieval comparison"), "title")
    titles = {m: f"{_NAMES[m]}@{k}" for m in metrics}
    total = len(validated)
    scored = [r for r, state in validated if state != "excluded"]
    counts = {state: sum(s == state for _, s in validated) for state in _STATES}
    n = len(scored)
    default = "recall" if "recall" in metrics else metrics[0]
    kpis = (
        ("Scoring coverage", f"{n/total:.1%}", f"{n} / {total} cases scored", "", "all"),
        ("Regressions", str(counts["regression"]), f"{counts['regression']/total:.1%} of cases", "critical" if counts["regression"] else "", "regression"),
        ("Improvements", str(counts["improvement"]), f"{counts['improvement']/total:.1%} of cases", "positive", "improvement"),
        ("Excluded", str(counts["excluded"]), f"{counts['excluded']/total:.1%} of cases", "", "excluded"),
    )
    cards = "".join(f'<a href="#cases" class="kpi" data-select-outcome="{state}"><h3>{label}</h3>'
                    f'<span class="num {cls}">{value}</span><small>{description}</small></a>'
                    for label,value,description,cls,state in kpis)
    bars = "".join(_metric(scored,m,titles[m],default) for m in metrics) if scored else '<p>No scored cases</p>'
    r1 = counts["regression"]/total*100
    r2 = (counts["regression"]+counts["improvement"])/total*100
    r3 = (counts["regression"]+counts["improvement"]+counts["unchanged"])/total*100
    outcomes = "".join(f'<a class="outcome-item" href="#cases" data-select-outcome="{state}">'
                       f'<i class="dot {state}" aria-hidden="true"></i><span>{state.title()}</span><b>{counts[state]}</b></a>'
                       for state in _STATES)
    order = {state: i for i,state in enumerate(_STATES)}
    cases = "".join(_case(row,state,titles,default) for row,state in sorted(validated,key=lambda pair:order[pair[1]]))
    controls = _controls("case","cases",[(state,state.title()) for state in _STATES],total,titles,default)
    fingerprints = report.get("sha256", {})
    if not isinstance(fingerprints, dict):
        raise ValueError("invalid fingerprints")
    hashes = "".join(f'<code>{_text(key,"fingerprint name")} · {_text(value,"fingerprint")}</code>'
                     for key,value in sorted(fingerprints.items()))
    judge_section = _judge(judgments) if judgments is not None else ""
    judge_nav = '<a href="#judgments"><span class="nav-icon" aria-hidden="true">✓</span>Answer judgments</a>' if judgments is not None else ""
    digest = base64.b64encode(hashlib.sha256(_SCRIPT.encode("utf8")).digest()).decode("ascii")
    return f"""<!doctype html>
<html lang="en" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<title>{name} · Evals</title><style>{_STYLE}</style></head>
<body><aside class="side"><a href="#overview" class="brand"><span class="brand-mark" aria-hidden="true">E.</span><span class="brand-text">Evals</span></a>
<div class="nav-label">Workspace</div><nav class="nav" aria-label="Report navigation">
<a href="#overview"><span class="nav-icon" aria-hidden="true">▦</span>Overview</a><a href="#cases"><span class="nav-icon" aria-hidden="true">≡</span>Case explorer</a>{judge_nav}
<a href="#provenance"><span class="nav-icon" aria-hidden="true">⌗</span>Provenance</a></nav>
<div class="side-footer"><span class="local-dot"></span>Offline report</div></aside>
<div class="app"><header class="topbar"><span class="breadcrumb">Evaluation / <b>Run comparison</b></span><button class="button js-only" type="button" id="theme-toggle" aria-pressed="false">Light mode</button></header>
<main class="shell"><div class="hero animate" id="overview"><div><h1>{name}</h1><p>Baseline vs. candidate · {total} retrieval cases</p></div><span class="cutoff">K = {k}</span></div>
<div class="kpis animate delay-1">{cards}</div>
<div class="overview-grid animate delay-2">
<section class="panel"><div class="panel-head"><h2>Paired metric scores</h2><div class="legend"><span><i class="swatch"></i>Baseline</span><span><i class="swatch new"></i>Candidate</span></div></div>
<div class="chart"><div class="chart-scale" aria-hidden="true"><span>Metric</span><span class="ticks"><span>0</span><span>.25</span><span>.5</span><span>.75</span><span>1</span></span><span></span><span style="text-align:right">Change</span></div>{bars}<p class="note">Paired means · Select a metric to inspect case-level changes.</p></div></section>
<section class="panel"><div class="panel-head"><h2>Case outcomes</h2><small>{total} total</small></div><div class="outcome-body">
<div class="ring" style="--r1:{r1:.5f}%;--r2:{r2:.5f}%;--r3:{r3:.5f}%" aria-label="{total} cases; {counts['regression']} regressions, {counts['improvement']} improvements, {counts['unchanged']} unchanged, {counts['excluded']} excluded"><div class="ring-inner"><b>{total}</b><span>cases</span></div></div>
<div class="outcome-list">{outcomes}</div></div></section></div>
<div class="section-head" id="cases"><h2>Case explorer</h2><span class="muted">Matched retrieval results</span></div>
<section class="panel">{controls}<div class="actions js-only"><span class="muted">Inspect individual cases</span><button type="button" class="button" id="case-expand">Expand visible</button><button type="button" class="button" id="case-collapse">Collapse visible</button></div>
<div class="table-heading"><span>Case ID</span><span>Outcome</span><span class="case-values"><span>Baseline</span><span>Candidate</span><span>Change</span></span><span class="chevron" aria-hidden="true"></span></div>
<div id="case-list">{cases}</div><p class="empty" id="case-empty" hidden>No matching cases. Try another query or clear filters.</p></section>
{judge_section}
<div class="section-head" id="provenance"><h2>Provenance</h2></div><p class="note">Recorded rows are validated and paired means recomputed. Retrieval scores do not establish answer quality.</p>
<details class="fingerprints"><summary>Input fingerprints · SHA-256</summary>{hashes or "<p>Not provided by the input report.</p>"}</details>
</main></div><script>{_SCRIPT}</script></body></html>"""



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
        html = render_dashboard(report, judgments, title=args.comparison.replace("_to_", " → ").replace("_", " ").capitalize() if args.comparison else None)
        sys.stdout.buffer.write(html.encode("utf8"))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
