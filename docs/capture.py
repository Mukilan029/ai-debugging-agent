"""Optional mock recording. Run from project root with Playwright, Edge and Pillow."""

import sys, os, tempfile, threading, time, io
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright
from pytest import MonkeyPatch
import uvicorn

workspace = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DEBUGAGENT_HOME"] = workspace.name
sys.path.insert(0, str(Path("tests").resolve()))
from test_agent import test_pipeline
from debugagent import database as db
from debugagent.api import app

db.init()
with MonkeyPatch.context() as mp:
    test_pipeline(mp, "VERIFIED_FIX")
server = uvicorn.Server(
    uvicorn.Config(app, host="127.0.0.1", port=18772, log_level="error")
)
threading.Thread(target=server.run, daemon=True).start()
while not server.started:
    time.sleep(0.1)
frames = []
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge")
    p = b.new_page()
    errors = []
    p.on("pageerror", lambda err: errors.append(str(err)))
    p.goto("http://127.0.0.1:18772")
    p.wait_for_selector(".row", timeout=4000)
    for width in [390, 768, 1024, 1440, 1190]:
        p.set_viewport_size({"width": width, "height": 780})
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth"), width

    def snap():
        p.evaluate(
            """()=>{if(!document.querySelector('#mock'))document.body.insertAdjacentHTML('beforeend','<div id="mock" style="position:fixed;bottom:12px;right:16px;background:#ff855b;color:#111;padding:6px 12px;border-radius:5px;font-weight:600">SIMULATED RUN</div>')}"""
        )
        frames.append(Image.open(io.BytesIO(p.screenshot())).convert("RGB"))

    snap()
    p.locator(".row").first.click()
    p.wait_for_selector("#replay", timeout=4000)
    snap()
    p.get_by_text("Patch", exact=True).scroll_into_view_if_needed()
    p.evaluate("scrollTo(0,document.querySelectorAll('article')[3].offsetTop-20)")
    snap()
    p.evaluate("scrollTo(0,document.body.scrollHeight)")
    snap()
    p.locator("#bench").click()
    p.wait_for_selector("#benchmark article")
    assert not errors, errors
    b.close()
server.should_exit = True
frames[0].save(
    "docs/demo.gif", save_all=True, append_images=frames[1:], duration=2300, loop=0
)
frames[0].resize((714, 468)).save(".venv/preview.png")
