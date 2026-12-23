"""Plant small bugs in the code that decides a release, and list the ones our tests miss.

Run with: python scripts/mutation_test.py [module ...]
"""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# The modules that can turn a bad release into a pass, and the tests responsible for them.
TESTS = {name: ["tests.test_hostile", "tests.test_suite", "tests.test_grader", "tests.test_trace", "tests.test_mutate",
                "tests.test_refund_agent", "tests.test_properties", "tests.test_contracts"] for name in ("suite", "grader", "trace", "mutate")}
TESTS["metrics"] = ["tests.test_metrics", *TESTS["suite"]]
TESTS["calibration"] = ["tests.test_calibration", *TESTS["grader"]]
SWAPS = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
         ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.And: ast.Or, ast.Or: ast.And,
         ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}


def _edits(node):
    """Yield (description, function that plants one bug in this node)."""
    if isinstance(node, ast.Compare):
        for i, op in enumerate(node.ops):
            if type(op) in SWAPS:
                yield f"{type(op).__name__} to {SWAPS[type(op)].__name__}", lambda n, i=i, op=op: n.ops.__setitem__(i, SWAPS[type(op)]())
    elif isinstance(node, (ast.BoolOp, ast.BinOp)) and type(node.op) in SWAPS:
        yield f"{type(node.op).__name__} to {SWAPS[type(node.op)].__name__}", lambda n: setattr(n, "op", SWAPS[type(n.op)]())
    elif isinstance(node, ast.Constant) and type(node.value) is bool:
        yield f"{node.value} to {not node.value}", lambda n: setattr(n, "value", not n.value)
    elif isinstance(node, ast.Constant) and type(node.value) in (int, float):
        yield f"{node.value} to {node.value + 1}", lambda n: setattr(n, "value", n.value + 1)
    elif isinstance(node, (ast.If, ast.IfExp)):
        for value in (True, False):
            yield f"condition always {value}", lambda n, value=value: setattr(n, "test", ast.Constant(value))
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        yield "statement removed", lambda n: setattr(n, "value", ast.Constant(None))


def mutants(source):
    """Return (line, description, changed source) for every bug this script knows how to plant."""
    tree, found = ast.parse(source), []
    for index, node in enumerate(ast.walk(tree)):
        for name, edit in _edits(node):
            changed = copy.deepcopy(tree)
            edit(next(n for i, n in enumerate(ast.walk(changed)) if i == index))
            found.append((node.lineno, name, ast.unparse(ast.fix_missing_locations(changed))))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="*", default=list(TESTS))
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    parser.add_argument("--json", type=Path, help="save every result to this file")
    args = parser.parse_args()
    jobs = []
    for module in args.modules:
        source = (ROOT / f"ky_evals/{module}.py").read_text(encoding="utf-8")
        jobs += [(module, line, name, text, source.splitlines()[line - 1].strip()) for line, name, text in mutants(source)]
    with tempfile.TemporaryDirectory() as folder:
        copies = queue.Queue()
        for number in range(args.workers):
            place = Path(folder) / str(number)
            for part in ("ky_evals", "tests", "examples", "docs"):
                shutil.copytree(ROOT / part, place / part, ignore=shutil.ignore_patterns("__pycache__"))
            copies.put(place)

        def run(place, module):
            command = [sys.executable, "-B", "-m", "unittest", "-f", *TESTS[module]]
            env = dict(os.environ, PYTHONPATH=str(place), PYTHONDONTWRITEBYTECODE="1")
            try:
                return subprocess.run(command, cwd=place, env=env, capture_output=True, timeout=30, stdin=subprocess.DEVNULL).returncode
            except subprocess.TimeoutExpired:
                return "timeout"

        def attempt(job):
            module, line, name, text, code = job
            place = copies.get()
            path = place / f"ky_evals/{module}.py"
            original = path.read_bytes()
            try:
                path.write_text(text, encoding="utf-8")
                return dict(module=module, line=line, bug=name, code=code, caught=run(place, module) != 0)
            finally:
                path.write_bytes(original)
                copies.put(place)

        place = copies.get()
        for module in args.modules:
            if run(place, module) != 0:
                sys.exit(f"the tests for {module} fail before any bug is planted")
        copies.put(place)
        with ThreadPoolExecutor(args.workers) as pool:
            results = list(pool.map(attempt, jobs))
    for module in args.modules:
        rows = [row for row in results if row["module"] == module]
        print(f"{module}: caught {sum(row['caught'] for row in rows)} of {len(rows)}")
    for row in results:
        if not row["caught"]:
            print(f"  missed {row['module']}.py:{row['line']} {row['bug']}: {row['code'][:110]}")
    if args.json:
        args.json.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
