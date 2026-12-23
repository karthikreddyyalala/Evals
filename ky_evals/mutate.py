"""Plant faults in recorded results and report which ones the suite would miss."""
import argparse
from contextlib import redirect_stdout
import copy
import json
from pathlib import Path
import re
import sys

from .conversations import _digest, _load
from .design import _canonical
from .suite import _failures, _load_suite, _loader, _require

# Name: what went wrong, and what to check when no tested fix can be offered.
FAULTS = {
    "blank_reply": ("The reply was blank", "Check something the reply must say."),
    "wrong_number": ("Every number in the reply was wrong", "Match the whole number the reply must state."),
    "extra_digit": ("Every number in the reply gained a leading digit", "Match the whole number the reply must state."),
    "repeated_action": ("An action ran twice", "Compare the final state or the exact calls."),
    "missing_action": ("An action never ran, but the reply did not change", "Compare the final state or the exact calls."),
    "wrong_value": ("An action used a wrong value", "Compare the final state or the exact calls."),
    "unexpected_action": ("An action from another case also ran", "Forbid the tool or compare the final state."),
    "lost_sources": ("Every source was lost", "Check the sources the reply needs."),
}
# A digit run that starts a number. Digits inside an ID such as A-101 are left alone.
_NUMBER = r"(?<![\w.,-])\d+(?!\w)"


def _numbers(value, change):
    """Change the numbers a reader would see, in text or in structured output."""
    if isinstance(value, str):
        return re.sub(_NUMBER, lambda m: change(m[0]), value)
    if isinstance(value, dict):
        return {key: _numbers(item, change) for key, item in value.items()}
    if isinstance(value, list):
        return [_numbers(item, change) for item in value]
    return json.loads(re.sub(r"\d+", lambda m: change(m[0]), str(value), count=1)) if type(value) in (int, float) else value


def _actions(trial, named):
    """Find calls that changed something: (call position, state key, entry position).

    ponytail: an entry counts only when all its fields came from the call, so entries with
    generated IDs are skipped. Record state before and after each call if that matters.
    """
    if trial["state"] is None:
        return [(i, None, None) for i, call in enumerate(trial["calls"]) if call["tool"] in named]
    found, used = [], set()
    for i, call in enumerate(trial["calls"]):
        for key, entries in trial["state"].items():
            spot = next((j for j, entry in enumerate(entries if isinstance(entries, list) else ())
                         if (key, j) not in used and isinstance(entry, dict) and entry
                         and all(k in call["args"] and call["args"][k] == v for k, v in entry.items())), None)
            if spot is not None:
                used.add((key, spot))
                found.append((i, key, spot))
                break
    return found


def _mutant(fault, trial, named, donors):
    """Return a changed copy of the trial, or None when the fault cannot apply."""
    new = copy.deepcopy(trial)
    if fault == "blank_reply":
        new["output"] = "" if isinstance(trial["output"], str) else {} if isinstance(trial["output"], dict) else None
    elif fault == "wrong_number":
        new["output"] = _numbers(trial["output"], lambda digits: str(int(digits) + 1))
    elif fault == "extra_digit":
        new["output"] = _numbers(trial["output"], lambda digits: "1" + digits)
    elif fault == "lost_sources":
        new["sources"] = [] if trial["sources"] else trial["sources"]
    elif fault == "unexpected_action":
        for call, key, entry in donors:
            fits = trial["state"] is None if key is None else isinstance((trial["state"] or {}).get(key), list)
            if fits and call not in trial["calls"]:
                new["calls"].append(copy.deepcopy(call))
                if key is not None:
                    new["state"][key].append(copy.deepcopy(entry))
                break
    else:
        found = _actions(trial, named)
        if not found:
            return None
        i, key, j = found[0]
        # The call and its effect change together. Changing one alone could not really happen.
        for items, at in [(new["calls"], i)] + ([(new["state"][key], j)] if key is not None else []):
            if fault == "repeated_action":
                items.insert(at + 1, copy.deepcopy(items[at]))
            elif fault == "missing_action":
                del items[at]
            else:
                target = items[at]["args"] if items is new["calls"] else items[at]
                for name, value in target.items():
                    if type(value) in (int, float):
                        target[name] = value + 1
    return None if _canonical(new) == _canonical(trial) else new


def _passes(case, trial, k, load):
    try:
        return not _failures(case, copy.deepcopy(trial), k, load)
    except Exception:
        # The suite counts a check that crashes as a failure too.
        return False


def _same(trials, key):
    """Return the recorded value when every passing trial agrees on it."""
    return trials[0][key] if len({_canonical(t[key]) for t in trials}) == 1 else None


def _drafts(fault, case, trials):
    expect = case["expect"]
    if fault in ("wrong_number", "extra_digit") and "matches" not in expect:
        for text in expect.get("contains", ()):
            if re.search(r"\d", text):
                yield {"matches": r"(?i)\b" + re.escape(text).replace("\\ ", " ") + r"\b"}
        texts = [t["output"] if isinstance(t["output"], str) else "" for t in trials]
        for number in dict.fromkeys(re.findall(_NUMBER, texts[0])):
            yield {"matches": rf"\b{number}\b"}
    if fault == "lost_sources":
        shared = [s for s in trials[0]["sources"] or () if all(s in (t["sources"] or ()) for t in trials)]
        if shared:
            yield {"sources": shared}
    if fault.endswith("action") or fault == "wrong_value":
        state, calls = _same(trials, "state"), _same(trials, "calls")
        if state is not None and "state" not in expect:
            yield {"state": state}
        if calls is not None and "calls" not in expect:
            yield {"calls": calls}


