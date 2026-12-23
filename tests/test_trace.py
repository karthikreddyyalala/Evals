"""Tool attempts must be recorded faithfully, and forbidden ones stopped."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import inspect
import unittest

from ky_evals import ToolBlocked, traced
from ky_evals.trace import recording


class TraceTests(unittest.TestCase):
    def test_positional_and_keyword_calls_record_the_same_arguments(self):
        @traced
        def refund(order, amount=5):
            return f"{order}:{amount}"
        with recording() as calls:
            self.assertEqual(refund("A", 2), "A:2")
            refund(amount=2, order="A")
            refund("A")
        same = dict(tool="refund", args=dict(order="A", amount=2))
        self.assertEqual(calls, [same, same, dict(tool="refund", args=dict(order="A"))])

    def test_outside_a_recording_nothing_changes(self):
        @traced
        def add(a, *rest, **extra):
            "Adds."
            return a + sum(rest) + sum(extra.values())
        self.assertEqual(add(1, 2, b=3), 6)
        self.assertEqual((add.__name__, add.__doc__, list(inspect.signature(add).parameters)),
                         ("add", "Adds.", ["a", "rest", "extra"]))

    def test_forbidden_tool_is_recorded_but_never_runs(self):
        ran = []
        @traced(name="issue_refund")
        def anything(order):
            ran.append(order)
        with recording(forbidden=["issue_refund"]) as calls:
            with self.assertRaises(ToolBlocked) as stopped:
                anything("A")
        # Agents read this message, and a model that knows it is tested may behave differently.
        self.assertNotRegex(str(stopped.exception).lower(), "eval|test|case")
        self.assertEqual((ran, calls), ([], [dict(tool="issue_refund", args=dict(order="A"))]))
        with recording(forbidden=["*"]), self.assertRaises(ToolBlocked):
            anything("A")
        self.assertEqual(ran, [])

    def test_failed_and_malformed_attempts_still_count(self):
        @traced
        def broken(order):
            raise KeyError("missing")
        with recording() as calls:
            with self.assertRaises(KeyError):
                broken("A")
            with self.assertRaises(TypeError):
                broken(wrong=1)
        self.assertEqual([c["args"] for c in calls], [dict(order="A"), dict(wrong=1)])

    def test_arguments_are_copied_before_the_tool_can_change_them(self):
        @traced
        def clear(items, thing=None):
            items.clear()
        with recording() as calls:
            clear([1, 2], thing=object)
        self.assertEqual(calls[0]["args"]["items"], [1, 2])
        self.assertIsInstance(calls[0]["args"]["thing"], str)

    def test_methods_omit_self(self):
        class Shop:
            @traced
            def look(self, order):
                return order
        with recording() as calls:
            Shop().look("A")
        self.assertEqual(calls[0]["args"], dict(order="A"))

    def test_async_tools_and_worker_threads(self):
        @traced
        async def fetch(order):
            return order
        @traced
        def look(order):
            return order
        self.assertTrue(inspect.iscoroutinefunction(fetch))
        with recording() as calls:
            self.assertEqual(asyncio.run(fetch("A")), "A")
            with ThreadPoolExecutor(1) as pool:
                pool.submit(look, "B").result()
        self.assertEqual([c["args"]["order"] for c in calls], ["A", "B"])

    def test_recordings_cannot_overlap(self):
        with recording():
            with self.assertRaises(RuntimeError):
                with recording():
                    pass
        with recording() as calls:
            self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
