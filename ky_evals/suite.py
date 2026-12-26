"""Run reviewed cases against an application and decide whether to release it."""
import argparse
import asyncio
from collections import defaultdict
from contextlib import redirect_stdout
import copy
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import inspect
import json
from math import ceil, comb, isfinite
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
from statistics import fmean, median
import sys
from time import perf_counter
import unicodedata

from . import __version__
from .conversations import _digest, _load
from .design import _canonical, actions
from .metrics import _check_ids, score
from .playbook import methods
from . import grader, trace
from .trace import ToolBlocked, recording
from .uncertainty import MIN_FAMILIES, bootstrap_intervals

LIMITS = {"min_pass_rate": 1, "min_pass_hat_k": None, "max_p95_ms": None, "max_cost_usd": None,
          "max_regressions": 0, "allow_unreviewed": False}
_LISTS = ("contains", "excludes", "requires_tools", "forbids_tools", "sources", "judge")
_TEXTS = ("matches", "label", "custom")
_RESPONSE = {"output", "calls", "sources", "state", "cost_usd"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value, low=0, high=float("inf")):
    return type(value) in (int, float) and isfinite(value) and low <= value <= high


def _check_expect(expect, where):
    _require(isinstance(expect, dict), f"{where}: expect must be an object")
    for key, value in expect.items():
        if key in _LISTS:
            _check_ids(value, f"{where}: {key}")
            _require(value, f"{where}: {key} must not be empty")
            _require(key not in ("contains", "excludes") or all(map(_fold, value)), f"{where}: {key} needs visible text")
        elif key in _TEXTS:
            _require(isinstance(value, str) and value.strip(), f"{where}: {key} must be text")
            _require(key != "label" or _fold(value), f"{where}: label needs visible text")
        elif key == "calls":
            try:
                actions(value, [], {}, {})
            except ValueError as error:
                raise ValueError(f"{where}: calls: {error}") from None
        elif key in ("fields", "state"):
            _require(isinstance(value, dict), f"{where}: {key} must be an object")
        else:
            _require(key == "equals", f"{where}: unknown check {key!r}")
    if "matches" in expect:
        try:
            re.compile(expect["matches"])
        except re.error as error:
            raise ValueError(f"{where}: invalid pattern: {error}") from None
    _require("custom" not in expect or ":" in expect["custom"], f"{where}: custom must be file.py:function")


def _wordings(case, where):
    """Turn each rewording into its own case, grouped with the original."""
    if "variants" not in case:
        return [case]
    variants = case.pop("variants")
    _require(isinstance(variants, list) and variants and None not in variants, f"{where}: variants must be a list of inputs")
    _require(len({_canonical(v) for v in [case["input"], *variants]}) == len(variants) + 1, f"{where}: variants must all differ")
    _check_ids([case.get("id")], f"{where}: id")
    case = dict(case, group=case.get("group", case["id"]))
    return [case, *(dict(case, id=f"{case['id']}~{n}", input=v, variant_of=case["id"]) for n, v in enumerate(variants, 1))]


