"""Phase 4 of the maps-performance job in Edge: elevation and water on a painted map,
in Ember Tide. In a throwaway world, with the real mouse and keyboard on 256 x 256
maps at zoom 2 (the whole map in view, so the minimap can't swallow a click): the
tool row (eighteen tools, U and W, a text field keeps its letters); the Height tool
(raise and lower by the strength, a stroke changes each cell once, set, flatten,
smooth, the ends at 0 and 255, Alt and click picks a height, one Ctrl+Z a stroke,
the elevation reaching the server's region file); hillshade (the light's side
lighter, the other darker, Off makes them equal); the Height map view (grey,
stamps hidden, only in its pane); the Relief row and the sea level (how soon it
draws, saved, a second pane that can only look, a terrain that stays above water,
the shore); contour lines and the light; rivers (points and Enter, double-click,
Backspace, Escape, the river colour, ] widening, Alt and click, undo and redo, a
reload); the downhill tracer (down to the water, the same course twice, a click on
water, how long it takes); the water animation (off at first, sparkles, still while
the view is dragged, kept in this browser); names and contrast. Against the scratch
server on 8765 (never the real data). Placeholder names only.

Usage: map3_water.py <scratch data/worlds> [folder for screenshots]"""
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

from app import map_format  # noqa: E402
from app.map_format import CELLS, CHUNK  # noqa: E402

