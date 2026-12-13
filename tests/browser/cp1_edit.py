"""§25 P1 in Edge: editing a canvas. Undo and Redo (keys, buttons, the removal
toast) for moving by drag and by keys, adding, removing, a note's adding and its
text; moving keeping the drawing order; copy, paste and duplicate, on the same
canvas (a card already there skipped and said), on another canvas and in another
window; lock (not moved, nudged, taken off or edited; said; the lock shown and
named); bring forward and send backward past what an item overlaps, to the front
and to the back; the Edit menu and the right-click menu; names and contrast in
all six styles. Against the scratch server on 8765 (never the real data), in a
fixture world it makes and deletes. Placeholder strings only.

Usage: cp1_edit.py [folder for screenshots]"""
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
NOTES = f"{VIEW} .cv-tile.cv-note"


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


card = lambda title: api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": title}).json()["id"]  # noqa: E731
alpha, beta, gamma = card("Alpha placeholder"), card("Beta placeholder"), card("Gamma placeholder")
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board one"}).json()["id"]
other = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board two"}).json()["id"]
URL = f"{W}/documents/{canvas}"
URL2 = f"{W}/documents/{other}"
# Alpha and Beta overlap; Gamma is far off.
api.post(f"{URL}/items", json={"cards": [{"card_id": alpha, "x": 0, "y": 0}, {"card_id": beta, "x": 60, "y": 20}, {"card_id": gamma, "x": 600, "y": 0}]})
api.patch(URL, json={"data": {"view": {"x": 200, "y": 200, "k": 1}, "show_relations": False}})
api.patch(URL2, json={"data": {"view": {"x": 200, "y": 200, "k": 1}, "show_relations": False}})


def items(url=URL):
    return api.get(url).json()["data"]["items"]


def by_card(card_id, url=URL):
    return next((i for i in items(url) if i.get("card_id") == card_id), None)


def order(url=URL):
    return [i["id"] for i in items(url)]


