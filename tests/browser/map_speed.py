"""Speed of the map view in Edge, on the synthetic world's 4096 x 4096 map
(tests/synthetic_world.py --map), against the scratch server on 8765 (never the
real data). Prints numbers against the job's targets; it changes nothing but
two chunks of the scratch map (saved, to time a save).

- opening: time to something visible and to everything loaded, three times
- panning at every zoom step: the view moves a fixed distance each frame across
  parts of the map not drawn before, so tiles are being made as it goes; frame
  times (median as frames a second, 95th percentile), the time the drawing
  itself took, and how often the view had a tile still missing
- zooming through every step and back at one point: frame times
- saving, timed at the server: one chunk (a typical stroke), and four chunks in
  two region files
- the sea level changed: time until every tile in view is new (whole map, 100%)
- the downhill tracer from four places on the map
- panning at 25% and 100% with 5,000 pins, 300 regions, 300 paths and 1,000
  labels in a layer (in the page only, not saved)
- scrubbing the timeline (Phase 6): three keyframes of the political layer, each
  holding 256 chunks of its own (added to the scratch map the first time), and
  the date moved every frame through them and between them, with the whole map
  in view and at 100%: frame times, the work of each date change, long tasks
- memory: the cells, the tile cache, and the page's JavaScript heap

Usage: map_speed.py <synthetic world id> [frames per pan, default 120]"""
import statistics
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app import map_format  # noqa: E402
from app.map_format import CELLS, GROUND, POLITICAL  # noqa: E402

WORLD = sys.argv[1]
FRAMES = int(sys.argv[2]) if len(sys.argv) > 2 else 120
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
W = f"/api/worlds/{WORLD}"
MAP = next(d["id"] for d in api.get(f"{W}/documents").json() if d["kind"] == "map")
VIEW = "worldbuilder.workspace.activePane.view"

