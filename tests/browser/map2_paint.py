"""Phase 3 of the maps-performance job in Edge: painting a map, in Ember Tide. In a
throwaway world, with the real mouse and keyboard on a map at a fixed zoom: the
tool row (eighteen tools, the letter keys, a text field keeps its letters); the brush
(its terrain joins the map's table on first use, its pixels are the ramp's
colours), the size keys and their ends, round and square tips, pixel-perfect
lines at size 1; the eraser; line, rectangle and ellipse as tools.js says
(outline, filled, Shift for square); fill (stops at another terrain, a diagonal
gap doesn't leak) and, on a clear 1024 x 1024 map, filling about a million cells
within 300 ms without freezing the page; the eyedropper and the tool it returns
to; select (drag, move, one Ctrl+Z, Delete, copy to another map with its own
terrain numbers, Escape on a paste); stamps (place, Alt+click away, scatter that
repeats itself, one undo); the undo keys, a text field's and the sidebar's own
Ctrl+Z left alone, and Alt+Z undoing the app's last delete but not the map;
autosave (Unsaved, Saved, on blur, as the page goes); the terrain and stamp
library menus; a second pane that can only look; how soon a stroke shows (one
frame); names and contrast. Against the scratch server on 8765 (never the real
data). Placeholder names only.

Usage: map2_paint.py <scratch data/worlds> [folder for screenshots]"""
import io
import statistics
import sys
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

from app import map_format  # noqa: E402
from app.map_format import CHUNK  # noqa: E402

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