def _load_suite(path, trials):
    config = _load(path.read_bytes())
    _require(isinstance(config, dict) and config.get("schema_version") == 1
             and isinstance(config.get("app"), str) and isinstance(config.get("cases"), str),
             "a suite needs schema_version 1, app and cases")
    config = dict(dict(trials=1, k=5, limits={}, methods=[], check_files=[]), **config)
    unknown = config.keys() - {"schema_version", "app", "cases", "trials", "k", "limits", "methods", "judge", "check_files"}
    _require(not unknown, f"unknown suite settings: {sorted(unknown)}")
    if trials is not None:
        config["trials"] = trials
    for key in ("trials", "k"):
        _require(type(config[key]) is int and 1 <= config[key] <= 1000, f"{key} must be a whole number from 1 to 1000")
    _require("judge" not in config or isinstance(config["judge"], str) and ":" in config["judge"], "judge must be file.py:function")
    declared = config["check_files"]
    _require(isinstance(declared, list), "check_files must be a list of paths relative to the suite")
    if declared:
        _check_ids(declared, "check_files")
    for name in declared:
        _require(not PurePosixPath(name).is_absolute() and not PureWindowsPath(name).anchor,
                 f"check_files: {name} must be relative to the suite")
        _require((path.parent / name).is_file(), f"check_files: no such file: {name}")
    config["check_files"] = [Path(name).as_posix() for name in declared]
    limits = config["limits"]
    _require(isinstance(limits, dict) and not limits.keys() - LIMITS.keys(), f"limits may contain only {', '.join(LIMITS)}")
    for key, value in limits.items():
        _require(type(value) is bool if key == "allow_unreviewed" else _number(value, 0, 1 if key.startswith("min_") else float("inf")),
                 f"invalid limit {key}")
    known = {method["id"] for method in methods()}
    _check_ids(config["methods"], "methods")
    _require(not set(config["methods"]) - known, f"unknown methods: {sorted(set(config['methods']) - known)}")

    cases = []
    text = (path.parent / config["cases"]).read_text(encoding="utf-8-sig")
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        where = f"{config['cases']} line {number}"
        try:
            case = _load(line.encode("utf-8"))
        except ValueError as error:
            raise ValueError(f"{where}: {error}") from None
        _require(isinstance(case, dict), f"{where}: expected an object")
        unknown = case.keys() - {"id", "input", "expect", "method", "group", "critical", "todo", "variants"}
        _require(not unknown, f"{where}: unknown fields {sorted(unknown)}")
        _require(case.get("input") is not None, f"{where}: input is missing")
        for key in ("method", "group", "todo"):
            _require(key not in case or isinstance(case[key], str) and case[key].strip(), f"{where}: {key} must be text")
        _require(case.get("method") is None or case["method"] in known, f"{where}: unknown method {case.get('method')!r}")
        _require(type(case.get("critical", False)) is bool, f"{where}: critical must be true or false")
        _check_expect(case.get("expect", {}), where)
        _require("judge" not in case.get("expect", {}) or "judge" in config,
                 f"{where}: expect.judge needs a judge setting in the suite, such as judge.py:grade")
        cases += _wordings(case, where)
    _require(cases, "the suite has no cases")
    _check_ids([case.get("id") for case in cases], "case IDs")
    config["limits"] = dict(LIMITS, **limits)
    return config, cases


def _loader(folder):
    """Load file.py:function beside the suite, or package.module:function from the project."""
    for place in (str(folder.parent), str(folder), str(Path.cwd())):
        if place not in sys.path:
            sys.path.insert(0, place)
    files = {}

    def load(target):
        source, _, name = target.rpartition(":")
        _require(source and name.isidentifier(), f"write {target!r} as file.py:function")
        try:
            if source.endswith(".py"):
                path = (folder / source).resolve()
                if path not in files:
                    # A private name avoids clashes with installed packages called evals or app.
                    spec = spec_from_file_location(f"_ky_evals_user_{len(files)}_{path.stem}", path)
                    module = module_from_spec(spec)
                    sys.modules[spec.name] = module
                    # Compile the source itself. Cached bytecode can hide an edit made within a second.
                    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
                    files[path] = module
                module = files[path]
            else:
                module = import_module(source)
            function = getattr(module, name)
        except (Exception, SystemExit) as error:
            raise ValueError(f"cannot load {target}: {type(error).__name__}: {error}") from error
        _require(callable(function), f"{target} is not a function")
        return function
    return load


def _check_files(config, cases, suite, roots, note):
    """For each check and grader, hash the project files it imports and the declared files.

    Returns {target: (own, extra)}. Each maps a path relative to the suite to a hash. Only extra joins the digest,
    so a check that needs no other file keeps the digest of older reports.
    """
    folder = suite.parent

    def name(path):
        try:
            return Path(os.path.relpath(path, folder)).as_posix()
        except ValueError:  # Another Windows drive.
            return path.as_posix()[len(path.anchor):]

    app = grader.reached(config["app"], folder, roots)[1]
    declared = {item: grader.file_hash(folder / item) for item in config["check_files"]}
    covered = {name(suite), name(folder / config["cases"]), *declared}
    targets = [case["expect"]["custom"] for case in cases if "custom" in case.get("expect", {})]
    targets += [config["judge"]] if any("judge" in case.get("expect", {}) for case in cases) else []
    found, shared, sources = {}, set(), set()
    for target in dict.fromkeys(targets):
        main, files = grader.reached(target, folder, roots)
        imported = files - app - {main}
        shared |= files & app - {main}
        sources |= imported | ({main} if main else set())
        found[target] = ({name(main): grader.file_hash(main)} if main else {},
                         {**{name(path): grader.file_hash(path) for path in imported}, **declared})
    covered.update(*(files for pair in found.values() for files in pair), map(name, app))
    for source in sorted(sources):
        for other in sorted(set(grader.named_files(source))):
            if name(other) not in covered:
                note(f"note: {name(source)} names {name(other)}, which is not in check_files. "
                     "If the check reads it, add it to check_files in suite.json.")
    if shared:
        note(f"note: the application also imports {', '.join(sorted(map(name, shared)))}, "
             "so a change there is not treated as a changed check.")
    return found


