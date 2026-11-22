"""Card editing regression (the autosave engine), against the scratch server on
8765. Run before and after generalising CardSession: every check must still pass.
Runs in the frozen fixture world (tests/fixtures/regress_world.json), built for
the run and deleted at the end. Placeholder strings only."""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
world, types = fixture_world.create(api)
card = api.post(f"/api/worlds/{world}/cards", json={"type": types["Fixture type"], "title": "Regress card",
                                                   "body": [fixture_world.text_row("One", "first body")]}).json()
cid = card["id"]
url = f"/api/worlds/{world}/cards/{cid}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def server():
    return api.get(url).json()["card"]


def status(page):
    return page.evaluate(f"worldbuilder.store.sessions.get('{cid}')?.status")


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('card', '{cid}')")
        page.wait_for_selector(".card-title-text")
        title = page.locator(".pane.is-active .card-title-text")
        body = page.locator(".pane.is-active .section-body").first

        # 1. Typing saves after the pause.
        title.click(); page.keyboard.press("End"); page.keyboard.type(" x")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'")
        check("title saves", server()["title"] == "Regress card x")
        check("pane shows Saved", "Saved" in page.locator(".pane.is-active .pane-status").inner_text())

        # 2. Newlines in a section body.
        body.click(); page.keyboard.press("Control+End"); page.keyboard.press("Enter"); page.keyboard.type("second line")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'")
        check("body newline saved", fixture_world.texts(server())[0][1] == "first body\nsecond line")

        # 3. Split panes follow each other.
        page.evaluate("worldbuilder.workspace.split(worldbuilder.workspace.activePane)")
        page.wait_for_function("document.querySelectorAll('.card-title-text').length === 2")
        left, right = page.locator(".card-title-text").nth(0), page.locator(".card-title-text").nth(1)
        left.click(); page.keyboard.press("End"); page.keyboard.type("y")
        page.wait_for_function("document.querySelectorAll('.card-title-text')[1].textContent.endsWith('xy')")
        check("split pane follows live", right.inner_text() == "Regress card xy")
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.panes[1])")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'")

        # 4. An outside change to a different key merges silently.
        body.click(); page.keyboard.press("Control+End"); page.keyboard.type(" mine")
        rev = server()["revision"]
        api.patch(url, json={"base_revision": rev, "title": "Outside title"})
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'", timeout=10000)
        saved = server()
        check("different-key change merges", saved["title"] == "Outside title" and fixture_world.texts(saved)[0][1].endswith(" mine"),
              f"{saved['title']!r} / {fixture_world.texts(saved)[0][1]!r}")
        page.wait_for_function("document.querySelector('.pane.is-active .card-title-text').textContent === 'Outside title'")
        check("the outside title appears on screen", title.inner_text() == "Outside title")

        # 5. Same key: the conflict prompt, then Keep mine.
        title.click(); page.keyboard.press("End"); page.keyboard.type(" A")
        api.patch(url, json={"base_revision": server()["revision"], "title": "Theirs"})
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'conflict'", timeout=10000)
        check("conflict prompt shows", "Changed elsewhere" in page.locator(".pane.is-active .pane-status").inner_text())
        page.locator(".pane.is-active .pane-status button", has_text="Keep mine").click()
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'")
        check("Keep mine saves ours", server()["title"] == "Outside title A")
        # ... and Load theirs.
        title.click(); page.keyboard.press("End"); page.keyboard.type(" B")
        api.patch(url, json={"base_revision": server()["revision"], "title": "Theirs again"})
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'conflict'", timeout=10000)
        page.locator(".pane.is-active .pane-status button", has_text="Load theirs").click()
        page.wait_for_function("document.querySelector('.pane.is-active .card-title-text').textContent === 'Theirs again'")
        check("Load theirs shows theirs", server()["title"] == "Theirs again" and status(page) == "saved")

        # 6. Offline: error with Retry, then saved.
        context.set_offline(True)
        title.click(); page.keyboard.press("End"); page.keyboard.type(" off")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'error'", timeout=10000)
        check("offline shows an error with Retry", page.locator(".pane.is-active .pane-status button", has_text="Retry").count() == 1)
        context.set_offline(False)
        page.locator(".pane.is-active .pane-status button", has_text="Retry").click()
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'")
        check("Retry saves", server()["title"] == "Theirs again off")

        # 7. An unsaved edit survives a reload.
        page.route("**/api/worlds/*/cards/*", lambda route: route.abort() if route.request.method == "PATCH" else route.continue_())
        body.click(); page.keyboard.press("Control+End"); page.keyboard.type(" kept")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'error'", timeout=10000)
        stored = page.evaluate(f"localStorage.getItem('worldbuilder:draft:{world}:{cid}')")
        check("draft mirrored to localStorage under the old key", stored and "kept" in stored)
        # Saves stay blocked through the reload (or the unload flush would save it).
        page.reload()
        page.wait_for_selector(".card-title-text")
        page.wait_for_function("document.querySelector('.pane.is-active .section-body')?.textContent.endsWith(' kept')", timeout=10000)
        check("the draft is back on screen after reload", not fixture_world.texts(server())[0][1].endswith(" kept"))
        page.unroute("**/api/worlds/*/cards/*")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}')?.status === 'saved'", timeout=15000)
        check("and saves once the server is reachable", fixture_world.texts(server())[0][1].endswith(" kept"))

        # 8. Another window follows.
        other = context.new_page()
        other.goto(f"{BASE}/worlds/{world}")
        other.wait_for_selector(".doc-group")   # a second window starts with the new-tab page (workspace-drag P3)
        other.evaluate(f"worldbuilder.workspace.open('card', '{cid}')")
        page.locator(".pane.is-active .card-title-text").click(); page.keyboard.press("End"); page.keyboard.type("!")
        other.wait_for_function("document.querySelector('.pane.is-active .card-title-text')?.textContent.endsWith('!')", timeout=8000)
        check("another window follows", True)
        other.close()

        # 9. A refused value is set aside; the rest still saves.
        page.evaluate(f"""() => {{
          const s = worldbuilder.store.sessions.get('{cid}');
          s.edit('title', '', 'test', {{immediate: true}});
          s.edit('aliases', ['zed'], 'test', {{immediate: true}});
        }}""")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'error'", timeout=10000)
        page.wait_for_timeout(800)
        check("422 sets aside the bad value and saves the rest", server()["aliases"] == ["zed"] and server()["title"].endswith("!"))
        check("its message is shown", "empty" in page.locator(".pane.is-active .pane-status").inner_text().lower())
        page.evaluate(f"worldbuilder.store.sessions.get('{cid}').edit('title', 'Regress done', 'test', {{immediate: true}})")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'")

        check("no page errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(url)
    fixture_world.delete(api, world)
print(f"\n{sum(results)} of {len(results)} passed")
