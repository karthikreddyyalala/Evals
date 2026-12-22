"""Offline stateful tool replay, with direct method dispatch and literal-only labels.

This is a conservative independent replay, not the official BFCL decoder.
Only trusted simulator factories may be supplied to replay().
"""
import ast
from collections import Counter
from copy import deepcopy
import inspect
import json

from .tool_replay import parse_calls

# Do not dispatch generic process/filesystem method names. BFCL's simulated
# filesystem has separate purpose-built operations such as rm and mv.
_BLOCKED = {"kill", "exit", "quit", "remove", "unlink", "popen", "Popen", "run"}


def _public(name):
    return isinstance(name, str) and name.isidentifier() and not name.startswith("_") and name not in _BLOCKED


def reference_call(expression):
    """Parse a plain named call with Python literal arguments, never evaluate code."""
    if not isinstance(expression, str) or len(expression) > 100_000:
        raise ValueError("Invalid reference call length")
    try:
        node = ast.parse(expression, mode="eval").body
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or not _public(node.func.id):
            raise ValueError("Invalid reference call target")
        names = [arg.arg for arg in node.keywords]
        if None in names or len(set(names)) != len(names):
            raise ValueError("Invalid reference call keywords")
        return node.func.id, [ast.literal_eval(arg) for arg in node.args], {
            arg.arg: ast.literal_eval(arg.value) for arg in node.keywords}
    except (SyntaxError, TypeError, RecursionError, MemoryError) as exc:
        raise ValueError("Invalid reference call") from exc


def model_turn(steps):
    """Parse all native or XML-tagged calls in a turn; ordinary prose is not a call."""
    if not isinstance(steps, list):
        raise ValueError("Expected a list of model steps")
    calls = []
    for step in steps:
        if isinstance(step, str) and not ("<tool_call" in step or "</tool_call" in step):
            continue
        calls.extend((name, [], args) for name, args in parse_calls(step))
    return calls


def _instances(prompt, factories):
    excluded = set(prompt.get("excluded_function") or [])
    instances, methods = {}, {}
    for name in prompt["involved_classes"]:
        instance = factories[name]()
        if name in instances:
            raise ValueError("Duplicate simulator class")
        if hasattr(instance, "_load_scenario"):
            instance._load_scenario(deepcopy(prompt["initial_config"].get(name, {})), long_context=False)
        instances[name] = instance
        # This matches BFCL's class-order resolution when names collide.
        methods.update({key: method for key, method in inspect.getmembers(instance, inspect.ismethod)
                        if _public(key) and key not in excluded})
    return instances, methods


def _execute(calls, methods):
    responses, errors = [], 0
    for name, args, kwargs in calls:
        try:
            method = methods[name]
            # A simulator's mutable Python defaults must not be shared
            # between model/reference calls or across conversations.
            signature = inspect.signature(method)
            mutable = {key: param.default for key, param in signature.parameters.items()
                       if isinstance(param.default, (list, dict, set))}
            if mutable:
                bound = signature.bind(*args, **kwargs)
                for key, default in mutable.items():
                    if key not in bound.arguments:
                        bound.arguments[key] = deepcopy(default)
                result = method(*bound.args, **bound.kwargs)
            else:
                result = method(*args, **kwargs)
            if type(result) is dict:
                try:
                    result = json.dumps(result)
                except (TypeError, ValueError):
                    result = str(result)
            elif type(result) is not str:
                result = str(result)
        except Exception as exc:
            errors += 1
            result = f"Error during execution: {exc}"
        responses.append(result)
    return responses, errors


def _state_differences(actual, expected):
    differences = []
    for name, target in expected.items():
        other = actual[name]
        # Only public instance attributes are scored, like the source benchmark.
        attrs = {key for key in vars(target) if not key.startswith("_")}
        actual_attrs = {key for key in vars(other) if not key.startswith("_")}
        differences.extend(f"{name}.{key}" for key in sorted(attrs | actual_attrs)
                           if key not in attrs or key not in actual_attrs
                           or getattr(other, key) != getattr(target, key))
    return differences


def replay(prompt, gold, prediction, factories):
    """Return the first failing turn and diagnostic without retaining simulator state."""
    report = dict(passed=False, reason=None, turn=None, turns_total=len(gold),
                  model_calls=0, reference_calls=0, model_errors=0, reference_errors=0)

    def finish(reason, turn=None, **details):
        return dict(report, passed=reason == "matched", reason=reason, turn=turn, **details)

    if not isinstance(prediction, list) or len(prediction) != len(gold):
        return finish("turn_count")
    actual, allowed = _instances(prompt, factories)
    # Reference calls may use hidden or excluded functions in the gold strategy.
    reference_prompt = dict(prompt, excluded_function=None)
    expected, reference_methods = _instances(reference_prompt, factories)
    cumulative = Counter()
    for index, (label, steps) in enumerate(zip(gold, prediction)):
        reference = [reference_call(expr) for expr in label]
        if any(name not in reference_methods for name, _, _ in reference):
            raise ValueError("Unknown reference tool")
        try:
            calls = model_turn(steps)
        except (TypeError, ValueError, RecursionError):
            return finish("malformed_output", index)
        report["model_calls"] += len(calls)
        report["reference_calls"] += len(reference)
        if any(name not in allowed for name, _, _ in calls):
            return finish("unknown_tool", index)
        if reference and not calls:
            return finish("empty_turn", index)
        if not reference and calls:
            return finish("unexpected_call", index)
        got, model_errors = _execute(calls, allowed)
        want, reference_errors = _execute(reference, reference_methods)
        report["model_errors"] += model_errors
        report["reference_errors"] += reference_errors
        cumulative.update(got)
        if not reference:
            continue
        differences = _state_differences(actual, expected)
        if differences:
            return finish("state_mismatch", index, differing_attributes=differences)
        if Counter(want) - cumulative:
            return finish("response_mismatch", index, missing_response_count=sum((Counter(want)-cumulative).values()))
    return finish("matched")


def archived_outcomes(rows, expected_ids):
    """BFCL score files start with a summary and contain only failing cases."""
    if not rows or not isinstance(rows[0], dict):
        raise ValueError("Missing archived summary")
    summary, failed = rows[0], set()
    for row in rows[1:]:
        key = row.get("id")
        if key not in expected_ids or key in failed or row.get("valid") is not False:
            raise ValueError("Invalid archived failure rows")
        failed.add(key)
    n, correct = len(expected_ids), len(expected_ids) - len(failed)
    if not n or summary.get("total_count") != n or summary.get("correct_count") != correct:
        raise ValueError("Archived count mismatch")
    if abs(summary.get("accuracy", -1) - correct / n) > 1e-9:
        raise ValueError("Archived accuracy mismatch")
    return {key: key not in failed for key in expected_ids}
