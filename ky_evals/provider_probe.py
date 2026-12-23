"""Preview or explicitly send one public synthetic answer check to a provider."""
import argparse
import json

from .pipeline import templates
from .providers import ENDPOINTS, compare, preview
from .scenarios import draft


def run_probe(provider, model, *, send=False, max_output_tokens=64,
              timeout_seconds=30, env=None, transport=None):
    """Check one request through the same reviewed evaluation pipeline."""
    plan = draft("Check provider answer connectivity",
                 "Return only EVALS_OK, with no punctuation or other text.",
                 ["answers"])
    for index, case in enumerate(plan["cases"]):
        case["review"] = dict(decision="accept" if index == 0 else "reject",
                              reason="One synthetic connectivity case only",
                              evidence=["synthetic-probe-v1"] if index == 0 else [])
    gold, _ = templates(plan)
    gold["cases"] = dict.fromkeys(gold["cases"], "EVALS_OK")
    config = dict(schema_version=1, models=[dict(provider=provider, model=model)],
                  max_requests=1, max_output_tokens=max_output_tokens,
                  timeout_seconds=timeout_seconds)
    if not send:
        return dict(mode="preview", **preview(plan, gold, config))
    kwargs = dict(env=env)
    if transport is not None:
        kwargs["transport"] = transport
    return dict(mode="live", **compare(plan, gold, config, **kwargs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=sorted(ENDPOINTS))
    parser.add_argument("model")
    parser.add_argument("--send", action="store_true", help="send one request; provider may charge")
    parser.add_argument("--max-output-tokens", type=int, default=64)
    parser.add_argument("--timeout-seconds", type=int, default=30)
    args = parser.parse_args()
    try:
        result = run_probe(args.provider, args.model, send=args.send,
                           max_output_tokens=args.max_output_tokens,
                           timeout_seconds=args.timeout_seconds)
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return int(result.get("decision") == "block")


if __name__ == "__main__":
    raise SystemExit(main())
