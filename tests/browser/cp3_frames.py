"""§25 P3 in Edge: frames, colours and sizes on a canvas.

Add frame around the selection (Ctrl+G and the button), its title typed in place,
the Frames menu going to one, a frame moving what's in it (drag and keys, a locked
item staying), folding (what's in it hidden, said, its connectors hidden) and
unfolding, Ctrl+K finding a frame, colours from the menu on a card's tile, a
note, a frame and a connector (tone tokens only), card tile sizes, resizing a note
by its corner and by Alt+Shift+arrows; each one step of Undo; names and contrast
in all six styles. Against the scratch server on 8765 (never the real data), in
a fixture world it makes and deletes. Placeholder strings only.

Usage: cp3_frames.py [folder for screenshots]"""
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
alpha, beta, gamma = card("Alpha placeholder"), card("Beta placeholder"), card("Gamma placeholder")
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board one"}).json()["id"]
URL = f"{W}/documents/{canvas}"
api.post(f"{URL}/items", json={"cards": [{"card_id": alpha, "x": 0, "y": 0}, {"card_id": beta, "x": 250, "y": 0}, {"card_id": gamma, "x": 700, "y": 300}]})
note_id = api.post(f"{URL}/notes", json={"notes": [{"text": "placeholder note words", "x": 700, "y": 0}]}).json()["item_ids"][0]
api.patch(URL, json={"data": {"view": {"x": 120, "y": 160, "k": 1}, "show_relations": False}})


def items():
    return api.get(URL).json()["data"]["items"]


def item(item_id):
    return next((i for i in items() if i["id"] == item_id), None)


def by_card(card_id):
    return next((i for i in items() if i.get("card_id") == card_id), None)


