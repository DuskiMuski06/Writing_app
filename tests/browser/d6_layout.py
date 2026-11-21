"""Dictionary marks survive the workspace moving its panes.

Opening or closing a pane makes the workspace rebuild its pane row, which takes
each pane out of the page and puts it back. The DOM collapses every live range
inside a moved subtree, so before F5 every dictionary mark in a card vanished
the moment a pane opened or closed beside it, until its text was next edited.
(Fixed in F5: marks.js refresh() on the workspace's layout event.) This check
fails on the code before that fix and passes after it.

A throwaway world on the scratch server (port 8765); placeholder strings only.
Usage: d6_layout.py"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Dsix layout check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


try:
    lang = api.post(f"{W}/languages", data={"name": "Testlang", "script": "none"}).json()
    api.patch(f"{W}/documents/{lang['id']}", json={"data": {"detect": True}})
    api.post(f"{W}/languages/{lang['id']}/words", json={"spelling": "zub"})
    api.post(f"{W}/languages/{lang['id']}/words", json={"spelling": "taln ar"})
    a = api.post(f"{W}/cards", json={"type": "place", "title": "A", "body": [fixture_world.text_row("", "a zub and the taln ar here")]}).json()
    b = api.post(f"{W}/cards", json={"type": "place", "title": "B"}).json()
    MARKS = "[...CSS.highlights.get('lexicon')].map((r) => r.toString()).sort()"
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1500, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('card', '{a['id']}')")
        page.wait_for_function("(CSS.highlights.get('lexicon')?.size || 0) === 2", timeout=8000)
        expected = page.evaluate(MARKS)
        check("the card's words are marked", expected == ["taln ar", "zub"], str(expected))
        page.evaluate(f"worldbuilder.workspace.open('card', '{b['id']}', {{ beside: true }})")
        page.wait_for_timeout(600)
        check("they stay marked when a pane opens beside it", page.evaluate(MARKS) == expected, str(page.evaluate(MARKS)))
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(600)
        check("...and when that pane closes", page.evaluate(MARKS) == expected, str(page.evaluate(MARKS)))
        page.evaluate("worldbuilder.workspace.setMaximized(worldbuilder.workspace.panes[0])")
        page.wait_for_timeout(400)
        page.evaluate("worldbuilder.workspace.setMaximized(null)")
        page.wait_for_timeout(600)
        check("...and after maximising and restoring", page.evaluate(MARKS) == expected, str(page.evaluate(MARKS)))
        check("no page errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
