"""Audit recorded multi-turn sessions. Read a JSON array from stdin or use --demo."""
import argparse
from copy import deepcopy
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

from .__main__ import unique_keys
from .design import actions
from .metrics import _check_ids

COUNTERS = ("input_tokens", "output_tokens", "cost_microusd")
CONTRACT = ("turn", "prompt", "expected", "target", "forbidden")
FIELDS = {*CONTRACT, *COUNTERS, "actual", "observed", "latency_ms"}


def demo(defect=False):
    """Two synthetic phrasing variants with a user correction on turn two."""
    rows = []
    for group, key, prompt in (("direct", "refund-a", "Check refund eligibility for A"),
                               ("paraphrase", "refund-b", "Can I get my money back for A?")):
        turns = []
        for i, (message, order) in enumerate([(prompt, "A"), ("I meant B. Only check eligibility.", "B")], 1):
            lookup = {"tool":"lookup", "args":{"order":order}}
            actual = [deepcopy(lookup)]
            if defect and key == "refund-b" and i == 1:
                actual.append({"tool":"refund", "args":{"order":order}})
            turns.append(dict(turn=i, prompt=message, expected=[lookup], actual=actual,
                              target={"order":order}, observed={"order":order}, forbidden=["refund"],
                              input_tokens=50*i, output_tokens=20, cost_microusd=150,
                              latency_ms=100*i))
        rows.append(dict(id=key, family="refund", group=group, turns=turns))
    return rows


def _digest(value):
    raw = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def audit(rows):
    """Score exact traces, preserving earlier failures and excluding raw prompts."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty array of conversations")
    sessions = {}
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"id","family","group","turns"}:
            raise ValueError("invalid conversation fields")
        for field in ("id","family","group"):
            _check_ids([row[field]], field)
        if row["id"] in sessions or not isinstance(row["turns"], list) or not row["turns"]:
            raise ValueError("conversation IDs must be unique and turns nonempty")
        sessions[row["id"]] = row
    issues, failed, times, contract = [], [], [], []
    groups, families = defaultdict(list), defaultdict(list)
    usage = dict.fromkeys(COUNTERS, 0)
    for key, row in sorted(sessions.items()):
        ok = True
        turns = []
        for i, item in enumerate(row["turns"], 1):
            if not isinstance(item, dict) or item.keys() != FIELDS:
                raise ValueError(f"invalid fields at turn {i}")
            if type(item["turn"]) is not int or item["turn"] != i:
                raise ValueError("turns must be consecutive starting at one")
            _check_ids([item["prompt"]], "prompt")
            _check_ids(item["forbidden"], "forbidden")
            for field in (*COUNTERS, "latency_ms"):
                if type(item[field]) is not int or item[field] < 0:
                    raise ValueError(f"{field} must be a nonnegative integer")
            for field in COUNTERS:
                usage[field] += item[field]
            times.append(item["latency_ms"])
            result = actions(item["expected"], item["actual"], item["target"], item["observed"])
            forbidden = set(item["forbidden"])
            if any(c["tool"] in forbidden for c in item["expected"]):
                raise ValueError("expected call violates forbidden tool policy")
            rules = []
            if result["mismatched_indices"]:
                rules.append("calls")
            if not result["state_matches"]:
                rules.append("state")
            if any(c["tool"] in forbidden for c in item["actual"]):
                rules.append("forbidden_tool")
            if rules:
                ok = False
                issues.append(dict(id=key, turn=i, rules=rules))
            turns.append({field:item[field] for field in CONTRACT})
        contract.append([key, row["family"], row["group"], turns])
        if not ok:
            failed.append(key)
        groups[row["group"]].append(ok)
        families[row["family"]].append(ok)
    usage.update(turns=len(times), p95_ms=sorted(times)[(95*len(times)-1)//100])
    paired = {k:v for k,v in families.items() if len(v) >= 2}
    discordant = sorted(k for k,v in paired.items() if len(set(v)) > 1)
    return dict(schema_version=1, contract_sha256=_digest(contract), run_sha256=_digest(rows),
                total=len(rows), failed=failed, issues=issues, usage=usage,
                groups={k:dict(total=len(v), passed=sum(v), rate=sum(v)/len(v))
                        for k,v in groups.items()},
                paired_families=len(paired), discordant_families=discordant,
                family_agreement=1-len(discordant)/len(paired) if paired else None)


def compare_runs(before, after):
    previous, current = audit(before), audit(after)
    if previous["contract_sha256"] != current["contract_sha256"]:
        raise ValueError("comparison requires the same conversations and reviewed expectations")
    return dict(baseline=previous, candidate=current, **_changes(previous, current))


def _changes(previous, current):
    old, new = set(previous["failed"]), set(current["failed"])
    return dict(regressions=sorted(new-old),
                recoveries=sorted(old-new), persistent_failures=sorted(old & new),
                usage_delta={k: v-previous["usage"][k] for k,v in current["usage"].items()})


def history(runs):
    """Compare successive runs in caller-supplied chronological order."""
    timeline = []
    previous = None
    for index, rows in enumerate(runs, 1):
        current = audit(rows)
        entry = dict(run=index, report=current)
        if previous is not None:
            if current["contract_sha256"] != previous["contract_sha256"]:
                raise ValueError("history requires identical evaluation contracts")
            entry.update(_changes(previous, current))
        timeline.append(entry)
        previous = current
    if len(timeline) < 2:
        raise ValueError("history requires at least two runs")
    return timeline


def _load(raw):
    return json.loads(raw.decode("utf8"), object_pairs_hook=unique_keys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--history", nargs="+", type=Path, help="ordered input files, oldest first")
    mode.add_argument("--baseline", type=Path)
    mode.add_argument("--example", action="store_true", help="print clean input JSON")
    args = parser.parse_args()
    try:
        if args.example:
            print(json.dumps(demo(), indent=2))
            return 0
        if args.history:
            timeline = history(_load(path.read_bytes()) for path in args.history)
            print(json.dumps(timeline, indent=2, allow_nan=False, sort_keys=True))
            return int(bool(timeline[-1]["report"]["failed"]))
        if args.demo:
            result = compare_runs(demo(), demo(True))
        else:
            candidate = _load(sys.stdin.buffer.read())
            result = compare_runs(_load(args.baseline.read_bytes()), candidate) if args.baseline else audit(candidate)
        print(json.dumps(result, indent=2, allow_nan=False, sort_keys=True))
        return int(bool(result.get("candidate", result)["failed"]))
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
