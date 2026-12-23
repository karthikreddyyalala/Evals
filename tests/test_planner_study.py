"""The study must refuse unlocked, incomplete or unresolved evidence."""
import copy
import csv
import io
import json
import unittest

from examples import planner_study as study
from ky_evals.conversations import _digest


def label(retrieval, answers, actions):
    yes = {True: "yes", False: "no"}
    return dict(application="yes", retrieval=yes[retrieval], answers=yes[answers], actions=yes[actions])


NOT_APP = dict(application="no", retrieval="", answers="", actions="")


class PlannerStudyTests(unittest.TestCase):
    def setUp(self):
        self.cases = {f"c{i:02}": f"Fictional application number {i}" for i in range(4)}
        gold = [label(True, True, False), label(False, True, False),
                label(True, True, True), label(False, False, True)]
        planner = [["retrieval", "answers"], ["answers"], ["answers"], []]
        generic = [["retrieval", "answers"], None, ["retrieval", "answers", "actions"], ["answers"]]
        everything = [list(study.TASKS)] * 4
        self.predictions = dict(arms={name: dict(zip(self.cases, rows)) for name, rows in
                                      (("planner", planner), ("generic_prompt", generic),
                                       ("always_all", everything))})
        self.lock = dict(cases_sha256=_digest(self.cases), predictions_sha256=_digest(self.predictions))
        self.first = self.sheet("reviewer-1", gold)
        self.second = self.sheet("reviewer-2", gold)

    def sheet(self, reviewer, labels):
        rows = list(csv.DictReader(io.StringIO(study.template(self.cases, reviewer))))
        for row, values in zip(rows, labels):
            row.update(values)
        return rows

    def score(self, adjudicated=()):
        return study.score(self.cases, self.predictions, self.lock, self.first, self.second, adjudicated)

    def test_hand_worked_scores(self):
        report = self.score()
        self.assertEqual(report["cases_scored"], 4)
        arms = report["arms"]
        # Planner matches the first two sets, misses two areas in c02 and one in c03.
        self.assertEqual(arms["planner"]["exact_matches"], 2)
        self.assertEqual(arms["planner"]["areas"]["retrieval"], dict(tp=1, fp=0, fn=1, tn=2))
        self.assertEqual(arms["planner"]["areas"]["actions"], dict(tp=0, fp=0, fn=2, tn=2))
        self.assertEqual(arms["always_all"]["exact_matches"], 1)
        self.assertEqual(sum(a["fn"] for a in arms["always_all"]["areas"].values()), 0)
        pair = report["planner_minus"]["always_all"]
        self.assertEqual((pair["difference"], pair["wins"], pair["losses"]), (.25, 2, 1))

    def test_invalid_model_output_is_wrong_and_visible(self):
        arm = self.score()["arms"]["generic_prompt"]
        self.assertEqual((arm["exact_matches"], arm["invalid"]), (2, 1))

    def test_unusable_output_never_matches_an_empty_reference(self):
        self.first[1].update(label(False, False, False))
        self.second[1].update(label(False, False, False))
        self.assertEqual(self.score()["arms"]["generic_prompt"]["exact_matches"], 2)

    def test_too_few_cases_has_no_interval(self):
        self.assertIsNone(self.score()["planner_minus"]["always_all"]["interval_95"])

    def test_enough_cases_has_interval(self):
        self.cases = {f"c{i:02}": f"Fictional application number {i}" for i in range(12)}
        self.predictions = dict(arms={"planner": {c: ["answers"] for c in self.cases},
                                      "always_all": {c: list(study.TASKS) for c in self.cases}})
        self.lock = dict(cases_sha256=_digest(self.cases), predictions_sha256=_digest(self.predictions))
        self.first, self.second = (self.sheet(name, [label(False, True, False)] * 12) for name in ("a", "b"))
        self.assertEqual(self.score()["planner_minus"]["always_all"]["interval_95"], [1, 1])

    def test_changed_cases_or_predictions_are_rejected(self):
        original = copy.deepcopy(self.predictions)
        self.predictions["arms"]["planner"]["c03"] = ["actions"]
        with self.assertRaisesRegex(ValueError, "predictions"):
            self.score()
        self.predictions = original
        self.cases["c00"] += " edited"
        with self.assertRaisesRegex(ValueError, "cases"):
            self.score()

    def test_incomplete_or_malformed_labels_are_rejected(self):
        clean = copy.deepcopy(self.first)
        changes = [lambda r: r[0].update(retrieval=""), lambda r: r[0].update(application=""),
                   lambda r: r[0].update(retrieval="maybe"), lambda r: r.pop(),
                   lambda r: r.append(dict(r[0])), lambda r: r[0].update(description="other text"),
                   lambda r: r[0].update(reviewer="someone-else"),
                   lambda r: r[0].update(application="no")]
        for i, change in enumerate(changes):
            with self.subTest(i):
                self.first = copy.deepcopy(clean)
                change(self.first)
                with self.assertRaises(ValueError):
                    self.score()

    def test_blank_template_cannot_be_scored(self):
        self.first = list(csv.DictReader(io.StringIO(study.template(self.cases, "reviewer-1"))))
        with self.assertRaises(ValueError):
            self.score()

    def test_one_person_cannot_be_both_reviewers(self):
        self.second = copy.deepcopy(self.first)
        with self.assertRaisesRegex(ValueError, "two different reviewers"):
            self.score()

    def test_disagreement_blocks_until_adjudicated(self):
        self.second[1].update(label(True, True, False))
        with self.assertRaisesRegex(ValueError, "c01"):
            self.score()
        settled = [dict(self.first[1], reviewer="consensus")]
        report = self.score(settled)
        self.assertEqual(report["adjudicated"], ["c01"])
        self.assertEqual(report["agreement"]["retrieval"]["agreement"], .75)
        # Adjudication may not quietly rewrite cases the reviewers agreed on.
        with self.assertRaisesRegex(ValueError, "disagreed"):
            self.score(settled + [dict(self.first[0], reviewer="consensus")])

    def test_agreed_non_applications_are_excluded_and_reported(self):
        self.first[3].update(NOT_APP)
        self.second[3].update(NOT_APP)
        report = self.score()
        self.assertEqual((report["cases_scored"], report["excluded"]), (3, ["c03"]))

    def test_template_is_blank_and_hides_predictions(self):
        text = study.template(self.cases, "reviewer-1")
        for hidden in ("planner", "generic_prompt", "always_all"):
            self.assertNotIn(hidden, text)
        for row in csv.DictReader(io.StringIO(text)):
            self.assertEqual({row[f] for f in study.FIELDS}, {""})

    def test_model_reply_parser(self):
        self.assertEqual(study.parse_areas('{"areas": ["actions", "retrieval"]}'), ["retrieval", "actions"])
        self.assertEqual(study.parse_areas('{"areas": []}'), [])
        for bad in ("", "retrieval", "[]", '{"areas": "answers"}', '{"areas": ["other"]}',
                    '{"areas": ["answers", "answers"]}', '{"areas": [[]]}', '{"areas": [], "x": 1}'):
            with self.subTest(bad):
                self.assertIsNone(study.parse_areas(bad))

    def test_predict_runs_each_arm_on_the_description_only(self):
        prompts = []
        def complete(prompt):
            prompts.append(prompt)
            if len(prompts) == 2:
                raise ValueError("reply was cut off")
            return '{"areas": ["answers"]}'
        cases = {"c00": "Answers questions", "c01": "A music synthesizer"}
        result = study.predict(cases, complete)
        self.assertEqual(result["arms"]["planner"], {"c00": ["answers"], "c01": []})
        self.assertEqual(result["arms"]["always_all"]["c01"], list(study.TASKS))
        self.assertEqual(result["arms"]["generic_prompt"], {"c00": ["answers"], "c01": None})
        self.assertIn("Answers questions", prompts[0])
        self.assertEqual(len(prompts), 2)

    def test_lenient_arm_reads_an_empty_object_as_no_areas(self):
        for reply, strict, lenient in (("{}", None, []), ('{"areas": ["answers"]}', ["answers"], ["answers"]),
                                       ("unsure", None, None)):
            with self.subTest(reply):
                arms = study.predict({"c00": "Answers questions"}, lambda prompt: reply)["arms"]
                self.assertEqual(arms["generic_prompt"]["c00"], strict)
                self.assertEqual(arms["generic_prompt_lenient"]["c00"], lenient)

    def test_server_failure_stops_the_run_instead_of_scoring_the_model_wrong(self):
        def offline(prompt):
            raise ConnectionRefusedError("server stopped")
        with self.assertRaises(ConnectionRefusedError):
            study.predict({"c00": "Answers questions"}, offline)

    def test_extracts_first_plain_paragraph_verbatim(self):
        prose = "Harbor Desk helps ferry passengers change bookings and understand delays before they leave home."
        readme = f"# Harbor\n\n[![badge](x)](y)\n\n<p>html</p>\n\n```\n{prose.upper()}\n```\n\nToo short.\n\n{prose}\n\nLater text."
        self.assertEqual(study.extract(readme), prose)
        self.assertEqual(study.extract(readme.replace("\n", "\r\n")), prose)
        self.assertEqual(study.extract("**Harbor**" + prose[6:]), prose)
        for unusable in ("", "# Title", "word " * 200, "=" + prose, "See https://example.com " + prose):
            self.assertIsNone(study.extract(unusable))

    def test_sampling_keeps_one_repository_per_owner_in_hash_order(self):
        names = ["b/one", "a/one", "A/two", "c/one", "karthikreddyyalala/Evals"]
        chosen = study.sample_order(names)
        self.assertEqual(chosen, study.sample_order(names[::-1]))
        self.assertEqual(sorted(n.split("/")[0].lower() for n in chosen), ["a", "b", "c"])

    def test_fetch_rejects_changed_source(self):
        prose = "Harbor Desk helps ferry passengers change bookings and understand delays before they leave home."
        entry = dict(case_id="c00", repo="harbor/desk", commit="a" * 40, path="docs/READ ME.md",
                     readme_sha256=study.sha256(prose.encode()).hexdigest())
        lock = dict(cases=[entry], cases_sha256=_digest({"c00": prose}))
        urls = []
        self.assertEqual(study.fetch(lock, lambda url: urls.append(url) or prose.encode()), {"c00": prose})
        self.assertEqual(urls, [f"https://raw.githubusercontent.com/harbor/desk/{'a' * 40}/docs/READ%20ME.md"])
        with self.assertRaisesRegex(ValueError, "c00"):
            study.fetch(lock, lambda url: prose.encode() + b"!")


if __name__ == "__main__":
    unittest.main()
