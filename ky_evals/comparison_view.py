"""Render a provider comparison without exposing prompts or raw responses."""
from html import escape
from math import isfinite
import re

from . import shell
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
    headers = "".join(f'<th scope="col"><small>{escape(m["provider"])}</small>{escape(m["model"])}'
                      f'<meter aria-label="Answers that match" max="{m["total"]}" value="{m["passed"]}"></meter></th>'
                      for m in models)
    rows = []

    def line(title, cells, css="", note=""):
        cells = "".join(f"<td>{cell}</td>" for cell in cells)
        rows.append(f'<tr class="{css}"><th scope="row">{escape(title)}{note}</th>{cells}</tr>')

    line("Right answers", [f'<strong>{m["passed"]} / {m["total"]}</strong>' for m in models])
    line("Reply time", [f'{escape(str(m["p95_ms"]))} ms' for m in models],
         note="<small>P95 latency: 95% were this fast</small>")
    for key in ("input_tokens", "output_tokens"):
        line(key.replace("_", " ").capitalize(),
             [m[key] if m[key] is not None else "Unavailable" for m in models])
    count = 0
    for index, cases in enumerate(zip(*(m["results"] for m in models)), 1):
        values = ["bad" if c["issues"] else "ok" for c in cases]
        differs = len(set(values)) > 1
        count += differs
        line(f"Case {index}", [f'<span class="{v}">{shell.icon(v)}{"Mismatch" if v == "bad" else "Match"}</span>'
                              for v in values], "different" if differs else "same",
             ("<small>Models disagree</small>" if differs else "")
             + f'<small><code>{escape(cases[0]["id"])}</code></small>')
    label = f"{count} disagreement" + ("" if count == 1 else "s")
    return f"""<h3>{label}</h3>
<p>A match means the answer was exactly what you wrote. Marked rows are the cases where one model was right and another was not.</p>
<div class="comparison" tabindex="0" role="region" aria-label="Model comparison">
<table><caption class="vh">Model results by case</caption><thead><tr><th scope="col">Measure or case</th>
{headers}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"""
