"""Record the tools an application calls, whatever framework calls them."""
from contextlib import contextmanager
from functools import wraps
import inspect
import json


class ToolBlocked(RuntimeError):
    """Raised in place of running a tool that the current case forbids."""


# ponytail: one recording per process. It is a plain global, not a context variable, because
# frameworks run tools in worker threads that would not inherit the context.
_active = None
# Every marked tool, so a check on a tool nobody marked can be refused.
_names = set()


@contextmanager
def recording(forbidden=()):
    """Collect attempted calls. Forbidden names, or "*" for all, are stopped before they run."""
    global _active
    if _active is not None:
        raise RuntimeError("a recording is already running in this process")
    calls = []
    _active = calls, frozenset(forbidden)
    try:
        yield calls
    finally:
        _active = None


def _arguments(signature, args, kwargs):
    try:
        bound = signature.bind(*args, **kwargs)
    except TypeError:
        # A malformed attempt is still an attempt. The tool itself raises the error.
        values = dict(kwargs, **({"args": list(args)} if args else {}))
    else:
        values = {}
        for index, (key, value) in enumerate(bound.arguments.items()):
            if signature.parameters[key].kind is inspect.Parameter.VAR_KEYWORD:
                values.update(value)
            elif index or key not in ("self", "cls"):
                values[key] = value
    return json.loads(json.dumps(values, default=repr))


def traced(function=None, *, name=None):
    """Decorate a tool. Outside a recording it behaves exactly as before."""
    if function is None:
        return lambda target: traced(target, name=name)
    signature, tool = inspect.signature(function), name or function.__name__
    _names.add(tool)

    def attempt(args, kwargs):
        if _active is None:
            return
        calls, forbidden = _active
        # Copy the arguments first, since the tool may change them.
        calls.append(dict(tool=tool, args=_arguments(signature, args, kwargs)))
        if tool in forbidden or "*" in forbidden:
            raise ToolBlocked(f"{tool} failed: permission denied")

    if inspect.iscoroutinefunction(function):
        @wraps(function)
        async def wrapper(*args, **kwargs):
            attempt(args, kwargs)
            return await function(*args, **kwargs)
    else:
        @wraps(function)
        def wrapper(*args, **kwargs):
            attempt(args, kwargs)
            return function(*args, **kwargs)
    return wrapper
