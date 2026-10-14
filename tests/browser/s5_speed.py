"""S5 speed: the synthetic world's 2,000-entry timeline ("Timeline Large"), panned
and zoomed on the axis, without overlays and with 8 cards overlaid (ages,
locations, the assumption, the date cursor and the checks all on). Scratch
server on port 8765; never the real data. The timeline's settings are put back
at the end.

Usage: s5_speed.py <synthetic world id> [--overlays] [--port N] [label]
(--port runs it against another build serving the same scratch data.)"""
import sys

import httpx
from playwright.sync_api import sync_playwright

world = sys.argv[1]
with_overlays = "--overlays" in sys.argv
port = sys.argv[sys.argv.index("--port") + 1] if "--port" in sys.argv else "8765"
label = next((a for a in sys.argv[2:] if not a.startswith("--") and a != port), "")
BASE = f"http://127.0.0.1:{port}"
api = httpx.Client(base_url=BASE, timeout=60)
W = f"/api/worlds/{world}"
timeline = [d for d in api.get(f"{W}/documents").json() if d["title"] == "Timeline Large"][0]
TL = f"{W}/documents/{timeline['id']}"
before = api.get(TL).json()["data"]

FRAMES = """async ([kind, count]) => {
  const body = document.querySelector('.pane.is-active .tla-body');
  const box = body.getBoundingClientRect();
  const times = [];
  for (let i = 0; i < count; i += 1) {
    const t = performance.now();
    body.dispatchEvent(new WheelEvent('wheel', { deltaX: kind === 'pan' ? 40 : 0, deltaY: kind === 'pan' ? 0 : (i % 2 ? 60 : -60),
      ctrlKey: kind === 'zoom', clientX: box.left + box.width / 2, clientY: box.top + 80, bubbles: true, cancelable: true }));
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    times.push(performance.now() - t);
  }
  times.sort((a, b) => a - b);
  return { median: times[times.length >> 1], p90: times[Math.floor(times.length * 0.9)], worst: times.at(-1) };
}"""

settings = {"layout": "axis", "axis": None, "mode": "dated", "focus": ""}
if with_overlays:
    world_data = api.get(f"{W}/workspace").json()
    person = next(t for t in world_data["card_types"] if t["name"] == "Person")
    born, died = (f["key"] for f in person["fields"])
    people = [c["id"] for c in api.get(f"{W}/documents").json() if c["kind"] == "card" and c.get("type") == person["id"]][:8]
    settings.update({"overlay_cards": [{"card_id": p, "birth": born, "death": died} for p in people], "overlay_ages": True,
                     "overlay_locations": True, "overlay_assume": True, "overlay_checks": True,
                     "overlay_cursor": {"era": "year", "year": 1500}})
try:
    api.patch(TL, json={"data": settings})
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate("localStorage.clear()")
        page.evaluate("window.__t0 = performance.now()")
        page.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline['id']}', {{focus: true}})")
        page.wait_for_selector(".pane.is-active .tla-item", timeout=60000)
        if with_overlays:
            page.wait_for_selector(".pane.is-active .tla-ov-row", timeout=60000)
        page.wait_for_timeout(100)
        opened = page.evaluate("performance.now() - window.__t0")
        drawn = page.evaluate("document.querySelectorAll('.pane.is-active .tla-canvas *').length")
        pan = page.evaluate(FRAMES, ["pan", 40])
        zoom = page.evaluate(FRAMES, ["zoom", 20])
        print(f"--- {label or ('with 8 overlaid cards' if with_overlays else 'no overlays')}")
        print(f"open: {opened:.0f} ms; {drawn} elements on the axis")
        print(f"pan:  median {pan['median']:.1f} ms, p90 {pan['p90']:.1f}, worst {pan['worst']:.1f} per step")
        print(f"zoom: median {zoom['median']:.1f} ms, p90 {zoom['p90']:.1f}, worst {zoom['worst']:.1f} per step")
        browser.close()
finally:
    keys = ["layout", "axis", "mode", "focus", "overlay_cards", "overlay_ages", "overlay_locations", "overlay_assume", "overlay_checks", "overlay_cursor"]
    api.patch(TL, json={"data": {k: before.get(k) for k in keys if k in before}})
