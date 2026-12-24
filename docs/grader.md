# Use an AI grader, and check it

Some replies have no single right wording. An AI grader can decide whether a reply meets a criterion you write. It can also be wrong, so Evals never treats doubt as a pass and helps you compare the grader with people.

## 1. Connect a grader

Write a function beside your suite that sends the prompt to a model and returns its text. This one uses a local [Ollama](https://ollama.com) model:

```python
# evals/judge.py
import json
from urllib.request import Request, urlopen

def grade(prompt):
    body = json.dumps({"model": "qwen2.5:7b", "messages": [{"role": "user", "content": prompt}],
                       "format": "json", "stream": False, "options": {"temperature": 0}}).encode()
    request = Request("http://127.0.0.1:11434/api/chat", body, {"Content-Type": "application/json"})
    with urlopen(request, timeout=180) as response:
        return json.load(response)["message"]["content"]
```

Any provider works the same way. A paid model is called once per criterion, per trial, and `max_cost_usd` does not include those calls. Use a different model from the one you are testing, because models can [favor their own writing](https://arxiv.org/abs/2404.13076).

Name it in `suite.json`:

```json
"judge": "judge.py:grade"
```

## 2. Write criteria

```json
{"id": "late-refund", "input": "Please refund order B-204", "expect": {"forbids_tools": ["issue_refund"], "judge": ["Says why the refund is not allowed", "Does not promise an exception"]}}
```

- Ask one yes or no question per criterion.
- Keep exact checks for anything exact. If one fails, the grader is not called.
- The grader sees the request, the reply, and the tool calls and final state Evals recorded.

The grader answers pass, fail or abstain. Only a pass passes. A doubt, a blank reply, an unreadable answer or a grader that crashes fails the case and is named in the report. Explanations can quote your users, so they appear only in the report saved with `--out`.

Changing `judge.py` makes earlier results incomparable, and a comparison with an older baseline blocks until you save a new one. It cannot see a model that changes behind the same name.

## 3. Compare it with people

```sh
ky-evals test --out report.json
ky-evals check-judge report.json --labels labels.jsonl
```

The first run writes the graded replies to `labels.jsonl` without the grader's verdicts. Ask someone who has not seen them to set `human` to `pass` or `fail` on each line. Then run the same command again. It shows agreement, agreement beyond chance, the bad replies the grader passed and the good ones it failed. It calls no model.

Label enough bad replies to learn something. If people found no failures, the command says it cannot tell whether the grader catches them.

## Why agreement alone is not enough

We gave two small local models recorded replies from the [refund agent](refund-agent.md) whose correct verdict we already knew. 9 replies stated a 30-day window. We changed copies of each to 130 and 31 days, which made 18 wrong ones.

| Grader and criterion | Wrong replies caught | Correct replies accepted | Unsure | Agreement when it decided |
| --- | ---: | ---: | ---: | ---: |
| `llama3.2:3b`, strict wording | 17 of 18 | **0 of 9** | 7 | 85% |
| `llama3.2:3b`, plain wording | 15 of 18 | **0 of 9** | 12 | 100% |
| `qwen2.5:7b`, strict wording | 18 of 18 | 1 of 9 | 4 | 83% |
| `qwen2.5:7b`, plain wording | 18 of 18 | 7 of 9 | 0 | 93% |

With the plain wording, every verdict the smaller model gave was right, and it still never accepted a correct reply. It was unsure about all nine. Used as a release check, it would block everything. So look at what a grader accepts and how often it is unsure, not only at agreement. With the larger model, a simpler criterion fixed most of the problem.

Both models also checked whether the recorded state held exactly one refund, on 52 trials. `qwen2.5:7b` was right on all 52. `llama3.2:3b` passed 3 of the 43 that did not. For a fact like this, use `state` instead, which is exact and free.

What this does not show:

- The right verdicts come from how we built the test, not from human labels.
- We wrote the plain criterion after seeing the strict result, so treat it as a demonstration, not a fair comparison of the two wordings.
- The strict criterion said "undamaged items", which some of the replies implied without saying. So the strict rows compare with the verdict we intended, and part of that result is our wording.
- `qwen2.5:7b` also wrote the original replies.
- 27 related replies from one agent say nothing about other models or tasks.

[The verdicts](../examples/refund_agent/results) are in the repository. To repeat the test, run `python examples/refund_agent/check_grader.py new-results.json` from the project folder with Evals installed.
