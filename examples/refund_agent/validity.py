"""Does a higher mutation score go with catching more real failures?

Removes every combination of check types from the refund suite. For each weaker suite it compares the
planted faults still caught with the recorded failing cases still caught. Runs no model.
"""
from itertools import combinations
import json
from pathlib import Path

from ky_evals.mutate import FAULTS, _actions, _mutant, _passes
from ky_evals.suite import _load_suite, _loader

HERE = Path(__file__).parent


def study():
    config, cases = _load_suite(HERE / "suite.json", None)
    load, k = _loader(HERE), config["k"]
    kinds = sorted({kind for case in cases for kind in case["expect"]})
    planted, failed = [], []
    for name in ("short", "detailed"):
        rows = {r["id"]: r["trials"] for r in json.loads((HERE / f"results/{name}.json").read_text("utf-8"))["cases"]}
        passing = {case["id"]: [t for t in rows[case["id"]] if t["passed"]] for case in cases}
        found = {i: [(t["calls"][c], key, t["state"][key][j]) for t in trials for c, key, j in _actions(t, set())]
                 for i, trials in passing.items()}
        for case in cases:
            broken = [t for t in rows[case["id"]] if not t["passed"]]
            if broken:
                failed.append((case, broken))
            others = [d for i, donors in found.items() if i != case["id"] for d in donors]
            for fault in FAULTS:
                mutants = [m for m in (_mutant(fault, t, set(), others) for t in passing[case["id"]]) if m]
                if mutants:
                    planted.append((case, mutants))

    def caught(groups, dropped):
        """A group counts as caught only when every trial in it is caught."""
        total = 0
        for case, trials in groups:
            weaker = dict(case, expect={key: v for key, v in case["expect"].items() if key not in dropped})
            total += not any(_passes(weaker, t, k, load) for t in trials)
        return total

    rows = [dict(dropped=list(dropped), planted=caught(planted, dropped), failures=caught(failed, dropped))
            for size in range(len(kinds)) for dropped in combinations(kinds, size)]
    return dict(kinds=kinds, planted=len(planted), failures=len(failed), suites=rows)


def agreement(rows):
    """Of the pairs where both measures differ, count those they order the same way."""
    same = different = 0
    for a, b in combinations(rows, 2):
        product = (a["planted"] - b["planted"]) * (a["failures"] - b["failures"])
        same, different = same + (product > 0), different + (product < 0)
    return same, different


if __name__ == "__main__":
    result = study()
    print(f"{result['planted']} planted faults, {result['failures']} failing cases")
    for row in result["suites"]:
        print(f"{row['planted']:3} {row['failures']:3}  without {', '.join(row['dropped']) or 'nothing'}")
    print("same order, opposite order:", agreement(result["suites"]))
    for size in range(1, len(result["kinds"])):
        rows = [r for r in result["suites"] if len(r["dropped"]) == size]
        print(f"  {size} removed:", agreement(rows))
