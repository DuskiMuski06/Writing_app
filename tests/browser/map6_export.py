"""Phase 7 of the maps-performance job in Edge: the map as a PNG picture, in Ember Tide. In a throwaway world, a
256 x 256 map ("Map 01") with grassland and two patches of lake painted through the API, a territory painted in the
political base, a stamp and a layer with one pin. With the real mouse and keyboard: the toolbar's "Export
picture..." opens a dialog (names and contrast; 1x, 2x, 4x with their sizes; Territories, Stamps and the layer as
checkboxes); an export at 1x, 2x and 4x is downloaded (the file name ends "(1x).png" and so on), decoded with Pillow
(256, 512 and 1,024 pixels square, RGBA), a painted cell's colour matches the map's own rendering of it, and
every pixel of a cell's block is the same (no smoothing, at 2x and 4x as at 1x); unticking Territories changes only
the territory's pixels, unticking the layer removes the pin's pixels (and only those), unticking Stamps removes the
stamp's; Cancel straight after Export at 4x closes the dialog without a file (or, if the export finished first,
says so as a NOTE line); no page errors. Against the scratch server on 8765 (never the real data). Placeholder
names only.

Usage: map6_export.py <scratch data/worlds> [folder for screenshots]"""
import struct
import sys
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

from app import map_format  # noqa: E402
from app.map_format import CELLS, CHUNK, GROUND, POLITICAL, RAW_SIZE  # noqa: E402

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


def chunk(fill, cells=None):
    terrain = bytearray([fill]) * CELLS
    for (x, y), value in (cells or {}).items():
        terrain[y * CHUNK + x] = value
    return map_format.pack_chunk(map_format.ground_raw(bytes(terrain), bytes([128]) * CELLS))


def political(cells):
    raw = bytearray(RAW_SIZE)
    for (x, y), value in cells.items():
        struct.pack_into("<H", raw, 2 * (y * CHUNK + x), value)
    return map_format.pack_chunk(bytes(raw))


def reddish(image):
    """How many pixels of an image are the pin's red (204, 34, 68)."""
    raw = image.convert("RGB").tobytes()
    return sum(1 for i in range(0, len(raw), 3) if raw[i] > 150 and raw[i + 1] < 90)


def put_pack(kind, items):
    api.put(f"{W}/maps/{M1}/chunks", content=map_format.write_chunk_pack(kind, items),
            headers={"Content-Type": "application/octet-stream"}).raise_for_status()


# Map 01: grassland over chunks (1,1) (2,1) (1,2) (2,2); lake at cells 84..107 square and 148..171 square.
M1 = api.post(f"{W}/maps", json={"title": "Map 01", "width": 256, "height": 256}).json()["id"]
for terrain in ("grassland", "lake"):
    api.post(f"{W}/maps/{M1}/terrains", json={"terrain": terrain}).raise_for_status()
lake = {(x, y): 2 for x in range(20, 44) for y in range(20, 44)}
put_pack(GROUND, [(1, 1, chunk(1, lake)), (2, 1, chunk(1)), (1, 2, chunk(1)), (2, 2, chunk(1, lake))])
TERR = api.post(f"{W}/maps/{M1}/territories", json={}).json()
# the territory: cells 68..87 square, in the base
put_pack(POLITICAL, [(1, 1, political({(x, y): 1 for x in range(4, 24) for y in range(4, 24)}))])
# A map big enough that 4x takes several strips and a moment, for Cancel.
M2 = api.post(f"{W}/maps", json={"title": "Map 02", "width": 1024, "height": 1024}).json()["id"]
PIN_AT = (200, 200)
api.post(f"{W}/maps/{M1}/layers", json={"put": [{"id": "layer-1", "name": "Layer 1", "pins": [
    {"id": "pin-1", "x": PIN_AT[0] + 0.5, "y": PIN_AT[1] + 0.5, "name": "Pin 1", "color": "#cc2244"}]}]}).raise_for_status()
