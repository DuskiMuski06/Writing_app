"""Canvas fixes (2026-12-17) in Edge: the middle button, and focus after a removal.

The middle button held and dragged pans: over the board, a card, a note, a frame, a
drawing, a connector, a locked card and the text of a note being written (its editor
stays open), in draw mode and Connect mode; nothing is moved, drawn, selected or
pasted; the view is saved; a middle click alone does nothing.
Removing (Delete, Backspace, Ctrl+X, the toolbar's link, the menu, the eraser, a
redone removal, an empty note left) never focuses another item or moves the view,
even with the first item far off screen; the board has the focus, its keys work, an
arrow goes on from the nearest item, and Undo brings the items back. Against the
scratch server on 8765 (never the real data), in a fixture world it makes and
deletes. Placeholder strings only.

Usage: cp7_panfocus.py"""
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402

BASE = "http://127.0.0.1:8765"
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
first, alpha, beta, gamma = card("First placeholder"), card("Alpha placeholder"), card("Beta placeholder"), card("Gamma placeholder")
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board one"}).json()["id"]
URL = f"{W}/documents/{canvas}"
# The first item added is far off screen: focusing it would move the view.
api.post(f"{URL}/items", json={"cards": [{"card_id": first, "x": -6000, "y": -6000}, {"card_id": alpha, "x": 0, "y": 0},
                                         {"card_id": beta, "x": 250, "y": 0}, {"card_id": gamma, "x": 500, "y": 0}]})
note = api.post(f"{URL}/notes", json={"notes": [{"text": "placeholder words", "x": 0, "y": 130}]}).json()["item_ids"][0]


def items():
    return api.get(URL).json()["data"]["items"]


def by_card(c):
    return next((i for i in items() if i.get("card_id") == c), None)


made = api.post(f"{URL}/items/insert", json={"items": [
    {"type": "frame", "title": "Placeholder frame", "x": 300, "y": 130, "w": 200, "h": 150, "index": 0},
    {"type": "stroke", "tool": "line", "x": 60, "y": 240, "points": [[0, 0], [150, 80]], "width": 8},
    {"type": "connector", "from_id": by_card(beta)["id"], "to_id": by_card(gamma)["id"], "label": "placeholder"}]}).json()["item_ids"]
