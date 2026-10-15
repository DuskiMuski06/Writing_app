"""B3 in Edge: deletes go to the trash with Undo, the Trash view, and Undo for a
move to a folder. Against the scratch server on 8765 (a copy of the data; never
the real one), in the frozen fixture world. Everything it makes is removed at the
end. Placeholder strings only.

Usage: b3_trash.py"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


target = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Deleted one"}).json()["id"]
holder = next(d["id"] for d in api.get(f"{W}/documents").json() if d.get("title") == "Placeholder one")
api.post(f"{W}/cards/{holder}/links", json={"target_card_id": target, "relation": "ally-of"})
plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
chapter = api.post(f"{W}/documents/{plan}/chapters", json={"title": "One"}).json()["chapter_id"]
api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": chapter, "title": "A scene", "pov": target})
lang = api.post(f"{W}/languages", data={"name": "Testlang", "script": "vellum"}).json()["id"]
word = api.post(f"{W}/languages/{lang}/words", json={"spelling": "zub"}).json()["word"]["id"]
spare_world = api.post("/api/worlds", json={"name": "Spare world"}).json()["id"]
PANE = ".pane.is-active"
ROWS = "dialog.tr-dialog tbody tr"


def links():
    return [l["target_card_id"] for l in api.get(f"{W}/cards/{holder}").json()["card"]["links"]]


def pov():
    return api.get(f"{W}/documents/{plan}").json()["data"]["chapters"][0]["scenes"][0]["pov"]


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1400, "height": 900}).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        toast = page.locator(".toast").last

        def pane_menu(item):
            page.locator(f"{PANE} button[aria-label='More actions']").click()
            page.locator("[role=menu] [role=menuitem]", has_text=item).click()

        def delete_card():
            page.evaluate(f"worldbuilder.workspace.open('card', '{target}', {{focus: true}})")
            page.wait_for_function(f"document.querySelector('{PANE} .card-title-text')?.textContent === 'Deleted one'")
            pane_menu("Delete card")
            dialog = page.locator("dialog.dialog")
            text = dialog.inner_text()
            dialog.locator("button", has_text="Delete card").click()
            page.wait_for_function(f"!worldbuilder.store.getDoc('card', '{target}')")
            page.wait_for_selector(".toast:has-text('Moved “Deleted one” to the trash')")
            return text

        # --- a card: deleted to the trash, Undo by Alt+Z ---
        text = delete_card()
        check("Delete card says it goes to the trash for 60 days, with its links", "goes to the trash, where you can restore it for 60 days, with those links" in text, text)
        check("...a toast with Undo, saying Alt+Z undoes it",
              toast.get_by_role("button", name="Undo").count() == 1 and "Alt+Z undoes it." in toast.inner_text(), toast.inner_text())
        check("...the card, its link on another card and the scene's point of view are gone",
              api.get(f"{W}/cards/{target}").status_code == 404 and links() == [] and pov() == "")
        page.keyboard.press("Alt+z")
        page.wait_for_function(f"document.querySelector('{PANE} .card-title-text')?.textContent === 'Deleted one'", timeout=10000)
        check("Alt+Z: the card is back and reopened", api.get(f"{W}/cards/{target}").status_code == 200)
        check("...with its link and the scene's point of view put back", links() == [target] and pov() == target, f"{links()} {pov()}")
        check("...said", "Restored “Deleted one”" in page.evaluate("document.getElementById('announcer').textContent"))

        # --- the toast's Undo button ---
        delete_card()
        toast.get_by_role("button", name="Undo").click()
        page.wait_for_function(f"document.querySelector('{PANE} .card-title-text')?.textContent === 'Deleted one'", timeout=10000)
        check("the toast's Undo restores it too", api.get(f"{W}/cards/{target}").status_code == 200 and links() == [target])

        # --- the Trash view ---
        delete_card()
        page.click("#world-menu")
        page.get_by_role("menuitem", name="Trash…").click()
        page.wait_for_selector("dialog.tr-dialog tbody tr")
        trash = page.locator("dialog.tr-dialog")
        row = trash.locator("tbody tr", has_text="Deleted one")
        check("Trash… lists it: kind, title, when, when it's removed for good",
              row.count() == 1 and "Card" in row.inner_text() and "2026" in row.inner_text() and "removed for good 60 days" in trash.inner_text(), trash.inner_text()[:300])
        check("...the tag manager's changes are said not to come here", "tag manager don't come here" in trash.inner_text())
        check("...names and contrast", not page.evaluate(UNNAMED, "dialog.tr-dialog") and not page.evaluate(CONTRAST, "dialog.tr-dialog"),
              f"{page.evaluate(UNNAMED, 'dialog.tr-dialog')} {page.evaluate(CONTRAST, 'dialog.tr-dialog')}")
        check("...focus on the first Restore", page.evaluate("document.activeElement.getAttribute('aria-label')") == "Restore Deleted one")
        row.get_by_role("button", name="Restore Deleted one").click()
        page.wait_for_function(f"document.querySelector('{PANE} .card-title-text')?.textContent === 'Deleted one'", timeout=10000)
        check("Restore from the Trash view: back, reopened, its link back", links() == [target] and page.locator("dialog.tr-dialog[open]").count() == 0)

        # --- a document and a word ---
        page.evaluate(f"worldbuilder.workspace.open('plan', '{plan}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .pl-board")
        pane_menu("Delete story plan")
        dialog = page.locator("dialog.dialog")
        check("Delete story plan says it goes to the trash", "goes to the trash" in dialog.inner_text())
        dialog.locator("button", has_text="Delete story plan").click()
        page.wait_for_selector(".toast:has-text('Moved “A plan” to the trash')")
        page.keyboard.press("Alt+z")
        page.wait_for_selector(f"{PANE} .pl-board", timeout=10000)
        check("a plan: Undo brings it back with its scenes, and opens it", api.get(f"{W}/documents/{plan}").json()["data"]["chapters"][0]["scenes"][0]["title"] == "A scene")

        page.evaluate(f"worldbuilder.workspace.open('language', '{lang}', {{focus: true, state: {{word: '{word}'}}}})")
        page.wait_for_selector(f"{PANE} .lx-spelling-text")
        page.locator(f"{PANE} .lx-danger > button", has_text="Delete word").click()
        confirm_text = page.locator(f"{PANE} .lx-confirm-text").inner_text()
        page.locator(f"{PANE} .lx-confirm .button.danger").click()
        page.wait_for_selector(".toast:has-text('Moved “zub” to the trash')")
        check("a word: the confirmation says the trash, and it goes", "goes to the trash" in confirm_text
              and api.get(f"{W}/languages/{lang}/words/{word}").status_code == 404)
        page.keyboard.press("Alt+z")
        page.wait_for_function(f"document.querySelector('{PANE} .lx-spelling-text')?.textContent === 'zub'", timeout=10000)
        check("...Undo brings it back, shown in its language", api.get(f"{W}/languages/{lang}/words/{word}").status_code == 200)

        # --- a move to a folder ---
        folder = api.post(f"{W}/folders", json={"name": "Shelf"}).json()["id"]
        page.evaluate("worldbuilder.store.refreshWorld()")
        page.evaluate(f"worldbuilder.workspace.open('card', '{holder}', {{focus: true}})")
        page.wait_for_function(f"document.querySelector('{PANE} .card-title-text')?.textContent === 'Placeholder one'")
        pane_menu("Move to folder")
        page.locator("[role=menu] [role=menuitemradio]", has_text="Shelf").click()
        page.wait_for_selector(".toast:has-text('Moved to Shelf.')")
        page.wait_for_function(f"worldbuilder.store.getDoc('card', '{holder}').folder_id === '{folder}'")
        page.wait_for_timeout(700)
        check("a move to a folder offers Undo", api.get(f"{W}/cards/{holder}").json()["card"]["folder_id"] == folder)
        page.keyboard.press("Alt+z")
        page.wait_for_function(f"worldbuilder.store.getDoc('card', '{holder}').folder_id === ''", timeout=10000)
        page.wait_for_timeout(1200)
        check("...Alt+Z moves it back out", api.get(f"{W}/cards/{holder}").json()["card"]["folder_id"] == "")

        # --- deleting for good, emptying, and a deleted world ---
        api.delete(f"{W}/cards/{target}")
        api.delete(f"/api/worlds/{spare_world}")
        page.click("#world-menu")
        page.get_by_role("menuitem", name="Trash…").click()
        page.wait_for_selector("dialog.tr-dialog tbody tr")
        trash = page.locator("dialog.tr-dialog")
        check("a deleted world is listed under Deleted worlds", "Spare world" in trash.inner_text())
        trash.locator("tbody tr", has_text="Spare world").get_by_role("button", name="Restore Spare world").click()
        # The rows only: the dialog's live region goes on saying what was restored.
        page.wait_for_function(f"![...document.querySelectorAll('{ROWS}')].some((r) => r.textContent.includes('Spare world'))", timeout=10000)
        check("...and restored", spare_world in [w["id"] for w in api.get("/api/worlds").json()])
        trash.locator("tbody tr", has_text="Deleted one").get_by_role("button", name="Delete Deleted one for good").click()
        sure = page.locator("dialog.dialog").last
        page.wait_for_function("document.activeElement.textContent === 'Cancel'")
        check("Delete for good asks first, Cancel focused", "It can't be restored after this." in sure.inner_text())
        sure.locator("button", has_text="Delete for good").click()
        page.wait_for_function(f"![...document.querySelectorAll('{ROWS}')].some((r) => r.textContent.includes('Deleted one'))", timeout=10000)
        check("...gone from the trash for good", not [i for i in api.get(f"{W}/trash").json()["items"] if i["title"] == "Deleted one"])
        page.keyboard.press("Escape")

        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{spare_world}")
    for w in api.get(f"{W}/trash").json()["worlds"]:
        if w["title"] in ("Spare world", "Regression fixture"):
            api.delete(f"/api/trash/worlds/{w['entry']}")
    fixture_world.delete(api, world)
    for w in api.get("/api/worlds").json()[:1]:
        for item in api.get(f"/api/worlds/{w['id']}/trash").json()["worlds"]:
            if item["title"] in ("Spare world", "Regression fixture"):
                api.delete(f"/api/trash/worlds/{item['entry']}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
