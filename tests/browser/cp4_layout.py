"""§25 P4 in Edge: layout and finding on a canvas.

The View menu: snap to grid and to items (saved with the canvas; a drag lands on
the grid, or lines up with another item, a guide shown), the minimap (saved;
drawn; a click on it moves the view), zoom to selection (Shift+2 and the menu);
the Edit menu's Layout (align, distribute, arrange; locked items stay; a frame
takes what's in it; one step of Undo each); find on this canvas (Ctrl+F: cards,
notes, frames and connectors; Enter, Shift+Enter, the count said; Escape focusing
the match); names and contrast in all six styles. Against the scratch server on
8765 (never the real data), in a fixture world it makes and deletes. Placeholder
strings only.

Usage: cp4_layout.py [folder for screenshots]"""
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
BASE = "http://127.0.0.1:8765"
STYLES = ["classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"]
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []
PANE = ".pane.is-active"
VIEW = f"{PANE} .cv-view"


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


card = lambda title: api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": title}).json()["id"]  # noqa: E731
alpha, beta, gamma, delta = card("Alpha placeholder"), card("Beta placeholder"), card("Gamma placeholder"), card("Delta placeholder")
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board one"}).json()["id"]
URL = f"{W}/documents/{canvas}"
api.post(f"{URL}/items", json={"cards": [{"card_id": alpha, "x": 0, "y": 0}, {"card_id": beta, "x": 230, "y": 37},
                                         {"card_id": gamma, "x": 560, "y": 90}, {"card_id": delta, "x": 0, "y": 400}]})
note_id = api.post(f"{URL}/notes", json={"notes": [{"text": "placeholder findable words", "x": 400, "y": 400}]}).json()["item_ids"][0]
api.patch(URL, json={"data": {"view": {"x": 120, "y": 160, "k": 1}, "show_relations": False}})


def items():
    return api.get(URL).json()["data"]["items"]


def data():
    return api.get(URL).json()["data"]


def by_card(card_id):
    return next((i for i in items() if i.get("card_id") == card_id), None)


def item(item_id):
    return next((i for i in items() if i["id"] == item_id), None)