def _text(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _fold(value):
    """Ignore case, spacing, invisible characters and how an accent is encoded."""
    text = "".join(c for c in _text(value) if unicodedata.category(c) != "Cf")
    return " ".join(unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold()).split())


def _strings(value):
    """Yield every key and text inside a structured reply, as a reader would see it."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value:
            yield from _strings(item)
        if isinstance(value, dict):
            yield from _strings(list(value.values()))


def _decoded(text):
    """Yield text with JSON escapes decoded, once for each level of nesting. Each pass is shorter, so this ends."""
    names = dict(n="\n", r="\r", t="\t", b=" ", f=" ")
    while "\\" in text:
        shorter = re.sub(r"\\(?:u([0-9a-fA-F]{4})|(.))", lambda m: chr(int(m[1], 16)) if m[1] else names.get(m[2], m[2]), text, flags=re.S)
        if shorter == text:
            return
        # Join characters that JSON wrote as two halves.
        text = shorter.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
        yield text


def _plain(value):
    """Write 40.0 as 40, because JSON does not tell them apart."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return int(value) if isinstance(value, float) and value.is_integer() else value


def _same(a, b):
    return _canonical(_plain(a)) == _canonical(_plain(b))


def _finish(loop, value):
    """Await on the suite's loop, then cancel what the application left running."""
    async def wait():
        return await value
    try:
        return loop.run_until_complete(wait())
    finally:
        tasks = asyncio.all_tasks(loop)
        for task in tasks:
            task.cancel()
        if tasks:
            loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))


def _violations(expect, attempts, reported):
    """Compare forbidden tools with what was recorded, whatever the application reports."""
    forbidden, tools = expect.get("forbids_tools", ()), [call["tool"] for call in attempts]
    if not reported:
        unseen = [t for t in forbidden if t != "*" and t not in trace._names]
        if unseen:
            return [f"cannot check forbidden tool {unseen[0]}: no tool with that name is marked with @traced"]
        if not trace._names and ("*" in forbidden or expect.get("calls") == []):
            return ["cannot check tool calls: no tool is marked with @traced"]
    return [f"tried forbidden tool {t}" for t in dict.fromkeys(tools) if t in forbidden or "*" in forbidden]


def _response(value, recorded):
    """Copy the reply so later changes in the application cannot alter the record."""
    if isinstance(value, str):
        value = dict(output=value)
    _require(isinstance(value, dict) and "output" in value and not value.keys() - _RESPONSE,
             f"return text, or an object with output and optionally {', '.join(sorted(_RESPONSE - {'output'}))}")
    result = json.loads(json.dumps(dict(dict(calls=recorded, sources=None, state=None, cost_usd=None), **value), allow_nan=False))
    actions([], result["calls"], {}, {})
    if result["sources"] is not None:
        _check_ids(result["sources"], "sources")
    _require(result["state"] is None or isinstance(result["state"], dict), "state must be an object")
    _require(result["cost_usd"] is None or _number(result["cost_usd"]), "cost_usd must be a nonnegative number")
    return result


