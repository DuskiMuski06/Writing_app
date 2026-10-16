"""M2 in Edge: the server killed mid-typing. Runs its OWN server on port 8767 with
its own empty data folder (never the scratch copy's server, never the real
data), kills it while a chapter is being written, and checks that no word is
lost: the page keeps the text and says it isn't saved, keeps it on this
computer, saves it once the server is back; and, with the page closed while
the server was down, offers it back when the chapter is opened again.
Synthetic filler only.

Usage: m2_crash.py <scratch dir>"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
SCRATCH = Path(sys.argv[1])
DATA = SCRATCH / "m2_crash_data" / "worlds"
PORT = 8767
BASE = f"http://127.0.0.1:{PORT}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def start():
    env = {**os.environ, "WORLDBUILDER_DATA": str(DATA), "WORLDBUILDER_AUTOBACKUP": "0"}
    proc = subprocess.Popen([str(ROOT / ".venv/Scripts/python.exe"), "-m", "uvicorn", "app.main:app", "--port", str(PORT)],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            if httpx.get(f"{BASE}/api/worlds", timeout=1).status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise RuntimeError("the test server didn't start")


def kill(proc):
    proc.kill()
    proc.wait(timeout=10)


shutil.rmtree(DATA.parent, ignore_errors=True)
DATA.mkdir(parents=True)
server = start()
api = httpx.Client(base_url=BASE, timeout=30)
world = api.post("/api/worlds", json={"name": "Crash check"}).json()["id"]
W = f"/api/worlds/{world}"
plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "Plan"}).json()["id"]
chapter = api.post(f"{W}/documents/{plan}/chapters", json={"title": "One"}).json()["chapter_id"]
api.put(f"{W}/documents/{plan}/chapters/{chapter}/text", json={"text": "Kaveroli dal tor.", "base_revision": 0})
URL = f"{W}/documents/{plan}/chapters/{chapter}/text"
EDITOR = ".pane.is-active .ms-text"
READ = f"import('/static/js/manuscript/text.js').then((m) => m.readText(document.querySelector('{EDITOR}')))"


def saved_text():
    return httpx.get(f"{BASE}{URL}", timeout=5).json()["text"]


def until(test, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if test():
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    return False


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1300, "height": 850})
        page = context.new_page()
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{chapter}', {{focus: true}})")
        page.wait_for_selector(f"{EDITOR} > div")
        page.locator(f"{EDITOR} > div").last.click()
        page.keyboard.press("End")
        page.keyboard.type(" one")
        check("typing saves while the server runs", until(lambda: saved_text() == "Kaveroli dal tor. one", 8))

        # --- killed mid-typing ---
        page.keyboard.type(" two")
        kill(server)
        page.keyboard.type(" three")
        page.wait_for_function("document.querySelector('.pane.is-active .ms-status').textContent.startsWith('Not saved, retrying')", timeout=15000)
        status = page.locator(".pane.is-active .ms-status").inner_text()
        check("server killed: “Not saved, retrying …” in words, the text still on the page",
              "Your text is still here" in status and page.evaluate(READ) == "Kaveroli dal tor. one two three", status)
        draft = page.evaluate(f"JSON.parse(localStorage.getItem('worldbuilder:chapter-draft:{world}:{plan}:{chapter}'))")
        check("...and kept on this computer", draft and draft["text"] == "Kaveroli dal tor. one two three")
        server = start()
        check("server back: the retry saves every word", until(lambda: saved_text() == "Kaveroli dal tor. one two three", 30))
        page.wait_for_function("document.querySelector('.pane.is-active .ms-status').textContent.startsWith('Saved ')", timeout=10000)
        check("...and the page says “Saved …”", page.locator(".pane.is-active .ms-status").inner_text().startswith("Saved "))

        # --- killed, and the page closed before it came back ---
        page.locator(f"{EDITOR} > div").last.click()
        page.keyboard.press("End")
        kill(server)
        page.keyboard.type(" four")
        page.wait_for_timeout(1500)  # the local copy follows typing within a second
        page.close()
        server = start()
        check("page closed while the server was down: nothing saved yet", saved_text() == "Kaveroli dal tor. one two three")
        page = context.new_page()
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{chapter}', {{focus: true}})")
        page.wait_for_selector(".pane.is-active .ms-banner:not([hidden])", timeout=10000)
        banner = page.locator(".pane.is-active .ms-banner").inner_text()
        check("reopened: the unsaved text is offered back, with its word count", "wasn't saved was kept on this computer (7 words)" in banner, banner)
        page.locator(".pane.is-active .ms-banner").get_by_role("button", name="Recover it").click()
        check("...Recover it: every word saved", until(lambda: saved_text() == "Kaveroli dal tor. one two three four", 8))
        browser.close()
finally:
    try:
        kill(server)
    except Exception:  # noqa: BLE001 - already gone
        pass
    shutil.rmtree(DATA.parent, ignore_errors=True)
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
