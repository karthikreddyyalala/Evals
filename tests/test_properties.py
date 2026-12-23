"""Rules that must hold for any input, checked on seeded random data against independent definitions."""
import copy
from itertools import combinations
import json
from math import comb
import random
import unittest

from ky_evals.calibration import calibrate
from ky_evals.metrics import score
from ky_evals.mutate import FAULTS, _mutant
from ky_evals.suite import _canonical, _failures, _fold, _summary

# Quotes, escapes, line breaks, combining accents, invisible and unpaired characters.
PIECES = ["a", "B", "\u00e9", "e\u0301", '"', "\\", "\n", " ", "\u00df", "\u0130", "\u200b", "3", "{", "|", "\ufb01", "\u03c2",
          "\ud800", "\U0001f600", "\x00", "\u202e"]


class Properties(unittest.TestCase):
    def setUp(self):
        self.random = random.Random(7)

    def text(self):
        return "".join(self.random.choices(PIECES, k=self.random.randint(0, 8)))

    def value(self, depth=0):
        kind = self.random.randint(0, 7 if depth < 3 else 4)
        if kind < 5:
            return [None, self.random.random() < .5, self.random.randint(-5, 99), self.random.choice([1.5, 40.0, -0.0]), self.text()][kind]
        size = range(self.random.randint(0, 3))
        return {self.text(): self.value(depth + 1) for _ in size} if kind == 7 else [self.value(depth + 1) for _ in size]

    def strings(self, value):
        if isinstance(value, dict):
            return [s for key, item in value.items() for s in [key, *self.strings(item)]]
        return [value] if isinstance(value, str) else [s for item in value for s in self.strings(item)] if isinstance(value, list) else []

    def failures(self, expect, output, state=None):
        return _failures(dict(id="c", input="x", expect=expect), dict(output=output, calls=[], sources=None, state=state), 5, None)

    def test_text_inside_a_reply_is_always_found_and_a_value_equals_itself(self):
        searched = 0
        for _ in range(4000):
            value = self.value()
            found = [s for s in self.strings(value) if _fold(s)]
            if found:
                part = self.random.choice(found)
                start = self.random.randrange(len(part))
                part = part[start:start + 5]
                if _fold(part) and any(_fold(part) in _fold(s) for s in found):
                    searched += 1
                    for reply in [value] if isinstance(value, str) else [value, json.dumps(value)]:
                        self.assertTrue(self.failures({"excludes": [part]}, reply), (part, reply))
                        self.assertFalse(self.failures({"contains": [part]}, reply), (part, reply))
            self.assertFalse(self.failures({"equals": value}, copy.deepcopy(value)), value)
            self.assertFalse(self.failures({"state": {"s": value}}, "", {"s": json.loads(json.dumps(value))}), value)
        self.assertGreater(searched, 1000)

    def test_repeat_reliability_is_the_share_of_attempt_subsets_that_all_passed(self):
        for n in range(1, 8):
            for passes in range(n + 1):
                trials = [dict(latency_ms=1, cost_usd=None, error=None)] * n
                row = dict(id="c", trials=trials, passes=passes, pass_rate=passes / n)
                found = _summary([row], [dict(expect={})], dict(trials=n, k=5))["pass_hat_k"]
                for k in range(1, n + 1):
                    subsets = list(combinations([True] * passes + [False] * (n - passes), k))
                    self.assertAlmostEqual(found[str(k)], sum(map(all, subsets)) / comb(n, k))

    def test_retrieval_scores_match_their_definitions(self):
        documents = [f"d{i}" for i in range(8)]
        for _ in range(1000):
            ranked, k = self.random.sample(documents, self.random.randint(0, 8)), self.random.randint(1, 9)
            relevant = self.random.sample(documents, self.random.randint(1, 5))
            result, hits = score(ranked, relevant, k), set(ranked[:k]) & set(relevant)
            self.assertAlmostEqual(result["recall"], len(hits) / len(relevant))
            self.assertAlmostEqual(result["rr"], next((1 / i for i, d in enumerate(ranked[:k], 1) if d in relevant), 0))
            self.assertEqual(set(result["missing"]), set(relevant) - hits)

    def test_kappa_matches_its_definition(self):
        for _ in range(1000):
            n = self.random.randint(1, 12)
            pairs = [(self.random.choice(["pass", "fail"]), self.random.choice(["pass", "fail"])) for _ in range(n)]
            result = calibrate([dict(case_id=str(i), human=h, judge=j) for i, (h, j) in enumerate(pairs)])
            observed = sum(h == j for h, j in pairs) / n
            human, judge = (sum(pair[i] == "fail" for pair in pairs) / n for i in (0, 1))
            chance = human * judge + (1 - human) * (1 - judge)
            self.assertAlmostEqual(result["agreement"], observed)
            if chance == 1:
                self.assertIsNone(result["cohen_kappa"])
            else:
                self.assertAlmostEqual(result["cohen_kappa"], (observed - chance) / (1 - chance))

    def test_a_planted_fault_changes_a_copy_and_never_the_recording(self):
        planted = 0
        for _ in range(500):
            calls = [dict(tool="pay", args=dict(id="A", amount=self.random.randint(1, 9))) for _ in range(self.random.randint(0, 2))]
            trial = dict(output=self.value(), calls=calls, sources=self.random.choice([None, [], ["a"]]),
                         state=self.random.choice([None, dict(paid=[dict(c["args"]) for c in calls])]))
            before = copy.deepcopy(trial)
            for fault in FAULTS:
                changed = _mutant(fault, trial, {"pay"}, [])
                self.assertEqual(trial, before)
                if changed is not None:
                    planted += 1
                    self.assertNotEqual(_canonical(changed), _canonical(trial))
        self.assertGreater(planted, 500)


if __name__ == "__main__":
    unittest.main()
