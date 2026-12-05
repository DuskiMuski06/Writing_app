"""§24 speed: the family layout against the tree layout at about the same size.

    p24_speed.py <world id> <founder id> [--hierarchy <top id>] [--port N]

Run on a copy of the synthetic world with the family added
(`python -m tests.synthetic_world <dir> --family <world id>`, which prints the
founder): 500 cards descended from one couple. The family is centred on the
founder with 6 generations down; the tree is centred on the most connected card
of the world's other 500 related cards, 3 steps out, which reaches about as many.
For each: the layout and drawing (to two frames after), a recentre, pan and zoom
frames; and the family layout alone. With --hierarchy (the order
`--hierarchy <world id>` adds, which prints its top card): the hierarchy centred
on the top card, all 500 below, measured the same way, plus folding everything
and unfolding it again. Headless Edge, scratch server (port 8765)."""
import sys

from playwright.sync_api import sync_playwright

args = sys.argv[1:]
PORT = 8765
if "--port" in args:
    i = args.index("--port")
    PORT = int(args[i + 1])
    del args[i:i + 2]
TOP = None
if "--hierarchy" in args:
    i = args.index("--hierarchy")
    TOP = args[i + 1]
    del args[i:i + 2]
world, founder = args[0], args[1]
BASE = f"http://127.0.0.1:{PORT}"
VIEW = "worldbuilder.workspace.activePane.view"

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
ANYWAY = """() => { const b = [...document.querySelectorAll('.pane.is-active .rel-message:not([hidden]) button')].find((x) => x.textContent === 'Show anyway');
  if (b) b.click(); return Boolean(b); }"""
DRAWN = "!document.querySelector('.pane.is-active .rel-canvas').hidden && document.querySelectorAll('.pane.is-active .rel-node').length > 0"


def timed(page, script):
    """Run a change and time it to two frames after (layout, drawing, the paint)."""
    took = page.evaluate(f"""async () => {{ const t = performance.now(); {script};
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t; }}""")
    if page.evaluate(ANYWAY):  # over the size limit: it asked first; time the drawing after "Show anyway"
        took = page.evaluate("""async () => { const t = performance.now();
          await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return performance.now() - t; }""")
    page.wait_for_function(DRAWN, timeout=60000)
    return took


def runs(page, script, n=3):
    return sorted(timed(page, script) for _ in range(n))


