"""Read an AI project without running it and draft a cited evaluation plan.

Try python -m ky_evals.advise PATH --goal "What the application does".
"""
import argparse
import ast
from html import escape
import json
import os
from pathlib import Path
import re
import sys

from .design import _NEGATION, design
from .metrics import _check_ids
from .playbook import AREAS, PHASES, SOURCES, methods

DOCS = "https://github.com/karthikreddyyalala/Evals/blob/main/docs/"
MAX_FILES, MAX_BYTES = 5000, 1_000_000
_SKIP = {"node_modules", "site-packages", "venv", "env", "dist", "build", "__pycache__", "vendor"}
_SCRIPTS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
_MODELS = ("openai", "anthropic", "google.generativeai", "google.genai", "litellm", "ollama", "transformers",
           "mistralai", "cohere", "groq", "langchain_openai", "langchain_anthropic", "@anthropic-ai/sdk", "ai",
           "@ai-sdk", "@google/genai", "@google/generative-ai", "@langchain/openai", "@langchain/anthropic")
_AGENTS = ("langgraph", "crewai", "autogen", "autogen_agentchat", "claude_agent_sdk", "smolagents", "pydantic_ai",
           # "agents" alone is a common folder name, so match the SDK's own exports.
           "agents.Agent", "agents.Runner", "agents.function_tool", "mcp", "fastmcp", "@modelcontextprotocol/sdk", "@openai/agents", "@langchain/langgraph")
_PACKAGES = {
    "answers": _MODELS,
    "actions": _AGENTS,
    "retrieval": ("chromadb", "pinecone", "qdrant_client", "weaviate", "faiss", "llama_index", "pgvector", "pymilvus",
                  "lancedb", "rank_bm25", "sentence_transformers", "elasticsearch", "opensearchpy", "langchain_chroma",
                  "langchain_pinecone", "@pinecone-database/pinecone", "@qdrant/js-client-rest", "weaviate-client", "llamaindex"),
}
_UNSUPPORTED = {
    "speech": ("whisper", "faster_whisper", "deepgram", "elevenlabs", "@deepgram/sdk"),
    "images": ("diffusers", "ultralytics", "torchvision"),
}
_HOSTS = ("api.openai.com", "api.anthropic.com", "generativelanguage.googleapis.com", "127.0.0.1:11434", "localhost:11434")
_JS_IMPORT = re.compile(r"""(?:\bfrom\s*|\brequire\(\s*|\bimport\s*\(?\s*)["']([^"'\n]+)["']""")
_WORDS = {
    "conversation": r"\b(?:chat\w*|conversation\w*|multi-turn|assistants?|follow-up questions?)\b",
    "code": r"\b(?:sql|text-to-sql|(?:writ|generat|fix|refactor|edit)\w*\s+(?:\w+\s+){0,2}(?:code|(?:python|shell|bash|javascript|typescript) (?:scripts?|functions?|programs?)|unit tests?|pull requests?)|coding (?:agents?|assistants?))\b",
    "classification": r"\b(?:classif\w+|categori[sz]\w+|label(?:s|ling|ing)|triag\w+|extracts?|moderat\w+|routes? (?:tickets?|requests?))\b",
}


def _match(name, packages):
    """Match whole package names or their submodules, never lookalikes."""
    return next((p for p in packages if name == p or name.startswith((p + ".", p + "/"))), None)


def _python(text):
    imports, tools = [], []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            imports += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            # "from google import genai" names the package in the alias.
            imports += [(node.lineno, name) for name in
                        [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]]
        elif isinstance(node, ast.Call):
            tools += [node.lineno for keyword in node.keywords if keyword.arg == "tools"]
    return imports, tools


def _python_lines(text):
    """Fallback for syntax newer than this interpreter. Reads single-line imports only."""
    imports, tools = [], []
    for number, line in enumerate(text.splitlines(), 1):
        if found := re.match(r"\s*from\s+([\w.]+)\s+import\s+(.+)", line):
            names = re.findall(r"(\w+)(?:\s+as\s+\w+)?", found[2].split("#")[0])
            imports += [(number, name) for name in [found[1], *(f"{found[1]}.{n}" for n in names)]]
        elif found := re.match(r"\s*import\s+(.+)", line):
            imports += [(number, part.split()[0]) for part in found[1].split("#")[0].split(",") if part.split()]
        if re.search(r"\btools\s*=[^=]", line):
            tools.append(number)
    return imports, tools


