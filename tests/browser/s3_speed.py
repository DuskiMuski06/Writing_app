"""S3 speed: the Matrix (300 cards by 100 chapters on the synthetic world's
1,000-scene plan) and GET /cards/{id}/appearances. Scratch server on port 8765;
never the real data. The plan's settings are put back at the end.

Usage: s3_speed.py <synthetic world id>"""
import statistics
import sys
import time

import httpx
from playwright.sync_api import sync_playwright

world = sys.argv[1]
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
W = f"/api/worlds/{world}"
plans = [d for d in api.get(f"{W}/documents").json() if d["kind"] == "plan"]
plan = max(plans, key=lambda d: len(api.get(f"{W}/documents/{d['id']}").json()["data"]["chapters"]))
URL = f"{W}/documents/{plan['id']}"
before = api.get(URL).json()["data"]
scene = before["chapters"][50]["scenes"][4]

STEPS = """async ([kind, count, step]) => {
  const el = document.querySelector('.pane.is-active .mx-scroll');
  const times = [];
  for (let i = 0; i < count; i += 1) {
    const t = performance.now();
    if (kind === 'x') el.scrollLeft += step; else el.scrollTop += step;
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    times.push(performance.now() - t);
  }
  times.sort((a, b) => a - b);
  return { median: times[times.length >> 1], p90: times[Math.floor(times.length * 0.9)], worst: times.at(-1) };
}"""


def show(label, r):
    print(f"{label:<46} median {r['median']:6.1f}  p90 {r['p90']:6.1f}  worst {r['worst']:6.1f} ms")


def timings(call, runs=20):
    times = []
    for n in range(runs):
        start = time.perf_counter()
        call(n)
        times.append((time.perf_counter() - start) * 1000)
    times.sort()
    return {"median": statistics.median(times), "p90": times[int(runs * 0.9)], "worst": times[-1]}


try:
    # --- the server ---
    cast = sorted({c for ch in before["chapters"] for s in ch["scenes"] for c in s["cards"]})
    busy = max(cast, key=lambda c: sum(c in s["cards"] or c == s["pov"] for ch in before["chapters"] for s in ch["scenes"]))
    first = time.perf_counter()
    api.get(f"{W}/cards/{busy}/appearances")
    print(f"appearances, first request after a start of the index: {(time.perf_counter() - first) * 1000:.0f} ms")
    show("appearances, warm (20 cards in turn)", timings(lambda n: api.get(f"{W}/cards/{cast[n]}/appearances")))

    def edited(n):
        api.patch(f"{URL}/scenes/{scene['id']}", json={"title": f"Speed {n}"})
        start = time.perf_counter()
        api.get(f"{W}/cards/{busy}/appearances")
        return (time.perf_counter() - start) * 1000
    after_edit = sorted(edited(n) for n in range(10))
    print(f"{'appearances, right after a plan edit':<46} median {statistics.median(after_edit):6.1f}  worst {after_edit[-1]:6.1f} ms")
    api.patch(f"{URL}/scenes/{scene['id']}", json={"title": scene["title"]})

    # --- the Matrix ---
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        api.patch(URL, json={"data": {"view": "matrix", "matrix_gaps": True}})
        page.evaluate("window.__t0 = performance.now()")
        page.evaluate(f"worldbuilder.workspace.open('plan', '{plan['id']}', {{focus: true}})")
        page.wait_for_selector(".pane.is-active .mx-cell", timeout=60000)
        page.wait_for_timeout(50)
        print(f"open the plan in the Matrix: {page.evaluate('performance.now() - window.__t0'):.0f} ms; "
              f"rows {page.evaluate('document.querySelector(`.pane.is-active .mx-scroll`).getAttribute(`aria-rowcount`) - 1')}, "
              f"cells drawn {page.locator('.pane.is-active .mx-cell').count()} of {300 * 100}")
        show("Matrix: scroll down, 90 px a step", page.evaluate(STEPS, ["y", 60, 90]))
        # Only as far as the grid scrolls: steps past the end change nothing on screen,
        # and headless Edge then waits a long time for the next frame.
        room = page.evaluate("(() => { const g = document.querySelector('.pane.is-active .mx-scroll'); return g.scrollWidth - g.clientWidth; })()")
        show(f"Matrix: scroll sideways, 90 px a step ({room // 90} steps)", page.evaluate(STEPS, ["x", room // 90, 90]))
        page.evaluate("document.querySelector('.pane.is-active .mx-scroll').scrollTo(0, 0)")
        page.wait_for_timeout(100)
        page.locator(".pane.is-active .mx-cell").first.focus()
        moves = []
        for key in ["ArrowDown"] * 40 + ["ArrowRight"] * 40 + ["PageDown"] * 5:
            moves.append(page.evaluate(f"""async () => {{ const t = performance.now();
              document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {{key: '{key}', bubbles: true, cancelable: true}}));
              await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t; }}"""))
        moves.sort()
        print(f"{'Matrix: arrow keys (85 moves), to on screen':<46} median {statistics.median(moves):6.1f}  worst {moves[-1]:6.1f} ms")
        print(f"focus ended on: {page.evaluate('document.activeElement.getAttribute(`aria-label`)')}")
        redraw = page.evaluate("""async () => { const v = worldbuilder.workspace.activePane.view; const t = performance.now();
          v.matrix.invalidate(); v.render(); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
          return performance.now() - t; }""")
        print(f"Matrix: a full redraw (model and visible cells): {redraw:.0f} ms")
        browser.close()
finally:
    api.patch(URL, json={"data": {k: before.get(k, d) for k, d in (("view", "board"), ("matrix_gaps", False))}})
    print("plan settings restored")
