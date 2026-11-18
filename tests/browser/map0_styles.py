"""The map editor in all four world styles (classic, ember-tide, mirage-dusk,
weathered-folio), in Edge. In a throwaway world, with a 256 x 256 map that has
cells painted through the API: the sheet is opaque and differs from the pane
behind it; the tool row has names and readable text with each tool's options
showing (Brush, Rectangle, Stamp with Scatter on, Select, Height, River) and the relief row open; the side panel with the ruler and with a pin's settings; the Terrains menu and
the New terrain dialog are readable and named; a selection's frame shows on the
map (some pixels on its line differ from the same pixels without it); the Timeline bar (Phase 6)
open, the tool row with Territory chosen, and the Export picture dialog (Phase 7), each with names and readable text. A
screenshot for each style when a folder is given. Against the scratch server on
8765 (never the real data). Placeholder names only.

Usage: map0_styles.py [folder for screenshots]"""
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

SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
BASE = "http://127.0.0.1:8765"
STYLES = ("classic", "ember-tide", "mirage-dusk", "weathered-folio")
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def chunk(fill, cells=None):
    terrain = bytearray([fill]) * CELLS
    for (x, y), value in (cells or {}).items():
        terrain[y * CHUNK + x] = value
    return map_format.pack_chunk(map_format.ground_raw(bytes(terrain), bytes([128]) * CELLS))


# A painted map: grassland over the chunks around the middle, a patch of lake in one.
made = api.post(f"{W}/maps", json={"title": "Map 01", "width": 256, "height": 256}).json()["id"]
for terrain in ("grassland", "lake"):
    api.post(f"{W}/maps/{made}/terrains", json={"terrain": terrain}).raise_for_status()
lake = {(x, y): 2 for x in range(20, 44) for y in range(20, 44)}
items = [(1, 1, chunk(1, lake)), (2, 1, chunk(1)), (1, 2, chunk(1)), (2, 2, chunk(1, lake))]
api.put(f"{W}/maps/{made}/chunks", content=map_format.write_chunk_pack(GROUND, items),
        headers={"Content-Type": "application/octet-stream"}).raise_for_status()

V = "worldbuilder.workspace.activePane.view"
ED = V + ".editor"
SETTLED = f"""async () => {{
  const view = {V};
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  for (let i = 0; i < 600; i += 1) {{
    if (view.loaded && view.renderer && !view.renderer.pending && !view.renderer.frame && !view.renderer.jobs) break;
    await frame();
  }}
  await frame(); await frame();
  return view.loaded && !view.renderer.pending;
}}"""
GEO = f"""() => {{
  const r = {V}.renderer, b = {V}.canvas.getBoundingClientRect(), s = window.devicePixelRatio || 1;
  return {{ left: r.left, top: r.top, zoom: r.zoom, bx: b.left, by: b.top, scale: s }};
}}"""
# The pixel of a cell, and the colour the pane shows behind the sheet (its layers laid over the page's own).
PIXEL = f"""([x, y]) => {{
  const r = {V}.renderer;
  return [...{V}.canvas.getContext('2d').getImageData(r.left + x * r.zoom + 1, r.top + y * r.zoom + 1, 1, 1).data];
}}"""
BEHIND = f"""() => {{
  const probe = document.createElement('canvas').getContext('2d');
  const rgba = (value) => {{ probe.clearRect(0, 0, 1, 1); probe.fillStyle = '#000'; probe.fillStyle = value; probe.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; }};
  const over = (top, under) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3])).concat(1);
  const layers = [];
  for (let n = {V}.surface; n && n.nodeType === 1; n = n.parentElement) {{
    const v = rgba(getComputedStyle(n).backgroundColor);
    if (v[3] > 0) layers.push(v);
  }}
  let colour = rgba(getComputedStyle(document.body).backgroundColor);
  for (const layer of layers.reverse()) colour = over(layer, colour);
  return colour.slice(0, 3).map(Math.round);
}}"""
# Pixels along a row of the canvas, for the selection frame's line.
ROW = f"""([x0, x1, y]) => {{
  const r = {V}.renderer, ctx = {V}.canvas.getContext('2d');
  const data = ctx.getImageData(r.left + x0 * r.zoom, r.top + y * r.zoom, (x1 - x0) * r.zoom, 1).data;
  return Array.from({{ length: (x1 - x0) * r.zoom }}, (_, i) => [data[i * 4], data[i * 4 + 1], data[i * 4 + 2]]);
}}"""

