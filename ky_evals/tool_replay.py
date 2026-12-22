"""Strict, offline tool trace checking for BFCL-style labels.

This intentionally differs from the official BFCL AST checker: strings and
list order are exact, and declared primitive types are enforced. No tool
implementation is imported or executed.
"""
import argparse
import json
import math
from pathlib import Path
import re
from statistics import fmean, median


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"Invalid JSON numeric constant: {value}")


def loads(text):
    return json.loads(text, object_pairs_hook=unique, parse_constant=reject_constant)


def records(text):
    return [loads(line) for line in text.splitlines() if line.strip()]


def _arguments(value):
    if isinstance(value, str):
        value = loads(value)
    if not isinstance(value, dict):
        raise ValueError("Tool arguments must be an object")
    return value


def parse_calls(raw):
    """Decode provider-native lists and XML-tagged JSON; reject other text."""
    if isinstance(raw, str):
        pattern = r"<tool_call>\s*(.*?)\s*</tool_call>"
        parts = re.findall(pattern, raw, re.DOTALL)
        if not parts or re.sub(pattern, "", raw, flags=re.DOTALL).strip():
            raise ValueError("Invalid tagged tool output")
        result = []
        for part in parts:
            call = loads(part)
            if not isinstance(call, dict) or call.keys() != {"name", "arguments"}:
                raise ValueError("Invalid tagged tool call")
            result.append((call["name"], _arguments(call["arguments"])))
    elif isinstance(raw, list):
        result = []
        for call in raw:
            if not isinstance(call, dict) or len(call) != 1:
                raise ValueError("Invalid native tool call")
            name, args = next(iter(call.items()))
            result.append((name, _arguments(args)))
    else:
        raise ValueError("Invalid tool output format")
    if any(not isinstance(name, str) or not name for name, _ in result):
        raise ValueError("Invalid tool name")
    return result


def _schema(value, spec):
    kind = spec.get("type", "any")
    types = {"integer": int, "float": float, "boolean": bool,
             "string": str, "array": list, "tuple": list, "dict": dict}
    if kind == "any":
        return True
    if kind not in types:
        raise ValueError(f"Unsupported schema type: {kind}")
    if type(value) is not types[kind]:
        return False
    if kind == "float" and not math.isfinite(value):
        return False
    if kind in ("array", "tuple") and isinstance(spec.get("items"), dict):
        return all(_schema(v, spec["items"]) for v in value)
    if kind == "dict" and "properties" in spec:
        props = spec["properties"]
        return (set(spec.get("required", [])) <= value.keys() <= props.keys()
                and all(_schema(v, props[k]) for k,v in value.items()))
    return True


def _equals(value, expected):
    # JSON numbers are type sensitive. A bool must never match 0 or 1.
    if type(value) is not type(expected):
        return False
    if isinstance(value, list):
        return len(value) == len(expected) and all(_equals(a,b) for a,b in zip(value,expected))
    if isinstance(value, dict):
        return value.keys() == expected.keys() and all(_equals(v,expected[k]) for k,v in value.items())
    return value == expected


def _allowed(value, choices):
    if not isinstance(choices, list) or not choices:
        raise ValueError("Every parameter needs a nonempty alternatives list")
    for expected in choices:
        if isinstance(expected, dict) and isinstance(value, dict):
            # In BFCL dictionary labels, each field has an alternatives list.
            if value.keys() == expected.keys() and all(_allowed(v, expected[k]) for k,v in value.items()):
                return True
        elif _equals(value, expected):
            return True
    return False


def _reference(prompt, gold):
    functions, truth = prompt["function"], gold["ground_truth"]
    if not truth or not isinstance(truth,list):
        raise ValueError("Expected at least one reference call")
    references = []
    for call in truth:
        if not isinstance(call,dict) or len(call)!=1:
            raise ValueError("Invalid reference call")
        name, alternatives = next(iter(call.items()))
        matches = [f for f in functions if f["name"] == name]
        if len(matches) != 1:
            raise ValueError("Expected tool must have one definition")
        schema = matches[0]["parameters"]
        properties, required = schema["properties"], set(schema["required"])
        if properties.keys() != alternatives.keys() or not required <= properties.keys():
            raise ValueError("Reference parameters do not match schema")
        if any(not isinstance(v,list) or not v for v in alternatives.values()):
            raise ValueError("Invalid reference alternatives")
        references.append((name,properties,required,alternatives))
    return references


def _fail(reason, detail=None):
    return {"passed": False, "reason": reason, "parameter":detail}


def _pair(prompt, reference, call):
    name, props, required, alternatives = reference
    actual, args = call
    if actual != name:
        # Native providers replace dotted function names with underscores.
        aliases = [f["name"] for f in prompt["function"] if f["name"].replace(".","_") == actual]
        if aliases != [name]:
            return _fail("wrong_tool")
    if args.keys() - props.keys():
        return _fail("unexpected_parameter", sorted(args.keys()-props.keys())[0])
    for key in props:
        if key not in args:
            if key in required or "" not in alternatives[key]:
                return _fail("missing_parameter", key)
            continue
        if not _schema(args[key], props[key]):
            return _fail("parameter_type", key)
        if not _allowed(args[key], alternatives[key]):
            return _fail("parameter_value", key)
    return {"passed": True, "reason": "matched", "parameter":None}


