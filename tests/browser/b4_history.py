"""B4 in Edge: version history. Kept as a card is edited; the dialog's list,
comparison, preview (with card-name and dictionary marks), keyboard, copying
text out; restoring with unsaved typing in the editor (flushed and kept first,
the editor updating in place) and undoing that; a plan's, a word's and the
world's history. Against the scratch server on 8765 (a copy of the data; never
the real one), in the frozen fixture world. Everything it makes is removed at
the end. Placeholder strings only.

Usage: b4_history.py"""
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


ORIGINAL = "Placeholder one met zub. " + "placeholder " * 40
lang = api.post(f"{W}/languages", data={"name": "Testlang", "script": "vellum"}).json()["id"]
api.patch(f"{W}/documents/{lang}", json={"data": {"detect": True}})
word = api.post(f"{W}/languages/{lang}/words", json={"spelling": "zub"}).json()["word"]["id"]
card = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Versioned",
                                    "body": [fixture_world.text_row("One", ORIGINAL)]}).json()["id"]
plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
chapter = api.post(f"{W}/documents/{plan}/chapters", json={"title": "One"}).json()["chapter_id"]
for title in ("Scene A", "Scene B"):
    api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": chapter, "title": title})
PANE = ".pane.is-active"
DIALOG = "dialog.hs-dialog"


def body():
    return fixture_world.texts(api.get(f"{W}/cards/{card}").json()["card"])[0][1]


