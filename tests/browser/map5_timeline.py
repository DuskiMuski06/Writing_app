"""Phase 6 of the maps-performance job in Edge: the timeline on maps, in Ember Tide. In a throwaway world
(a calendar with one era, cards Place A to Place D and Person A / Person B, a timeline following both with
dated entries that have places, Map 01 with pins linked to places and a pin that opens Map 02, Map 02 nested
under it with a pin for Place C), with the real mouse and keyboard: the Timeline bar opening, with names and
contrast (and the tool row with Territory chosen); painting a territory at Base (cells, saved); a date after a
keyframe where territory is refused with the notice offering "Add keyframe here" (cells unchanged); the keyframe
added (a mark, the bar saying so), painted at, Base and later dates showing the right cells; copy-on-write
between two keyframes (a change at the earlier one doesn't reach a chunk the later one has copied, and does
reach one it hasn't); undo and redo of a stroke made at a keyframe while the bar is at another date, of Add
keyframe, of Delete keyframe (asked first, the count named) and of Change date; saved and reloaded (the date
where it was left, each date's cells, the keyframes' folders on the server); Previous and Next between the
events; who is where (a badge near the pin, a number for two people, "(on Map 02)", Positions from None, Routes
on and off, one route hidden); the Territories toggle; a second pane that only looks, seeing a keyframe's
cells after the editor saves; the territory menu (New territory, Edit with a colour and a card); no errors.
Against the scratch server on 8765 (never the real data). Placeholder names only.

Usage: map5_timeline.py <scratch data/worlds> [folder for screenshots]"""
import re
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

STARTED = time.time()
DATA = Path(sys.argv[1])
SHOTS = Path(sys.argv[2]) if len(sys.argv) > 2 else None
if SHOTS:
    SHOTS.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
api.patch(f"/api/worlds/{world}", json={"style": "ember-tide"}).raise_for_status()
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


# --- the world: calendar, cards, a timeline, two maps ---
cal = api.put(f"{W}/calendar", json={"eras": [{"name": "Era A", "short": "EA", "length": None, "counts": "up"}], "months": []})
cal.raise_for_status()
ERA = cal.json()["eras"][0]["id"]
TYPE = types["Fixture type"]


def make_card(title):
    r = api.post(f"{W}/cards", json={"title": title, "type": TYPE})
    r.raise_for_status()
    return r.json()["id"]


PA, PB, PC, PD = make_card("Place A"), make_card("Place B"), make_card("Place C"), make_card("Place D")
P1, P2 = make_card("Person A"), make_card("Person B")
TL = api.post(f"{W}/documents", json={"kind": "timeline", "title": "Timeline 01",
              "data": {"overlay_cards": [{"card_id": P1}, {"card_id": P2}], "overlay_locations": True}}).json()["id"]
for title, who, year, place in [("Entry 1", P1, 10, PA), ("Entry 2", P1, 20, PB), ("Entry 3", P1, 30, PC),
                                ("Entry 4", P2, 10, PA), ("Entry 5", P2, 25, PD)]:
    api.post(f"{W}/documents/{TL}/entries", json={"title": title, "card_id": who, "start": {"era": ERA, "year": year}, "place_id": place}).raise_for_status()
M1 = api.post(f"{W}/maps", json={"title": "Map 01", "width": 256, "height": 256}).json()["id"]
M2 = api.post(f"{W}/maps", json={"title": "Map 02", "width": 128, "height": 128}).json()["id"]
api.post(f"{W}/maps/{M2}/parent", json={"parent_map_id": M1}).raise_for_status()
pin = lambda i, x, y, **k: {"id": f"pin-{i}", "x": x, "y": y, "name": "", **k}  # noqa: E731
api.post(f"{W}/maps/{M1}/layers", json={"put": [{"id": "layer-1", "name": "Layer 1", "pins": [
    pin(1, 40, 40, card_id=PA), pin(2, 200, 60, card_id=PB), pin(3, 128, 200, map_id=M2)]}]}).raise_for_status()
api.post(f"{W}/maps/{M2}/layers", json={"put": [{"id": "layer-1", "name": "Layer 1", "pins": [pin(1, 60, 60, card_id=PC)]}]}).raise_for_status()
for _ in range(2):
    api.post(f"{W}/maps/{M1}/territories", json={}).raise_for_status()


def server_doc(map_id=M1):
    return api.get(f"{W}/documents/{map_id}").json()["data"]


def server_regions(map_id=M1):
    return api.get(f"{W}/maps/{map_id}").json()["regions"]


