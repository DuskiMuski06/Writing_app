"""P1 of the workspace-drag job in Edge: a tab dragged onto a pane, in the single row.

A tab carries its own drag type (no text/plain) and goes through the pane row's drop
layer, so no editor ever sees it. Over a pane: the centre shows the tab there (the
pane's old tab stays open), the left and right edges open it beside, in half that
pane's width. A tab already shown in a pane brings that pane: before or after
(the edges), or swapped with the target, places and sizes (the centre). The same centre for a pane dragged by its title. Drops that
change nothing, a drop outside the panes and Esc leave everything and give focus
back, caret included. The tab bar still reorders. The tab's menu gains "Show in
active pane" and "Open beside" (also Ctrl+Enter and Ctrl+click). While a pane is
maximized only "show here" is offered. The region in all six styles (3:1).

Against the scratch server on 8765 (never the real data), in the frozen fixture
world, deleted at the end. Placeholder strings only.

Usage: pa3_tabdrop.py [--only SECTION[,SECTION]] [folder for screenshots]
Sections: zones, shown, nothing, pane, bar, menu, max, styles."""
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

SECTIONS = ["zones", "shown", "nothing", "pane", "bar", "menu", "max", "styles"]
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

ORDER = "worldbuilder.workspace.panes.map((p) => p.tabKey)"
TABS = "worldbuilder.workspace.tabs.map((t) => t.key)"
# The columns' widths (workspace-drag P2: a pane's own weight is its height in its column).
WEIGHTS = "worldbuilder.workspace.model.columns.map((c) => Math.round(c.weight * 1000) / 1000)"
PANE = "(key) => worldbuilder.workspace.panes.find((p) => p.tabKey === key)"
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
FOCUS = "(() => { const a = document.activeElement; return a.classList.contains('section-body') ? 'text' : a.classList.contains('pane-scroll') ? 'panel' : a.getAttribute('role') === 'tab' ? 'tab' : a.getAttribute('aria-label') || a.className; })()"
FOCUS_IN = f"(key) => ({PANE})(key).el.contains(document.activeElement)"
SECTION = f"(key) => ({PANE})(key).el.querySelector('.section-body').textContent"
ACTIVE = "worldbuilder.workspace.activePane?.tabKey"
# Every type a drag carried, seen from the document before anything else.
WATCH = """() => { window.__types = new Set();
  document.addEventListener('dragover', (e) => { for (const t of e.dataTransfer.types) window.__types.add(t); }, true); }"""
