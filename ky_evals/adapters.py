"""Explicit, provider-neutral application adapters."""

from importlib import import_module

from .generation import validate_probes
from .metrics import _check_ids


def load_adapter(path: str):
    """Load a trusted local Python callable explicitly selected by the user."""
    module, sep, name = path.partition(":")
    if not sep or not module or not name or not all(
        part.isidentifier() for part in module.split(".")
    ) or not name.isidentifier():
        raise ValueError("adapter must be module:function")
    try:
        callback = getattr(import_module(module), name)
    except Exception as exc:
        raise ValueError("cannot load adapter") from exc
    if not callable(callback):
        raise ValueError("adapter must be callable")
    return callback


def collect_rankings(probes: list[dict], retrieve) -> list[dict]:
    """Run retrieval for every probe, returning no partial output on failure."""
    validate_probes(probes)
    if not callable(retrieve):
        raise ValueError("retrieve must be callable")
    result = []
    for case in [dict(probe) for probe in probes]:
        try:
            ranked = retrieve(case["query"], case["corpus"])
        except Exception as exc:
            raise ValueError(f"retrieval callback failed for {case['case_id']}") from exc
        try:
            _check_ids(ranked, "ranked")
        except ValueError as exc:
            raise ValueError(f"invalid ranking for {case['case_id']}: {exc}") from exc
        result.append(dict(case_id=case["case_id"], corpus=case["corpus"],
                           ranked=list(ranked)))
    return result
