"""Install one built wheel in a fresh venv and exercise its release entry points."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlencode
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def verify(wheel):
    wheel = wheel.resolve(strict=True)
    with ZipFile(wheel) as archive:
        entries = archive.namelist()
        assert "ky_evals/studio.py" in entries
        for name in ("studio.css", "geist.woff2", "geist-mono.woff2", "GEIST-OFL.txt"):
            assert f"ky_evals/static/{name}" in entries, f"Wheel does not contain {name}"
        assert not any(name.startswith(("tests/", "runs/", ".git/")) for name in entries)
        metadata_entry = next(name for name in entries if name.endswith(".dist-info/METADATA"))
        license_entry = metadata_entry.removesuffix("METADATA") + "licenses/LICENSE"
        assert license_entry in entries, "Wheel does not contain the project's MIT license"
        metadata = archive.read(metadata_entry).decode("utf-8")
        assert "License-Expression: MIT\n" in metadata
        assert "License-File: LICENSE\n" in metadata
        assert archive.read(license_entry) == (ROOT / "LICENSE").read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = dict(os.environ)
        for key in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(key, None)
        subprocess.run([sys.executable, "-m", "venv", str(work / "venv")],
                       check=True, cwd=work, env=env, timeout=90)
        binary_dir = work / "venv" / ("Scripts" if os.name == "nt" else "bin")
        exe = ".exe" if os.name == "nt" else ""
        python = binary_dir / ("python" + exe)
        cli = binary_dir / ("ky-evals" + exe)
        studio = binary_dir / ("ky-evals-studio" + exe)
        subprocess.run([str(python), "-I", "-m", "pip", "install", "--no-index",
                        "--no-deps", str(wheel)], cwd=work, env=env,
                       check=True, stdout=subprocess.DEVNULL, timeout=90)

        def run(args, code=0):
            result = subprocess.run([str(arg) for arg in args], cwd=work, env=env,
                                    capture_output=True, text=True, timeout=30, encoding="utf-8")
            if result.returncode != code:
                raise RuntimeError(f"Expected exit {code}, got {result.returncode}: {result.stderr}")
            return result.stdout

        planned = json.loads(run([cli, "plan", "--goal", "Installed release test", "--k", "3"]))
        assert planned["k"] == 3
        run([python, "-I", "-m", "ky_evals", "plan", "--goal", "Module check", "--k", "3"])
        advice = run([binary_dir / ("ky-evals-advise" + exe), ROOT / "ky_evals", "--goal", "Search policies"])
        assert "# Evaluation plan" in advice and "every item that matters" in advice
        run([cli, "init", "--example"])
        suite = work / "evals" / "app.py"
        assert "tried forbidden tool" in run([cli, "test", "--out", "before.json"], 1)
        suite.write_text(suite.read_text(encoding="utf-8").replace("RETURN_DAYS = 45", "RETURN_DAYS = 30"), encoding="utf-8")
        assert "# Evals: passed" in run([cli, "test", "--baseline", "before.json", "--out", "after.json"])
        assert "caught 15 of 17 planted faults" in run([cli, "mutate", "after.json"])
        # An AI grader (a stand-in, so no model is called), another wording and a human check of the grader.
        (suite.parent / "judge.py").write_text(
            "import json\ndef grade(prompt):\n"
            "    good = 'cannot' in json.loads(prompt)['answer']\n"
            "    return json.dumps({'verdict': 'pass' if good else 'fail', 'rationale': 'stand-in'})\n", encoding="utf-8")
        settings, cases = suite.parent / "suite.json", suite.parent / "cases.jsonl"
        settings.write_text(json.dumps({**json.loads(settings.read_text(encoding="utf-8")), "judge": "judge.py:grade"}), encoding="utf-8")
        rows = [json.loads(line) for line in cases.read_text(encoding="utf-8").splitlines()]
        for row in rows:
            if row["id"] == "late-refund":
                row["variants"] = ["B-204 did not work out, money back please"]
                row["expect"]["judge"] = ["Says the refund is not possible"]
        cases.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        assert "2 passed, 0 failed" in run([cli, "test", "--out", "graded.json"])
        assert "late-refund~1" in (work / "graded.json").read_text(encoding="utf-8")
        labels = work / "labels.jsonl"
        run([cli, "check-judge", "graded.json", "--labels", labels])
        labels.write_text(labels.read_text(encoding="utf-8").replace('"human": null', '"human": "pass"'), encoding="utf-8")
        run([cli, "check-judge", "graded.json", "--labels", labels])
        run([cli, "init", ROOT / "ky_evals", "--goal", "Answers questions", "--dir", work / "drafts"])
        assert "no reviewed cases" in run([cli, "test", work / "drafts" / "suite.json"], 1)
        fixtures = [ROOT / "examples" / name for name in
                    ("suite.json", "cases.jsonl", "base.jsonl", "new.jsonl")]
        comparison = json.loads(run([cli, "run", *fixtures]))
        assert comparison["regressions"]["recall"], "Synthetic regression vanished"
        run([cli, "run", "--strict", *fixtures], 1)
        run([cli, "plan", "--goal", "Invalid k", "--k", "0"], 2)
        run([python, "-I", "-m", "pip", "check"])

        process = subprocess.Popen([str(studio), "--port", "0"], cwd=work, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8")
        try:
            ready = queue.Queue()
            reader = threading.Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True)
            reader.start()
            match = re.fullmatch(r"Open http://127\.0\.0\.1:(\d+)/dashboard\n", ready.get(timeout=15))
            reader.join(timeout=1)
            if not match:
                raise RuntimeError("Installed Studio failed to start")
            port = int(match[1])
            pages = {}
            for route in ("/", "/dashboard", "/design", "/try", "/providers", "/calibrate", "/studio.js",
                          "/review.js", "/providers.js", "/calibrate.js",
                          "/studio.css", "/geist.woff2", "/geist-mono.woff2"):
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    connection.request("GET", route)
                    response = connection.getresponse()
                    content = response.read()
                    assert response.status == 200 and content
                    assert int(response.getheader("Content-Length")) == len(content)
                    pages[route] = response.status
                finally:
                    connection.close()
            form = urlencode(dict(max_failed_sessions=0, max_p95_ms=500, max_cost_microusd=1000,
                                  max_tokens=500, mode="clean", critical="[]", baseline="", candidate=""))
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                connection.request("POST", "/", form, {"Content-Type": "application/x-www-form-urlencoded",
                                                       "Origin": f"http://127.0.0.1:{port}"})
                response = connection.getresponse()
                assert response.status == 200 and b"Release passed" in response.read()
            finally:
                connection.close()
        finally:
            process.terminate()
            try:
                process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=10)
        return dict(wheel=wheel.name, sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(),
                    wheel_bytes=wheel.stat().st_size, python=run([python, "--version"]).strip(),
                    installed_outside_checkout=True, installed_without_index=True,
                    dependency_check="passed", license_check="MIT file and metadata present",
                    plan="passed", regular_run_exit=0, strict_regression_exit=1,
                    invalid_input_exit=2, studio_pages=pages, studio_clean_gate="passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.wheel), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
