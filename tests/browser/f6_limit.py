"""The relations graph's size question, in Edge, on the synthetic world
(tests/synthetic_world.py: 2,012 cards, 500 related by 1,500 links, and dense
mentions). The contract (2026-10-15, replacing "never freeze over about 2 s even
after Show anyway", which only cheaper drawing could meet): never a surprise.

- (b) A fresh view, and any drawing under the threshold (DRAW_ITEMS elements in
  kinds/relations.js: cards and lines), never asks and never freezes the tab over
  about 2.2 s; this includes the largest drawing under it the synthetic world has.
- Over the threshold it asks first, in plain words (it may freeze the tab for
  several seconds; moving around afterwards will be slow), with the size, and
  Filter…, Group…, Show anyway and Cancel.
- (a) Show anyway approves that size only: growing past it asks again, by every
  route (another window's change, a filter widened, the tray, the mentions layer,
  a group, a saved tree opening or changed elsewhere). The routes are tried on
  the plain graph with the view's threshold lowered (the logic doesn't depend on
  the value).
- (c) Back under the threshold, the approval is forgotten.
- Big layouts run in slices, with progress and Cancel, and every card lands
  exactly where an unsliced run (forceLayout) puts it; selecting a card doesn't
  lay the graph out again.
- Measured, not judged: how long an approved drawing of the whole mentions layer
  (2,008 cards, about 140,000 elements) freezes the tab, and panning it.
- "Freeze" is the longest gap between two animation frames while an action runs:
  script, style, layout and paint together, as the user feels it.

Adapted 2026-11-18 (maps-performance, Phase 7) to the graph Phase 1 built: the
layout runs in a worker (slices only where a worker can't start), and past 200
cards only the cards in view are in the page. So "cards drawn" counts the
drawing's cards (`drawnIds`), not buttons in the page, and selecting clicks
cards that are in the page. Every rule checked is the same.

Usage: f6_limit.py <synthetic world id>   (scratch server on port 8765)"""
import json
import re
import statistics
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from probes import CONTRAST, UNNAMED  # noqa: E402

