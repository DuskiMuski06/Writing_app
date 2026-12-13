"""§25 P5 in Edge: formatted notes, checklists and status labels on a canvas.

Notes: Bold, Italic, Heading and Bullets by keys and by the buttons (which show
whether they're on), saved beside the plain text, drawn on the tile; Enter carries
a bullet on; pasting is plain; one step of Undo. Checklists: L adds one, its title
and lines typed in place, a click on a line's box ticks it (one step), found by
Find and Ctrl+K. Status labels: none to begin with, made in "Manage labels…", put
on a card tile from its menu, said in its name. Names and contrast in all six
styles. Against the scratch server on 8765 (never the real data), in a fixture
world it makes and deletes. Placeholder strings only.

Usage: cp5_text.py [folder for screenshots]"""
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
alpha = card("Alpha placeholder")
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board one"}).json()["id"]
URL = f"{W}/documents/{canvas}"
api.post(f"{URL}/items", json={"cards": [{"card_id": alpha, "x": 0, "y": 0}]})
note_id = api.post(f"{URL}/notes", json={"notes": [{"text": "first", "x": 0, "y": 200}]}).json()["item_ids"][0]
api.patch(URL, json={"data": {"view": {"x": 120, "y": 160, "k": 1}, "show_relations": False}})


def items():
    return api.get(URL).json()["data"]["items"]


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

        def tile_id(item_id):
            return page.locator(f"{VIEW} .cv-tile[data-id='{item_id}']")

        open_canvas()

        # --- a formatted note ---
        tile_id(note_id).dblclick()
        field = page.locator(f"{VIEW} .cv-note-editor .cv-note-field")
        field.wait_for()
        bar = page.locator(f"{VIEW} .cv-note-editor .cv-format")
        check("the editor has a formatting bar, named, with four buttons", bar.get_attribute("aria-label") == "Note formatting"
              and bar.locator("button").count() == 4)
        page.keyboard.press("Control+a")
        page.keyboard.type("Placeholder heading")
        page.keyboard.press("Control+Alt+1")
        check("Ctrl+Alt+1 makes a heading, said, the button pressed", said("Heading on")
              and bar.locator("button[aria-label='Heading']").get_attribute("aria-pressed") == "true")
        page.keyboard.press("Enter")
        check("Enter after a heading starts a plain line", bar.locator("button[aria-label='Heading']").get_attribute("aria-pressed") == "false")
        page.keyboard.press("Control+Shift+8")
        page.keyboard.type("one point")
        page.keyboard.press("Enter")
        page.keyboard.type("two point")
        check("bullets carry on with Enter", field.locator(".cv-line.is-bullet").count() == 2, field.inner_html())
        page.keyboard.press("Shift+Home")
        page.keyboard.press("Control+b")
        check("Ctrl+B on a selection: bold, said", said("Bold on") and field.locator("strong").inner_text() == "two point")
        page.keyboard.press("End")
        page.keyboard.press("Enter")
        page.keyboard.press("Enter")
        check("Enter on an empty bullet ends the list", said("Bullets off") and field.locator(".cv-line.is-bullet").count() == 2)
        page.evaluate("""() => {
            const data = new DataTransfer(); data.setData('text/plain', 'pasted words'); data.setData('text/html', '<b>pasted</b> words');
            document.activeElement.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
        }""")
        page.keyboard.press("Shift+Home")
        bar.locator("button[aria-label='Italic']").click()
        check("the Italic button acts on the selection and keeps focus in the text", said("Italic on")
              and page.evaluate("document.activeElement.classList.contains('cv-note-field')") and field.locator("em").inner_text() == "pasted words")
        faults = page.evaluate(UNNAMED, f"{VIEW} .cv-note-editor") + page.evaluate(CONTRAST, f"{VIEW} .cv-note-editor")
        page.keyboard.press("Escape")
        expected_text = "Placeholder heading\none point\ntwo point\npasted words"
        check("saved: the plain text, and the formatting beside it", wait_until(lambda: item(note_id).get("text") == expected_text
              and item(note_id).get("format") == {"bold": [[30, 39]], "italic": [[40, 52]], "lines": ["h", "b", "b"]}), item(note_id))
        rich = tile_id(note_id).locator(".cv-note-text")
        check("the tile shows it: a heading, two bullets, bold and italics", rich.locator(".cv-line.is-heading").count() == 1
              and rich.locator(".cv-line.is-bullet").count() == 2 and rich.locator("strong").count() == 1 and rich.locator("em").count() == 1)
        check("its name is still its first line", (tile_id(note_id).get_attribute("aria-label") or "").startswith("Note: Placeholder heading"))
        page.keyboard.press("Control+z")
        check("one Ctrl+Z takes the whole edit back", wait_until(lambda: item(note_id).get("text") == "first" and "format" not in item(note_id)))
        page.keyboard.press("Control+y")
        check("...and Ctrl+Y brings it back, formatting and all", wait_until(lambda: item(note_id).get("format", {}).get("lines") == ["h", "b", "b"]))
        hits = api.get(f"{W}/search", params={"q": "pasted words"}).json()["hits"]
        check("search reads the plain words", [h["kind"] for h in hits] == ["note"], hits)

        # --- a checklist ---
        tile_id(note_id).focus()
        page.keyboard.press("l")
        title = page.locator(f"{VIEW} .cv-checklist-input")
        title.wait_for()
        check("L adds a checklist and puts the caret in its title", said("Added a checklist") and page.evaluate("document.activeElement.classList.contains('cv-checklist-input')"))
        page.keyboard.type("Placeholder list")
        page.keyboard.press("Enter")
        page.keyboard.type("Zentaro line one")
        page.keyboard.press("Enter")
        page.keyboard.type("line two")
        page.keyboard.press("Enter")
        page.keyboard.press("Backspace")
        check("Enter adds a line, Backspace on an empty one takes it away", page.locator(f"{VIEW} .cv-check-row").count() == 2)
        faults += page.evaluate(UNNAMED, f"{VIEW} .cv-checklist-editor") + page.evaluate(CONTRAST, f"{VIEW} .cv-checklist-editor")
        page.keyboard.press("Escape")
        lists = lambda: [i for i in items() if i.get("type") == "checklist"]  # noqa: E731
        check("saved with its title and lines", wait_until(lambda: lists() and lists()[0].get("title") == "Placeholder list"
              and [l["text"] for l in lists()[0]["lines"]] == ["Zentaro line one", "line two"]), lists())
        list_id = lists()[0]["id"]
        list_tile = tile_id(list_id)
        check("its tile is named with what's done", (list_tile.get_attribute("aria-label") or "").startswith("Checklist: Placeholder list, 0 of 2 done"),
              list_tile.get_attribute("aria-label"))
        list_tile.locator(".cv-check-box").first.click()
        check("a click on a line's box ticks it, said", wait_until(lambda: item(list_id)["lines"][0].get("done") is True) and said("Done: Zentaro line one"))
        check("...and the tile shows it", list_tile.locator(".cv-check-line.is-done").count() == 1 and list_tile.locator(".cv-checklist-count").inner_text() == "1/2")
        page.keyboard.press("Control+z")
        check("Ctrl+Z unticks it", wait_until(lambda: not item(list_id)["lines"][0].get("done")))
        page.keyboard.press("Control+f")
        page.keyboard.type("zentaro")
        check("Find on this canvas finds a checklist's line", said("1 of 1"))
        page.keyboard.press("Escape")
        hits = api.get(f"{W}/search", params={"q": "zentaro"}).json()["hits"]
        check("Ctrl+K's search finds it, under the canvas", [(h["kind"], h["title"]) for h in hits] == [("checklist", "Placeholder list")], hits)

        # --- status labels ---
        alpha_tile = page.locator(f"{VIEW} .cv-tile[data-card='{alpha}']")
        alpha_tile.click(button="right")
        menu = page.locator(".menu[role=menu]")
        labels = [t.strip() for t in menu.locator(".menu-item").all_inner_texts()]
        check("with no labels, the menu offers to make one (none built in)", any("Make a status label" in t for t in labels), labels)
        menu.locator(".menu-item", has_text="Make a status label").click()
        dialog = page.locator("dialog.dialog[open]")
        dialog.wait_for()
        dialog.locator("button", has_text="Add label").click()
        page.keyboard.type("Placeholder status")
        dialog.locator("select").select_option("3")
        faults += page.evaluate(UNNAMED, "dialog.dialog[open]") + page.evaluate(CONTRAST, "dialog.dialog[open]")
        dialog.locator("button", has_text="Save labels").click()
        check("saved with the world, said", wait_until(lambda: [(l["name"], l["tone"]) for l in api.get(f"{W}/status-labels").json()] == [("Placeholder status", 3)])
              and said("Saved 1 status label"))
        label_id = api.get(f"{W}/status-labels").json()[0]["id"]
        alpha_tile.click(button="right")
        page.locator(".menu[role=menu] .menu-item", has_text="Placeholder status").click()
        alpha_item = lambda: next(i for i in items() if i.get("card_id") == alpha)  # noqa: E731
        check("put on a card's tile from its menu", wait_until(lambda: alpha_item().get("labels") == [label_id]))
        check("shown on the tile and said in its name", alpha_tile.locator(".cv-label").inner_text() == "Placeholder status"
              and "labelled Placeholder status" in (alpha_tile.get_attribute("aria-label") or ""))
        page.keyboard.press("Control+z")
        check("one Ctrl+Z takes it off", wait_until(lambda: not alpha_item().get("labels")))
        page.keyboard.press("Control+y")
        wait_until(lambda: alpha_item().get("labels") == [label_id])

        # --- six styles ---
        for style in STYLES:
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_canvas()
            page.locator(f"{VIEW} .rel-zoom button[aria-label='Fit to view']").click()
            page.wait_for_timeout(150)
            found = page.evaluate(UNNAMED, VIEW) + page.evaluate(CONTRAST, f"{VIEW} .cv-surface")
            tile_id(note_id).dblclick()
            page.locator(f"{VIEW} .cv-note-editor .cv-format").wait_for()
            found += page.evaluate(CONTRAST, f"{VIEW} .cv-note-editor")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"cp5_{style}.png"))
            page.keyboard.press("Escape")
            faults += [f"{style}: {f}" for f in found]
        check("all six styles: names and contrast on notes, checklists, labels and the editors", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
