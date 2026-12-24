"""Real Chrome smoke tests, optional locally and required in the browser CI job."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Thread
import time
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from ky_evals.studio import server


BROWSER_REQUIRED = os.environ.get("EVALS_BROWSER_REQUIRED") == "1"
BROWSER_DISABLED = os.environ.get("EVALS_BROWSER_DISABLED") == "1"
DRIVER = shutil.which(os.environ.get("EVALS_CHROMEDRIVER", "chromedriver"))
BROWSER = (shutil.which(os.environ["EVALS_CHROME_BINARY"])
           if "EVALS_CHROME_BINARY" in os.environ else
           shutil.which("google-chrome") or shutil.which("chromium"))


@unittest.skipUnless(BROWSER_REQUIRED or (DRIVER and BROWSER and not BROWSER_DISABLED),
                     "Browser tests disabled or Chrome and ChromeDriver unavailable")
class StudioBrowserTest(unittest.TestCase):
    def start(self):
        self.assertFalse(BROWSER_DISABLED, "Required browser tests cannot be disabled")
        self.assertTrue(BROWSER and DRIVER,
                        "Install Chrome/ChromeDriver or set EVALS_CHROME_BINARY and EVALS_CHROMEDRIVER")
        studio = server(0)
        self.addCleanup(studio.server_close)
        Thread(target=studio.serve_forever, daemon=True).start()
        self.addCleanup(studio.shutdown)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.base = f"http://127.0.0.1:{port}"
        profile = tempfile.TemporaryDirectory()
        self.addCleanup(profile.cleanup)
        driver = subprocess.Popen([DRIVER, f"--port={port}"], stdout=subprocess.DEVNULL)
        self.addCleanup(driver.wait, 10)
        self.addCleanup(driver.terminate)
        for _ in range(100):
            try:
                self.call("/status")
                break
            except OSError:
                time.sleep(.05)
        else:
            self.fail("ChromeDriver did not start")
        options = {"binary": BROWSER, "args": ["--headless=new", "--disable-dev-shm-usage",
                            "--disable-background-networking", "--no-first-run",
                            f"--user-data-dir={profile.name}"]}
        # Opt-in only for isolated test environments that cannot start Chrome's
        # sandbox. These tests navigate exclusively to the local Studio server.
        if os.environ.get("EVALS_TEST_CHROME_NO_SANDBOX") == "1":
            options["args"].append("--no-sandbox")
        session = self.call("/session", {"capabilities": {"alwaysMatch": {
            "browserName": "chrome", "goog:chromeOptions": options}}})
        self.base += "/session/" + session["sessionId"]
        self.addCleanup(self.call, "", None, "DELETE")
        self.call("/url", {"url": f"http://127.0.0.1:{studio.server_port}/try"})

    def call(self, path, payload=None, method=None):
        body = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.base + path, body, {"Content-Type":"application/json"}, method=method)
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)["value"]
        except HTTPError as exc:
            raise AssertionError(f"WebDriver {path}: {exc.read(4096).decode('utf-8', 'replace')}") from exc

    def js(self, code):
        return self.call("/execute/sync", {"script": code, "args": []})

    def wait_until(self, condition):
        for _ in range(100):
            if self.js("return " + condition):
                return
            time.sleep(.05)
        self.fail(condition)

    def test_keyboard_mobile_and_rerun(self):
        self.start()
        self.call("/goog/cdp/execute", {"cmd":"Emulation.setDeviceMetricsOverride",
                  "params":{"width":360,"height":780,"deviceScaleFactor":1,"mobile":True}})
        self.assertEqual(self.js("return innerWidth"), 360)
        self.assertLessEqual(self.js("return document.documentElement.scrollWidth"), 360)
        self.js("document.querySelector('.toolbar button').focus()")
        self.call("/actions", {"actions":[{"type":"key","id":"keyboard","actions":[
            {"type":"keyDown","value":chr(0xE007)},{"type":"keyUp","value":chr(0xE007)}]}]})
        self.wait_until("document.activeElement.id === 'outcome'")
        self.assertIn("2 of 3", self.js("return document.activeElement.innerText"))
        self.assertLessEqual(self.js("return document.documentElement.scrollWidth"), 360)
        self.js("""const input = document.querySelector('#expected0');
                   input.dataset.saved = input.value;
                   input.value = '{';
                   input.dispatchEvent(new Event('input', {bubbles:true}));
                   document.querySelector('.toolbar button').click()""")
        self.wait_until("document.activeElement.id === 'expected0'")
        self.assertEqual(self.js("return document.querySelector('#observed1').value"), "14 days")
        self.assertEqual(self.js("return document.querySelector('#outcome').innerText"), "")
        self.js("""const input = document.querySelector('#expected0');
                   input.value = input.dataset.saved;
                   document.querySelector('#observed1').value = '30 days';
                   document.querySelector('.toolbar button').click()""")
        self.wait_until("document.querySelector('#outcome').innerText.includes('3 of 3')")
        self.call("/goog/cdp/execute", {"cmd":"Emulation.clearDeviceMetricsOverride","params":{}})
        self.call("/window/rect", {"width":1280, "height":850})
        self.assertTrue(self.js("return document.documentElement.scrollWidth <= innerWidth"))

    def test_release_check_never_leaves_a_stale_verdict(self):
        self.start()
        self.call("/goog/cdp/execute", {"cmd":"Emulation.setDeviceMetricsOverride",
                  "params":{"width":360,"height":780,"deviceScaleFactor":1,"mobile":True}})
        self.call("/url", {"url":self.js("return location.origin") + "/"})
        self.assertLessEqual(self.js("return document.documentElement.scrollWidth"), 360)
        self.assertLess(self.js("return document.querySelector('.verdict').getBoundingClientRect().bottom"), 700)
        result = "document.querySelector('#result').innerText"
        self.js("document.querySelector('[value=clean]').click()")
        self.wait_until(result + ".includes('Release passed')")
        self.js("""const field = document.querySelector('#tokens');
                   field.value = '379';
                   field.dispatchEvent(new Event('input', {bubbles:true}))""")
        self.assertNotIn("Release passed", self.js("return " + result))
        self.assertFalse(self.js("return !!document.querySelector('#result [download]')"))
        self.js("document.querySelector('#check button').click()")
        self.wait_until(result + ".includes('Release blocked')")
        self.assertEqual(self.js("return document.activeElement.id"), "result")
        self.js("""document.querySelector('#must').value = 'nobody';
                   document.querySelector('#check button').click()""")
        self.wait_until("!!document.querySelector('#result [role=alert]')")
        self.assertNotIn("Release", self.js("return " + result))
        self.js("""document.querySelector('#must').value = 'refund-a, refund-b';
                   document.querySelector('#cost').value = '0.000599';
                   document.querySelector('#check button').click()""")
        self.wait_until(result + ".includes('$0.000599')")
        self.js("document.querySelector('[value=custom]').click()")
        self.wait_until(result + ".includes('Add two recordings')")
        self.assertFalse(self.js("return document.querySelector('#files').hidden"))

    def test_release_check_compares_uploaded_recordings(self):
        from ky_evals.conversations import demo
        self.start()
        self.call("/url", {"url":self.js("return location.origin") + "/"})
        self.js("document.querySelector('[value=custom]').click()")
        self.call("/execute/sync", {"script": """
            for (const [id, rows] of Object.entries(arguments[0])) {
              const transfer = new DataTransfer();
              transfer.items.add(new File([JSON.stringify(rows)], id + '.json'));
              document.getElementById(id).files = transfer.files;
            }
            document.querySelector('#files button').click()""",
            "args": [{"baseline": demo(), "candidate": demo(True)}]})
        self.wait_until("document.querySelector('#result').innerText.includes('Release blocked')")
        self.assertNotIn("money back", self.js("return document.querySelector('#result').innerText"))

    def test_draft_review_and_run(self):
        self.start()
        self.call("/url", {"url":self.js("return location.origin") + "/design"})
        self.js("""document.querySelector('[name=answers]').click();
                   document.querySelector('[action="/draft"] button').click()""")
        self.wait_until("!!document.querySelector('#review output')")
        self.assertEqual(self.js("return document.querySelector('output').innerText"), "0 of 3 decided")
        self.js("""document.querySelectorAll('#review fieldset').forEach((card, i) => {
                     card.querySelector(i ? '[value=reject]' : '[value=accept]').click();
                     card.querySelector('[id^=reason]').value = 'Because';
                   });
                   document.querySelector('#review').dispatchEvent(new Event('input'))""")
        self.assertEqual(self.js("return document.querySelector('output').innerText"), "2 of 3 decided")
        self.js("""document.querySelector('#evidence0').value = 'returns-policy';
                   document.querySelector('#review').dispatchEvent(new Event('input'))""")
        self.assertEqual(self.js("return document.querySelector('output').innerText"), "3 of 3 decided")
        self.js("document.querySelector('#review button').click()")
        self.wait_until("!!document.querySelector('#execute')")
        self.js("""document.querySelector('#expected0').value = 'Yes';
                   document.querySelector('#observed0').value = 'No';
                   document.querySelector('.toolbar button').click()""")
        self.wait_until("document.activeElement.id === 'outcome'")
        self.assertIn("0 of 1 checks passed", self.js("return document.activeElement.innerText"))
        self.assertEqual(self.js("return document.querySelector('.test-case').dataset.result"), "bad")

    def test_provider_form_mobile(self):
        self.start()
        self.call("/goog/cdp/execute", {"cmd":"Emulation.setDeviceMetricsOverride",
                  "params":{"width":360,"height":780,"deviceScaleFactor":1,"mobile":True}})
        self.call("/url", {"url":self.js("return location.origin") + "/providers"})
        self.js("document.querySelector('button').click()")
        self.wait_until("document.querySelector('[role=alert]').textContent.length > 0")
        self.js("document.querySelector('[name=model3]').value='local:8b';document.querySelector('button').click()")
        self.wait_until("document.querySelector('[download]')")
        self.assertLessEqual(self.js("return document.documentElement.scrollWidth"), 360)
        self.js("document.querySelector('[name=model3]').dispatchEvent(new Event('input',{bubbles:true}))")
        self.assertFalse(self.js("return !!document.querySelector('[download]')"))

    def test_calibration_upload_and_reset(self):
        from ky_evals.pipeline import templates
        from ky_evals.semantic import assess
        from tests.test_providers import fixture
        from tests.test_semantic_flow import offline_judge
        plan, gold, _ = fixture()
        _, actual = templates(plan)
        actual["cases"] = dict.fromkeys(gold["cases"], "candidate")
        report = assess(plan, gold, actual, offline_judge, "demo", 2)
        self.start()
        self.call("/url", {"url": self.js("return location.origin") + "/calibrate"})
        upload = """
        const input = document.getElementById(arguments[0]);
        const transfer = new DataTransfer();
        transfer.items.add(new File([JSON.stringify(arguments[1])], 'example.json'));
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', {bubbles:true}));
        document.querySelector('[type=submit]').click();
        """
        self.call("/execute/sync", {"script": upload, "args": ["report", report]})
        self.wait_until("!!document.querySelector('[download=\"labels.json\"]')")
        labels = report["labels"]
        labels[0]["human"] = "fail"
        self.call("/execute/sync", {"script": upload, "args": ["labels", labels]})
        self.wait_until("!!document.querySelector('[download=\"calibration.json\"]')")
        self.assertIn("50%", self.js("return document.getElementById('results').innerText"))
        self.js("document.querySelector('[type=reset]').click()")
        self.wait_until("!document.querySelector('[download]')")

    def test_calibration_example_toggle(self):
        self.start()
        self.call("/url", {"url": self.js("return location.origin") + "/calibrate"})
        self.js("document.querySelector('.example summary').focus()")
        self.call("/actions", {"actions":[{"type":"key","id":"keyboard","actions":[
            {"type":"keyDown","value":"\uE007"},{"type":"keyUp","value":"\uE007"}]}]})
        self.wait_until("document.querySelector('.example').open")
        self.assertIn("Missed failures 1", self.js("return document.querySelector('.example').innerText"))

    def test_dashboard_mobile_demo(self):
        self.start()
        self.call("/goog/cdp/execute", {"cmd":"Emulation.setDeviceMetricsOverride",
                  "params":{"width":360,"height":780,"deviceScaleFactor":1,"mobile":True}})
        self.call("/url", {"url": self.js("return location.origin") + "/dashboard"})
        self.assertLessEqual(self.js("return document.documentElement.scrollWidth"), 360)
        self.js("document.querySelector('a[href=\"/try\"]').focus()")
        self.call("/actions", {"actions":[{"type":"key","id":"keyboard","actions":[
            {"type":"keyDown","value":"\uE007"},{"type":"keyUp","value":"\uE007"}]}]})
        self.wait_until("location.pathname === '/try' && !!document.querySelector('#execute')")
        self.js("document.querySelector('a[href=\"/dashboard\"]').click()")
        self.wait_until("location.pathname === '/dashboard'")

    def test_comparison_file_replacement(self):
        from ky_evals.providers import compare
        from tests.test_providers import ENV, fixture, response
        report = compare(*fixture(), env=ENV, transport=response)
        self.start()
        self.call("/url", {"url": self.js("return location.origin") + "/providers"})
        upload = """
        const input = document.getElementById('comparison-file');
        const transfer = new DataTransfer();
        transfer.items.add(new File([JSON.stringify(arguments[0])], 'comparison.json'));
        input.files = transfer.files;
        input.dispatchEvent(new Event('change', {bubbles:true}));
        """
        self.call("/execute/sync", {"script": upload, "args": [report]})
        self.wait_until("document.querySelector('#scores').innerText.includes('2 disagreements')")
        self.call("/execute/sync", {"script": upload, "args": [{}]})
        self.wait_until("document.querySelector('#file-status').innerText.includes('complete comparison')")
        self.assertFalse(self.js("return !!document.querySelector('#scores table')"))

    def test_dashboard_keyboard_and_reduced_motion(self):
        self.start()
        self.call("/goog/cdp/execute", {"cmd":"Emulation.setEmulatedMedia",
                  "params":{"features":[{"name":"prefers-reduced-motion","value":"reduce"}]}})
        self.call("/goog/cdp/execute", {"cmd":"Emulation.setDeviceMetricsOverride",
                  "params":{"width":320,"height":640,"deviceScaleFactor":1,"mobile":True}})
        self.call("/url", {"url": self.js("return location.origin") + "/dashboard"})

        def key(value):
            self.call("/actions", {"actions":[{"type":"key","id":"keyboard","actions":[
                {"type":"keyDown","value":value},{"type":"keyUp","value":value}]}]})

        key("\uE004")  # Tab to the skip link.
        self.assertEqual(self.js("return document.activeElement.hash"), "#tools")
        key("\uE007")
        self.wait_until("document.activeElement.id === 'tools'")
        key("\uE004")
        self.assertEqual(self.js("return document.activeElement.pathname"), "/design")
        self.js("document.querySelector('.demo summary').focus()")
        key("\uE007")
        self.wait_until("document.querySelector('.demo details').open")
        self.assertIn("30 days", self.js("return document.querySelector('.demo').innerText"))
        self.assertEqual(self.js("return document.getAnimations().length"), 0)
        self.assertLessEqual(self.js("return document.documentElement.scrollWidth"), 320)


class StudioOverviewTests(unittest.TestCase):
    def test_required_browser_never_silently_skips_missing_executables(self):
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, EVALS_BROWSER_REQUIRED="1", EVALS_BROWSER_DISABLED="0",
                       EVALS_CHROME_BINARY=os.path.join(directory, "missing-browser"),
                       EVALS_CHROMEDRIVER=os.path.join(directory, "missing-driver"))
            result = subprocess.run(
                [sys.executable, "-m", "unittest",
                 "tests.test_studio_browser.StudioBrowserTest.test_dashboard_mobile_demo", "-v"],
                env=env, capture_output=True, text=True, timeout=30,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Install Chrome/ChromeDriver", result.stderr)

    def test_dashboard_stays_self_contained_and_matches_demo(self):
        from ky_evals.dashboard_ui import page
        from ky_evals.run_ui import EXAMPLES
        from ky_evals.studio import SAMPLE, _verdict

        html = page(_verdict(SAMPLE, brief=True)[2])
        self.assertIn('href="#tools"', html)
        self.assertIn('id="tools" tabindex="-1"', html)
        self.assertIn("<summary>", html)
        for value in EXAMPLES["answers"]:
            self.assertIn(value, html)
        self.assertNotIn("<script", html)
        self.assertNotIn("https://", html)
        self.assertLess(len(html.encode()), 12 * 1024)
