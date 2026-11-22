"""P2 of the workspace-drag job in Edge: stacked splits (columns of panes, one level).

A layout saved before stacked splits (v: 1) restores exactly, as one column per pane.
Split down; tabs and panes dropped on a pane's top and bottom edges; a pane moved
into another column and out of it, keeping its scroll, caret and Ctrl+Z (no pane
ever moves in the page); Move pane up/down and Alt+Shift+Home/End, with the walk
left and right; the horizontal and vertical gutters (mouse, keys, double-click, the
160 px minimum); closing the last pane of a column; maximize over columns; a full
column; the chapter page sized to its pane; Tab in reading order; the zones and
gutters in all six styles (3:1), names and contrast.

Against the scratch server on 8765 (never the real data), in the frozen fixture
world, deleted at the end. Placeholder strings only.

Usage: pa4_stack.py [--only SECTION[,SECTION]] [folder for screenshots]
Sections: migrate, stack, move, keys, gutters, close, max, room, height, tab, styles."""
import json
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

SECTIONS = ["migrate", "stack", "move", "keys", "gutters", "close", "max", "room", "height", "tab", "styles"]
args = sys.argv[1:]
ONLY = None
if "--only" in args:
    i = args.index("--only")
    ONLY = set(args[i + 1].split(","))
    del args[i:i + 2]
    unknown = ONLY - set(SECTIONS)
    if unknown:
        sys.exit(f"unknown section(s): {', '.join(sorted(unknown))}; choose from {', '.join(SECTIONS)}")
SHOTS = Path(args[0]) if args else None
STYLES = ["classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"]

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
api.patch(W, json={"style": "ember-tide"})
KEY = f"worldbuilder:workspace:{world}"   # the key before per-window layouts (P3), read while no window has its own
CLEAR = "w => Object.keys(localStorage).filter((k) => k === `worldbuilder:workspace:${w}` || k.startsWith(`worldbuilder:workspace:${w}:`) || k.startsWith(`worldbuilder:window-alive:${w}:`)).forEach((k) => localStorage.removeItem(k))"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


FILLER = "\n".join(f"Filler line {i}." for i in range(300))
NAMES = {}


def card(title, body="short filler"):
    cid = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": title,
                                        "body": [fixture_world.text_row("Filler", body)]}).json()["id"]
    NAMES[f"card:{cid}"] = title
    return f"card:{cid}"


A = card("Card 0001", FILLER)
B = card("Card 0002")
C = card("Card 0003")
D = card("Card 0004")
PLAN = api.post(f"{W}/documents", json={"kind": "plan", "title": "Plan 01"}).json()["id"]
CHAPTER = api.post(f"{W}/documents/{PLAN}/chapters", json={"title": "Chapter 01"}).json()["chapter_id"]
api.put(f"{W}/documents/{PLAN}/chapters/{CHAPTER}/text", json={"text": FILLER, "base_revision": 0})
CH = f"chapter:{PLAN}~{CHAPTER}"

PANE = "(key) => worldbuilder.workspace.panes.find((p) => p.tabKey === key)"
LAYOUT = "worldbuilder.workspace.model.columns.map((c) => c.panes.map((p) => p.tabKey))"
COLS = "worldbuilder.workspace.model.columns.map((c) => Math.round(c.weight * 1000) / 1000)"
HEIGHTS = "worldbuilder.workspace.model.columns.map((c) => c.panes.map((p) => Math.round(p.weight * 1000) / 1000))"
RECT = f"""([key, part]) => {{
  const pane = ({PANE})(key);
  const el = part === 'title' ? pane.title.querySelector('.pane-title-text') : part === 'text' ? pane.el.querySelector('.section-body') : pane.el;
  const r = el.getBoundingClientRect(); return {{ x: r.x, y: r.y, w: r.width, h: r.height }};
}}"""
TAB_RECT = """(key) => { const r = document.querySelector(`.tab[data-key="${key}"] [role=tab]`).getBoundingClientRect();
  return { x: r.x, y: r.y, w: r.width, h: r.height }; }"""