errors = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "beforeunload" not in m.text else None)
        ev = lambda expr: page.evaluate(expr)  # noqa: E731

        def calm():
            page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))))")

        def press(key):
            ev(f"{V}.canvas.focus()")
            page.keyboard.press(key)
            calm()

        def found(root):
            return page.evaluate(UNNAMED, root) + page.evaluate(CONTRAST, root)

        for style in STYLES:
            api.patch(f"/api/worlds/{world}", json={"style": style}).raise_for_status()
            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_selector(".doc-item")
            page.evaluate("localStorage.clear()")
            page.reload()
            page.wait_for_selector(".doc-item")
            page.evaluate(f"worldbuilder.workspace.open('map', '{made}', {{ focus: true }})")
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{made}' && {V}?.loaded && {V}.editing", timeout=20000)
            ev(f"{V}.renderer.centreOn(100, 100, 4)")
            page.evaluate(SETTLED)
            says = lambda what: f"{style}: {what}"  # noqa: E731

            # the sheet
            bare, painted = page.evaluate(PIXEL, [30, 80]), page.evaluate(PIXEL, [100, 100])
            behind = page.evaluate(BEHIND)
            gap = max(abs(a - b) for a, b in zip(bare[:3], behind))
            check(says(f"the sheet is opaque (alpha {bare[3]}), differs from the pane behind it (by {gap} at most in a channel), and painted cells differ from paper"),
                  bare[3] == 255 and gap > 0 and painted[:3] != bare[:3], f"{bare} {behind} {painted}")

            # the relief row, open for the rest of the style's checks
            page.locator(".pane.is-active .map-view > .rel-toolbar button", has_text="Relief").click()
            calm()
            check(says("the relief row opens (sea level, light, hillshade, contours, animation)"),
                  page.locator(".pane.is-active .map-relief").is_visible()
                  and page.locator(".pane.is-active .map-relief input[type=range]").is_enabled())

            # the tool row, tool by tool
            for key, label in (("b", "Brush"), ("r", "Rectangle"), ("s", "Stamp with Scatter"), ("m", "Select"), ("u", "Height"), ("w", "River")):
                press("s" if key == "s" else key)
                if key == "s":
                    scatter = page.locator(".pane.is-active .map-tools button", has_text="Scatter")
                    if scatter.get_attribute("aria-pressed") != "true":
                        scatter.click()
                        calm()
                problems = found(".pane.is-active")
                check(says(f"names and contrast in the pane with the {label} tool's row showing"), not problems and page.locator(".pane.is-active .map-tools").is_visible(),
                      "; ".join(map(str, problems[:3])))
            # the side panel (Phase 5): the ruler's, then a pin's settings
            press("k")
            problems = found(".pane.is-active")
            check(says("names and contrast with the side panel showing the ruler"),
                  not problems and page.locator(".pane.is-active .map-side").is_visible(), "; ".join(map(str, problems[:3])))
            press("p")
            ev(f"{ED}.placing.addItem('pins', {{ id: 'pin-style-{style}', x: 100.5, y: 100.5, name: 'Pin 1', icon: '', color: '', card_id: '', map_id: '' }})")
            calm()
            problems = found(".pane.is-active")
            check(says("names and contrast with a pin's settings in the side panel, and the pin drawn"),
                  not problems and page.locator(".pane.is-active .map-details input.map-text").is_visible(), "; ".join(map(str, problems[:3])))
            press("Control+z")
            press("b")

            # the timeline bar and the Territory tool row (Phase 6)
            page.locator(".pane.is-active .map-view > .rel-toolbar").get_by_role("button", name="Timeline", exact=True).click()
            page.wait_for_function(f"!{V}.timeline.root.hidden", timeout=4000)
            calm()
            problems = found(".pane.is-active .map-timeline")
            check(says("names and contrast in the Timeline bar"), not problems and page.locator(".pane.is-active .map-timeline").is_visible(),
                  "; ".join(map(str, problems[:3])))
            page.locator(".pane.is-active .map-paint-group button", has_text="Territory").click()
            calm()
            problems = found(".pane.is-active .map-tools")
            check(says("names and contrast in the tool row with Territory chosen"),
                  not problems and page.locator(".pane.is-active select[aria-label=Territory]").is_visible(), "; ".join(map(str, problems[:3])))
            page.locator(".pane.is-active .map-paint-group button", has_text="Terrain").click()
            page.locator(".pane.is-active .map-view > .rel-toolbar").get_by_role("button", name="Timeline", exact=True).click()
            calm()

            # the Terrains menu and the New terrain dialog
            page.locator(".pane.is-active button[aria-label='Terrains']").click()
            page.wait_for_selector("[role=menu]")
            problems = page.evaluate(CONTRAST, "[role=menu]")
            check(says("the Terrains menu is readable"), not problems, "; ".join(map(str, problems[:3])))
            page.locator("[role=menu] [role=menuitem]", has_text="New terrain").click()
            dialog = page.locator("dialog.dialog")
            dialog.wait_for()
            problems = page.evaluate(UNNAMED, "dialog.dialog") + page.evaluate(CONTRAST, "dialog.dialog")
            check(says("the New terrain dialog has names and readable text"), not problems, "; ".join(map(str, problems[:3])))
            dialog.locator("button", has_text="Cancel").click()
            dialog.wait_for(state="hidden")

            # the Export picture dialog (Phase 7)
            page.locator(".pane.is-active button", has_text="Export picture").click()
            page.locator("dialog.dialog").wait_for()
            problems = found("dialog.dialog")
            check(says("the Export picture dialog has names and readable text"),
                  not problems and page.locator("dialog.dialog input[name=scale]").count() == 3, "; ".join(map(str, problems[:3])))
            page.keyboard.press("Escape")
            page.locator("dialog.dialog").wait_for(state="detached", timeout=4000)

            # a selection's frame shows
            press("m")
            ev(f"{V}.renderer.centreOn(100, 100, 4)")
            page.evaluate(SETTLED)
            g = page.evaluate(GEO)
            at = lambda x, y: (g["bx"] + (g["left"] + (x + 0.5) * g["zoom"]) / g["scale"], g["by"] + (g["top"] + (y + 0.5) * g["zoom"]) / g["scale"])  # noqa: E731
            without = page.evaluate(ROW, [80, 100, 80])
            page.mouse.move(*at(80, 80))
            page.mouse.down()
            page.mouse.move(*at(100, 100), steps=4)
            page.mouse.up()
            calm()
            with_frame = page.evaluate(ROW, [80, 100, 80])
            different = [(a, b) for a, b in zip(without, with_frame) if sum(abs(x - y) for x, y in zip(a, b)) >= 40]
            check(says(f"a selection's frame shows on the map: {len(different)} of {len(with_frame)} pixels on its top line differ clearly from the cells without it"),
                  ev(f"{ED}.selection !== null") and len(different) >= 8, f"{without[:2]} {with_frame[:8]}")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"map0_{style}.png"))
            press("Escape")

        errors = [e for e in errors if "status of 409" not in e and "status of 422" not in e]
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    if errors and len(results) and results[-1] is not False:
        print("page or console errors so far: " + "; ".join(errors[:4]))
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
