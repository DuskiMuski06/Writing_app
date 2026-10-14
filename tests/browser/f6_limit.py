"""F6 tuning in Edge, on the synthetic world (tests/synthetic_world.py: 2,000 cards,
500 related by 1,500 links, and dense mentions): selecting a card doesn't lay the
graph out again, and no action freezes the tab for more than about 2 seconds.

- Over DRAW_LIMIT (350) cards to draw, the graph asks first ("This would draw N cards
  and may be slow…") with Filter…, Group… and Show anyway.
- Show anyway lays the graph out in slices, with progress and Cancel, and every
  card lands exactly where an unsliced run (forceLayout) puts it.
- "Freeze" is the longest gap between two animation frames while an action runs:
  script, style, layout and paint together, as the user feels it.

Usage: f6_limit.py <synthetic world id>   (scratch server on port 8765)"""
import re
import statistics
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
from probes import CONTRAST, UNNAMED  # noqa: E402

world = sys.argv[1]
# How many cards the world has (2,000 from F6, 2,012 since the story plans' people
# in S5): the tray draws them all. The mentions layer's count is read from its
# question, then checked against what's drawn.
TOTAL = sum(1 for d in httpx.get(f"http://127.0.0.1:8765/api/worlds/{world}/documents", timeout=60).json() if d["kind"] == "card")
BASE = "http://127.0.0.1:8765"
FREEZE_LIMIT = 2200  # ms: "about 2 seconds"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


# The longest gap between animation frames since the last reset.
WATCH = """() => {
  if (window.__gaps) { __gaps.max = 0; __gaps.last = performance.now(); return; }
  window.__gaps = { max: 0, last: performance.now() };
  const loop = () => { const now = performance.now(); __gaps.max = Math.max(__gaps.max, now - __gaps.last); __gaps.last = now; requestAnimationFrame(loop); };
  requestAnimationFrame(loop);
}"""
FROZE = "() => Math.round(Math.max(__gaps.max, performance.now() - __gaps.last))"

FRAMES = """async ([kind, count]) => {
  const canvas = document.querySelector('.pane.is-active .rel-canvas');
  const box = canvas.getBoundingClientRect();
  const times = [];
  for (let i = 0; i < count; i += 1) {
    const t = performance.now();
    canvas.dispatchEvent(new WheelEvent('wheel', { deltaX: kind === 'pan' ? 12 : 0, deltaY: kind === 'pan' ? 8 : (i % 2 ? 40 : -40),
      ctrlKey: kind === 'zoom', clientX: box.left + box.width / 2, clientY: box.top + box.height / 2, bubbles: true, cancelable: true }));
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    times.push(performance.now() - t);
  }
  times.sort((a, b) => a - b);
  return { median: times[times.length >> 1], worst: times.at(-1) };
}"""

# The view's positions, copied (x, y per card).
POSITIONS = "() => Object.fromEntries([...worldbuilder.workspace.activePane.view.positions].map(([id, p]) => [id, [p.x, p.y]]))"

# Lay out again, unsliced, from what the view's last layout was made of (its
# positionsKey: the cards, the lines and the widths) and the positions it started
# from; count the cards that land anywhere else.
REFERENCE = """async (previous) => {
  const { forceLayout } = await import('/static/js/kinds/relations.js');
  const view = worldbuilder.workspace.activePane.view;
  const [ids, pairs, widths] = JSON.parse(view.positionsKey);
  const width = new Map(ids.map((id, i) => [id, widths[i]]));
  const before = new Map(Object.entries(previous).map(([id, [x, y]]) => [id, { x, y }]));
  const t = performance.now();
  const ref = forceLayout(ids, pairs.map(([source, target]) => ({ source, target })), before, (id) => width.get(id));
  const took = performance.now() - t;
  const off = ids.filter((id) => ref.get(id).x !== view.positions.get(id).x || ref.get(id).y !== view.positions.get(id).y);
  return { cards: ids.length, off: off.length, took: Math.round(took) };
}"""

