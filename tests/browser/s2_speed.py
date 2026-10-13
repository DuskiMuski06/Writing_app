"""S2 speed: the planner on the synthetic world's 1,000-scene plan (100 chapters
of 10, tests/synthetic_world.py). Scratch server on port 8765; never the real data.
The plan is put back as it was at the end.

Usage: s2_speed.py <synthetic world id>"""
import statistics
import sys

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

# Per step: do something, then wait two frames (the time until it's on screen).
STEPS = """async ([selector, kind, count, step]) => {
  const el = document.querySelector(selector);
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

# Frame intervals while the pointer drags (recorded in the page).
RECORD = """() => { window.__frames = []; let last = performance.now();
  const tick = (now) => { window.__frames.push(now - last); last = now; if (window.__recording) requestAnimationFrame(tick); };
  window.__recording = true; requestAnimationFrame(tick); }"""
STOP = """() => { window.__recording = false; const f = window.__frames.slice(1).sort((a, b) => a - b);
  return { frames: f.length, median: f[f.length >> 1], p90: f[Math.floor(f.length * 0.9)], worst: f.at(-1) }; }"""


def show(label, r):
    print(f"{label:<44} median {r['median']:6.1f}  p90 {r['p90']:6.1f}  worst {r['worst']:6.1f} ms")


def timed(page, script):
    return page.evaluate(f"""async () => {{ const t = performance.now(); {script};
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t; }}""")


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        api.patch(URL, json={"data": {"view": "board", "hidden_statuses": []}})
        page.evaluate("""() => { window.__long = 0; new PerformanceObserver((list) => {
          for (const e of list.getEntries()) window.__long = Math.max(window.__long, e.duration); }).observe({ type: 'longtask', buffered: false }); }""")
        page.evaluate("window.__t0 = performance.now()")
        page.evaluate(f"worldbuilder.workspace.open('plan', '{plan['id']}', {{focus: true}})")
        page.wait_for_function("document.querySelectorAll('.pane.is-active .pl-card').length >= 1000", timeout=60000)
        page.wait_for_timeout(50)
        opened = page.evaluate("performance.now() - window.__t0")
        print(f"plan: {plan['title']}, {sum(len(c['scenes']) for c in before['chapters'])} scenes in {len(before['chapters'])} chapters")
        print(f"open the board: {opened:.0f} ms to 1,000 cards drawn; longest task {page.evaluate('window.__long'):.0f} ms")
        print(f"elements in the pane: {page.evaluate('document.querySelector(`.pane.is-active`).getElementsByTagName(`*`).length')}")

        show("board: scroll sideways, 240 px a step", page.evaluate(STEPS, [".pane.is-active .pl-board", "x", 60, 240]))
        page.evaluate("document.querySelector('.pane.is-active .pl-board').scrollLeft = 0")
        show("board: scroll a column, 60 px a step", page.evaluate(STEPS, [".pane.is-active .pl-col-list", "y", 40, 60]))

        # A drag across three columns, the pointer moving every 16 ms.
        cards = page.locator(".pane.is-active .pl-card")
        src = cards.nth(1).bounding_box()
        dst = page.locator(".pane.is-active .pl-col").nth(3).bounding_box()
        page.mouse.move(src["x"] + 40, src["y"] + 20)
        page.mouse.down()
        page.evaluate(RECORD)
        for step in range(1, 81):
            page.mouse.move(src["x"] + 40 + (dst["x"] + 60 - src["x"]) * step / 80, src["y"] + 20 + 150 * step / 80)
            page.wait_for_timeout(16)
        show("drag a scene across three chapters (frames)", page.evaluate(STOP))
        page.evaluate("window.__t1 = performance.now()")
        page.mouse.up()
        page.wait_for_timeout(30)
        dropped = page.evaluate("performance.now() - window.__t1")
        page.wait_for_function("worldbuilder.workspace.activePane.view.waiting === 0", timeout=10000)
        saved = page.evaluate("performance.now() - window.__t1")
        print(f"drop: on screen within {dropped:.0f} ms (the next frame); saved and settled after {saved:.0f} ms")

        # Alt+Down on a focused card: moved on screen, before the server answers.
        moves = []
        for _ in range(10):
            page.locator(".pane.is-active .pl-card").nth(5).focus()
            moves.append(timed(page, "document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown', altKey: true, bubbles: true}))"))
            page.wait_for_function("worldbuilder.workspace.activePane.view.waiting === 0", timeout=10000)
        moves.sort()
        print(f"Alt+Down to on screen: median {statistics.median(moves):.1f} ms, worst {moves[-1]:.1f} ms")

        # News from elsewhere (another window): one scene's title changed, redrawn.
        redraws = []
        for n in range(10):
            redraws.append(timed(page, f"""const v = worldbuilder.workspace.activePane.view;
              const doc = structuredClone(v.doc); doc.data.chapters[50].scenes[3].title = 'Remote {n}';
              worldbuilder.store.setDocument(doc, 'broadcast')"""))
        redraws.sort()
        print(f"a change from another window, redrawn: median {statistics.median(redraws):.1f} ms, worst {redraws[-1]:.1f} ms")
        selects = []
        for n in range(10):
            selects.append(timed(page, f"document.querySelectorAll('.pane.is-active .pl-card')[{n * 3}].click()"))
        selects.sort()
        print(f"select a scene (details panel): median {statistics.median(selects):.1f} ms, worst {selects[-1]:.1f} ms")

        outline = timed(page, "[...document.querySelectorAll('.pane.is-active .rel-mode')].find((b) => b.textContent === 'Outline').click()")
        print(f"switch to the outline (1,000 rows): {outline:.0f} ms")
        show("outline: scroll, 300 px a step", page.evaluate(STEPS, [".pane.is-active .pl-outline", "y", 60, 300]))
        story = timed(page, "[...document.querySelectorAll('.pane.is-active .rel-mode')].find((b) => b.textContent === 'Story time').click()")
        print(f"switch to story time: {story:.0f} ms")
        back = timed(page, "[...document.querySelectorAll('.pane.is-active .rel-mode')].find((b) => b.textContent === 'Board').click()")
        print(f"back to the board: {back:.0f} ms")
        page.wait_for_function("worldbuilder.workspace.activePane.view.waiting === 0", timeout=10000)
        browser.close()
finally:
    # Put the plan back as it was: move only the scenes that aren't in their place
    # (the drag and the Alt+Down presses above), and reset the settings.
    layout = [[sc["id"] for sc in ch["scenes"]] for ch in api.get(URL).json()["data"]["chapters"]]
    for c, chapter in enumerate(before["chapters"]):
        for s_, scene in enumerate(chapter["scenes"]):
            if layout[c][s_:s_ + 1] == [scene["id"]]:
                continue
            api.post(f"{URL}/scenes/{scene['id']}/move", json={"chapter_id": chapter["id"], "index": s_})
            for ids in layout:
                if scene["id"] in ids:
                    ids.remove(scene["id"])
            layout[c].insert(s_, scene["id"])
    api.patch(URL, json={"data": {"view": before.get("view", "board"), "order": before.get("order", "telling"), "hidden_statuses": []}})
    after = api.get(URL).json()["data"]
    same = [[x["id"] for x in ch["scenes"]] for ch in after["chapters"]] == [[x["id"] for x in ch["scenes"]] for ch in before["chapters"]]
    print("plan restored" if same else "plan NOT restored")