SETTLED = """async () => {
  const view = worldbuilder.workspace.activePane.view;
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  for (let i = 0; i < 900; i += 1) {
    if (view.loaded && !view.renderer.pending && !view.renderer.frame && !view.renderer.jobs) break;
    await frame();
  }
  await frame(); await frame();
}"""
# Pan `frames` frames, `step` pixels each, from a start cell; back and forth
# across the map along a row not seen before.
PAN = """async ([zoom, frames, step, startX, startY]) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer;
  const frame = () => new Promise((f) => requestAnimationFrame(f));
  r.centreOn(startX, startY, zoom);
  for (let i = 0; i < 900 && (r.pending || r.frame || r.jobs); i += 1) await frame();
  await frame();
  const long = [];
  const observer = new PerformanceObserver((found) => { for (const e of found.getEntries()) long.push(e.duration); });
  observer.observe({ type: 'longtask' });
  const gaps = [], draws = []; let missing = 0, direction = -1;
  let last = await frame();
  for (let i = 0; i < frames; i += 1) {
    const before = r.left;
    r.panBy(direction * step, 0);
    if (r.left === before) { direction = -direction; r.panBy(direction * step, 0); }
    const now = await frame();
    gaps.push(now - last); last = now;
    draws.push(r.lastDraw);
    if (r.pending) missing += 1;
  }
  await new Promise((f) => setTimeout(f, 60));
  observer.disconnect();
  gaps.sort((a, b) => a - b); draws.sort((a, b) => a - b);
  return { median: gaps[gaps.length >> 1], p95: gaps[Math.floor(gaps.length * 0.95)], worst: gaps.at(-1),
    draw: draws[draws.length >> 1], drawWorst: draws.at(-1), missing, long: long.length };
}"""
# Change the sea level `times` times (between two levels), each time waiting
# until every tile in view has been made again; long tasks counted meanwhile.
SEA = """async ([low, high, _]) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer;
  const frame = () => new Promise((f) => requestAnimationFrame(f));
  const long = [];
  const observer = new PerformanceObserver((found) => { for (const e of found.getEntries()) long.push(e.duration); });
  observer.observe({ type: 'longtask' });
  const whole = [];
  for (const level of [high, low, high]) {
    const started = performance.now();
    view.setRelief({ sea_level: level });
    await frame();
    for (let i = 0; i < 900 && (r.pending || r.jobs || r.style.seaLevel !== level); i += 1) await frame();
    whole.push(performance.now() - started);
  }
  await new Promise((f) => setTimeout(f, 60));
  observer.disconnect();
  return { whole, long: long.length };
}"""
# The tracer as the River tool runs it (the planes copied, then a worker), on
# its own pool so no river is drawn into the scratch map.
TRACE = """async (starts) => {
  const view = worldbuilder.workspace.activePane.view, m = view.model, style = view.renderer.style;
  const { WorkerPool } = await import('/static/js/workerpool.js');
  const pool = new WorkerPool(new URL('/static/js/workers/mapfill.js', location.href), { name: 'trace-speed', size: 1 });
  const out = [];
  for (const [x, y] of starts) {
    const long = [];
    const observer = new PerformanceObserver((found) => { for (const e of found.getEntries()) long.push(e.duration); });
    observer.observe({ type: 'longtask' });
    const started = performance.now();
    const map = { terrain: m.terrain.slice(), elevation: m.elevation.slice(), river: m.river ? m.river.slice() : null,
      stride: m.stride, width: m.width, height: m.height, water: style.water.slice(0, 256), keep: style.keep.slice(), seaLevel: style.seaLevel };
    const result = await pool.run({ op: 'trace', map, x, y }, { transfer: [map.terrain.buffer, map.elevation.buffer] });
    const ms = performance.now() - started;
    await new Promise((f) => setTimeout(f, 60));
    observer.disconnect();
    out.push({ ms, cells: result.path ? result.path.length : result.reason, long: long.length });
  }
  pool.terminate?.();
  return out;
}"""
# A layer of places spread over the map, set in the page only (never saved):
# placed by a fixed arithmetic, so every run draws the same.
CROWD = """() => {
  const view = worldbuilder.workspace.activePane.view;
  const at = (i, k) => ((i * 2654435761 + k * 40503) >>> 0) % 4000 + 48;
  const layer = { id: 'speed', name: 'Layer A', visible: true, locked: false, opacity: 1, min_zoom: 0, max_zoom: 0,
    pins: [], regions: [], paths: [], labels: [] };
  for (let i = 0; i < 5000; i += 1) layer.pins.push({ id: `p${i}`, x: at(i, 1), y: at(i, 2), name: '', icon: ['', 'star', 'square'][i % 3], color: '', card_id: '', map_id: '' });
  for (let i = 0; i < 300; i += 1) {
    const x = at(i, 3), y = at(i, 4);
    layer.regions.push({ id: `r${i}`, points: [[x, y], [x + 30, y + 4], [x + 26, y + 28], [x + 2, y + 24]], name: '', color: '', card_id: '', map_id: '' });
    layer.paths.push({ id: `t${i}`, points: [[x, y + 40], [x + 20, y + 50], [x + 45, y + 44], [x + 60, y + 70]], name: '', color: '', width: 2, style: i % 2 ? 'dashed' : 'solid', card_id: '' });
  }
  for (let i = 0; i < 1000; i += 1) layer.labels.push({ id: `l${i}`, x: at(i, 5), y: at(i, 6), text: `Label ${i + 1}`, size: 'medium', color: '' });
  view.editor.placing.setLayers([layer]);
}"""
# Move the timeline's date every frame through `dates` (round and round) for
# `frames` frames: frame gaps, the page's own work for each change, long tasks.
SCRUB = """async ([frames, dates, zoom, x, y]) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer;
  const frame = () => new Promise((f) => requestAnimationFrame(f));
  if (zoom) r.centreOn(x, y, zoom); else view.fit();
  for (let i = 0; i < 900 && (r.pending || r.frame || r.jobs); i += 1) await frame();
  const long = [];
  const observer = new PerformanceObserver((found) => { for (const e of found.getEntries()) long.push(e.duration); });
  observer.observe({ type: 'longtask' });
  const gaps = [], work = [], changed = [];
  let last = await frame();
  for (let i = 0; i < frames; i += 1) {
    const started = performance.now();
    const chunks = view.political.setDate(dates[i % dates.length]);
    view.territoryChunks(chunks);
    view.timeline.positionsNow();
    work.push(performance.now() - started);
    changed.push(chunks.length);
    const now = await frame();
    gaps.push(now - last); last = now;
  }
  await new Promise((f) => setTimeout(f, 60));
  observer.disconnect();
  gaps.sort((a, b) => a - b); work.sort((a, b) => a - b);
  return { median: gaps[gaps.length >> 1], p95: gaps[Math.floor(gaps.length * 0.95)], worst: gaps.at(-1),
    work: work[work.length >> 1], workWorst: work.at(-1), chunks: Math.max(...changed), long: long.length };
}"""
ZOOMING = """async (zooms) => {
  const view = worldbuilder.workspace.activePane.view, r = view.renderer;
  const frame = () => new Promise((f) => requestAnimationFrame(f));
  r.centreOn(2048, 2048, zooms[0]);
  for (let i = 0; i < 900 && (r.pending || r.frame || r.jobs); i += 1) await frame();
  const gaps = [];
  let last = await frame();
  for (const zoom of [...zooms, ...[...zooms].reverse(), ...zooms]) {
    r.zoomAt(zoom, 700, 400);
    for (let i = 0; i < 6; i += 1) { const now = await frame(); gaps.push(now - last); last = now; }
  }
  gaps.sort((a, b) => a - b);
  return { median: gaps[gaps.length >> 1], p95: gaps[Math.floor(gaps.length * 0.95)], worst: gaps.at(-1), frames: gaps.length };
}"""


