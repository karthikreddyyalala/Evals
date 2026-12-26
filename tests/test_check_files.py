"""A check is its code, the project files it imports and the data it declares. Loosening any of them must block."""
import json
from pathlib import Path
import unittest

from ky_evals.grader import sheet
from ky_evals.mutate import mutate
from tests.test_release_gate import ROOT, Folder

# Each run is a new process, because sys.modules keeps an old helper within one.
RC8 = {"c": "a6c2b10ccd84f78bd9156132404a0515c1bbba1c0cbb35bfe97c6d1116863a59",
       "j": "8ad011efd90c865e2b3bd601c973529105b75db2a3d04450a29df2e308d02a03"}
APP_ONLY = "f9c917763ae981cdaa1099285f0223dfd975be932ae17cf84eee03df6e742438"
VERDICT = """return '{"rationale": "fine", "verdict": "pass"}'"""
PLAIN = {"app.py": "def respond(t): return 'ok'\n",
         "checks.py": "def good(case, result):\n    return result['output'] == 'ok'\n",
         "judge.py": f"def grade(prompt):\n    {VERDICT}\n"}
CASES = [dict(id="c", input="q", expect=dict(custom="checks.py:good")),
         dict(id="j", input="q", expect=dict(judge=["polite"]))]
# The check reaches helper through a function, and helper reaches nested through a package.
PROJECT = dict(PLAIN, **{
    "checks.py": "def good(case, result):\n    from helper import allowed\n    return allowed(result['output'])\n",
    "judge.py": f"from helper import allowed\n\ndef grade(prompt):\n    {VERDICT}\n",
    "helper.py": "from pkg import nested\n\ndef allowed(output):\n    return output == nested.WANTED\n",
    "pkg/__init__.py": "",
    "pkg/nested.py": "from .deeper import WANTED\nimport helper\n",
    "pkg/deeper.py": "WANTED = 'ok'\n",
    "limits.json": '{"max_days": 30}\n'})