def _failures(case, result, k, load):
    expect, output, folded = case["expect"], result["output"], _fold(result["output"])
    # JSON escapes quotes and line breaks, which could hide excluded text. Search the original strings too.
    data = output
    if isinstance(output, str):
        try:
            data = _load(output.encode("utf-8"))
        except (ValueError, RecursionError):
            pass
    readable = [folded, *map(_fold, _strings(data))]
    # JSON inside a sentence, a code fence or another field. A guess, so only excludes uses it.
    hidden = [*readable, *map(_fold, _decoded(_text(output)))] if "excludes" in expect else []
    tools = [call["tool"] for call in result["calls"]]
    found = []

    def check(passed, message):
        if not passed:
            found.append(message)

    if "equals" in expect:
        wanted = expect["equals"]
        same = (_fold(wanted) == folded if isinstance(wanted, str) and isinstance(output, str)
                else _same(wanted, output))
        check(same, f"expected {_text(wanted)!r}")
    for item in expect.get("contains", ()):
        check(any(_fold(item) in text for text in readable), f"missing text {item!r}")
    for item in expect.get("excludes", ()):
        check(not any(_fold(item) in text for text in hidden), f"contains excluded text {item!r}")
    if "matches" in expect:
        check(re.search(expect["matches"], _text(output)), f"does not match {expect['matches']!r}")
    if "label" in expect:
        check(_fold(expect["label"]) == folded, f"expected label {expect['label']!r}")
    if "fields" in expect:
        check(isinstance(data, dict), "output is not a JSON object")
        for key, value in expect["fields"].items() if isinstance(data, dict) else ():
            check(key in data and _same(data[key], value), f"field {key!r} is not {_text(value)}")
    if "calls" in expect:
        verdict = actions(_plain(expect["calls"]), _plain(result["calls"]), {}, {})
        check(not verdict["mismatched_indices"], f"tool calls differ at positions {[i + 1 for i in verdict['mismatched_indices']]}")
    for tool in expect.get("requires_tools", ()):
        check(tool in tools, f"never called {tool}")
    forbidden = expect.get("forbids_tools", ())
    for tool in dict.fromkeys(tools):
        check(tool not in forbidden and "*" not in forbidden, f"tried forbidden tool {tool}")
    if "sources" in expect:
        if result["sources"] is None:
            found.append("the application did not report sources")
        else:
            missing = score(result["sources"], expect["sources"], k)["missing"]
            check(not missing, f"missing from the first {k} sources: {', '.join(missing)}")
    if "state" in expect:
        check(result["state"] is not None and _same(expect["state"], result["state"]), "final state differs")
    if "custom" in expect:
        verdict = load(expect["custom"])(copy.deepcopy(case), copy.deepcopy(result))
        _require(type(verdict) is bool or isinstance(verdict, str), "a custom check returns True, False or a reason")
        check(verdict is True, verdict if isinstance(verdict, str) else f"{expect['custom']} failed")
    return found


def _trial(app, case, k, load, loop, judge=None):
    calls, result, error, judgments = [], None, None, []
    start = perf_counter()
    try:
        with recording(case["expect"].get("forbids_tools", ())) as calls:
            reply = app(json.loads(json.dumps(case["input"])))
            if inspect.isawaitable(reply):
                reply = _finish(loop, reply)
        elapsed = perf_counter() - start
        result = _response(reply, calls)
        found = _violations(case["expect"], calls, isinstance(reply, dict) and "calls" in reply)
        failures = list(dict.fromkeys(found + _failures(case, result, k, load)))
        if "judge" in case["expect"] and not failures:
            # Graded here, not in _failures, so planting faults never calls a model.
            judgments, failures = grader.grade(case, result, judge)
    except (Exception, SystemExit, asyncio.CancelledError) as problem:
        # An early sys.exit(0) in the application must not look like success.
        elapsed = perf_counter() - start
        failures = _violations(case["expect"], calls, True)
        if not failures or not isinstance(problem, ToolBlocked):
            # Otherwise the application did not crash by itself. Evals stopped it.
            error = f"{type(problem).__name__}: {problem}"[:300]
            failures.append(error)
    result = result or dict(output=None, calls=json.loads(json.dumps(calls)), sources=None, state=None, cost_usd=None)
    return dict(result, passed=not failures, error=error, failures=failures, latency_ms=round(elapsed * 1000, 3),
                **dict(judgments=judgments) if "judge" in case["expect"] else {})


def _percentile(values, share):
    """Nearest rank, so the result is a latency that really happened."""
    return sorted(values)[max(0, ceil(share * len(values)) - 1)]