def line(name, value, target, ok):
    print(f"{'ok  ' if ok else 'OVER'} {name}: {value}   (target {target})")


def keyframes_for_scrubbing():
    """Three keyframes at years 100, 200 and 300 on the scratch map, each with a
    16 x 16 block of chunks of its own (painted with territory 1 to 3), made the
    first time only. Returns the dates to scrub through."""
    era = api.get(f"{W}/calendar").json()["eras"][0]["id"]
    have = api.get(f"{W}/documents/{MAP}").json()["data"].get("keyframes", [])
    if len(have) < 3:
        for n, year in enumerate((100, 200, 300)):
            made = api.post(f"{W}/maps/{MAP}/keyframes", json={"date": {"era": era, "year": year}}).json()
            kf = next(k["id"] for k in made["data"]["keyframes"] if k["date"]["year"] == year)
            raw = bytes([n + 1, 0]) * CELLS
            items = [(cx, cy, map_format.pack_chunk(raw)) for cy in range(8 + 8 * n, 24 + 8 * n) for cx in range(8 + 8 * n, 24 + 8 * n)]
            api.put(f"{W}/maps/{MAP}/chunks", params={"keyframe": kf}, content=map_format.write_chunk_pack(POLITICAL, items),
                    headers={"Content-Type": "application/octet-stream"}).raise_for_status()
    return [None] + [{"era": era, "year": year} for year in (100, 150, 200, 250, 300, 350, 250, 150)]