class Suite(Folder):
    def project(self, files=PLAIN, cases=CASES, app="app.py:respond", **config):
        for name, text in files.items():
            self.write(name, text)
        config = dict(dict(schema_version=1, app=app, cases="cases.jsonl", judge="judge.py:grade"), **config)
        self.write("cases.jsonl", "\n".join(map(json.dumps, cases)))
        self.write("suite.json", json.dumps(config))

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def run_json(self, *args):
        result = self.command(*args, "--json")
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result.returncode, json.loads(result.stdout), result.stderr

    def save(self):
        result = self.command("--out", "base.json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stderr

    def passes(self):
        code, report, notes = self.run_json("--baseline", "base.json")
        self.assertEqual((code, report["blocked"]), (0, []))
        return notes

    def blocks(self, *wanted):
        code, report, _ = self.run_json("--baseline", "base.json")
        self.assertEqual(code, 1, report["blocked"])
        for text in wanted:
            self.assertIn(text, " | ".join(report["blocked"]))

    def digests(self):
        return {row["id"]: row["digest"] for row in self.run_json()[1]["cases"]}


class ImportTests(Suite):
    def test_a_check_without_project_imports_keeps_its_rc8_digest(self):
        self.project()
        self.assertEqual(self.digests(), RC8)

    def test_importing_only_application_code_keeps_the_digest_and_allows_app_changes(self):
        files = dict(PLAIN, **{"checks.py": "from app import respond\n\n" + PLAIN["checks.py"]})
        self.project(files)
        self.assertIn("the application also imports app.py", self.save())
        self.assertEqual(self.digests()["c"], APP_ONLY)
        self.write("app.py", PLAIN["app.py"] + "# refactor\n")
        self.passes()

    def test_nothing_changed_passes_with_cycles(self):
        self.project(PROJECT)
        self.save()
        self.passes()

    def test_each_imported_file_blocks_for_custom_and_judge(self):
        self.project(PROJECT)
        self.save()
        for name in ("helper.py", "pkg/__init__.py", "pkg/nested.py", "pkg/deeper.py"):
            with self.subTest(name):
                self.write(name, PROJECT[name] + "# looser\n")
                self.blocks("changed since the baseline: c, j", f"check files that differ: {name}")
                self.write(name, PROJECT[name])

    def test_line_endings_and_the_folder_do_not_matter(self):
        self.project(PROJECT, check_files=["limits.json"])
        self.save()
        for name, text in PROJECT.items():
            self.write(name, text.replace("\n", "\r\n"))
        self.passes()
        moved = self.root / "elsewhere"
        moved.mkdir()
        for path in [p for p in self.root.rglob("*") if p.is_file()]:
            target = moved / path.relative_to(self.root)
            target.parent.mkdir(parents=True, exist_ok=True)
            path.rename(target)
        self.root = moved
        self.passes()

    def test_a_module_target_follows_relative_imports(self):
        files = dict(PLAIN, **{"rules/__init__.py": "", "rules/days.py": "OK = 'ok'\n",
                               "rules/checks.py": "from .days import OK\n\ndef good(case, result): return result['output'] == OK\n"})
        self.project(files, [dict(id="c", input="q", expect=dict(custom="rules.checks:good"))])
        self.save()
        self.write("rules/days.py", "OK = 'ok'  # looser\n")
        self.blocks("check files that differ: rules/days.py")

    def test_a_suite_folder_reaches_files_in_the_project_above_it(self):
        files = {"evals/app.py": PLAIN["app.py"], "shared.py": "OK = 'ok'\n",
                 "evals/checks.py": "from shared import OK\n\ndef good(case, result): return result['output'] == OK\n"}
        for name, text in files.items():
            self.write(name, text)
        self.write("evals/cases.jsonl", json.dumps(CASES[0]))
        self.write("evals/suite.json", json.dumps(dict(schema_version=1, app="app.py:respond", cases="cases.jsonl")))
        self.root, root = self.root / "evals", self.root
        self.save()
        (root / "shared.py").write_text("OK = 'ok'  # looser\n", encoding="utf-8")
        self.blocks("check files that differ: ../shared.py")

    def test_a_relative_import_named_like_a_builtin_is_followed(self):
        files = dict(PLAIN, **{"rules/__init__.py": "", "rules/time.py": "OK = 'ok'\n",
                               "rules/checks.py": "from .time import OK\n\ndef good(case, result): return result['output'] == OK\n"})
        self.project(files, [dict(id="c", input="q", expect=dict(custom="rules.checks:good"))])
        self.save()
        self.write("rules/time.py", "OK = 'ok'  # looser\n")
        self.blocks("check files that differ: rules/time.py")

    def test_changed_files_do_not_hide_an_edited_case(self):
        other = dict(id="e", input="q", expect=dict(equals="ok", custom="checks.py:good"))
        self.project(PROJECT, [*CASES, other])
        self.save()
        self.project(PROJECT, [*CASES, dict(other, expect=dict(custom="checks.py:good"))])
        self.write("helper.py", PROJECT["helper.py"] + "# looser\n")
        self.blocks("the case, its check code or k differs", "check files that differ: helper.py")

    def test_a_helper_the_application_starts_to_import_blocks(self):
        self.project(PROJECT, app="app.py:respond")
        self.save()
        self.write("app.py", "import helper\n" + PLAIN["app.py"])
        self.blocks("check files that differ: helper.py")


class CheckFileTests(Suite):
    FILES = dict(PLAIN, **{
        "checks.py": "from pathlib import Path\n\ndef good(case, result):\n"
                     "    (Path(__file__).parent / 'limits.json').read_text()\n    return True\n",
        "limits.json": '{"max_days": 30}\n'})

    def test_an_undeclared_file_is_named_in_a_note_and_does_not_block(self):
        self.project(self.FILES)
        self.assertIn("checks.py names limits.json, which is not in check_files", self.save())
        self.write("limits.json", '{"max_days": 45}\n')
        self.assertNotIn("not in check_files", self.command("--baseline", "base.json").stdout)
        self.passes()

    def test_a_changed_declared_file_blocks_custom_and_judge(self):
        self.project(self.FILES, check_files=["./limits.json"])
        self.assertNotIn("not in check_files", self.save())
        self.write("limits.json", '{"max_days": 45}\n')
        self.blocks("changed since the baseline: c, j", "check files that differ: limits.json")

    def test_removing_an_entry_blocks(self):
        self.project(self.FILES, check_files=["limits.json"])
        self.save()
        self.project(self.FILES)
        self.blocks("changed since the baseline: c, j", "check files that differ: limits.json")

    def test_a_missing_file_or_bad_value_is_invalid_input(self):
        for value in ("limits.json", ["gone.json"], [""], [7], ["."], [str(ROOT / "README.md")],
                      ["limits.json", "limits.json"]):
            with self.subTest(value=value):
                self.project(self.FILES, check_files=value)
                result = self.command()
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("check_files", result.stderr)

    def test_older_and_damaged_baselines_block_without_naming_files(self):
        self.project(self.FILES, check_files=["limits.json"])
        self.save()
        saved = json.loads((self.root / "base.json").read_text(encoding="utf-8"))
        for broken in (None, ["x"], "x"):
            with self.subTest(broken=broken):
                for row in saved["cases"]:
                    row["files"], row["digest"] = broken, "old"
                self.write("base.json", json.dumps(saved))
                self.blocks("changed since the baseline: c, j", "or an older Evals saved the baseline")

    def test_the_other_commands_accept_check_files(self):
        self.project(self.FILES, check_files=["limits.json"])
        self.save()
        report = json.loads((self.root / "base.json").read_text(encoding="utf-8"))
        self.assertTrue(sheet(report, self.root / "suite.json"))
        self.assertTrue(mutate(report, self.root / "suite.json"))


if __name__ == "__main__":
    unittest.main()
