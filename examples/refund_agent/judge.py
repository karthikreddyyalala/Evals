"""An AI grader on a local Ollama model. Point a suite at it with "judge": "judge.py:grade"."""
import json
import os
from urllib.request import Request, urlopen

# Prefer a different model from the one being tested, because models can favor their own writing.
MODEL = os.environ.get("JUDGE_MODEL", "llama3.2:3b")
URL = os.environ.get("JUDGE_URL", "http://127.0.0.1:11434")


def grade(prompt):
    body = json.dumps(dict(model=MODEL, messages=[dict(role="user", content=prompt)], format="json", stream=False,
                           options=dict(temperature=0, seed=42))).encode()
    with urlopen(Request(URL + "/api/chat", body, {"Content-Type": "application/json"}), timeout=180) as response:
        return json.load(response)["message"]["content"]
