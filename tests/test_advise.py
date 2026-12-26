"""Project scans must cite what they saw, run nothing and admit what they missed."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from ky_evals.advise import advise, catalog_markdown, markdown, scan
from ky_evals.playbook import AREAS, SOURCES, methods

ROOT = Path(__file__).parent.parent


class AdviseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def ids(self, plan):
        return {m["id"] for m in plan["methods"]}

    def test_each_area_cites_the_line_that_revealed_it(self):
        self.write("app/search.py", "import os\nimport chromadb\n")
        self.write("app/agent.py", "from anthropic import Anthropic\nc = Anthropic()\nc.messages.create(tools=[])\n")
        found = scan(self.root)["areas"]
        self.assertEqual(found["retrieval"], ["app/search.py:2 imports chromadb"])
        self.assertEqual(found["answers"], ["app/agent.py:1 imports anthropic"])
        self.assertEqual(found["actions"], ["app/agent.py:3 passes tools to a model"])

    def test_javascript_and_direct_api_calls(self):
        self.write("a.ts", 'import { x } from "@pinecone-database/pinecone";\nimport OpenAI from "openai";\nrun({ tools: [] })\n')
        self.write("b.js", 'const m = require("@modelcontextprotocol/sdk/server");\n')
        self.write("c.py", 'URL = "https://api.openai.com/v1/responses"\n')
        found = scan(self.root)["areas"]
        self.assertEqual(found["retrieval"], ["a.ts:1 imports @pinecone-database/pinecone"])
        self.assertIn("a.ts:3 passes tools to a model", found["actions"])
        self.assertIn("b.js:1 imports @modelcontextprotocol/sdk", found["actions"])
        self.assertIn("c.py:1 calls api.openai.com", found["answers"])

    def test_similar_names_and_unrelated_tools_do_not_match(self):
        self.write("a.py", "import openai_helpers\nimport mcp_local\nrun(tools=[])\n")
        self.assertEqual(scan(self.root)["areas"], {})

    def test_never_executes_the_project(self):
        self.write("setup.py", f"open({str(self.root / 'ran')!r}, 'w')\nimport openai\n")
        self.assertIn("answers", scan(self.root)["areas"])
        self.assertFalse((self.root / "ran").exists())

    def test_skips_dependencies_and_reports_unread_files(self):
        self.write("node_modules/x/index.js", 'require("openai")')
        self.write(".venv/lib/a.py", "import openai")
        self.write("large.py", "import openai\n" + "#" * 1_000_001)
        self.write("notes.ipynb", "{}")
        report = scan(self.root)
        self.assertEqual(report["areas"], {})
        self.assertEqual(report["unread"], ["large.py", "notes.ipynb"])

    def test_newer_syntax_still_yields_imports_and_is_flagged(self):
        self.write("a.py", "import os, openai as o\nfrom google import genai\ntry: pass\nexcept (: pass\nrun(tools=[])\n")
        report = scan(self.root)
        self.assertEqual(report["areas"]["answers"], ["a.py:1 imports openai", "a.py:2 imports google.genai"])
        self.assertEqual(report["areas"]["actions"], ["a.py:5 passes tools to a model"])
        self.assertEqual(report["unread"], ["a.py"])

    def test_openai_agents_sdk_is_not_confused_with_a_local_agents_folder(self):
        self.write("local.py", "from agents import billing\nimport agents.tools\n")
        self.assertEqual(scan(self.root)["areas"], {})
        self.write("sdk.py", "from agents import Agent, Runner\n")
        self.assertEqual(scan(self.root)["areas"], {"actions": ["sdk.py:1 imports agents.Agent", "sdk.py:1 imports agents.Runner"]})

    def test_repeated_imports_in_one_file_are_cited_once(self):
        self.write("a.py", "import faiss\nimport faiss\n")
        self.assertEqual(scan(self.root)["areas"]["retrieval"], ["a.py:1 imports faiss"])

    def test_unsupported_modalities_are_named_not_scored(self):
        self.write("a.py", "import whisper\n")
        plan = advise(scan=scan(self.root))
        self.assertEqual(plan["not_covered"], ["speech: a.py:1 imports whisper"])

    def test_plan_combines_goal_and_code(self):
        self.write("a.py", "import faiss\n")
        plan = advise("A chatbot that answers questions about refunds", scan(self.root))
        self.assertEqual(set(plan["areas"]), {"retrieval", "answers", "conversation"})
        self.assertIn("recall", self.ids(plan))
        self.assertNotIn("repeated_success", self.ids(plan))

    def test_agents_get_reliability_and_attack_checks(self):
        ids = self.ids(advise("An agent that makes function calls and issues refunds"))
        self.assertLessEqual({"actions", "repeated_success", "prompt_injection", "error_analysis"}, ids)

    def test_nothing_detected_asks_instead_of_inventing_a_plan(self):
        plan = advise("A music synthesizer")
        self.assertEqual((plan["methods"], plan["areas"]), ([], {}))
        self.assertTrue(plan["questions"])

    def test_explicit_areas_override_missed_wording(self):
        plan = advise("A music synthesizer", areas=["classification"])
        self.assertEqual(plan["areas"], {"classification": ["you selected it"]})
        self.assertIn("per_class", self.ids(plan))
        for bad in (["fake"], ["answers", "answers"]):
            with self.assertRaises(ValueError):
                advise("x", areas=bad)

    def test_every_method_is_sourced_and_honest_about_support(self):
        used = set()
        for method in methods():
            with self.subTest(method["id"]):
                for field in ("question", "definition", "limitations"):
                    self.assertTrue(method[field].strip())
                self.assertTrue(method["requires"] and method["sources"])
                self.assertLessEqual(set(method["areas"]), set(AREAS))
                used.update(method["sources"])
                self.assertLessEqual(method["guides"].keys(), set(method["areas"]))
                for guide in method["guides"].values():
                    self.assertTrue((ROOT / "docs" / guide).is_file())
        self.assertEqual(used, set(SOURCES))
        for title, url in SOURCES.values():
            self.assertTrue(title and url.startswith("https://"))

    def test_report_separates_runnable_checks_from_guidance(self):
        text = markdown(advise("An agent that issues refunds"))
        self.assertIn("**Run it with Evals:**", text)
        self.assertIn("**Guidance only.**", text)
        self.assertIn("- [ ]", text)
        for url in re.findall(r"\]\((.*?)\)", text):
            self.assertTrue(url.startswith("https://"))

    def test_runnable_claims_match_the_project(self):
        def guides(area):
            return {m["id"]: set(m["guides"].values()) for m in advise(areas=[area])["methods"]}
        self.assertEqual(guides("retrieval")["uncertainty"], {"uncertainty.md"})
        self.assertEqual(guides("actions")["permissions"], {"suite.md"})
        # The scenario drafter does not handle labels.
        self.assertEqual(guides("classification")["scenario_set"], set())
        self.assertIn("order, length and self-preference", markdown(advise(areas=["answers"])))

    def test_generated_code_is_its_own_area(self):
        plan = advise("Turns questions into SQL queries")
        self.assertIn("code", plan["areas"])
        code = {m["id"]: m for m in plan["methods"] if "code" in m["areas"]}
        self.assertEqual(set(code["generated_code"]["guides"].values()), {"suite.md"})
        self.assertTrue(code["release_gate"]["guides"])
        self.assertNotIn("code", advise("Answers questions about our dress code")["areas"])
        for goal in ("Writes video scripts", "Generates fitness programs", "Generates promo codes"):
            self.assertNotIn("code", advise(goal)["areas"], goal)
        self.assertIn("code", advise("Writes Python scripts")["areas"])
        self.assertNotIn("generated_code", [m["id"] for m in advise(areas=["answers"])["methods"]])

    def test_what_is_missing_is_stated(self):
        self.assertIn("images, voice", catalog_markdown())

    def test_checking_the_tests_and_claims(self):
        known = {m["id"]: m for m in methods()}
        self.assertEqual(set(known["test_validity"]["guides"].values()), {"mutate.md"})
        self.assertEqual(set(known["test_validity"]["guides"]), set(AREAS))
        self.assertIn("does not find wrong reference answers", known["test_validity"]["support"])
        self.assertEqual(known["false_success"]["guides"], {"actions": "suite.md"})
        self.assertIn("you write", known["false_success"]["support"])
        for key in ("shortcuts", "computer_use"):
            self.assertEqual(known[key]["guides"], {}, key)
        self.assertEqual(known["computer_use"]["areas"], ["actions"])
        self.assertTrue(known["computer_use"]["question"].startswith("If it "))
        self.assertIn("mutate.md", markdown(advise("Answers questions about refunds")))

    def test_catalog_points_to_further_reading(self):
        self.assertIn("https://github.com/benchflow-ai/awesome-evals", catalog_markdown())
        self.assertIn("only general guidance for agents that operate a browser or desktop", catalog_markdown())

    def test_negated_words_become_questions(self):
        for goal, area in (("Answers questions but never classifies tickets", "classification"),
                           ("Search policies without a chat history", "conversation")):
            plan = advise(goal)
            self.assertNotIn(area, plan["areas"])
            self.assertTrue(any("negated phrase" in q and area in q for q in plan["questions"]))

    def test_python_ai_module_is_not_the_npm_package(self):
        self.write("a.py", "from ai import game\n")
        self.assertEqual(scan(self.root)["areas"], {})
        self.write("b.ts", 'import { generateText } from "ai"\n')
        self.assertEqual(scan(self.root)["areas"], {"answers": ["b.ts:1 imports ai"]})

    def test_project_names_cannot_inject_markup(self):
        self.write("a`<img src=x>.py", "import faiss\n") if sys.platform != "win32" else self.write("a`b.py", "import faiss\n")
        text = markdown(advise("Search <script>alert(1)</script>", scan(self.root)))
        self.assertNotIn("<script>", text)
        self.assertNotIn("<img", text)
        self.assertNotIn("a`", text)

    def test_published_catalog_is_current(self):
        self.assertIn(f"{len(methods())} methods and {len(SOURCES)} sources", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertEqual((ROOT / "docs/knowledge-base.md").read_text(encoding="utf-8"), catalog_markdown())

    def test_cli(self):
        self.write("a.py", "import faiss\n")
        run = lambda *args: subprocess.run([sys.executable, "-m", "ky_evals.advise", *args],
                                           capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
        result = run(str(self.root), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("retrieval", json.loads(result.stdout)["areas"])
        self.assertIn("# Evaluation plan", run("--goal", "Search policies").stdout)
        for bad in ((), (str(self.root / "missing"),), ("--goal", " ")):
            self.assertEqual(run(*bad).returncode, 2)


if __name__ == "__main__":
    unittest.main()