# Non-text contrast of the progress bar's fill against its track.
BAR_CONTRAST = """() => {
  const probe = document.createElement('canvas').getContext('2d');
  const rgba = (v) => { probe.clearRect(0, 0, 1, 1); probe.fillStyle = '#000'; probe.fillStyle = v; probe.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; };
  const over = (top, under) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3])).concat(1);
  const bg = (el) => { const layers = []; for (let n = el; n && n.nodeType === 1; n = n.parentElement) { const v = rgba(getComputedStyle(n).backgroundColor); if (v[3] > 0) layers.push(v); }
    let c = rgba(getComputedStyle(document.body).backgroundColor); for (const l of layers.reverse()) c = over(l, c); return c; };
  const lum = ([r, g, b]) => { const f = (c) => { c /= 255; return c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4; }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const [x, y] = [lum(bg(document.querySelector('.pane.is-active .rel-progress-bar'))), lum(bg(document.querySelector('.pane.is-active .rel-progress')))].sort((p, q) => q - p);
  return (x + .05) / (y + .05);
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
    page.goto(f"{BASE}/worlds/{world}")
    page.wait_for_selector(".doc-group")
    page.evaluate("localStorage.clear()")
    page.reload()
    page.wait_for_selector(".doc-group")
    pane = ".pane.is-active"
    view = "worldbuilder.workspace.activePane.view"
    message = page.locator(f"{pane} .rel-message")
    nodes = lambda: page.evaluate(f"document.querySelectorAll('{pane} .rel-node').length")  # noqa: E731
    announced = lambda: page.evaluate("document.getElementById('announcer').textContent")  # noqa: E731
    drawn = f"!document.querySelector('{pane} .rel-canvas').hidden && document.querySelectorAll('{pane} .rel-node').length > 0"

    # --- opening the whole-world graph: 500 related cards, over the limit ---
    page.evaluate(WATCH)
    page.evaluate("worldbuilder.workspace.open('relations', 'world')")
    page.wait_for_selector(f"{pane} .rel-message:not([hidden])", timeout=60000)
    text = message.inner_text()
    check("over the limit, opening the graph asks first", "This would draw 500 cards and may be slow. Narrow it with a filter, a group, or Show anyway." in text, text)
    check("...with Filter…, Group… and Show anyway",
          [b.strip() for b in message.locator("button").all_inner_texts()] == ["Filter…", "Group…", "Show anyway"], message.locator("button").all_inner_texts())
    check("...and says so to a screen reader", "This would draw 500 cards" in announced(), announced())
    check("...names and contrast", not page.evaluate(UNNAMED, pane) and not page.evaluate(CONTRAST, pane), str(page.evaluate(CONTRAST, pane)))
    check(f"opening froze the tab under {FREEZE_LIMIT} ms", page.evaluate(FROZE) < FREEZE_LIMIT, f"{page.evaluate(FROZE)} ms")

    message.locator("button", has_text="Filter…").click()
    page.wait_for_selector(".menu")
    check("Filter… opens the filter menu", page.locator(".menu").get_attribute("aria-label") == "Filter relations")
    page.keyboard.press("Escape")
    message.locator("button", has_text="Group…").click()
    page.wait_for_selector(".menu")
    check("Group… opens the groups menu", page.locator(".menu").get_attribute("aria-label") == "Groups")
    page.keyboard.press("Escape")

    # --- Show anyway: in slices, with progress, the same as unsliced ---
    page.evaluate(WATCH)
    message.locator("button", has_text="Show anyway").click()
    page.wait_for_selector(f"{pane} .rel-progress[role=progressbar]", timeout=5000)
    check("Show anyway shows progress (a named progress bar) and Cancel",
          page.locator(f"{pane} .rel-progress").get_attribute("aria-label") == "Laying out the graph"
          and message.locator("button", has_text="Cancel").count() == 1)
    check("...announced", "Laying out 500 cards" in announced(), announced())
    page.wait_for_function(drawn, timeout=120000)
    froze = page.evaluate(FROZE)
    check(f"500 cards laid out in slices and drawn, never freezing over {FREEZE_LIMIT} ms", froze < FREEZE_LIMIT, f"longest frame {froze} ms")
    ref = page.evaluate(REFERENCE, {})
    check("every card lands where an unsliced run puts it (500 cards)", ref["off"] == 0, f"{ref['off']} of {ref['cards']} elsewhere; unsliced run {ref['took']} ms")

    # --- (a) selecting a card doesn't lay the graph out again ---
    before = page.evaluate(POSITIONS)
    ids = sorted(before)
    times = []
    for i in range(7):
        times.append(page.evaluate(f"""async () => {{ const t = performance.now();
          document.querySelector(`{pane} .rel-node[data-id="{ids[i * 40]}"]`).click();
          await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t; }}"""))
    after = page.evaluate(POSITIONS)
    check("selecting cards moves no card", before == after, f"{sum(before[k] != after.get(k) for k in before)} moved")
    check("selecting a card takes well under a second at 500 cards", max(times) < 1000,
          f"median {statistics.median(times):.0f} ms, worst {max(times):.0f} ms")
    page.evaluate(f"{view}.centreOn('')")
    pan = page.evaluate(FRAMES, ["pan", 30])
    zoom = page.evaluate(FRAMES, ["zoom", 16])
    print(f"INFO 500 cards: pan median {pan['median']:.0f} ms, worst {pan['worst']:.0f}; zoom median {zoom['median']:.0f} ms, worst {zoom['worst']:.0f}")

    # --- the tray: 2,000 cards to draw, no new layout ---
    page.evaluate(WATCH)
    page.evaluate(f"{view}.toggleIsolated()")
    text = message.inner_text()
    check(f"turning on the tray asks first ({TOTAL:,} cards)", f"This would draw {TOTAL:,} cards and may be slow." in text, text)
    page.evaluate(WATCH)
    message.locator("button", has_text="Show anyway").click()
    page.wait_for_function(drawn, timeout=60000)
    froze = page.evaluate(FROZE)
    check(f"the tray drawn ({TOTAL:,} cards), never freezing over {FREEZE_LIMIT} ms", froze < FREEZE_LIMIT and nodes() == TOTAL, f"longest frame {froze} ms, {nodes()} cards")
    tray_positions = page.evaluate(POSITIONS)
    check("the tray didn't move the graph's cards", tray_positions == before)
    page.evaluate(f"{view}.toggleIsolated()")
    page.wait_for_function(drawn, timeout=60000)

    # --- the mentions layer: 1,998 cards, 32,000-odd lines ---
    page.evaluate(WATCH)
    page.evaluate(f"{view}.toggleMentions()")
    page.wait_for_function(f"document.querySelector('{pane} .rel-message:not([hidden])')?.textContent.includes('This would draw')", timeout=60000)
    text = message.inner_text()
    asked = re.search(r"This would draw ([\d,]+) cards and may be slow\.", text)
    mentioned = int(asked.group(1).replace(",", "")) if asked else 0
    check(f"turning on mentions asks first ({mentioned:,} cards, nearly all of {TOTAL:,})", TOTAL * 0.9 < mentioned <= TOTAL, text)
    froze = page.evaluate(FROZE)
    check(f"...without freezing over {FREEZE_LIMIT} ms", froze < FREEZE_LIMIT, f"{froze} ms")
    start = page.evaluate(POSITIONS)
    # Cancel halfway: nothing changes, and it asks again.
    message.locator("button", has_text="Show anyway").click()
    page.wait_for_function(f"+document.querySelector('{pane} .rel-progress')?.getAttribute('aria-valuenow') >= 5", timeout=60000)
    check("the progress bar's fill stands out from its track (3:1)", page.evaluate(BAR_CONTRAST) >= 3, f"{page.evaluate(BAR_CONTRAST):.2f}")
    check("...names and contrast while laying out", not page.evaluate(UNNAMED, pane) and not page.evaluate(CONTRAST, pane), str(page.evaluate(CONTRAST, pane)))
    message.locator("button", has_text="Cancel").click()
    page.wait_for_timeout(300)
    check("Cancel stops it: it asks again, and no card has moved",
          f"This would draw {mentioned:,} cards" in message.inner_text() and page.evaluate(POSITIONS) == start and page.evaluate(f"{view}.job") is None)
    check("...announced, with focus on the message's first button",
          "Stopped laying out" in announced() and page.evaluate("document.activeElement.textContent") == "Filter…",
          f"{announced()} / {page.evaluate('document.activeElement.textContent')}")
    # And the whole way. The layout (while the progress bar shows) and the drawing
    # at the end (the frame in which the canvas comes back) are timed apart: every
    # gap between frames is logged, and the moment the canvas shows is noted.
    page.evaluate(f"""() => {{
      window.__log = [];
      let last = performance.now();
      const loop = () => {{ const now = performance.now(); __log.push([now, now - last]); last = now; if (!window.__after) requestAnimationFrame(loop); }};
      requestAnimationFrame(loop);
      const canvas = document.querySelector('{pane} .rel-canvas');
      new MutationObserver((_, o) => {{ if (!canvas.hidden) {{ window.__shown = performance.now(); o.disconnect(); requestAnimationFrame(() => requestAnimationFrame(() => {{ window.__after = performance.now(); }})); }} }})
        .observe(canvas, {{ attributes: true, attributeFilter: ['hidden'] }});
    }}""")
    seen = []
    started = page.evaluate("performance.now()")
    message.locator("button", has_text="Show anyway").click()
    for _ in range(1200):
        value = page.evaluate(f"document.querySelector('{pane} .rel-progress')?.getAttribute('aria-valuenow')")
        if value is None:
            break
        seen.append(int(value))
        page.wait_for_timeout(500)
    page.wait_for_function(drawn + " && window.__after", timeout=600000)
    timing = page.evaluate("""() => { const before = __log.filter(([t]) => t < __shown);
      // The first frame after the canvas shows spans the last slice and the drawing.
      const after = __log.filter(([t]) => t >= __shown);
      return { slicing: Math.round(Math.max(0, ...before.map(([, g]) => g))), shown: __shown,
        drawing: Math.round(Math.max(0, ...after.map(([, g]) => g))) }; }""")
    slicing = timing["slicing"]
    froze = timing["drawing"]
    print(f"INFO the sliced layout took {(timing['shown'] - started) / 1000:.0f} s")
    check("the progress goes up as it works", len(seen) > 3 and seen == sorted(seen) and seen[-1] > 80, str(seen[:3] + ["…"] + seen[-3:]))
    check(f"the mentions layer laid out in slices, never freezing over {FREEZE_LIMIT} ms", slicing < FREEZE_LIMIT,
          f"longest frame {slicing} ms")
    check(f"...then drawn ({mentioned:,} cards, {page.evaluate(f'{view}.edgeEls.length'):,} lines), never freezing over {FREEZE_LIMIT} ms",
          froze < FREEZE_LIMIT, f"the drawing froze the tab {froze} ms")
    check(f"...{mentioned:,} cards drawn", nodes() == mentioned, str(nodes()))
    pan = page.evaluate(FRAMES, ["pan", 10])
    check(f"panning with the mentions layer on never freezes over {FREEZE_LIMIT} ms", pan["worst"] < FREEZE_LIMIT,
          f"pan median {pan['median']:.0f} ms, worst {pan['worst']:.0f} ms a frame")
    ref = page.evaluate(REFERENCE, start)
    check(f"every card lands where an unsliced run puts it ({mentioned:,} cards)", ref["off"] == 0, f"{ref['off']} of {ref['cards']} elsewhere; unsliced run froze the tab {ref['took']} ms")

    # --- narrowing: a throwaway world of 365 cards, 361 of them related, in many small groups ---
    api = httpx.Client(base_url=BASE, timeout=60)
    small = api.post("/api/worlds", json={"name": "Limit check"}).json()["id"]
    W = f"/api/worlds/{small}"
    try:
        made = [api.post(f"{W}/cards", json={"type": "character" if i < 350 else "place", "title": f"Card {i:03}"}).json()["id"] for i in range(365)]
        for i in range(0, 350, 2):  # 175 pairs of characters
            api.post(f"{W}/cards/{made[i]}/links", json={"target_card_id": made[i + 1], "relation": "ally-of"})
        for i in range(351, 361):  # one group of 11 places; 4 places with no relations
            api.post(f"{W}/cards/{made[350]}/links", json={"target_card_id": made[i], "relation": "located-in"})
        page.goto(f"{BASE}/worlds/{small}")
        page.wait_for_selector(".doc-group")
        page.evaluate("worldbuilder.workspace.open('relations', 'world')")
        page.wait_for_selector(f"{pane} .rel-message:not([hidden])", timeout=60000)
        check("361 cards to draw: it asks", "This would draw 361 cards" in message.inner_text(), message.inner_text())
        message.locator("button", has_text="Group…").click()
        page.wait_for_selector(".menu")
        page.locator(".menu .menu-item", has_text="11 cards:").click()
        page.wait_for_function(drawn, timeout=60000)
        summary = page.locator(f"{pane} .rel-summary").inner_text()
        check("a group narrows it: only that group is drawn, and the summary says so",
              nodes() == 11 and "only a group of 11 is drawn" in summary, f"{nodes()} drawn; {summary}")
        page.locator(f"{pane} .rel-extras button", has_text="groups").click()
        page.wait_for_selector(".menu")
        page.locator(".menu .menu-item", has_text="All groups").click()
        page.wait_for_timeout(300)
        check("All groups: over the limit again, so it asks again", "This would draw 361 cards" in message.inner_text())
        message.locator("button", has_text="Filter…").click()
        page.wait_for_selector(".menu")
        page.locator(".menu .menu-item", has_text="Place").click()  # hide the places
        page.keyboard.press("Escape")
        page.wait_for_function(drawn, timeout=60000)
        check("a filter narrows it: at the limit (350), drawn without asking", nodes() == 350, str(nodes()))
    finally:
        api.delete(W)

    check("no page or console errors", not errors, "; ".join(errors[:5]))
    browser.close()

print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