def show(name, times, extra=""):
    print(f"{name}: median {times[len(times) // 2]:.0f} ms (runs {', '.join(f'{t:.0f}' for t in times)}){extra}")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
    page.on("dialog", lambda d: d.accept())
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{BASE}/worlds/{world}")
    page.wait_for_selector(".doc-group", timeout=60000)
    page.evaluate("localStorage.clear()")
    page.evaluate(f"worldbuilder.workspace.open('relations', '{founder}')")
    page.wait_for_function(DRAWN, timeout=60000)
    page.wait_for_timeout(500)
    # The tree's centre: the most connected card outside the family.
    hub = page.evaluate(f"""(() => {{ const v = {VIEW}; const n = new Map();
      for (const e of v.data.edges) if (e.type !== 'parent-of' && e.type !== 'partner-of') for (const id of [e.source, e.target]) n.set(id, (n.get(id) || 0) + 1);
      return [...n].sort((a, b) => b[1] - a[1])[0][0]; }})()""")

    def family(script):
        return f"{{ const v = {VIEW}; v.state.mode = 'family'; v.state.familyUp = 6; v.state.familyDown = 6; {script}; v.layoutKey = 'x'; v.positionsKey = null; v.render(); }}"

    # The tree at about the same size.
    tree = runs(page, f"{{ const v = {VIEW}; v.state.mode = 'tree'; v.state.focus = '{hub}'; v.state.depth = 3; v.layoutKey = 'x'; v.render(); }}")
    tree_cards = page.evaluate(f"{VIEW}.layout.size")
    show("tree: layout and drawing", tree, f" ({tree_cards} cards, 3 steps)")
    page.evaluate(f"{VIEW}.fit()")
    page.wait_for_timeout(300)
    tree_pan = page.evaluate(FRAMES, ["pan", 40])
    tree_zoom = page.evaluate(FRAMES, ["zoom", 20])

    # The family: dates first (they come with the relations), then the timings.
    page.evaluate(f"{VIEW}.state.focus = '{founder}'")
    page.evaluate(f"(async () => {{ const v = {VIEW}; v.state.mode = 'family'; await v.load(); }})()")
    page.wait_for_function(f"{VIEW}.data.dates !== undefined", timeout=60000)
    fam = runs(page, family(""))
    fam_cards = page.evaluate(f"{VIEW}.layout.size")
    lines = page.evaluate(f"{VIEW}.edgeItems.length")
    show("family: layout and drawing", fam, f" ({fam_cards} cards, {lines} lines, 6 generations down)")
    alone = page.evaluate(f"""(() => {{ const v = {VIEW}; const edges = v.visibleEdges(); const t = []; for (let i = 0; i < 7; i++) {{
      const s = performance.now(); v.familyOf('{founder}', edges); t.push(performance.now() - s); }} t.sort((a, b) => a - b); return t; }})()""")
    print(f"family layout alone: median {alone[3]:.1f} ms (best {alone[0]:.1f}, worst {alone[-1]:.1f})")
    page.evaluate(f"{VIEW}.fit()")
    page.wait_for_timeout(300)
    fam_pan = page.evaluate(FRAMES, ["pan", 40])
    fam_zoom = page.evaluate(FRAMES, ["zoom", 20])
    for name, t in (("tree pan", tree_pan), ("tree zoom", tree_zoom), ("family pan", fam_pan), ("family zoom", fam_zoom)):
        print(f"{name}: median {t['median']:.1f} ms, p90 {t['p90']:.1f}, worst {t['worst']:.1f} per frame")
    # Recentring: on a card two generations down, then back.
    kid = page.evaluate(f"(() => {{ const v = {VIEW}; return v.family.generations.get(2)[0]; }})()")
    recentre = runs(page, f"{VIEW}.centreOn('{kid}')", 1) + runs(page, f"{VIEW}.centreOn('{founder}')", 1)
    show("family: recentre (to a grandchild and back)", sorted(recentre))
    if TOP:
        page.evaluate(f"{VIEW}.state.focus = '{TOP}'")
        org = runs(page, f"{{ const v = {VIEW}; v.state.mode = 'hierarchy'; v.state.hierarchyCollapsed = []; v.layoutKey = 'x'; v.render(); }}")
        show("hierarchy: layout and drawing", org, f" ({page.evaluate(f'{VIEW}.layout.size')} cards, {page.evaluate(f'{VIEW}.edgeItems.length')} lines)")
        alone = page.evaluate(f"""(() => {{ const v = {VIEW}; const edges = v.visibleEdges(); const t = []; for (let i = 0; i < 7; i++) {{
          const s = performance.now(); v.hierarchyOf('{TOP}', edges); t.push(performance.now() - s); }} t.sort((a, b) => a - b); return t; }})()""")
        print(f"hierarchy layout alone: median {alone[3]:.1f} ms (best {alone[0]:.1f}, worst {alone[-1]:.1f})")
        page.evaluate(f"{VIEW}.fit()")
        page.wait_for_timeout(300)
        org_pan = page.evaluate(FRAMES, ["pan", 40])
        org_zoom = page.evaluate(FRAMES, ["zoom", 20])
        for name, t in (("hierarchy pan", org_pan), ("hierarchy zoom", org_zoom)):
            print(f"{name}: median {t['median']:.1f} ms, p90 {t['p90']:.1f}, worst {t['worst']:.1f} per frame")
        fold = runs(page, f"{VIEW}.foldAll(true)", 1) + runs(page, f"{VIEW}.foldAll(false)", 1)
        print(f"hierarchy: fold all {fold[0]:.0f} ms, unfold all {fold[1]:.0f} ms")
        kid = page.evaluate(f"{VIEW}.hierarchy.rows.get(1)[0]")
        branch = runs(page, f"{VIEW}.toggleFold('{kid}')", 1) + runs(page, f"{VIEW}.toggleFold('{kid}')", 1)
        print(f"hierarchy: fold one branch {branch[0]:.0f} ms, unfold {branch[1]:.0f} ms")
        recentre = runs(page, f"{VIEW}.centreOn('{kid}')", 1) + runs(page, f"{VIEW}.centreOn('{TOP}')", 1)
        show("hierarchy: recentre (one level down and back)", sorted(recentre))
    print("page errors:", errors[:3] or "none")
    browser.close()