def _script(text):
    imports, tools = [], []
    for number, line in enumerate(text.splitlines(), 1):
        imports += [(number, name) for name in _JS_IMPORT.findall(line)]
        if re.search(r"\btools\s*:", line):
            tools.append(number)
    return imports, tools


def scan(root):
    """Parse source files as data. Nothing from the project is imported or executed."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"not a folder: {root}")
    areas, unsupported, unread, count, truncated = {}, {}, [], 0, False

    def note(found, key, text):
        found.setdefault(key, []).append(text)

    for folder, subfolders, names in os.walk(root):
        subfolders[:] = sorted(d for d in subfolders if d not in _SKIP and not d.startswith("."))
        for name in sorted(names):
            path = Path(folder, name)
            suffix = path.suffix.lower()
            if suffix not in {".py", ".ipynb", *_SCRIPTS} or path.is_symlink():
                continue
            if count == MAX_FILES:
                truncated = True
                break
            count += 1
            place = path.relative_to(root).as_posix()
            try:
                if suffix == ".ipynb" or path.stat().st_size > MAX_BYTES:
                    raise ValueError
                text = path.read_text(encoding="utf-8")
            except (OSError, ValueError):
                unread.append(place)
                continue
            try:
                imports, tools = (_python if suffix == ".py" else _script)(text)
            except (ValueError, SyntaxError, RecursionError):
                unread.append(place)
                imports, tools = _python_lines(text)
            if suffix == ".py":
                # "ai" is an npm package. In Python it is usually a local folder.
                imports = [item for item in imports if item[1].split(".")[0] != "ai"]
            uses_model, cited = False, set()
            for number, module in sorted(imports):
                first = {p for group in (*_PACKAGES.values(), *_UNSUPPORTED.values())
                         if (p := _match(module, group)) and p not in cited}
                cited |= first
                for area, packages in _PACKAGES.items():
                    if (package := _match(module, packages)) in first:
                        note(areas, area, f"{place}:{number} imports {package}")
                        uses_model |= area != "retrieval"
                for kind, packages in _UNSUPPORTED.items():
                    if (package := _match(module, packages)) in first:
                        note(unsupported, kind, f"{place}:{number} imports {package}")
            for number, line in enumerate(text.splitlines(), 1):
                for host in _HOSTS:
                    if host in line:
                        note(areas, "answers", f"{place}:{number} calls {host}")
                        uses_model = True
            if uses_model:
                for number in sorted(set(tools)):
                    note(areas, "actions", f"{place}:{number} passes tools to a model")
        if truncated:
            break
    return dict(areas=areas, unsupported=unsupported, files=count, unread=unread, truncated=truncated)


def advise(goal=None, scan=None, areas=()):
    """Combine the description, code evidence and explicit choices into one plan."""
    chosen = list(areas)
    _check_ids(chosen, "areas")
    if set(chosen) - set(AREAS):
        raise ValueError(f"choose areas from {', '.join(AREAS)}")
    found = {area: ["you selected it"] for area in chosen}
    questions = []
    if goal is not None:
        draft = design(goal)
        questions += [q for q in draft["questions"] if q.startswith("Does the negated phrase")]
        for area in draft["tasks"]:
            found.setdefault(area, []).append("your description mentions it")
        for clause in re.split(r"[,.;!?\n]|\b(?:but|however)\b", goal, flags=re.I):
            for area, pattern in _WORDS.items():
                if match := re.search(pattern, clause, re.I):
                    if _NEGATION.search(clause[:match.start()]):
                        questions.append(f"Does the negated phrase '{clause.strip()}' exclude {area}?")
                    elif area not in found:
                        found[area] = ["your description mentions it"]
    for area, evidence in (scan or {}).get("areas", {}).items():
        found.setdefault(area, []).extend(evidence)
    found = {area: found[area] for area in AREAS if area in found}
    if not found:
        questions.append("What does the application find, answer, classify or change? "
                         "Describe it with --goal or choose with --area.")
    else:
        questions += [f"Does it also do this? {text}." for area, text in AREAS.items() if area not in found]
        questions += ["Which failure would hurt a user or the business most?",
                      "Who can label cases independently of the people building it?"]
    selected = [dict(m, guides={a: g for a, g in m["guides"].items() if a in found})
                for m in methods() if set(m["areas"]) & found.keys()]
    return dict(schema_version=1, goal=goal, review_required=True, areas=found, questions=questions,
                methods=selected,
                not_covered=[f"{kind}: {item}" for kind, items in (scan or {}).get("unsupported", {}).items() for item in items],
                files=(scan or {}).get("files", 0), unread=(scan or {}).get("unread", []),
                truncated=(scan or {}).get("truncated", False))


def _safe(text):
    """Keep project text as plain text in Markdown."""
    return re.sub(r"([\\`*_\[\]])", r"\\\1", escape(" ".join(text.split()), quote=False))


def _method(item):
    guides = ", ".join(f"[{name}]({DOCS}{name})" for name in dict.fromkeys(item["guides"].values()))
    support = (f"**Run it with Evals:** {guides}. {item['support']}".rstrip() if guides
               else "**Guidance only.** Evals does not automate this here.")
    links = ", ".join(f"[{SOURCES[key][0]}]({SOURCES[key][1]})" for key in item["sources"])
    return [f"### {item['question']}", "", item["definition"], "",
            *(f"- [ ] Have {need}" for need in item["requires"]), "",
            f"**Blind spot:** {item['limitations']}", "", support, "", f"Sources: {links}", ""]


def _sections(items):
    lines = []
    for phase in PHASES:
        group = [item for item in items if item["phase"] == phase]
        if group:
            lines += [f"## {phase}", "", *(line for item in group for line in _method(item))]
    return lines


def markdown(plan):
    lines = ["# Evaluation plan", "", "A draft to review, not a certificate. "
             "It lists what to test and cannot tell you the system is ready.", ""]
    if plan["goal"]:
        lines += [f"**Application:** {_safe(plan['goal'])}", ""]
    if plan["areas"]:
        lines += ["## What it appears to do", ""]
        for area, evidence in plan["areas"].items():
            more = f" and {len(evidence) - 3} more" if len(evidence) > 3 else ""
            lines.append(f"- **{AREAS[area]}** ({', '.join(map(_safe, evidence[:3]))}{more})")
        lines.append("")
    lines += ["## Confirm first", "", *(f"- {_safe(q)}" for q in plan["questions"]), ""]
    gaps = [f"No checks here for {_safe(item)}" for item in plan["not_covered"]]
    if plan["unread"]:
        more = " and others" if len(plan["unread"]) > 5 else ""
        gaps.append(f"{len(plan['unread'])} files could not be fully read: {', '.join(map(_safe, plan['unread'][:5]))}{more}")
    if plan["truncated"]:
        gaps.append(f"Stopped after {MAX_FILES} files")
    if gaps:
        lines += ["## Not checked", "", *(f"- {gap}" for gap in gaps), ""]
    return "\n".join(lines + _sections(plan["methods"])).rstrip() + "\n"


def catalog_markdown():
    items = methods()
    runnable = sum(bool(item["guides"]) for item in items)
    return "\n".join([
        "# Evaluation knowledge base", "",
        "<!-- Generated by python -m ky_evals.advise --catalog. Edit ky_evals/playbook.py instead. -->", "",
        f"{len(items)} methods and {len(SOURCES)} sources. Evals can run all or part of {runnable}, within the limits noted. "
        "The rest are guidance. This is a curated selection, not every paper on evaluation. "
        "It has no methods yet for images, voice or video, and only general guidance for agents that operate a browser or desktop.", "",
        "Further reading: [awesome-evals](https://github.com/benchflow-ai/awesome-evals), a CC0 list of evaluation work. "
        "Evals has not checked all of its entries.", "",
        "To add a method, include the evidence it needs, what it cannot show and a source you have read.", "",
        *_sections(items)]).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ky-evals advise", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", nargs="?", type=Path, help="project folder to read")
    parser.add_argument("--goal", help="what the application does, in plain English")
    parser.add_argument("--area", action="append", default=[], choices=AREAS, help="add an area the scan missed")
    parser.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    parser.add_argument("--catalog", action="store_true", help="print the whole knowledge base")
    args = parser.parse_args(argv)
    # Redirected output must stay UTF-8 on Windows.
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if args.catalog:
        print(catalog_markdown(), end="")
        return
    if args.path is None and args.goal is None and not args.area:
        parser.error("give a project folder, --goal or --area")
    try:
        plan = advise(args.goal, scan(args.path) if args.path else None, args.area)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(plan, indent=2) if args.json else markdown(plan), end="\n" if args.json else "")


if __name__ == "__main__":
    main()