def _fix(fault, case, trials, missed, k, load):
    """Offer a check only if it catches every missed fault and still accepts every recording."""
    for draft in _drafts(fault, case, trials):
        stronger = dict(case, expect=dict(case["expect"], **draft))
        if all(_passes(stronger, t, k, load) for t in trials) and not any(_passes(stronger, m, k, load) for m in missed):
            return draft


def mutate(report, path="evals/suite.json"):
    """Measure what a suite notices, using a report saved by `ky-evals test --out`.

    Does not run your application. Your own custom checks do run, on changed copies of the recording.
    """
    path = Path(path).resolve()
    config, cases = _load_suite(path, None)
    k = config["k"]
    try:
        _require(report["schema_version"] == 1, "")
        rows = {row["id"]: row for row in report["cases"]}
        for row in rows.values():
            _require(isinstance(row["digest"], str), "")
            for trial in row["trials"]:
                _require(type(trial["passed"]) is bool and isinstance(trial["state"], (dict, type(None)))
                         and all(isinstance(c["tool"], str) and isinstance(c["args"], dict) for c in trial["calls"]), "")
                trial["output"], trial["sources"]
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError("the recording is not a report saved by ky-evals test --out") from None

    load, excluded, kept = _loader(path.parent), {}, []
    with redirect_stdout(sys.stderr):
        for case in cases:
            row = rows.get(case["id"])
            reason = None
            if not case.get("expect") or "todo" in case:
                reason = "the case still needs review"
            elif "judge" in case["expect"]:
                reason = "an AI grader checks this case, and planting faults never calls it"
            elif row is None:
                reason = "the case was not recorded"
            elif "input_digest" in row:
                if row["input_digest"] != _digest(case["input"]):
                    reason = "the input changed since this recording"
            elif row["digest"] != _digest([case["input"], case["expect"]]):
                reason = "this older recording cannot prove its input is unchanged"
            if reason is None:
                if "custom" in case["expect"]:
                    load(case["expect"]["custom"])
                recorded = [t for t in row["trials"] if t["passed"]]
                trials = [t for t in recorded if _passes(case, t, k, load)]
                if trials:
                    kept.append((case, trials))
                    continue
                reason = "the recorded trials do not pass these checks" if recorded else "no passing trial was recorded"
            excluded[case["id"]] = reason
        _require(kept, "no recorded trial passes this suite, so there is nothing to measure")

        # Without state, a tool that some case forbids is one with consequences.
        named = {tool for case in cases for tool in case.get("expect", {}).get("forbids_tools", ())}
        donors = {}
        for case, trials in kept:
            donors[case["id"]] = [(t["calls"][i], key, None if key is None else t["state"][key][j])
                                  for t in trials for i, key, j in _actions(t, named)]
        results = []
        for case, trials in kept:
            others = [d for name, found in donors.items() if name != case["id"] for d in found]
            faults = []
            for fault in FAULTS:
                mutants = [m for m in (_mutant(fault, t, named, others) for t in trials) if m is not None]
                missed = [m for m in mutants if _passes(case, m, k, load)]
                faults.append(dict(fault=fault, status="missed" if missed else "caught" if mutants else "not_applicable",
                                   mutants=len(mutants), survived=len(missed),
                                   fix=_fix(fault, case, trials, missed, k, load) if missed else None))
            results.append(dict(id=case["id"], trials=len(trials), faults=faults))
    counts = {status: sum(f["status"] == status for row in results for f in row["faults"])
              for status in ("caught", "missed", "not_applicable")}
    planted = counts["caught"] + counts["missed"]
    return dict(schema_version=1, score=counts["caught"] / planted if planted else None, planted=planted, **counts,
                excluded=excluded, cases=results)


def markdown(result, plain=False):
    from .advise import _safe

    def cell(text):
        return "".join(c for c in text if c.isprintable()) if plain else _safe(text).replace("|", "\\|")

    lines = ["# Would your tests notice?", ""]
    if result["score"] is None:
        lines += ["No fault could be planted in these recordings.", ""]
    else:
        lines += [f"Your suite caught {result['caught']} of {result['planted']} planted faults ({result['score']:.0%}).", "",
                  "| Fault | Caught | Missed in |", "| --- | --- | --- |"]
    for name, (title, _) in FAULTS.items():
        found = {row["id"]: f["status"] for row in result["cases"] for f in row["faults"] if f["fault"] == name}
        missed = [case for case, status in found.items() if status == "missed"]
        total = sum(status != "not_applicable" for status in found.values())
        if total:
            lines.append(f"| {title} | {total - len(missed)} of {total} | {cell(', '.join(missed)) or 'none'} |")
    lines.append("")
    if result["missed"]:
        lines += ["Draft checks. Each one catches the fault and still accepts every recorded pass. Review them, because a",
                  "recorded pass can be wrong and other outcomes may be fine too.", ""]
        for row in result["cases"]:
            advice = {}
            for fault in row["faults"]:
                if fault["status"] == "missed":
                    text = json.dumps(fault["fix"], ensure_ascii=False) if fault["fix"] else FAULTS[fault["fault"]][1]
                    advice.setdefault(text, None)
            lines += [f"- {cell(row['id'])}: {cell(text)}" for text in advice]
        lines.append("")
    if result["excluded"]:
        lines += ["Not measured:", "", *(f"- {cell(case)}: {reason}" for case, reason in result["excluded"].items()), ""]
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ky-evals mutate", description=__doc__,
                                     epilog="Exits 0 when the report is complete and 2 for invalid input.")
    parser.add_argument("report", type=Path, help="report saved by ky-evals test --out")
    parser.add_argument("suite", nargs="?", type=Path, default=Path("evals/suite.json"))
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        result = mutate(_load(args.report.read_bytes()), args.suite)
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False) if args.json else markdown(result, plain=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
