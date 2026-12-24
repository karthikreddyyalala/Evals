"""Plan, run and gate evaluations of AI applications."""

from .trace import ToolBlocked, traced

__version__ = "0.3.0rc6"
__all__ = ["ToolBlocked", "run_suite", "traced"]


def __getattr__(name):
    # Tools import this package in production, so load the runner only when it is used.
    if name == "run_suite":
        from .suite import run_suite
        return run_suite
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