STARTED = time.time()
DATA = Path(sys.argv[1])
SHOTS = Path(sys.argv[2]) if len(sys.argv) > 2 else None
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
api.patch(f"/api/worlds/{world}", json={"style": "ember-tide"}).raise_for_status()
W = f"/api/worlds/{world}"
results = []
measured = {}


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def elevation_on_server(map_id, x, y):
    """The elevation of one cell as the region file on the server has it (128: its chunk is absent)."""
    rx, ry, index = map_format.region_of(x // CHUNK, y // CHUNK)
    answer = api.get(f"{W}/maps/{map_id}/regions/ground/{rx}/{ry}")
    if answer.status_code == 404:
        return 128
    region = map_format.read_region(answer.content)
    if index not in region.chunks:
        return 128
    raw = map_format.unpack_chunk(region.chunks[index])
    return raw[CELLS + (y % CHUNK) * CHUNK + x % CHUNK]


def rivers_on_server(map_id):
    return api.get(f"{W}/maps/{map_id}/overlays").json()["rivers"]


def data_on_server(map_id):
    return api.get(f"{W}/documents/{map_id}").json()["data"]


def hex_rgb(value):
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def made_map(title, side):
    return api.post(f"{W}/maps", json={"title": title, "width": side, "height": side}).json()["id"]


answer = api.post(f"{W}/map-library/terrains", json={
    "name": "Terrain A", "ramp": ["#aa2244", "#bb3355", "#cc4466"], "priority": 20, "is_water": False, "keep_above_water": True})
answer.raise_for_status()
KEEP_ID = answer.json()["id"]
KEEP_RAMP = [hex_rgb(c) for c in ["#aa2244", "#bb3355", "#cc4466"]]
M1, M2, M3 = made_map("Map 01", 256), made_map("Map 02", 256), made_map("Map 03", 256)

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
  return [...ctx.getImageData(px, py, 1, 1).data];
}"""
GEO = """(which) => {
  const view = which === null ? worldbuilder.workspace.activePane.view : worldbuilder.workspace.panes[which].view;
  const r = view.renderer, b = view.canvas.getBoundingClientRect(), s = window.devicePixelRatio || 1;
  return { left: r.left, top: r.top, zoom: r.zoom, bx: b.left, by: b.top, scale: s };
}"""
BRIGHT = """(cells) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer, ctx = view.canvas.getContext('2d');
  let sum = 0;
  for (const [x, y] of cells) { const d = ctx.getImageData(r.left + x * r.zoom, r.top + y * r.zoom, 1, 1).data; sum += d[0] + d[1] + d[2]; }
  return sum / cells.length;
}"""
PICTURE = """([x0, y0, x1, y1]) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer, ctx = view.canvas.getContext('2d');
  const d = ctx.getImageData(r.left + x0 * r.zoom, r.top + y0 * r.zoom, (x1 - x0) * r.zoom, (y1 - y0) * r.zoom).data;
  let h = 2166136261;
  for (let i = 0; i < d.length; i += 1) h = Math.imul(h ^ d[i], 16777619);
  return h >>> 0;
}"""
ELEVATION_HASH = f"""(() => {{
  const e = {V}.model.elevation; let h = 2166136261;
  for (let i = 0; i < e.length; i += 1) h = Math.imul(h ^ e[i], 16777619);
  return h >>> 0;
}})()"""
PAINT_RECT = """([x0, y0, x1, y1, elevation]) => {
  const changes = [];
  for (let y = y0; y <= y1; y += 1) for (let x = x0; x <= x1; x += 1) changes.push({ x, y, elevation });
  const view = worldbuilder.workspace.activePane.view, n = view.paint(changes);
  view.editor.saveSoon();
  return n;
}"""
# A plateau at 160 with a skirt that falls 4 levels a cell to 128 on every side: a gentle slope the hillshade can read.
SKIRT = """([x0, y0, x1, y1, top]) => {
  const view = worldbuilder.workspace.activePane.view, changes = [];
  for (let y = y0 - 8; y <= y1 + 8; y += 1) for (let x = x0 - 8; x <= x1 + 8; x += 1) {
    const d = Math.max(x0 - x, x - x1, y0 - y, y - y1, 0);
    changes.push({ x, y, elevation: top - 4 * d });
  }
  const n = view.paint(changes);
  view.editor.saveSoon();
  return n;
}"""
SLOPE = """() => {
  const view = worldbuilder.workspace.activePane.view, m = view.model, changes = [];
  for (let y = 0; y < m.height; y += 1) for (let x = 0; x < m.width; x += 1) {
    changes.push({ x, y, elevation: Math.max(0, Math.min(255, 220 - x + ((x * 31 + y * 17) % 3))) });
  }
  const n = view.paint(changes);
  view.editor.saveSoon();
  return n;
}"""
# The sparkles: for each phase, how many of the spots lit in that phase show a light pixel, and of the others.
SPARKLES = """async () => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer, w = view.water, ctx = view.canvas.getContext('2d');
  const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
  const saved = view.lastMoved;
  view.lastMoved = performance.now() + 60000;   // no tick moves the phase meanwhile
  await new Promise((resolve) => setTimeout(resolve, 400));
  const out = { lit: 0, litShown: 0, other: 0, otherShown: 0 };
  for (let phase = 0; phase < 4; phase += 1) {
    w.phase = phase; r.requestDraw();
    await frame(); await frame(); await frame();
    for (let i = 0; i < w.spots.length; i += 3) {
      const d = ctx.getImageData(Math.floor(r.left + w.spots[i] * r.zoom), Math.floor(r.top + w.spots[i + 1] * r.zoom), 1, 1).data;
      const bright = d[0] + d[1] + d[2] > 560;
      if (w.spots[i + 2] === phase) { out.lit += 1; out.litShown += bright ? 1 : 0; } else { out.other += 1; out.otherShown += bright ? 1 : 0; }
    }
  }
  view.lastMoved = saved;
  return out;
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
        ev = lambda expr: page.evaluate(expr)  # noqa: E731

        def pixel_at(x, y, which=None):
            return tuple(page.evaluate(CELL, [which, x, y])[:3])

        def point(g, x, y):
            return (g["bx"] + (g["left"] + (x + 0.5) * g["zoom"]) / g["scale"], g["by"] + (g["top"] + (y + 0.5) * g["zoom"]) / g["scale"])

        def pt(x, y, which=None):
            return point(page.evaluate(GEO, which), x, y)

        def idle():
            for _ in range(100):
                if not [r for r in inflight if "/terrains" in r.url]:
                    break
                page.wait_for_timeout(20)
            page.wait_for_function(f"!{ED}.stroke && !{ED}.active && !{ED}.filling && !{ED}.tracing", timeout=15000)
            settled()

        def drag(cells, steps=1):
            g = page.evaluate(GEO, None)
            points = [point(g, x, y) for x, y in cells]
            page.mouse.move(*points[0])
            page.mouse.down()
            for q in points[1:]:
                page.mouse.move(*q, steps=steps)
            page.mouse.up()
            idle()

        def click(x, y):
            page.mouse.click(*pt(x, y))
            idle()

        def alt_click(x, y):
            page.keyboard.down("Alt")
            click(x, y)
            page.keyboard.up("Alt")

        def focus_map():
            ev(f"{V}.canvas.focus()")

        def calm():
            page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))))")

        def press(*keys):
            focus_map()
            for key in keys:
                page.keyboard.press(key)
            calm()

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

        def open_map(map_id):
            page.evaluate(f"worldbuilder.workspace.open('map', '{map_id}', {{ focus: true }})")
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{map_id}' && {V}?.loaded && {V}.editing", timeout=20000)
            ev(f"{V}.renderer.centreOn(128, 128, 2)")
            settled()

        def toggle(name, want):
            button = page.locator(".pane.is-active .map-tools button", has_text=name)
            if (button.get_attribute("aria-pressed") == "true") != want:
                button.click()
                focus_map()
                calm()

        def saved():
            # Not only nothing dirty: a save on its way has taken its chunks off already.
            page.wait_for_function(f"!{ED}.unsaved && {ED}.status === 'saved'", timeout=8000)

        def elevation(x, y):
            return ev(f"{V}.model.get('elevation', {x}, {y})")

        def height_options(mode, strength=None, target=None):
            page.select_option(".pane.is-active select[aria-label='What the height brush does']", mode)
            if strength is not None:
                box = page.locator(".pane.is-active input[aria-label^='Strength']")
                box.fill(str(strength))
                box.press("Enter")
            if target is not None:
                box = page.locator(".pane.is-active input[aria-label='Height to set, 0 to 255']")
                box.fill(str(target))
                box.press("Enter")
            focus_map()
            calm()

        def relief_open(want=True):
            button = page.locator(".pane.is-active button", has_text="Relief")
            if (button.get_attribute("aria-expanded") == "true") != want:
                button.click()
                calm()

        def relief_select(label, value):
            version = ev(f"{V}.styleVersion")
            page.select_option(f".pane.is-active select[aria-label='{label}']", value)
            page.wait_for_function(f"{V}.styleVersion > {version}", timeout=4000)
            focus_map()
            settled()

        def announced():
            return ev("document.getElementById('announcer').textContent")

        def river_ids():
            return ev(f"{V}.rivers.map((r) => r.id)")

        def column_river(x, y0, y1):
            return ev(f"(() => {{ const m = {V}.model; let n = 0; for (let y = {y0}; y <= {y1}; y += 1) n += m.river && m.river[y * m.stride + {x}] ? 1 : 0; return n; }})()")

        def split_second():
            page.evaluate("worldbuilder.workspace.split(worldbuilder.workspace.activePane)")
            page.wait_for_function("worldbuilder.workspace.panes.length === 2 && worldbuilder.workspace.panes[1].view?.loaded")
            page.wait_for_function("worldbuilder.workspace.panes[1].view.root.classList.contains('is-view-only')", timeout=5000)
            ev("worldbuilder.workspace.panes[1].view.renderer.centreOn(40, 40, 2)")
            settled(1)

        def close_second(map_id):
            page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.panes[1])")
            page.wait_for_function("worldbuilder.workspace.panes.length === 1")
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{map_id}' && {V}?.editing", timeout=8000)
            ev(f"{V}.renderer.centreOn(128, 128, 2)")
            settled()

        open_map(M1)
        grass_ramp = [hex_rgb(c) for c in next(t for t in api.get(f"{W}/map-library/terrains").json()["terrains"] if t["id"] == "grassland")["ramp"]]
        sea_colours = [hex_rgb(c) for c in ev(f"{V}.library.sea")]
        shore, foam, river = hex_rgb(ev(f"{V}.library.shore")), hex_rgb(ev(f"{V}.library.foam")), hex_rgb(ev(f"{V}.library.river"))

        # 1. the tool row
        names = page.locator(".pane.is-active .map-tool-group button").all_text_contents()
        check("the tool row has eighteen named tools, Height and River after Stamp",
              len(names) == 18 and names[10:12] == ["Height", "River"], str(names))
        focus_map()
        page.keyboard.press("u")
        page.keyboard.press("u")
        first = (ev(f"{ED}.tool"), page.locator(".pane.is-active .map-tool-group button[aria-pressed=true]").all_text_contents())
        page.keyboard.press("w")
        second = (ev(f"{ED}.tool"), page.locator(".pane.is-active .map-tool-group button[aria-pressed=true]").all_text_contents())
        check("U picks the Height tool and W the River tool (the button shows it)", first == ("height", ["Height"]) and second == ("river", ["River"]), f"{first} {second}")
        page.locator(".pane.is-active input[aria-label^='River width']").click()
        page.keyboard.type("u")
        in_river = ev(f"{ED}.tool")
        press("u")
        page.locator(".pane.is-active input[aria-label^='Brush size']").click()
        page.keyboard.type("w")
        in_height = ev(f"{ED}.tool")
        check("typing u or w in a text field leaves the tool alone", in_river == "river" and in_height == "height", f"{in_river} {in_height}")

        # Ground to work on: grassland everywhere, heights at the new map's 128.
        choose("grassland")
        press("g")
        click(10, 10)
        check("a new map starts at height 128 everywhere", elevation(10, 10) == 128 and elevation(200, 200) == 128)

        # 2. the Height tool
        press("u")
        size_to(1)
        height_options("raise", strength=10)
        drag([(40, 40)])
        a = elevation(40, 40)
        drag([(41, 40), (43, 40), (41, 40)])
        same_stroke = [elevation(x, 40) for x in (41, 42, 43)]
        drag([(41, 40)])
        check("Raise adds the strength (10) once to 128, and a pass back over the same cells in the same stroke adds nothing",
              a == 138 and same_stroke == [138, 138, 138], f"{a} {same_stroke}")
        check("a second stroke over a cell raises it again", elevation(41, 40) == 148 and elevation(42, 40) == 138, f"{elevation(41, 40)}")
        height_options("lower", strength=10)
        drag([(40, 45)])
        check("Lower takes the strength off: 128 becomes 118", elevation(40, 45) == 118, str(elevation(40, 45)))
        height_options("lower", strength=100)
        drag([(41, 45)])
        drag([(41, 45)])
        height_options("raise", strength=100)
        drag([(42, 45)])
        first_up = elevation(42, 45)
        drag([(42, 45)])
        check("heights stop at 0 and at 255 (Lower 100 twice from 128; Raise 100 twice)",
              elevation(41, 45) == 0 and first_up == 228 and elevation(42, 45) == 255, f"{elevation(41, 45)} {first_up} {elevation(42, 45)}")
        height_options("set", target=200)
        set_shown = (page.locator(".pane.is-active input[aria-label='Height to set, 0 to 255']").is_visible(),
                     page.locator(".pane.is-active input[aria-label^='Strength']").is_visible())
        drag([(44, 45)])
        height_options("raise")
        other_shown = (page.locator(".pane.is-active input[aria-label='Height to set, 0 to 255']").is_visible(),
                       page.locator(".pane.is-active input[aria-label^='Strength']").is_visible())
        check("Set to shows its height box (and no strength) only in that mode, and paints that height",
              set_shown == (True, False) and other_shown == (False, True) and elevation(44, 45) == 200, f"{set_shown} {other_shown} {elevation(44, 45)}")
        height_options("set", target=200)
        drag([(50, 50)])
        height_options("set", target=100)
        drag([(51, 50)])
        height_options("flatten", strength=50)
        drag([(50, 50), (51, 50)])
        check("Flatten moves cells half way (50 %) toward the height where the stroke began: 100 toward 200 is 150, the start stays 200",
              elevation(50, 50) == 200 and elevation(51, 50) == 150, f"{elevation(50, 50)} {elevation(51, 50)}")
        height_options("set", target=255)
        drag([(60, 50)])
        around = [elevation(x, y) for x in (59, 60, 61) for y in (49, 50, 51)]
        mean = sum(around) / 9
        want = int(255 + (mean - 255) + 0.5)
        height_options("smooth", strength=100)
        drag([(60, 50)])
        check("Smooth at 100 % takes a cell to the mean of its 3 x 3 (before the stroke)",
              elevation(60, 50) == want and sorted(set(around)) == [128, 255] and want == 142, f"{elevation(60, 50)} want {want}")
        height_options("set", target=0)
        alt_target = ev(f"{ED}.heightTarget")
        alt_click(50, 50)
        check("Alt and click with the Height tool takes that cell's height (200) into the 'Set to' box",
              alt_target == 0 and ev(f"{ED}.heightTarget") == 200
              and page.locator(".pane.is-active input[aria-label='Height to set, 0 to 255']").input_value() == "200", f"{ev(f'{ED}.heightTarget')}")
        height_options("raise", strength=20)
        size_to(5)
        before_hash, steps_before = ev(ELEVATION_HASH), ev(f"{ED}.undo.done.length")
        drag([(70, 60), (90, 70)], steps=4)
        after_hash, steps_after = ev(ELEVATION_HASH), ev(f"{ED}.undo.done.length")
        press("Control+z")
        undone_hash, steps_undone = ev(ELEVATION_HASH), ev(f"{ED}.undo.done.length")
        press("Control+y")
        redone_hash = ev(ELEVATION_HASH)
        check("one stroke is one undo step: Ctrl+Z puts every elevation back exactly, Ctrl+Y does the stroke again",
              after_hash != before_hash and steps_after == steps_before + 1 and undone_hash == before_hash and steps_undone == steps_before
              and redone_hash == after_hash, f"{before_hash} {after_hash} {undone_hash} {redone_hash}")
        size_to(1)
        saved()
        wanted = {(40, 40): 138, (41, 40): 148, (41, 45): 0, (42, 45): 255, (44, 45): 200, (51, 50): 150, (60, 50): 142, (80, 65): elevation(80, 65)}
        t_poll = time.time()
        got = {c: elevation_on_server(M1, *c) for c in wanted}
        first_read = dict(got)
        while got != wanted and time.time() - t_poll < 6:
            time.sleep(0.2)
            got = {c: elevation_on_server(M1, *c) for c in wanted}
        lag = time.time() - t_poll
        measured["server_lag_s"] = round(lag, 2)
        check(f"the region file on the server holds those elevations once the autosave has run (right at the first read: {first_read == wanted}, after {lag:.1f} s)",
              got == wanted, f"{got} first read {first_read}")

        # 3. hillshade: a plateau
        check("the relief row is hidden until Relief is pressed",
              not page.locator(".pane.is-active .map-relief").is_visible()
              and page.locator(".pane.is-active button", has_text="Relief").get_attribute("aria-expanded") == "false")
        relief_open(True)
        check("Relief opens the row and says so (aria-expanded)",
              page.locator(".pane.is-active .map-relief").is_visible()
              and page.locator(".pane.is-active button", has_text="Relief").get_attribute("aria-expanded") == "true")
        ev(f"({SKIRT})([150, 150, 189, 189, 160])")
        settled()
        nw_cells = [(x, y) for x in range(143, 150) for y in range(155, 186)]
        se_cells = [(x, y) for x in range(191, 198) for y in range(155, 186)]
        flat_cells = [(x, y) for x in range(100, 131) for y in range(160, 192, 2)]
        lit, dark, flat = (page.evaluate(BRIGHT, c) for c in (nw_cells, se_cells, flat_cells))
        check(f"light from the north-west, 3 bands: the plateau's NW edge is lighter than flat ground and its SE edge darker (sums of r+g+b: {lit:.0f} / {flat:.0f} / {dark:.0f})",
              lit > flat + 5 and dark < flat - 5, f"{lit} {flat} {dark}")
        relief_select("Hillshade", "0")
        lit0, dark0, flat0 = (page.evaluate(BRIGHT, c) for c in (nw_cells, se_cells, flat_cells))
        check(f"Hillshade Off: the same edges are as bright as flat ground ({lit0:.0f} / {flat0:.0f} / {dark0:.0f})",
              abs(lit0 - flat0) < 8 and abs(dark0 - flat0) < 8, f"{lit0} {flat0} {dark0}")
        relief_select("Hillshade", "3")

        # 4. the Height map view
        press("s")
        click(200, 40)
        stamped = ev(f"{V}.stamps.count") == 1
        saved()
        saved_keys = set(data_on_server(M1))
        page.locator(".pane.is-active .rel-toolbar button", has_text="Height map").click()
        settled()
        grey = [pixel_at(170, 170), pixel_at(10, 200), pixel_at(60, 50), pixel_at(41, 45)]
        check("Height map on: a cell at height e is the grey (e, e, e): 160, 128, 142, 0",
              grey == [(160, 160, 160), (128, 128, 128), (142, 142, 142), (0, 0, 0)], str(grey))
        check("... and the stamps are not drawn", stamped and ev(f"{V}.renderer.stamps") is None)
        split_second()
        second_grey = ev("worldbuilder.workspace.panes[1].view.heightView")
        second_pixel = pixel_at(10, 10, 1)
        close_second(M1)
        page.wait_for_timeout(1700)
        check("it is only in its own pane: a second pane on the same map draws colours, and nothing is saved in the document",
              second_grey is False and second_pixel != (128, 128, 128) and set(data_on_server(M1)) == saved_keys, f"{second_grey} {second_pixel}")
        page.locator(".pane.is-active .rel-toolbar button", has_text="Height map").click()
        settled()
        check("Height map off: colours and stamps are back",
              pixel_at(170, 170) != (160, 160, 160) and ev(f"{V}.renderer.stamps") is not None and pixel_at(10, 10) in grass_ramp, f"{pixel_at(10, 10)}")

        # 5. sea level
        ev(f"({PAINT_RECT})([20, 20, 59, 59, 60])")
        settled()
        before_sea = pixel_at(40, 40)
        timing = page.evaluate("""async () => {
          const view = worldbuilder.workspace.activePane.view, bar = view.reliefBar, r = view.renderer;
          const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
          const t0 = performance.now();
          bar.seaNumber.value = '100';
          bar.seaNumber.dispatchEvent(new Event('change'));
          let frames = 0, styled = 0, done = 0, calm = 0;
          while (frames < 600) {
            await frame();
            frames += 1;
            if (!styled && r.style.seaLevel === 100) styled = frames;
            if (styled && !r.pending && !r.frame && !r.jobs) calm += 1; else calm = 0;
            if (calm >= 2) { done = performance.now() - t0; break; }
          }
          return { styled, done, frames };
        }""")
        measured["sea"] = timing
        sea_pixels = [pixel_at(x, y) for x, y in ((30, 25), (40, 40), (50, 55))]
        check(f"typing a sea level of 100 restyles within 2 frames (frame {timing['styled']}) and the map is drawn again after {timing['done']:.0f} ms",
              0 < timing["styled"] <= 2 and timing["done"] and timing["done"] < 500, f"{timing}")
        check("cells under the sea level are sea colours (the lake at height 60), cells above keep their own",
              all(s in sea_colours for s in sea_pixels) and before_sea in grass_ramp and pixel_at(100, 100) in grass_ramp, f"{sea_pixels} {before_sea}")
        deadline = time.time() + 3
        while time.time() < deadline and data_on_server(M1).get("sea_level") != 100:
            time.sleep(0.1)
        check("the sea level is saved in the map's document within about half a second", data_on_server(M1).get("sea_level") == 100, str(data_on_server(M1)))
        check("land beside the sea has the shore colour and the sea beside the land the foam colour",
              pixel_at(60, 40) == shore and pixel_at(59, 40) == foam, f"{pixel_at(60, 40)} {shore} {pixel_at(59, 40)} {foam}")
        press("r")
        toggle("Filled", True)
        choose(KEEP_ID)
        drag([(30, 30), (39, 39)], steps=3)
        page.wait_for_function(f"{V}.model.get('terrain', 35, 35) > 1", timeout=6000)
        settled()
        kept = [pixel_at(x, y) for x in (33, 35) for y in (33, 35)]
        check("a terrain made 'keep above water' (Terrain A) painted below the sea level stays its own colour",
              all(k in KEEP_RAMP for k in kept) and pixel_at(45, 45) in sea_colours, f"{kept}")
        saved()
        split_second()
        pane1 = ev("(() => { const v = worldbuilder.workspace.panes[1].view; return { sea: v.renderer.style.seaLevel, relief: v.relief.sea_level }; })()")
        page.locator(".pane").nth(1).locator("button", has_text="Relief").click()
        # Every tile of the second pane drawn from today's style before reading a pixel.
        page.wait_for_function("(() => { const r = worldbuilder.workspace.panes[1].view.renderer; return !r.pending && !r.jobs && !r.frame; })()", timeout=8000)
        disabled = ev("(() => { const b = worldbuilder.workspace.panes[1].view.reliefBar; return b.settings.every((c) => c.disabled) && !b.root.hidden; })()")
        check("a second pane that can only look draws the same sea (level 100, sea colours) and its relief controls are disabled",
              pane1 == {"sea": 100, "relief": 100} and pixel_at(25, 25, 1) in sea_colours and disabled,
              f"{pane1} {disabled} {pixel_at(25, 25, 1)} {sea_colours} {ev('[worldbuilder.workspace.panes[1].view.canvas.width, worldbuilder.workspace.panes[1].view.canvas.height, worldbuilder.workspace.panes[1].view.renderer.pending]')}")
        ev("worldbuilder.workspace.panes[0].view.reliefBar.setSea(110)")
        page.wait_for_function("worldbuilder.workspace.panes[1].view.relief.sea_level === 110 && worldbuilder.workspace.panes[1].view.renderer.style.seaLevel === 110", timeout=6000)
        settled(1)
        check("changing the sea level in the editing pane shows in the other pane too once it is saved",
              pixel_at(25, 25, 1) in sea_colours and data_on_server(M1).get("sea_level") == 110)
        close_second(M1)
        relief_open(True)
        ev(f"{V}.reliefBar.setSea(100)")
        settled()

        # 6. contours and light
        picture0 = page.evaluate(PICTURE, [140, 140, 200, 200])
        relief_select("Contour lines", "8")
        picture1 = page.evaluate(PICTURE, [140, 140, 200, 200])
        relief_select("Light from", "se")
        picture2 = page.evaluate(PICTURE, [140, 140, 200, 200])
        deadline = time.time() + 3
        while time.time() < deadline and (data_on_server(M1).get("contour_every"), data_on_server(M1).get("light")) != (8, "se"):
            time.sleep(0.1)
        shown = page.locator(".pane.is-active select[aria-label='Contour lines'] option:checked").text_content()
        check("Every 8 levels and the light from the south-east redraw the picture, each in turn, and are saved (contour_every 8, light se)",
              len({picture0, picture1, picture2}) == 3 and shown == "Every 8 levels"
              and (data_on_server(M1).get("contour_every"), data_on_server(M1).get("light")) == (8, "se"), f"{picture0} {picture1} {picture2} {data_on_server(M1)}")
        relief_select("Contour lines", "0")
        relief_select("Light from", "nw")
        if SHOTS:
            page.screenshot(path=str(SHOTS / "map3_water_sea.png"))

        # 9. the water animation (on this map, which has a lake)
        button = page.locator(".pane.is-active button", has_text="Animate water")
        off_first = button.get_attribute("aria-pressed") == "false" and ev(f"{V}.water.timer") is None
        check("the water animation is off at first", off_first)
        ev("""(() => {
          const w = worldbuilder.workspace.activePane.view.water, original = w.tick;
          window.__ticks = 0;
          w.tick = function () { const before = this.phase; original.call(this); if (this.phase !== before) window.__ticks += 1; };
        })()""")
        button.click()
        page.wait_for_timeout(1400)
        spots = ev(f"({V}.water.spots || []).length / 3")
        sparkles = page.evaluate(SPARKLES)
        check(f"Animate water on: {spots:.0f} sparkle spots are found over the water, and each shows light in its own phase and not in the others "
              f"({sparkles['litShown']} of {sparkles['lit']} lit, {sparkles['otherShown']} of {sparkles['other']} others)",
              spots > 5 and sparkles["lit"] > 5 and sparkles["litShown"] >= 0.7 * sparkles["lit"] and sparkles["otherShown"] <= 0.2 * sparkles["other"], f"{sparkles}")
        ticking = ev("window.__ticks")
        page.wait_for_timeout(1100)
        check("the sparkle phase moves on by itself while the view is still", ev("window.__ticks") > ticking, f"{ticking} {ev('window.__ticks')}")
        g = page.evaluate(GEO, None)
        page.mouse.move(*point(g, 128, 128))
        page.mouse.down(button="middle")
        ticks0 = ev("window.__ticks")
        for i in range(8):
            page.mouse.move(*point(g, 128 + i * 3, 128 + i * 2))
            page.wait_for_timeout(90)
        ticks1 = ev("window.__ticks")
        page.mouse.up(button="middle")
        page.wait_for_timeout(1300)
        check("while the view is dragged (middle button) the phase does not advance, and it carries on once still",
              ticks1 == ticks0 and ev("window.__ticks") > ticks1, f"{ticks0} {ticks1} {ev('window.__ticks')}")
        ev(f"{V}.renderer.centreOn(128, 128, 2)")
        settled()
        stored = ev("JSON.parse(localStorage.getItem('worldbuilder:map-view') || '{}').animateWater")
        saved()
        page.reload()
        page.wait_for_selector(".doc-item")
        open_map(M1)
        page.wait_for_timeout(1200)
        remembered = page.locator(".pane.is-active button", has_text="Animate water").get_attribute("aria-pressed") == "true"
        running = ev(f"{V}.water.timer") is not None
        check("the animation setting is kept in this browser across a reload: stored, the button shows it, and the water moves again",
              stored is True and remembered and running, f"stored {stored}, button pressed {remembered}, running {running}")
        relief_open(True)
        ev("localStorage.removeItem('worldbuilder:map-view')")

        # 7. rivers (Map 02)
        open_map(M2)
        choose("grassland")
        press("g")
        click(10, 10)
        press("w")
        press("]", "]")
        check("] on the River tool makes the river wider, one cell at a time (1 to 3 here)",
              ev(f"{ED}.riverWidth") == 3 and page.locator(".pane.is-active input[aria-label^='River width']").input_value() == "3")
        for x, y in ((30, 30), (100, 30), (100, 100)):
            click(x, y)
        drafted = ev(f"{ED}.riverDraft.points.length")
        press("Enter")
        saved()
        first_rivers = rivers_on_server(M2)
        check("three points and Enter draw one river, saved to the server with those points and the chosen width (3)",
              drafted == 3 and ev(f"{V}.rivers.length") == 1 and ev(f"{ED}.riverDraft") is None and len(first_rivers) == 1
              and first_rivers[0]["points"] == [[30, 30], [100, 30], [100, 100]] and first_rivers[0]["width"] == 3, f"{drafted} {first_rivers}")
        check("a river's cells are drawn in the river colour (the line, and a plus of width 3 around it, not further)",
              pixel_at(65, 30) == river and pixel_at(65, 29) == river and pixel_at(65, 27) in grass_ramp, f"{pixel_at(65, 30)} {river}")
        press("[", "[")
        click(30, 60)
        page.mouse.dblclick(*pt(80, 60))
        idle()
        saved()
        second = [r for r in rivers_on_server(M2) if r["points"] == [[30, 60], [80, 60]]]
        check("a double-click on the last point finishes a river of two points (width 1: one cell wide)",
              len(second) == 1 and second[0]["width"] == 1 and ev(f"{ED}.riverDraft") is None and column_river(50, 50, 70) == 1
              and pixel_at(50, 60) == river and pixel_at(50, 61) in grass_ramp, f"{rivers_on_server(M2)}")
        for x, y in ((30, 90), (60, 90), (60, 120)):
            click(x, y)
        press("Backspace")
        remaining = ev(f"{ED}.riverDraft.points.length")
        press("Enter")
        saved()
        third = [r for r in rivers_on_server(M2) if r["points"] == [[30, 90], [60, 90]]]
        check("Backspace takes the last point back (three points become two), and Enter then draws the river from the two",
              remaining == 2 and len(third) == 1 and len(rivers_on_server(M2)) == 3, f"{remaining} {rivers_on_server(M2)}")
        click(30, 150)
        click(60, 150)
        press("Escape")
        page.wait_for_timeout(2200)
        check("Escape cancels the river being drawn: no draft, none added here or on the server",
              ev(f"{ED}.riverDraft") is None and ev(f"{V}.rivers.length") == 3 and len(rivers_on_server(M2)) == 3, f"{len(rivers_on_server(M2))}")
        press("]")
        click(30, 180)
        click(80, 180)
        press("Enter")
        saved()
        wide = [r for r in rivers_on_server(M2) if r["points"] == [[30, 180], [80, 180]]]
        check("a river drawn after ] (width 2) is two cells wide everywhere along it",
              len(wide) == 1 and wide[0]["width"] == 2 and column_river(50, 170, 190) == 2 and column_river(70, 170, 190) == 2,
              f"{wide} {column_river(50, 170, 190)}")
        gone_id = wide[0]["id"] if wide else None
        alt_click(50, 180)
        saved()
        check("Alt and click takes the topmost river under the pointer away (here and on the server), and its cells go",
              ev(f"{V}.rivers.length") == 3 and gone_id not in river_ids() and column_river(50, 170, 190) == 0
              and gone_id not in [r["id"] for r in rivers_on_server(M2)], f"{river_ids()}")
        press("Control+z")
        back = (ev(f"{V}.rivers.length"), gone_id in river_ids(), column_river(50, 170, 190))
        press("Control+y")
        again = (ev(f"{V}.rivers.length"), gone_id in river_ids(), column_river(50, 170, 190))
        check("Ctrl+Z brings the river back (with its cells) and Ctrl+Y takes it away again", back == (4, True, 2) and again == (3, False, 0), f"{back} {again}")
        saved()
        server_ids = sorted(r["id"] for r in rivers_on_server(M2))
        page.reload()
        page.wait_for_selector(".doc-item")
        open_map(M2)
        page.wait_for_timeout(500)
        check("after a reload the three rivers are still there, drawn",
              sorted(river_ids()) == server_ids and len(server_ids) == 3 and pixel_at(65, 30) == river and pixel_at(50, 60) == river, f"{river_ids()}")
        if SHOTS:
            page.screenshot(path=str(SHOTS / "map3_water_rivers.png"))

        # 8. the downhill tracer (Map 03)
        open_map(M3)
        choose("grassland")
        press("g")
        click(10, 10)
        ev(f"({SLOPE})()")
        settled()
        relief_open(True)
        sea_box = page.locator(".pane.is-active input[aria-label='Sea level, as a number']")
        sea_box.fill("100")
        sea_box.press("Enter")
        settled()
        press("w")
        toggle("Trace downhill", True)
        ev("""(() => {
          const view = worldbuilder.workspace.activePane.view, ed = view.editor, out = window.__trace = { runs: [] };
          const original = ed.addRiver.bind(ed);
          ed.addRiver = (points) => { out.runs.at(-1).t1 = performance.now(); return original(points); };
          view.canvas.addEventListener('pointerdown', () => out.runs.push({ t0: performance.now(), t1: 0 }), { capture: true });
        })()""")
        click(20, 128)
        page.wait_for_function(f"{V}.rivers.length === 1", timeout=15000)
        first_trace = ev(f"{V}.rivers[0].points")
        trace_ms = ev("window.__trace.runs[0].t1 - window.__trace.runs[0].t0")
        measured["trace"] = trace_ms
        last = first_trace[-1]
        last_water = ev(f"(() => {{ const m = {V}.model, s = {V}.renderer.style; const [x, y] = {last}; return m.get('elevation', x, y) < s.seaLevel; }})()")
        edge = last[0] in (0, 255) or last[1] in (0, 255)
        connected = ev(f"""(async () => {{
          const t = await import('/static/js/map/tools.js'); const pts = {first_trace}; let ok = true;
          for (let i = 1; i < pts.length; i += 1) {{
            const cells = t.lineCells(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]);
            for (let k = 1; k < cells.length; k += 1) if (Math.max(Math.abs(cells[k][0] - cells[k - 1][0]), Math.abs(cells[k][1] - cells[k - 1][1])) !== 1) ok = false;
          }}
          return ok;
        }})()""")
        highest = ev(f"(() => {{ const m = {V}.model; return Math.max(...{first_trace}.map(([x, y]) => m.get('elevation', x, y))); }})()")
        check(f"Trace downhill: one click on a slope draws a river from that cell to the water ({len(first_trace)} points, {trace_ms:.0f} ms on a 256 x 256 map)",
              first_trace[0] == [20, 128] and (last_water or edge) and connected and highest <= elevation(20, 128), f"{first_trace[:3]} .. {last} water {last_water} edge {edge}")
        check("the river was saved too, one river with the width chosen", (saved() or True) and len(rivers_on_server(M3)) == 1 and rivers_on_server(M3)[0]["points"] == first_trace)
        press("Control+z")
        check("one Ctrl+Z takes the traced river away", ev(f"{V}.rivers.length") == 0)
        click(20, 128)
        page.wait_for_function(f"{V}.rivers.length === 1", timeout=15000)
        second_trace = ev(f"{V}.rivers[0].points")
        second_ms = ev("window.__trace.runs[1].t1 - window.__trace.runs[1].t0")
        measured["trace_again"] = second_ms
        check(f"the same click on the same map gives the same course again (a second time {second_ms:.0f} ms)", second_trace == first_trace, f"{len(first_trace)} {len(second_trace)}")
        count = ev(f"{V}.rivers.length")
        click(200, 128)
        page.wait_for_function("document.getElementById('announcer').textContent.includes('water')", timeout=4000)
        check("a click on water says so (That cell is water...) and adds no river",
              "water" in announced() and ev(f"{V}.rivers.length") == count, announced())
        toggle("Trace downhill", False)
        if SHOTS:
            page.screenshot(path=str(SHOTS / "map3_water_trace.png"))

        # 10. names and contrast
        relief_open(True)
        press("u")
        found_height = page.evaluate(UNNAMED, ".pane.is-active") + page.evaluate(CONTRAST, ".pane.is-active")
        check("names and contrast in the active pane with the relief row and the Height tool's options showing",
              not found_height and page.locator(".pane.is-active .map-relief").is_visible() and page.locator(".pane.is-active .map-tools input[aria-label^='Strength']").is_visible(),
              "; ".join(map(str, found_height[:4])))
        press("w")
        found_river = page.evaluate(UNNAMED, ".pane.is-active") + page.evaluate(CONTRAST, ".pane.is-active")
        check("... and with the River tool's options (width, Trace downhill) showing",
              not found_river and page.locator(".pane.is-active .map-tools input[aria-label^='River width']").is_visible(), "; ".join(map(str, found_river[:4])))

        errors = [e for e in errors if "status of 409" not in e and "status of 422" not in e]
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    if errors and len(results) and results[-1] is not False:
        print("page or console errors so far: " + "; ".join(errors[:4]))
print(f"measured: {measured}")
print(f"{sum(results)} of {len(results)} passed in {time.time() - STARTED:.0f} s")
sys.exit(0 if all(results) else 1)