V = "worldbuilder.workspace.activePane.view"
ED = V + ".editor"
SETTLED_T = """async () => {
  const view = VIEW;
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  for (let i = 0; i < 600; i += 1) {
    if (view.loaded && view.renderer && !view.renderer.pending && !view.renderer.frame && !view.renderer.jobs) break;
    await frame();
  }
  await frame(); await frame();
  return view.loaded && !view.renderer.pending;
}"""
GEO_T = """() => {
  const view = VIEW;
  const r = view.renderer, b = view.canvas.getBoundingClientRect(), s = window.devicePixelRatio || 1;
  return { left: r.left, top: r.top, zoom: r.zoom, bx: b.left, by: b.top, scale: s, w: view.canvas.width, h: view.canvas.height };
}"""
CELL_T = """([x, y]) => {
  const view = VIEW, r = view.renderer, ctx = view.canvas.getContext('2d');
  return [...ctx.getImageData(Math.round(r.left + (x + 0.5) * r.zoom), Math.round(r.top + (y + 0.5) * r.zoom), 1, 1).data];
}"""
# A w x h block of canvas pixels, its corner dx, dy canvas pixels from the map point (x, y).
PATCH_T = """([x, y, dx, dy, w, h]) => {
  const view = VIEW, r = view.renderer, ctx = view.canvas.getContext('2d');
  return Array.from(ctx.getImageData(Math.round(r.left + x * r.zoom) + dx, Math.round(r.top + y * r.zoom) + dy, w, h).data);
}"""
SNAPSHOT = """([dates, points]) => {
  const v = worldbuilder.workspace.activePane.view, out = {};
  for (const d of dates) {
    v.timeline.setDate(d, { save: false });
    out[d ? d.year : 'base'] = points.map(([x, y]) => v.model.get('territory', x, y));
  }
  return out;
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

        ev = lambda expr: page.evaluate(expr)  # noqa: E731

        def settled(v=V):
            return page.evaluate(SETTLED_T.replace("VIEW", v))

        def geo(v=V):
            return page.evaluate(GEO_T.replace("VIEW", v))

        def cm(x, y, v=V):
            g = geo(v)
            return (g["bx"] + (g["left"] + (x + 0.5) * g["zoom"]) / g["scale"], g["by"] + (g["top"] + (y + 0.5) * g["zoom"]) / g["scale"])

        def calm():
            page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))))")

        def press(*keys):
            ev(f"{V}.canvas.focus()")
            for key in keys:
                page.keyboard.press(key)
            calm()

        def view_to(x, y, zoom=2, v=V):
            ev(f"{v}.renderer.centreOn({x}, {y}, {zoom})")
            settled(v)
            calm()

        def cell(x, y, v=V):
            return ev(f"{v}.model.get('territory', {x}, {y})")

        def pixel(x, y, v=V):
            return tuple(page.evaluate(CELL_T.replace("VIEW", v), [x, y])[:3])

        def patch(x, y, dx, dy, w, h, v=V):
            return page.evaluate(PATCH_T.replace("VIEW", v), [x, y, dx, dy, w, h])

        def changed(a, b, tolerance=8):
            return sum(1 for i in range(0, len(a), 4) if max(abs(a[i + k] - b[i + k]) for k in range(3)) > tolerance)

        def saved(editor=ED):
            page.wait_for_function(f"!{editor}.unsaved && {editor}.status === 'saved'", timeout=10000)

        def steps():
            return ev(f"{ED}.undo.done.length")

        def dialog():
            return page.locator("dialog.dialog")

        def submit_dialog():
            page.locator("dialog.dialog button[type=submit]").click()
            page.wait_for_selector("dialog.dialog", state="detached", timeout=6000)
            calm()

        def menu_item(text):
            page.locator("[role=menu] [role=menuitem]", has_text=text).click()

        def found(root):
            return page.evaluate(UNNAMED, root) + page.evaluate(CONTRAST, root)

        BAR = ".pane.is-active .map-timeline"
        TOOLBAR = ".pane.is-active .map-view > .rel-toolbar:not(.map-tools)"

        def bar_button(name):
            return page.locator(BAR).get_by_role("button", name=name, exact=True)

        def date_year():
            return ev(f"{V}.political.date?.year ?? null")

        def goto_year(year):
            """The real 'Go to date' dialog."""
            page.locator(f"{BAR} .map-tl-date").click()
            dialog().get_by_label("Date: year", exact=True).fill(str(year))
            submit_dialog()
            page.wait_for_function(f"({V}.political.date?.year ?? null) === {year}", timeout=6000)
            calm()

        def goto_base():
            page.locator(f"{BAR} .map-tl-row button").first.click()
            page.wait_for_function(f"{V}.political.date === null", timeout=6000)
            calm()

        def clear_toasts():
            ev("document.querySelectorAll('.toast').forEach((t) => t.remove())")

        def paint_rect(a, b, number, v=V, editor=ED):
            """The Rectangle tool (territory) from cell a to cell b, with the real mouse."""
            view_to((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 2, v)
            sel = page.locator(".pane.is-active select[aria-label=Territory]")
            if sel.is_visible() and sel.input_value() != str(number):
                sel.select_option(str(number))
            page.mouse.move(*cm(a[0], a[1], v))
            page.mouse.down()
            page.mouse.move(*cm(b[0], b[1], v), steps=4)
            page.mouse.up()
            calm()

        def toggle_state(name):
            return bar_button(name).get_attribute("aria-pressed") == "true"

        def list_text():
            return page.locator(f"{BAR} .map-tl-item").all_text_contents()

        def open_map(map_id):
            page.evaluate(f"worldbuilder.workspace.open('map', '{map_id}', {{ focus: true }})")
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{map_id}' && {V}?.loaded && {V}.editing", timeout=20000)
            page.wait_for_function(f"{V}.political?.ready", timeout=20000)
            view_to(128, 128, 1)

        # ============================================================ 1. the bar
        try:
            open_map(M1)
            page.locator(TOOLBAR).get_by_role("button", name="Timeline", exact=True).click()
            page.wait_for_function(f"!{V}.timeline.root.hidden", timeout=4000)
            page.wait_for_function(f"{V}.timeline.cards.length === 2", timeout=10000)
            calm()
            problems = found(BAR)
            check("the Timeline button opens the bar (Base, the arrows, the slider, the date, Add/Positions from/Characters/Routes), with names and contrast",
                  page.locator(BAR).is_visible() and page.locator(TOOLBAR).get_by_role("button", name="Timeline", exact=True).get_attribute("aria-expanded") == "true"
                  and page.locator(f"{BAR} input.map-tl-slider").count() == 1 and bar_button("Characters").is_visible() and bar_button("Routes").is_visible()
                  and not problems, "; ".join(map(str, problems[:4])))
            page.locator(".pane.is-active .map-paint-group button", has_text="Territory").click()
            calm()
            problems = found(".pane.is-active .map-tools")
            check("choosing Territory in the tool row shows the territory picker (named, readable), and the pane shows territories",
                  ev(f"{ED}.paint") == "territory" and page.locator(".pane.is-active select[aria-label=Territory]").is_visible()
                  and page.locator(".pane.is-active button[aria-label=Territories]").is_visible() and ev(f"{V}.politicalOn") and not problems,
                  "; ".join(map(str, problems[:4])))
            press("r")
        except Exception as exc:  # noqa: BLE001
            check("1. the bar stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 2. Base
        try:
            before = steps()
            paint_rect((10, 10), (40, 40), 1)
            inside, outside = cell(20, 20), cell(45, 45)
            check("Base: the Rectangle tool with Territory 1 paints the cells (20, 20 is 1, 45, 45 stays 0), as one undo step",
                  inside == 1 and outside == 0 and steps() == before + 1, f"{inside} {outside} {steps()} vs {before}")
            saved()
            reg = server_regions()
            check("... and it is saved: the server lists a political region for the map",
                  len(reg["political"]) >= 1 and reg["keyframes"] == {}, str(reg))
        except Exception as exc:  # noqa: BLE001
            check("2. Base stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 4a. a keyframe added (no keyframe yet: date 20)
        try:
            goto_year(20)
            check("at a date with no keyframe before it painting is still the base's, and the bar offers Add keyframe here",
                  ev(f"{V}.political.target") == "base" and bar_button("Add keyframe here").is_visible()
                  and "Editing the territories" in page.locator(f"{BAR} .map-tl-editing").text_content(),
                  page.locator(f"{BAR} .map-tl-editing").text_content())
            bar_button("Add keyframe here").click()
            page.wait_for_function(f"{V}.political.ordered.length === 1", timeout=6000)
            calm()
            KF20 = ev(f"{V}.political.ids[0]")
            marks = page.locator(f"{BAR} .map-tl-mark.is-keyframe").count()
            check("Add keyframe here: a keyframe mark on the slider, the store has one, the bar says it is editing that keyframe, and the Add button goes",
                  marks == 1 and ev(f"{V}.political.target") == KF20 and "Editing the keyframe at" in page.locator(f"{BAR} .map-tl-editing").text_content()
                  and not bar_button("Add keyframe here").is_visible() and page.locator(f"{BAR} button[aria-label='This keyframe']").is_visible(),
                  f"{marks} {ev(f'{V}.political.target')} {page.locator(f'{BAR} .map-tl-editing').text_content()}")
            before = steps()
            paint_rect((50, 50), (70, 70), 2)
            check("painting at the keyframe changes the cells (60, 60 is 2) and is one undo step",
                  cell(60, 60) == 2 and cell(20, 20) == 1 and steps() == before + 1, f"{cell(60, 60)} {cell(20, 20)}")
            goto_base()
            at_base = (cell(60, 60), cell(20, 20))
            goto_year(25)
            at_25 = (cell(60, 60), cell(20, 20))
            check("going back to Base shows the base cells (nothing leaks back: 60, 60 is 0), and a later date shows the keyframe's (60, 60 is 2, base paint kept)",
                  at_base == (0, 1) and at_25 == (2, 1), f"{at_base} {at_25}")
            saved()
            check("the keyframe's folder is on the server (regions.keyframes lists its region) and the map document has the keyframe",
                  len(server_regions()["keyframes"].get(KF20, [])) >= 1 and len(server_doc().get("keyframes", [])) == 1, str(server_regions()))
        except Exception as exc:  # noqa: BLE001
            check("4. a keyframe stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 3. refused between keyframes
        try:
            clear_toasts()
            goto_year(25)
            before = (steps(), cell(105, 105))
            paint_rect((100, 100), (110, 110), 1)
            toast = page.locator(".toast").last
            toast.wait_for(timeout=3000)
            text = toast.text_content()
            check("after a keyframe, at a date with none of its own, painting territory is refused: cells and undo steps unchanged, and the notice offers 'Add keyframe here'",
                  (steps(), cell(105, 105)) == before and "Territories change only at a keyframe" in text
                  and toast.locator(".toast-action").text_content() == "Add keyframe here" and ev(f"{V}.political.target") is None
                  and "Not on a keyframe" in page.locator(f"{BAR} .map-tl-editing").text_content(), f"{before} {text}")
            # the slider
            goto_base()
            marks_x = ev("[...document.querySelectorAll('.pane.is-active .map-tl-mark')].map((m) => Math.round(m.getBoundingClientRect().x))")
            slider = page.locator(f"{BAR} input.map-tl-slider").bounding_box()
            check("the slider's marks stand where their dates are (the keyframe's and the entries' marks are spread along the slider, not all at its left end)",
                  len(set(marks_x)) >= 3 and max(marks_x) - min(marks_x) > slider["width"] * 0.3, f"{marks_x} slider {slider['x']:.0f}..{slider['x'] + slider['width']:.0f}")
            page.mouse.click(slider["x"] + slider["width"] / 2, slider["y"] + slider["height"] / 2)
            page.wait_for_function(f"{V}.political.date !== null", timeout=4000)
            calm()
            year = date_year()
            check("the slider: a click in its middle moves the date to a year between the first and last event (10 to 30)", year is not None and 10 <= year <= 30, f"{year}")
            goto_base()
            mark = page.locator(f"{BAR} .map-tl-mark.is-keyframe").first.bounding_box()
            page.mouse.click(mark["x"] + mark["width"] / 2, slider["y"] + slider["height"] / 2)
            calm()
            page.wait_for_timeout(300)
            year = date_year()
            check("the slider: a click on the keyframe's mark moves the date onto it (year 20; within 2 if the thumb's width shifts the click)",
                  year is not None and abs(year - 20) <= 2, f"{year} (mark at x {mark['x']:.0f}, slider {slider['x']:.0f}..{slider['x'] + slider['width']:.0f})")
        except Exception as exc:  # noqa: BLE001
            check("3. refused between keyframes stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 5. copy-on-write, no leak
        try:
            clear_toasts()
            goto_year(30)
            paint_rect((100, 100), (110, 110), 1)
            toast = page.locator(".toast").last
            toast.wait_for(timeout=3000)
            toast.locator(".toast-action").click()
            page.wait_for_function(f"{V}.political.ordered.length === 2", timeout=6000)
            KF30 = ev(f"{V}.political.target")
            check("the notice's own 'Add keyframe here' button adds a keyframe at year 30, and the bar is on it (the refused stroke didn't paint)",
                  KF30 and KF30 != KF20 and cell(105, 105) == 0 and "Editing the keyframe at" in page.locator(f"{BAR} .map-tl-editing").text_content(),
                  f"{KF30} {cell(105, 105)}")
            paint_rect((2, 2), (5, 5), 1)
            at30 = (cell(3, 3), cell(60, 60), cell(20, 20))
            held30 = ev(f"[...{V}.political.held.get('{KF30}')]")
            check("at year 30 painting in chunk 0, 0 gives that keyframe its own copy of just that chunk (it still shows the earlier cells: 60, 60 is 2)",
                  at30 == (1, 2, 1) and held30 == [0], f"{at30} {held30}")
            goto_year(20)
            paint_rect((30, 52), (32, 54), 2)
            paint_rect((98, 28), (102, 32), 1)
            at20 = (cell(31, 53), cell(100, 30))
            goto_year(30)
            at30b = (cell(31, 53), cell(100, 30))
            check("copy-on-write: a change at year 20 in a chunk year 30 has its own copy of does not show at 30 (31, 53 is 2 at 20, 0 at 30)",
                  at20[0] == 2 and at30b[0] == 0, f"{at20} {at30b}")
            check("... and a change at year 20 in a chunk only year 20 holds does show at 30 (100, 30 is 1 at both)",
                  at20[1] == 1 and at30b[1] == 1, f"{at20} {at30b}")
        except Exception as exc:  # noqa: BLE001
            check("5. copy-on-write stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 6. undo and redo
        try:
            goto_year(20)
            paint_rect((200, 200), (203, 203), 1)
            painted = cell(201, 201)
            goto_base()
            press("Control+z")
            page.wait_for_function(f"{V}.political.target === '{KF20}'", timeout=6000)
            calm()
            undone = (cell(201, 201), date_year(), ev(f"{V}.political.target") == KF20)
            press("Control+y")
            redone = cell(201, 201)
            check("Ctrl+Z of a territory stroke made at year 20 while the bar is at Base takes the bar back to that keyframe and undoes the cells; Ctrl+Y paints them again",
                  painted == 1 and undone == (0, 20, True) and redone == 1, f"{painted} {undone} {redone}")
            # Add keyframe: undo removes it
            goto_year(40)
            bar_button("Add keyframe here").click()
            page.wait_for_function(f"{V}.political.ordered.length === 3", timeout=6000)
            press("Control+z")
            page.wait_for_function(f"{V}.political.ordered.length === 2", timeout=6000)
            server_two = None
            deadline = time.time() + 5
            while time.time() < deadline:
                server_two = len(server_doc().get("keyframes", []))
                if server_two == 2:
                    break
                time.sleep(0.2)
            press("Control+y")
            page.wait_for_function(f"{V}.political.ordered.length === 3", timeout=6000)
            press("Control+z")
            page.wait_for_function(f"{V}.political.ordered.length === 2", timeout=6000)
            check("Ctrl+Z of Add keyframe takes the keyframe away (here and on the server), Ctrl+Y brings it back",
                  server_two == 2 and ev(f"{V}.political.ids.length") == 2, f"{server_two}")
            # Delete keyframe: asked first
            goto_year(30)
            page.locator(f"{BAR} button[aria-label='This keyframe']").click()
            menu_item("Delete this keyframe")
            dialog().wait_for(timeout=6000)
            message = dialog().locator(".dialog-message").text_content()
            held_count = ev(f"{V}.political.held.get('{KF30}').size")
            asks = ("part" in message and re.search(r"\(\s*%d parts? of the map\)" % held_count, message) is not None
                    and ev(f"{V}.political.ordered.length") == 2)
            dialog().get_by_role("button", name="Cancel").click()
            dialog().wait_for(state="detached", timeout=4000)
            kept = ev(f"{V}.political.ordered.length") == 2
            page.locator(f"{BAR} button[aria-label='This keyframe']").click()
            menu_item("Delete this keyframe")
            dialog().wait_for(timeout=6000)
            dialog().get_by_role("button", name="Delete keyframe", exact=True).click()
            page.wait_for_function(f"{V}.political.ordered.length === 1", timeout=8000)
            page.wait_for_selector("dialog.dialog", state="detached", timeout=4000)
            calm()
            after_delete = (cell(3, 3), cell(31, 53))
            press("Control+z")
            page.wait_for_function(f"{V}.political.ordered.length === 2", timeout=8000)
            calm()
            after_undo = (cell(3, 3), cell(31, 53), ev(f"{V}.political.target") == KF30)
            check("Delete keyframe asks first (a dialog naming the count of parts; Cancel keeps it), and once confirmed the later date shows the earlier keyframe (3, 3 is 0, 31, 53 is 2)",
                  asks and kept and after_delete == (0, 2), f"{message!r} {held_count} {kept} {after_delete}")
            check("Ctrl+Z brings the keyframe back with its cells (3, 3 is 1 again, 31, 53 is 0), and the bar is on it",
                  after_undo == (1, 0, True), f"{after_undo}")
            # Change date
            goto_year(20)
            page.locator(f"{BAR} button[aria-label='This keyframe']").click()
            menu_item("Change this keyframe")
            dialog().get_by_label("Date: year", exact=True).fill("22")
            submit_dialog()
            page.wait_for_function(f"{V}.political.keyframe('{KF20}')?.date.year === 22 && {V}.political.date?.year === 22", timeout=6000)
            calm()
            moved = (cell(60, 60), server_doc()["keyframes"])
            press("Control+z")
            page.wait_for_function(f"{V}.political.keyframe('{KF20}')?.date.year === 20 && {V}.political.date?.year === 20", timeout=6000)
            check("Change this keyframe's date moves it (22, the bar follows, its cells still show) and Ctrl+Z moves it back to 20",
                  moved[0] == 2 and any(k["id"] == KF20 and k["date"]["year"] == 22 for k in moved[1]), f"{moved}")
        except Exception as exc:  # noqa: BLE001
            check("6. undo and redo stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 7. saved and reloaded
        POINTS = [[20, 20], [60, 60], [3, 3], [31, 53], [100, 30], [201, 201], [45, 45]]
        DATES = [None, {"era": ERA, "year": 15}, {"era": ERA, "year": 20}, {"era": ERA, "year": 25}, {"era": ERA, "year": 30}, {"era": ERA, "year": 35}]
        EXPECT = {
            "base": [1, 0, 0, 0, 0, 0, 0], "15": [1, 0, 0, 0, 0, 0, 0],
            "20": [1, 2, 0, 2, 1, 1, 0], "25": [1, 2, 0, 2, 1, 1, 0],
            "30": [1, 2, 1, 0, 1, 1, 0], "35": [1, 2, 1, 0, 1, 1, 0],
        }
        try:
            snap = page.evaluate(SNAPSHOT, [DATES, POINTS])
            goto_year(30)
            saved()
            deadline = time.time() + 6
            while time.time() < deadline and (server_doc().get("date") or {}).get("year") != 30:
                time.sleep(0.2)
            kfs = server_regions()["keyframes"]
            check("before the reload every date shows the right cells (Base, 15, 20, 25, 30, 35)", snap == EXPECT, f"{snap}")
            check("saved: the date left at (year 30) is in the map's document, and the server has a folder for each keyframe with its regions",
                  (server_doc().get("date") or {}).get("year") == 30 and set(kfs) == {KF20, KF30} and all(len(v) >= 1 for v in kfs.values()), f"{server_doc().get('date')} {kfs}")
            page.reload()
            page.wait_for_selector(".doc-item")
            try:
                page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{M1}' && {V}?.loaded && {V}.editing", timeout=15000)
            except Exception:  # noqa: BLE001
                page.evaluate(f"worldbuilder.workspace.open('map', '{M1}', {{ focus: true }})")
                page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{M1}' && {V}?.loaded && {V}.editing", timeout=20000)
            page.wait_for_function(f"{V}.political?.ready", timeout=20000)
            settled()
            calm()
            after_date = date_year()
            bar_open = page.locator(BAR).is_visible()
            snap2 = page.evaluate(SNAPSHOT, [DATES, POINTS])
            check("after a reload the bar is open at the date it was left at (30), and the keyframes are there",
                  after_date == 30 and bar_open and ev(f"{V}.political.ordered.length") == 2, f"{after_date} {bar_open}")
            check("... and each date shows the same cells as before (no cells lost or leaked between dates)", snap2 == EXPECT, f"{snap2}")
            goto_year(30)
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map5_reloaded.png"))
        except Exception as exc:  # noqa: BLE001
            check("7. saved and reloaded stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 8. previous and next
        try:
            page.wait_for_function(f"{V}.timeline.events.length > 0", timeout=8000)
            goto_base()
            prev, nxt = bar_button("Previous event"), bar_button("Next event")
            start = (prev.is_disabled(), nxt.is_disabled())
            walked = []
            for _ in range(6):
                if nxt.is_disabled():
                    break
                nxt.click()
                page.wait_for_function(f"{V}.political.date !== null", timeout=4000)
                calm()
                walked.append(date_year())
            end_next = nxt.is_disabled()
            back = []
            for _ in range(6):
                if prev.is_disabled():
                    break
                prev.click()
                page.wait_for_function(f"{V}.political.date?.year !== {walked[-1] if not back else back[-1]}", timeout=4000)
                calm()
                back.append(date_year())
            check("Previous and Next jump between the events in order (entries and keyframes: 10, 20, 25, 30 from Base), disabled at the ends (Previous at Base, Next at 30, Previous at 10)",
                  start == (True, False) and walked == [10, 20, 25, 30] and end_next and back == [25, 20, 10] and prev.is_disabled(),
                  f"{start} {walked} {end_next} {back}")
        except Exception as exc:  # noqa: BLE001
            check("8. previous and next stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 9. positions
        try:
            def badge_patch(x, y):
                return patch(x, y, -6, -36, 44, 40)

            def centre_on(x, y):
                view_to(x, y, 2)

            goto_year(10)
            centre_on(40, 40)
            texts = list_text()
            groups = ev(f"{V}.timeline.now.groups.map((g) => g.rows.length)")
            with_badge = badge_patch(40, 40)
            bar_button("Characters").click()
            calm()
            without = badge_patch(40, 40)
            bar_button("Characters").click()
            calm()
            check("year 10: the list says both people are in Place A, there is one badge (a number, 2) and its pixels near the pin differ with Characters on and off",
                  len(texts) == 2 and all("Place A" in t for t in texts) and groups == [2] and changed(with_badge, without) >= 40,
                  f"{texts} {groups} {changed(with_badge, without)}")
            problems = found(BAR)
            check("names and contrast in the bar with the 'Who is where' list showing and a keyframe-less date", not problems, "; ".join(map(str, problems[:4])))
            dots = ev("[...document.querySelectorAll('.pane.is-active .map-tl-dot')].map((d) => getComputedStyle(d).backgroundColor)")
            check("each card's dot in the list has its colour (the same as its badge and route), and the two differ", len(dots) == 2 and all(d != "rgba(0, 0, 0, 0)" for d in dots) and dots[0] != dots[1], str(dots))
            goto_year(20)
            centre_on(200, 60)
            texts = list_text()
            on_pix, = [badge_patch(200, 60)]
            bar_button("Characters").click()
            calm()
            off_pix = badge_patch(200, 60)
            bar_button("Characters").click()
            calm()
            check("year 20: Person A is in Place B (the list) and a badge is drawn near Place B's pin",
                  any("Person A" in t and "in Place B" in t for t in texts) and changed(on_pix, off_pix) >= 40, f"{texts} {changed(on_pix, off_pix)}")
            problems = found(BAR)
            check("names and contrast in the bar at a keyframe's date (the keyframe menu and Route boxes showing)",
                  not problems and page.locator(f"{BAR} button[aria-label='This keyframe']").is_visible(), "; ".join(map(str, problems[:4])))
            goto_year(30)
            centre_on(128, 200)
            texts = list_text()
            on_pix = badge_patch(128, 200)
            bar_button("Characters").click()
            calm()
            off_pix = badge_patch(128, 200)
            bar_button("Characters").click()
            calm()
            check("year 30: Person A is in Place C, which is on Map 02: the list says '(on Map 02)' and the badge is at the pin that opens Map 02",
                  any("Person A" in t and "in Place C (on Map 02)" in t for t in texts) and changed(on_pix, off_pix) >= 40, f"{texts} {changed(on_pix, off_pix)}")
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map5_positions.png"))
            # Positions from None
            goto_year(10)
            centre_on(40, 40)
            # The reference has neither badges nor routes: a route passes Place A's pin too.
            bar_button("Characters").click()
            bar_button("Routes").click()
            calm()
            off_ref = badge_patch(40, 40)
            bar_button("Characters").click()
            bar_button("Routes").click()
            page.locator(f"{BAR} select[aria-label='Positions from']").select_option(label="None")
            page.wait_for_timeout(1200)
            calm()
            rows_after = page.locator(f"{BAR} .map-tl-item").count()
            note = page.locator(f"{BAR} .map-tl-note").text_content()
            kept_value = page.locator(f"{BAR} select[aria-label='Positions from']").input_value()
            no_badge = badge_patch(40, 40)
            check("Positions from None empties the list, shows its note, and no badge is drawn",
                  rows_after == 0 and "Choose a timeline under Positions from" in note and changed(no_badge, off_ref) == 0,
                  f"rows {rows_after}, note {note!r}, select now {kept_value!r}, saved positions_from {server_doc().get('positions_from')!r}, badge diff {changed(no_badge, off_ref)}")
            page.locator(f"{BAR} select[aria-label='Positions from']").select_option(label="Timeline 01")
            page.wait_for_function("document.querySelectorAll('.pane.is-active .map-tl-item').length === 2", timeout=8000)
            page.wait_for_function(f"{V}.timeline.sourceId() === '{TL}'", timeout=4000)
            calm()
            # routes
            goto_year(20)
            view_to(120, 50, 2)
            route_patch = lambda: patch(120, 50, -14, -14, 28, 28)  # noqa: E731
            routes_on = route_patch()
            bar_button("Routes").click()
            calm()
            routes_off = route_patch()
            bar_button("Routes").click()
            calm()
            check("Routes on and off changes the pixels along Person A's route (Place A to Place B)", changed(routes_on, routes_off) >= 6, f"{changed(routes_on, routes_off)}")
            box_a = page.locator(f"{BAR} input[aria-label='Route of Person A']")
            box_b = page.locator(f"{BAR} input[aria-label='Route of Person B']")
            box_a.uncheck()
            calm()
            hidden_one = route_patch()
            box_a.check()
            calm()
            back_on = route_patch()
            check("a route's checkbox hides just that route (Person A's: the pixels match Routes off), shows it again, and a card with no route has its box disabled (Person B)",
                  changed(hidden_one, routes_off) == 0 and changed(back_on, routes_on) == 0 and box_b.is_disabled() and not box_a.is_disabled(),
                  f"{changed(hidden_one, routes_off)} {changed(back_on, routes_on)} {box_b.is_disabled()}")
        except Exception as exc:  # noqa: BLE001
            check("9. positions stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 10. the Territories toggle
        try:
            goto_year(20)
            view_to(20, 20, 2)
            tint = pixel(20, 20)
            button = page.locator(TOOLBAR).get_by_role("button", name="Territories", exact=True)
            button.click()
            calm()
            plain = pixel(20, 20)
            off_state = button.get_attribute("aria-pressed") == "false" and ev(f"{V}.politicalOn") is False
            button.click()
            calm()
            again = pixel(20, 20)
            check("the Territories toggle hides the tint (the painted cell's pixel changes) and shows it again",
                  tint != plain and again == tint and off_state and button.get_attribute("aria-pressed") == "true", f"{tint} {plain} {again}")
        except Exception as exc:  # noqa: BLE001
            check("10. the Territories toggle stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 11. a second pane
        try:
            goto_year(20)
            saved()
            deadline = time.time() + 6
            while time.time() < deadline and (server_doc().get("date") or {}).get("year") != 20:
                time.sleep(0.2)
            page.evaluate("worldbuilder.workspace.split(worldbuilder.workspace.activePane)")
            page.wait_for_function("worldbuilder.workspace.panes.length === 2 && worldbuilder.workspace.panes[1].view?.loaded", timeout=15000)
            page.wait_for_function("worldbuilder.workspace.panes[1].view.root.classList.contains('is-view-only')", timeout=6000)
            P0, P1V = "worldbuilder.workspace.panes[0].view", "worldbuilder.workspace.panes[1].view"
            page.wait_for_function(f"{P1V}.political?.ready", timeout=15000)
            settled(P1V)
            second_date = ev(f"{P1V}.political.date?.year ?? null")
            view_to(152, 152, 2, P1V)
            before_pix = pixel(152, 152, P1V)
            # the editing pane: the real mouse on the first pane's canvas
            page.locator(".pane").nth(0).locator("canvas.map-canvas").click(position={"x": 5, "y": 5})
            page.wait_for_function(f"{P0}.political.date?.year === 20", timeout=6000)
            paint_rect((150, 150), (155, 155), 2, P0, "worldbuilder.workspace.panes[0].view.editor")
            first_cell = ev(f"{P0}.model.get('territory', 152, 152)")
            saved("worldbuilder.workspace.panes[0].view.editor")
            page.wait_for_function(f"{P1V}.model.get('territory', 152, 152) === 2", timeout=10000)
            settled(P1V)
            after_pix = pixel(152, 152, P1V)
            check("a second pane on the same map (view only, at the same date) shows the keyframe's new cells once the editor has saved (152, 152 is 2, and drawn)",
                  second_date == 20 and first_cell == 2 and before_pix != after_pix, f"{second_date} {first_cell} {before_pix} {after_pix}")
            page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.panes[1])")
            page.wait_for_function("worldbuilder.workspace.panes.length === 1", timeout=6000)
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{M1}' && {V}?.editing", timeout=8000)
            settled()
        except Exception as exc:  # noqa: BLE001
            check("11. a second pane stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")
            try:
                page.evaluate("worldbuilder.workspace.panes.length > 1 && worldbuilder.workspace.closePane(worldbuilder.workspace.panes[1])")
                page.wait_for_function("worldbuilder.workspace.panes.length === 1", timeout=4000)
            except Exception:  # noqa: BLE001
                pass

        # ============================================================ 12. the territory menu
        try:
            clear_toasts()
            goto_year(20)
            press("r")
            picker = page.locator(".pane.is-active select[aria-label=Territory]")
            options_before = picker.locator("option").count()
            page.locator(".pane.is-active button[aria-label=Territories]").click()
            problems = page.evaluate(CONTRAST, "[role=menu]")
            menu_item("New territory")
            page.wait_for_function(f"{ED}.territories.length === {options_before + 1}", timeout=6000)
            calm()
            check("the Territories menu's New territory adds a territory to the picker (and chooses it), saved in the map; the menu is readable",
                  picker.locator("option").count() == options_before + 1 and picker.input_value() == "3"
                  and len(server_doc().get("territories", [])) == 3 and not problems, f"{options_before} {picker.input_value()} {problems[:2]}")
            paint_rect((160, 20), (170, 30), 3)
            plain_pix = pixel(165, 25)
            page.locator(".pane.is-active button[aria-label=Territories]").click()
            menu_item("Edit")
            dialog().wait_for(timeout=6000)
            title = dialog().locator("h2").text_content()
            dialog().get_by_label("Link to a card", exact=True).fill("Place D")
            page.locator("dialog.dialog [role=option]", has_text="Place D").first.click()
            dialog().locator("input[type=color]").fill("#cc2244")
            calm()
            problems = page.evaluate(UNNAMED, "dialog.dialog") + page.evaluate(CONTRAST, "dialog.dialog")
            linked_text = dialog().locator(".form-hint").first.text_content()
            names_ok = not problems
            submit_dialog()
            page.wait_for_function("(" + ED + ".territories.find((t) => t.id === 3)?.color || '') === '#cc2244'", timeout=6000)
            settled()
            calm()
            red_pix = pixel(165, 25)
            mine = next((t for t in server_doc().get("territories", []) if t["id"] == 3), {})
            check("Edit: the dialog (Territory 3) has names and readable text, links Place D and sets a colour, saved in the map and the picker now says Place D",
                  title == "Territory 3" and "Place D" in linked_text and names_ok and mine.get("color", "").lower() == "#cc2244" and mine.get("card_id") == PD
                  and "Place D" in picker.locator("option:checked").text_content(), f"{title} {linked_text} {problems[:3]} {mine} {picker.locator('option:checked').text_content()}")
            check("the territory's colour on the map changes (the painted cell goes redder)",
                  red_pix != plain_pix and (red_pix[0] - red_pix[1]) > (plain_pix[0] - plain_pix[1]) + 15, f"{plain_pix} {red_pix}")
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map5_territory.png"))
        except Exception as exc:  # noqa: BLE001
            check("12. the territory menu stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # ============================================================ 13. errors
        errors = [e for e in errors if "status of 409" not in e and "status of 422" not in e]
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    if errors and len(results) and results[-1] is not False:
        print("page or console errors so far: " + "; ".join(errors[:4]))
print(f"{sum(results)} of {len(results)} passed in {time.time() - STARTED:.0f} s")
sys.exit(0 if all(results) else 1)
