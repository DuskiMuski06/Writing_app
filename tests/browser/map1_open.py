"""Phase 2 of the maps-performance job in Edge: a map opens in a pane, draws its
painted cells pixel for pixel, and its view can be moved about. In a throwaway
world: the sidebar has a Maps group and New map asks for a name and a size; a
painted map (its chunks stored through the API, two terrains written into the
scratch data, since painting and the terrain library come in the next phase)
draws each cell as a whole number of pixels in one colour of its terrain's ramp, with no
smoothing, and unpainted cells as paper; plus and minus walk the zoom steps;
below 100% a pixel takes the terrain most of its cells have; the wheel zooms
where the pointer is, Ctrl and the wheel too, and a sideways scroll pans;
dragging with the Move tool (also with the middle button) and the arrow keys pan, and the map
can't be lost off the edge; 0 fits it; the minimap shows when part of the map
is out of view and moves the view; the cell grid; the view and the grid are
kept across a reload. The same map in a second pane and in a second window
can only be looked at, says so, follows what the editor saves, and can take
over (what the editor hadn't saved goes out first); closing the editor passes
editing on. A damaged chunk is reported, shows as unpainted, and its file is
only written over after "Save anyway". Resize from the pane's menu, with a
question before anything is cut off; no Duplicate and no Version history;
delete to the trash and Undo. Names and contrast. With a synthetic world's id,
its 4096 x 4096 map opens within the targets. Against the scratch server on
8765 (never the real data). Placeholder names only.

Usage: map1_open.py <scratch data/worlds> [synthetic world id] [folder for screenshots]"""
import json
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

from app import map_format  # noqa: E402
from app.map_format import CELLS, CHUNK, GROUND  # noqa: E402

DATA = Path(sys.argv[1])
BIG = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] != "-" else None
SHOTS = Path(sys.argv[3]) if len(sys.argv) > 3 else None
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
api.patch(f"/api/worlds/{world}", json={"style": "ember-tide"}).raise_for_status()
W = f"/api/worlds/{world}"
results = []