frame, stroke, conn = made
api.post(f"{URL}/items/lock", json={"ids": [by_card(gamma)["id"]], "locked": True})
HOME = {"x": 150, "y": 150, "k": 1}
api.patch(URL, json={"data": {"view": HOME, "show_relations": False}})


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

        def view():
            return page.evaluate("({...worldbuilder.workspace.activePane.view.view})")

        def home():
            page.evaluate(f"worldbuilder.workspace.activePane.view.setView({HOME})")

        def tile(item_id):
            return page.locator(f"{VIEW} .cv-tile[data-id='{item_id}']")

        def middle(x, y, dx=60, dy=40):
            page.mouse.move(x, y)
            page.mouse.down(button="middle")
            page.mouse.move(x + dx / 2, y + dy / 2, steps=3)
            page.mouse.move(x + dx, y + dy, steps=3)
            page.mouse.up(button="middle")

        def centre(item_id):
            b = tile(item_id).bounding_box()
            return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

        def moved_by(dx, dy):
            v = view()
            return abs(v["x"] - HOME["x"] - dx) < 1 and abs(v["y"] - HOME["y"] - dy) < 1 and v["k"] == 1

        open_canvas()
        tile(stroke).wait_for()
        before = items()
        surface = page.locator(f"{VIEW} .cv-surface").bounding_box()
        empty = (surface["x"] + 40, surface["y"] + 400)  # clear of the toasts and the drawing bar
        places = {"the board": lambda: empty, "a card": lambda: centre(by_card(alpha)["id"]), "a note": lambda: centre(note), "a frame": lambda: centre(frame),
                  "a drawing": lambda: centre(stroke), "a connector": lambda: centre(conn), "a locked card": lambda: centre(by_card(gamma)["id"])}
        for mode in ("", "in draw mode, ", "in Connect mode, "):
            if mode:
                page.locator(f"{VIEW} .rel-toolbar button", has_text="Draw" if "draw" in mode else "Connect").click()
            failed = []
            for name, at in places.items():
                home()
                middle(*at())
                if not moved_by(60, 40):
                    failed.append((name, view()))
            check(f"{mode}the middle button pans over {', '.join(places)}", not failed, failed)
        page.locator(f"{VIEW} .rel-toolbar button", has_text="Connect").click()
        page.wait_for_timeout(300)
        check("...nothing was moved, drawn, joined or selected", items() == before
              and page.evaluate("worldbuilder.workspace.activePane.view.selected.size") == 0)
        check("the view is saved", wait_until(lambda: api.get(URL).json()["data"]["view"] == {"x": 210, "y": 190, "k": 1}), api.get(URL).json()["data"]["view"])
        home()
        page.evaluate("""() => { window.__mid = []; for (const t of ['mousedown', 'auxclick']) window.addEventListener(t, (e) => window.__mid.push([t, e.defaultPrevented])); }""")
        page.mouse.click(*centre(by_card(alpha)["id"]), button="middle")
        check("a middle click alone does nothing, autoscroll and paste off", moved_by(0, 0) and items() == before
              and page.evaluate("window.__mid") == [["mousedown", True], ["auxclick", True]], page.evaluate("window.__mid"))
        page.mouse.move(*empty)
        page.mouse.down(button="middle")
        page.mouse.move(empty[0] + 20, empty[1])
        check("the cursor shows it", page.evaluate(f"getComputedStyle(document.querySelector('{VIEW} .cv-surface')).cursor") == "grabbing")
        page.mouse.up(button="middle")
        check("...until it's let go", page.locator(f"{VIEW} .cv-surface.is-panning").count() == 0)
        home()
        tile(note).dblclick()
        field = page.locator(f"{VIEW} .cv-note-field")
        field.wait_for()
        b = field.bounding_box()
        middle(b["x"] + 20, b["y"] + 10)
        check("over a note being written: it pans, and the editor stays open and focused", moved_by(60, 40)
              and page.evaluate("document.activeElement.classList.contains('cv-note-field')"))
        page.keyboard.press("Escape")
        home()
        page.mouse.move(*empty)
        page.mouse.down()
        page.mouse.move(empty[0] + 30, empty[1] + 30, steps=3)
        page.mouse.up()
        check("the left button still pans the board", moved_by(30, 30))

        # --- removing ---
        ON_BOARD = "document.activeElement?.classList.contains('cv-surface')"
        first_id = by_card(first)["id"]

        def stays(name, act, gone):
            home()
            page.wait_for_timeout(50)
            act()
            went = wait_until(lambda: not {i["id"] for i in items()} & set(gone))
            page.wait_for_timeout(250)
            state = page.evaluate(f"[{ON_BOARD}, document.activeElement?.className, document.activeElement?.dataset?.id, worldbuilder.workspace.activePane.view.selected.size]")
            check(f"{name}: gone, the view where it was, the board focused, nothing picked", went and moved_by(0, 0) and state[0] and state[3] == 0, (went, view(), state))
            page.keyboard.press("Control+z")
            check("...and Ctrl+Z brings it back", wait_until(lambda: set(gone) <= {i["id"] for i in items()}))
            page.wait_for_timeout(150)

        ids = {c: by_card(c)["id"] for c in (alpha, beta, gamma)}

        def select_then(item_id, then):
            def act():
                tile(item_id).click(position={"x": 12, "y": 12})
                then()
            return act

        key = lambda k: (lambda: page.keyboard.press(k))  # noqa: E731
        stays("Delete on a card", select_then(ids[alpha], key("Delete")), [ids[alpha]])
        stays("Backspace on a note", select_then(note, key("Backspace")), [note])
        stays("Delete on a card with a connector", select_then(ids[beta], key("Delete")), [ids[beta], conn])
        stays("Ctrl+X", select_then(ids[alpha], key("Control+x")), [ids[alpha]])
        stays("the toolbar's Remove from canvas", select_then(ids[alpha], lambda: page.locator(f"{VIEW} .rel-summary button", has_text="Remove from canvas").click()), [ids[alpha]])

        def by_menu():
            tile(ids[alpha]).click(button="right")
            page.locator(".menu[role=menu] .menu-item", has_text="Remove from canvas").click()
        stays("the menu's Remove from canvas", by_menu, [ids[alpha]])

        def by_key_focus():
            tile(ids[alpha]).focus()
            page.keyboard.press("ArrowRight")
            page.keyboard.press("ArrowLeft")
            page.keyboard.press("Escape")
            page.keyboard.press("Delete")
        stays("Delete from the keyboard alone", by_key_focus, [ids[alpha]])

        def erase():
            page.locator(f"{VIEW} .rel-toolbar button", has_text="Draw").click()
            page.locator(f"{VIEW} .cv-draw [data-value='eraser']").click()
            x, y = centre(stroke)
            page.mouse.move(x - 30, y + 30)
            page.mouse.down()
            page.mouse.move(x + 30, y - 30, steps=12)
            page.mouse.up()
        home()
        page.wait_for_timeout(50)
        erase()
        check("the eraser: gone, the view where it was, no item focused", wait_until(lambda: stroke not in {i["id"] for i in items()}) and moved_by(0, 0)
              and not page.evaluate("Boolean(document.activeElement?.closest('.cv-tile'))"), (view(), stroke in {i["id"] for i in items()}, page.evaluate("document.activeElement?.outerHTML.slice(0, 200)")))
        page.keyboard.press("Control+z")
        check("...and Ctrl+Z brings it back", wait_until(lambda: stroke in {i["id"] for i in items()}))
        page.locator(f"{VIEW} .cv-draw button", has_text="Done").click()

        # A redone removal, then the keys from the board.
        home()
        tile(ids[alpha]).click(position={"x": 12, "y": 12})
        page.keyboard.press("Delete")
        wait_until(lambda: not by_card(alpha))
        page.wait_for_timeout(100)
        page.keyboard.press("Control+z")
        wait_until(lambda: by_card(alpha))
        page.wait_for_timeout(200)
        page.keyboard.press("Control+y")
        check("a redone removal leaves the view and the focus alone too", wait_until(lambda: not by_card(alpha)) and (page.wait_for_timeout(200) or True)
              and moved_by(0, 0) and page.evaluate(ON_BOARD), view())
        page.keyboard.press("Delete")
        page.wait_for_timeout(200)
        check("Delete again takes nothing more", len(items()) == len(before) - 1)
        page.keyboard.press("ArrowRight")
        near = page.evaluate("document.activeElement?.dataset?.id")
        check("an arrow goes on from the nearest item, not the first added", near and near != first_id and moved_by(0, 0), near)
        check("the board's description is back once it isn't focused", page.locator(f"{VIEW} .cv-surface").get_attribute("aria-describedby"))
        page.keyboard.press("n")
        field.wait_for()
        page.keyboard.press("Escape")
        check("an empty note left: no item focused, the view where it was", (page.wait_for_timeout(200) or True) and page.evaluate(ON_BOARD) and moved_by(0, 0), view())
        page.mouse.click(*empty)
        page.keyboard.press("d")
        check("a click on the board gives it the keys (D draws)", page.locator(f"{VIEW} .cv-draw").count() == 1)
        page.keyboard.press("Escape")

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