def chunk(seed):
    terrain = bytes((seed + i // 7) % 12 + 1 for i in range(CELLS))
    return map_format.pack_chunk(map_format.ground_raw(terrain, bytes((seed * 3 + i) % 256 for i in range(CELLS))))


SCRUB_DATES = keyframes_for_scrubbing()

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_context(viewport={"width": 1400, "height": 900}).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{BASE}/worlds/{WORLD}")
    page.wait_for_selector(".doc-item")
    page.evaluate("localStorage.clear()")

    # --- opening ---
    opens = []
    for _ in range(3):
        page.reload()
        page.wait_for_selector(".doc-item")
        page.evaluate(f"worldbuilder.workspace.open('map', '{MAP}', {{ focus: true }})")
        page.wait_for_function(f"{VIEW}?.timing?.loaded > 0", timeout=60000)
        opens.append(page.evaluate(f"{VIEW}.timing"))
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")
    first = sorted(t["firstFrame"] for t in opens)
    loaded = sorted(t["loaded"] for t in opens)
    line("open: something visible", f"{first[1]:.0f} ms (of 3: {first[0]:.0f} to {first[2]:.0f})", "under 1,500 ms", first[1] < 1500)
    line("open: everything loaded", f"{loaded[1]:.0f} ms (of 3: {loaded[0]:.0f} to {loaded[2]:.0f})", "under 4,000 ms", loaded[1] < 4000)

    page.evaluate(f"worldbuilder.workspace.open('map', '{MAP}', {{ focus: true }})")
    page.wait_for_function(f"{VIEW}?.timing?.loaded > 0", timeout=60000)
    canvas = page.evaluate(f"[{VIEW}.canvas.width, {VIEW}.canvas.height]")
    print(f"     the map's canvas is {canvas[0]} by {canvas[1]} pixels")

    # --- panning at every zoom step ---
    zooms = page.evaluate("import('/static/js/map/tiles.js').then((m) => m.ZOOMS)")
    for index, zoom in enumerate(zooms):
        # A different row of the map for each zoom, so nothing is cached from the pan before.
        row = 300 + index * 330
        stats = page.evaluate(PAN, [zoom, FRAMES, 24, 3600, row])
        fps = 1000 / stats["median"]
        line(f"pan at {zoom * 100:g}%",
             f"{fps:.0f} frames a second, 95th percentile {stats['p95']:.1f} ms, worst {stats['worst']:.1f}; drawing {stats['draw']:.2f} ms "
             f"(worst {stats['drawWorst']:.1f}); a tile still missing in {stats['missing']} of {FRAMES} frames; tasks over 50 ms: {stats['long']}",
             "55 a second or more, 95th under 25 ms", fps >= 55 and stats["p95"] < 25)

    stats = page.evaluate(ZOOMING, zooms)
    line("zoom through every step, three times", f"{1000 / stats['median']:.0f} frames a second, 95th percentile {stats['p95']:.1f} ms, worst {stats['worst']:.1f} ({stats['frames']} frames)",
         "55 a second or more, 95th under 25 ms", 1000 / stats["median"] >= 55 and stats["p95"] < 25)

    # --- the sea level, changed: every tile in view is made again (at the fit and at 100%) ---
    page.wait_for_function(f"{VIEW}.editing", timeout=10000)
    for label, zoom_expr in (("the whole map in view", f"{VIEW}.fit()"), ("at 100%", f"{VIEW}.renderer.centreOn(2048, 2048, 1)")):
        page.evaluate(zoom_expr)
        page.evaluate(SETTLED)
        times = page.evaluate(SEA, [40, 120, 60])
        line(f"sea level changed, {label}: until every tile in view is new",
             f"median {statistics.median(times['whole']):.0f} ms, worst {max(times['whole']):.0f} (3 changes); tasks over 50 ms meanwhile: {times['long']}",
             "under 1,000 ms, the page free", max(times["whole"]) < 1000 and times["long"] == 0)
    page.evaluate(f"{VIEW}.setRelief({{ sea_level: 0 }}); {VIEW}.flushRelief()")

    # --- the downhill tracer, from a few places, in its worker ---
    traces = page.evaluate(TRACE, [[600, 600], [2048, 2048], [3500, 1200], [1200, 3300]])
    worst = max(t["ms"] for t in traces)
    line("trace downhill on the 4096 map", ", ".join(f"{t['cells']} cells in {t['ms']:.0f} ms" for t in traces) + f"; tasks over 50 ms meanwhile: {sum(t['long'] for t in traces)}",
         "under 2,000 ms each, the page free", worst < 2000 and all(t["long"] == 0 for t in traces))

    # --- panning with many places on the map (drawn each frame over the tiles) ---
    page.evaluate(CROWD)
    for zoom, row in ((0.25, 1500), (1, 2600)):
        stats = page.evaluate(PAN, [zoom, FRAMES, 24, 3600, row])
        fps = 1000 / stats["median"]
        line(f"pan at {zoom * 100:g}% with 5,000 pins, 300 regions, 300 paths and 1,000 labels",
             f"{fps:.0f} frames a second, 95th percentile {stats['p95']:.1f} ms, worst {stats['worst']:.1f}; drawing {stats['draw']:.2f} ms (worst {stats['drawWorst']:.1f}); tasks over 50 ms: {stats['long']}",
             "55 a second or more, 95th under 25 ms", fps >= 55 and stats["p95"] < 25)
    page.evaluate(f"{VIEW}.editor.placing.setLayers([])")

    # --- scrubbing the timeline: the territories as they were at each date ---
    page.evaluate(f"{VIEW}.setPolitical(true); {VIEW}.showTimeline(true)")
    for label, zoom, x, y in (("the whole map in view", 0, 0, 0), ("at 100%", 1, 1536, 1536)):
        stats = page.evaluate(SCRUB, [FRAMES, SCRUB_DATES, zoom, x, y])
        fps = 1000 / stats["median"]
        line(f"scrub the timeline, {label}",
             f"{fps:.0f} frames a second, 95th percentile {stats['p95']:.1f} ms, worst {stats['worst']:.1f}; each date change {stats['work']:.2f} ms "
             f"(worst {stats['workWorst']:.1f}, up to {stats['chunks']} chunks swapped); tasks over 50 ms: {stats['long']}",
             "55 a second or more, 95th under 25 ms", fps >= 55 and stats["p95"] < 25)
    page.evaluate(f"{VIEW}.timeline.setDate(null, {{ save: false }})")

    # --- memory ---
    page.evaluate(SETTLED)
    memory = page.evaluate(f"(() => {{ const v = {VIEW}; return [v.model.bytes + v.political.bytes, v.renderer.cacheBytes, v.renderer.cache.maxBytes + 2 * 24 * 1048576, performance.memory ? performance.memory.usedJSHeapSize : 0]; }})()")
    session = page.context.new_cdp_session(page)
    session.send("Performance.enable")
    metrics = {m["name"]: m["value"] for m in session.send("Performance.getMetrics")["metrics"]}
    mb = lambda n: f"{n / 1048576:.0f} MB"  # noqa: E731
    total = memory[0] + memory[2] + metrics.get("JSHeapUsedSize", 0)
    line("memory", f"cells {mb(memory[0])}, tile pictures {mb(memory[1])} now (never over {mb(memory[2])}), the page's other JavaScript {mb(metrics.get('JSHeapUsedSize', 0))}: "
         f"at most {mb(total)}", "300 MB or less", total <= 300 * 1048576)
    browser.close()

# --- saving, at the server ---
for name, items in (("one chunk (a typical stroke)", lambda n: [(10, 10, chunk(n))]),
                    ("four chunks in two region files", lambda n: [(7, 20, chunk(n)), (8, 20, chunk(n + 1)), (7, 21, chunk(n + 2)), (8, 21, chunk(n + 3))])):
    times = []
    for n in range(25):
        body = map_format.write_chunk_pack(GROUND, items(n))
        started = time.perf_counter()
        api.put(f"{W}/maps/{MAP}/chunks", content=body, headers={"Content-Type": "application/octet-stream"}).raise_for_status()
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    line(f"save {name}", f"median {statistics.median(times):.1f} ms, 95th percentile {times[int(len(times) * 0.95)]:.1f}, worst {times[-1]:.1f} (25 saves, request and answer included)",
         "under 100 ms", times[int(len(times) * 0.95)] < 100)
if errors:
    print("page errors: " + "; ".join(errors[:4]))
