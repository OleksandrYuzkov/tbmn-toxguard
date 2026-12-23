"""Мінімальний клієнт Chrome DevTools Protocol для керування headless Edge/Chrome."""
import base64
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request

from websockets.sync.client import connect

CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


class Browser:
    def __init__(self, width=1400, height=1000, port=9333):
        exe = os.getenv("BROWSER") or next(p for p in CANDIDATES if os.path.exists(p))
        self.profile = tempfile.mkdtemp(prefix="e2e-profile-")
        self.proc = subprocess.Popen([exe, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={self.profile}",
                                      f"--window-size={width},{height}", "--no-first-run", "--disable-extensions", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                pages = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json").read())
                ws = next(p["webSocketDebuggerUrl"] for p in pages if p["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        self.ws = connect(ws, max_size=None)
        self.ids = itertools.count(1)
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})

    def call(self, method, params=None):
        i = next(self.ids)
        self.ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == i:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr):
        r = self.call("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", r["exceptionDetails"]))
        return r["result"].get("value")

    def goto(self, url):
        self.call("Page.navigate", {"url": url})
        self.wait("document.readyState === 'complete'")

    def wait(self, expr, timeout=60, every=0.25):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.js(f"Boolean({expr})"):
                    return
            except RuntimeError:
                pass
            time.sleep(every)
        raise TimeoutError(expr)

    def text(self, sel):
        return self.js(f"document.querySelector({json.dumps(sel)})?.innerText ?? ''")

    def click(self, sel):
        self.wait(f"document.querySelector({json.dumps(sel)})")
        self.js(f"document.querySelector({json.dumps(sel)}).click()")

    def shot(self, path, full=True):
        params = {"format": "png"}
        if full:
            h = self.js("Math.max(document.body.scrollHeight, window.innerHeight)")
            w = self.js("window.innerWidth")
            params.update({"captureBeyondViewport": True, "clip": {"x": 0, "y": 0, "width": w, "height": h, "scale": 1}})
        data = self.call("Page.captureScreenshot", params)["data"]
        with open(path, "wb") as f:
            f.write(base64.b64decode(data))

    def close(self):
        try:
            self.call("Browser.close")
        except Exception:
            pass
        self.proc.wait(timeout=10)
        shutil.rmtree(self.profile, ignore_errors=True)