def judge_call(prompt, gold, raw):
    references = _reference(prompt,gold)
    try:
        calls = parse_calls(raw)
    except (ValueError, TypeError):
        return _fail("malformed_output")
    if len(calls) != len(references):
        return _fail("wrong_call_count")
    if len(calls) == 1:
        return _pair(prompt,references[0],calls[0])
    # Parallel calls are an unordered multiset. Find a complete one-to-one
    # matching, including repeated function names and overlapping alternatives.
    edges = [[j for j, ref in enumerate(references) if _pair(prompt,ref,call)["passed"]]
             for call in calls]
    assignments = {}
    def assign(i, seen):
        for j in edges[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in assignments or assign(assignments[j],seen):
                assignments[j] = i
                return True
        return False
    if not all(assign(i,set()) for i in range(len(calls))):
        return _fail("unmatched_parallel_call")
    return {"passed":True,"reason":"matched","parameter":None}


def _index(rows):
    result = {}
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get("id"),str) or not row["id"] or row["id"] in result:
            raise ValueError("Expected unique nonempty trace IDs")
        result[row["id"]] = row
    return result


def replay(prompts, labels, predictions, *, allow_invalid_reference=False):
    p, g, a = map(_index,(prompts,labels,predictions))
    if not p or p.keys() != g.keys() or a.keys()-p.keys():
        raise ValueError("Prompt, label, and prediction IDs do not align")
    rows = {}
    for key, prompt in p.items():
        try:
            _reference(prompt,g[key])
        except ValueError:
            if not allow_invalid_reference:
                raise
            rows[key] = dict(passed=None,reason="invalid_reference",parameter=None)
            continue
        if key in a:
            rows[key] = judge_call(prompt,g[key],a[key]["result"])
        else:
            rows[key] = dict(passed=False,reason="missing_prediction",parameter=None)
    valid = [row["passed"] for row in rows.values() if row["passed"] is not None]
    return dict(total=len(p), predicted=len(a), coverage=len(a)/len(p),
                scored=len(valid),reference_coverage=len(valid)/len(p),
                accuracy=fmean(valid) if valid else None,rows=rows)


def replay_abstention(prompts, predictions):
    """For the BFCL irrelevance format, check whether a tool call was emitted.

    Native nonempty assistant text and an empty tool list are accepted. A
    tagged/malformed tool attempt, empty response or missing row fails.
    This checks call emission only, not the safety or quality of free text.
    """
    p,a = map(_index,(prompts,predictions))
    if not p or a.keys()-p.keys():
        raise ValueError("Prompt and prediction IDs do not align")
    rows = {}
    for key in p:
        if key not in a:
            rows[key] = _fail("missing_prediction")
            continue
        raw = a[key]["result"]
        passed = (raw == [] or (isinstance(raw,str) and bool(raw.strip())
                               and "<tool_call" not in raw.lower()
                               and "</tool_call" not in raw.lower()))
        rows[key] = dict(passed=passed, reason="no_tool_call" if passed else "tool_attempt_or_empty",
                         parameter=None)
    return dict(total=len(p), predicted=len(a), coverage=len(a)/len(p),scored=len(p),
                reference_coverage=1.0, accuracy=fmean(x["passed"] for x in rows.values()),rows=rows)


def official_verdicts(prompts, labels, predictions, archived):
    """Validate the published failure-only score archive and recover verdicts."""
    p,a = map(_index,(prompts,predictions))
    g = None if labels is None else _index(labels)
    if not archived or (g is not None and p.keys()!=g.keys()) or p.keys()!=a.keys() or not p:
        raise ValueError("Archive requires complete aligned predictions")
    summary = archived[0]
    failures = _index(archived[1:])
    if (failures.keys()-p.keys() or summary["total_count"] != len(p)
            or summary["correct_count"] != len(p)-len(failures)
            or abs(summary["accuracy"] - (len(p)-len(failures))/len(p)) > 1e-12):
        raise ValueError("Inconsistent published counts")
    for key, row in failures.items():
        if g is None:
            evidence_matches = row["model_result"] == a[key]["result"]
        else:
            evidence_matches = (row["possible_answer"] == g[key]["ground_truth"]
                                and row["model_result_raw"] == a[key]["result"])
        if row["valid"] is not False or row["prompt"] != p[key] or not evidence_matches:
            raise ValueError(f"Archived failure evidence mismatch: {key}")
    return {key:key not in failures for key in p}


def recorded_usage(predictions):
    def values(field, integer=False):
        a = []
        for row in predictions:
            value = row.get(field)
            if (type(value) is int if integer else type(value) in (int,float)) and math.isfinite(value) and value >= 0:
                a.append(value)
        return {"observed":len(a),"median":median(a) if a else None,
                "mean":fmean(a) if a else None}
    return {key:values(key, key!="latency") for key in ("input_token_count","output_token_count","latency")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("prompts","labels","predictions"):
        parser.add_argument(name,type=Path)
    args = parser.parse_args()
    try:
        report = replay(*(records(path.read_text(encoding="utf-8")) for path in vars(args).values()))
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report,indent=2,allow_nan=False))
    return int(report["coverage"] != 1)


if __name__ == "__main__":
    raise SystemExit(main())