REGION_CONTRAST = """() => {
  const marker = document.querySelector('.pane-drop-marker.is-shown');
  if (!marker) return null;
  const probe = document.createElement('canvas').getContext('2d');
  const rgba = (v) => { probe.clearRect(0, 0, 1, 1); probe.fillStyle = '#000'; probe.fillStyle = v; probe.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; };
  const over = (t, u) => [0, 1, 2].map((i) => t[i] * t[3] + u[i] * (1 - t[3])).concat(1);
  const r = marker.getBoundingClientRect();
  const under = document.elementsFromPoint(r.left + 1, r.top + r.height / 2).find((e) => !e.closest('.pane-drop-layer'));
  const layers = [];
  for (let n = under; n && n.nodeType === 1; n = n.parentElement) { const c = rgba(getComputedStyle(n).backgroundColor); if (c[3] > 0) layers.push(c); }
  let bg = rgba(getComputedStyle(document.body).backgroundColor);
  for (const l of layers.reverse()) bg = over(l, bg);
  const fg = over(rgba(getComputedStyle(marker).borderTopColor), bg);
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

        order = lambda: page.evaluate(ORDER)  # noqa: E731
        tabs = lambda: page.evaluate(TABS)  # noqa: E731
        weights = lambda: page.evaluate(WEIGHTS)  # noqa: E731
        rect = lambda key, part="pane": page.evaluate(RECT, [key, part])  # noqa: E731
        active = lambda: page.evaluate(ACTIVE)  # noqa: E731

        def said(text, limit=3000):
            try:
                page.wait_for_function("t => document.getElementById('announcer').textContent === t", arg=text, timeout=limit)
                return True
            except Exception:
                return False

        def start(open_keys, active_key=None):
            """A fresh page with these documents open: the first in the pane, the
            rest as tabs (`open_keys` may hold tuples (key, 'beside') for panes)."""
            # Every window saves its layout when its page goes (P3), so the saved
            # layouts are cleared from a neutral page of the same site, after that.
            page.goto(f"{BASE}/static/css/theme.css")
            page.evaluate("w => Object.keys(localStorage).filter((k) => k === `worldbuilder:workspace:${w}` || k.startsWith(`worldbuilder:workspace:${w}:`) || k.startsWith(`worldbuilder:window-alive:${w}:`)).forEach((k) => localStorage.removeItem(k))", world)
            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_selector(".doc-group")
            page.evaluate("window.addEventListener('pagehide', (e) => e.stopImmediatePropagation(), true)")
            for item in open_keys:
                key, beside = (item if isinstance(item, tuple) else (item, False))
                kind, did = key.split(":", 1)
                page.evaluate(f"worldbuilder.workspace.open('{kind}', '{did}', {{ beside: {str(bool(beside)).lower()} }})")
            if active_key:
                page.evaluate(f"worldbuilder.workspace.setActive(({PANE})('{active_key}'))")
            # only the documents asked for: the blank new tab is used up by the first
            page.wait_for_timeout(250)
            page.evaluate(WATCH)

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

        def over(x, y):
            page.mouse.move(x, y, steps=8)
            page.wait_for_timeout(120)

        def release():
            page.mouse.up()
            page.wait_for_timeout(250)

        def spot(key, zone, part="pane"):
            """A point over a pane's zone: its left or right edge, or its centre;
            over `part` (its text) where that's in view."""
            r, pr = rect(key, part), rect(key)
            x = pr["x"] + pr["w"] * {"left": 0.08, "right": 0.92, "centre": 0.5}[zone]
            top, bottom = max(r["y"], pr["y"] + 50), min(r["y"] + r["h"], pr["y"] + pr["h"] - 10)
            return x, (top + bottom) / 2

        def drag_tab(key, target, zone, part="pane"):
            press_tab(key)
            over(*spot(target, zone, part))
            region = page.evaluate(REGION)
            release()
            return region

        def menu_item(label):
            return page.locator("[role=menu] [role=menuitem]", has_text=label)

        def tab_menu(key):
            page.locator(f".tab[data-key='{key}']").click(button="right")
            page.wait_for_selector(f"[role=menu][aria-label='Tab {NAMES[key]}']")

        def server_text(key):
            c = api.get(f"{W}/cards/{key.split(':', 1)[1]}").json()["card"]
            return fixture_world.texts(c)[0][1]

        # --- zones: a tab not in any pane ---
        if wanted("zones"):
            start([A, (B, True)])      # A | B; C is opened, then waits as a tab
            page.evaluate(f"worldbuilder.workspace.open('card', '{C.split(':')[1]}')")  # C replaces B's pane
            page.evaluate(f"worldbuilder.workspace.activateTab('{B}')")                   # B back in that pane; C waits
            page.wait_for_timeout(200)
            check("zones: two panes, one tab waiting", order() == [A, B] and C in tabs(), f"{order()} {tabs()}")
            text = page.evaluate(SECTION, A)
            press_tab(C)
            x, y = spot(A, "centre", "text")
            over(x, y)
            region = page.evaluate(REGION)
            pa = rect(A)
            check("dragging a tab over a pane's centre: the region is that whole pane", region is not None
                  and abs(region["x"] - pa["x"]) < 6 and abs(region["w"] - pa["w"]) < 10, f"{region} vs {pa}")
            check("...the layer is over the text, not the text", page.evaluate(f"document.elementFromPoint({x}, {y})?.className") == "pane-drop-layer")
            check("...the dragged tab is dimmed", page.locator(".tab.is-dragging").count() == 1)
            release()
            check("a drop on the centre shows the tab in that pane", order() == [C, B], order())
            check("...the pane's old tab stays open", A in tabs() and len(tabs()) == 3, tabs())
            check("...says so", said("Showing Card 0003."))
            check("...that pane is active and has the keyboard", active() == C and page.evaluate(FOCUS_IN, C))
            check("...the drag carried only the tab's type", page.evaluate("[...window.__types]") == ["application/x-worldbuilder-tab"],
                  page.evaluate("[...window.__types]"))
            check("...and nothing went into any text", page.evaluate(SECTION, B) == "short filler" and server_text(A) == FILLER and server_text(B) == "short filler")
            check("...nothing is left of the drag", page.locator(".pane-drop-layer").count() == 0 and page.locator(".tab.is-dragging").count() == 0)

            w_before = weights()
            region = drag_tab(A, B, "right", "text")
            pb_after = rect(B)
            check("a drop on the right edge opens it in a new pane on that side", order() == [C, B, A], order())
            check("...the region was the right half of that pane", region is not None and region["x"] > pb_after["x"], str(region))
            w = weights()   # relative: the layout keeps them averaging 1
            check("...it takes half of that pane's width; the others keep theirs", abs(w[1] - w[2]) < 0.002 and abs(w[0] - 2 * w[1]) < 0.002, f"{w_before} -> {w}")
            check("...says so", said("Opened Card 0001 beside Card 0002."))
            check("...the new pane is active", active() == A)
            page.evaluate(f"worldbuilder.workspace.closePane(({PANE})('{A}'))")
            page.wait_for_function(f"{ORDER}.length === 2")
            page.evaluate(f"worldbuilder.workspace.activateTab('{C}')")
            # A is closed with its pane; D waits as a tab
            page.evaluate(f"(() => {{ const w = worldbuilder.workspace; w.tabs.push({{ key: '{D}', kind: 'card', id: '{D.split(':')[1]}' }}); w.renderTabs(); }})()")
            drag_tab(D, C, "left")
            check("a drop on the left edge opens it before that pane", order() == [D, C, B], order())

        # --- shown: a tab already in a pane brings that pane ---
        if wanted("shown"):
            start([A, (B, True), (C, True)])
            check("shown: three panes", order() == [A, B, C], order())
            drag_tab(C, A, "left")
            check("a shown tab onto another pane's left edge moves its pane there", order() == [C, A, B] and said("Moved Card 0003 to column 1 of 3."), order())
            check("...the tab bar keeps its order", tabs() == [A, B, C], tabs())
            press_tab(C)
            over(*spot(C, "centre"))
            check("over its own pane: no region", page.evaluate(REGION) is None)
            release()
            check("...and the drop changes nothing", order() == [C, A, B])
            press_tab(C)
            over(*spot(A, "left"))
            check("the edge right beside where it is: no region either", page.evaluate(REGION) is None)
            release()
            check("...nothing changes", order() == [C, A, B])
            # the caret in A's text: dragging A's tab moves A, and the caret and Ctrl+Z come back
            page.evaluate(f"(key) => ({PANE})(key).el.querySelector('.section-body').focus()", A)
            page.keyboard.press("Control+End")
            page.keyboard.type("Q")
            caret = page.evaluate("getSelection().anchorOffset")
            top = page.evaluate(SCROLL, A)
            drag_tab(A, B, "right")
            check("dragging the tab of the pane with the caret: it moves", order() == [C, B, A], order())
            check("...the caret comes back where it was", page.evaluate(FOCUS) == "text" and page.evaluate(FOCUS_IN, A)
                  and page.evaluate("getSelection().anchorOffset") == caret)
            check("...its scroll is kept", page.evaluate(SCROLL, A) == top and top > 1000, f"{top} -> {page.evaluate(SCROLL, A)}")
            page.keyboard.press("Control+z")
            check("...and Ctrl+Z still undoes", page.evaluate(SECTION, A).endswith("Filler line 299."), page.evaluate(SECTION, A)[-12:])
            page.locator(".gutter").first.focus()
            for _ in range(3):
                page.keyboard.press("ArrowRight")   # unequal widths, so a swap of sizes shows
            w = weights()
            drag_tab(A, C, "centre")
            check("a shown tab onto another pane's centre: the two panes swap places", order() == [A, B, C], order())
            check("...and sizes: each takes the other's width, so the widths by place stay", weights() == w and w[0] != w[2], f"{w} -> {weights()}")
            check("...nothing closes", len(tabs()) == 3, tabs())
            check("...says so", said("Swapped Card 0001 with Card 0003."))
            check("...it's the active pane", active() == A)

        # --- nothing: Esc, outside the panes, the tab bar itself ---
        if wanted("nothing"):
            start([A, (B, True)])
            page.evaluate(f"worldbuilder.workspace.open('card', '{C.split(':')[1]}')")
            page.evaluate(f"worldbuilder.workspace.activateTab('{B}')")
            page.evaluate(f"(key) => ({PANE})(key).el.querySelector('.section-body').focus()", A)
            page.keyboard.press("Control+End")
            caret = page.evaluate("getSelection().anchorOffset")
            state = (order(), tabs(), weights())
            # outside the panes: over the sidebar
            press_tab(C)
            side = page.locator(".doc-group").first.bounding_box()
            over(side["x"] + 20, side["y"] + 10)
            release()
            check("a tab dropped outside the panes: nothing changes", (order(), tabs(), weights()) == state)
            check("...the caret is given back", page.evaluate(FOCUS) == "text" and page.evaluate(FOCUS_IN, A)
                  and page.evaluate("getSelection().anchorOffset") == caret)
            # back on the tab bar, on itself
            press_tab(C)
            t = page.evaluate(TAB_RECT, C)
            over(t["x"] + t["w"] / 2, t["y"] + t["h"] / 2)
            release()
            check("a tab dropped on itself in the tab bar: nothing changes, caret back", (order(), tabs(), weights()) == state
                  and page.evaluate(FOCUS) == "text" and page.evaluate("getSelection().anchorOffset") == caret)
            # Esc during the drag
            press_tab(C)
            over(*spot(B, "centre"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            release()
            check("Esc during a tab drag: nothing changes", (order(), tabs(), weights()) == state, f"{state} -> {(order(), tabs(), weights())}")
            check("...the caret is given back", page.evaluate(FOCUS) == "text" and page.evaluate(FOCUS_IN, A))
            check("...nothing is left of the drag", page.locator(".pane-drop-layer").count() == 0 and page.locator(".tab.is-dragging").count() == 0)
            check("...and nothing went into the text", page.evaluate(SECTION, A).endswith("Filler line 299.") and server_text(A) == FILLER)

        # --- pane: a pane's title onto another pane's centre ---
        if wanted("pane"):
            start([A, (B, True), (C, True)])
            page.locator(".gutter").first.focus()
            for _ in range(3):
                page.keyboard.press("ArrowRight")
            w = weights()
            press_title(C)
            over(*spot(A, "centre", "text"))
            region = page.evaluate(REGION)
            check("a pane over another pane's centre: the region is that pane", region is not None and abs(region["x"] - rect(A)["x"]) < 6)
            release()
            check("...dropped: the two panes swap places and sizes", order() == [C, B, A] and weights() == w and w[0] != w[2], f"{order()} {weights()} {w}")
            check("...both stay on screen", len(order()) == 3 and len(tabs()) == 3)
            check("...says so", said("Swapped Card 0003 with Card 0001."))
            check("...and nothing went into the text", server_text(A) == FILLER)

        # --- bar: reordering the tab bar still works as before ---
        if wanted("bar"):
            start([A, (B, True)])
            page.evaluate(f"worldbuilder.workspace.open('card', '{C.split(':')[1]}')")
            page.evaluate(f"worldbuilder.workspace.activateTab('{B}')")
            state = (order(), weights())
            check("bar: tabs in order", tabs() == [A, B, C], tabs())
            press_tab(C)
            t = page.evaluate(TAB_RECT, A)
            over(t["x"] + 6, t["y"] + t["h"] / 2)
            check("...the tab bar shows where it goes", page.locator(".tab.drop-before").count() == 1)
            release()
            check("a tab dropped before the first tab moves it there", tabs() == [C, A, B], tabs())
            check("...and the panes are left alone", (order(), weights()) == state)
            check("...the tab keeps the keyboard, as before", page.evaluate(FOCUS) == "tab")

        # --- menu: Show in active pane, Open beside; Ctrl+Enter, Ctrl+click ---
        if wanted("menu"):
            start([A, (B, True)])
            page.evaluate(f"worldbuilder.workspace.open('card', '{C.split(':')[1]}')")
            page.evaluate(f"worldbuilder.workspace.activateTab('{B}')")   # A | B active; C waits
            tab_menu(C)
            check("the tab's menu: Close tab, Show in active pane, Open beside", page.locator("[role=menu] .menu-label").all_inner_texts()[:3]
                  == ["Close tab", "Show in active pane", "Open beside"])
            check("...Open beside shows its shortcut", "Ctrl+Enter" in menu_item("Open beside").inner_text())
            menu_item("Show in active pane").click()
            page.wait_for_timeout(150)
            check("Show in active pane: in the active pane, its old tab stays", order() == [A, C] and B in tabs() and said("Showing Card 0003."), order())
            tab_menu(C)
            check("...on the active pane's own tab, both are disabled", menu_item("Show in active pane").is_disabled() and menu_item("Open beside").is_disabled())
            page.keyboard.press("Escape")
            tab_menu(B)
            menu_item("Open beside").click()
            page.wait_for_timeout(150)
            check("Open beside: a new pane right of the active one", order() == [A, C, B] and said("Opened Card 0002 beside Card 0003."), order())
            check("...the panes share the width equally, as Open in split does", len(set(weights())) == 1, weights())
            page.evaluate(f"worldbuilder.workspace.setActive(({PANE})('{C}'))")
            tab_menu(A)
            check("a tab shown in another pane: Show in active pane offered", menu_item("Show in active pane").is_enabled())
            menu_item("Open beside").click()
            page.wait_for_timeout(150)
            check("...Open beside brings its pane right of the active one", order() == [C, A, B], order())
            page.locator(f".tab[data-key='{C}'] [role=tab]").focus()
            page.evaluate(f"worldbuilder.workspace.setActive(({PANE})('{B}'))")
            page.keyboard.press("Control+Enter")
            page.wait_for_timeout(150)
            check("Ctrl+Enter on a tab: Open beside", order() == [A, B, C], order())
            page.keyboard.press("Control+Enter")
            check("...again: it moved and is now the active pane, so it says so", said("Card 0003 is already open.") and order() == [A, B, C])
            page.evaluate(f"worldbuilder.workspace.closePane(({PANE})('{A}'))")
            page.evaluate(f"(() => {{ const w = worldbuilder.workspace; w.tabs.push({{ key: '{D}', kind: 'card', id: '{D.split(':')[1]}' }}); w.renderTabs(); }})()")
            page.evaluate(f"worldbuilder.workspace.setActive(({PANE})('{B}'))")
            page.locator(f".tab[data-key='{D}'] [role=tab]").click(modifiers=["Control"])
            page.wait_for_timeout(150)
            check("Ctrl+click on a tab: Open beside", order() == [B, D, C], order())

        # --- max: while a pane is maximized ---
        if wanted("max"):
            start([A, (B, True)])
            page.evaluate(f"worldbuilder.workspace.open('card', '{C.split(':')[1]}')")
            page.evaluate(f"worldbuilder.workspace.activateTab('{B}')")
            page.evaluate(f"(key) => ({PANE})(key).maximizeButton.click()", B)
            press_tab(A)
            over(*spot(B, "centre"))
            check("maximized: a tab shown in a hidden pane gets no region", page.evaluate(REGION) is None)
            release()
            check("...and its drop changes nothing", order() == [A, B] and page.evaluate("worldbuilder.workspace.maximized?.tabKey") == B)
            press_tab(C)
            over(*spot(B, "right"))
            check("...a waiting tab: no region on the edge", page.evaluate(REGION) is None)
            over(*spot(B, "centre"))
            check("...but the centre takes it", page.evaluate(REGION) is not None)
            release()
            check("...shown in the maximized pane", order() == [A, C] and page.evaluate("worldbuilder.workspace.maximized?.tabKey") == C, order())

        # --- styles: the region in all six styles, and the tab's menu ---
        if wanted("styles"):
            faults = []
            for style in STYLES:
                api.patch(W, json={"style": style})
                start([A, (B, True)])
                page.evaluate(f"worldbuilder.workspace.open('card', '{C.split(':')[1]}')")
                page.evaluate(f"worldbuilder.workspace.activateTab('{B}')")
                if page.evaluate("document.documentElement.dataset.style") != style:
                    faults.append(f"{style}: not applied")
                for zone in ("centre", "left"):
                    press_tab(C)
                    over(*spot(A, zone, "text"))
                    ratio = page.evaluate(REGION_CONTRAST)
                    if ratio is None or ratio < 3:
                        faults.append(f"{style}: region ({zone}) contrast {ratio}")
                    if SHOTS:
                        page.screenshot(path=str(SHOTS / f"pa3_{zone}_{style}.png"))
                    page.keyboard.press("Escape")
                    t = page.evaluate(TAB_RECT, C)
                    over(t["x"] + t["w"] / 2, t["y"] + t["h"] / 2)   # back on itself: nothing changes
                    release()
                tab_menu(C)
                found = page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
                page.keyboard.press("Escape")
                faults += [f"{style}: {f}" for f in found]
            api.patch(W, json={"style": "ember-tide"})
            check("all six styles: the drop region shows at 3:1, the tab's menu named and legible", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