def wait_until(test, limit=5):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.05)
    return False


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("response", lambda r: errors.append(f"{r.status} {r.request.method} {r.url[-60:]}") if r.status >= 400 else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_canvas():
            page.evaluate(f"worldbuilder.workspace.open('canvas', '{canvas}', {{focus: true}})")
            page.wait_for_selector(f"{VIEW} .cv-tile")

        def said(text, limit=3000):
            try:
                page.wait_for_function("t => document.getElementById('announcer').textContent.includes(t)", arg=text, timeout=limit)
                return True
            except Exception:
                return False

        def tile(card_id):
            return page.locator(f"{VIEW} .cv-tile[data-card='{card_id}']")

        def drag(start, end, hold=None):
            page.mouse.move(*start)
            page.mouse.down()
            page.mouse.move((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, steps=4)
            page.mouse.move(*end, steps=4)
            if hold:
                hold()
            page.mouse.up()

        def view_menu(label):
            page.locator(f"{VIEW} .rel-toolbar button", has_text="View").click()
            page.locator(".menu[role=menu] .menu-item", has_text=label).click()

        def edit_menu(label):
            page.locator(f"{VIEW} .cv-edit-tools button", has_text="Edit").click()
            page.locator(".menu[role=menu] .menu-item", has_text=label).click()

        open_canvas()

        # --- snap to grid ---
        view_menu("Snap to grid")
        check("Snap to grid: saved with the canvas, said", wait_until(lambda: data().get("snap_grid") is True) and said("Snapping to the grid"))
        box = tile(alpha).bounding_box()
        drag((box["x"] + 20, box["y"] + 15), (box["x"] + 20 + 37, box["y"] + 15 + 13))
        check("a drag lands on the grid", wait_until(lambda: (by_card(alpha)["x"], by_card(alpha)["y"]) == (48, 24)) and said("Moved Alpha"), by_card(alpha))
        page.keyboard.press("Control+z")
        check("...undone", wait_until(lambda: by_card(alpha)["x"] == 0), page.evaluate("[document.activeElement?.className, document.getElementById('announcer').textContent, [...document.querySelectorAll('.toast')].map(t => t.textContent)]"))
        view_menu("Snap to grid")
        check("...off again (and not written when off)", wait_until(lambda: "snap_grid" not in data()))

        # --- snap to items ---
        view_menu("Snap to items")
        page.locator(f"{VIEW} .rel-toolbar button", has_text="View").click()
        check("...the View menu shows it on", page.locator(".menu[role=menu] .menu-item[role=menuitemcheckbox]", has_text="Snap to items").get_attribute("aria-checked") == "true")
        page.keyboard.press("Escape")
        box = tile(beta).bounding_box()
        guides = []
        drag((box["x"] + 20, box["y"] + 15), (box["x"] + 20 + 50, box["y"] + 15 - 33),
             hold=lambda: guides.append(page.locator(f"{VIEW} .cv-guide").count()))
        check("a drag near another item's top lines up with it, a guide shown while dragging", wait_until(lambda: by_card(beta)["y"] == 0) and guides[0] >= 1, (by_card(beta), guides))
        check("...the guide gone afterwards", page.locator(f"{VIEW} .cv-guide").count() == 0)
        view_menu("Snap to items")

        # --- the minimap ---
        view_menu("Show minimap")
        minimap = page.locator(f"{VIEW} .cv-minimap")
        check("Show minimap: shown, saved, hidden from screen readers", wait_until(lambda: data().get("show_minimap") is True) and minimap.is_visible()
              and minimap.get_attribute("aria-hidden") == "true")
        check("...an item drawn for each item, and the view", page.locator(f"{VIEW} .cv-minimap-item").count() == 5 and page.locator(f"{VIEW} .cv-minimap-view").count() == 1)
        before = page.evaluate(f"document.querySelector('{VIEW} .rel-stage').style.transform")
        mb = minimap.bounding_box()
        page.mouse.click(mb["x"] + mb["width"] - 10, mb["y"] + mb["height"] - 10)
        check("...a click on it moves the view", page.evaluate(f"document.querySelector('{VIEW} .rel-stage').style.transform") != before)
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        check("...still shown after a reload", page.locator(f"{VIEW} .cv-minimap").is_visible())

        # --- zoom to selection ---
        tile(gamma).click()
        page.keyboard.press("Shift+2")
        check("Shift+2 zooms to the selection, said", said("Zoomed to Gamma placeholder at 200%"))
        page.keyboard.press("0")
        tile(gamma).click()
        tile(delta).click(modifiers=["Shift"])
        view_menu("Zoom to selection")
        check("...and from the View menu, around both", said("Zoomed to 2 cards"))
        page.keyboard.press("0")

        # --- layout ---
        tile(alpha).click()
        tile(beta).click(modifiers=["Shift"])
        tile(gamma).click(modifiers=["Shift"])
        page.locator(f"{VIEW} .cv-edit-tools button", has_text="Edit").click()
        labels = page.locator(".menu[role=menu] .menu-label").all_inner_texts()
        check("the Edit menu's Layout", all(x in labels for x in ("Align left edges", "Align centres", "Align right edges", "Align tops", "Align middles",
                                                                  "Align bottoms", "Distribute horizontally", "Distribute vertically", "Arrange in a row",
                                                                  "Arrange in a column", "Arrange in a grid")), labels)
        menu_faults = page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
        page.locator(".menu[role=menu] .menu-item", has_text="Align tops").click()
        check("Align tops lines them up, said", wait_until(lambda: by_card(alpha)["y"] == by_card(beta)["y"] == by_card(gamma)["y"] == 0) and said("Align tops"))
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z puts them back", wait_until(lambda: by_card(gamma)["y"] == 90))
        tile(alpha).click()
        tile(beta).click(modifiers=["Shift"])
        tile(gamma).click(modifiers=["Shift"])
        widths = [tile(c).bounding_box()["width"] for c in (alpha, beta, gamma)]  # measured before the redraw
        edit_menu("Distribute horizontally")
        xs = lambda: [by_card(c)["x"] for c in (alpha, beta, gamma)]  # noqa: E731
        check("Distribute horizontally: even gaps", wait_until(lambda: abs((xs()[1] - xs()[0] - widths[0]) - (xs()[2] - xs()[1] - widths[1])) <= 3), (xs(), widths))
        api.post(f"{URL}/items/lock", json={"ids": [by_card(gamma)["id"]], "locked": True})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        tile(alpha).click()
        tile(beta).click(modifiers=["Shift"])
        tile(gamma).click(modifiers=["Shift"])
        gx = by_card(gamma)["x"]
        edit_menu("Arrange in a column")
        check("Arrange in a column: one under another; a locked one stays, said", wait_until(lambda: by_card(beta)["x"] == by_card(alpha)["x"] and by_card(beta)["y"] > by_card(alpha)["y"])
              and by_card(gamma)["x"] == gx and said("1 locked item stayed"))
        api.post(f"{URL}/items/lock", json={"ids": [by_card(gamma)["id"]], "locked": False})
        # A frame takes what's in it along.
        frame = api.post(f"{URL}/items/insert", json={"items": [{"type": "frame", "title": "Placeholder frame", "x": -40, "y": 360, "w": 300, "h": 200, "index": 0}]}).json()["item_ids"][0]
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.locator(f"{VIEW} .cv-tile[data-id='{frame}']").click(position={"x": 20, "y": 10})
        page.locator(f"{VIEW} .cv-tile[data-id='{note_id}']").click(modifiers=["Shift"])
        d0 = by_card(delta)
        edit_menu("Align tops")
        check("aligning a frame moves what's in it with it", wait_until(lambda: item(frame)["y"] == 360 and item(note_id)["y"] == 360) or
              wait_until(lambda: by_card(delta)["y"] != d0["y"] and item(frame)["y"] - by_card(delta)["y"] == 360 - d0["y"]), (item(frame), by_card(delta), item(note_id)))

        # --- find on this canvas ---
        api.post(f"{URL}/items/insert", json={"items": [{"type": "connector", "from_id": by_card(alpha)["id"], "to_id": by_card(beta)["id"], "label": "placeholder findable label"}]})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.locator(f"{VIEW} .rel-zoom button[aria-label='Fit to view']").click()
        tile(alpha).click(position={"x": 8, "y": 8})
        page.keyboard.press("Control+f")
        find = page.locator(f"{VIEW} .cv-find-input")
        check("Ctrl+F opens Find, named, focused", find.is_visible() and find.get_attribute("aria-label") == "Find on this canvas" and page.evaluate("document.activeElement?.classList.contains('cv-find-input')"))
        page.keyboard.type("findable")
        check("...matches a note and a connector's label, in reading order, said", said("1 of 2") and page.locator(f"{VIEW} .is-found").count() == 2)
        page.keyboard.press("Enter")
        check("...Enter goes to the next", said("2 of 2"))
        page.keyboard.press("Shift+Enter")
        check("...Shift+Enter back", said("1 of 2"))
        find.fill("Placeholder frame")
        check("...frames by their title", said("1 of 1: frame “Placeholder frame”"))
        find.fill("gamma")
        check("...cards by their title", said("1 of 1: Gamma placeholder"))
        find.fill("nothing like this")
        check("...no matches said", page.locator(f"{VIEW} .cv-find-status").inner_text() == "No matches.")
        find.fill("gamma")
        find_faults = page.evaluate(UNNAMED, f"{VIEW} .cv-find") + page.evaluate(CONTRAST, f"{VIEW} .cv-find")
        page.keyboard.press("Escape")
        check("Escape closes Find and focuses the match", page.locator(f"{VIEW} .cv-find").count() == 0 and page.evaluate("document.activeElement?.dataset.card") == gamma
              and page.locator(f"{VIEW} .is-found").count() == 0)

        # --- six styles ---
        faults = [f"menu: {f}" for f in menu_faults] + [f"find: {f}" for f in find_faults]
        for style in STYLES:
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_canvas()
            page.locator(f"{VIEW} .rel-zoom button[aria-label='Fit to view']").click()
            tile(alpha).click(position={"x": 8, "y": 8})
            page.keyboard.press("Control+f")
            page.keyboard.type("placeholder")
            page.wait_for_timeout(100)
            found = page.evaluate(UNNAMED, VIEW) + page.evaluate(CONTRAST, f"{VIEW} .cv-find") + page.evaluate(CONTRAST, f"{VIEW} .rel-toolbar")
            page.locator(f"{VIEW} .rel-toolbar button", has_text="View").click()
            found += page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
            page.keyboard.press("Escape")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"cp4_{style}.png"))
            faults += [f"{style}: {f}" for f in found]
        check("all six styles: names and contrast on Find, the toolbar and the View menu", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