def cell_on_server(map_id, x, y):
    """The terrain of one cell as the region file on the server has it (None: its chunk is absent)."""
    rx, ry, index = map_format.region_of(x // CHUNK, y // CHUNK)
    answer = api.get(f"{W}/maps/{map_id}/regions/ground/{rx}/{ry}")
    if answer.status_code == 404:
        return None
    region = map_format.read_region(answer.content)
    if index not in region.chunks:
        return None
    return map_format.unpack_chunk(region.chunks[index])[(y % CHUNK) * CHUNK + x % CHUNK]


def table_on_server(map_id):
    return api.get(f"{W}/maps/{map_id}").json()["document"]["data"]["terrains"]


def hex_rgb(value):
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def made_map(title, side):
    return api.post(f"{W}/maps", json={"title": title, "width": side, "height": side}).json()["id"]


M1, M2, M3 = made_map("Map 01", 256), made_map("Map 02", 1024), made_map("Map 03", 128)

V = "worldbuilder.workspace.activePane.view"
ED = V + ".editor"
SETTLED = """async (which) => {
  const view = which === null ? worldbuilder.workspace.activePane.view : worldbuilder.workspace.panes[which].view;
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  for (let i = 0; i < 600; i += 1) {
    if (view.loaded && view.renderer && !view.renderer.pending && !view.renderer.frame && !view.renderer.jobs) break;
    await frame();
  }
  await frame(); await frame();
  return view.loaded && !view.renderer.pending;
}"""
CELL = """([which, x, y]) => {
  const view = which === null ? worldbuilder.workspace.activePane.view : worldbuilder.workspace.panes[which].view;
  const r = view.renderer, z = r.zoom, ctx = view.canvas.getContext('2d');
  const px = r.left + x * z, py = r.top + y * z;
  return { first: [...ctx.getImageData(px, py, 1, 1).data], mid: [...ctx.getImageData(px + 1, py + 1, 1, 1).data] };
}"""
GEO = """(which) => {
  const view = which === null ? worldbuilder.workspace.activePane.view : worldbuilder.workspace.panes[which].view;
  const r = view.renderer, b = view.canvas.getBoundingClientRect(), s = window.devicePixelRatio || 1;
  return { left: r.left, top: r.top, zoom: r.zoom, bx: b.left, by: b.top, scale: s, w: r.canvas.width, h: r.canvas.height };
}"""
PAINTED = """(rect) => {
  const m = worldbuilder.workspace.activePane.view.model;
  const [x0, y0, x1, y1] = rect || [0, 0, m.width - 1, m.height - 1];
  const out = [];
  for (let y = y0; y <= y1; y += 1) for (let x = x0; x <= x1; x += 1) {
    const v = m.terrain[y * m.stride + x];
    if (v) out.push([x, y, v]);
  }
  return out;
}"""
# Wipe the painted cells without any step of undo, so each case starts from paper.
CLEAR = """() => {
  const v = worldbuilder.workspace.activePane.view, m = v.model, e = v.editor;
  for (let y = 0; y < m.height; y += 1) m.fillRow('terrain', y, 0, m.width - 1, 0);
  v.renderer.invalidateCells(0, 0, m.width, m.height);
  e.undo.clear(); e.showUndo(); e.selection = null; e.floating = null; e.changed(); e.saveSoon();
}"""
# The cells a shape covers, by tools.js itself.
SHAPE = """async ([tool, ax, ay, bx, by, filled]) => {
  const t = await import('/static/js/map/tools.js');
  if (tool === 'line') return t.lineCells(ax, ay, bx, by);
  const spans = (tool === 'rect' ? t.rectSpans : t.ellipseSpans)(ax, ay, bx, by, filled);
  const out = [];
  for (const { y, x0, x1 } of spans) for (let x = x0; x <= x1; x += 1) out.push([x, y]);
  return out;
}"""
TIP = """async ([size, round]) => {
  const t = await import('/static/js/map/tools.js');
  return t.tipSpans(size, round).map((s) => [s.dy, s.x0, s.x1]);
}"""

errors = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        inflight = []
        page.on("request", lambda r: inflight.append(r))
        page.on("requestfinished", lambda r: inflight.remove(r) if r in inflight else None)
        page.on("requestfailed", lambda r: inflight.remove(r) if r in inflight else None)
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "beforeunload" not in m.text else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-item")
        page.evaluate("localStorage.clear()")
        page.reload()
        page.wait_for_selector(".doc-item")

        # --- helpers over the page ---
        settled = lambda which=None: page.evaluate(SETTLED, which)  # noqa: E731
        cell = lambda x, y, which=None: page.evaluate(CELL, [which, x, y])  # noqa: E731
        ev = lambda expr: page.evaluate(expr)  # noqa: E731

        def point(g, x, y):
            return (g["bx"] + (g["left"] + (x + 0.5) * g["zoom"]) / g["scale"], g["by"] + (g["top"] + (y + 0.5) * g["zoom"]) / g["scale"])

        def pt(x, y, which=None):
            return point(page.evaluate(GEO, which), x, y)

        def idle():
            # A terrain a map hasn't used yet is asked for first: the stroke waits for the answer.
            for _ in range(100):
                if not [r for r in inflight if "/terrains" in r.url]:
                    break
                page.wait_for_timeout(20)
            page.wait_for_function(f"!{ED}.stroke && !{ED}.active && !{ED}.filling", timeout=15000)
            settled()

        def drag(cells, steps=1, which=None):
            g = page.evaluate(GEO, which)
            points = [point(g, x, y) for x, y in cells]
            page.mouse.move(*points[0])
            page.mouse.down()
            for q in points[1:]:
                page.mouse.move(*q, steps=steps)
            page.mouse.up()
            idle()

        def click(x, y, which=None):
            page.mouse.click(*pt(x, y, which))
            idle()

        def painted(rect=None):
            return {(x, y): v for x, y, v in page.evaluate(PAINTED, rect)}

        def focus_map():
            ev(f"{V}.canvas.focus()")

        def calm():
            """Let the toolbar's wrapping settle: the canvas may move a row when a tool's options show or hide."""
            page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))))")

        def press(*keys):
            focus_map()
            for key in keys:
                page.keyboard.press(key)
            calm()

        def clear():
            ev(f"({CLEAR})()")
            settled()

        def choose(terrain):
            if not page.locator(".pane.is-active select[aria-label=Terrain]").is_visible():
                press("b")
            page.select_option(".pane.is-active select[aria-label=Terrain]", terrain)
            focus_map()
            calm()

        def size_to(n):
            press(*["["] * 22)
            steps = ev("[1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 16, 20, 24, 28, 32, 40, 48, 56, 64]").index(n)
            for _ in range(steps):
                page.keyboard.press("]")
            assert ev(f"{ED}.size") == n, ev(f"{ED}.size")

        def value_of(terrain):
            return ev(f"{V}.doc.data.terrains.indexOf('{terrain}') + 1")

        def status():
            return (page.locator(".pane.is-active .pane-status").text_content() or "").strip()

        def open_map(map_id, beside=False):
            page.evaluate(f"worldbuilder.workspace.open('map', '{map_id}', {{ focus: true, beside: {str(beside).lower()} }})")
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{map_id}' && {V}?.loaded && {V}.editing", timeout=20000)

        def view_at(x, y, zoom=4):
            ev(f"{V}.renderer.centreOn({x}, {y}, {zoom})")
            settled()

        def toggle(name, want):
            button = page.locator(".pane.is-active .map-tools button", has_text=name)
            if (button.get_attribute("aria-pressed") == "true") != want:
                button.click()
                focus_map()
                calm()

        def l_corners(cells):
            return [c for c in cells if any((c[0] + d, c[1]) in cells for d in (-1, 1)) and any((c[0], c[1] + d) in cells for d in (-1, 1))]

        open_map(M1)
        view_at(128, 128)
        grass_ramp = [hex_rgb(c) for c in next(t for t in api.get(f"{W}/map-library/terrains").json()["terrains"] if t["id"] == "grassland")["ramp"]]

        # 1. the tool row
        names = page.locator(".pane.is-active .map-tool-group button").all_text_contents()
        pressed = page.locator(".pane.is-active .map-tool-group button[aria-pressed=true]").all_text_contents()
        check("the tool row has eighteen named tools (Height and River from Phase 4; Pin to Ruler from Phase 5) and one of them is pressed (Brush at first)",
              names == ["Move", "Brush", "Eraser", "Fill", "Line", "Rectangle", "Ellipse", "Eyedropper", "Select", "Stamp", "Height", "River", "Pin", "Region", "Path", "Label", "Arrange", "Ruler"] and pressed == ["Brush"],
              f"{names} {pressed}")
        focus_map()
        keyed = []
        for key, tool, label in zip("HBEGLROIMS", ("move", "brush", "eraser", "fill", "line", "rect", "ellipse", "picker", "select", "stamp"),
                                    ("Move", "Brush", "Eraser", "Fill", "Line", "Rectangle", "Ellipse", "Eyedropper", "Select", "Stamp")):
            page.keyboard.press(key.lower())
            keyed.append((ev(f"{ED}.tool") == tool, page.locator(".pane.is-active .map-tool-group button[aria-pressed=true]").all_text_contents() == [label]))
        check("the letter keys H B E G L R O I M S pick their tools while the map has focus", all(a and b for a, b in keyed), str(keyed))
        page.keyboard.press("e")
        page.locator(".pane.is-active input[aria-label^='Brush size']").click()
        page.keyboard.type("b")
        check("typing b in the size box does not switch tools", ev(f"{ED}.tool") == "eraser", ev(f"{ED}.tool"))
        press("b")
        page.keyboard.press("b")

        # 2. the brush
        choose("grassland")
        check("before the first stroke the map's terrain table is empty", ev(f"{V}.doc.data.terrains.length") == 0)
        drag([(60, 80), (80, 80)], steps=4)
        got = painted()
        check("a drag paints the chosen terrain's number in a straight run of cells",
              got == {(x, 80): 1 for x in range(60, 81)} and ev(f"{V}.doc.data.terrains") == ["grassland"], str(sorted(got)[:5]))
        page.wait_for_function(f"!{V}.editor.unsaved", timeout=6000)
        check("the terrain joined the map's table on the server too", table_on_server(M1) == ["grassland"], str(table_on_server(M1)))
        sample = [tuple(cell(x, 80)["first"][:3]) for x in range(62, 79)]
        check("the pixels of painted cells are colours of that terrain's ramp, and a bare cell's isn't",
              all(s in grass_ramp for s in sample) and tuple(cell(70, 90)["first"][:3]) not in grass_ramp, str(set(sample) - set(grass_ramp)))

        # 3. size keys and the tip
        sizes = []
        press("]")
        sizes.append(ev(f"{ED}.size"))
        page.keyboard.press(".")
        sizes.append(ev(f"{ED}.size"))
        page.keyboard.press("[")
        sizes.append(ev(f"{ED}.size"))
        page.keyboard.press(",")
        sizes.append(ev(f"{ED}.size"))
        page.keyboard.press(",")
        sizes.append(ev(f"{ED}.size"))
        up = []
        for _ in range(45):
            page.keyboard.press("]")
            up.append(ev(f"{ED}.size"))
        shown = ev(f"{ED}.sizeInput.value")
        down = []
        for _ in range(45):
            page.keyboard.press("[")
            down.append(ev(f"{ED}.size"))
        check("] and . make the brush larger, [ and , smaller, one at a time from 1; it stops at 1 and at 64",
              sizes == [2, 3, 2, 1, 1] and up[:3] == [2, 3, 4] and up == sorted(up) and up[-1] == 64 and shown == "64"
              and down == sorted(down, reverse=True) and down[-1] == 1 and ev(f"{ED}.sizeInput.value") == "1", f"{sizes} {up} {down}")
        clear()
        size_to(3)
        click(100, 100)
        square = set(painted())
        toggle("Round tip", True)
        click(120, 100)
        plus = {c for c in painted() if c[0] > 110}
        check("one click at size 3 paints 9 cells square and, with Round tip, 5 in a plus",
              square - plus == {(x, y) for x in (99, 100, 101) for y in (99, 100, 101)} - plus and len({c for c in square if c[0] < 110}) == 9
              and plus == {(120, 100), (119, 100), (121, 100), (120, 99), (120, 101)}, f"{sorted(square)} {sorted(plus)}")
        toggle("Round tip", False)
        size_to(1)

        # 4. pixel-perfect
        clear()
        path = [(60, 80)]
        for i in range(30):
            path += [(61 + i, 80 + i), (61 + i, 81 + i)]
        pressed_perfect = page.locator(".pane.is-active .map-tools button", has_text="Pixel-perfect").get_attribute("aria-pressed")
        drag(path)
        got = set(painted())
        check("a staircase drag at size 1 leaves a clean diagonal: no cell with painted neighbours both across and up or down",
              pressed_perfect == "true" and got == {(60 + i, 80 + i) for i in range(31)} and not l_corners(got), f"{len(got)} {l_corners(got)[:3]}")
        toggle("Pixel-perfect", False)
        path = [(60, 120)]
        for i in range(30):
            path += [(61 + i, 120 + i), (61 + i, 121 + i)]
        drag(path)
        got = {c for c in painted() if c[1] >= 120}
        check("with Pixel-perfect off the same staircase keeps its corners", len(l_corners(got)) > 0 and len(got) == 61, f"{len(got)} {len(l_corners(got))}")
        toggle("Pixel-perfect", True)

        # 5. eraser
        clear()
        press("r")
        drag([(60, 80), (80, 90)])
        press("e")
        drag([(55, 85), (85, 85)], steps=3)
        got = painted()
        check("the eraser makes the cells it passes over 0 and touches no others",
              len(got) == 21 * 11 - 21 and not any(y == 85 for _, y in got), str(len(got)))

        # 6. line, rectangle, ellipse
        clear()
        press("l")
        drag([(60, 80), (100, 110)], steps=3)
        want = {tuple(c) for c in page.evaluate(SHAPE, ["line", 60, 80, 100, 110, False])}
        check("the Line tool paints the cells tools.js gives for its two ends", set(painted()) == want and len(want) > 40, f"{len(set(painted()) ^ want)}")
        for tool, key, filled in (("rect", "r", False), ("rect", "r", True), ("ellipse", "o", False), ("ellipse", "o", True)):
            clear()
            press(key)
            toggle("Filled", filled)
            drag([(60, 80), (100, 110)], steps=3)
            want = {tuple(c) for c in page.evaluate(SHAPE, [tool, 60, 80, 100, 110, filled])}
            got = set(painted())
            check(f"the {'filled ' if filled else 'outline '}{'Rectangle' if tool == 'rect' else 'Ellipse'} paints what tools.js gives for its corners",
                  got == want and len(want) > 40, f"{len(got ^ want)} differ, {len(got)} of {len(want)}")
        clear()
        press("r")
        toggle("Filled", False)
        focus_map()
        page.keyboard.down("Shift")
        drag([(60, 80), (100, 95)], steps=3)
        page.keyboard.up("Shift")
        got = set(painted())
        want = {tuple(c) for c in page.evaluate(SHAPE, ["rect", 60, 80, 100, 120, False])}
        xs, ys = [c[0] for c in got], [c[1] for c in got]
        check("Shift keeps a rectangle square", got == want and max(xs) - min(xs) == max(ys) - min(ys) == 40, f"{min(xs)}..{max(xs)} x {min(ys)}..{max(ys)}")
        toggle("Filled", True)

        # 7. fill
        clear()
        press("r")
        toggle("Filled", False)
        drag([(70, 90), (89, 109)])
        choose("forest")
        press("g")
        click(80, 100)
        got = painted()
        ring = {c for c, v in got.items() if v == 1}
        inside = {c for c, v in got.items() if v == 2}
        check("Fill fills the joined area of one terrain and stops at another (a closed ring of 20 by 20 keeps 18 by 18 inside)",
              len(ring) == 76 and inside == {(x, y) for x in range(71, 89) for y in range(91, 109)} and len(got) == 76 + 324, f"{len(ring)} {len(inside)} {len(got)}")
        clear()
        choose("grassland")
        press("l")
        corners = [(150, 132), (158, 140), (150, 148), (142, 140), (150, 132)]
        for a, b in zip(corners, corners[1:]):
            drag([a, b])
        choose("forest")
        press("g")
        click(150, 140)
        got = painted((130, 120, 170, 160))
        inside = {c for c, v in got.items() if v == 2}
        diamond = {(150 + dx, 140 + dy) for dx in range(-7, 8) for dy in range(-7, 8) if abs(dx) + abs(dy) <= 7}
        check("a gap that is only diagonal (a diamond of single-cell lines) does not let a fill leak",
              inside == diamond and len(got) == 113 + 32, f"{len(inside)} inside, {len(got)} in all")

        # 7b. the big fill
        clear()
        open_map(M2)
        view_at(512, 512)
        choose("grassland")
        press("g")
        page.evaluate("""() => {
          const view = worldbuilder.workspace.activePane.view, ed = view.editor, r = view.renderer;
          const out = window.__fill = { gap: 0, longtasks: [], tClick: 0, tSet: 0, tFrame: 0, done: false };
          new PerformanceObserver((list) => { for (const e of list.getEntries()) out.longtasks.push(e.duration); }).observe({ entryTypes: ['longtask'] });
          let kept = 0;
          Object.defineProperty(ed, 'lastFill', { get: () => kept, set: (v) => { kept = v; if (out.tClick && !out.tSet) out.tSet = performance.now(); } });
          view.canvas.addEventListener('pointerdown', () => { out.tClick = performance.now(); }, { capture: true, once: true });
          let last = performance.now();
          const loop = () => {
            const t = performance.now();
            if (out.tClick) out.gap = Math.max(out.gap, t - last);
            last = t;
            if (out.tSet && !out.tFrame && r.pending === 0 && !ed.filling) out.tFrame = t;
            if (!out.tFrame || t - out.tFrame < 300) requestAnimationFrame(loop); else out.done = true;
          };
          requestAnimationFrame(loop);
        }""")
        page.mouse.click(*pt(512, 512))
        page.wait_for_function("window.__fill.done", timeout=20000)
        fill = page.evaluate("window.__fill")
        every = page.evaluate(f"(() => {{ const m = {V}.model, v = m.terrain; for (let i = 0; i < v.length; i += 1) if (v[i] !== 1) return false; return true; }})()")
        to_set, to_frame = fill["tSet"] - fill["tClick"], fill["tFrame"] - fill["tClick"]
        longest = max(fill["longtasks"], default=0)
        check(f"filling a clear 1024 x 1024 map (1,048,576 cells): every cell set after {to_set:.0f} ms and drawn after {to_frame:.0f} ms (under 300), "
              f"longest gap between frames {fill['gap']:.0f} ms, {len(fill['longtasks'])} long tasks (longest {longest:.0f} ms, none over 100)",
              every and to_frame < 300 and longest < 100, f"{fill}")
        open_map(M1)
        view_at(128, 128)

        # 8. eyedropper
        clear()
        choose("grassland")
        press("r")
        toggle("Filled", True)
        drag([(60, 80), (64, 84)])
        choose("forest")
        drag([(70, 80), (74, 84)])
        press("b")
        page.keyboard.press("i")
        click(62, 82)
        first = (ev(f"{ED}.terrainSelect.value"), ev(f"{ED}.tool"))
        press("r")
        page.keyboard.press("i")
        click(72, 82)
        second = (ev(f"{ED}.terrainSelect.value"), ev(f"{ED}.tool"))
        press("l")
        page.keyboard.press("i")
        click(120, 120)
        third = ev(f"{ED}.tool")
        check("the eyedropper picks a painted cell's terrain and goes back to the tool used before; on a bare cell it chooses the eraser",
              first == ("grassland", "brush") and second == ("forest", "rect") and third == "eraser", f"{first} {second} {third}")

        # 9. select
        clear()
        choose("forest")
        press("r")
        drag([(100, 100), (105, 105)])
        block = set(painted())
        values = set(painted().values())
        press("m")
        drag([(98, 98), (107, 107)], steps=3)
        check("a drag with the Select tool selects the cells it covers", ev(f"{ED}.selection") == {"x": 98, "y": 98, "w": 10, "h": 10}, str(ev(f"{ED}.selection")))
        drag([(101, 101), (121, 101)], steps=4)
        lifted = painted((90, 90, 130, 115))
        floating = ev(f"{ED}.floating !== null")
        press("Enter")
        moved = set(painted())
        check("dragging inside the selection lifts the cells: while they float their old place is already unpainted",
              not lifted and floating, f"{len(lifted)} {floating}")
        check("after Enter the new place holds the same cells, 20 further along, and the old place stays bare",
              moved == {(x + 20, y) for x, y in block} and not any(x < 110 for x, _ in moved), f"{len(moved)} {len(block)}")
        press("Control+z")
        check("one Ctrl+Z puts the moved cells back where they were, and the new place bare", set(painted()) == block, f"{len(painted())}")
        page.keyboard.press("Escape")
        drag([(98, 98), (107, 107)], steps=3)
        page.keyboard.press("Delete")
        check("Delete erases the selected cells", not painted(), str(len(painted())))
        page.keyboard.press("Control+z")
        check("... and Ctrl+Z brings them back", set(painted()) == block)
        page.keyboard.press("Control+c")
        forest_in_1 = ev(f"{V}.doc.data.terrains.indexOf('forest') + 1")
        open_map(M3, beside=True)
        view_at(64, 64, 2)
        check("Map 03 has an empty terrain table to begin with", ev(f"{V}.doc.data.terrains.length") == 0)
        press("Control+v")
        page.wait_for_function(f"!!{ED}.floating", timeout=6000)
        press("Enter")
        idle()
        pasted = painted()
        check("a copy pasted into another map holds that map's own number for the same terrain",
              set(pasted) == {(x - 98, y - 98) for x, y in block} and set(pasted.values()) == {1} and forest_in_1 != 1
              and ev(f"{V}.doc.data.terrains") == ["forest"], f"{set(pasted.values())} {forest_in_1} {ev(f'{V}.doc.data.terrains')}")
        press("Control+v")
        page.wait_for_function(f"!!{ED}.floating", timeout=6000)
        press("Escape")
        check("Escape cancels a paste: nothing floats and the cells are as they were", ev(f"{ED}.floating") is None and painted() == pasted)
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_function("worldbuilder.workspace.panes.length === 1")
        page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{M1}' && {V}?.editing", timeout=8000)
        view_at(128, 128)

        # 10. stamps
        clear()
        press("s")
        stamp_id = ev(f"{ED}.stampSelect.value")
        click(100, 150)
        placed = ev(f"{V}.stamps.count")
        page.wait_for_function(f"!{ED}.unsaved", timeout=6000)
        saved_stamps = api.get(f"{W}/maps/{M1}/overlays").json()["stamps"]
        check("the Stamp tool places the chosen stamp where it is clicked, and it reaches the server",
              placed == 1 and len(saved_stamps) == 1 and saved_stamps[0]["stamp"] == stamp_id, f"{placed} {saved_stamps}")
        focus_map()
        page.keyboard.down("Alt")
        click(100, 150)
        page.keyboard.up("Alt")
        page.wait_for_function(f"!{ED}.unsaved", timeout=6000)
        check("Alt and click takes a stamp away, also on the server",
              ev(f"{V}.stamps.count") == 0 and api.get(f"{W}/maps/{M1}/overlays").json()["stamps"] == [])
        toggle("Scatter", True)
        size_to(10)
        row = [(70 + i, 150) for i in range(0, 61)]
        drag(row)
        first_count = ev(f"{V}.stamps.count")
        drag(row)
        again = ev(f"{V}.stamps.count")
        press("Control+z")
        after_undo = ev(f"{V}.stamps.count")
        check(f"Scatter places several stamps in a drag ({first_count}), a second drag over the same area adds none, and one Ctrl+Z takes the drag's away",
              first_count >= 3 and again == first_count and after_undo == 0, f"{first_count} {again} {after_undo}")
        page.wait_for_function(f"!{ED}.unsaved", timeout=6000)
        check("... and the server agrees", api.get(f"{W}/maps/{M1}/overlays").json()["stamps"] == [])
        toggle("Scatter", False)
        size_to(1)

        # 11. undo keys
        clear()
        choose("grassland")
        press("b")
        drag([(60, 100), (90, 100)], steps=3)
        full = set(painted())
        press("Control+z")
        a = painted()
        page.keyboard.press("Control+y")
        b = set(painted())
        page.keyboard.press("Control+z")
        c = painted()
        page.keyboard.press("Control+Shift+z")
        d = set(painted())
        check("Ctrl+Z undoes a stroke, Ctrl+Y and Ctrl+Shift+Z redo it, with the map focused",
              not a and b == full and not c and d == full and len(full) == 31, f"{len(a)} {len(b)} {len(c)} {len(d)}")
        steps_before = ev(f"{ED}.undo.done.length")
        page.locator(".pane.is-active input[aria-label^='Brush size']").click()
        page.keyboard.type("5")
        page.keyboard.press("Control+z")
        check("Ctrl+Z in the size box leaves the map's cells and its steps alone",
              set(painted()) == full and ev(f"{ED}.undo.done.length") == steps_before)
        focus_map()
        ev("document.querySelector('.doc-item').focus()")
        on_row = ev("document.activeElement.classList.contains('doc-item')")
        page.keyboard.press("Control+z")
        check("Ctrl+Z with focus on the sidebar doesn't change the map", on_row and set(painted()) == full and ev(f"{ED}.undo.done.length") == steps_before, str(on_row))
        ev(f"{ED}.setSize(1)")
        # Alt+Z: the app's one Undo, after deleting a card (its sidebar row's menu)
        row = page.locator(".doc-item[data-kind='card']").first
        card_id = row.get_attribute("data-id")
        title = row.locator(".doc-title").text_content()
        row.click(button="right")
        page.locator("[role=menu] [role=menuitem]", has_text="Delete").click()
        page.locator("dialog.dialog button[type=submit], dialog.dialog button.danger").last.click()
        page.wait_for_function("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Moved'))", timeout=6000)
        gone = api.get(f"{W}/cards/{card_id}").status_code == 404
        focus_map()
        page.keyboard.press("Alt+z")
        page.wait_for_function("![...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Moved'))", timeout=4000)
        deadline = time.time() + 6
        back = False
        while time.time() < deadline and not back:
            back = api.get(f"{W}/cards/{card_id}").status_code == 200
            time.sleep(0.2)
        # Restoring the card opens it, in the pane the map was in: the map's tab is behind it
        # now, and what it held was sent as it closed. Open the map again to see it as it is.
        open_map(M1)
        view_at(128, 128)
        check("Alt+Z brings back the card just deleted and the map's stroke is still painted (Alt+Z didn't undo the map)",
              gone and back and set(painted()) == full and cell_on_server(M1, 60, 100) == 1, f"{title}: gone {gone} back {back} {len(painted())}")
        page.wait_for_function(f"!{ED}.unsaved", timeout=6000)

        # 12. autosave and its status
        clear()
        page.wait_for_function(f"!{ED}.unsaved", timeout=6000)
        press("b")
        drag([(60, 170), (70, 170)], steps=2)
        shown = status()
        t0 = time.time()
        page.wait_for_function("document.querySelector('.pane.is-active .pane-status').textContent.includes('Saved') "
                               "&& !document.querySelector('.pane.is-active .pane-status').textContent.includes('Unsaved')", timeout=4000)
        took = time.time() - t0
        check(f"after a stroke the status says Unsaved, then Saved within 4 s ({took:.1f} s), and the server holds the cells",
              shown == "Unsaved" and took < 4 and cell_on_server(M1, 60, 170) == 1 and cell_on_server(M1, 70, 170) == 1, f"{shown!r} {took}")
        drag([(60, 172), (70, 172)], steps=2)
        t0 = time.time()
        page.evaluate("window.dispatchEvent(new Event('blur'))")
        page.wait_for_function("document.querySelector('.pane.is-active .pane-status').textContent.includes('Saved') "
                               "&& !document.querySelector('.pane.is-active .pane-status').textContent.includes('Unsaved')", timeout=1000)
        took = time.time() - t0
        check(f"a stroke is saved when the window loses focus, well before the idle wait ({took * 1000:.0f} ms)",
              took < 1 and cell_on_server(M1, 60, 172) == 1 and cell_on_server(M1, 70, 172) == 1)
        drag([(60, 174), (70, 174)], steps=2)
        ev(f"clearTimeout({ED}.saveTimer)")
        ev(f"(async () => {{ await {ED}.prepare(); {ED}.sendLeaving(); }})()")
        deadline = time.time() + 3
        while time.time() < deadline and cell_on_server(M1, 70, 174) != 1:
            time.sleep(0.2)
        check("the page-going path (prepare, then sendLeaving) gets the cells to the server with no autosave in between",
              cell_on_server(M1, 60, 174) == 1 and cell_on_server(M1, 70, 174) == 1 and ev(f"{ED}.status") == "dirty")
        page.evaluate(f"{V}.save()")
        page.wait_for_function(f"!{ED}.unsaved", timeout=6000)

        # 13. the library
        clear()
        page.locator(".pane.is-active button[aria-label='Terrains']").click()
        page.locator("[role=menu] [role=menuitem]", has_text="New terrain").click()
        dialog = page.locator("dialog.dialog")
        dialog.locator("input[name=name]").fill("Terrain A")
        dialog.locator("button[type=submit]").click()
        dialog.wait_for(state="hidden", timeout=6000)
        page.wait_for_function(f"{ED}.terrainSelect.selectedOptions[0]?.textContent === 'Terrain A'", timeout=6000)
        group = ev(f"{ED}.terrainSelect.selectedOptions[0].parentElement.label")
        own = ev(f"{ED}.terrainId")
        focus_map()
        click(100, 100)
        page.wait_for_function(f"{V}.model.terrain[100 * {V}.model.stride + 100] > 0", timeout=6000)
        check("New terrain makes “Terrain A”, listed under This world's, and it paints",
              group == "This world's" and ev(f"{V}.model.terrain[100 * {V}.model.stride + 100]") == value_of(own) > 0
              and own in table_on_server(M1) + ev(f"{V}.doc.data.terrains"), f"{group} {own}")
        page.locator(".pane.is-active button[aria-label='Terrains']").click()
        own_items = [(i.text_content(), i.is_disabled()) for i in page.locator("[role=menu] [role=menuitem]").all()]
        page.keyboard.press("Escape")
        choose("grassland")
        page.locator(".pane.is-active button[aria-label='Terrains']").click()
        built_in = [(i.text_content(), i.is_disabled()) for i in page.locator("[role=menu] [role=menuitem]").all()]
        page.keyboard.press("Escape")
        check("Edit… and Delete… are disabled for a built-in terrain (and on for the world's own)",
              [d for t, d in built_in] == [False, True, True] and [d for t, d in own_items] == [False, False, False], f"{built_in} {own_items}")
        buffer = io.BytesIO()
        Image.new("RGBA", (6, 4), (200, 60, 60, 255)).save(buffer, "PNG")
        press("s")   # the Stamps menu belongs to the Stamp tool's options
        page.locator(".pane.is-active button[aria-label='Stamps']").click()
        page.locator("[role=menu] [role=menuitem]", has_text="Upload a stamp").click()
        dialog.locator("input[type=file]").set_input_files(files=[{"name": "stamp.png", "mimeType": "image/png", "buffer": buffer.getvalue()}])
        dialog.locator("input[name=name]").fill("Stamp 01")
        dialog.locator("button[type=submit]").click()
        dialog.wait_for(state="hidden", timeout=6000)
        page.wait_for_function(f"{ED}.stampSelect.selectedOptions[0]?.textContent === 'Stamp 01'", timeout=6000)
        group = ev(f"{ED}.stampSelect.selectedOptions[0].parentElement.label")
        own_stamp = ev(f"{ED}.stampId")
        press("s")
        before = ev(f"{V}.stamps.count")
        click(150, 150)
        check("Upload a stamp adds “Stamp 01” to the list under This world's, and it can be placed",
              group == "This world's" and ev(f"{V}.stamps.count") == before + 1
              and any(s["stamp"] == own_stamp for s in ev(f"[...{V}.stamps.byId.values()]")), f"{group} {own_stamp}")
        page.wait_for_function(f"!{ED}.unsaved", timeout=6000)

        # 14. a second pane only looks
        clear()
        press("b")
        drag([(60, 100), (70, 100)])
        page.wait_for_function(f"!{ED}.unsaved", timeout=6000)   # the pane that opens beside loads what is saved
        page.evaluate("worldbuilder.workspace.split(worldbuilder.workspace.activePane)")
        page.wait_for_function("worldbuilder.workspace.panes.length === 2 && worldbuilder.workspace.panes[1].view?.loaded")
        page.wait_for_function("worldbuilder.workspace.panes[1].view.root.classList.contains('is-view-only')", timeout=5000)
        shown = (page.locator(".pane").nth(0).locator(".map-tools").is_visible(), page.locator(".pane").nth(1).locator(".map-tools").is_visible())
        ev("worldbuilder.workspace.panes[1].view.renderer.centreOn(65, 100, 4)")
        settled(1)
        snapshot = lambda: ev("[...worldbuilder.workspace.panes[1].view.model.terrain].reduce((s, v, i) => s + (v ? i + v : 0), 0)")  # noqa: E731
        before = snapshot()
        g = page.evaluate(GEO, 1)
        page.mouse.move(*point(g, 80, 110))
        page.mouse.down()
        page.mouse.move(*point(g, 100, 110), steps=5)
        page.mouse.up()
        check("a second pane on the same map has no tool row and a drag there changes no cells",
              shown == (True, False) and snapshot() == before and ev("worldbuilder.workspace.panes[1].view.editor.undo.done.length") == 0
              and ev("worldbuilder.workspace.panes[0].view.model.terrain.reduce((n, v) => n + (v ? 1 : 0), 0)") == 11, f"{shown}")
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.panes[1])")
        page.wait_for_function("worldbuilder.workspace.panes.length === 1")
        page.wait_for_function(f"{V}.editing", timeout=8000)
        view_at(128, 128)

        # 15. how soon a stroke shows
        clear()
        choose("grassland")
        press("b")
        size_to(1)
        page.evaluate("""() => {
          const view = worldbuilder.workspace.activePane.view, r = view.renderer, ed = view.editor, c = view.canvas, ctx = c.getContext('2d');
          const parse = (s) => s.startsWith('#') ? [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16)) : (s.match(/[\\d.]+/g) || []).slice(0, 3).map(Number);
          const frame = parse(view.tokens.frame), paper = parse(view.tokens.paper);
          const ramp = ed.library.terrain('grassland').ramp.map(parse);
          const mix = (a) => a.map((v, i) => v * 0.65 + frame[i] * 0.35);   // under the brush's outline
          const distance = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]));
          const L = window.__lat = { done: [], cur: null, p: null };
          c.addEventListener('pointermove', (e) => {
            if (view.painting == null) return;
            const cell = ed.cellOf(e);
            const cur = L.cur = { t: performance.now(), x: cell.x, y: cell.y, seen: false };
            L.p = new Promise((resolve) => { cur.resolve = resolve; });
          }, { capture: true });
          const original = r.onFrame;
          r.onFrame = () => {
            // The frame is drawn here; reading its pixel back (getImageData, a GPU
            // readback of several ms) is the check's own cost, so it isn't counted.
            const drawn = performance.now();
            original();
            const cur = L.cur;
            if (!cur || cur.seen) return;
            const px = ctx.getImageData(r.left + cur.x * r.zoom + 1, r.top + cur.y * r.zoom + 1, 1, 1).data;
            const got = [px[0], px[1], px[2]];
            if (Math.min(...ramp.map((c) => distance(got, mix(c)))) < distance(got, mix(paper))) {
              cur.seen = true;
              L.done.push(drawn - cur.t);
              cur.resolve();
            }
          };
        }""")
        g = page.evaluate(GEO, None)
        page.mouse.move(*point(g, 40, 120))
        page.mouse.down()
        for i in range(1, 4):
            page.mouse.move(*point(g, 40 + i, 120))
            page.evaluate("Promise.race([window.__lat.p, new Promise((r) => setTimeout(r, 400))])")
        page.evaluate("window.__lat.done.length = 0")
        for i in range(4, 64):
            page.mouse.move(*point(g, 40 + i, 120))
            page.evaluate("Promise.race([window.__lat.p, new Promise((r) => setTimeout(r, 400))])")
        page.mouse.up()
        idle()
        lat = page.evaluate("window.__lat.done")
        median, worst = statistics.median(lat), max(lat) if lat else 0
        check(f"a brush move at size 1 shows in the canvas within one frame: median {median:.1f} ms, worst {worst:.1f} ms over {len(lat)} of 60 moves "
              "(headless Edge: script time at the frame, not the screen)",
              len(lat) >= 30 and median <= 17 and worst < 50, f"{sorted(round(x) for x in lat)}")

        # 16. names and contrast
        press("b")
        found = page.evaluate(UNNAMED, ".pane.is-active") + page.evaluate(CONTRAST, ".pane.is-active")
        check("names and contrast in the active pane with the tool row showing", not found and page.locator(".pane.is-active .map-tools").is_visible(),
              "; ".join(map(str, found[:4])))
        if SHOTS:
            page.screenshot(path=str(SHOTS / "map2_paint.png"))
        errors = [e for e in errors if "status of 409" not in e and "status of 422" not in e]
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    if errors and len(results) and results[-1] is not False:
        print("page or console errors so far: " + "; ".join(errors[:4]))
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