REGION = """() => { const m = document.querySelector('.pane-drop-marker.is-shown'); if (!m) return null;
  const r = m.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; }"""
SCROLL = f"(key) => ({PANE})(key).scroll.scrollTop"
FOCUS_TEXT = f"(key) => document.activeElement === ({PANE})(key).el.querySelector('.section-body')"
SECTION = f"(key) => ({PANE})(key).el.querySelector('.section-body').textContent"
DOM_INDEX = f"(key) => [...document.getElementById('panes').children].indexOf(({PANE})(key).el)"
ACTIVE = "worldbuilder.workspace.activePane?.tabKey"
CONTRAST_OF = """([sel, prop]) => {
  const el = document.querySelector(sel); if (!el) return null;
  const probe = document.createElement('canvas').getContext('2d');
  const rgba = (v) => { probe.clearRect(0, 0, 1, 1); probe.fillStyle = '#000'; probe.fillStyle = v; probe.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; };
  const over = (t, u) => [0, 1, 2].map((i) => t[i] * t[3] + u[i] * (1 - t[3])).concat(1);
  const r = el.getBoundingClientRect();
  const under = document.elementsFromPoint(r.left + 1, r.top + r.height / 2).find((e) => e !== el && !el.contains(e) && !e.closest('.pane-drop-layer') && !e.classList.contains('gutter'));
  const layers = [];
  for (let n = under; n && n.nodeType === 1; n = n.parentElement) { const c = rgba(getComputedStyle(n).backgroundColor); if (c[3] > 0) layers.push(c); }
  let bg = rgba(getComputedStyle(document.body).backgroundColor);
  for (const l of layers.reverse()) bg = over(l, bg);
  const fg = over(rgba(prop === 'after' ? getComputedStyle(el, '::after').backgroundColor : getComputedStyle(el)[prop]), bg);
  const lum = ([r, g, b]) => { const f = (c) => { c /= 255; return c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4; }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const [x, y] = [lum(fg), lum(bg)].sort((p, q) => q - p);
  return (x + .05) / (y + .05);
}"""