TERRAINS = {"terrains": [
    {"id": "terrain-a", "name": "Terrain A", "ramp": ["#204060", "#3060a0", "#4080c0", "#60a0e0"]},
    {"id": "terrain-b", "name": "Terrain B", "ramp": ["#305020", "#508030", "#70a040", "#90c050"], "priority": 1},
]}
# Since Phase 3 a terrain is textured: each cell takes one colour of its ramp
# (map/terrain.js). A and B are those colours, as [R, G, B].
ramp = lambda terrain: [[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in terrain["ramp"]]  # noqa: E731
A, B = ramp(TERRAINS["terrains"][0]), ramp(TERRAINS["terrains"][1])


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def chunk(fill, cells=None):
    """A ground chunk's payload: terrain `fill` everywhere but the cells given ({(x, y): terrain})."""
    terrain = bytearray([fill]) * CELLS
    for (x, y), value in (cells or {}).items():
        terrain[y * CHUNK + x] = value
    return map_format.pack_chunk(map_format.ground_raw(bytes(terrain), bytes([128]) * CELLS))


def put_chunks(map_id, items):
    answer = api.put(f"{W}/maps/{map_id}/chunks", content=map_format.write_chunk_pack(GROUND, items),
                     headers={"Content-Type": "application/octet-stream"})
    answer.raise_for_status()
    return answer.json()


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


# --- the painted map: 600 x 300, three chunks in two region files ---
painted = api.post(f"{W}/maps", json={"title": "Map 02", "width": 600, "height": 300}).json()["id"]
put_chunks(painted, [
    (0, 0, chunk(1, {(5, 5): 2, (10, 10): 0, (20, 20): 2, (21, 20): 2, (20, 21): 2, (30, 30): 2})),
    (3, 2, chunk(2)),
    (9, 0, chunk(2)),
])
library = DATA / world / "map_library"
library.mkdir(parents=True, exist_ok=True)
(library / "terrains.json").write_text(json.dumps(TERRAINS, indent=2), encoding="utf-8")
doc_file = DATA / world / "documents" / f"{painted}.json"
doc = json.loads(doc_file.read_text(encoding="utf-8"))
doc["data"]["terrains"] = ["terrain-a", "terrain-b"]
doc_file.write_text(json.dumps(doc, indent=2), encoding="utf-8")

# --- in the page ---
VIEW = "worldbuilder.workspace.activePane.view"
PANE = "worldbuilder.workspace.panes[{}].view"
SAID = "document.getElementById('announcer').textContent"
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
# The canvas pixels of a cell: its corner pixels and the ones just outside to
# the left and above, as [r, g, b, a].
CELL = """([which, x, y]) => {
  const view = which === null ? worldbuilder.workspace.activePane.view : worldbuilder.workspace.panes[which].view;
  const r = view.renderer, z = r.zoom, ctx = view.canvas.getContext('2d');
  const px = r.left + x * z, py = r.top + y * z;
  const at = (a, b) => [...ctx.getImageData(a, b, 1, 1).data];
  const last = Math.max(1, z) - 1;
  return { first: at(px, py), last: at(px + last, py + last), left: at(px - 1, py), above: at(px, py - 1), px, py, zoom: z };
}"""
STATE = """(which) => {
  const view = which === null ? worldbuilder.workspace.activePane.view : worldbuilder.workspace.panes[which].view;
  const r = view.renderer, c = r.centre;
  return { zoom: r.zoom, left: r.left, top: r.top, x: c.x, y: c.y, label: view.zoomButton.textContent, grid: r.grid,
    mini: !view.mini.hidden, notice: !view.notice.hidden, editing: view.editing, summary: view.summary.textContent,
    width: view.canvas.width, height: view.canvas.height, mapWidth: view.model.width, mapHeight: view.model.height };
}"""
TOASTS = "[...document.querySelectorAll('.toast')].map((t) => t.textContent)"
rgb = lambda pixel: pixel[:3]  # noqa: E731

errors = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "beforeunload" not in m.text else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate("localStorage.clear()")
        page.reload()
        page.wait_for_selector(".doc-item")
        settled = lambda which=None: page.evaluate(SETTLED, which)  # noqa: E731
        state = lambda which=None: page.evaluate(STATE, which)  # noqa: E731
        cell = lambda x, y, which=None: page.evaluate(CELL, [which, x, y])  # noqa: E731

        # --- the kind: a group, New map with a size ---
        check("the sidebar has a Maps group, listing the painted map",
              page.locator(".doc-group[aria-label='Maps'] .doc-item .doc-title").all_text_contents() == ["Map 02"])
        quick = page.locator("#quick-create button[aria-label='New map']")
        check("the quick-create row has New map", quick.count() == 1)
        quick.click()
        dialog = page.locator("dialog.dialog")
        check("the dialog opens on the name, with a width and a height of 512",
              page.evaluate("document.activeElement.name") == "title"
              and [dialog.locator(f"input[name={n}]").input_value() for n in ("width", "height")] == ["512", "512"])
        dialog.locator("input[name=title]").fill("Map 01")
        dialog.locator("input[name=width]").fill("4097")
        page.evaluate("document.querySelector('dialog.dialog form').noValidate = true")  # past the browser's own range check
        dialog.locator("button[type=submit]").click()
        page.wait_for_function("document.querySelector('dialog.dialog .form-error')?.textContent")
        check("a size out of range is refused in words, and nothing is made",
              "from 64 to 4096" in dialog.locator(".form-error").text_content()
              and [d["title"] for d in api.get(f"{W}/documents").json() if d["kind"] == "map"] == ["Map 02"])
        dialog.locator("input[name=width]").fill("200")
        dialog.locator("input[name=height]").fill("130")
        dialog.locator("button[type=submit]").click()
        page.wait_for_function("worldbuilder.workspace.activeKey()?.startsWith('map:')")
        blank = page.evaluate("worldbuilder.workspace.activeKey()").split(":", 1)[1]
        settled()
        s = state()
        check("it opens in a tab at the size asked for, the whole map in view, focus on the map",
              s["summary"] == "200 × 130 cells" and s["mapWidth"] == 200 and not s["mini"]
              and page.evaluate(f"document.activeElement === {VIEW}.canvas")
              and page.evaluate(f"{VIEW}.canvas.getAttribute('aria-label')") == "Map: Map 01", str(s))
        inside, outside = cell(3, 3)["first"], page.evaluate(f"[...{VIEW}.canvas.getContext('2d').getImageData(2, 2, 1, 1).data]")
        check("an unpainted map is a sheet of paper on the pane", inside[3] == 255 and outside[3] == 0, f"{inside} {outside}")
        paper = rgb(inside)

        # --- a painted map: each cell whole pixels in one colour of its terrain's ramp ---
        page.evaluate(f"worldbuilder.workspace.open('map', '{painted}', {{ focus: true }})")
        page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{painted}'")
        check("the painted map loads", settled() and state()["summary"] == "600 × 300 cells", str(state()))
        page.evaluate(f"(() => {{ const v = {VIEW}; v.renderer.centreOn(8, 8, 4); }})()")
        settled()
        c = cell(5, 5)
        around = [cell(4, 5)["first"], cell(6, 5)["first"], cell(5, 4)["first"], cell(5, 6)["first"]]
        check("at 400% a cell is 4 by 4 pixels of one colour of its terrain's ramp, with nothing blended inside it",
              rgb(c["first"]) in B and c["last"] == c["first"] and rgb(c["left"]) in A and rgb(c["above"]) in A
              and all(rgb(n) in A for n in around), f"{c} {around}")
        check("an unpainted cell shows the paper", rgb(cell(10, 10)["first"]) == paper and rgb(cell(10, 10)["last"]) == paper, str(cell(10, 10)))

        # --- zoom: the steps, by keyboard ---
        page.evaluate(f"{VIEW}.canvas.focus()")
        labels = []
        for _ in range(5):
            page.keyboard.press("+")
            labels.append(state()["label"])
        for _ in range(11):
            page.keyboard.press("-")
            labels.append(state()["label"])
        check("plus and minus walk the zoom steps and stop at the ends",
              labels == ["600%", "800%", "1200%", "1600%", "1600%", "1200%", "800%", "600%", "400%", "300%", "200%", "100%", "50%", "25%", "12.5%", "12.5%"],
              str(labels))
        page.evaluate(f"{VIEW}.renderer.centreOn(32, 32, 0.5)")
        settled()
        most, tie = cell(20, 20), cell(30, 30)
        check("at 50% a pixel takes the terrain most of its four cells have, never a mix",
              rgb(most["first"]) in B and rgb(tie["first"]) in A and rgb(cell(22, 20)["first"]) in A, f"{most} {tie}")
        page.evaluate(f"{VIEW}.renderer.centreOn(300, 150, 0.125)")
        settled()
        far = cell(200, 140)
        check("at 12.5% the picture is still there (the chunk of Terrain B is a block of its colour)", rgb(far["first"]) in B, str(far))

        # --- zoom with the wheel, at the pointer ---
        page.evaluate(f"{VIEW}.renderer.centreOn(40, 40, 2)")
        settled()
        box = page.evaluate(f"(() => {{ const b = {VIEW}.canvas.getBoundingClientRect(); return [b.left, b.top]; }})()")
        point = (box[0] + 500, box[1] + 300)
        under = "(() => { const c = %s.renderer.cellAt(500, 300); return [c.x, c.y]; })()" % VIEW
        before = page.evaluate(under)
        page.mouse.move(*point)
        page.mouse.wheel(0, -100)
        page.wait_for_timeout(100)
        after, s = page.evaluate(under), state()
        check("the wheel zooms one step, and the cell under the pointer stays under it",
              s["zoom"] == 3 and abs(after[0] - before[0]) < 0.51 and abs(after[1] - before[1]) < 0.51, f"{s['zoom']} {before} {after}")
        page.mouse.wheel(0, 100)
        page.wait_for_timeout(100)
        page.keyboard.down("Control")
        page.mouse.wheel(0, -100)
        page.keyboard.up("Control")
        page.wait_for_timeout(100)
        check("the wheel back zooms out; Ctrl and the wheel zoom too", state()["zoom"] == 3, str(state()["zoom"]))
        s0 = state()
        page.wait_for_timeout(350)
        page.mouse.wheel(30, 40)
        page.wait_for_timeout(100)
        s1 = state()
        check("a sideways scroll (two fingers on a touchpad) pans and doesn't zoom",
              s1["zoom"] == s0["zoom"] and (s1["left"], s1["top"]) == (s0["left"] - 30, s0["top"] - 40), f"{s0} {s1}")
        page.wait_for_timeout(350)

        # --- pan: drag, middle button, arrows; never lost ---
        # Since Phase 3 the main button paints; the Move tool (H) makes it pan.
        page.evaluate(f"{VIEW}.canvas.focus()")
        page.keyboard.press("h")
        s0 = state()
        page.mouse.move(*point)
        page.mouse.down()
        page.mouse.move(point[0] + 120, point[1] - 70, steps=4)
        page.mouse.up()
        s1 = state()
        check("dragging pans by the distance dragged", (s1["left"], s1["top"]) == (s0["left"] + 120, s0["top"] - 70), f"{s0} {s1}")
        page.mouse.down(button="middle")
        page.mouse.move(point[0] + 20, point[1] - 20, steps=3)
        page.mouse.up(button="middle")
        s2 = state()
        check("so does dragging with the middle button", (s2["left"], s2["top"]) == (s1["left"] - 100, s1["top"] + 50), f"{s1} {s2}")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Shift+ArrowLeft")
        s3 = state()
        check("arrow keys pan by 64 pixels, with Shift by 256", (s3["left"], s3["top"]) == (s2["left"] - 64 + 256, s2["top"] - 64), f"{s2} {s3}")
        page.evaluate(f"{VIEW}.panBy(1e6, 1e6)")
        s4 = state()
        page.evaluate(f"{VIEW}.panBy(-1e7, -1e7)")
        s5 = state()
        check("the map can't be panned out of view",
              s4["left"] == s4["width"] - 48 and s4["top"] == s4["height"] - 48
              and s5["left"] == 48 - s5["mapWidth"] * s5["zoom"] and s5["top"] == 48 - s5["mapHeight"] * s5["zoom"], f"{s4} {s5}")

        # --- fit, and the minimap ---
        page.keyboard.press("0")
        settled()
        s = state()
        page.wait_for_function(f"{SAID}.includes('whole map')", timeout=3000)
        check("0 fits the whole map and says so; the minimap is away while the whole map is in view",
              s["left"] >= 0 and s["top"] >= 0 and s["left"] + 600 * s["zoom"] <= s["width"] and s["top"] + 300 * s["zoom"] <= s["height"]
              and (600 * s["zoom"] * 2 > s["width"] - 32 or 300 * s["zoom"] * 2 > s["height"] - 32) and not s["mini"]
              and "whole map" in page.evaluate(SAID), f"{s} {page.evaluate(SAID)}")
        page.evaluate(f"{VIEW}.renderer.centreOn(60, 60, 8)")
        settled()
        mini = page.evaluate(f"(() => {{ const m = {VIEW}.mini, b = m.getBoundingClientRect(); return [b.left, b.top, b.width, b.height, m.hidden]; }})()")
        check("zoomed in, the minimap shows, in the map's proportions", not mini[4] and round(mini[2]) == 160 and round(mini[3]) == 80, str(mini))
        page.mouse.click(mini[0] + mini[2] * 0.75, mini[1] + mini[3] * 0.5)
        s = state()
        check("a click on the minimap brings that part of the map to the middle", abs(s["x"] - 450) < 6 and abs(s["y"] - 150) < 6, str(s))

        # --- the cell grid ---
        page.evaluate(f"{VIEW}.renderer.centreOn(8, 8, 8)")
        settled()
        line = lambda: page.evaluate(f"(() => {{ const v = {VIEW}, r = v.renderer; return [...v.canvas.getContext('2d').getImageData(r.left + 3 * 8, r.top + 3 * 8 + 4, 1, 1).data]; }})()")  # noqa: E731
        plain = line()
        page.locator(".pane.is-active .map-view button", has_text="Cell grid").click()
        settled()
        ruled = line()
        check("Cell grid rules a line between cells and shows as pressed",
              rgb(plain) in A and rgb(ruled) not in A and page.locator(".pane.is-active .map-view button", has_text="Cell grid").get_attribute("aria-pressed") == "true",
              f"{plain} {ruled}")

        # --- kept across a reload ---
        page.evaluate(f"{VIEW}.renderer.centreOn(100, 90, 6); {VIEW}.viewChanged()")
        page.wait_for_function(f"!{VIEW}.pendingView", timeout=5000)
        page.reload()
        page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{painted}' && {VIEW}?.loaded")
        settled()
        s = state()
        check("after a reload the map is where it was left, at its zoom, with its grid",
              s["zoom"] == 6 and abs(s["x"] - 100) < 0.6 and abs(s["y"] - 90) < 0.6 and s["grid"], str(s))
        page.locator(".pane.is-active .map-view button", has_text="Cell grid").click()
        page.wait_for_function(f"!{VIEW}.pendingView", timeout=5000)

        # --- one editor: a second pane only looks ---
        page.evaluate("worldbuilder.workspace.split(worldbuilder.workspace.activePane)")
        page.wait_for_function("worldbuilder.workspace.panes.length === 2 && worldbuilder.workspace.panes[1].view?.loaded")
        page.wait_for_function(PANE.format(1) + ".root.classList.contains('is-view-only')", timeout=4000)
        first, second = state(0), state(1)
        notice = page.evaluate(PANE.format(1) + ".notice.textContent")
        check("the same map beside: the first pane edits, the second says it can only be looked at and offers to take over",
              first["editing"] and not first["notice"] and not second["editing"] and second["notice"]
              and "being edited in another pane or window" in notice and "Take over editing" in notice, f"{first} {second} {notice}")
        for which in (0, 1):
            page.evaluate(PANE.format(which) + ".renderer.centreOn(100, 100, 4)")
        settled(0), settled(1)
        refused = page.evaluate(PANE.format(1) + ".paint([{ x: 100, y: 100, terrain: 2 }])")
        done = page.evaluate(PANE.format(0) + ".paint([{ x: 100, y: 100, terrain: 2 }, { x: 101, y: 100, terrain: 1 }])")
        settled(0)
        check("only the editing pane can change cells, and shows the change at once",
              refused == 0 and done == 2 and rgb(cell(100, 100, 0)["first"]) in B and rgb(cell(101, 100, 0)["first"]) in A
              and rgb(cell(100, 100, 1)["first"]) == paper, f"{refused} {done} {cell(100, 100, 0)} {cell(100, 100, 1)}")
        check("nothing is on the server until it's saved", cell_on_server(painted, 100, 100) is None)
        saved = page.evaluate(PANE.format(0) + ".save()")
        page.wait_for_function(f"(() => {{ const v = {PANE.format(1)}; return v.model.terrain[100 * v.model.stride + 100] === 2; }})()", timeout=5000)
        settled(1)
        check("saving stores the chunk, and the pane looking on shows it",
              saved is True and cell_on_server(painted, 100, 100) == 2 and cell_on_server(painted, 101, 100) == 1
              and rgb(cell(100, 100, 1)["first"]) in B and rgb(cell(101, 100, 1)["first"]) in A, f"{saved} {cell(100, 100, 1)}")

        # --- taking over: what wasn't saved goes out first ---
        page.evaluate(PANE.format(0) + ".paint([{ x: 110, y: 100, terrain: 2 }])")
        page.locator(".pane").nth(1).locator(".map-notice button").click()
        page.wait_for_function(PANE.format(1) + ".editing", timeout=6000)
        page.wait_for_function(PANE.format(0) + ".root.classList.contains('is-view-only')", timeout=4000)
        page.wait_for_function(f"(() => {{ const v = {PANE.format(1)}; return v.model.terrain[100 * v.model.stride + 110] === 2; }})()", timeout=5000)
        first, second = state(0), state(1)
        page.wait_for_function(f"{SAID}.includes('editing this map here')", timeout=3000)
        check("Take over editing: the second pane edits, the first now says it's looking on, and what the first hadn't saved was saved first",
              second["editing"] and not second["notice"] and not first["editing"] and first["notice"]
              and cell_on_server(painted, 110, 100) == 2 and "editing this map here" in page.evaluate(SAID), f"{first} {second}")

        # --- a second window ---
        other = context.new_page()
        other.on("pageerror", lambda e: errors.append(str(e)))
        other.goto(f"{BASE}/worlds/{world}")
        other.wait_for_selector(".doc-item")
        other.evaluate(f"worldbuilder.workspace.open('map', '{painted}', {{ focus: true }})")
        other.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{painted}' && {VIEW}?.loaded")
        other.wait_for_function(f"{VIEW}.root.classList.contains('is-view-only')", timeout=4000)
        page.evaluate(PANE.format(1) + ".paint([{ x: 120, y: 100, terrain: 2 }])")
        page.evaluate(PANE.format(1) + ".save()")
        other.wait_for_function(f"(() => {{ const v = {VIEW}; return v.model.terrain[100 * v.model.stride + 120] === 2; }})()", timeout=5000)
        check("in a second window the map can only be looked at, and it follows what the editor saves",
              not other.evaluate(f"{VIEW}.editing") and other.evaluate(f"!{VIEW}.notice.hidden"))
        other.close()

        # --- closing the editor passes editing on ---
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.panes[1])")
        page.wait_for_function("worldbuilder.workspace.panes.length === 1")
        page.wait_for_function(PANE.format(0) + ".editing", timeout=6000)
        check("closing the editing pane leaves the other one editing, with no notice", not state(0)["notice"])

        # --- a damaged chunk ---
        region_file = DATA / world / "maps" / painted / "ground" / "r.0.0.bin"
        whole = bytearray(region_file.read_bytes())
        region = map_format.read_region(bytes(whole))
        at = whole.find(region.chunks[0])
        whole[at + 20] ^= 0xFF
        region_file.write_bytes(bytes(whole))
        page.reload()
        page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{painted}' && {VIEW}?.loaded")
        page.wait_for_function(f"{TOASTS}.some((t) => t.includes('damaged'))", timeout=5000)
        page.evaluate(f"{VIEW}.renderer.centreOn(8, 8, 4)")
        settled()
        toast = next(t for t in page.evaluate(TOASTS) if "damaged" in t)
        check("a damaged chunk is reported by where it is, and shows as unpainted",
              "ground 0,0" in toast and "left as they are" in toast and rgb(cell(5, 5)["first"]) == paper, f"{toast} {cell(5, 5)}")
        page.wait_for_function(f"{VIEW}.editing", timeout=6000)
        damaged_bytes = region_file.read_bytes()
        page.evaluate(f"{VIEW}.paint([{{ x: 100, y: 101, terrain: 1 }}])")
        saved = page.evaluate(f"{VIEW}.save()")
        page.wait_for_function(f"{TOASTS}.some((t) => t.includes('Save anyway'))", timeout=5000)
        check("a save into the damaged file is refused and writes nothing; the change is kept to save later",
              saved is False and region_file.read_bytes() == damaged_bytes and page.evaluate(f"{VIEW}.model.unsaved") == 1)
        page.locator(".toast", has_text="Save anyway").locator("button").click()
        page.wait_for_function(f"{VIEW}.model.unsaved === 0", timeout=5000)
        check("Save anyway writes it: the damaged chunk is unpainted from now on, the rest is kept",
              cell_on_server(painted, 100, 101) == 1 and cell_on_server(painted, 5, 5) is None and cell_on_server(painted, 100, 100) == 2)

        # --- the pane's menu: resize, no duplicate, no history ---
        more = page.locator(".pane.is-active button[aria-label='More actions']")
        more.click()
        items = page.locator("[role=menu] [role=menuitem]").all_text_contents()
        check("the menu has Rename, Move to folder, Resize map and Delete map, and no Duplicate or Version history",
              all(any(want in item for item in items) for want in ("Rename", "Move to folder", "Resize map", "Delete map"))
              and not any("Duplicate" in item or "Version history" in item for item in items), str(items))
        page.locator("[role=menu] [role=menuitem]", has_text="Resize map").click()
        dialog = page.locator("dialog.dialog")
        check("Resize map asks for a size, starting from the map's own, and which part stays put",
              [dialog.locator(f"input[name={n}]").input_value() for n in ("width", "height")] == ["600", "300"]
              and dialog.locator("input[name=anchor]").count() == 9 and dialog.locator("input[name=anchor]:checked").get_attribute("value") == "nw")
        dialog.locator("input[name=width]").fill("664")
        dialog.locator("input[name=height]").fill("364")
        dialog.locator("input[name=anchor][value=se]").check(force=True)
        dialog.locator("button[type=submit]").click()
        page.wait_for_function(f"{VIEW}.summary.textContent === '664 × 364 cells' && {VIEW}.loaded", timeout=8000)
        settled()
        check("growing the map with the bottom right kept in place moves what's painted by the cells added",
              cell_on_server(painted, 164, 164) == 2 and cell_on_server(painted, 100, 100) != 2
              and page.evaluate(f"(() => {{ const v = {VIEW}; return v.model.terrain[164 * v.model.stride + 164]; }})()") == 2)
        more.click()
        page.locator("[role=menu] [role=menuitem]", has_text="Resize map").click()
        dialog.locator("input[name=width]").fill("128")
        dialog.locator("input[name=height]").fill("128")
        dialog.locator("button[type=submit]").click()
        confirm = page.locator("dialog.dialog", has_text="Cut off part of the map?")
        confirm.wait_for()
        words = confirm.locator(".dialog-message").text_content()
        check("a size that cuts painted cells off asks first, saying how many, that it can't be undone and that the map as it is goes to the trash for 60 days",
              "painted cells" in words and "can't be undone" in words and "goes to the trash first" in words and "60 days" in words, words)
        confirm.locator("button", has_text="Cancel").click()
        page.wait_for_timeout(200)
        check("Cancel leaves the map as it was", api.get(f"{W}/maps/{painted}").json()["document"]["data"]["width"] == 664)
        more.click()
        page.locator("[role=menu] [role=menuitem]", has_text="Resize map").click()
        dialog.locator("input[name=width]").fill("128")
        dialog.locator("input[name=height]").fill("128")
        dialog.locator("button[type=submit]").click()
        confirm.wait_for()
        confirm.locator("button", has_text="Resize and cut off").click()
        page.wait_for_function(f"{VIEW}.summary.textContent === '128 × 128 cells' && {VIEW}.loaded", timeout=8000)
        kept_whole = [t for t in api.get(f"{W}/trash").json()["items"] if t["doc_kind"] == "map"]
        check("agreeing cuts the map down, and the map as it was is in the trash",
              api.get(f"{W}/maps/{painted}").json()["document"]["data"]["height"] == 128
              and [t["title"] for t in kept_whole] == ["Map 02 (before it was cut down)"], str(kept_whole))

        # --- delete, and Undo ---
        kept = api.get(f"{W}/maps/{painted}").json()["regions"]
        more.click()
        page.locator("[role=menu] [role=menuitem]", has_text="Delete map").click()
        page.locator("dialog.dialog button", has_text="Delete map").click()
        page.wait_for_function(f"!worldbuilder.store.getDoc('map', '{painted}')", timeout=6000)
        gone = api.get(f"{W}/maps/{painted}").status_code == 404 and not (DATA / world / "maps" / painted).exists()
        page.locator(".toast", has_text="Moved").locator("button", has_text="Undo").click()
        page.wait_for_function(f"worldbuilder.store.getDoc('map', '{painted}')", timeout=6000)
        check("Delete map sends it to the trash with its painted cells, and Undo brings both back",
              gone and api.get(f"{W}/maps/{painted}").json()["regions"] == kept, f"{gone}")

        # --- names and contrast ---
        page.evaluate(f"worldbuilder.workspace.open('map', '{blank}', {{ focus: true }})")
        page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{blank}' && {VIEW}?.loaded")
        found = page.evaluate(UNNAMED, ".pane.is-active") + page.evaluate(CONTRAST, ".pane.is-active")
        check("names and contrast in the map's pane", not found, "; ".join(map(str, found[:4])))
        if SHOTS:
            page.screenshot(path=str(SHOTS / "map1_open.png"))

        # --- the synthetic 4096 x 4096 map ---
        if BIG:
            big = next(d["id"] for d in api.get(f"/api/worlds/{BIG}/documents").json() if d["kind"] == "map")
            page.goto(f"{BASE}/worlds/{BIG}")
            page.wait_for_selector(".doc-item")
            page.evaluate("localStorage.clear()")
            page.reload()
            page.wait_for_selector(".doc-item")
            page.evaluate(f"worldbuilder.workspace.open('map', '{big}', {{ focus: true }})")
            page.wait_for_function(f"{VIEW}?.timing?.loaded > 0", timeout=30000)
            timing = page.evaluate(f"{VIEW}.timing")
            counts = page.evaluate(f"(() => {{ const o = {VIEW}.overlays; return [o.layers[0].pins.length, o.stamps.length, {VIEW}.model.damaged.length]; }})()")
            check(f"the 4096 by 4096 map opens: something to see after {timing['firstFrame']:.0f} ms (under 1,500), all of it after {timing['loaded']:.0f} ms (under 4,000), "
                  f"with its {counts[0]:,} pins and {counts[1]:,} stamps read and nothing damaged",
                  timing["firstFrame"] < 1500 and timing["loaded"] < 4000 and counts == [2000, 20000, 0], f"{timing} {counts}")
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map1_open_big.png"))
        errors = [e for e in errors if "status of 409" not in e]  # refused on purpose: the save into a damaged file, the crops
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    if errors and len(results) and results[-1] is not False:
        print("page or console errors so far: " + "; ".join(errors[:4]))
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
