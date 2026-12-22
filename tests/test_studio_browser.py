"""Optional end-to-end smoke test using a locally installed Chrome and ChromeDriver."""
import json
import shutil
import socket
import subprocess
import tempfile
from threading import Thread
import time
import unittest
from urllib.request import Request, urlopen

from ky_evals.studio import server


@unittest.skipUnless(shutil.which("chromedriver") and
                     (shutil.which("google-chrome") or shutil.which("chromium")),
                     "Chrome and ChromeDriver required")
class StudioBrowserTest(unittest.TestCase):
    def start(self):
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
        driver = subprocess.Popen(["chromedriver", f"--port={port}"], stdout=subprocess.DEVNULL)
        self.addCleanup(driver.wait, 10)
        self.addCleanup(driver.terminate)
        for _ in range(100):
            try:
                self.call("/status")
                break
            except OSError:
                time.sleep(.05)
        options = {"args": ["--headless=new", "--disable-dev-shm-usage",
                            "--disable-background-networking", "--no-first-run",
                            f"--user-data-dir={profile.name}"]}
        session = self.call("/session", {"capabilities": {"alwaysMatch": {
            "browserName": "chrome", "goog:chromeOptions": options}}})
        self.base += "/session/" + session["sessionId"]
        self.addCleanup(self.call, "", None, "DELETE")
        self.call("/url", {"url": f"http://127.0.0.1:{studio.server_port}/try"})

    def call(self, path, payload=None, method=None):
        body = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.base + path, body, {"Content-Type":"application/json"}, method=method)
        with urlopen(request, timeout=30) as response:
            return json.load(response)["value"]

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
    def test_dashboard_stays_self_contained_and_matches_demo(self):
        from ky_evals.dashboard_ui import page
        from ky_evals.run_ui import EXAMPLES
        from ky_evals.studio import STYLE

        html = page(STYLE)
        self.assertIn('href="#tools"', html)
        self.assertIn('id="tools" tabindex="-1"', html)
        self.assertIn("<summary>", html)
        for value in EXAMPLES["answers"]:
            self.assertIn(value, html)
        self.assertNotIn("<script", html)
        self.assertNotIn("https://", html)
        self.assertLess(len(html.encode()), 12 * 1024)
