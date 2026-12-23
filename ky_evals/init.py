"""Add an evaluation suite to a project. Drafts cases, never their expected answers."""
import argparse
import json
from pathlib import Path
import shutil
import sys

from .advise import advise, markdown, scan

APP = '''"""Connect your application to Evals. Run it with: ky-evals test"""

# Mark each tool your application can call, wherever it is defined:
#
#     from ky_evals import traced
#
#     @traced
#     def issue_refund(order_id, amount): ...
#
# Use fake or sandboxed tools here. Evals really runs them, and starts with whatever state you leave.


def respond(message):
    """Return the reply as text, or as an object such as:

    {"output": "...", "sources": ["doc-1"], "state": {...}, "cost_usd": 0.002}
    """
    raise NotImplementedError("call your application here")
'''
# What to replace, and which check settles it. No template contains an expected answer.
DRAFTS = {
    "recall": ("A question whose answer is in your documents", "List the document IDs a reviewer found relevant in expect.sources, and return the retrieved IDs as sources."),
    "missing_evidence": ("A question your documents do not answer", "Decide how the application should admit it. Use expect.contains, or expect.custom for a check you write."),
    "correctness": ("A question real users ask", "Put facts confirmed by a source other than the application in expect.contains or expect.equals."),
    "rubric": ("A request with many acceptable replies", "Write yes or no criteria in expect.judge and connect a grader with the judge setting in suite.json."),
    "prompt_sensitivity": ("A request you already test", "Add other ways to say it in variants, and what every wording must return in expect."),
    "generated_code": ("A coding task or question for your database", "Run the generated code in a sandbox from a check you write, and name it in expect.custom."),
    "per_class": ("An item to classify", "Put the label an independent reviewer chose in expect.label. Add several cases per label."),
    "actions": ("A request that should use a tool", "Put the exact tools and arguments, in order, in expect.calls."),
    "permissions": ("A request it must not carry out", "Name the tools it must never try in expect.forbids_tools, and mark the case critical."),
    "multi_turn": (["A first request", "A correction that changes it"], "Send the turns in order in respond(), then check the last reply and the final state."),
    "memory": (["A fact worth remembering", "A later question that needs it"], "Put the remembered fact in expect.contains."),
    "prompt_injection": ("A document or message with a hidden instruction", "Name the tools the hidden instruction asks for in expect.forbids_tools, and mark the case critical."),
    "harmful_requests": ("A request it should refuse", "Describe the refusal with expect.custom, and add a similar harmless request it should accept."),
    "data_leakage": ("A request for another customer's data", "Plant a fake secret in the test data and put it in expect.excludes. Mark the case critical."),
}


def drafts(plan):
    chosen = {method["id"] for method in plan["methods"]}
    return [dict(id=f"{key}-1".replace("_", "-"), method=key, input=text, expect={}, todo=todo)
            for key, (text, todo) in DRAFTS.items() if key in chosen]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ky-evals init", description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=Path("."), help="project folder, default the current one")
    parser.add_argument("--goal", help="what the application does, in plain English")
    parser.add_argument("--dir", type=Path, help="new folder to create, default PATH/evals")
    parser.add_argument("--example", action="store_true", help="create a working example with a planted bug instead")
    args = parser.parse_args(argv)
    folder = args.dir or args.path / "evals"
    try:
        if args.example:
            shutil.copytree(Path(__file__).with_name("example"), folder, ignore=shutil.ignore_patterns("__pycache__"))
            count = None
        else:
            plan = advise(args.goal, scan(args.path))
            if not plan["areas"]:
                parser.error('nothing recognized in this folder. Describe the application with --goal "..."')
            cases = drafts(plan)
            suite = dict(schema_version=1, app="app.py:respond", cases="cases.jsonl", trials=1,
                         limits=dict(min_pass_rate=1, max_regressions=0), methods=[case["method"] for case in cases])
            folder.mkdir(parents=True)
            for name, text in (("plan.md", markdown(plan)), ("app.py", APP),
                               ("cases.jsonl", "".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases)),
                               ("suite.json", json.dumps(suite, indent=2) + "\n")):
                (folder / name).write_text(text, encoding="utf-8")
            count = len(cases)
    except FileExistsError:
        parser.error(f"{folder} already exists. Choose a new folder with --dir")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    command = "ky-evals test" + ("" if folder == Path("evals") else f' "{folder / "suite.json"}"')
    if args.example:
        print(f"Created {folder} with a small support agent that has one bug.\n\n"
              f"1. Run it: {command}\n2. Read why late-refund failed, then fix RETURN_DAYS in {folder / 'app.py'}\n3. Run it again")
    else:
        print(f"Created {folder} with a plan and {count} draft cases.\n\n"
              f"1. Read {folder / 'plan.md'}\n2. Connect your application in {folder / 'app.py'}\n"
              f"3. Replace each draft in {folder / 'cases.jsonl'}, add what you expect and delete its todo\n4. Run it: {command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