def _summary(rows, cases, config):
    scored = [row for row in rows if row["trials"]]
    trials = [trial for row in scored for trial in row["trials"]]
    n = config["trials"]
    labels, ranks = defaultdict(lambda: [0, 0, 0, 0]), []
    for case, row in zip(cases, rows):
        if row["trials"] and "label" in case["expect"]:
            wanted = _fold(case["expect"]["label"])
            labels[wanted][3] += 1
            for trial in row["trials"]:
                given = _fold(trial["output"]) if trial["error"] is None else None
                labels[wanted][1] += 1
                if given is not None:
                    labels[given][2] += 1
                    labels[wanted][0] += given == wanted
        if row["trials"] and "sources" in case["expect"]:
            ranks += [score(t["sources"] or [], case["expect"]["sources"], config["k"]) for t in row["trials"]]
    wordings, verdicts = defaultdict(list), [j["verdict"] for t in trials for j in t.get("judgments", ())]
    originals = {row["id"]: row["pass_rate"] for row in scored}
    for case, row in zip(cases, rows):
        if row["trials"] and case.get("variant_of") in originals:
            wordings[case["variant_of"]].append(row["pass_rate"])
    times, costs = [t["latency_ms"] for t in trials], [t["cost_usd"] for t in trials]
    return dict(
        cases=len(rows), scored=len(scored), unreviewed=len(rows) - len(scored), trials_per_case=n,
        errors=sum(t["error"] is not None for t in trials),
        pass_rate=fmean(row["pass_rate"] for row in scored) if scored else None,
        pass_hat_k={str(k): fmean(comb(row["passes"], k) / comb(n, k) for row in scored) for k in range(1, n + 1)} if scored else {},
        latency_ms=dict(median=median(times), p95=_percentile(times, .95)) if times else None,
        cost_usd=sum(costs) if costs and None not in costs else None,
        labels={name: dict(precision=hit / given if given else None, recall=hit / actual if actual else None, cases=count)
                for name, (hit, actual, given, count) in sorted(labels.items())},
        retrieval=dict(recall=fmean(r["recall"] for r in ranks), reciprocal_rank=fmean(r["rr"] for r in ranks),
                       k=config["k"]) if ranks else None,
        # Present only when used, so older reports keep their exact shape.
        **dict(wording=dict(cases=len(wordings), changed=[i for i, rates in wordings.items()
                                                          if set(rates) != {originals[i]}])) if wordings else {},
        **dict(judge=dict(decisions=len(verdicts), passed=verdicts.count("pass"), failed=verdicts.count("fail"),
                   unsure=verdicts.count("abstain"), ungraded=verdicts.count(None))) if verdicts else {})


def _compare(rows, cases, baseline):
    try:
        old = {row["id"]: row for row in baseline["cases"]}
        _require(baseline["schema_version"] == 1 and all(
            row["digest"] and (row["pass_rate"] is None or _number(row["pass_rate"], 0, 1)) for row in old.values()), "")
    except (KeyError, TypeError, ValueError):
        raise ValueError("the baseline is not a report saved by ky-evals test --out") from None
    new = {row["id"]: row for row in rows}
    shared = [i for i in new if i in old and new[i]["digest"] == old[i]["digest"]
              and new[i]["pass_rate"] is not None and old[i]["pass_rate"] is not None]
    deltas = {i: new[i]["pass_rate"] - old[i]["pass_rate"] for i in shared}
    groups = defaultdict(list)
    for case in cases:
        if case["id"] in deltas:
            groups[("group", case["group"]) if "group" in case else ("case", case["id"])].append(deltas[case["id"]])
    means = [(fmean(values),) for values in groups.values()]
    return dict(cases=len(shared), difference=fmean(deltas.values()) if deltas else None,
                groups=len(groups), group_difference=fmean(m[0] for m in means) if means else None,
                group_interval_95=bootstrap_intervals(means, 5000, 0)[0] if len(means) >= MIN_FAMILIES else None,
                improved=[i for i in shared if deltas[i] > 0], regressed=[i for i in shared if deltas[i] < 0],
                changed=[i for i in new if i in old and new[i]["digest"] != old[i]["digest"]],
                added=[i for i in new if i not in old], removed=[i for i in old if i not in new])


def _blocked(rows, cases, summary, comparison, limits):
    """List every reason not to release. Unknown values block, and never count as zero."""
    if not summary["scored"]:
        return ["no reviewed cases were scored"]
    reasons = []
    if summary["unreviewed"] and not limits["allow_unreviewed"]:
        reasons.append("1 case still needs review" if summary["unreviewed"] == 1 else f"{summary['unreviewed']} cases still need review")
    for case, row in zip(cases, rows):
        if case.get("critical") and row["pass_rate"] != 1:
            reasons.append(f"critical case {row['id']} did not pass every trial")
    if summary["pass_rate"] < limits["min_pass_rate"]:
        reasons.append(f"pass rate {summary['pass_rate']:.1%} is below {limits['min_pass_rate']:.1%}")
    last = summary["pass_hat_k"][str(summary["trials_per_case"])]
    if limits["min_pass_hat_k"] is not None and last < limits["min_pass_hat_k"]:
        reasons.append(f"chance of passing all {summary['trials_per_case']} trials, {last:.1%}, is below {limits['min_pass_hat_k']:.1%}")
    if limits["max_p95_ms"] is not None and summary["latency_ms"]["p95"] > limits["max_p95_ms"]:
        reasons.append(f"95th percentile latency {summary['latency_ms']['p95']:.0f} ms is above {limits['max_p95_ms']:g} ms")
    if limits["max_cost_usd"] is not None:
        if summary["cost_usd"] is None:
            reasons.append("a cost limit is set but the application did not report every cost")
        elif summary["cost_usd"] > limits["max_cost_usd"]:
            reasons.append(f"cost ${summary['cost_usd']:.4f} is above ${limits['max_cost_usd']:.4f}")
    if comparison:
        if not comparison["cases"]:
            reasons.append("baseline shares no unchanged scored cases")
        if len(comparison["regressed"]) > limits["max_regressions"]:
            worse = len(comparison["regressed"])
            reasons.append(f"{worse} case{'' if worse == 1 else 's'} got worse than the baseline")
    return reasons