STAMP_AT = (140, 150)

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
CELL = f"""([x, y]) => {{
  const r = {V}.renderer;
  return [...{V}.canvas.getContext('2d').getImageData(Math.floor(r.left + x * r.zoom), Math.floor(r.top + y * r.zoom), 1, 1).data];
}}"""

errors = []
downloads = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "beforeunload" not in m.text else None)
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        ev = lambda expr: page.evaluate(expr)  # noqa: E731
        folder = Path(tempfile.mkdtemp(prefix="map6_"))

        def calm():
            page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(r))))")

        def open_map(map_id=None):
            map_id = map_id or M1
            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_selector(".doc-item")
            page.evaluate("localStorage.clear()")
            page.reload()
            page.wait_for_selector(".doc-item")
            page.evaluate(f"worldbuilder.workspace.open('map', '{map_id}', {{ focus: true }})")
            page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'map:{map_id}' && {V}?.loaded && {V}.editing", timeout=20000)
            ev(f"{V}.renderer.centreOn(128, 128, 1)")
            page.evaluate(SETTLED)
            calm()

        def dialog():
            return page.locator("dialog.dialog")

        def open_dialog():
            page.locator(".pane.is-active button", has_text="Export picture").click()
            dialog().wait_for(timeout=8000)

        def set_box(name, on):
            box = dialog().locator(f"input[name={name}]")
            if box.is_checked() != on:
                box.click()
            return box.is_checked() == on

        def export(scale, territories, stamps, layer, label):
            """Open the dialog, choose, Export with the real mouse; returns the downloaded file as an RGBA image and its name."""
            open_dialog()
            dialog().locator(f"input[name=scale][value='{scale}']").click()
            ok = set_box("territories", territories) and set_box("stamps", stamps) and set_box("layer", layer)
            with page.expect_download(timeout=60000) as taken:
                dialog().locator("button[type=submit]").click()
            download = taken.value
            path = folder / f"{label}.png"
            download.save_as(str(path))
            dialog().wait_for(state="detached", timeout=15000)
            calm()
            image = Image.open(path)
            image.load()
            return image, download.suggested_filename, ok

        # =========================================================== the dialog
        try:
            open_map()
            stamp_id = ev(f"{ED}.stampSelect.value")
            api.post(f"{W}/maps/{M1}/stamps", json={"add": [{"id": "stamp-01", "stamp": stamp_id, "x": STAMP_AT[0], "y": STAMP_AT[1]}]}).raise_for_status()
            open_map()
            check("the map is loaded with its stamp, a layer and a territory (setup)",
                  ev(f"{V}.stamps.count") == 1 and len(ev(f"{ED}.placing.layers")) == 1 and TERR is not None, f"{ev(f'{V}.stamps.count')}")
            open_dialog()
            title = dialog().locator("h2, h1").first.text_content()
            labels = dialog().locator("label.map-export-option").all_text_contents()
            sizes = [l for l in labels if "pixels" in l]
            check("Export picture... opens the dialog: 1x, 2x, 4x with sizes 256 × 256, 512 × 512, 1,024 × 1,024 pixels",
                  len(sizes) == 3 and "256 × 256" in sizes[0] and "512 × 512" in sizes[1] and "1,024 × 1,024 pixels" in sizes[2]
                  and sizes[0].startswith("1×") and sizes[1].startswith("2×") and sizes[2].startswith("4×"), f"{title!r} {labels}")
            radios = dialog().locator("input[name=scale]")
            check("... 1x is chosen at first and all three scales can be chosen",
                  radios.count() == 3 and dialog().locator("input[name=scale][value='1']").is_checked()
                  and all(radios.nth(i).is_enabled() for i in range(3)))
            check("... Territories, Stamps and the layer are checkboxes (the layer is named Layer 1, and ticked)",
                  dialog().locator("input[name=territories][type=checkbox]").count() == 1 and dialog().locator("input[name=stamps][type=checkbox]").count() == 1
                  and dialog().locator("input[name=layer][type=checkbox]").count() == 1 and any("Layer 1" in l for l in labels)
                  and dialog().locator("input[name=layer]").is_checked() and dialog().locator("input[name=stamps]").is_checked(), str(labels))
            found = page.evaluate(UNNAMED, "dialog.dialog") + page.evaluate(CONTRAST, "dialog.dialog")
            check("the dialog has names and readable text", not found, "; ".join(map(str, found[:4])))
            if SHOTS:
                page.screenshot(path=str(SHOTS / "map6_dialog.png"))
            page.keyboard.press("Escape")
            dialog().wait_for(state="detached", timeout=4000)
            check("Escape closes the dialog (no download)", not downloads, str(downloads))
        except Exception as exc:  # noqa: BLE001
            check("the dialog stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # =========================================================== the exports
        pics = {}
        try:
            # the map's own rendering of two painted cells at zoom 1 (territories are off in the pane)
            ev(f"{V}.renderer.centreOn(128, 128, 1)")
            page.evaluate(SETTLED)
            calm()
            GRASS, LAKE, TERRITORY = (120, 100), (90, 90), (75, 75)
            on_map = {name: page.evaluate(CELL, list(at)) for name, at in (("grass", GRASS), ("lake", LAKE))}
            check("the map shows grass and lake as different colours (setup)", on_map["grass"][:3] != on_map["lake"][:3], str(on_map))

            for scale in (1, 2, 4):
                t0 = time.time()
                image, name, ok = export(scale, True, True, True, f"all_{scale}x")
                pics[scale] = image
                check(f"Export at {scale}x downloads '{name}' (the file name ends '({scale}x).png', after the map's title)",
                      name == f"Map 01 ({scale}x).png" and ok, name)
                side = 256 * scale
                check(f"... the {scale}x file is {side} × {side} pixels and RGBA ({image.size}, {image.mode}, {time.time() - t0:.1f} s)",
                      image.size == (side, side) and image.mode == "RGBA" and image.format == "PNG", f"{image.size} {image.mode} {image.format}")
            for scale in (1, 2, 4):
                for name, at in (("grass", GRASS), ("lake", LAKE)):
                    inside = 1 if scale > 1 else 0   # a block's second pixel (at 1x the block is one pixel)
                    got = pics[scale].getpixel((at[0] * scale + inside, at[1] * scale + inside))
                    want = on_map[name]
                    gap = max(abs(a - b) for a, b in zip(got[:3], want[:3]))
                    check(f"at {scale}x the {name} cell's colour in the file matches the map's own rendering of it (off by {gap} at most; file {got}, map {want})",
                          gap <= 6 and got[3] == 255, f"{got} {want}")

            # no smoothing: every pixel of a cell's block is the cell's colour, which is the 1x file's pixel
            for scale in (2, 4):
                bad = []
                regions = ((100, 108, 116, 124), (86, 86, 100, 100), (150, 150, 165, 165))
                for x0, y0, x1, y1 in regions:
                    for y in range(y0, y1):
                        for x in range(x0, x1):
                            block = pics[scale].crop((x * scale, y * scale, x * scale + scale, y * scale + scale))
                            if block.getcolors(1) is None or block.getpixel((0, 0)) != pics[1].getpixel((x, y)):
                                bad.append((x, y))
                check(f"at {scale}x every pixel of a cell's block is identical and equals the 1x cell ({sum((r[2] - r[0]) * (r[3] - r[1]) for r in regions)} cells checked, no smoothing)",
                      not bad, str(bad[:5]))
            if SHOTS:
                pics[4].resize((512, 512), Image.NEAREST).save(SHOTS / "map6_export_4x_half.png")
        except Exception as exc:  # noqa: BLE001
            check("the exports stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # =========================================================== the layers
        try:
            base = pics[1]
            image, _, ok_b = export(1, False, True, True, "no_territories")
            diff = ImageChops.difference(base.convert("RGB"), image.convert("RGB")).getbbox(alpha_only=False)
            at_t = (base.getpixel((TERRITORY[0], TERRITORY[1])), image.getpixel((TERRITORY[0], TERRITORY[1])))
            gap = max(abs(a - b) for a, b in zip(at_t[0][:3], at_t[1][:3]))
            check(f"unticking Territories changes the pixel at a territory cell (by {gap}), and only inside the territory (differences within {diff})",
                  ok_b and gap > 8 and diff is not None and diff[0] >= 66 and diff[1] >= 66 and diff[2] <= 90 and diff[3] <= 90, f"{at_t} {diff}")
            image, _, ok_c = export(1, True, True, False, "no_layer")
            diff = ImageChops.difference(base.convert("RGB"), image.convert("RGB")).getbbox(alpha_only=False)
            check(f"unticking the layer removes the pin's pixels, and only those (differences within {diff}, around {PIN_AT})",
                  ok_c and diff is not None and diff[0] >= PIN_AT[0] - 14 and diff[1] >= PIN_AT[1] - 14 and diff[2] <= PIN_AT[0] + 14 and diff[3] <= PIN_AT[1] + 14, str(diff))
            box = (PIN_AT[0] - 14, PIN_AT[1] - 14, PIN_AT[0] + 14, PIN_AT[1] + 14)
            red_with = reddish(base.crop(box))
            red_without = reddish(image.crop(box))
            check(f"... the pin is its colour in the picture with the layer ({red_with} reddish pixels) and not without ({red_without})", red_with >= 1 and red_without == 0, f"{red_with} {red_without}")
            image, _, ok_d = export(1, True, False, True, "no_stamps")
            diff = ImageChops.difference(base.convert("RGB"), image.convert("RGB")).getbbox(alpha_only=False)
            check(f"unticking Stamps removes the stamp's pixels (differences within {diff}, near {STAMP_AT}) and not the pin's",
                  ok_d and diff is not None and diff[2] < PIN_AT[0] - 14 and diff[3] < PIN_AT[1] - 14, str(diff))
            image, _, _ = export(1, False, False, False, "ground_only")
            check("with all three unticked the picture is the ground alone (differs from the full one)", ImageChops.difference(base.convert("RGB"), image.convert("RGB")).getbbox(alpha_only=False) is not None)
        except Exception as exc:  # noqa: BLE001
            check("the layers stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        # =========================================================== Cancel at 4x
        try:
            before = len(downloads)
            open_map(M2)
            open_dialog()
            dialog().locator("input[name=scale][value='4']").click()
            dialog().locator("button[type=submit]").click()
            cancelled_in_time = True
            try:
                dialog().locator("button", has_text="Cancel").click(timeout=1500)
            except Exception:  # noqa: BLE001
                cancelled_in_time = False
            dialog().wait_for(state="detached", timeout=20000)
            page.wait_for_timeout(1500)
            got_file = len(downloads) > before
            if got_file or not cancelled_in_time:
                print("NOTE the 4x export finished before Cancel could be clicked, so the cancel itself was not exercised "
                      f"(file downloaded: {got_file})")
            check("Cancel right after Export at 4x closes the dialog without a download (or the export had finished first: see the NOTE)",
                  (not got_file) or not cancelled_in_time, f"{downloads[before:]} in time: {cancelled_in_time}")
            open_dialog()
            check("the dialog opens again after a cancel (Export is enabled, no error shown)",
                  dialog().locator("button[type=submit]").is_enabled() and not dialog().locator(".form-error").text_content().strip())
            page.keyboard.press("Escape")
            dialog().wait_for(state="detached", timeout=4000)
        except Exception as exc:  # noqa: BLE001
            check("Cancel stopped on an error", False, repr(exc)[:400])
            page.keyboard.press("Escape")

        errors = [e for e in errors if "status of 409" not in e and "status of 422" not in e]
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    if errors and len(results) and results[-1] is not False:
        print("page or console errors so far: " + "; ".join(errors[:4]))
print(f"{sum(results)} of {len(results)} passed in {time.time() - STARTED:.0f} s")
sys.exit(0 if all(results) else 1)
