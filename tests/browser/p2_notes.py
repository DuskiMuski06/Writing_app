"""P2 in Edge: notes on a canvas. Adding by the button and by N, one left empty
leaving nothing, typing and saving, Escape and Enter, the limit refused and kept,
clearing a note keeping it with Undo, Delete with Undo, moving and stepping among
cards, a card name marked and opening its card, Ctrl+K and "Mentioned in" reaching
the note, an item whose card is missing still not drawn, a note removed in another
window, and names and contrast in all four styles. No other check is about
canvases, so this one also covers cards on one. Against the scratch server on 8765
(never the real data), in the frozen fixture world. Everything it makes is removed
at the end. Placeholder strings only.

Usage: p2_notes.py <scratch data/worlds dir> [folder for screenshots]"""
import json
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

DATA = Path(sys.argv[1])
SHOTS = Path(sys.argv[2]) if len(sys.argv) > 2 else None
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []
PANE = ".pane.is-active"
VIEW = f"{PANE} .cv-view"
EDITOR = f"{VIEW} .cv-note-editor"
FIELD = f"{EDITOR} .cv-note-field"
NOTES = f"{VIEW} .cv-tile.cv-note"


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


varn = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Varnholt"}).json()["id"]
kel = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Kelmarin"}).json()["id"]
added = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Third placeholder"}).json()["id"]
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board"}).json()["id"]
URL = f"{W}/documents/{canvas}"
api.post(f"{URL}/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}, {"card_id": kel, "x": 700, "y": 0}]})


def items():
    return api.get(URL).json()["data"]["items"]


def notes():
    return [i for i in items() if not i.get("card_id")]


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

        def open_canvas(**focus):
            arg = json.dumps(focus or True)
            page.evaluate(f"worldbuilder.workspace.open('canvas', '{canvas}', {{focus: {arg}}})")
            page.wait_for_selector(f"{VIEW} .cv-tile")

        def said(text, limit=3000):
            page.wait_for_function("t => document.getElementById('announcer').textContent.includes(t)", arg=text, timeout=limit)
            return True

        add_note = page.locator(f"{VIEW} button", has_text="Add note")
        summary = page.locator(f"{VIEW} .rel-summary")
        open_canvas()

        # --- the cards on a canvas, as ever, with no notes ---
        check("two cards and no notes: the summary reads as before", summary.inner_text() == "2 cards", summary.inner_text())
        card_tile = page.locator(f"{VIEW} .cv-tile[data-card='{varn}']")
        check("a card's tile is as before: a button with its card", card_tile.evaluate("e => e.tagName") == "BUTTON")

        # --- a new note: nothing saved until something's written ---
        add_note.click()
        check("Add note opens an editor, focused", page.wait_for_function("document.activeElement?.classList.contains('cv-note-field')") is not None)
        check("...it has a name", page.locator(FIELD).get_attribute("aria-label") == "Note text" and page.locator(FIELD).get_attribute("role") == "textbox")
        check("...and nothing is on the server yet", notes() == [])
        page.keyboard.press("Escape")
        check("Escape on an empty new note leaves nothing behind", said("Empty note left out.") and page.locator(EDITOR).count() == 0 and notes() == [])
        check("...focus stays on the board", page.evaluate("document.activeElement?.closest('.cv-view') !== null"))

        page.locator(f"{VIEW} .cv-tile[data-card='{varn}']").focus()
        page.keyboard.press("n")
        page.wait_for_selector(EDITOR)
        check("N from a tile starts a note, with no n typed in it", page.locator(FIELD).inner_text().strip() == "")
        page.keyboard.type("first line of Varnholt")
        check("typing saves by itself", wait_until(lambda: len(notes()) == 1 and notes()[0]["text"] == "first line of Varnholt"), notes())
        check("...still in the editor, focus and caret kept", page.evaluate("document.activeElement?.classList.contains('cv-note-field')"))
        page.keyboard.press("Enter")
        page.keyboard.type("second line")
        check("Enter is a new line in a note", wait_until(lambda: notes()[0]["text"] == "first line of Varnholt\nsecond line"), notes())
        page.keyboard.press("Escape")
        page.wait_for_selector(NOTES)
        tile = page.locator(NOTES).first
        check("Escape finishes: a tile, focused, named by its first line", tile.get_attribute("aria-label") == "Note: first line of Varnholt"
              and page.evaluate("document.activeElement?.classList.contains('cv-note')"))
        check("...its role and its whole text for screen readers", tile.get_attribute("role") == "button"
              and "second line" in page.locator("#" + tile.get_attribute("aria-describedby")).inner_text())
        check("the summary counts it", summary.inner_text() == "2 cards, 1 note", summary.inner_text())
        note_id = notes()[0]["id"]

        # --- Enter edits, a click away finishes ---
        page.keyboard.press("Enter")
        page.wait_for_selector(EDITOR)
        page.keyboard.type(" more")
        page.locator(f"{VIEW} .rel-summary").click()
        check("a click elsewhere finishes and saves", wait_until(lambda: notes()[0]["text"].endswith("second line more")) and page.wait_for_selector(NOTES) is not None and page.locator(EDITOR).count() == 0)
        tile.dblclick(position={"x": 180, "y": 40})
        check("double-click edits a note", page.wait_for_selector(EDITOR) is not None)
        page.keyboard.press("Escape")
        page.wait_for_selector(NOTES)

        # --- the limit: refused, kept, said ---
        page.keyboard.press("Enter")
        page.wait_for_selector(FIELD)
        before = notes()[0]["text"]
        page.keyboard.press("Control+a")
        page.evaluate("t => document.execCommand('insertText', false, t)", "z" * 5001)
        error = page.locator(f"{EDITOR} .cv-note-error")
        check("over 5,000 characters: a message in words", "up to 5,000" in error.inner_text() and "5,001" in error.inner_text() and "still here" in error.inner_text(), error.inner_text())
        check("...an alert, and the field marked invalid", error.get_attribute("role") == "alert" and page.locator(FIELD).get_attribute("aria-invalid") == "true")
        page.keyboard.press("Escape")
        time.sleep(0.9)
        check("...Escape can't finish: the editor stays, with the text whole", page.locator(EDITOR).count() == 1 and len(page.locator(FIELD).inner_text()) == 5001)
        page.locator(f"{VIEW} .rel-summary").click()
        time.sleep(0.9)
        check("...nor can a click away", page.locator(EDITOR).count() == 1 and len(page.locator(FIELD).inner_text()) == 5001)
        check("...nothing was saved or cut", notes()[0]["text"] == before)
        page.locator(FIELD).click()
        page.keyboard.press("Control+a")
        page.evaluate("t => document.execCommand('insertText', false, t)", before)
        check("shortening clears the message and saves", wait_until(lambda: error.inner_text() == "" and page.locator(FIELD).get_attribute("aria-invalid") is None))
        page.keyboard.press("Escape")
        page.wait_for_selector(NOTES)

        # --- clearing a note: kept, in place, undoable ---
        placed = {k: notes()[0][k] for k in ("id", "x", "y")}
        count = len(items())
        page.keyboard.press("Enter")
        page.wait_for_selector(FIELD)
        page.keyboard.press("Control+a")
        page.keyboard.press("Delete")
        page.keyboard.press("Escape")
        page.wait_for_selector(f"{NOTES}.is-blank")
        kept = notes()[0]
        check("clearing a note's text keeps the note, at its place", len(items()) == count and {k: kept[k] for k in ("id", "x", "y")} == placed and kept["text"] == "", kept)
        check("...the tile says Empty note, in words", page.locator(f"{NOTES}.is-blank").inner_text() == "Empty note" and page.locator(f"{NOTES}.is-blank").get_attribute("aria-label").startswith("Empty note"),
              f"{page.locator(f'{NOTES}.is-blank').inner_text()!r} {page.locator(f'{NOTES}.is-blank').get_attribute('aria-label')!r}")
        check("...the toast says it stayed, and offers Undo and Alt+Z", "stays on the canvas" in page.locator(".toast").last.inner_text() and "Alt+Z" in page.locator(".toast").last.inner_text())
        page.keyboard.press("Alt+z")
        check("Alt+Z brings the words back", wait_until(lambda: notes()[0]["text"] == before) and said("The note's text is back."))
        page.wait_for_function(f"!document.querySelector('{NOTES}').classList.contains('is-blank')")
        check("...on the tile too", "first line" in page.locator(NOTES).first.inner_text())

        # A clear reached by autosave while typing, then finished by clicking away.
        page.locator(NOTES).first.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(FIELD)
        page.keyboard.press("Control+a")
        page.keyboard.press("Delete")
        check("a clear saved while still typing is the same", wait_until(lambda: notes()[0]["text"] == ""))
        page.locator(f"{VIEW} .rel-summary").click()
        page.wait_for_selector(".toast:has-text('stays on the canvas')")
        page.locator(".toast", has_text="stays on the canvas").last.get_by_role("button", name="Undo").click()
        check("...and the toast's Undo brings it back", wait_until(lambda: notes()[0]["text"] == before))
        page.wait_for_selector(f"{NOTES}:not(.is-blank)")

        # An emptied note can be written in again; Delete takes it off.
        api.patch(f"{URL}/notes/{note_id}", json={"text": ""})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.wait_for_selector(f"{NOTES}.is-blank")
        check("an empty note is still there after a reload", page.locator(NOTES).count() == 1)
        page.locator(NOTES).first.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(FIELD)
        page.keyboard.press("Escape")
        page.wait_for_selector(NOTES)
        check("opening and leaving an empty note offers no Undo", page.locator(".toast:has-text('stays on the canvas')").count() == 0 and len(notes()) == 1)
        page.keyboard.press("Delete")
        check("Delete takes a note off", wait_until(lambda: notes() == []))
        page.wait_for_selector(".toast:has-text('off the canvas')")
        page.keyboard.press("Alt+z")
        check("...Alt+Z puts it back, empty, with its id and place", wait_until(lambda: len(notes()) == 1 and notes()[0]["id"] == note_id and notes()[0]["x"] == placed["x"]))
        api.patch(f"{URL}/notes/{note_id}", json={"text": before})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.wait_for_selector(f"{NOTES}:not(.is-blank)")

        # --- among the cards: stepping, nudging, dragging, selecting ---
        api.post(f"{URL}/items/move", json={"moves": [{"id": note_id, "x": 300, "y": 0}]})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.wait_for_selector(NOTES)
        page.locator(f"{VIEW} .cv-tile[data-card='{varn}']").focus()
        page.keyboard.press("ArrowRight")
        check("arrows step from a card to a note", page.evaluate(f"document.activeElement?.dataset.id") == note_id)
        page.keyboard.press("ArrowRight")
        check("...and on to the next card", page.evaluate("document.activeElement?.dataset.card") == kel)
        page.keyboard.press("ArrowLeft")
        x = next(i for i in notes() if i["id"] == note_id)["x"]
        page.keyboard.press("Shift+ArrowDown")
        check("Shift+arrow nudges a note, saved in the canvas", wait_until(lambda: notes()[0]["y"] == 10), notes())
        check("...announced by its words", said("Moved the note “first line of Varnholt”."))
        page.keyboard.press(" ")
        check("Space selects it, said in its name", page.locator(NOTES).first.get_attribute("aria-pressed") == "true" and page.locator(NOTES).first.get_attribute("aria-label").endswith(", selected"))
        page.keyboard.press("Escape")
        box = page.locator(NOTES).first.bounding_box()
        page.mouse.move(box["x"] + 200, box["y"] + box["height"] - 6)
        page.mouse.down()
        page.mouse.move(box["x"] + 240, box["y"] + box["height"] + 60, steps=5)
        page.mouse.up()
        check("dragging moves a note", wait_until(lambda: notes()[0]["y"] > 40), notes())
        check("...the position is the canvas's own: the card's file isn't touched", "x" not in api.get(f"{W}/cards/{varn}").json()["card"])
        check("the relation lines toggle still works beside notes", page.locator(f"{VIEW} .cv-toggle", has_text="Relation lines").get_attribute("aria-pressed") == "true")
        page.locator(f"{VIEW} button", has_text="Add cards…").click()
        picker = page.locator("dialog.cv-picker")
        picker.wait_for()
        check("Add cards… lists only cards not on it", picker.locator(".cv-picker-row").count() >= 1 and picker.locator(".cv-picker-row", has_text="Varnholt").count() == 0)
        picker.locator(".cv-picker-row", has_text="Third placeholder").click()
        picker.get_by_role("button", name="Add 1 card").click()
        check("...and adding a card still works", wait_until(lambda: any(i.get("card_id") == added for i in items())))

        # --- card names in a note: marked, and they open the card ---
        page.wait_for_function("CSS.highlights && [...CSS.highlights.values()].some(h => h.size > 0)", timeout=5000)

        def word_box(word):
            return page.evaluate("""([sel, word]) => {
              const node = document.querySelector(sel + ' .cv-note-text').firstChild;
              const at = node.data.indexOf(word);
              const r = document.createRange(); r.setStart(node, at); r.setEnd(node, at + word.length);
              const b = r.getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2 };
            }""", [NOTES, word])

        spot = word_box("Varnholt")
        page.mouse.click(spot["x"], spot["y"])
        check("a click on a card's name in a note opens that card", page.wait_for_function(
            "document.querySelector('.pane.is-active .card-title-text')?.textContent === 'Varnholt'", timeout=4000) is not None)
        # --- from the card: "Mentioned in" reaches the note ---
        section = page.locator(f"{PANE} .ref", has_text="Board ·")
        section.first.wait_for(timeout=6000)
        check("the card lists the note under Mentioned in", "first line of Varnholt" in section.first.inner_text(), section.first.inner_text())
        section.first.click()
        page.wait_for_function("id => document.activeElement?.dataset.id === id", arg=note_id, timeout=4000)
        check("...which opens the canvas, at the note, selected and focused", page.locator(f"{NOTES}[data-id='{note_id}']").get_attribute("aria-pressed") == "true")

        # A double-click on a name edits; it doesn't open the card.
        spot = word_box("Varnholt")
        page.mouse.dblclick(spot["x"], spot["y"])
        check("a double-click on a name edits the note, and stays on the canvas", page.wait_for_selector(EDITOR) is not None and page.locator(VIEW).count() == 1)
        check("...and names are marked while editing, as in other writing", page.evaluate("[...CSS.highlights.values()].some(h => [...h].some(r => r.startContainer.parentElement?.closest('.cv-note-field')))"))
        page.keyboard.press("Escape")
        page.wait_for_selector(NOTES)
        time.sleep(0.5)
        check("...and no card opened after it", page.locator(VIEW).count() == 1)

        # --- Ctrl+K ---
        page.keyboard.press("Control+k")
        page.keyboard.type("second line more")
        option = page.locator(".sp-option", has_text="first line of Varnholt")
        option.wait_for()
        check("Ctrl+K finds a note's text, saying where it is", "Note on the canvas “Board”" in option.inner_text(), option.inner_text())
        page.keyboard.press("Enter")
        page.wait_for_function("id => document.activeElement?.dataset.id === id", arg=note_id, timeout=4000)
        check("...and Enter goes to the note", page.locator(VIEW).count() == 1)

        # --- far off screen: going to a note brings it into view ---
        api.post(f"{URL}/items/move", json={"moves": [{"id": note_id, "x": 40000, "y": 30000}]})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas(item=note_id)
        page.wait_for_function("id => document.activeElement?.dataset.id === id", arg=note_id, timeout=4000)
        inside = page.evaluate(f"""(() => {{ const b = document.querySelector("{NOTES}").getBoundingClientRect();
            const s = document.querySelector("{VIEW} .cv-surface").getBoundingClientRect();
            return b.left >= s.left && b.right <= s.right && b.top >= s.top && b.bottom <= s.bottom; }})()""")
        check("a note far away is brought into view", inside)
        api.post(f"{URL}/items/move", json={"moves": [{"id": note_id, "x": 300, "y": 120}]})

        # --- an item whose card is missing: handled exactly as before ---
        path = DATA / world / "documents" / f"{canvas}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["data"]["items"].insert(1, {"id": "ghost-item", "card_id": "no-such-card", "x": 20, "y": 20})
        path.write_text(json.dumps(data), encoding="utf-8")
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.wait_for_selector(NOTES)
        check("an item whose card is missing isn't drawn, as a card or as a note",
              page.locator(f"{VIEW} [data-id='ghost-item']").count() == 0 and page.locator(NOTES).count() == 1)
        check("...it isn't counted", summary.inner_text() == "3 cards, 1 note", summary.inner_text())
        check("...it says nothing to screen readers", page.locator(f"{VIEW} .cv-items").inner_text().count("Missing card") == 0)
        check("...and it stays in the canvas's file", any(i["id"] == "ghost-item" and "text" not in i for i in items()))
        page.locator(f"{VIEW} .cv-tile[data-card='{varn}']").focus()
        page.keyboard.press("Shift+ArrowUp")
        check("...moving others leaves it as it was", wait_until(lambda: next(i for i in items() if i["card_id"] == varn)["y"] == -10)
              and next(i for i in items() if i["id"] == "ghost-item") == {"id": "ghost-item", "card_id": "no-such-card", "x": 20, "y": 20})
        api.post(f"{URL}/items/remove", json={"ids": ["ghost-item"]})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.wait_for_selector(NOTES)

        # --- removed in another window while being written: the text goes back on ---
        page.locator(NOTES).first.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(FIELD)
        api.post(f"{URL}/items/remove", json={"ids": [note_id]})
        page.keyboard.press("Control+End")
        page.keyboard.type(" still typing")
        check("a note removed elsewhere while being written comes back with its text", wait_until(lambda: len(notes()) == 1 and notes()[0]["text"].endswith("still typing"), 6), notes())
        page.keyboard.press("Escape")
        page.wait_for_selector(NOTES)
        errors[:] = [e for e in errors if "404" not in e]  # the browser logs the refused save; it's expected here
        note_id = notes()[0]["id"]

        # --- a new note while the tab is hidden: saved once, not twice ---
        add_note.click()
        page.wait_for_selector(FIELD)
        page.keyboard.type("hidden tab placeholder")
        page.evaluate("""() => { Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
          document.dispatchEvent(new Event('visibilitychange')); }""")
        time.sleep(0.5)
        page.evaluate("""() => { delete document.visibilityState; document.dispatchEvent(new Event('visibilitychange')); }""")
        page.keyboard.type(" more")
        wait_until(lambda: any(n["text"] == "hidden tab placeholder more" for n in notes()))
        check("a new note saved as its tab is hidden is one note, not two", sum("hidden tab placeholder" in n["text"] for n in notes()) == 1, notes())
        page.keyboard.press("Escape")
        page.wait_for_selector(EDITOR, state="detached")
        api.post(f"{URL}/items/remove", json={"ids": [n["id"] for n in notes() if "hidden tab" in n["text"]]})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.wait_for_selector(NOTES)

        # --- leaving the page with typing unsaved ---
        page.locator(NOTES).first.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(FIELD)
        page.keyboard.press("Control+End")
        page.keyboard.type(" last words")
        page.reload()
        check("typing not saved yet goes when the page is left", wait_until(lambda: notes()[0]["text"].endswith("last words")), notes())
        page.wait_for_selector(".doc-group")

        # --- version history shows a note's text ---
        open_canvas()
        page.locator(f"{PANE} button[aria-label='More actions']").click()
        page.locator("[role=menu] [role=menuitem]", has_text="Version history").click()
        history = page.locator("dialog.hs-dialog")
        history.wait_for()
        history.locator(".hs-option").first.click()
        tab = history.get_by_role("tab", name="Preview")
        if tab.count():
            tab.click()
        check("Version history shows a note, named as one", page.wait_for_function("document.querySelector('dialog.hs-dialog .hs-panel')?.textContent.includes('Note')", timeout=4000) is not None)
        history.locator("button.dialog-close").click()

        # --- the four styles, once ---
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            api.patch(URL, json={"data": {"view": {"x": 100, "y": 120, "k": 1}}})  # at 100%, whatever went before
            page.reload()
            page.wait_for_selector(".doc-group")
            open_canvas()
            page.wait_for_selector(NOTES)
            blank = api.post(f"{URL}/notes", json={"notes": [{"text": "gone in a moment", "x": 300, "y": 320}]}).json()["item_ids"][0]
            api.patch(f"{URL}/notes/{blank}", json={"text": ""})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_canvas()
            page.wait_for_selector(f"{NOTES}.is-blank")
            found = page.evaluate(UNNAMED, VIEW) + page.evaluate(CONTRAST, f"{VIEW} .cv-items") + page.evaluate(CONTRAST, f"{VIEW} .rel-toolbar")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"p2_board_{style}.png"))
            page.locator(f"{NOTES}:not(.is-blank)").first.focus()
            page.keyboard.press("Enter")
            page.wait_for_selector(FIELD)
            page.keyboard.press("Control+End")
            page.evaluate("t => document.execCommand('insertText', false, t)", "w" * 5001)
            found += page.evaluate(UNNAMED, EDITOR) + page.evaluate(CONTRAST, EDITOR)
            if page.evaluate("document.documentElement.dataset.style") != style or not page.locator(f"{EDITOR} .cv-note-error").is_visible():
                found.append("style or message not shown")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"p2_editor_{style}.png"))
            page.keyboard.press("Control+a")
            page.evaluate("t => document.execCommand('insertText', false, t)", "first line of Varnholt")
            page.keyboard.press("Escape")
            page.wait_for_selector(NOTES)
            api.post(f"{URL}/items/remove", json={"ids": [blank]})
            faults += [f"{style}: {f}" for f in found]
        check("all four styles: names and contrast on the board, an empty note, the editor and its message", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