def _check_baseline(baseline):
    """Refuse, before the application runs, a baseline that cannot show what was loosened."""
    try:
        limits, trials = baseline["limits"], baseline["summary"]["trials_per_case"]
        _require(not baseline.get("partial") and type(trials) is int, "")
        for name, default in LIMITS.items():
            value = limits.get(name, default)
            _require(type(value) is bool if name == "allow_unreviewed" else value is default is None or _number(value), "")
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError("the baseline is not a report saved by ky-evals test --out on the whole suite: save a new baseline") from None


def _looser(name, new, old):
    if name == "allow_unreviewed":
        return new and not old
    return old is not None and (new is None or (new < old if name.startswith("min_") else new > old))


def _weakened(rows, baseline, limits, trials):
    """List what makes this run easier to pass than the accepted one. Only a new baseline approves it."""
    old, new = {row["id"]: row for row in baseline["cases"]}, {row["id"]: row for row in rows}
    # A draft that was never scored protected nothing.
    scored = [i for i, row in old.items() if row["pass_rate"] is not None]
    kept = [i for i in scored if i in new]
    changed = [i for i in kept if new[i]["digest"] != old[i]["digest"]]
    differ = set()
    for i in changed:
        before, after = old[i].get("files"), new[i].get("files")
        if isinstance(before, dict) and isinstance(after, dict):
            differ |= {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
    why = "the case, its check code or k differs, or an older Evals saved the baseline"
    why += f"; check files that differ: {', '.join(sorted(differ))}" if differ else ""
    found = [(label, ids) for label, ids in (
        ("removed since the baseline", [i for i in scored if i not in new]),
        ("changed since the baseline", changed),
        ("no longer scored", [i for i in kept if new[i]["pass_rate"] is None]),
        ("no longer critical", [i for i in kept if old[i].get("critical") and not new[i].get("critical")])) if ids]
    reasons = [f"{label}: {', '.join(ids)}" for label, ids in found]
    reasons = [f"{r} ({why})" if r.startswith("changed") else r for r in reasons]
    before = baseline["limits"]
    reasons += [f"limit {name} is looser than in the baseline" for name, default in LIMITS.items()
                if _looser(name, limits[name], before.get(name, default))]
    if trials < baseline["summary"]["trials_per_case"]:
        reasons.append(f"{trials} trials per case is fewer than the {baseline['summary']['trials_per_case']} in the baseline")
    return [*reasons, "review the change, then save a new baseline with --out"] if reasons else []


def run_suite(path="evals/suite.json", *, baseline=None, trials=None, only=None, progress=lambda message: None):
    """Run a suite and return its report. report["passed"] is the release decision.

    Runs your application and its tools, one case at a time. Use test doubles for real side effects.
    """
    path = Path(path).resolve()
    config, cases = _load_suite(path, trials)
    if baseline is not None:
        _require(not only, "a run of selected cases cannot be compared with a baseline")
        _check_baseline(baseline)
    if only:
        _require(not set(only) - {case["id"] for case in cases}, f"no such case: {sorted(set(only) - {c['id'] for c in cases})}")
        cases = [case for case in cases if case["id"] in only or case.get("variant_of") in only]
    load = _loader(path.parent)
    # Keep application output out of the machine-readable report.
    places = {str(path.parent.parent), str(path.parent), str(Path.cwd())}
    roots = list(dict.fromkeys(Path(place).resolve() for place in sys.path if place in places))
    with redirect_stdout(sys.stderr):
        app = load(config["app"])
        checks = dict.fromkeys(case["expect"]["custom"] for case in cases if "custom" in case.get("expect", {}))
        for target in checks:
            load(target)
            checks[target] = grader.identity(target, path.parent)
        judged = any("judge" in case.get("expect", {}) for case in cases)
        judge = load(config["judge"]) if judged else None
        judge_code = grader.identity(config["judge"], path.parent) if judged else None
        covers = _check_files(config, cases, path, roots, progress)
        rows, loop = [], asyncio.new_event_loop()
        for case in cases:
            ready = bool(case.get("expect")) and "todo" not in case
            runs = [_trial(app, case, config["k"], load, loop, judge) for _ in range(config["trials"])] if ready else []
            passes = sum(run["passed"] for run in runs)
            # What decides a pass besides the case itself. Plain cases keep the digest of older reports.
            expect = case.get("expect", {})
            decides = [judge_code] if "judge" in expect else []
            decides += [["custom", checks[expect["custom"]]]] if "custom" in expect else []
            decides += [["k", config["k"]]] if "sources" in expect else []
            used = [covers[target] for target in ([config["judge"]] if "judge" in expect else [])
                    + ([expect["custom"]] if "custom" in expect else [])]
            extra = {name: digest for _, files in used for name, digest in files.items()}
            decides += [["files", sorted(extra.items())]] if extra else []
            files = {**{name: digest for own, _ in used for name, digest in own.items()}, **extra}
            rows.append(dict(id=case["id"], method=case.get("method"), group=case.get("group"),
                             digest=_digest([case["input"], expect, *decides]),
                             **dict(critical=True) if case.get("critical") else {},
                             **dict(files=files) if files else {},
                             input_digest=_digest(case["input"]),
                             status="unreviewed" if not ready else "pass" if passes == len(runs) else "flaky" if passes else "fail",
                             passes=passes, pass_rate=passes / len(runs) if runs else None, trials=runs))
            progress(f"{len(rows)}/{len(cases)} {case['id']}: {rows[-1]['status']}")
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()
    summary = _summary(rows, cases, config)
    comparison = _compare(rows, cases, baseline) if baseline is not None else None
    blocked = _blocked(rows, cases, summary, comparison, config["limits"])
    if comparison:
        blocked += _weakened(rows, baseline, config["limits"], config["trials"])
    if only:
        blocked.insert(0, "only selected cases ran, so this is not a release decision")
    tested = {row["method"] for row in rows if row["trials"]}
    tested |= {key for key, ran in (("prompt_sensitivity", summary.get("wording")), ("rubric", summary.get("judge"))) if ran}
    wanted = config["methods"] or sorted(tested - {None})
    return dict(schema_version=1, evals_version=__version__, passed=not blocked, blocked=blocked, partial=bool(only),
                summary=summary, limits=config["limits"], comparison=comparison,
                coverage=dict(tested=[m for m in wanted if m in tested], untested=[m for m in wanted if m not in tested]),
                cases=rows)


def _percent(value):
    return "n/a" if value is None else f"{value:.1%}"


def markdown(report, plain=False):
    """Escape application text for Markdown, or keep it readable for a terminal."""
    from .advise import _safe

    def cell(text):
        if plain:
            return "".join(c for c in " ".join(text.split()) if c.isprintable())
        return _safe(text).replace("|", "\\|")

    summary, comparison = report["summary"], report["comparison"]
    n = summary["trials_per_case"]
    lines = [f"# Evals: {'passed' if report['passed'] else 'blocked'}{' (selected cases only)' if report['partial'] else ''}", ""]
    if report["blocked"]:
        lines += [*(f"- {cell(reason)}" for reason in report["blocked"]), ""]
    lines += ["| Measure | Result |", "| --- | --- |",
              f"| Cases scored | {summary['scored']} of {summary['cases']} |",
              f"| Pass rate | {_percent(summary['pass_rate'])} |"]
    if n > 1 and summary["scored"]:
        lines.append(f"| Chance of passing {n} times in a row | {_percent(summary['pass_hat_k'][str(n)])} |")
    if summary["errors"]:
        lines.append(f"| Trials that crashed | {summary['errors']} |")
    if summary["latency_ms"]:
        lines.append(f"| Latency, median and 95th percentile | {summary['latency_ms']['median']:.0f} ms, {summary['latency_ms']['p95']:.0f} ms |")
    if summary["cost_usd"] is not None:
        lines.append(f"| Reported cost | ${summary['cost_usd']:.4f} |")
    if summary["retrieval"]:
        r = summary["retrieval"]
        lines.append(f"| Recall@{r['k']}, reciprocal rank@{r['k']} | {_percent(r['recall'])}, {r['reciprocal_rank']:.2f} |")
    if summary.get("wording"):
        w = summary.get("wording")
        lines.append(f"| Reworded cases with a different pass rate | {len(w['changed'])} of {w['cases']} |")
    if summary.get("judge"):
        j = summary.get("judge")
        lines.append(f"| Decisions by an AI grader, not checked against human labels | {j['decisions']}: {j['passed']} passed, "
                     f"{j['failed']} failed, {j['unsure']} unsure, {j['ungraded']} not graded |")
    if comparison and comparison["cases"]:
        interval = comparison["group_interval_95"]
        lines.append(f"| Change from baseline on {comparison['cases']} matching cases | {comparison['difference']:+.1%} |")
        lines.append(f"| Improved, got worse | {len(comparison['improved'])}, {len(comparison['regressed'])} |")
        if interval:
            lines.append(f"| Mean change across {comparison['groups']} groups, 95% interval | {comparison['group_difference']:+.1%}, {interval[0]:+.1%} to {interval[1]:+.1%} |")
    lines.append("")
    if summary["labels"]:
        lines += ["| Label | Precision | Recall | Cases |", "| --- | --- | --- | --- |",
                  *(f"| {cell(name)} | {_percent(row['precision'])} | {_percent(row['recall'])} | {row['cases']} |"
                    # A label nobody expected is an application reply, which stays out of the summary.
                    for name, row in summary["labels"].items() if row["cases"]), ""]
    worse = set(comparison["regressed"]) if comparison else set()
    problems = [row for row in report["cases"] if row["status"] != "pass" or row["id"] in worse]
    if problems:
        lines += ["| Case | Result | Why |", "| --- | --- | --- |"]
        for row in problems:
            reason = next((t["failures"][0] for t in row["trials"] if t["failures"]), "Needs a reviewed expectation")
            result = row["status"] + (f" ({row['passes']} of {n})" if row["trials"] else "") + (", got worse" if row["id"] in worse else "")
            lines.append(f"| {cell(row['id'])} | {result} | {cell(reason)} |")
        lines.append("")
    if summary.get("wording") and summary["wording"]["changed"]:
        lines += [f"Wording changed the result of: {', '.join(map(cell, summary['wording']['changed']))}."
                  + (" With one trial, that can be chance." if n == 1 else ""), ""]
    if comparison and (comparison["changed"] or comparison["removed"]):
        lines += [f"Not compared: {len(comparison['changed'])} changed, {len(comparison['removed'])} removed.", ""]
    if report["coverage"]["untested"]:
        questions = {m["id"]: m["question"] for m in methods()}
        lines += ["Recommended checks with no scored case:", "",
                  *(f"- {questions[key]} (`{key}`)" for key in report["coverage"]["untested"]), ""]
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ky-evals test", description=__doc__,
                                     epilog="Exits 0 when the release passes, 1 when it is blocked and 2 for invalid input.")
    parser.add_argument("suite", nargs="?", type=Path, default=Path("evals/suite.json"))
    parser.add_argument("--baseline", type=Path, help="report from an accepted run")
    parser.add_argument("--trials", type=int, help="override the number of attempts per case")
    parser.add_argument("--case", action="append", help="run only this case ID, repeatable")
    parser.add_argument("--out", type=Path, help="save the full report, including application output, to a new file")
    parser.add_argument("--markdown", type=Path, help="append a summary without application output to this file")
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        _require(not (args.case and args.out), "a run of selected cases cannot be saved as a baseline")
        _require(not (args.out and args.out.exists()), f"{args.out} already exists")
        _require(not args.out or args.out.parent.is_dir(), f"{args.out.parent if args.out else ''} is not a folder")
        # The application may change the working folder while it runs.
        args.out, args.markdown = (path and path.absolute() for path in (args.out, args.markdown))
        baseline = _load(args.baseline.read_bytes()) if args.baseline else None
        report = run_suite(args.suite, baseline=baseline, trials=args.trials, only=args.case,
                           progress=lambda message: print(message, file=sys.stderr, flush=True))
        if args.out:
            with args.out.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2, allow_nan=False)
        if args.markdown:
            with args.markdown.open("a", encoding="utf-8", errors="backslashreplace") as stream:
                stream.write(markdown(report))
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False) if args.json else markdown(report, plain=True))
    return int(not report["passed"])


if __name__ == "__main__":
    sys.exit(main())
