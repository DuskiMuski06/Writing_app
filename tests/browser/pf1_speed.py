"""Sidebar speed on the synthetic world (tests/synthetic_world.py: 2,000 cards).
Works on the code before and after the virtual list, so the two can be compared.
Scratch server on port 8765 (or --port N).

Usage: pf1_speed.py <synthetic world id> [label] [--port N]

Reports: how many elements the list holds; a full redraw; scrolling the whole
list at 40 px a frame (frame intervals, frames per second, long tasks over
50 ms); a jump to the end and back; and a letter typed in the search box."""
import sys

from playwright.sync_api import sync_playwright

world = sys.argv[1]
port = sys.argv[sys.argv.index("--port") + 1] if "--port" in sys.argv else "8765"
label = next((a for a in sys.argv[2:] if not a.startswith("--") and a != port), "")
BASE = f"http://127.0.0.1:{port}"

STATS = """(times) => { times.sort((a, b) => a - b);
  return { median: times[times.length >> 1], p95: times[Math.floor(times.length * 0.95)], worst: times.at(-1) }; }"""

REDRAW = f"""async () => {{
  const times = [];
  for (let i = 0; i < 7; i += 1) {{
    const t = performance.now();
    worldbuilder.sidebar.render();
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    times.push(performance.now() - t);
  }}
  return ({STATS})(times);
}}"""

# Scroll 40 px on every frame, to the end of the list: the time between frames is
# what a wheel or a dragged scrollbar would show.
SCROLL = f"""async () => {{
  const list = document.getElementById('doc-list');
  list.scrollTop = 0;
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const long = [];
  const observer = new PerformanceObserver((found) => {{ for (const e of found.getEntries()) long.push(e.duration); }});
  observer.observe({{ type: 'longtask' }});
  const gaps = [];
  let last = await new Promise((r) => requestAnimationFrame(r));
  const end = list.scrollHeight - list.clientHeight;
  while (list.scrollTop < end - 1 && gaps.length < 600) {{
    list.scrollTop += 40;
    const now = await new Promise((r) => requestAnimationFrame(r));
    gaps.push(now - last);
    last = now;
  }}
  await new Promise((r) => setTimeout(r, 100));
  observer.disconnect();
  const stats = ({STATS})(gaps);
  return {{ ...stats, frames: gaps.length, fps: 1000 / stats.median, long: long.length, longest: Math.max(0, ...long), height: list.scrollHeight }};
}}"""

JUMP = f"""async () => {{
  const list = document.getElementById('doc-list');
  const times = [];
  for (let i = 0; i < 6; i += 1) {{
    const t = performance.now();
    list.scrollTop = i % 2 ? 0 : list.scrollHeight;
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    times.push(performance.now() - t);
  }}
  list.scrollTop = 0;
  return ({STATS})(times);
}}"""

TYPE = f"""async () => {{
  const search = document.getElementById('doc-search');
  const times = [];
  for (const text of ['a', 'an', 'a', '', 'e', 'el', '']) {{
    const t = performance.now();
    search.value = text;
    search.dispatchEvent(new Event('input', {{ bubbles: true }}));
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    times.push(performance.now() - t);
  }}
  return ({STATS})(times);
}}"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    page.on("dialog", lambda d: d.accept())
    page.goto(f"{BASE}/worlds/{world}")
    page.wait_for_selector(".doc-group")
    page.evaluate("localStorage.clear()")
    page.reload()
    page.wait_for_selector(".doc-group")
    page.wait_for_timeout(500)
    print(f"--- {label}")
    cards = page.evaluate("[...worldbuilder.store.documents.values()].filter((d) => d.kind === 'card').length")
    print(f"{cards} cards; the list holds {page.evaluate('document.getElementById(`doc-list`).querySelectorAll(`*`).length')} elements, "
          f"{page.evaluate('document.querySelectorAll(`#doc-list .doc-item`).length')} rows")
    r = page.evaluate(REDRAW)
    print(f"a full redraw: median {r['median']:.1f} ms, worst {r['worst']:.1f}")
    s = page.evaluate(SCROLL)
    print(f"scroll the whole list ({s['height']} px, {s['frames']} frames): median {s['median']:.1f} ms a frame ({s['fps']:.0f} fps), "
          f"p95 {s['p95']:.1f}, worst {s['worst']:.1f}; long tasks over 50 ms: {s['long']} (longest {s['longest']:.0f} ms)")
    j = page.evaluate(JUMP)
    print(f"jump to the end and back: median {j['median']:.1f} ms, worst {j['worst']:.1f}")
    t = page.evaluate(TYPE)
    print(f"a letter in the search box: median {t['median']:.1f} ms, worst {t['worst']:.1f}")
    browser.close()
