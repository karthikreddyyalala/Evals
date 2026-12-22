"""Replay published BFCL v4 model traces; compare strict and archived scores."""
import argparse
from collections import Counter
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from statistics import fmean
from urllib.request import urlopen

from ky_evals.tool_replay import (records, replay, replay_abstention,
                                  official_verdicts, recorded_usage)

CATEGORIES = {"simple_python":400, "multiple":200, "parallel":200,
              "parallel_multiple":200, "irrelevance":240}
MODELS = ("gpt-4.1-mini-2025-04-14-FC", "Qwen_Qwen3-8B-FC")
MANIFEST = Path(__file__).with_name("bfcl-sources.json")


def fetch(directory, sources):
    """Explicit, checksum-verified download, with no model API access."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, source in sources.items():
        path = directory / name
        if path.exists():
            load(directory,name,sources)
            continue
        with urlopen(source["url"], timeout=60) as response:
            raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024 or sha256(raw).hexdigest() != source["sha256"]:
            raise ValueError(f"Checksum mismatch for {name}")
        path.write_bytes(raw)


def load(directory, name, sources):
    raw = (directory / name).read_bytes()
    if sha256(raw).hexdigest() != sources[name]["sha256"]:
        raise ValueError(f"Checksum mismatch for {name}")
    return records(raw.decode("utf-8"))


def paired(a,b):
    if a.keys()!=b.keys():
        raise ValueError("Paired reports must cover identical IDs")
    return dict(improved=sorted(k for k in a if a[k] is False and b[k] is True),
                regressed=sorted(k for k in a if a[k] is True and b[k] is False),
                unchanged=sum(a[k]==b[k] and a[k] is not None for k in a),
                excluded=sorted(k for k in a if a[k] is None or b[k] is None))


def run(directory, sources):
    categories, detailed = {}, {}
    totals = {m:{"strict":{},"archived":{}} for m in MODELS}
    usage = {m:[] for m in MODELS}
    for category, expected_count in CATEGORIES.items():
        pre="" if category=="simple_python" else category+"-"
        p = load(directory,"v4-simple.json" if not pre else pre+"prompts.json",sources)
        g = None if category=="irrelevance" else load(directory,
            "v4-possible_answersimple.json" if not pre else pre+"labels.json",sources)
        if len(p)!=expected_count:
            raise ValueError("Unexpected category size")
        categories[category], detailed[category] = {}, {}
        for m in MODELS:
            a=load(directory,pre+m+"-result.json",sources)
            o=load(directory,pre+m+"-score.json",sources)
            strict=replay_abstention(p,a) if g is None else replay(p,g,a,allow_invalid_reference=True)
            published=official_verdicts(p,g,a,o)
            if set(totals[m]["strict"]) & strict["rows"].keys():
                raise ValueError("Duplicate IDs across categories")
            rows= {k:dict(row,archived_passed=published[k]) for k,row in strict["rows"].items()}
            detailed[category][m]=rows
            totals[m]["strict"].update({k:x["passed"] for k,x in rows.items()})
            totals[m]["archived"].update(published)
            usage[m].extend(a)
            categories[category][m]=dict(total=strict["total"],scored=strict["scored"],
                prediction_coverage=strict["coverage"],reference_coverage=strict["reference_coverage"],
                strict_accuracy=strict["accuracy"],archived_accuracy=fmean(published.values()),
                agreements=sum(x["passed"]==x["archived_passed"] for x in rows.values()),
                failure_reasons=dict(Counter(x["reason"] for x in rows.values() if x["passed"] is not True)),
                excluded_ids=[k for k,x in rows.items() if x["passed"] is None])
    models={}
    for m,rows in totals.items():
        valid={k:v for k,v in rows["strict"].items() if v is not None}
        models[m]=dict(total=len(rows["strict"]),scored=len(valid),
            strict_accuracy=fmean(valid.values()),archived_accuracy=fmean(rows["archived"].values()),
            agreements=sum(v==rows["archived"][k] for k,v in valid.items()),
            recorded_usage=recorded_usage(usage[m]))
    strict_pair=paired(totals[MODELS[0]]["strict"],totals[MODELS[1]]["strict"])
    archive_pair=paired(totals[MODELS[0]]["archived"],totals[MODELS[1]]["archived"])
    decision="block" if strict_pair["regressed"] or strict_pair["excluded"] else "pass"
    summary=dict(schema_version=1,archive_date="2025-12-16",categories=categories,models=models,
                 strict_pair=strict_pair,archived_pair=archive_pair,
                 release_gate=dict(decision=decision,policy="no per-case regressions; full valid reference coverage"))
    return summary,detailed


def html_report(summary):
    def pct(v):return f"{v*100:.2f}%"
    models=summary["models"]
    cards="".join(f'<section><small>{escape(m)}</small><h2>{pct(v["strict_accuracy"])}</h2><p>Strict match · {v["scored"]:,} scored</p><p>Published BFCL {pct(v["archived_accuracy"])}</p></section>' for m,v in models.items())
    rows=[]
    for c,ms in summary["categories"].items():
        cols="".join(f'<td><b>{pct(v["strict_accuracy"])}</b><div class="bar"><i style="width:{pct(v["strict_accuracy"])}"></i></div><small>BFCL {pct(v["archived_accuracy"])}</small></td>' for v in ms.values())
        rows.append(f'<tr><th>{escape(c.replace("_"," "))}<small>{next(iter(ms.values()))["total"]} cases</small></th>{cols}</tr>')
    pair=summary["strict_pair"]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Evals · BFCL tool replay</title>
<style>body{{margin:0;background:#101416;color:#e6eeeb;font:16px system-ui,sans-serif}}main{{max-width:1000px;margin:auto;padding:38px 22px}}h1{{font-size:clamp(28px,5vw,48px);letter-spacing:-.05em;margin:7px 0}}h2{{font-size:40px;letter-spacing:-.05em;margin:8px 0;color:#91e5be}}p{{color:#aebfba;line-height:1.6}}small{{display:block;color:#aebfba}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(245px,1fr));gap:16px;margin:24px 0}}section{{background:#192325;border:1px solid #354744;border-radius:16px;padding:22px}}table{{border-collapse:collapse;width:100%;text-align:left}}td,th{{padding:14px 10px;border-bottom:1px solid #354744}}th{{font-weight:600}}.bar{{height:7px;background:#263a37;border-radius:8px;margin:8px 0;overflow:hidden}}i{{display:block;background:#91e5be;height:100%}}.pill{{color:#ffb2a3}}details{{margin:12px 0}}code{{overflow-wrap:anywhere}}footer{{margin-top:30px;font-size:14px}}</style>
<main><small>EVALS / VERIFIED TRACE REPLAY</small><h1>Tool-calling benchmark</h1><p>Archived Berkeley BFCL v4 responses, five non-live categories. Strict local evaluation is compared with published BFCL judgments. No tools were executed.</p><div class="grid">{cards}</div>
<section><small>PAIRED RELEASE POLICY</small><h2 class="pill">{summary["release_gate"]["decision"].upper()}</h2><p>{len(pair["improved"])} improvements · {len(pair["regressed"])} regressions · {len(pair["excluded"])} inconsistent references. Higher averages cannot override the strict policy.</p><details><summary>Regressed case IDs</summary><code>{escape(", ".join(pair["regressed"]))}</code></details><details><summary>Excluded reference IDs</summary><code>{escape(", ".join(pair["excluded"]))}</code></details></section>
<h2 style="font-size:26px">Category breakdown</h2><table><thead><tr><th>Category</th><th>GPT-4.1 mini</th><th>Qwen3-8B</th></tr></thead><tbody>{''.join(rows)}</tbody></table><footer>Published results are dated December 16, 2025. Strict matching deliberately uses different rules than the BFCL checker. See the JSON reports for all case verdicts. Archived latency reflects different serving environments and is not a controlled speed benchmark.</footer></main></html>"""


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--download",action="store_true")
    args=parser.parse_args()
    try:
        sources=json.loads(MANIFEST.read_text())
        if args.download:
            fetch(args.directory,sources)
        summary,rows=run(args.directory,sources)
        args.output.mkdir(parents=True,exist_ok=True)
        for name,value in (("summary.json",summary),("cases.json",rows)):
            (args.output/name).write_text(json.dumps(value,indent=2,sort_keys=True,allow_nan=False)+"\n",encoding="utf-8")
        (args.output/"report.html").write_text(html_report(summary),encoding="utf-8")
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(summary["models"],indent=2))


if __name__=="__main__":
    main()
