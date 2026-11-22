"""A recovered draft whose values the server already has: no conflict prompt.

Window A edits a card while its saves fail, so the draft waits in localStorage.
The same values then reach the server (as when A's retry lands). Window B opens,
restores the draft and sends it against the old revision: the server answers 409
with a copy that already holds every value. That must resolve as saved, not ask
"Changed elsewhere". Scratch server on 8765; placeholder strings only."""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probes import open_same_tabs  # noqa: E402
import fixture_world  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
world = api.post("/api/worlds", json={"name": "Draft echo"}).json()["id"]
W = f"/api/worlds/{world}"
card = api.post(f"{W}/cards", json={"type": "place", "title": "Echo", "body": [fixture_world.text_row("H", "start")]}).json()
url = f"{W}/cards/{card['id']}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


SESSION = f"worldbuilder.store.sessions.get('{card['id']}')"
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context()
        a = context.new_page()
        a.on("dialog", lambda d: d.accept())
        a.goto(f"{BASE}/worlds/{world}")
        a.wait_for_selector(".doc-group")
        a.evaluate(f"worldbuilder.workspace.open('card', '{card['id']}')")
        a.wait_for_selector(".section-body")
        a.route("**/api/worlds/*/cards/*", lambda route: route.abort() if route.request.method == "PATCH" else route.continue_())
        a.locator(".section-body").click(); a.keyboard.press("Control+End"); a.keyboard.type(" typed")
        a.wait_for_function(f"{SESSION}.status === 'error'", timeout=10000)
        stored = api.get(url).json()["card"]
        body = [fixture_world.text_row(*fixture_world.texts(stored)[0], id=stored["body"][0]["blocks"][0]["id"])]
        body[0]["blocks"][0]["data"]["body"] = "start typed"
        api.patch(url, json={"base_revision": stored["revision"], "body": body})  # the same values land

        b = context.new_page()
        b.on("dialog", lambda d: d.accept())
        b.goto(f"{BASE}/worlds/{world}")
        open_same_tabs(a, b)   # a second window starts with the new-tab page (workspace-drag P3)
        b.wait_for_selector(".section-body")
        b.wait_for_function(f"['saved', 'conflict'].includes({SESSION}?.status)", timeout=10000)
        status = b.evaluate(f"{SESSION}.status")
        check("window B: a recovered draft the server already has resolves as saved", status == "saved", status)
        check("...with nothing left to save", b.evaluate(f"Object.keys({SESSION}.draft).length") == 0)
        check("...and the text as it was", fixture_world.texts(api.get(url).json()["card"])[0][1] == "start typed")
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
