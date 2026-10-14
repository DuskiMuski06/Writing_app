"""S5 speed work (b): a timeline skips the redraw for the echo of its own pan or
zoom save, and only for that. A throwaway world on the scratch server (port
8765), placeholder strings only.

Usage: s5_echo.py"""
import sys

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Echo check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


timeline = api.post(f"{W}/documents", json={"kind": "timeline", "title": "History"}).json()
TL = f"{W}/documents/{timeline['id']}"
first = api.post(f"{TL}/entries", json={"title": "Alpha", "start": {"era": "year", "year": 10}}).json()["entry_id"]
api.post(f"{TL}/entries", json={"title": "Beta", "start": {"era": "year", "year": 40}})
PANE = ".pane.is-active"
COUNT = """() => { const v = worldbuilder.workspace.activePane.view; window.__renders = 0;
  if (!v.__counted) { const r = v.render.bind(v); v.render = () => { window.__renders += 1; r(); }; v.__counted = true; } }"""
PAN = """() => { const body = document.querySelector('.pane.is-active .tla-body'); const box = body.getBoundingClientRect();
  body.dispatchEvent(new WheelEvent('wheel', { deltaX: 60, clientX: box.left + 200, clientY: box.top + 60, bubbles: true, cancelable: true })); }"""
SAVED = "() => !worldbuilder.workspace.activePane.view.pendingAxis"

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1500, "height": 900})
        page = context.new_page()
        other = context.new_page()
        errors = []
        for pg in (page, other):
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            pg.goto(f"{BASE}/worlds/{world}")
            pg.wait_for_selector(".doc-group")
            pg.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline['id']}', {{focus: true}})")
            pg.wait_for_selector(f"{PANE} .tla-item")
        labels = lambda: page.locator(f"{PANE} .tla-item").all_inner_texts()  # noqa: E731

        # 1. Our own pan: saved, and its echo draws nothing more.
        page.evaluate(COUNT)
        revision = api.get(TL).json()["revision"]
        page.evaluate(PAN)
        page.wait_for_timeout(1500)
        page.wait_for_function(SAVED)
        saved = api.get(TL).json()
        renders = page.evaluate("window.__renders")
        on_screen = page.evaluate("worldbuilder.workspace.activePane.view.doc.revision")
        check("own pan: saved, and its echo skipped (no full redraw)", saved["revision"] > revision and renders == 0 and on_screen == saved["revision"],
              f"renders {renders}, revision {on_screen} vs {saved['revision']}")
        check("…and the other window still follows the saved view's document", other.evaluate(
            f"worldbuilder.workspace.activePane.view.doc.revision") == saved["revision"])

        # 2. A remote entry edit that reaches the server right after our pan, before
        # our save: our save's own answer carries it, and it shows.
        page.evaluate(COUNT)
        page.evaluate(PAN)
        api.patch(f"{TL}/entries/{first}", json={"title": "Alpha edited"})  # no broadcast: it only arrives in our save's answer
        page.wait_for_timeout(1500)
        page.wait_for_function(SAVED)
        page.wait_for_timeout(300)
        check("a remote entry edit arriving right after a pan still shows", "Alpha edited" in labels() and page.evaluate("window.__renders") >= 1,
              str(labels()))

        # 3. Another window changes the axis and an entry together: it shows here.
        page.evaluate(COUNT)
        other.evaluate("""async ([url, entry]) => {
          await fetch(url + '/entries/' + entry, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({title: 'Alpha again'})});
          const r = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({data: {axis: {x: 50, k: 3}}})});
          worldbuilder.store.setDocument(await r.json(), worldbuilder.workspace.activePane.view);
        }""", [TL, first])
        page.wait_for_function(f"[...document.querySelectorAll('{PANE} .tla-item')].some((e) => e.textContent.includes('Alpha again'))", timeout=6000)
        check("a remote edit that also changes the axis still shows", page.evaluate("window.__renders") >= 1)

        # 4. Our own answer with our revision but something else changed: redraws.
        decision = page.evaluate("""() => { const v = worldbuilder.workspace.activePane.view;
          const doc = structuredClone(v.doc); doc.revision += 1; v.ownAxisRevision = doc.revision;
          const axisOnly = structuredClone(doc); axisOnly.data.axis = { x: 1, k: 1 };
          const withEntry = structuredClone(axisOnly); withEntry.data.entries[0].title = 'changed';
          const result = [v.isOwnAxisEcho(axisOnly, v), v.isOwnAxisEcho(withEntry, v), v.isOwnAxisEcho(axisOnly, 'broadcast')];
          const wrongRevision = structuredClone(axisOnly); wrongRevision.revision += 1; result.push(v.isOwnAxisEcho(wrongRevision, v));
          v.ownAxisRevision = null; return result; }""")
        check("the echo test: axis only from us = skip; anything else, another origin or another revision = redraw",
              decision == [True, False, False, False], str(decision))
        check("no page errors", not errors, "\n".join(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
    print(f"{sum(results)} of {len(results)} passed")