def history(kind, item_id):
    return api.get(f"{W}/history/{kind}/{item_id}").json()["versions"]


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_card():
            page.evaluate(f"worldbuilder.workspace.open('card', '{card}', {{focus: true}})")
            page.wait_for_function(f"document.querySelector('{PANE} .card-title-text')?.textContent === 'Versioned'")

        def pane_menu(item):
            page.locator(f"{PANE} button[aria-label='More actions']").click()
            page.locator("[role=menu] [role=menuitem]", has_text=item).click()

        def wait_body(test, what):
            for _ in range(100):
                if test(body()):
                    return True
                page.wait_for_timeout(100)
            print("   (waited for", what, ")")
            return False

        # --- versions kept while editing ---
        open_card()
        section = page.locator(f"{PANE} .section-body").first
        section.click()
        page.keyboard.press("Control+End")
        page.keyboard.type(" added")
        wait_body(lambda b: b.endswith(" added"), "the typing to save")
        check("the first save since the server started keeps the version it replaced", len(history("card", card)) == 1)
        section.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("Short now.")
        wait_body(lambda b: b == "Short now.", "the shorter text to save")
        check("...a save removing most of the text keeps one at once", len(history("card", card)) == 2)

        # --- the dialog ---
        pane_menu("Version history")
        page.wait_for_selector(f"{DIALOG} [role=option][aria-selected=true]")
        dialog = page.locator(DIALOG)
        options = dialog.locator("[role=option]")
        check("Version history… opens the list: now and the 2 versions", options.count() == 3, dialog.inner_text()[:200])
        check("...each with a one-line summary", "1 section changed" in options.nth(0).inner_text() and "oldest version kept" in options.nth(2).inner_text().lower(),
              " | ".join(options.nth(i).inner_text() for i in range(3)))
        check("...the newest version chosen and focused", page.evaluate("document.activeElement.getAttribute('aria-selected')") == "true"
              and page.evaluate("document.activeElement.textContent").find("Now") != 0)
        check("...its changes from now: removed words struck, added ones underlined",
              dialog.locator(".hs-text del").count() >= 1 and dialog.locator(".hs-text ins", has_text="Short now.").count() == 1)
        check("...names and contrast", not page.evaluate(UNNAMED, DIALOG) and not page.evaluate(CONTRAST, DIALOG),
              f"{page.evaluate(UNNAMED, DIALOG)} {page.evaluate(CONTRAST, DIALOG)}")
        page.keyboard.press("ArrowDown")
        page.wait_for_function(f"document.querySelector('{DIALOG} .hs-heading').textContent.includes('revision 1')")
        check("↓ chooses the older version", options.nth(2).get_attribute("aria-selected") == "true"
              and page.evaluate("document.activeElement === document.querySelectorAll('dialog.hs-dialog [role=option]')[2]"))
        page.keyboard.press("Home")
        page.wait_for_function(f"document.querySelector('{DIALOG} .hs-heading').textContent === 'Now'")
        check("Home: now, shown as a preview (nothing to compare)", dialog.get_by_role("tab", name="Changes from now").is_disabled())
        page.keyboard.press("End")
        page.wait_for_function(f"document.querySelector('{DIALOG} .hs-heading').textContent.includes('revision 1')")
        dialog.get_by_role("tab", name="Changes from now").focus()
        page.keyboard.press("ArrowRight")
        page.wait_for_function(f"document.querySelector('{DIALOG} [role=tab][aria-selected=true]').textContent === 'Preview'")
        check("→ on the tabs switches to the preview", page.evaluate("document.activeElement.textContent") == "Preview")
        page.wait_for_function(f"""[...(CSS.highlights.get('mention') || [])].some((r) => r.startContainer.parentElement?.closest('{DIALOG}'))
            && [...(CSS.highlights.get('lexicon') || [])].some((r) => r.startContainer.parentElement?.closest('{DIALOG}'))""", timeout=10000)
        check("...the preview keeps the card-name and dictionary marks", True)
        check("...and its text is the old one, read-only", dialog.locator(".hs-text").first.inner_text().startswith("Placeholder one met zub.")
              and dialog.locator("[contenteditable]").count() == 0)
        dialog.locator("button[aria-label='Copy One']").click()
        page.wait_for_timeout(300)
        check("Copy puts the old text on the clipboard", page.evaluate("navigator.clipboard.readText()") == ORIGINAL.strip()
              or page.evaluate("navigator.clipboard.readText()") == ORIGINAL, page.evaluate("navigator.clipboard.readText()")[:60])
        page.keyboard.press("Escape")

        # --- restoring, with unsaved typing in the editor ---
        section.click()
        page.keyboard.press("Control+End")
        page.keyboard.type(" unsaved-marker")
        pane_menu("Version history")  # straight away: the typing isn't saved yet
        page.wait_for_selector(f"{DIALOG} [role=option][aria-selected=true]")
        dialog.locator("[role=option]").last.click()
        page.wait_for_function(f"document.querySelector('{DIALOG} .hs-heading').textContent.includes('revision 1')")
        dialog.get_by_role("button", name="Restore this version…").click()
        sure = page.locator("dialog.dialog").last
        check("Restore asks first, saying what's there now is kept", "kept as a version first" in sure.inner_text())
        sure.get_by_role("button", name="Restore").click()
        page.wait_for_function(f"document.querySelector('{PANE} .section-body')?.textContent.startsWith('Placeholder one met zub.')", timeout=10000)
        check("Restored: the open editor shows the old text in place", body() == ORIGINAL or body() == ORIGINAL.strip(), body()[:60])
        newest = api.get(f"{W}/history/card/{card}/{history('card', card)[0]['name']}").json()["version"]
        check("...the unsaved typing was saved first and kept as a version", fixture_world.texts(newest)[0][1].endswith("unsaved-marker"),
              fixture_world.texts(newest)[0][1][-40:])
        # In the dialog's own live region: outside a modal dialog the page is inert.
        page.wait_for_function(f"document.querySelector('{DIALOG} [role=status]')?.textContent.includes('Restored the version')", timeout=5000)
        check("...and it's announced (in the dialog's live region)", True)
        page.wait_for_selector(f"{DIALOG} [role=option][aria-selected=true]")
        dialog.get_by_role("button", name="Restore this version…").click()  # the newest: what was there just before
        page.locator("dialog.dialog").last.get_by_role("button", name="Restore").click()
        page.wait_for_function(f"document.querySelector('{PANE} .section-body')?.textContent.endsWith('unsaved-marker')", timeout=10000)
        check("Restoring the newest version undoes the restore", body().endswith("unsaved-marker"))
        page.keyboard.press("Escape")

        # --- a plan ---
        scenes = api.get(f"{W}/documents/{plan}").json()["data"]["chapters"][0]["scenes"]
        api.delete(f"{W}/documents/{plan}/scenes/{scenes[1]['id']}")
        page.evaluate(f"worldbuilder.workspace.open('plan', '{plan}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .pl-card")
        check("a plan with a scene removed shows one scene", page.locator(f"{PANE} .pl-card").count() == 1)
        pane_menu("Version history")
        page.wait_for_selector(f"{DIALOG} [role=option][aria-selected=true]")
        check("...its history says a scene was removed since", "1 scene removed" in dialog.locator("[role=option]").first.inner_text(),
              dialog.locator("[role=option]").first.inner_text())
        dialog.get_by_role("button", name="Restore this version…").click()
        page.locator("dialog.dialog").last.get_by_role("button", name="Restore").click()
        page.wait_for_function(f"document.querySelectorAll('{PANE} .pl-card').length === 2", timeout=10000)
        check("...restoring brings the scene back on the open board", len(api.get(f"{W}/documents/{plan}").json()["data"]["chapters"][0]["scenes"]) == 2)
        page.keyboard.press("Escape")

        # --- a word, and the world's settings ---
        api.patch(f"{W}/languages/{lang}/words/{word}", json={"pronunciation": "zz"})
        page.evaluate(f"worldbuilder.workspace.open('language', '{lang}', {{focus: true, state: {{word: '{word}'}}}})")
        page.wait_for_selector(f"{PANE} .lx-spelling-text")
        page.locator(f"{PANE} button", has_text="Version history…").click()
        page.wait_for_selector(f"{DIALOG} [role=option]")
        check("a word's Version history… lists its versions", "Version history: zub" in dialog.inner_text() and dialog.locator("[role=option]").count() >= 2)
        page.keyboard.press("Escape")
        api.patch(W, json={"name": "Regression fixture"})  # a world save; first since start keeps none unless changed
        page.click("#world-menu")
        page.get_by_role("menuitem", name="World settings…").click()
        page.locator("dialog button", has_text="Version history…").click()
        page.wait_for_selector(f"{DIALOG} [role=option]")
        check("World settings → Version history… opens the world's", "(settings)" in dialog.inner_text())
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")

        page.click("#world-menu")
        page.get_by_role("menuitem", name="Data and backups…").click()
        page.wait_for_selector("dialog.bk-dialog")
        check("the Data dialog says nothing about history when every capture worked", page.locator(".bk-history-warning").count() == 0)
        page.keyboard.press("Escape")
        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    for w in api.get("/api/trash/worlds").json()["worlds"]:
        if w["title"] == "Regression fixture":
            api.delete(f"/api/trash/worlds/{w['entry']}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
