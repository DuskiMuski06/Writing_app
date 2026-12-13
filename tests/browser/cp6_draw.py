"""§25 P6 in Edge: drawing on a canvas.

Draw mode (D, the Draw button): the drawing tools, named, with arrow keys in each
group; a pen line (simplified, smooth), a thick highlighter in a colour, a square
with Shift, a dashed arrow, an ellipse added from the keyboard; each one step of
Undo; the eraser takes off what it crosses, in one step; Escape leaves. Out of draw
mode a stroke is selected by its line, moved with Shift+arrows, copied and pasted.
Strokes far off screen aren't drawn. Names and contrast in all six styles. Against
the scratch server on 8765 (never the real data), in a fixture world it makes and
deletes. Placeholder strings only.

Usage: cp6_draw.py [folder for screenshots]"""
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


alpha = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Alpha placeholder"}).json()["id"]
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board one"}).json()["id"]
URL = f"{W}/documents/{canvas}"
api.post(f"{URL}/items", json={"cards": [{"card_id": alpha, "x": 0, "y": 0}]})
api.patch(URL, json={"data": {"view": {"x": 100, "y": 100, "k": 1}, "show_relations": False}})


def items():
    return api.get(URL).json()["data"]["items"]


def strokes():
    return [i for i in items() if i.get("type") == "stroke"]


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

        def surface_box():
            return page.locator(f"{VIEW} .cv-surface").bounding_box()

        def drag(points, shift=False):
            page.mouse.move(*points[0])
            if shift:
                page.keyboard.down("Shift")
            page.mouse.down()
            for pt in points[1:]:
                page.mouse.move(*pt, steps=3)
            page.mouse.up()
            if shift:
                page.keyboard.up("Shift")

        def tool(name):
            page.locator(f"{VIEW} .cv-draw [data-group='tool']", has_text=name).click()

        open_canvas()
        alpha_tile = page.locator(f"{VIEW} .cv-tile[data-card='{alpha}']")
        alpha_tile.focus()
        page.keyboard.press("d")
        bar = page.locator(f"{VIEW} .cv-draw")
        check("D starts drawing: the tools, named, said; the Draw button pressed", bar.count() == 1 and bar.get_attribute("aria-label") == "Drawing"
              and said("Drawing.") and page.locator(f"{VIEW} .rel-toolbar button", has_text="Draw").get_attribute("aria-pressed") == "true")
        groups = [g.get_attribute("aria-label") for g in bar.locator("[role=radiogroup]").all()]
        check("three groups of choices: tool, colour, width (and Dashed)", groups == ["Tool", "Colour", "Width"] and bar.locator(".cv-draw-dash").count() == 1, groups)
        check("the pen is chosen, and focus is on it", page.evaluate("document.activeElement.dataset.value") == "pen")
        page.keyboard.press("ArrowRight")
        check("arrow keys choose along a group, said", page.evaluate("document.activeElement.dataset.value") == "highlighter" and said("Highlighter."))
        page.keyboard.press("ArrowLeft")

        box = surface_box()
        ox, oy = box["x"] + 400, box["y"] + 300
        drag([(ox, oy), (ox + 40, oy + 10), (ox + 80, oy + 40), (ox + 120, oy + 30), (ox + 160, oy + 60)])
        check("a pen line is saved, its points simplified", wait_until(lambda: len(strokes()) == 1) and 2 <= len(strokes()[0]["points"]) <= 40
              and strokes()[0].get("tool", "pen") == "pen", strokes())
        pen_id = strokes()[0]["id"]
        pen_tile = page.locator(f"{VIEW} .cv-stroke[data-id='{pen_id}']")
        check("...drawn as a line, named, said", pen_tile.locator(".cv-stroke-line path").count() == 1
              and pen_tile.get_attribute("aria-label") == "Pen stroke" and said("Drew a pen line"))
        pen_box = strokes()[0]

        tool("Highlighter")
        bar.locator("[data-group='tone'][data-value='3']").click()
        bar.locator("[data-group='width']", has_text="Thick").click()
        drag([(ox, oy + 200), (ox + 100, oy + 205), (ox + 200, oy + 200)])
        check("a thick highlighter in colour 3", wait_until(lambda: len(strokes()) == 2) and strokes()[1]["tool"] == "highlighter"
              and strokes()[1]["width"] == 32 and strokes()[1]["tone"] == 3, strokes()[1:])

        tool("Rectangle")
        bar.locator("[data-group='tone'][data-value='0']").click()
        bar.locator("[data-group='width']", has_text="Medium").click()
        drag([(ox + 300, oy), (ox + 380, oy + 30)], shift=True)
        check("Shift keeps a rectangle square", wait_until(lambda: len(strokes()) == 3) and strokes()[2]["tool"] == "rect"
              and strokes()[2]["w"] == strokes()[2]["h"] == 80, strokes()[2:])

        tool("Arrow")
        bar.locator(".cv-draw-dash").click()
        check("Dashed, said", said("Dashed lines.") and bar.locator(".cv-draw-dash").get_attribute("aria-pressed") == "true")
        drag([(ox + 300, oy + 200), (ox + 450, oy + 250)])
        check("a dashed arrow, its direction kept", wait_until(lambda: len(strokes()) == 4) and strokes()[3]["tool"] == "arrow" and strokes()[3].get("dashed") is True
              and strokes()[3]["points"] == [[0, 0], [150, 50]], strokes()[3:])
        arrow_tile = page.locator(f"{VIEW} .cv-stroke[data-id='{strokes()[3]['id']}']")
        check("...an arrowhead drawn, the line dashed", arrow_tile.locator(".cv-stroke-line path").count() == 2
              and arrow_tile.locator(".cv-stroke-line path").first.get_attribute("stroke-dasharray") is not None)
        bar.locator(".cv-draw-dash").click()

        bar.locator("[data-group='tool']", has_text="Ellipse").focus()
        page.keyboard.press("Enter")
        check("Enter on a shape tool adds it in the middle, focused, said", wait_until(lambda: len(strokes()) == 5) and strokes()[4]["tool"] == "ellipse"
              and said("Drew an ellipse") and page.evaluate("document.activeElement.dataset.stroke") == "ellipse", strokes()[4:])
        page.keyboard.press("Control+z")
        check("Ctrl+Z takes it off", wait_until(lambda: len(strokes()) == 4))
        page.keyboard.press("Control+y")
        check("Ctrl+Y puts it back", wait_until(lambda: len(strokes()) == 5))

        # The eraser: across the pen line and the rectangle, one step.
        tool("Eraser")
        check("the eraser says how it works", said("Drag across strokes to take them off"))
        rect_id = strokes()[2]["id"]
        pen_screen = pen_tile.bounding_box()
        rect_screen = page.locator(f"{VIEW} .cv-stroke[data-id='{rect_id}']").bounding_box()
        drag([(pen_screen["x"] + 2, pen_screen["y"] + 2), (pen_screen["x"] + pen_screen["width"] / 2, pen_screen["y"] + pen_screen["height"] / 2),
              (pen_screen["x"] + pen_screen["width"] - 2, pen_screen["y"] + pen_screen["height"] - 2), (rect_screen["x"] + 1, rect_screen["y"] + 20)])
        check("the eraser takes off the strokes it crossed, and no card", wait_until(lambda: {s["id"] for s in strokes()}.isdisjoint({pen_id, rect_id}))
              and len(strokes()) == 3 and any(i.get("card_id") == alpha for i in items()), [s["tool"] for s in strokes()])
        page.keyboard.press("Control+z")
        check("one Ctrl+Z brings both back", wait_until(lambda: len(strokes()) == 5))
        faults = page.evaluate(UNNAMED, f"{VIEW} .cv-draw") + page.evaluate(CONTRAST, f"{VIEW} .cv-draw")

        bar.locator("[data-group='tool']", has_text="Pen").focus()
        page.keyboard.press("Escape")
        check("Escape leaves draw mode, said", bar.count() == 0 and said("Stopped drawing"))

        # Out of draw mode: a stroke is an item like the others.
        pen = next(s for s in strokes() if s.get("tool", "pen") == "pen")
        pen_tile = page.locator(f"{VIEW} .cv-stroke[data-id='{pen['id']}']")
        page.evaluate("""id => {
            const path = document.querySelector(`.cv-stroke[data-id='${id}'] .cv-stroke-hit path`);
            const len = path.getTotalLength(); const pt = path.getPointAtLength(len / 2);
            const m = path.getScreenCTM(); window.__hit = [pt.x * m.a + m.e, pt.y * m.d + m.f];
        }""", pen["id"])
        hx, hy = page.evaluate("window.__hit")
        page.mouse.click(hx, hy)
        check("a click on its line selects it", wait_until(lambda: page.evaluate("[...worldbuilder.workspace.activePane.view.selected]") == [pen["id"]]))
        pen_tile.focus()
        page.keyboard.press("Shift+ArrowRight")
        check("Shift+arrow moves it", wait_until(lambda: next(s for s in strokes() if s["id"] == pen["id"])["x"] == pen["x"] + 10))
        page.keyboard.press("Control+c")
        page.keyboard.press("Control+v")
        check("copied and pasted", wait_until(lambda: len(strokes()) == 6) and sum(1 for s in strokes() if s.get("tool", "pen") == "pen") == 2)
        check("the summary counts drawings", "6 drawings" in page.locator(f"{VIEW} .cv-summary, {VIEW} .rel-summary").first.inner_text()
              if page.locator(f"{VIEW} .cv-summary, {VIEW} .rel-summary").count() else False,
              page.locator(f"{VIEW}").inner_text()[:300])

        # Far off screen: not drawn.
        page.evaluate("document.activeElement.blur()")  # a focused stroke is always drawn
        page.evaluate("worldbuilder.workspace.activePane.view.setView({x: -20000, y: -20000, k: 1}, {persist: false})")
        check("strokes far off screen aren't drawn", wait_until(lambda: page.locator(f"{VIEW} .cv-stroke.is-culled").count() == 6))
        page.evaluate("worldbuilder.workspace.activePane.view.setView({x: 100, y: 100, k: 1}, {persist: false})")
        check("...and are again when they're back in view", wait_until(lambda: page.locator(f"{VIEW} .cv-stroke.is-culled").count() == 0))

        # --- six styles ---
        for style in STYLES:
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_canvas()
            page.locator(f"{VIEW} .rel-toolbar button", has_text="Draw").click()
            page.wait_for_timeout(150)
            found = page.evaluate(UNNAMED, VIEW) + page.evaluate(CONTRAST, f"{VIEW} .cv-draw") + page.evaluate(CONTRAST, f"{VIEW} .rel-toolbar")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"cp6_{style}.png"))
            page.keyboard.press("Escape")
            faults += [f"{style}: {f}" for f in found]
        check("all six styles: names and contrast on the drawing tools and the strokes", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
