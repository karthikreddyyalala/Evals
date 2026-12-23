import unittest
from examples.bfcl_benchmark import paired

from ky_evals.tool_replay import parse_calls, judge_call, replay, official_verdicts, replay_abstention


def fixture():
    prompt = {
        "id": "q1",
        "function": [{
            "name": "math.call",
            "parameters": {"type": "dict", "properties": {
                "n": {"type": "integer"}, "units": {"type": "string"},
                "items": {"type": "array", "items": {"type": "float"}},
            }, "required": ["n", "items"]},
        }]
    }
    gold = {"id": "q1", "ground_truth": [{"math.call": {
        "n": [1], "units": ["", "m"], "items": [[1.0, 2.0]]
    }}]}
    result = {"id": "q1", "result": [{"math_call": '{"n":1,"items":[1.0,2.0]}'}]}
    return prompt, gold, result


class ToolReplayTests(unittest.TestCase):
    def test_paired_gate_evidence(self):
        a={"a":True,"b":False,"c":None,"d":True}
        b={"a":False,"b":True,"c":None,"d":True}
        self.assertEqual(paired(a,b),{"improved":["b"],"regressed":["a"],"unchanged":1,"excluded":["c"]})
        with self.assertRaises(ValueError):
            paired(a,{"a":True})

    def test_native_and_tagged(self):
        p,g,r = fixture()
        self.assertEqual(parse_calls(r["result"]), [("math_call", {"n": 1, "items": [1.0,2.0]})])
        self.assertTrue(judge_call(p,g,r["result"])["passed"])
        tagged = '<tool_call>{"name":"math.call","arguments":{"n":1,"items":[1.0,2.0],"units":"m"}}</tool_call>'
        self.assertTrue(judge_call(p,g,tagged)["passed"])

    def test_malformed_and_extra(self):
        p,g,r = fixture()
        for result in [
            [{"math_call": '{"n":1,"n":1,"items":[1.0,2.0]}'}],
            [{"math_call": '{"n":1,"items":[1.0,2.0],"secret":"x"}'}],
            [{"math_call": '{"n":true,"items":[1.0,2.0]}'}],
            [{"math_call": '{"n":1,"items":[1,2]}'}],
            r["result"]*2, "I'll call the tool", [{"other_call":'{"n":1,"items":[1.0,2.0]}'}],
            [{"math_call": '{"n":1,"items":[1.0,2.0],"units":"M"}'}],
        ]:
            with self.subTest(result=result):
                self.assertFalse(judge_call(p,g,result)["passed"])

    def test_nested_alternatives(self):
        p,g,r = fixture()
        p["function"][0]["parameters"] = {"type":"dict","required":["d"],"properties":{"d":{"type":"dict"}}}
        g["ground_truth"][0]["math.call"] = {"d":[{"city":["LA","Los Angeles"],"number":[1]}]}
        for city in ("LA","Los Angeles"):
            raw = [{"math_call": {"d":{"city":city,"number":1}}}]
            self.assertTrue(judge_call(p,g,raw)["passed"])
        self.assertFalse(judge_call(p,g,[{"math_call":{"d":{"city":"LA","number":True}}}])["passed"])

    def test_parallel_matching_and_duplicates(self):
        p,g,r = fixture()
        # First expectation accepts either value, second accepts only one.
        g["ground_truth"] = [{"math.call":{"n":[1,2],"units":[""],"items":[[1.0,2.0]]}},
                              {"math.call":{"n":[1],"units":[""],"items":[[1.0,2.0]]}}]
        a = [{"math_call":{"n":1,"items":[1.0,2.0]}},{"math_call":{"n":2,"items":[1.0,2.0]}}]
        self.assertTrue(judge_call(p,g,a)["passed"])
        self.assertTrue(judge_call(p,g,list(reversed(a)))["passed"])
        self.assertFalse(judge_call(p,g,[a[1],a[1]])["passed"])

    def test_reference_errors_are_explicit(self):
        p,g,r=fixture()
        g["ground_truth"][0]["math.call"]["unknown"] = [1]
        with self.assertRaises(ValueError):
            replay([p],[g],[r])
        report=replay([p],[g],[r],allow_invalid_reference=True)
        self.assertEqual(report["reference_coverage"],0)
        self.assertIsNone(report["accuracy"])
        self.assertEqual(report["rows"]["q1"]["reason"],"invalid_reference")

    def test_replay_missing_and_unknown(self):
        p,g,r = fixture()
        report = replay([p],[g],[])
        self.assertEqual(report["coverage"], 0)
        self.assertEqual(report["accuracy"], 0)
        with self.assertRaises(ValueError):
            replay([p],[g],[dict(r,id="other")])
        with self.assertRaises(ValueError):
            replay([p],[g],[r,r])
        with self.assertRaises(ValueError):
            replay([p],[],[r])

    def test_abstention_and_malformed_call(self):
        p,g,r=fixture()
        for raw,passed in [("No applicable tool",True),([],True),
                           ("",False),("<tool_call>broken",False),
                           ([{"unknown":{}}],False)]:
            report=replay_abstention([p],[dict(r,result=raw)])
            self.assertEqual(report["rows"]["q1"]["passed"],passed)
        self.assertEqual(replay_abstention([p],[])["accuracy"],0)

    def test_archived_verdict_integrity(self):
        p,g,r = fixture()
        rows = [{"accuracy":0,"total_count":1,"correct_count":0},
                {"id":"q1","valid":False,"prompt":p,"possible_answer":g["ground_truth"],"model_result_raw":r["result"]}]
        self.assertEqual(official_verdicts([p],[g],[r],rows),{"q1":False})
        rows[1]["possible_answer"] = []
        with self.assertRaises(ValueError):
            official_verdicts([p],[g],[r],rows)


if __name__ == "__main__":
    unittest.main()
