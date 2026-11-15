"""Phase 5 of the maps-performance job in Edge: places, layers, the ruler and the links between maps and
cards, in Ember Tide. In a throwaway world, with the real mouse and keyboard on 256 x 256 maps at zoom 2
(the whole map in view, so the minimap can't swallow a click): the tool row (eighteen tools, P A D T V K,
the side panel opening); a pin (one undo step with its layer, the settings in the panel, a name, a shape,
a colour, a card and a map linked, saved); regions (half-cell corners, Enter, Escape, Backspace, too few
points); a path (width, dashes, its length); a label (its text and size, empty refused); Arrange (click,
Shift and click, a box, a move by whole cells, Delete, a region's points moved, taken away, added); layers
(new, the chosen one takes places, hide, lock, rename, opacity and zoom range, order, delete and undo);
clusters of pins at 25 % and a click that zooms in; the ruler (cells, the map's scale, travel modes, a
path's length with them); a card's "On maps"; Ctrl+K finding a label; a deleted card's links going and
coming back with the restore; nested maps (Up to, a loop refused); the right-click menu of a linked pin;
a pin icon uploaded; names and contrast; no errors. Against the scratch server on 8765 (never the real
data). Placeholder names only.

Usage: map4_links.py <scratch data/worlds> [folder for screenshots]"""
import sys
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

STARTED = time.time()
DATA = Path(sys.argv[1])
SHOTS = Path(sys.argv[2]) if len(sys.argv) > 2 else None
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
api.patch(f"/api/worlds/{world}", json={"style": "ember-tide"}).raise_for_status()
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def made_map(title, side):
    return api.post(f"{W}/maps", json={"title": title, "width": side, "height": side}).json()["id"]


def server_layers(map_id):
    return api.get(f"{W}/maps/{map_id}/overlays").json()["layers"]


def data_on_server(map_id):
    return api.get(f"{W}/documents/{map_id}").json()["data"]


cards = [d for d in api.get(f"{W}/documents").json() if d["kind"] == "card"]
CARD = next(c for c in cards if c["title"] == "Placeholder two")
M1, M2, M3, M4 = made_map("Map 01", 256), made_map("Map 02", 128), made_map("Map 03", 256), made_map("Map 04", 128)

V = "worldbuilder.workspace.activePane.view"
ED = V + ".editor"
P = ED + ".placing"
D = ".pane.is-active .map-details"
SETTLED = """async () => {
  const view = worldbuilder.workspace.activePane.view;
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  for (let i = 0; i < 600; i += 1) {
    if (view.loaded && view.renderer && !view.renderer.pending && !view.renderer.frame && !view.renderer.jobs) break;
    await frame();
  }
  await frame(); await frame();
  return view.loaded && !view.renderer.pending;
}"""
GEO = """() => {
  const view = worldbuilder.workspace.activePane.view;
  const r = view.renderer, b = view.canvas.getBoundingClientRect(), s = window.devicePixelRatio || 1;
  return { left: r.left, top: r.top, zoom: r.zoom, bx: b.left, by: b.top, scale: s };
}"""
CELL = """([x, y]) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer, ctx = view.canvas.getContext('2d');
  return [...ctx.getImageData(r.left + x * r.zoom, r.top + y * r.zoom, 1, 1).data];
}"""
PICTURE = """([x0, y0, x1, y1]) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer, ctx = view.canvas.getContext('2d');
  return Array.from(ctx.getImageData(r.left + x0 * r.zoom, r.top + y0 * r.zoom, (x1 - x0) * r.zoom, (y1 - y0) * r.zoom).data);
}"""
# A 3 x 3 patch of canvas pixels at a cell place's middle (a pin's fill), as [r, g, b, a, …].
PATCH = """([x, y]) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer, ctx = view.canvas.getContext('2d');
  return Array.from(ctx.getImageData(Math.round(r.left + x * r.zoom) - 1, Math.round(r.top + y * r.zoom) - 1, 3, 3).data);
}"""
CENTRED = """([x, y]) => {
  const v = worldbuilder.workspace.activePane.view, r = v.renderer;
  return { dx: r.left + x * r.zoom - v.canvas.width / 2, dy: r.top + y * r.zoom - v.canvas.height / 2, w: v.canvas.width, h: v.canvas.height, zoom: r.zoom };
}"""

