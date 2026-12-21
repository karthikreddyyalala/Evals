"""Render a provider comparison without exposing prompts or raw responses."""
from html import escape
from math import isfinite
import re

from .providers import validate


def _require(condition):
    if not condition:
        raise ValueError("Inconsistent comparison report")


def _check(data):
    _require(type(data["schema_version"]) is int and data["schema_version"] == 1)
    models = data["models"]
    _require(isinstance(models, list) and 1 <= len(models) <= 3)
    validate(dict(schema_version=1, models=[dict(provider=m["provider"], model=m["model"])
                  for m in models], max_requests=data["request_count"],
                  max_output_tokens=256, timeout_seconds=60))
    first = models[0]
    for m in models:
        for key in ("review_sha256", "expected_sha256"):
            _require(m[key] == first[key] and re.fullmatch("[0-9a-f]{64}", m[key]))
        rows = m["results"]
        _require(isinstance(rows, list) and rows and len(rows)*len(models) == data["request_count"])
        ids = [row["id"] for row in rows]
        _require(all(isinstance(i, str) and i.strip() for i in ids))
        _require(len(set(ids)) == len(ids) and ids == [r["id"] for r in first["results"]])
        for row in rows:
            _require(row["task"] == "answers" and row["issues"] in ([], ["text mismatch"]))
        failed = sum(bool(r["issues"]) for r in rows)
        for k, v in (("total", len(rows)), ("failed", failed), ("passed", len(rows)-failed)):
            _require(type(m[k]) is int and m[k] == v)
        _require(m["decision"] == ("block" if failed else "pass"))
        times = [r["metrics"]["latency_ms"] for r in rows]
        _require(all(type(t) in (int, float) and isfinite(t) and t >= 0 for t in times))
        _require(type(m["p95_ms"]) in (int, float) and
                 m["p95_ms"] == sorted(times)[(95*len(rows)-1)//100])
        for key in ("input_tokens", "output_tokens"):
            values = [r["metrics"][key] for r in rows]
            _require(all(v is None or type(v) is int and v >= 0 for v in values))
            _require(m[key] is None if None in values else type(m[key]) is int and m[key] == sum(values))
    _require(data["decision"] == ("block" if any(m["failed"] for m in models) else "pass"))
    return models


def render(data):
    try:
        models = _check(data)
    except (TypeError, IndexError, KeyError, ValueError, OverflowError):
        raise ValueError("Choose a complete comparison.json from one provider run.") from None
    headers = "".join(f'<th scope="col">{escape(m["provider"])}<br>{escape(m["model"])}</th>'
                      for m in models)
    rows = []

    def line(title, values, css=""):
        cells = "".join(f"<td>{escape(str(v))}</td>" for v in values)
        rows.append(f'<tr class="{css}"><th scope="row">{escape(title)}</th>{cells}</tr>')

    line("Exact matches", [f'{m["passed"]} / {m["total"]}' for m in models])
    line("P95 latency", [f'{m["p95_ms"]} ms' for m in models])
    for key in ("input_tokens", "output_tokens"):
        line(key.replace("_", " ").capitalize(),
             [m[key] if m[key] is not None else "Unavailable" for m in models])
    count = 0
    for cases in zip(*(m["results"] for m in models)):
        values = ["Mismatch" if c["issues"] else "Match" for c in cases]
        differs = len(set(values)) > 1
        count += differs
        line(cases[0]["id"], values, "different" if differs else "same")
    label = f"{count} disagreement" + ("" if count == 1 else "s")
    return f"""<h2>{label}</h2>
    <p>Highlighted cases have different exact-match outcomes across models.</p>
    <div class="comparison" tabindex="0" role="region" aria-label="Model comparison">
    <table><caption>Model results by case</caption><thead><tr><th scope="col">Measure or case</th>
    {headers}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"""
