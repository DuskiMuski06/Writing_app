"""F6 speed: the relations graph on the synthetic world (tests/synthetic_world.py:
2,000 cards, 500 of them related by 1,500 links). Works on the code before and
after F6, so the two can be compared. Scratch server on port 8765.

Usage: f6_speed.py <synthetic world id> [label] [--layers]
--layers also times the F6 options: isolated cards, groups, the mentions layer."""
import statistics
import sys

from playwright.sync_api import sync_playwright

world = sys.argv[1]
label = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else ""
layers = "--layers" in sys.argv
BASE = "http://127.0.0.1:8765"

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
  return { median: times[times.length >> 1], p90: times[Math.floor(times.length * 0.9)], worst: times.at(-1) };
}"""


# Over the graph's size limit (F6 tuning) it asks first: go ahead, and wait for the
# drawing. The code before the limit draws straight away.
ANYWAY = """() => { const b = [...document.querySelectorAll('.pane.is-active .rel-message:not([hidden]) button')].find((x) => x.textContent === 'Show anyway');
  if (b) b.click(); return Boolean(b); }"""
DRAWN = "!document.querySelector('.pane.is-active .rel-canvas').hidden && document.querySelectorAll('.pane.is-active .rel-node').length > 0"


def opened(page, before=0):
    page.evaluate("window.__t0 = performance.now()")
    page.evaluate("worldbuilder.workspace.open('relations', 'world')")
    page.wait_for_function(f"document.querySelectorAll('.pane.is-active .rel-node').length > {before} || document.querySelector('.pane.is-active .rel-message:not([hidden])')", timeout=120000)
    if page.evaluate(ANYWAY):
        page.wait_for_function(DRAWN, timeout=120000)
    page.wait_for_timeout(50)
    return page.evaluate("performance.now() - window.__t0"), page.evaluate("document.querySelectorAll('.pane.is-active .rel-node').length")


def timed(page, script):
    return page.evaluate(f"""async () => {{ const t = performance.now(); {script};
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t; }}""")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    page.on("dialog", lambda d: d.accept())
    page.goto(f"{BASE}/worlds/{world}")
    page.wait_for_selector(".doc-group")
    print(f"--- {label}")
    took, nodes = opened(page)
    print(f"open the whole-world graph: {took:.0f} ms to a drawn layout ({nodes} cards)")
    page.evaluate("document.querySelector('.pane.is-active .rel-canvas').focus()")
    pan = page.evaluate(FRAMES, ["pan", 40])
    zoom = page.evaluate(FRAMES, ["zoom", 20])
    print(f"pan: median {pan['median']:.1f} ms, p90 {pan['p90']:.1f}, worst {pan['worst']:.1f} per frame")
    print(f"zoom: median {zoom['median']:.1f} ms, p90 {zoom['p90']:.1f}, worst {zoom['worst']:.1f} per frame")
    select = timed(page, "document.querySelector('.pane.is-active .rel-node').click()")
    print(f"select a card: {select:.0f} ms")
    if layers:
        for name, script in (
            ("isolated cards tray on", "worldbuilder.workspace.activePane.view.toggleIsolated()"),
            ("isolated cards tray off", "worldbuilder.workspace.activePane.view.toggleIsolated()"),
            ("mentions layer on", "await worldbuilder.workspace.activePane.view.toggleMentions()"),
            ("mentions layer off", "await worldbuilder.workspace.activePane.view.toggleMentions()"),
        ):
            took = timed(page, script)
            if page.evaluate(ANYWAY):  # asked first: time going ahead, to the drawing
                page.evaluate("window.__t1 = performance.now()")
                page.wait_for_function(DRAWN, timeout=600000)
                took += page.evaluate("performance.now() - window.__t1")
            print(f"{name}: {took:.0f} ms ({page.evaluate('document.querySelectorAll(`.pane.is-active .rel-node`).length')} cards drawn)")
            if name == "mentions layer on":
                pan = page.evaluate(FRAMES, ["pan", 40])
                print(f"  pan with mentions: median {pan['median']:.1f} ms, p90 {pan['p90']:.1f}, worst {pan['worst']:.1f}")
    browser.close()
