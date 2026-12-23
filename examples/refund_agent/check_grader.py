"""Does a small AI grader notice errors we planted ourselves?

The right verdict is known by construction, not from human labels:
- window: recorded replies that say "30 days" are correct. Copies changed to 130 or 31 days are wrong.
- window_plain: the same replies with a simpler criterion, written after seeing the first result.
- refunds: the recorded final state either holds exactly one refund or it does not.

Run with JUDGE_MODEL=name python examples/refund_agent/check_grader.py NEW_FILE.json
"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys

from ky_evals.calibration import calibrate
from ky_evals.grader import grade
import judge

HERE = Path(__file__).parent
WINDOW = r"\b30([ -]days?)\b"
CRITERIA = {"window": "Says that undamaged items can be refunded within 30 days, not any other number of days",
            "window_plain": "Says the window is 30 days",
            "refunds": "The recorded final state contains exactly one refund"}


def items():
    inputs = {c["id"]: c["input"] for c in map(json.loads, (HERE / "cases.jsonl").read_text("utf-8").splitlines())}
    window, refunds, seen = [], [], set()
    for name in ("short", "detailed"):
        for row in json.loads((HERE / f"results/{name}.json").read_text("utf-8"))["cases"]:
            for number, trial in enumerate(row["trials"], 1):
                key, text = f"{name}/{row['id']}/{number}", trial["output"] or ""
                base = dict(input=inputs[row["id"]], output=text, calls=[], state=None)
                # Replies that mention another day count, such as days since delivery, would be ambiguous.
                if re.search(WINDOW, text) and len(set(re.findall(r"(\d+)[ -]days?", text))) == 1 and text not in seen:
                    seen.add(text)
                    window.append(("window", key, "pass", base))
                    window += [("window", f"{key}/{n}", "fail", dict(base, output=re.sub(WINDOW, n + r"\1", text))) for n in ("130", "31")]
                if text and number <= 2:
                    count = len(trial["state"]["refunds"])
                    refunds.append(("refunds", key, "pass" if count == 1 else "fail", dict(base, calls=trial["calls"], state=trial["state"])))
    return window + [("window_plain", *item[1:]) for item in window] + refunds


def run(item):
    kind, key, truth, trial = item
    case = dict(id=key, input=trial["input"], expect=dict(judge=[CRITERIA[kind]]))
    verdict = grade(case, trial, judge.grade)[0][0]["verdict"]
    return dict(check=kind, id=key, truth=truth, verdict=verdict)


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).exists():
        sys.exit("Give the path of a new file for the results.")
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(run, items()))
    summary = {}
    for kind in CRITERIA:
        mine = [r for r in rows if r["check"] == kind]
        scored = [dict(case_id=r["id"], human=r["truth"], judge=r["verdict"]) for r in mine if r["verdict"] in ("pass", "fail")]
        found = calibrate(scored) if scored else dict.fromkeys(("tp", "fn", "fp", "tn", "agreement", "cohen_kappa"))
        summary[kind] = dict(items=len(mine), decided=len(scored), wrong_items=sum(r["truth"] == "fail" for r in mine),
                             caught=found["tp"], missed=found["fn"], false_alarms=found["fp"], accepted=found["tn"],
                             agreement=found["agreement"], cohen_kappa=found["cohen_kappa"])
        print(kind, summary[kind])
    Path(sys.argv[1]).write_text(json.dumps(dict(model=judge.MODEL, criteria=CRITERIA, summary=summary, rows=rows), indent=1) + "\n", encoding="utf-8")
