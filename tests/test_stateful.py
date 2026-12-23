import unittest

from ky_evals.stateful import reference_call, model_turn, replay, archived_outcomes


class CounterAPI:
    def __init__(self):
        self.value = 0
        self._secret = 0

    def _load_scenario(self, config, long_context=False):
        self.value = config.get("value", 0)

    def add(self, n=1):
        self.value += n
        return self.value

    def get(self):
        return self.value

    def get_notes(self, notes=[]):
        notes.append(len(notes))
        return list(notes)

    def _dangerous(self):
        raise RuntimeError("must not be called")


class StatefulTests(unittest.TestCase):
    def test_reference_literals(self):
        self.assertEqual(reference_call("add(-2)"), ("add", [-2], {}))
        self.assertEqual(reference_call("add(n=1)"), ("add", [], {"n": 1}))
        for bad in ("__import__('os').system('whoami')", "add(n=get())",
                    "add(**{'n': 2})", "add(n=1, n=2)", "_dangerous()"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reference_call(bad)

    def test_model_turn(self):
        turn = [[{"add": '{"n":2}'}], "plain response"]
        self.assertEqual(model_turn(turn), [("add", [], {"n": 2})])
        self.assertEqual(model_turn(['<tool_call>{"name":"get","arguments":{}}</tool_call>']),
                         [("get", [], {})])
        for bad in [["<tool_call>broken"], [[{"get": '{"a": 1,"a": 2}'}]], ["</tool_call>"]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                model_turn(bad)

    def run_replay(self, prediction, gold=None, **kwargs):
        prompt = {"involved_classes": ["CounterAPI"], "initial_config": {"CounterAPI": {"value": 2}},
                  "excluded_function": None}
        prompt.update(kwargs)
        return replay(prompt, gold or [["add(3)"], ["get()"]], prediction, {"CounterAPI": CounterAPI})

    def test_persistent_state_and_repeated_runs(self):
        p = [[[{"add": '{"n":3}'}]], [[{"get": "{}"}]]]
        self.assertTrue(self.run_replay(p)["passed"])
        self.assertTrue(self.run_replay(p)["passed"])

    def test_first_turn_failure_and_no_actual_tool_execution(self):
        p = [[[{"add": '{"n":4}'}]], [[{"get": "{}"}]]]
        result = self.run_replay(p)
        self.assertEqual((result["reason"], result["turn"]), ("state_mismatch", 0))
        result = self.run_replay([[ [{"_dangerous": "{}"}] ], [[{"get": "{}"}]]])
        self.assertEqual(result["reason"], "unknown_tool")
        self.assertEqual(self.run_replay(p, excluded_function=["add"])["reason"], "unknown_tool")

    def test_no_calls_and_length(self):
        self.assertEqual(self.run_replay([["text"], ["text"]])["reason"], "empty_turn")
        self.assertEqual(self.run_replay([])["reason"], "turn_count")
        p = [[[{"get": "{}"}]], [[{"get": "{}"}]]]
        self.assertEqual(self.run_replay(p, gold=[[], ["get()"]])["reason"], "unexpected_call")

    def test_prior_response_can_satisfy_later_turn(self):
        p = [[[{"get": "{}"}]], [[{"get": "{}"}], [{"get": "{}"}]]]
        self.assertTrue(self.run_replay(p, gold=[["get()"], ["get()", "get()"]])["passed"])
        self.assertEqual(self.run_replay(p, gold=[["get()"], ["get()"] * 4])["reason"],
                         "response_mismatch")

    def test_mutable_default_does_not_leak_between_trajectories(self):
        p = [[[{"get_notes": "{}"}]]]
        for _ in range(3):
            self.assertTrue(self.run_replay(p, gold=[["get_notes()"]])["passed"])
        self.assertEqual(CounterAPI.get_notes.__defaults__, ([],))

    def test_archive_summary_integrity(self):
        rows = [{"accuracy": .5, "correct_count": 1, "total_count": 2},
                {"id": "a", "valid": False}]
        self.assertEqual(archived_outcomes(rows, {"a", "b"}), {"a": False, "b": True})
        with self.assertRaises(ValueError):
            archived_outcomes(rows + [rows[1]], {"a", "b"})


if __name__ == "__main__":
    unittest.main()