world = sys.argv[1]
# How many cards the world has (2,000 from F6, 2,012 since the story plans' people
# in S5): the tray draws them all. The mentions layer's count is read from its
# question, then checked against what's drawn.
TOTAL = sum(1 for d in httpx.get(f"http://127.0.0.1:8765/api/worlds/{world}/documents", timeout=60).json() if d["kind"] == "card")
BASE = "http://127.0.0.1:8765"
FREEZE_LIMIT = 2200  # ms: "about 2 seconds"
# Cards with any of these tags, with the mentions layer: the largest drawing the
# synthetic world has under the threshold (767 cards, 5,139 lines, 24,461 elements).
NEAR_TAGS = ["Dalthasen", "Libri", "Gareshys"]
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
    # The relations view of the active pane (a saved tree's pane holds one inside).
    view = "((p) => p.drawSize ? p : p.relations)(worldbuilder.workspace.activePane.view)"
    message = page.locator(f"{pane} .rel-message")
    # The drawing's cards, in the page or not (past 200 only those in view are).
    nodes = lambda: page.evaluate(f"{view}.drawnIds.length")  # noqa: E731
    announced = lambda: page.evaluate("document.getElementById('announcer').textContent")  # noqa: E731
    size = lambda: page.evaluate(f"{view}.size")  # noqa: E731
    drawn = f"!document.querySelector('{pane} .rel-canvas').hidden && {view}.drawnIds.length > 0 && document.querySelectorAll('{pane} .rel-node').length > 0 && !{view}.job"
    asking = f"document.querySelector('{pane} .rel-message:not([hidden])')?.textContent.includes('This graph has') || false"

    def asked_since():
        return page.evaluate("window.__asked")

    def watch_asks():
        # Note any question shown from now on (a MutationObserver sees it even if it goes).
        page.evaluate(f"""() => {{ window.__asked = false; window.__askObserver?.disconnect();
          const m = document.querySelector('{pane} .rel-message');
          const look = () => {{ if (!m.hidden && m.textContent.includes('This graph has')) window.__asked = true; }};
          window.__askObserver = new MutationObserver(look);
          window.__askObserver.observe(m, {{ attributes: true, childList: true, subtree: true, characterData: true }}); look(); }}""")

    def asked_size(text):
        found = re.search(r"This graph has ([\d,]+) cards? and ([\d,]+) lines? to draw\.", text)
        return (int(found.group(1).replace(",", "")), int(found.group(2).replace(",", ""))) if found else None

    def listen():
        # Keep every message the announcer says from now on (a later one replaces the text).
        page.evaluate("""() => { window.__said = []; window.__sayObserver?.disconnect();
          const a = document.getElementById('announcer');
          window.__sayObserver = new MutationObserver(() => { if (a.textContent) window.__said.push(a.textContent); });
          window.__sayObserver.observe(a, { childList: true, characterData: true, subtree: true }); }""")

    def said():
        return page.evaluate("window.__said")

    def show_anyway():
        message.locator("button", has_text="Show anyway").click()
        page.wait_for_function(drawn, timeout=600000)

    # ===== (b) A fresh view, and anything under the threshold: never asks, never freezes =====
    # The whole-world graph: 500 related cards and 1,500 lines, under the threshold.
    page.evaluate(WATCH)
    listen()   # the worker can finish before the announcer is read, so every message is kept
    page.evaluate("worldbuilder.workspace.open('relations', 'world')")
    page.wait_for_function(f"{view}?.data", timeout=60000)
    watch_asks()
    page.wait_for_selector(f"{pane} .rel-progress[role=progressbar]", timeout=10000)
    check("a fresh view of 500 cards: laid out (in a worker), with a named progress bar and Cancel",
          page.locator(f"{pane} .rel-progress").get_attribute("aria-label") == "Laying out the graph"
          and message.locator("button", has_text="Cancel").count() == 1)
    check("...announced", any("Laying out 500 cards" in m for m in said()), said())
    page.wait_for_function(drawn, timeout=120000)
    limit = page.evaluate(f"{view}.drawLimit")
    froze = page.evaluate(FROZE)
    plain = size()
    check(f"...never asks ({plain['items']:,} elements, under the threshold of {limit:,}) and never freezes over {FREEZE_LIMIT} ms",
          not asked_since() and plain["items"] <= limit and froze < FREEZE_LIMIT, f"asked {asked_since()}, longest frame {froze} ms")
    ref = page.evaluate(REFERENCE, {})
    check("every card lands where an unsliced run puts it (500 cards)", ref["off"] == 0, f"{ref['off']} of {ref['cards']} elsewhere; unsliced run {ref['took']} ms")

    # Selecting a card doesn't lay the graph out again.
    before = page.evaluate(POSITIONS)
    ids = sorted(page.evaluate(f"[...{view}.nodeEls.keys()]"))   # cards in the page: past 200, only those in view
    step = max(1, len(ids) // 7)
    times = []
    for i in range(min(7, len(ids))):
        times.append(page.evaluate(f"""async () => {{ const t = performance.now();
          document.querySelector(`{pane} .rel-node[data-id="{ids[i * step]}"]`).click();
          await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t; }}"""))
    after = page.evaluate(POSITIONS)
    check("selecting cards moves no card", before == after, f"{sum(before[k] != after.get(k) for k in before)} moved")
    check("selecting a card takes well under a second at 500 cards", max(times) < 1000,
          f"median {statistics.median(times):.0f} ms, worst {max(times):.0f} ms")
    page.evaluate(f"{view}.centreOn('')")
    pan = page.evaluate(FRAMES, ["pan", 30])
    zoom = page.evaluate(FRAMES, ["zoom", 16])
    print(f"INFO 500 cards: pan median {pan['median']:.0f} ms, worst {pan['worst']:.0f}; zoom median {zoom['median']:.0f} ms, worst {zoom['worst']:.0f}")

    # The tray: every card, under the threshold.
    page.evaluate(WATCH)
    watch_asks()
    page.evaluate(f"{view}.toggleIsolated()")
    page.wait_for_function(drawn, timeout=60000)
    froze = page.evaluate(FROZE)
    check(f"the tray ({TOTAL:,} cards, {size()['items']:,} elements): drawn without asking, never freezing over {FREEZE_LIMIT} ms",
          not asked_since() and nodes() == TOTAL and froze < FREEZE_LIMIT, f"asked {asked_since()}, longest frame {froze} ms, {nodes()} cards")
    check("the tray didn't move the graph's cards", page.evaluate(POSITIONS) == before)
    page.evaluate(f"{view}.toggleIsolated()")
    page.wait_for_function(drawn, timeout=60000)

    # The largest drawing under the threshold the synthetic world has: the mentions
    # layer among cards with three tags (767 cards, 5,139 lines, 24,461 elements).
    page.evaluate(f"{view}.applyFilter('tags', {json.dumps(NEAR_TAGS)}, '')")
    page.wait_for_function(drawn, timeout=120000)
    page.evaluate(WATCH)
    watch_asks()
    page.evaluate(f"{view}.toggleMentions()")
    page.wait_for_function(f"{view}.state.mentions && {view}.data && ({drawn})", timeout=600000)
    page.wait_for_timeout(300)
    froze = page.evaluate(FROZE)
    near = size()
    check(f"just under the threshold ({near['cards']:,} cards, {near['lines']:,} lines, {near['items']:,} of {limit:,} elements): "
          f"no question, and no freeze over {FREEZE_LIMIT} ms",
          not asked_since() and limit * 0.9 <= near["items"] <= limit and froze < FREEZE_LIMIT, f"asked {asked_since()}, longest frame {froze} ms")
    print(f"INFO the drawing just under the threshold froze the tab {froze} ms at most")

    # ===== The question: the whole mentions layer, over the threshold =====
    page.evaluate(WATCH)
    listen()
    page.evaluate(f"{view}.applyFilter('tags', [], '')")
    page.wait_for_function(asking, timeout=60000)
    page.wait_for_timeout(200)
    text = message.locator("p").first.inner_text()
    whole = asked_size(text)
    check(f"over the threshold, it asks first, showing the size ({whole and f'{whole[0]:,} cards, {whole[1]:,} lines'})",
          whole is not None and TOTAL * 0.9 < whole[0] <= TOTAL and whole[1] > 10000, text)
    check("...in plain words: it may freeze the tab for several seconds, and moving around afterwards will be slow",
          "may freeze this tab for several seconds" in text and "moving around the graph afterwards will be slow" in text, text)
    check("...with no number that depends on this machine (no seconds or milliseconds)",
          not re.search(r"\d[\d.,]*\s*(ms|s|sec|secs|seconds|milliseconds)\b", text), text)
    check("...offering Filter…, Group…, Show anyway and Cancel",
          [b.strip() for b in message.locator("button").all_inner_texts()] == ["Filter…", "Group…", "Show anyway", "Cancel"], message.locator("button").all_inner_texts())
    check("...said to a screen reader", any("This graph has" in m and "may freeze this tab" in m for m in said()), str(said()))
    check("...names and contrast", not page.evaluate(UNNAMED, pane) and not page.evaluate(CONTRAST, pane), str(page.evaluate(CONTRAST, pane)))
    froze = page.evaluate(FROZE)
    check(f"...asking froze nothing over {FREEZE_LIMIT} ms", froze < FREEZE_LIMIT, f"{froze} ms")
    message.locator("button", has_text="Filter…").click()
    page.wait_for_selector(".menu")
    check("Filter… opens the filter menu", page.locator(".menu").get_attribute("aria-label") == "Filter relations")
    page.keyboard.press("Escape")
    message.locator("button", has_text="Group…").click()
    page.wait_for_selector(".menu")
    check("Group… opens the groups menu", page.locator(".menu").get_attribute("aria-label") == "Groups")
    page.keyboard.press("Escape")
    # Cancel: back to the graph as it was (the three tags), drawn without asking.
    listen()
    message.locator("button", has_text="Cancel").click()
    page.wait_for_function(drawn, timeout=600000)
    page.wait_for_timeout(200)
    check("Cancel: not drawn; back to the graph as it was, said so",
          page.evaluate(f"{view}.state.tags") == NEAR_TAGS and nodes() == near["cards"] and not page.evaluate(asking)
          and any("Back to the graph as it was" in m for m in said()), f"{page.evaluate(f'{view}.state.tags')} {nodes()} {said()}")

    # Show anyway, then Cancel while it's laid out: nothing changes, and it asks again.
    page.evaluate(f"{view}.applyFilter('tags', [], '')")
    page.wait_for_function(asking, timeout=60000)
    start = page.evaluate(POSITIONS)
    message.locator("button", has_text="Show anyway").click()
    page.wait_for_function(f"+document.querySelector('{pane} .rel-progress')?.getAttribute('aria-valuenow') >= 5", timeout=60000)
    check("the progress bar's fill stands out from its track (3:1)", page.evaluate(BAR_CONTRAST) >= 3, f"{page.evaluate(BAR_CONTRAST):.2f}")
    check("...names and contrast while laying out", not page.evaluate(UNNAMED, pane) and not page.evaluate(CONTRAST, pane), str(page.evaluate(CONTRAST, pane)))
    message.locator("button", has_text="Cancel").click()
    page.wait_for_timeout(300)
    check("Cancel while laying out: it stops and asks again, and no card has moved",
          page.evaluate(asking) and page.evaluate(POSITIONS) == start and page.evaluate(f"{view}.job") is None)
    check("...announced, with focus on the message's first button",
          "Stopped laying out" in announced() and page.evaluate("document.activeElement.textContent") == "Filter…",
          f"{announced()} / {page.evaluate('document.activeElement.textContent')}")

    # Show anyway, the whole way. The layout (while the progress bar shows) and the
    # drawing at the end (the frame in which the canvas comes back) are timed apart.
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
    print(f"INFO the layout took {(timing['shown'] - started) / 1000:.0f} s")
    check("the progress goes up as it works", len(seen) > 3 and seen == sorted(seen) and seen[-1] > 80, str(seen[:3] + ["…"] + seen[-3:]))
    check(f"the mentions layer laid out (in a worker), never freezing over {FREEZE_LIMIT} ms", timing["slicing"] < FREEZE_LIMIT,
          f"longest frame {timing['slicing']} ms")
    check(f"...{whole[0]:,} cards drawn", nodes() == whole[0], str(nodes()))
    # Measurement only (not judged): an approved drawing of this size freezes the
    # tab, as its question says. Recorded so the number stays visible.
    big = size()
    pan = page.evaluate(FRAMES, ["pan", 10])
    print(f"INFO MEASURED, not judged: the approved drawing ({big['cards']:,} cards, {big['lines']:,} lines, {big['items']:,} elements) "
          f"froze the tab {timing['drawing']} ms; panning it, median {pan['median']:.0f} ms, worst {pan['worst']:.0f} ms a frame")
    ref = page.evaluate(REFERENCE, start)
    check(f"every card lands where an unsliced run puts it ({whole[0]:,} cards)", ref["off"] == 0, f"{ref['off']} of {ref['cards']} elsewhere; unsliced run froze the tab {ref['took']} ms")

    # ===== (a) Growing past an approved size asks again, by every route =====
    # Another window's change: a relation added between two cards on screen.
    api = httpx.Client(base_url=BASE, timeout=60)
    W = f"/api/worlds/{world}"
    pair = page.evaluate(f"[...{view}.nodeEls.keys()].slice(0, 2)")
    api.post(f"{W}/cards/{pair[0]}/links", json={"target_card_id": pair[1], "relation": "rival-of"}).raise_for_status()
    try:
        watch_asks()
        page.evaluate(f"{view}.load()")
        page.wait_for_function(asking, timeout=60000)
        grown = asked_size(message.locator("p").first.inner_text())
        check(f"route: another window's change grows it past the approved size: asks again, showing the new size ({grown})",
              grown is not None and (grown[0], grown[1]) > (whole[0], whole[1]), str(grown))
        listen()
        message.locator("button", has_text="Cancel").click()
        page.wait_for_selector(f"{pane} .rel-outline:not([hidden])", timeout=60000)
        page.wait_for_timeout(200)
        check("...Cancel, with nothing else to go back to: the Outline instead, said so",
              page.evaluate(f"{view}.state.mode") == "outline" and any("Showing the Outline instead" in m for m in said()), str(said()))
    finally:
        api.request("DELETE", f"{W}/cards/{pair[0]}/links", json={"target_card_id": pair[1], "relation": "rival-of"})
    page.evaluate(f"{view}.state.mode = 'graph'; {view}.toggleMentions()")  # mentions off: the plain graph
    page.wait_for_function(f"!{view}.state.mentions && ({drawn})", timeout=120000)

    # The other routes on the plain graph, with the view's threshold lowered for
    # the check (the logic doesn't depend on the value): 3,000 elements.
    def lowered(value):
        page.evaluate(f"{view}.drawLimit = {value}; {view}.approved = 0; {view}.render()")

    types = page.evaluate("(worldbuilder.store.world?.card_types || []).map((t) => t.id)")
    lowered(3000)
    page.wait_for_function(asking, timeout=60000)
    sizes = {}
    for hidden in [[t] for t in types] + [[a, b] for a in types for b in types if a < b]:
        page.evaluate(f"{view}.state.hiddenTypes = {json.dumps(hidden)}; {view}.render()")
        sizes[tuple(hidden)] = size()["items"]
    middle = next(h for h, n in sorted(sizes.items(), key=lambda kv: -kv[1]) if 3000 < n < plain["items"])
    small = next(h for h, n in sorted(sizes.items(), key=lambda kv: -kv[1]) if 0 < n <= 3000)
    # Filter widened.
    page.evaluate(f"{view}.applyFilter('hiddenTypes', {json.dumps(list(middle))}, '')")
    page.wait_for_function(asking, timeout=60000)
    show_anyway()
    approved = page.evaluate(f"{view}.approved")
    page.evaluate(f"{view}.applyFilter('hiddenTypes', [], '')")
    page.wait_for_function(asking, timeout=60000)
    check(f"route: a filter widened past the approved size ({approved:,} → {size()['items']:,} elements): asks again, showing 500 cards",
          asked_size(message.locator("p").first.inner_text()) == (500, 1500), message.locator("p").first.inner_text())
    show_anyway()
    # The tray turned on.
    page.evaluate(f"{view}.toggleIsolated()")
    page.wait_for_timeout(300)
    check("route: the tray turned on: asks again", page.evaluate(asking) and asked_size(message.locator("p").first.inner_text())[0] == TOTAL,
          message.locator("p").first.inner_text())
    listen()
    message.locator("button", has_text="Cancel").click()
    page.wait_for_function(drawn, timeout=60000)
    page.wait_for_timeout(200)
    check("...Cancel: back to the graph as it was (no tray), without asking",
          not page.evaluate(f"{view}.state.showIsolated") and nodes() == 500 and not page.evaluate(asking)
          and any("Back to the graph as it was" in m for m in said()), str(said()))
    # The mentions layer turned on.
    page.evaluate(f"{view}.toggleMentions()")
    page.wait_for_function(asking, timeout=60000)
    check("route: the mentions layer turned on: asks again", asked_size(message.locator("p").first.inner_text())[1] > 1500,
          message.locator("p").first.inner_text())
    message.locator("button", has_text="Cancel").click()
    page.wait_for_function(f"!{view}.state.mentions && ({drawn})", timeout=120000)
    check("...Cancel: back to the graph as it was (no mentions)", nodes() == 500)
    # ===== (c) Shrinking back under the threshold forgets the approval =====
    lowered(3000)
    page.wait_for_function(asking, timeout=60000)
    show_anyway()
    page.evaluate(f"{view}.applyFilter('hiddenTypes', {json.dumps(list(small))}, '')")
    page.wait_for_function(drawn, timeout=60000)
    check(f"(c) shrunk under the threshold ({size()['items']:,} elements): drawn, and the approval forgotten",
          page.evaluate(f"{view}.approved") == 0 and not page.evaluate(asking))
    page.evaluate(f"{view}.applyFilter('hiddenTypes', [], '')")
    page.wait_for_timeout(300)
    check("...grown back to the size approved before: asks again", page.evaluate(asking), message.locator("p").first.inner_text())
    lowered(limit)
    page.wait_for_function(drawn, timeout=120000)

    # ===== (a) Saved trees =====
    trees = []
    try:
        for title, data in (("Limit tree, mentions", {"mode": "graph", "mentions": True}), ("Limit tree, plain", {"mode": "graph"})):
            doc = api.post(f"{W}/documents", json={"kind": "tree", "title": title}).json()
            api.patch(f"{W}/documents/{doc['id']}", json={"data": data})
            trees.append(doc["id"])
        page.evaluate(f"worldbuilder.workspace.open('tree', '{trees[0]}', {{focus: true}})")
        page.wait_for_function(f"{view}?.data", timeout=60000)
        page.wait_for_function(asking, timeout=60000)
        check("route: a saved tree opening over the threshold asks first", asked_size(message.locator("p").first.inner_text())[1] > 10000,
              message.locator("p").first.inner_text())
        page.evaluate(f"worldbuilder.workspace.open('tree', '{trees[1]}', {{focus: true}})")
        page.wait_for_function(f"{view}?.data && ({drawn})", timeout=120000)
        lowered(3000)
        page.wait_for_function(asking, timeout=60000)
        show_anyway()
        # The tree saves its own settings just after drawing, and its own change wins
        # over one arriving meanwhile (kinds/tree.js): let that save land first.
        page.wait_for_timeout(1500)
        page.wait_for_function("!worldbuilder.store.hasUnsaved", timeout=30000)
        # Its settings changed in another window: the tray on.
        page.evaluate(f"""async () => {{
          const r = await fetch('{W}/documents/{trees[1]}', {{ method: 'PATCH', headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify({{ data: {{ show_isolated: true }} }}) }});
          worldbuilder.store.setDocument(await r.json(), 'another window');
        }}""")
        page.wait_for_timeout(500)
        check("route: a saved tree's settings changed elsewhere (the tray on): asks again, showing the new size",
              page.evaluate(asking) and asked_size(message.locator("p").first.inner_text())[0] == TOTAL, message.locator("p").first.inner_text())
    finally:
        for tree in trees:
            api.delete(f"{W}/documents/{tree}")

    # ===== Narrowing, in a throwaway world of 365 cards, 361 related in many small groups =====
    # The threshold is set (on the view) to the size of the 350-card drawing, so
    # 361 cards are over it: the group and filter behave as before.
    small_world = api.post("/api/worlds", json={"name": "Limit check"}).json()["id"]
    S = f"/api/worlds/{small_world}"
    try:
        made = [api.post(f"{S}/cards", json={"type": "character" if i < 350 else "place", "title": f"Card {i:03}"}).json()["id"] for i in range(365)]
        for i in range(0, 350, 2):  # 175 pairs of characters
            api.post(f"{S}/cards/{made[i]}/links", json={"target_card_id": made[i + 1], "relation": "ally-of"})
        for i in range(351, 361):  # one group of 11 places; 4 places with no relations
            api.post(f"{S}/cards/{made[350]}/links", json={"target_card_id": made[i], "relation": "located-in"})
        page.goto(f"{BASE}/worlds/{small_world}")
        page.wait_for_selector(".doc-group")
        page.evaluate("worldbuilder.workspace.open('relations', 'world')")
        page.wait_for_function(drawn, timeout=120000)
        at_350 = page.evaluate(f"""() => {{ const v = {view}; const keep = v.state.hiddenTypes;
          v.state.hiddenTypes = ['place']; v.drawLimit = 0; v.render(); const n = v.size.items; v.state.hiddenTypes = keep; return n; }}""")
        page.evaluate(f"{view}.drawLimit = {at_350}; {view}.approved = 0; {view}.render()")
        page.wait_for_function(asking, timeout=60000)
        check("361 cards over the threshold: it asks", asked_size(message.locator("p").first.inner_text())[0] == 361, message.locator("p").first.inner_text())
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
        check("All groups: over the threshold again, so it asks again", asked_size(message.locator("p").first.inner_text()) is not None)
        message.locator("button", has_text="Filter…").click()
        page.wait_for_selector(".menu")
        page.locator(".menu .menu-item", has_text="Place").click()  # hide the places
        page.keyboard.press("Escape")
        page.wait_for_function(drawn, timeout=60000)
        check("a filter narrows it: at the threshold (350 cards), drawn without asking", nodes() == 350, str(nodes()))
        # Route: a group changed (the threshold lowered to 1 element, so every group
        # asks): a pair approved, then the group of 11 asks again; the pair again
        # is within the approval.
        page.evaluate(f"{view}.applyFilter('hiddenTypes', [], '')")
        groups = page.evaluate(f"{view}.stats.groups.map((g) => [g.key, g.ids.length]).sort((a, b) => a[1] - b[1])")
        smaller, bigger = groups[0], groups[-1]
        page.evaluate(f"{view}.drawLimit = 1; {view}.approved = 0; {view}.render()")
        page.wait_for_function(asking, timeout=60000)
        page.evaluate(f"{view}.showGroup('{smaller[0]}')")
        page.wait_for_function(asking, timeout=60000)
        show_anyway()
        check(f"a group over the threshold, approved: only it is drawn ({smaller[1]} cards)", nodes() == smaller[1], str(nodes()))
        page.evaluate(f"{view}.showGroup('{bigger[0]}')")
        page.wait_for_timeout(300)
        check(f"route: a bigger group chosen ({bigger[1]} cards): asks again, showing its size",
              page.evaluate(asking) and asked_size(message.locator("p").first.inner_text())[0] == bigger[1], message.locator("p").first.inner_text())
        page.evaluate(f"{view}.showGroup('{smaller[0]}')")
        page.wait_for_function(drawn, timeout=60000)
        check("...the smaller group again: within the approval, drawn without asking", nodes() == smaller[1] and not page.evaluate(asking), str(nodes()))
    finally:
        api.delete(S)

    check("no page or console errors", not errors, "; ".join(errors[:5]))
    browser.close()

print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