errors = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "beforeunload" not in m.text else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-item")
        page.evaluate("localStorage.clear()")
        page.reload()
        page.wait_for_selector(".doc-item")

        # --- helpers over the page ---
        ev = lambda expr: page.evaluate(expr)  # noqa: E731
        settled = lambda: page.evaluate(SETTLED)  # noqa: E731

        def geo():
            return page.evaluate(GEO)

        def cm(x, y):
            """The screen point of the middle of cell (x, y)."""
            g = geo()
            return (g["bx"] + (g["left"] + (x + 0.5) * g["zoom"]) / g["scale"], g["by"] + (g["top"] + (y + 0.5) * g["zoom"]) / g["scale"])

        def at(x, y):
            """The screen point of the exact cell place (x, y) (a corner of a cell is a whole number)."""
            g = geo()
            return (g["bx"] + (g["left"] + x * g["zoom"]) / g["scale"], g["by"] + (g["top"] + y * g["zoom"]) / g["scale"])

        def calm():
            page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))))")

        def focus_map():
            ev(f"{V}.canvas.focus()")

        def press(*keys):
            focus_map()
            for key in keys:
                page.keyboard.press(key)
            calm()

        spot = {"at": None, "t": 0.0}

        def spaced(x, y):
            """A click on the spot of the last one within 450 ms is a double-click: wait that out."""
            if spot["at"] == (x, y):
                wait = 0.55 - (time.time() - spot["t"])
                if wait > 0:
                    time.sleep(wait)
            spot["at"], spot["t"] = (x, y), time.time()

        def click(x, y):
            spaced(x, y)
            page.mouse.click(*cm(x, y))
            calm()

        def modified_click(modifier, x, y):
            page.keyboard.down(modifier)
            click(x, y)
            page.keyboard.up(modifier)

        def drag(start, end, steps=6):
            spaced(*start)
            page.mouse.move(*cm(*start))
            page.mouse.down()
            page.mouse.move(*cm(*end), steps=steps)
            page.mouse.up()
            calm()

        def saved():
            page.wait_for_function(f"!{ED}.unsaved && {ED}.status === 'saved'", timeout=8000)

        def layers():
            return ev(f"{P}.layers")

        def items(kind):
            return [i for layer in layers() for i in layer[kind]]

        def steps():
            return ev(f"{ED}.undo.done.length")

        def selected():
            return ev(f"[...{P}.selected]")

        def announced():
            return ev("document.getElementById('announcer').textContent")

        def says(word):
            """Whether the live region comes to say `word` (it is filled a moment after the action)."""
            try:
                page.wait_for_function(f"document.getElementById('announcer').textContent.includes({word!r})", timeout=2000)
                return True
            except Exception:  # noqa: BLE001
                return False

        def pixel(x, y):
            return tuple(page.evaluate(CELL, [x, y])[:3])

        def picture(box):
            return page.evaluate(PICTURE, box)

        def changed(a, b, tolerance=8):
            """How many pixels differ by more than `tolerance` in a channel (an antialiased edge may move a level)."""
            return sum(1 for i in range(0, len(a), 4) if max(abs(a[i + k] - b[i + k]) for k in range(3)) > tolerance)

        def view_to(x, y, zoom):
            ev(f"{V}.renderer.centreOn({x}, {y}, {zoom})")
            settled()
            calm()

        def open_map(map_id, side=True, size=256):
            page.evaluate(f"worldbuilder.workspace.open('map', '{map_id}', {{ focus: true }})")
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{map_id}' && {V}?.loaded && {V}.editing", timeout=20000)
            if side:
                ev(f"{V}.showSide(true)")
            view_to(size / 2, size / 2, 2)

        def reset(map_id, side=True, size=256):
            """One pane, with this map in it."""
            for _ in range(8):
                n = ev("worldbuilder.workspace.panes.length")
                if n <= 1:
                    break
                page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.panes.at(-1))")
                page.wait_for_function(f"worldbuilder.workspace.panes.length === {n - 1}", timeout=8000)
            open_map(map_id, side, size)

        def dialog():
            return page.locator("dialog.dialog")

        def submit_dialog():
            page.locator("dialog.dialog button[type=submit]").click()
            page.wait_for_selector("dialog.dialog", state="detached", timeout=6000)
            calm()

        def menu_item(text):
            page.locator("[role=menu] [role=menuitem]", has_text=text).click()

        def commit(locator, value):
            locator.fill(value)
            locator.dispatch_event("change")

        def layer_button(label):
            return page.locator(f".pane.is-active button[aria-label='{label}']")

        def layer_names():
            return [layer["name"] for layer in layers()]

        def centred(x, y):
            c = page.evaluate(CENTRED, [x, y])
            return abs(c["dx"]) <= 0.1 * c["w"] + 6 and abs(c["dy"]) <= 0.1 * c["h"] + 6, c

        # =========================================================== Map 01
        try:
            open_map(M1, side=False)
            side_button = page.locator(".pane.is-active .rel-toolbar button:has-text('Layers')").first
        except Exception as exc:  # noqa: BLE001
            check('Map 01' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 1. the tool row
        try:
            names = page.locator(".pane.is-active .map-tool-group button").all_text_contents()
            check("the tool row has 18 named tools, ending Pin, Region, Path, Label, Arrange, Ruler",
                  len(names) == 18 and names[-6:] == ["Pin", "Region", "Path", "Label", "Arrange", "Ruler"], str(names))
            check("the side panel is closed at first (Layers button aria-expanded false)", side_button.get_attribute("aria-expanded") == "false")
            picked = []
            for key, tool, label in (("p", "pin", "Pin"), ("a", "region", "Region"), ("d", "path", "Path"), ("t", "label", "Label"),
                                     ("v", "arrange", "Arrange"), ("k", "ruler", "Ruler")):
                ev(f"{V}.showSide(false)")
                press(key)
                pressed = page.locator(".pane.is-active .map-tool-group button[aria-pressed=true]").all_text_contents()
                picked.append((ev(f"{ED}.tool") == tool and pressed == [label] and side_button.get_attribute("aria-expanded") == "true"
                               and page.locator(".pane.is-active .map-side").is_visible(), key, ev(f"{ED}.tool"), pressed))
            check("P A D T V K pick Pin, Region, Path, Label, Arrange, Ruler (the button shows it), and each opens the side panel",
                  all(p_[0] for p_ in picked), str(picked))
            press("p")
            view_to(128, 128, 2)
        except Exception as exc:  # noqa: BLE001
            check('1. the tool row' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 2. a pin
        try:
            before = steps()
            click(40, 40)
            placed = layers()
            check("a click with the Pin tool puts a pin in the middle of its cell on a new Layer 1",
                  len(placed) == 1 and placed[0]["name"] == "Layer 1" and len(placed[0]["pins"]) == 1
                  and (placed[0]["pins"][0]["x"], placed[0]["pins"][0]["y"]) == (40.5, 40.5), str(placed))
            check("... as one undo step, and the panel shows the pin's settings",
                  steps() == before + 1 and page.locator(f"{D} h3").first.text_content() == "Pin on Layer 1"
                  and page.locator(D).get_by_label("Name", exact=True).is_visible() and page.locator(D).get_by_label("Shape or icon", exact=True).is_visible()
                  and page.locator(D).get_by_label("Colour", exact=True).is_visible() and page.locator(D).get_by_label("Link to a card", exact=True).is_visible()
                  and page.locator(D).get_by_label("Map it opens", exact=True).is_visible(), f"{steps()} vs {before}")
            press("Control+z")
            gone = (len(layers()), steps())
            press("Control+y")
            back = layers()
            check("Ctrl+Z takes the pin and its layer away together, and Ctrl+Y brings both back",
                  gone == (0, before) and len(back) == 1 and len(back[0]["pins"]) == 1 and back[0]["name"] == "Layer 1", f"{gone} {back}")
            press("v")
            click(40, 40)
            check("Arrange and a click on the pin chooses it", len(selected()) == 1 and selected()[0] == items("pins")[0]["id"])
            commit(page.locator(D).get_by_label("Name", exact=True), "Pin 1")
            page.locator(D).get_by_label("Shape or icon", exact=True).select_option("star")
            commit(page.locator(D).get_by_label("Colour", exact=True), "#cc2244")
            page.locator(D).get_by_label("Map it opens", exact=True).select_option(M2)
            combo = page.locator(D).get_by_label("Link to a card", exact=True)
            combo.fill("Placeholder two")
            page.locator(f"{D} .cp-list [role=option]", has_text="Placeholder two").click()
            calm()
            at_once = page.locator(f"{D} .map-link .ref").all_text_contents()
            check("right after the card is picked, the panel shows it (with focus on it), not the box to choose one",
                  len(at_once) == 1 and "Placeholder two" in at_once[0]
                  and page.evaluate("document.activeElement?.matches('.map-link .ref')"), str(at_once))
            saved()
            pin = server_layers(M1)[0]["pins"][0]
            check("name, shape (Star), colour, card (by its full title) and map are saved on the server",
                  (pin["name"], pin["icon"], pin["color"].lower(), pin["card_id"], pin["map_id"]) == ("Pin 1", "star", "#cc2244", CARD["id"], M2), str(pin))
            PIN = pin["id"]
            press("Escape")
            click(40, 40)
            shown = page.locator(f"{D} .map-link .ref").all_text_contents()
            check("the panel shows the linked card's title with an Unlink button once the pin is chosen again",
                  len(shown) == 1 and "Placeholder two" in shown[0] and page.locator(f"{D} button", has_text="Unlink").count() == 1, str(shown))
        except Exception as exc:  # noqa: BLE001
            check('2. a pin' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 3. regions
        try:
            press("a")
            before = steps()
            for x, y in ((60, 60), (100, 60), (100, 100), (60, 100)):
                click(x, y)
            drafted = ev(f"{P}.draft && {P}.draft.points.length")
            press("Enter")
            regions = items("regions")
            want = [[60.5, 60.5], [100.5, 60.5], [100.5, 100.5], [60.5, 100.5]]
            check("four clicks and Enter make a region of those four corners (a click lands on a half cell: a cell's middle is x.5)",
                  drafted == 4 and len(regions) == 1 and regions[0]["points"] == want and ev(f"{P}.draft") is None and steps() == before + 1, f"{drafted} {regions}")
            before = steps()
            click(120, 60)
            click(135, 75)
            press("Escape")
            check("Escape cancels a region being drawn: no draft, no region, no undo step",
                  ev(f"{P}.draft") is None and len(items("regions")) == 1 and steps() == before)
            for x, y in ((150, 150), (170, 150), (170, 170)):
                click(x, y)
            press("Backspace")
            remaining = ev(f"{P}.draft.points.length")
            click(150, 170)
            press("Enter")
            regions = items("regions")
            check("Backspace takes the last corner back (three become two), and Enter draws the region from what is left",
                  remaining == 2 and len(regions) == 2 and regions[1]["points"] == [[150.5, 150.5], [170.5, 150.5], [150.5, 170.5]], f"{remaining} {regions[1:]}")
            before = steps()
            click(200, 200)
            click(215, 200)
            press("Enter")
            check("fewer than three points and Enter make nothing", ev(f"{P}.draft") is None and len(items("regions")) == 2 and steps() == before)
        except Exception as exc:  # noqa: BLE001
            check('3. regions' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 4. a path
        try:
            press("d")
            for x, y in ((20, 150), (80, 150)):
                page.mouse.click(*at(x, y))
                calm()
            page.mouse.dblclick(*at(80, 200))
            calm()
            paths = items("paths")
            check("points and a double-click on the last make a path (whole-number points from clicks on cell corners)",
                  len(paths) == 1 and paths[0]["points"] == [[20, 150], [80, 150], [80, 200]] and ev(f"{P}.draft") is None, str(paths))
            width = page.locator(D).get_by_label("Width, in pixels", exact=True)
            commit(width, "5")
            page.locator(D).get_by_label("Line", exact=True).select_option("dashed")
            calm()
            path = items("paths")[0]
            readout = page.locator(f"{D} .map-ruler-length").text_content()
            check("the path's width (5) and style (dashed) are set, and the panel's length (110 cells) matches the polyline: 60 + 50",
                  path["width"] == 5 and path["style"] == "dashed" and readout == "Length: 110 cells", f"{path} {readout}")
        except Exception as exc:  # noqa: BLE001
            check('4. a path' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 5. a label
        try:
            press("t")
            page.mouse.click(*cm(150, 50))
            page.wait_for_selector("dialog.dialog")
            dialog().locator("button[type=submit]").click()
            calm()
            still_open = dialog().is_visible() and len(items("labels")) == 0
            dialog().locator("input[name=text]").fill("   ")
            dialog().locator("button[type=submit]").click()
            page.wait_for_function("document.querySelector('dialog.dialog .form-error')?.textContent.length > 0", timeout=4000)
            error_text = dialog().locator(".form-error").text_content()
            check("a label with no text (or only spaces) is refused: the dialog stays open, with a message, and nothing is placed",
                  still_open and dialog().is_visible() and "needs some text" in error_text and len(items("labels")) == 0, f"{still_open} {error_text}")
            dialog().locator("input[name=text]").fill("Label A")
            dialog().locator("select").select_option("large")
            submit_dialog()
            label = items("labels")[0] if items("labels") else {}
            check("a label with its text and size (Large) is placed in the middle of the cell",
                  (label.get("text"), label.get("size"), label.get("x"), label.get("y")) == ("Label A", "large", 150.5, 50.5), str(label))
            LABEL_ID = label.get("id")
        except Exception as exc:  # noqa: BLE001
            check('5. a label' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 6. Arrange
        try:
            press("v")
            press("Escape")
            click(80, 80)
            one = selected()
            check("a click inside a region chooses it", one == [items("regions")[0]["id"]], str(one))
            modified_click("Shift", 40, 40)
            check("Shift and click adds the pin to the choice", len(selected()) == 2, str(selected()))
            press("Escape")
            drag((30, 30), (110, 110))
            both = set(selected())
            check("dragging a box round the pin and the whole region chooses those two (not the rest)",
                  both == {items("pins")[0]["id"], items("regions")[0]["id"]}, str(both))
            before = steps()
            drag((80, 80), (87, 83))
            moved_pin, moved_region = items("pins")[0], items("regions")[0]
            check("dragging a chosen place moves every chosen place by whole cells, as one undo step (pin to 47.5, 43.5; region corner to 67.5, 63.5)",
                  (moved_pin["x"], moved_pin["y"]) == (47.5, 43.5) and moved_region["points"][0] == [67.5, 63.5] and steps() == before + 1,
                  f"{moved_pin} {moved_region['points'][0]} {steps()} vs {before}")
            press("Control+z")
            undone = (items("pins")[0]["x"], items("regions")[0]["points"][0])
            press("Control+y")
            redone = (items("pins")[0]["x"], items("regions")[0]["points"][0])
            press("Control+z")
            check("Ctrl+Z puts them back and Ctrl+Y moves them again", undone == (40.5, [60.5, 60.5]) and redone == (47.5, [67.5, 63.5])
                  and items("pins")[0]["x"] == 40.5, f"{undone} {redone}")
            press("Escape")
            click(155, 155)
            triangle = selected()
            press("Delete")
            removed = len(items("regions"))
            press("Control+z")
            check("Delete takes the chosen region away (and Ctrl+Z gives it back)",
                  len(triangle) == 1 and removed == 1 and len(items("regions")) == 2, f"{triangle} {removed}")
            press("Escape")
            click(80, 80)
            before = steps()
            drag((60, 60), (55, 55))
            corner = items("regions")[0]["points"]
            check("dragging a chosen region's corner moves just that point (to the half cell 55.5, 55.5), as one undo step",
                  corner[0] == [55.5, 55.5] and len(corner) == 4 and steps() == before + 1, f"{corner} {steps()} vs {before}")
            modified_click("Alt", 100, 60)
            after_alt = items("regions")[0]["points"]
            check("Alt and click on a corner takes it away (four points become three)", len(after_alt) == 3 and [100.5, 60.5] not in after_alt, str(after_alt))
            modified_click("Alt", 100, 100)
            check("... and not below three points (it says so)",
                  len(items("regions")[0]["points"]) == 3 and says("3 points"), f"{items('regions')[0]['points']} {announced()}")
            page.wait_for_timeout(600)
            page.mouse.dblclick(*cm(80, 100))
            calm()
            grown = items("regions")[0]["points"]
            check("a double-click on a chosen region's edge adds a point there (80.5, 100.5, between its neighbours)",
                  len(grown) == 4 and grown[2] == [80.5, 100.5], str(grown))
            press("Escape")
            saved()
            mine = server_layers(M1)[0]
            check("the layer on the server holds one pin, two regions, a path and a label",
                  (len(mine["pins"]), len(mine["regions"]), len(mine["paths"]), len(mine["labels"])) == (1, 2, 1, 1), str(mine))
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map4_places.png"))
        except Exception as exc:  # noqa: BLE001
            check('6. Arrange' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 9. the ruler
        try:
            press("k")
            page.mouse.click(*at(20, 20))
            calm()
            page.mouse.dblclick(*at(120, 20))
            calm()
            ruler = page.locator(".pane.is-active .map-ruler .map-ruler-length").text_content()
            check("the Ruler tool: two points and a double-click read '100 cells'", ruler == "100 cells", ruler)
            page.locator(".pane.is-active .map-ruler button", has_text="Set the map's scale from this line").click()
            dialog().locator("input[type=number]").fill("50")
            submit_dialog()
            after_scale = page.locator(".pane.is-active .map-ruler .map-ruler-length").text_content()
            scale = data_on_server(M1).get("scale")
            check("Set the map's scale from this line (50 km) makes the readout '100 cells · 50 km' and saves data.scale",
                  after_scale == "100 cells · 50 km" and scale and (scale["cells"], scale["distance"], scale["unit"]) == (100, 50, "km"), f"{after_scale} {scale}")
            page.locator(".pane.is-active .map-ruler button", has_text="Travel modes").click()
            dialog().get_by_role("button", name="Add a travel mode").click()
            dialog().get_by_label("Travel mode 1: name", exact=True).fill("Mode A")
            dialog().get_by_label("Travel mode 1: distance", exact=True).fill("25")
            submit_dialog()
            times = page.locator(".pane.is-active .map-ruler .map-ruler-times li").all_text_contents()
            travel = api.get(f"{W}/map-library/travel").json()["modes"]
            check("Travel modes: Mode A at 25 km a day is listed on the ruler (2 days for 50 km) and is in the world's travel modes",
                  times == ["Mode A: 2 days"] and len(travel) == 1 and (travel[0]["name"], travel[0]["distance"], travel[0]["unit"], travel[0]["per"]) == ("Mode A", 25, "km", "day"),
                  f"{times} {travel}")
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map4_ruler.png"))
            press("v")
            click(50, 150)
            path_words = page.locator(f"{D} .map-ruler-length").text_content()
            path_times = page.locator(f"{D} .map-ruler-times li").all_text_contents()
            check("a chosen path's length uses the scale and the travel modes: 110 cells · 55 km, Mode A 2.2 days",
                  path_words == "Length: 110 cells · 55 km" and path_times == ["Mode A: 2.2 days"], f"{path_words} {path_times}")
            press("Escape")
            saved()
        except Exception as exc:  # noqa: BLE001
            check('9. the ruler' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 10. a card's "On maps"
        try:
            reset(M2, size=128)
            page.evaluate(f"worldbuilder.workspace.open('card', '{CARD['id']}', {{ beside: true, focus: true }})")
            section = ".pane.is-active section.backlinks:has(h3:has-text('On maps'))"
            page.wait_for_selector(f"{section} li", timeout=10000)
            entries = page.locator(f"{section} li").all_text_contents()
            check("the linked card's 'On maps' lists Map 01 and 'Pin · Pin 1' (and only the pin)",
                  len(entries) == 1 and "Map 01" in entries[0] and "Pin · Pin 1" in entries[0], str(entries))
            page.locator(f"{section} li button.ref").click()
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{M1}' && {V}?.loaded", timeout=15000)
            page.wait_for_function(f"{P}.selected.has('{PIN}')", timeout=6000)
            settled()
            ok, where = centred(40.5, 40.5)
            check("clicking it opens Map 01 with the pin chosen, the side panel open and the pin in the middle of the view",
                  ok and ev(f"!{P}.panel.hidden") and ev(f"{V}.renderer.zoom") >= 2, str(where))
        except Exception as exc:  # noqa: BLE001
            check('10. a card\'s "On maps"' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 11. Ctrl+K finds a label
        try:
            reset(M2, size=128)
            page.keyboard.press("Control+k")
            page.wait_for_selector("dialog.search-palette .sp-input")
            chip = page.locator("dialog.search-palette button.sp-kind[data-kind=mapitem]")
            chip_ok = chip.count() == 1 and "Map places" in chip.text_content()
            page.keyboard.type("Label A")
            page.wait_for_selector("dialog.search-palette [role=option]:has-text('Label A')", timeout=6000)
            options = page.locator("dialog.search-palette [role=option]", has_text="Label A")
            check("Ctrl+K has a 'Map places' chip, and typing the label's text gives a result for it", chip_ok and options.count() >= 1,
                  f"{chip_ok} {page.locator('dialog.search-palette [role=option]').all_text_contents()}")
            options.first.click()
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{M1}' && {V}?.loaded", timeout=15000)
            page.wait_for_function(f"{P}.selected.has('{LABEL_ID}')", timeout=6000)
            settled()
            ok, where = centred(150.5, 50.5)
            check("choosing it opens Map 01 centred on the label, which is chosen", ok, str(where))
        except Exception as exc:  # noqa: BLE001
            check('11. Ctrl+K finds a label' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 12. a deleted card
        try:
            saved()
            gone = api.delete(f"{W}/cards/{CARD['id']}")
            entry = gone.json().get("trash") if gone.status_code == 200 else None
            unlinked = server_layers(M1)[0]["pins"][0]
            check("deleting the linked card (to the trash) leaves the pin with its name and no card_id on the server",
                  entry and unlinked["name"] == "Pin 1" and unlinked["card_id"] == "" and unlinked["map_id"] == M2, f"{gone.status_code} {gone.text[:120]} {unlinked}")
            restored = api.post(f"{W}/trash/{entry}/restore") if entry else None
            relinked = server_layers(M1)[0]["pins"][0]
            check("restoring the card from the trash links the pin to it again",
                  restored is not None and restored.status_code == 200 and relinked["card_id"] == CARD["id"] and relinked["name"] == "Pin 1",
                  f"{restored.status_code if restored is not None else None} {relinked}")
            page.reload()
            page.wait_for_selector(".doc-item")
        except Exception as exc:  # noqa: BLE001
            check('12. a deleted card' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 14. the right-click menu of a linked pin
        try:
            reset(M1)
            page.mouse.click(*cm(40, 40), button="right")
            page.wait_for_selector("[role=menu] [role=menuitem]")
            menu = page.locator("[role=menu] [role=menuitem]").all_text_contents()
            check("right-click on the pin linked to a card: a menu with Open card beside and Open card here, and the card's own items",
                  any("Open card beside" in m for m in menu) and any("Open card here" in m for m in menu) and len(menu) > 3 and any("Open map beside" in m for m in menu), str(menu))
            menu_item("Open card beside")
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'card:{CARD['id']}' && worldbuilder.workspace.panes.length === 2", timeout=8000)
            check("choosing Open card beside opens the card in a pane beside the map", True)
        except Exception as exc:  # noqa: BLE001
            check('14. the right-click menu of a linked pin' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 15. a pin icon
        try:
            reset(M1)
            press("v")
            click(40, 40)
            with tempfile.TemporaryDirectory() as folder:
                png = Path(folder) / "icon.png"
                Image.new("RGBA", (16, 16), (200, 30, 30, 255)).save(png)
                page.locator(f"{D} button[aria-label='Pin icons']").click()
                menu_item("Upload an icon")
                dialog().locator("input[type=file]").set_input_files(str(png))
                dialog().locator("input[name=name]").fill("Icon A")
                submit_dialog()
            listed = api.get(f"{W}/map-library/pin-icons").json()["icons"]
            icon = next((i for i in listed if i["name"] == "Icon A"), None)
            page.wait_for_function(f"{P}.layers[0].pins[0].icon !== 'star'", timeout=4000)
            used = items("pins")[0]["icon"]
            deadline = time.time() + 3
            coloured = pixel(40.5, 40.5)
            while time.time() < deadline and max(abs(a - b) for a, b in zip(coloured, (200, 30, 30))) > 12:
                page.wait_for_timeout(100)
                coloured = pixel(40.5, 40.5)
            check("a 16 x 16 PNG uploaded through Pin icons is listed by the server as 'Icon A', the pin uses it, and draws its colours",
                  icon and used == icon["id"] and max(abs(a - b) for a, b in zip(coloured, (200, 30, 30))) <= 12, f"{listed} {used} {coloured}")
            saved()
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map4_icon.png"))
        except Exception as exc:  # noqa: BLE001
            check('15. a pin icon' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 16. names and contrast
        try:
            found_pin = page.evaluate(UNNAMED, ".pane.is-active") + page.evaluate(CONTRAST, ".pane.is-active")
            check("names and contrast in the active pane with the side panel showing a pin's settings",
                  not found_pin and page.locator(f"{D} h3").first.text_content() == "Pin on Layer 1", "; ".join(map(str, found_pin[:4])))
            press("k")
            page.mouse.click(*at(20, 230))
            calm()
            page.mouse.dblclick(*at(100, 230))
            calm()
            found_ruler = page.evaluate(UNNAMED, ".pane.is-active") + page.evaluate(CONTRAST, ".pane.is-active")
            check("... and with the ruler's panel (a line, the scale, the travel mode)",
                  not found_ruler and page.locator(".pane.is-active .map-ruler").is_visible() and page.locator(".pane.is-active .map-ruler-times li").count() == 1,
                  "; ".join(map(str, found_ruler[:4])))
        except Exception as exc:  # noqa: BLE001
            check('16. names and contrast' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # =========================================================== Map 03: layers
        try:
            reset(M3)
            press("p")
            add = page.locator(".pane.is-active .map-side-head button", has_text="New layer")
            add.click()
            add.click()
            calm()
            check("New layer adds Layer 1 and Layer 2, the newest chosen", layer_names() == ["Layer 1", "Layer 2"] and ev(f"{P}.active") == layers()[1]["id"], str(layer_names()))
            press("p")
            click(40, 40)
            page.locator(".pane.is-active .map-layer-name", has_text="Layer 1").click()
            press("p")
            click(100, 40)
            lay = layers()
            check("new places go on the chosen layer: the first pin on Layer 2, the second on Layer 1 (clicked in the list)",
                  (len(lay[0]["pins"]), len(lay[1]["pins"])) == (1, 1) and lay[1]["pins"][0]["x"] == 40.5 and lay[0]["pins"][0]["x"] == 100.5, str(lay))
            layer_button("Actions for Layer 1").click()
            menu_item("Rename")
            dialog().locator("input[name=name]").fill("Layer A")
            submit_dialog()
            check("Actions → Rename… names the layer: Layer A", layer_names() == ["Layer A", "Layer 2"], str(layer_names()))
            press("v")
            press("Escape")
            shown_hash = page.evaluate(PATCH, [40.5, 40.5])
            layer_button("Hide Layer 2").click()
            calm()
            hidden_hash = page.evaluate(PATCH, [40.5, 40.5])
            click(40, 40)
            not_chosen = selected()
            layer_button("Show Layer 2").click()
            calm()
            back_hash = page.evaluate(PATCH, [40.5, 40.5])
            click(40, 40)
            chosen_again = len(selected())
            press("Escape")
            check("Hide: the layer's pin is not drawn (its middle shows the ground, and the pin again with Show) and Arrange can't choose it",
                  changed(shown_hash, hidden_hash) >= 5 and changed(shown_hash, back_hash) == 0 and not_chosen == [] and chosen_again == 1, f"{changed(shown_hash, hidden_hash)} {changed(shown_hash, back_hash)} {not_chosen} {chosen_again}")
            click(100, 40)
            layer_button("Lock Layer A").click()
            calm()
            hint = page.locator(f"{D} .form-hint").all_text_contents()
            check("Lock with its pin chosen: the panel says the layer is locked and its fields and Remove are disabled",
                  any("locked" in t for t in hint) and page.locator(D).get_by_label("Name", exact=True).is_disabled()
                  and page.locator(f"{D} button", has_text="Remove this pin").is_disabled(), str(hint))
            press("Escape")
            click(100, 40)
            none_chosen = selected()
            drag((100, 40), (110, 50))
            stays = items("pins")
            pin_b = next(i for layer in layers() if layer["name"] == "Layer A" for i in layer["pins"])
            page.locator(".pane.is-active .map-layer-name", has_text="Layer A").click()
            press("p")
            pins_before = sum(len(layer["pins"]) for layer in layers())
            click(150, 40)
            check("a locked layer's place can't be chosen or dragged, and a pin placed with it chosen is refused (it says so)",
                  none_chosen == [] and pin_b["x"] == 100.5 and sum(len(layer["pins"]) for layer in layers()) == pins_before and says("locked"),
                  f"{none_chosen} {pin_b} {announced()}")
            layer_button("Unlock Layer A").click()
            calm()
            layer_button("Actions for Layer 2").click()
            menu_item("Opacity and zoom range")
            dialog().locator("input[type=range]").fill("50")
            dialog().get_by_label("Shown from zoom", exact=True).select_option("4")
            submit_dialog()
            two = layers()[1]
            at_two = (pixel(40.5, 40.5) == pixel(20.5, 20.5), ev(f"!!{P}.hit(40.5, 40.5)"))
            view_to(40.5, 40.5, 4)
            at_four = (pixel(40.5, 40.5) != pixel(35.5, 35.5), ev(f"!!{P}.hit(40.5, 40.5)"))
            view_to(128, 128, 2)
            check("Opacity 50 % and Shown from zoom 400 %: saved in the layer; not drawn (nor found) at 200 %, drawn (and found) at 400 %",
                  two["opacity"] == 0.5 and two["min_zoom"] == 4 and at_two == (True, False) and at_four == (True, True)
                  and "400%" in page.locator(".pane.is-active .map-layer-range").first.text_content(), f"{two['opacity']} {two['min_zoom']} {at_two} {at_four}")
            saved()
            layer_button("Actions for Layer A").click()
            menu_item("Move up")
            names_up = layer_names()
            saved()
            server_up = [layer["name"] for layer in server_layers(M3)]
            layer_button("Actions for Layer A").click()
            menu_item("Move down")
            names_down = layer_names()
            saved()
            server_down = [layer["name"] for layer in server_layers(M3)]
            check("Move up and Move down change the order, here and on the server",
                  names_up == ["Layer 2", "Layer A"] and server_up == names_up and names_down == ["Layer A", "Layer 2"] and server_down == names_down,
                  f"{names_up} {server_up} {names_down} {server_down}")
            before = steps()
            layer_button("Actions for Layer 2").click()
            menu_item("Delete layer")
            dialog().locator("button.danger").click()
            page.wait_for_selector("dialog.dialog", state="detached")
            calm()
            after_delete = layer_names()
            saved()
            server_deleted = [layer["name"] for layer in server_layers(M3)]
            press("Control+z")
            restored_layers = layers()
            saved()
            server_back = [(layer["name"], len(layer["pins"])) for layer in server_layers(M3)]
            check("Delete layer (after the confirmation) removes it here and on the server, one Ctrl+Z brings it back with its pin (and its zoom range), also on the server",
                  after_delete == ["Layer A"] and server_deleted == ["Layer A"] and [l["name"] for l in restored_layers] == ["Layer A", "Layer 2"]
                  and len(restored_layers[1]["pins"]) == 1 and restored_layers[1]["min_zoom"] == 4 and server_back == [("Layer A", 1), ("Layer 2", 1)]
                  and steps() == before,
                  f"{after_delete} {server_deleted} {restored_layers} {server_back}")
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map4_layers.png"))
        except Exception as exc:  # noqa: BLE001
            check('Map 03: layers' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # =========================================================== Map 04: clusters
        try:
            reset(M4, size=128)
            press("p")
            for x, y in ((60, 60), (62, 60), (64, 60), (60, 62), (62, 62), (64, 62)):
                click(x, y)
            view_to(64, 64, 0.25)
            clusters = ev(f"{P}.clusters.map((c) => c.pins.length)")
            check("six pins a few cells apart at 25 % are drawn as one cluster of 6", clusters == [6], str(clusters))
            press("v")
            c = ev(f"({{ x: {P}.clusters[0].x, y: {P}.clusters[0].y }})")
            g = geo()
            page.mouse.click(g["bx"] + c["x"] / g["scale"], g["by"] + c["y"] / g["scale"])
            calm()
            zoom_after = ev(f"{V}.renderer.zoom")
            check("Arrange and a click on the cluster's badge zooms in (25 % to 100 %)", zoom_after == 1, str(zoom_after))
            saved()
        except Exception as exc:  # noqa: BLE001
            check('Map 04: clusters' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # =========================================================== nested maps
        try:
            reset(M2, side=False, size=128)
            page.locator(".pane.is-active button[aria-label='More actions']").click()
            menu_item("Parent map")
            dialog().locator("select[name=parent_map_id]").select_option(label="Map 01")
            submit_dialog()
            up = page.locator(".pane.is-active .rel-toolbar button[aria-label='Up to Map 01']")
            up.wait_for(state="visible", timeout=5000)
            check("Parent map… Map 01 on Map 02: its toolbar shows 'Up to Map 01', and the server has it",
                  up.is_visible() and data_on_server(M2).get("parent_map_id") == M1, str(data_on_server(M2).get("parent_map_id")))
            up.click()
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{M1}' && {V}?.loaded", timeout=10000)
            check("clicking it opens Map 01", True)
            page.locator(".pane.is-active button[aria-label='More actions']").click()
            menu_item("Parent map")
            dialog().locator("select[name=parent_map_id]").select_option(label="Map 02")
            dialog().locator("button[type=submit]").click()
            page.wait_for_function("document.querySelector('dialog.dialog .form-error')?.textContent.length > 0", timeout=6000)
            loop_text = dialog().locator(".form-error").text_content()
            dialog().locator("button", has_text="Cancel").click()
            page.wait_for_selector("dialog.dialog", state="detached")
            check("setting Map 01's parent to Map 02 is refused in the dialog with the server's words (a loop), and nothing is saved",
                  "inside itself" in loop_text and not data_on_server(M1).get("parent_map_id"), f"{loop_text} {data_on_server(M1).get('parent_map_id')}")
        except Exception as exc:  # noqa: BLE001
            check('nested maps' + ' stopped on an error', False, repr(exc)[:400])
            page.keyboard.press('Escape')

        # 17. errors
        errors = [e for e in errors if "status of 409" not in e and "status of 422" not in e]
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    if errors and len(results) and results[-1] is not False:
        print("page or console errors so far: " + "; ".join(errors[:4]))
print(f"{sum(results)} of {len(results)} passed in {time.time() - STARTED:.0f} s")
sys.exit(0 if all(results) else 1)