def wanted(section):
    return ONLY is None or section in ONLY


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1500, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())

        layout = lambda: page.evaluate(LAYOUT)  # noqa: E731
        cols = lambda: page.evaluate(COLS)  # noqa: E731
        heights = lambda: page.evaluate(HEIGHTS)  # noqa: E731
        rect = lambda key, part="pane": page.evaluate(RECT, [key, part])  # noqa: E731
        active = lambda: page.evaluate(ACTIVE)  # noqa: E731

        def said(text, limit=3000):
            try:
                page.wait_for_function("t => document.getElementById('announcer').textContent === t", arg=text, timeout=limit)
                return True
            except Exception:
                return False

        def start(steps=(), saved=None):
            """A fresh page. `saved`: a layout put in localStorage first. `steps`:
            JS run after load (workspace calls)."""
            # Every window saves its layout when its page goes (P3), so the saved
            # layouts are cleared from a neutral page of the same site, after that.
            page.goto(f"{BASE}/static/css/theme.css")
            page.evaluate(CLEAR, world)
            if saved is not None:
                page.evaluate("([k, v]) => localStorage.setItem(k, v)", [KEY, json.dumps(saved)])
            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_selector(".doc-group")
            page.evaluate("window.addEventListener('pagehide', (e) => e.stopImmediatePropagation(), true)")
            for step in steps:
                page.evaluate(step)
            page.wait_for_timeout(250)

        def opener(key, beside=False):
            kind, did = key.split(":", 1)
            return f"worldbuilder.workspace.open('{kind}', '{did}', {{ beside: {str(beside).lower()} }})"

        def split_down(key):
            return f"worldbuilder.workspace.split(({PANE})('{key}'), {{ down: true }})"

        def as_tab(key):
            kind, did = key.split(":", 1)
            return f"(() => {{ const w = worldbuilder.workspace; if (!w.tab('{key}')) w.tabs.push({{ key: '{key}', kind: '{kind}', id: '{did}' }}); w.renderTabs(); }})()"

        def press_tab(key):
            t = page.evaluate(TAB_RECT, key)
            page.mouse.move(t["x"] + min(30, t["w"] / 2), t["y"] + t["h"] / 2)
            page.mouse.down()
            page.mouse.move(t["x"] + 40, t["y"] + 40, steps=4)
            page.wait_for_timeout(60)

        def press_title(key):
            t = rect(key, "title")
            page.mouse.move(t["x"] + min(20, t["w"] / 2), t["y"] + t["h"] / 2)
            page.mouse.down()
            page.mouse.move(t["x"] + 30, t["y"] + 30, steps=4)
            page.wait_for_timeout(60)

        def spot(key, zone):
            r = rect(key)
            fx, fy = {"left": (0.06, 0.5), "right": (0.94, 0.5), "top": (0.5, 0.12), "bottom": (0.5, 0.94), "centre": (0.5, 0.5)}[zone]
            return r["x"] + r["w"] * fx, r["y"] + r["h"] * fy

        def over(x, y):
            page.mouse.move(x, y, steps=8)
            page.wait_for_timeout(120)

        def release():
            page.mouse.up()
            page.wait_for_timeout(250)

        def drop(press, key, target, zone):
            press(key)
            over(*spot(target, zone))
            region = page.evaluate(REGION)
            release()
            return region

        def menu_item(label):
            return page.locator("[role=menu] [role=menuitem]", has_text=label)

        def open_menu(key):
            page.evaluate(f"(key) => ({PANE})(key).moreButton.click()", key)
            page.wait_for_selector("[role=menu][aria-label='Pane actions']")

        def type_in(key, text="Q"):
            page.evaluate(f"(key) => ({PANE})(key).el.querySelector('.section-body').focus()", key)
            page.keyboard.press("Control+End")
            page.keyboard.type(text)

        # --- migrate: a v: 1 layout restores exactly, as one column per pane ---
        if wanted("migrate"):
            old = {"v": 1, "tabs": [{"kind": "card", "id": A.split(":")[1]}, {"kind": "card", "id": B.split(":")[1]}, {"kind": "card", "id": C.split(":")[1]}],
                   "recent": [{"kind": "card", "id": B.split(":")[1]}],
                   "panes": [{"key": B, "weight": 0.7}, {"key": A, "weight": 1.3}, {"key": C, "weight": 1}],
                   "active": 1, "maximized": -1, "sidebar": {}}
            start(saved=old)
            check("migrate: a v: 1 layout becomes one column per pane, in order", layout() == [[B], [A], [C]], layout())
            check("...with the same widths", cols() == [0.7, 1.3, 1], cols())
            w = page.evaluate("[...document.querySelectorAll('#panes > .pane')].map((e) => Math.round(e.getBoundingClientRect().width))")
            check("...drawn in those proportions", abs(w[1] / w[0] - 1.3 / 0.7) < 0.05 or min(w) == 340, w)
            check("...the same pane active, none maximized", active() == A and page.evaluate("worldbuilder.workspace.maximized") is None)
            page.wait_for_timeout(500)
            page.evaluate(f"worldbuilder.workspace.setActive(({PANE})('{C}'))")
            page.wait_for_timeout(500)
            saved = json.loads(page.evaluate("w => localStorage.getItem(`worldbuilder:workspace:${w}:${worldbuilder.windows.id}`)", world))
            check("...and it's saved again as v: 2", saved.get("v") == 2 and "panes" not in saved and len(saved["columns"]) == 3
                  and saved["columns"][0] == {"weight": 0.7, "panes": [{"key": B, "weight": 1}]}, str(saved)[:160])
            start(saved={**old, "maximized": 2, "active": 2})
            check("...a maximized pane in v: 1 comes back maximized", page.evaluate("worldbuilder.workspace.maximized?.tabKey") == C)

        # --- stack: Split down, a tab on a pane's top and bottom edges, a reload ---
        if wanted("stack"):
            start([opener(A), opener(B, True)])
            open_menu(B)
            labels = page.locator("[role=menu] .menu-label").all_inner_texts()
            check("stack: the pane's menu: Open in split, Split down, Move pane left/right/up/down", labels[:6] == [
                "Open in split", "Split down", "Move pane left", "Move pane right", "Move pane up", "Move pane down"], labels[:6])
            menu_item("Split down").click()
            page.wait_for_timeout(200)
            check("Split down: the same document below, in that column", layout() == [[A], [B, B]], layout())
            check("...each with half the height", heights()[1][0] == heights()[1][1])
            r1, r2 = page.evaluate("worldbuilder.workspace.model.columns[1].panes.map((p) => { const r = p.el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; })")
            check("...one under the other, the same width", r1[0] == r2[0] and r1[2] == r2[2] and abs(r2[1] - (r1[1] + r1[3] + 7)) < 2 and abs(r1[3] - r2[3]) < 2, f"{r1} {r2}")
            check("...a gutter between them", page.locator(".gutter.is-row").count() == 1 and page.locator(".gutter:not(.is-row)").count() == 1)
            page.evaluate(f"worldbuilder.workspace.closePane(worldbuilder.workspace.model.columns[1].panes[1])")
            page.evaluate(as_tab(C))
            page.evaluate(as_tab(D))
            region = drop(press_tab, C, B, "bottom")
            rb = rect(B)
            check("a tab on a pane's bottom edge: opened below it", layout() == [[A], [B, C]], layout())
            check("...the region was the pane's bottom half", region is not None and region["y"] > rb["y"] + 20 and region["w"] < rb["w"] + 2, f"{region} {rb}")
            check("...says so", said("Opened Card 0003 below Card 0002."))
            check("...half that pane's height; the column keeps its width", heights()[1][0] == heights()[1][1] and cols() == [1, 1], f"{heights()} {cols()}")
            drop(press_tab, D, A, "top")
            check("a tab on a pane's top edge: opened above it", layout() == [[D, A], [B, C]] and said("Opened Card 0004 above Card 0001."), layout())
            check("...the new pane is active", active() == D)
            before = (layout(), cols(), heights())
            page.wait_for_timeout(500)
            page.reload()
            page.wait_for_selector(".pane .section-body")
            page.wait_for_timeout(300)
            check("a reload brings the columns and heights back", (layout(), cols(), heights()) == before, f"{before} -> {(layout(), cols(), heights())}")

        # --- move: a pane into another column and out, keeping its scroll, caret and undo ---
        if wanted("move"):
            start([opener(A), opener(B, True), opener(C, True)])
            dom = page.evaluate(DOM_INDEX, A)
            type_in(A)
            caret = page.evaluate("getSelection().anchorOffset")
            top = page.evaluate(SCROLL, A)
            region = drop(press_title, A, B, "bottom")
            check("move: a pane's title onto another pane's bottom edge stacks it there", layout() == [[B, A], [C]], layout())
            check("...the column it left goes; its width is shared out", len(cols()) == 2)
            check("...says so", said("Moved Card 0001 to column 1 of 2, row 2 of 2."))
            check("...it didn't move in the page", page.evaluate(DOM_INDEX, A) == dom)
            check("...its caret is back", page.evaluate(FOCUS_TEXT, A) and page.evaluate("getSelection().anchorOffset") == caret)
            check("...its scroll is kept", page.evaluate(SCROLL, A) == top and top > 1000, f"{top} -> {page.evaluate(SCROLL, A)}")
            page.keyboard.press("Control+z")
            check("...and Ctrl+Z still undoes, though the pane changed column", page.evaluate(SECTION, A).endswith("Filler line 299."), page.evaluate(SECTION, A)[-12:])
            type_in(A)
            drop(press_title, A, C, "right")
            check("out again, onto a pane's right edge: a column of its own", layout() == [[B], [C], [A]] and said("Moved Card 0001 to column 3 of 3."), layout())
            page.keyboard.press("Control+z")
            check("...Ctrl+Z still undoes", page.evaluate(SECTION, A).endswith("Filler line 299."))
            drop(press_title, C, B, "top")
            check("a pane onto the top edge of a pane in another column", layout() == [[C, B], [A]], layout())
            press_title(B)
            over(*spot(C, "bottom"))
            check("onto the edge right beside where it is: no region", page.evaluate(REGION) is None)
            release()
            check("...nothing changes", layout() == [[C, B], [A]])
            drop(press_title, A, C, "centre")
            check("the centre still swaps, across columns", layout() == [[A, B], [C]] and said("Swapped Card 0001 with Card 0003."), layout())
            checks_text = fixture_world.texts(api.get(f"{W}/cards/{A.split(':')[1]}").json()["card"])[0][1]
            check("...and nothing went into any text", checks_text == FILLER)

        # --- keys: Move pane up/down, Alt+Shift+Home/End, the walk ---
        if wanted("keys"):
            start([opener(A), opener(B, True), split_down(B)])
            page.evaluate(f"worldbuilder.workspace.open('card', '{C.split(':')[1]}')")   # the new lower pane now shows C
            check("keys: A | B over C", layout() == [[A], [B, C]], layout())
            open_menu(C)
            check("a lower pane: Move pane up enabled, down disabled, with their keys", menu_item("Move pane up").is_enabled() and menu_item("Move pane down").is_disabled()
                  and "Alt+Shift+Home" in menu_item("Move pane up").inner_text() and "Alt+Shift+End" in menu_item("Move pane down").inner_text())
            menu_item("Move pane up").click()
            check("Move pane up", layout() == [[A], [C, B]] and said("Moved Card 0003 to column 2 of 2, row 1 of 2."), layout())
            type_in(B)
            caret = page.evaluate("getSelection().anchorOffset")
            page.keyboard.press("Alt+Shift+Home")
            check("Alt+Shift+Home in text: the active pane moves up", layout() == [[A], [B, C]], layout())
            check("...the caret stays, and Home didn't select", page.evaluate(FOCUS_TEXT, B) and page.evaluate("getSelection().isCollapsed")
                  and page.evaluate("getSelection().anchorOffset") == caret)
            page.keyboard.press("Alt+Shift+Home")
            check("...at the top it says so", said("Card 0002 is already at the top of its column.") and layout() == [[A], [B, C]])
            page.keyboard.press("Alt+Shift+End")
            check("Alt+Shift+End moves it down", layout() == [[A], [C, B]] and said("Moved Card 0002 to column 2 of 2, row 2 of 2."))
            page.keyboard.press("Alt+Shift+End")
            check("...at the bottom it says so", said("Card 0002 is already at the bottom of its column."))
            page.keyboard.press("Alt+Shift+PageDown")
            check("Alt+Shift+Page Down, sharing a column: a column of its own on the right", layout() == [[A], [C], [B]], layout())
            page.keyboard.press("Alt+Shift+Home")
            check("...alone in its column, up says so", said("Card 0002 is the only pane in its column."))
            page.keyboard.press("Alt+Shift+PageDown")
            check("...at the last column it says so", said("Card 0002 is already in the last column."))
            page.keyboard.press("Alt+Shift+PageUp")
            check("Alt+Shift+Page Up, alone: it joins the next column, at the bottom", layout() == [[A], [C, B]] and said("Moved Card 0002 to column 2 of 2, row 2 of 2."), layout())
            check("...nothing was typed into the text", page.evaluate(SECTION, B).endswith("Q") and "\u0000" not in page.evaluate(SECTION, B))
            page.evaluate(f"(key) => ({PANE})(key).maximizeButton.click()", B)
            page.keyboard.press("Alt+Shift+End")
            check("maximized: the keys say why not", said("Restore the pane to move it."))

        # --- gutters: between columns and between panes of a column ---
        if wanted("gutters"):
            start([opener(A), opener(B, True), split_down(B)])
            g = page.locator(".gutter.is-row")
            check("gutters: the one between stacked panes is horizontal and named", g.get_attribute("aria-orientation") == "horizontal"
                  and g.get_attribute("aria-label") == "Resize panes" and page.locator(".gutter:not(.is-row)").get_attribute("aria-orientation") == "vertical")
            g.focus()
            page.keyboard.press("ArrowDown")
            h1 = heights()[1]
            check("ArrowDown makes the upper pane taller", h1[0] > h1[1], h1)
            for _ in range(30):
                page.keyboard.press("Shift+ArrowDown")
            low = page.evaluate("worldbuilder.workspace.model.columns[1].panes[1].el.getBoundingClientRect().height")
            check("...never below 160 px", 159 <= low <= 162, low)
            page.keyboard.press("Enter")
            check("Enter makes them equal", heights()[1][0] == heights()[1][1])
            box = g.bounding_box()
            page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] / 2, box["y"] - 100, steps=6)
            page.mouse.up()
            h2 = heights()[1]
            check("dragging it up makes the upper pane shorter", h2[0] < h2[1], h2)
            g.dblclick()
            check("...a double-click makes them equal", heights()[1][0] == heights()[1][1])
            page.locator(".gutter:not(.is-row)").focus()
            page.keyboard.press("ArrowRight")
            check("the vertical gutter still resizes the columns", cols()[0] > cols()[1], cols())
            check("...and its aria-controls names both columns' panes", len(page.locator(".gutter:not(.is-row)").get_attribute("aria-controls").split()) == 3)
            page.wait_for_timeout(500)
            before = (cols(), heights())
            page.reload()
            page.wait_for_selector(".pane .section-body")
            check("...sizes come back after a reload", (cols(), heights()) == before)

        # --- close: the last pane of a column takes its column with it ---
        if wanted("close"):
            start([opener(A), opener(B, True), split_down(B), opener(C, True)])
            check("close: A | B over B | C", layout() == [[A], [B, B], [C]], layout())
            page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.model.columns[1].panes[0])")
            check("closing one of a stacked pair: the other takes the column's height", layout() == [[A], [B], [C]] and len(page.locator(".gutter.is-row").all()) == 0, layout())
            r = rect(B)
            check("...the whole height", abs(r["h"] - rect(A)["h"]) < 2)
            page.evaluate(f"worldbuilder.workspace.closePane(({PANE})('{B}'))")
            check("closing the last pane of a column: the column goes", layout() == [[A], [C]] and len(cols()) == 2, layout())
            w = page.evaluate("[...document.querySelectorAll('#panes > .pane')].map((e) => Math.round(e.getBoundingClientRect().width))")
            check("...its width is shared out", abs(w[0] - w[1]) < 3 and page.locator(".gutter").count() == 1, w)
            # Drops beside halve a column's width each time; after closing the rest,
            # the last pane must still fill the row (weights adding up to less than
            # 1 left it a third as wide, found by the user after P2).
            start([opener(A), as_tab(B), as_tab(C), as_tab(D)])
            for key in (B, C, D):
                drop(press_tab, key, A, "right")
            for key in (B, C, D):
                page.evaluate(f"worldbuilder.workspace.closePane(({PANE})('{key}'))")
            row = page.evaluate("document.getElementById('panes').clientWidth")
            check("after three drops beside and three closes, the last pane fills the row", layout() == [[A]] and abs(rect(A)["w"] - row) < 2, f"{rect(A)['w']} of {row}")

        # --- max: maximize over columns ---
        if wanted("max"):
            start([opener(A), opener(B, True), split_down(B), opener(C, True)])
            type_in(A)
            top = page.evaluate(SCROLL, A)
            lower = page.evaluate("worldbuilder.workspace.model.columns[1].panes[1].id")
            page.evaluate("worldbuilder.workspace.setMaximized(worldbuilder.workspace.model.columns[1].panes[1])")
            row = page.evaluate("(() => { const r = document.getElementById('panes').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; })()")
            mx = page.evaluate(f"(() => {{ const r = document.getElementById('{lower}').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }})()")
            check("max: a stacked pane maximized covers the whole row", all(abs(a - b) < 2 for a, b in zip(row, mx)), f"{row} {mx}")
            check("...the others are hidden, not taken out", page.evaluate(f"getComputedStyle(({PANE})('{A}').el).visibility") == "hidden"
                  and page.evaluate(f"({PANE})('{A}').el.isConnected"))
            check("...and can't be tabbed to", page.locator(".gutter").evaluate_all("(els) => els.every((e) => getComputedStyle(e).visibility === 'hidden')"))
            page.evaluate("worldbuilder.workspace.setMaximized(null)")
            check("restored: the columns are back", layout() == [[A], [B, B], [C]] and page.evaluate(f"getComputedStyle(({PANE})('{A}').el).visibility") == "visible")
            check("...the hidden pane kept its scroll", page.evaluate(SCROLL, A) == top and top > 1000, f"{top} -> {page.evaluate(SCROLL, A)}")
            page.evaluate(f"(key) => ({PANE})(key).el.querySelector('.section-body').focus({{ preventScroll: true }})", A)
            page.keyboard.press("Control+z")
            check("...and its Ctrl+Z", page.evaluate(SECTION, A).endswith("Filler line 299."))

        # --- room: a column holds as many panes as fit at 160 px ---
        if wanted("room"):
            start([opener(A)])
            for _ in range(6):
                page.evaluate(f"worldbuilder.workspace.split(worldbuilder.workspace.model.columns[0].panes.at(-1), {{ down: true }})")
            n = len(layout()[0])
            height = page.evaluate("document.getElementById('panes').clientHeight")
            check("room: a column takes as many panes as fit at 160 px", n == (height + 7) // 167, f"{n} panes in {height} px")
            check("...the last split says why it can't", said("There's no room for another pane in this column."))
            open_menu(A)
            check("...Split down is disabled", menu_item("Split down").is_disabled())
            page.keyboard.press("Escape")
            page.evaluate(as_tab(B))
            press_tab(B)
            over(*spot(A, "bottom"))
            check("...a tab gets no region on a top or bottom edge", page.evaluate(REGION) is None)
            over(*spot(A, "right"))
            check("...but does on the side", page.evaluate(REGION) is not None)
            release()

        # --- height: the chapter page sized to its pane, not the window ---
        if wanted("height"):
            start([opener(A), f"worldbuilder.workspace.open('chapter', '{PLAN}~{CHAPTER}', {{ beside: true }})"])
            page.wait_for_selector(".pane .ms-page")
            full = page.evaluate("(() => { const p = document.querySelector('.ms-page'); return [parseFloat(getComputedStyle(p).paddingBottom), p.closest('.pane').getBoundingClientRect().height]; })()")
            page.evaluate(f"worldbuilder.workspace.split(({PANE})('{CH}'), {{ down: true }})")
            page.wait_for_timeout(200)
            half = page.evaluate("(() => { const p = document.querySelector('.ms-page'); return [parseFloat(getComputedStyle(p).paddingBottom), p.closest('.pane').getBoundingClientRect().height]; })()")
            check("height: the room below a chapter's text is 30% of its pane", abs(full[0] - 0.3 * full[1]) < 2, full)
            check("...and follows the pane when it's stacked", abs(half[0] - 0.3 * half[1]) < 2 and half[0] < full[0] * 0.6, half)
            check("...the text's least height too (half the pane)", abs(page.evaluate("parseFloat(getComputedStyle(document.querySelector('.ms-text')).minHeight)") - 0.5 * half[1]) < 2)

        # --- tab: Tab follows the reading order, though no pane moves in the page ---
        if wanted("tab"):
            wrong = []
            for trial in range(4):   # Edge's reading-flow lost its order in about half of these (§23, P2)
                start([opener(A), opener(B, True)])
                page.wait_for_function("document.querySelectorAll('.pane .section-body').length === 2")
                drop(press_title, A, B, "right")         # now B | A; A comes first in the page
                if layout() != [[B], [A]] or page.evaluate(DOM_INDEX, A) > page.evaluate(DOM_INDEX, B):
                    wrong.append(f"{trial}: layout {layout()}")
                    continue
                page.locator(".gutter").focus()
                page.keyboard.press("Tab")
                after = page.evaluate("worldbuilder.workspace.panes.find((p) => p.el.contains(document.activeElement))?.tabKey")
                page.locator(".gutter").focus()
                page.keyboard.press("Shift+Tab")
                before = page.evaluate("worldbuilder.workspace.panes.find((p) => p.el.contains(document.activeElement))?.tabKey")
                if (after, before) != (A, B):
                    wrong.append(f"{trial}: Tab {after}, Shift+Tab {before}")
            check("tab: after a drag (B | A, A first in the page), Tab from the gutter goes right, Shift+Tab left, four times", not wrong, "; ".join(wrong))
            # From B's last stop, Tab goes on to the gutter, not into A (A is earlier in the page).
            page.evaluate(f"(key) => {{ const p = ({PANE})(key); const all = [...p.el.querySelectorAll('button, [tabindex], a[href], input, [contenteditable]')].filter((e) => e.tabIndex >= 0 && e.checkVisibility()); all.at(-1).focus(); }}", B)
            page.keyboard.press("Tab")
            check("...from the left pane's last stop, Tab goes to the gutter", page.evaluate("document.activeElement.classList.contains('gutter')"))
            # From A's last stop (the last in reading order), Tab leaves the row; A stays active.
            page.evaluate(f"(key) => worldbuilder.workspace.setActive(({PANE})(key))", A)
            page.evaluate(f"(key) => {{ const p = ({PANE})(key); const all = [...p.el.querySelectorAll('button, [tabindex], a[href], input, [contenteditable]')].filter((e) => e.tabIndex >= 0 && e.checkVisibility()); all.at(-1).focus(); }}", A)
            page.keyboard.press("Tab")
            check("...from the last stop of the row, Tab leaves the row, and the active pane stays", not page.evaluate("document.getElementById('panes').contains(document.activeElement)")
                  and active() == A, page.evaluate("document.activeElement.outerHTML.slice(0, 80)"))
            page.locator(f".tab[data-key='{B}'] [role=tab]").focus()
            page.evaluate(f"(key) => {{ const p = ({PANE})(key); p.moreButton.focus(); }}", B)
            page.keyboard.press("Shift+Tab")
            check("...and Shift+Tab from the row's first stop leaves it backwards", not page.evaluate("document.getElementById('panes').contains(document.activeElement)"))

        # --- styles: the top and bottom zones and the gutters in all six styles ---
        if wanted("styles"):
            faults = []
            for style in STYLES:
                api.patch(W, json={"style": style})
                start([opener(A), opener(B, True), split_down(B), as_tab(C)])
                if page.evaluate("document.documentElement.dataset.style") != style:
                    faults.append(f"{style}: not applied")
                press_tab(C)
                over(*spot(A, "bottom"))
                ratio = page.evaluate(CONTRAST_OF, [".pane-drop-marker.is-shown", "borderTopColor"])
                if ratio is None or ratio < 3:
                    faults.append(f"{style}: region (bottom) contrast {ratio}")
                if SHOTS:
                    page.screenshot(path=str(SHOTS / f"pa4_bottom_{style}.png"))
                t = page.evaluate(TAB_RECT, C)
                over(t["x"] + t["w"] / 2, t["y"] + t["h"] / 2)
                release()
                for sel in (".gutter.is-row", ".gutter:not(.is-row)"):
                    page.keyboard.press("Shift")   # a key first, so focus from a script shows as keyboard focus
                    page.locator(sel).focus()
                    if not page.evaluate(f"document.querySelector('{sel}').matches(':focus-visible')"):
                        faults.append(f"{style}: {sel} not :focus-visible")
                    page.wait_for_timeout(200)   # its colour fades in over 120 ms
                    ratio = page.evaluate(CONTRAST_OF, [sel, "after"])
                    if ratio is None or ratio < 3:
                        faults.append(f"{style}: focused {sel} contrast {ratio}")
                if SHOTS:
                    page.screenshot(path=str(SHOTS / f"pa4_gutter_{style}.png"))
                open_menu(B)
                found = page.evaluate(UNNAMED, ".panes") + page.evaluate(CONTRAST, ".panes .pane-bar") + page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
                page.keyboard.press("Escape")
                faults += [f"{style}: {f}" for f in found]
            api.patch(W, json={"style": "ember-tide"})
            check("all six styles: the bottom region and both gutters (focused) at 3:1, bars and menu named and legible", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