def frames():
    return [i for i in items() if i.get("type") == "frame"]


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

        def el(item_id):
            return page.locator(f"{VIEW} .cv-tile[data-id='{item_id}']")

        def centre(locator):
            b = locator.bounding_box()
            return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

        def drag(start, end):
            page.mouse.move(*start)
            page.mouse.down()
            page.mouse.move((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, steps=4)
            page.mouse.move(*end, steps=4)
            page.mouse.up()

        def menu_click(target, label):
            target.click(button="right", position={"x": 10, "y": 10})
            page.locator(".menu[role=menu] .menu-item", has_text=label).first.click()

        open_canvas()
        undo = page.locator(f"{VIEW} .cv-edit-tools button", has_text="Undo")

        # --- a frame around the selection ---
        tile(alpha).click()
        tile(beta).click(modifiers=["Shift"])
        page.keyboard.press("Control+g")
        check("Ctrl+G frames the selection", wait_until(lambda: len(frames()) == 1))
        frame = frames()[0]
        fid = frame["id"]
        a, b = by_card(alpha), by_card(beta)
        check("...around both, with room for its title bar", frame["x"] < a["x"] and frame["y"] < a["y"] - 30 and frame["x"] + frame["w"] > b["x"] + 100)
        check("...under them in the drawing order", [i["id"] for i in items()][0] == fid)
        field = page.locator(f"{VIEW} .cv-frame-input")
        check("...its title field open and named", wait_until(lambda: field.is_visible()) and field.get_attribute("aria-label") == "Frame title" and wait_until(lambda: said("Type its title")))
        page.keyboard.type("Placeholder frame")
        page.keyboard.press("Enter")
        check("...Enter keeps the title", wait_until(lambda: item(fid).get("title") == "Placeholder frame"))
        check("...named for screen readers with what's in it", wait_until(lambda: (el(fid).get_attribute("aria-label") or "").startswith("Frame: Placeholder frame, 2 items in it")), el(fid).get_attribute("aria-label"))
        check("...focus on the frame", page.evaluate("document.activeElement?.dataset.id") == fid)
        frames_button = page.locator(f"{VIEW} .rel-toolbar button", has_text="Frames")
        check("a Frames menu appears with the first frame", frames_button.is_visible())

        # --- moving what's in it ---
        api.post(f"{URL}/items/lock", json={"ids": [b["id"]], "locked": True})
        page.wait_for_timeout(200)
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        bar = page.locator(f"{VIEW} .cv-tile[data-id='{fid}'] .cv-frame-title")
        start = bar.bounding_box()
        drag((start["x"] + start["width"] - 30, start["y"] + 15), (start["x"] + start["width"] + 70, start["y"] + 75))
        check("dragging a frame moves it and what's in it", wait_until(lambda: item(fid)["x"] == frame["x"] + 100 and by_card(alpha)["x"] == a["x"] + 100))
        check("...but not a locked item in it", by_card(beta)["x"] == b["x"])
        check("...and not what's outside it", by_card(gamma)["x"] == 700 and item(note_id)["x"] == 700)
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z puts them all back", wait_until(lambda: item(fid)["x"] == frame["x"] and by_card(alpha)["x"] == a["x"]))
        el(fid).focus()
        page.keyboard.press("Shift+ArrowDown")
        check("Shift+arrow on a frame moves what's in it too", wait_until(lambda: item(fid)["y"] == frame["y"] + 10 and by_card(alpha)["y"] == a["y"] + 10))
        api.post(f"{URL}/items/lock", json={"ids": [b["id"]], "locked": False})

        # --- the Frames menu ---
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        page.locator(f"{VIEW} .cv-zoom-button").click()
        page.locator(".menu[role=menu] .menu-item", has_text="200%").click()
        frames_button.click()
        page.locator(".menu[role=menu] .menu-item", has_text="Placeholder frame").click()
        check("the Frames menu goes to a frame: fitted, focused and said", said("Frame “Placeholder frame”, 2 items in it")
              and page.evaluate("document.activeElement?.dataset.id") == fid and page.locator(f"{VIEW} .cv-zoom-button").inner_text() != "200%")

        # --- folding ---
        conn = api.post(f"{URL}/items/insert", json={"items": [{"type": "connector", "from_id": by_card(alpha)["id"], "to_id": by_card(gamma)["id"]}]}).json()["item_ids"][0]
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        menu_click(el(fid), "Fold")
        check("Fold folds it, said with what's hidden", wait_until(lambda: item(fid).get("folded") is True) and said("2 items hidden"))
        check("...what's in it isn't drawn, nor a connector to it", tile(alpha).count() == 0 and tile(beta).count() == 0
              and page.locator(f"{VIEW} .cv-conn-handle[data-id='{conn}']").is_hidden())
        check("...the frame says it's folded and how much it holds", "folded" in el(fid).get_attribute("aria-label") and "2 items" in el(fid).inner_text())
        check("...still on the canvas", by_card(alpha) is not None)
        page.keyboard.press("Control+k")
        page.keyboard.type("Placeholder frame")
        hit = page.locator(".sp-list [role=option]").filter(has_text="Placeholder frame").first
        hit.wait_for(timeout=5000)
        check("Ctrl+K finds the frame", "Frame on the canvas" in hit.inner_text())
        page.keyboard.press("Escape")
        menu_click(el(fid), "Unfold")
        check("Unfold brings them back", wait_until(lambda: not item(fid).get("folded")) and tile(alpha).count() == 1 and said("2 items shown"))
        page.keyboard.press("Control+z")
        check("...Ctrl+Z folds it again", wait_until(lambda: item(fid).get("folded") is True))
        page.keyboard.press("Control+y")
        wait_until(lambda: not item(fid).get("folded"))

        # --- colours ---
        tile(gamma).click()
        menu_click(tile(gamma), "Colour 2")
        check("a card's tile takes a colour", wait_until(lambda: by_card(gamma).get("tone") == 2))
        bar = page.evaluate("""(sel) => {
          const tile = document.querySelector(sel);
          const probe = document.createElement('span'); probe.style.color = 'var(--tone-2)'; tile.append(probe);
          const tone = getComputedStyle(probe).color; probe.remove();
          return [getComputedStyle(tile).boxShadow.startsWith(tone), getComputedStyle(tile).boxShadow, tone];
        }""", f"{VIEW} .cv-tile[data-card='{gamma}']")
        check("...a bar of that tone token down its side", bar[0], bar[1:])
        menu_click(el(note_id), "Colour 4")
        check("a note takes a colour (tinted)", wait_until(lambda: item(note_id).get("tone") == 4) and "has-tone" in el(note_id).get_attribute("class"))
        menu_click(el(fid), "Colour 1")
        check("a frame takes a colour", wait_until(lambda: item(fid).get("tone") == 1))
        page.locator(f"{VIEW} .cv-conn-handle[data-id='{conn}']").click(button="right")
        page.locator(".menu[role=menu] .menu-item", has_text="Colour 5").click()
        check("a connector takes a colour", wait_until(lambda: item(conn).get("tone") == 5))
        tile(alpha).click()
        tile(beta).click(modifiers=["Shift"])
        menu_click(tile(beta), "Colour 3")
        check("two selected at once, one step", wait_until(lambda: by_card(alpha).get("tone") == 3 and by_card(beta).get("tone") == 3))
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z takes both off", wait_until(lambda: not by_card(alpha).get("tone") and not by_card(beta).get("tone")))
        menu_click(tile(gamma), "No colour")
        check("No colour takes it off (nothing left in the file)", wait_until(lambda: "tone" not in by_card(gamma)))

        # --- tile sizes ---
        width = tile(gamma).bounding_box()["width"]
        menu_click(tile(gamma), "Small")
        check("a card's tile made small: narrower, its type hidden", wait_until(lambda: by_card(gamma).get("size") == "small")
              and page.wait_for_function(f"document.querySelector(\"{VIEW} .cv-tile[data-card='{gamma}']\").classList.contains('is-small')") is not None
              and tile(gamma).locator(".cv-tile-type").is_hidden())
        menu_click(tile(gamma), "Large")
        check("...and large: wider", wait_until(lambda: by_card(gamma).get("size") == "large") and wait_until(lambda: tile(gamma).bounding_box()["width"] > width))
        tile(gamma).click(button="right", position={"x": 10, "y": 10})
        check("...the size shown as checked", page.locator(".menu[role=menu] .menu-item[role=menuitemradio]", has_text="Large").get_attribute("aria-checked") == "true")
        page.keyboard.press("Escape")

        # --- resizing a note ---
        el(note_id).click()
        grip = page.locator(f"{VIEW} .cv-resize")
        check("a selected note shows its resize corner", grip.count() == 1)
        before = el(note_id).bounding_box()
        g = centre(grip)
        drag(g, (g[0] + 80, g[1] + 60))
        check("dragging the corner resizes it", wait_until(lambda: item(note_id).get("w", 0) >= before["width"] + 70))
        w_now = item(note_id)["w"]
        el(note_id).focus()
        page.keyboard.press("Alt+Shift+ArrowRight")
        page.keyboard.press("Alt+Shift+ArrowRight")
        check("Alt+Shift+arrows resize by keys, said", said(f"{w_now + 20} by"))
        check("...a run saved as one step", wait_until(lambda: item(note_id)["w"] == w_now + 20))
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z undoes the run", wait_until(lambda: item(note_id)["w"] == w_now))
        tile(gamma).focus()
        page.keyboard.press("Alt+Shift+ArrowRight")
        check("a card's tile isn't resized by keys: its sizes are said", said("three sizes"))
        el(fid).click(position={"x": 30, "y": 60})
        frame_before = item(fid)
        page.locator(f"{VIEW} .cv-resize").wait_for()
        g = centre(page.locator(f"{VIEW} .cv-resize"))
        drag(g, (g[0] + 60, g[1] + 40))
        check("a frame resized by its corner", wait_until(lambda: item(fid)["w"] > frame_before["w"] + 40))

        # --- six styles ---
        api.patch(f"{URL}/items/{by_card(alpha)['id']}", json={"fields": {"tone": 3}})
        faults = []
        for style in STYLES:
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_canvas()
            page.locator(f"{VIEW} .cv-zoom-button").click()
            page.locator(".menu[role=menu] .menu-item", has_text="100%").click()
            el(note_id).click()
            found = page.evaluate(UNNAMED, VIEW) + page.evaluate(CONTRAST, f"{VIEW} .cv-items") + page.evaluate(CONTRAST, f"{VIEW} .rel-toolbar")
            el(fid).click(button="right", position={"x": 10, "y": 10})
            found += page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
            page.keyboard.press("Escape")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"cp3_{style}.png"))
            faults += [f"{style}: {f}" for f in found]
        check("all six styles: names and contrast on frames, tinted notes, sized tiles and the menus", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