def notes(url=URL):
    return [i for i in items(url) if not i.get("card_id")]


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
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_canvas(doc=canvas, pg=page):
            pg.evaluate(f"worldbuilder.workspace.open('canvas', '{doc}', {{focus: true}})")
            pg.wait_for_selector(f"{VIEW} .cv-tile")

        def said(text, limit=3000, pg=page):
            pg.wait_for_function("t => document.getElementById('announcer').textContent.includes(t)", arg=text, timeout=limit)
            return True

        def tile(card_id):
            return page.locator(f"{VIEW} .cv-tile[data-card='{card_id}']")

        # Commands act on the selection, else the focused item (as Delete always has):
        # a click makes the tile both.
        def press_on(card_id, key):
            tile(card_id).click(position={"x": 8, "y": 8})  # the top-left corner: Beta overlaps Alpha's middle
            page.keyboard.press(key)

        undo_button = page.locator(f"{VIEW} .cv-edit-tools button", has_text="Undo")
        redo_button = page.locator(f"{VIEW} .cv-edit-tools button", has_text="Redo")
        open_canvas()

        check("Undo and Redo start disabled, with their keys named", undo_button.is_disabled() and redo_button.is_disabled()
              and undo_button.get_attribute("aria-keyshortcuts") == "Control+Z")
        start = order()
        tile(alpha).focus()
        page.keyboard.press("ArrowRight")
        check("arrows still step between items (not taken by Undo's code)", page.evaluate("document.activeElement?.dataset.card") == beta)

        # --- a drag: moved, the drawing order kept, undone and redone ---
        box = tile(alpha).bounding_box()
        page.mouse.move(box["x"] + 30, box["y"] + 15)
        page.mouse.down()
        page.mouse.move(box["x"] + 130, box["y"] + 115, steps=6)
        page.mouse.up()
        check("dragging Alpha moves it by the drag", wait_until(lambda: (by_card(alpha)["x"], by_card(alpha)["y"]) == (100, 100)), by_card(alpha))
        check("...and keeps the drawing order (no longer brought to the front)", order() == start, order())
        check("...Undo is enabled and says what it undoes", wait_until(lambda: not undo_button.is_disabled()) and "moving Alpha placeholder" in (undo_button.get_attribute("title") or ""))
        press_on(gamma, "Control+z")
        check("Ctrl+Z puts it back", wait_until(lambda: (by_card(alpha)["x"], by_card(alpha)["y"]) == (0, 0)) and said("Undone: moving Alpha placeholder."))
        page.keyboard.press("Control+y")
        check("Ctrl+Y moves it again", wait_until(lambda: by_card(alpha)["x"] == 100) and said("Redone: moving Alpha placeholder."))
        undo_button.click()
        check("the Undo button undoes too", wait_until(lambda: by_card(alpha)["x"] == 0))
        check("...and Redo is then enabled", wait_until(lambda: not redo_button.is_disabled()))

        # --- nudges: one step for the run ---
        press_on(gamma, "Shift+ArrowRight")
        page.keyboard.press("Shift+ArrowRight")
        page.keyboard.press("Shift+ArrowRight")
        check("three Shift+Right nudges save as one move", wait_until(lambda: by_card(gamma)["x"] == 630))
        check("...and a new step clears Redo", wait_until(lambda: redo_button.is_disabled()))
        page.keyboard.press("Control+z")
        check("one Ctrl+Z undoes the whole run", wait_until(lambda: by_card(gamma)["x"] == 600))
        page.keyboard.press("Control+Shift+z")
        check("Ctrl+Shift+Z redoes", wait_until(lambda: by_card(gamma)["x"] == 630))

        # --- removing, with its toast, and the same step on the history ---
        gamma_item = by_card(gamma)
        gamma_index = order().index(gamma_item["id"])
        press_on(gamma, "Delete")
        check("Delete takes Gamma off", wait_until(lambda: by_card(gamma) is None))
        page.wait_for_selector(".toast:has-text('off the canvas')")
        page.locator(f"{VIEW} .cv-tile").first.focus()
        page.keyboard.press("Control+z")
        check("Ctrl+Z puts it back with its id, place and position in the drawing order",
              wait_until(lambda: by_card(gamma) == gamma_item and order().index(gamma_item["id"]) == gamma_index), (by_card(gamma), order()))
        page.keyboard.press("Control+y")
        check("Ctrl+Y takes it off again", wait_until(lambda: by_card(gamma) is None))
        page.keyboard.press("Control+z")
        wait_until(lambda: by_card(gamma) is not None)
        tile(gamma).wait_for()
        page.evaluate("document.querySelectorAll('.toast').forEach((t) => t.remove())")  # only the new one's Undo
        press_on(gamma, "Delete")
        toast = page.locator(".toast", has_text="off the canvas").last
        toast.get_by_role("button", name="Undo").click()
        check("the toast's Undo is the same step", wait_until(lambda: by_card(gamma) is not None) and wait_until(lambda: not redo_button.is_disabled()))

        # --- adding a card from the picker ---
        extra = card("Delta placeholder")
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.locator(f"{VIEW} button", has_text="Add cards…").click()
        page.locator("dialog.cv-picker input[type=search]").fill("Delta")
        page.keyboard.press("Enter")
        page.locator("dialog.cv-picker button[type=submit]").click()
        check("a card added by the picker", wait_until(lambda: by_card(extra) is not None))
        page.keyboard.press("Control+z")
        check("...is taken off by Ctrl+Z", wait_until(lambda: by_card(extra) is None) and said("Undone: adding Delta placeholder."))

        # --- a note: its adding and its text are steps ---
        press_on(alpha, "n")
        page.wait_for_selector(f"{VIEW} .cv-note-field")
        page.keyboard.type("placeholder note")
        page.keyboard.press("Control+z")  # inside the note, Ctrl+Z is the text's own
        check("Ctrl+Z while writing stays in the text", page.locator(f"{VIEW} .cv-note-editor").count() == 1)
        page.locator(f"{VIEW} .cv-note-field").fill("placeholder note")
        page.keyboard.press("Escape")
        page.wait_for_selector(NOTES)
        note = wait_until(lambda: len(notes()) == 1) and notes()[0]
        page.keyboard.press("Control+z")
        check("Ctrl+Z on the board takes the new note off", wait_until(lambda: notes() == []))
        page.keyboard.press("Control+y")
        check("Ctrl+Y brings it back with its id and text", wait_until(lambda: notes() == [note]), notes())
        page.locator(NOTES).first.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(f"{VIEW} .cv-note-field")
        page.keyboard.press("End")
        page.keyboard.type(" changed")
        page.keyboard.press("Escape")
        check("an edit saves", wait_until(lambda: notes()[0]["text"] == "placeholder note changed"))
        page.wait_for_selector(NOTES)
        page.keyboard.press("Control+z")
        check("...and Ctrl+Z brings the old text back", wait_until(lambda: notes()[0]["text"] == "placeholder note"))
        note_id = note["id"]
        # Out from over the cards (it was written in the middle of the view), by another "window".
        api.post(f"{URL}/items/move", json={"moves": [{"id": note_id, "x": 300, "y": 260}], "front": False})
        note = notes()[0]
        page.wait_for_function(f"document.querySelector('{NOTES}')?.style.left === '300px'")

        # --- lock ---
        press_on(alpha, "Control+Shift+l")
        check("Ctrl+Shift+L locks Alpha", wait_until(lambda: by_card(alpha).get("locked") is True) and said("Locked Alpha placeholder."))
        check("...the tile shows a lock and its name says so", wait_until(lambda: tile(alpha).locator(".cv-tile-lock").count() == 1)
              and ", locked" in tile(alpha).get_attribute("aria-label"))
        box = tile(alpha).bounding_box()
        page.mouse.move(box["x"] + 30, box["y"] + 15)
        page.mouse.down()
        page.mouse.move(box["x"] + 130, box["y"] + 115, steps=6)
        page.mouse.up()
        time.sleep(0.5)
        check("a locked card isn't dragged", (by_card(alpha)["x"], by_card(alpha)["y"]) == (0, 0))
        press_on(alpha, "Shift+ArrowRight")
        check("...nor nudged, and that's said", said("Alpha placeholder is locked.") and by_card(alpha)["x"] == 0)
        press_on(alpha, "Delete")
        check("...nor taken off", said("is locked. Unlock it to take it off.") and by_card(alpha) is not None)
        page.locator(NOTES).first.click(position={"x": 8, "y": 8})
        page.keyboard.press("Control+Shift+l")
        wait_until(lambda: notes()[0].get("locked") is True)
        page.wait_for_selector(f"{NOTES}.is-locked")
        page.locator(NOTES).first.focus()
        page.keyboard.press("Enter")
        check("a locked note isn't edited, and that's said", said("This note is locked.") and page.locator(f"{VIEW} .cv-note-editor").count() == 0)
        page.keyboard.press("Control+z")
        check("Ctrl+Z unlocks", wait_until(lambda: not notes()[0].get("locked")))
        press_on(alpha, "Control+Shift+l")
        check("Ctrl+Shift+L on a locked card unlocks it", wait_until(lambda: not by_card(alpha).get("locked")) and said("Unlocked Alpha placeholder."))

        # --- the drawing order ---
        a, b = by_card(alpha)["id"], by_card(beta)["id"]
        before = order()
        check("Alpha starts under Beta", before.index(a) < before.index(b))
        press_on(alpha, "Control+]")
        check("Ctrl+] brings Alpha forward past Beta, which it overlaps", wait_until(lambda: order().index(a) == order().index(b) + 1) and said("Brought forward: Alpha placeholder."), order())
        check("...and draws it on top", page.evaluate(f"[...document.querySelectorAll('{VIEW} .cv-tile')].map(e => e.dataset.id).indexOf('{a}') > [...document.querySelectorAll('{VIEW} .cv-tile')].map(e => e.dataset.id).indexOf('{b}')"))
        page.keyboard.press("Control+z")
        check("Ctrl+Z puts the order back", wait_until(lambda: order() == before))
        press_on(gamma, "Control+]")
        check("Gamma, touching nothing, has nothing to come forward past", said("not under anything it overlaps"))
        press_on(alpha, "Control+Shift+]")
        check("Ctrl+Shift+] to the front", wait_until(lambda: order()[-1] == a))
        page.keyboard.press("Control+Shift+[")
        check("Ctrl+Shift+[ to the back", wait_until(lambda: order()[0] == a))
        page.keyboard.press("Control+[")
        check("Ctrl+[ at the back says so", said("Alpha placeholder is already at the back."))

        # --- copy, paste, duplicate ---
        page.locator(NOTES).first.click()
        tile(alpha).click(modifiers=["Shift"], position={"x": 8, "y": 8})
        page.keyboard.press("Control+c")
        check("Ctrl+C copies the selection", said("Copied 2 items."))
        count = len(items())
        page.keyboard.press("Control+v")
        check("Ctrl+V on the same canvas pastes the note beside it", wait_until(lambda: len(notes()) == 2))
        pasted = [n for n in notes() if n["id"] != note_id][0]
        check("...24 along and down, with its text", (pasted["x"], pasted["y"], pasted["text"]) == (note["x"] + 24, note["y"] + 24, "placeholder note"), pasted)
        check("...the card already here is skipped, and that's said", said("Alpha placeholder is already on this canvas.") and len(items()) == count + 1)
        page.keyboard.press("Control+v")
        check("pasting again steps further along", wait_until(lambda: any(n["x"] == note["x"] + 48 for n in notes())))
        page.keyboard.press("Control+z")
        page.keyboard.press("Control+z")
        check("Ctrl+Z takes the pastes off", wait_until(lambda: len(notes()) == 1))
        page.locator(NOTES).first.click()
        page.keyboard.press("Control+d")
        check("Ctrl+D duplicates the note", wait_until(lambda: len(notes()) == 2) and said("Duplicated"))
        page.keyboard.press("Control+z")
        wait_until(lambda: len(notes()) == 1)

        # On another canvas: the card and the note.
        page.evaluate(f"worldbuilder.workspace.open('canvas', '{other}', {{focus: true}})")
        page.wait_for_selector(f"{VIEW} .cv-empty:not([hidden])")
        page.locator(f"{VIEW} .cv-surface").focus()
        page.keyboard.press("Control+v")
        check("on another canvas, Ctrl+V pastes the card and the note", wait_until(lambda: len(items(URL2)) == 2), items(URL2))
        check("...with their places relative to each other kept",
              wait_until(lambda: len(items(URL2)) == 2) and (lambda c, n: (n["x"] - c["x"], n["y"] - c["y"]) == (note["x"] - by_card(alpha)["x"], note["y"] - by_card(alpha)["y"]))(
                  next(i for i in items(URL2) if i.get("card_id")), next(i for i in items(URL2) if not i.get("card_id"))))
        page.keyboard.press("Control+z")
        check("...and Ctrl+Z there takes them off (each canvas its own history)", wait_until(lambda: items(URL2) == []) and len(notes()) == 1)

        # In another window.
        second = context.new_page()
        second.on("pageerror", lambda e: errors.append(f"pageerror (second): {e}"))
        second.goto(f"{BASE}/worlds/{world}")
        second.wait_for_selector(".doc-group")
        second.evaluate(f"worldbuilder.workspace.open('canvas', '{other}', {{focus: true}})")
        second.wait_for_selector(f"{VIEW} .cv-surface")
        second.locator(f"{VIEW} .cv-surface").focus()
        second.keyboard.press("Control+v")
        check("in another window, Ctrl+V pastes the same copy", wait_until(lambda: len(items(URL2)) == 2))
        second.close()
        page.bring_to_front()

        # --- the menus ---
        page.evaluate(f"worldbuilder.workspace.open('canvas', '{canvas}', {{focus: true}})")
        page.wait_for_selector(f"{VIEW} .cv-tile")
        tile(beta).click()
        page.locator(f"{VIEW} .cv-edit-tools button", has_text="Edit").click()
        menu = page.locator(".menu[role=menu]")
        labels = menu.locator(".menu-label").all_inner_texts()
        check("the Edit menu holds the commands", all(x in labels for x in ("Undo", "Redo", "Copy", "Paste", "Duplicate", "Lock", "Bring to front", "Bring forward", "Send backward", "Send to back")), labels)
        found = page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
        menu.locator(".menu-item", has_text="Lock").click()
        check("...Lock from the menu", wait_until(lambda: by_card(beta).get("locked") is True))
        tile(beta).click(button="right")
        labels = page.locator(".menu[role=menu] .menu-label").all_inner_texts()
        check("the right-click menu has Unlock, Arrange and a greyed Remove", "Unlock" in labels and "Bring to front" in labels
              and page.locator(".menu[role=menu] .menu-item", has_text="(locked)").is_disabled(), labels)
        page.locator(".menu[role=menu] .menu-item", has_text="Unlock").click()
        check("...Unlock from it", wait_until(lambda: not by_card(beta).get("locked")))

        # --- six styles: names and contrast on the toolbar, a locked tile and the menu ---
        api.post(f"{URL}/items/lock", json={"ids": [by_card(gamma)["id"], note_id], "locked": True})
        faults = [f"menu: {f}" for f in found]
        for style in STYLES:
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_canvas()
            page.wait_for_selector(f"{VIEW} .cv-tile.is-locked")
            tile(beta).click()
            found = page.evaluate(UNNAMED, VIEW) + page.evaluate(CONTRAST, f"{VIEW} .cv-items") + page.evaluate(CONTRAST, f"{VIEW} .rel-toolbar")
            page.locator(f"{VIEW} .cv-edit-tools button", has_text="Edit").click()
            found += page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
            if page.evaluate("document.documentElement.dataset.style") != style:
                found.append("style not shown")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"cp1_{style}.png"))
            page.keyboard.press("Escape")
            faults += [f"{style}: {f}" for f in found]
        check("all six styles: names and contrast on the toolbar, the tiles (locked too) and the Edit menu", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
