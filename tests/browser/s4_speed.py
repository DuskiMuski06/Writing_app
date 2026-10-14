"""S4 speed: a synthetic timeline (100 entries) showing the 1,000-scene plan's
dated scenes as a lane (about 600 drawn). Scratch server on port 8765; never the
real data. The timeline's settings are put back at the end.

Usage: s4_speed.py <synthetic world id>"""
import sys

import httpx
from playwright.sync_api import sync_playwright

world = sys.argv[1]
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
W = f"/api/worlds/{world}"
docs = api.get(f"{W}/documents").json()
plan = max((d for d in docs if d["kind"] == "plan"), key=lambda d: len(api.get(f"{W}/documents/{d['id']}").json()["data"]["chapters"]))
timeline = [d for d in docs if d["kind"] == "timeline"][0]
TL = f"{W}/documents/{timeline['id']}"
before = api.get(TL).json()["data"]

PAN = """async (count) => {
  const body = document.querySelector('.pane.is-active .tla-body');
  const box = body.getBoundingClientRect();
  const times = [];
  for (let i = 0; i < count; i += 1) {
    const t = performance.now();
    body.dispatchEvent(new WheelEvent('wheel', { deltaX: 40, clientX: box.left + 200, clientY: box.top + 100, bubbles: true, cancelable: true }));
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    times.push(performance.now() - t);
  }
  times.sort((a, b) => a - b);
  return { median: times[times.length >> 1], p90: times[Math.floor(times.length * 0.9)], worst: times.at(-1) };
}"""


def run(page, label):
    page.goto(f"{BASE}/worlds/{world}")
    page.wait_for_selector(".doc-group")
    page.evaluate("localStorage.clear()")
    page.evaluate("window.__t0 = performance.now()")
    page.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline['id']}', {{focus: true}})")
    page.wait_for_selector(".pane.is-active .tla-item", timeout=60000)
    page.wait_for_timeout(100)
    opened = page.evaluate("performance.now() - window.__t0")
    scenes = page.locator(".pane.is-active .tla-scene").count()
    pan = page.evaluate(PAN, 30)
    print(f"{label:<28} open {opened:5.0f} ms; {scenes:4d} scenes drawn; pan median {pan['median']:5.1f}  p90 {pan['p90']:5.1f}  worst {pan['worst']:5.1f} ms")


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
        api.patch(TL, json={"data": {"layout": "axis", "axis": None, "scene_plans": []}})
        run(page, "100 entries, no scenes")
        api.patch(TL, json={"data": {"axis": None, "scene_plans": [plan["id"]]}})
        run(page, "with the 1,000-scene plan")
        browser.close()
finally:
    api.patch(TL, json={"data": {k: before.get(k) for k in ("layout", "axis")} | {"scene_plans": before.get("scene_plans", [])}})
    print("timeline settings restored")
