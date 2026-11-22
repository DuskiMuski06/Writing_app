"""P1 of the panes job in Edge: moving a pane by dragging its title, or from its
menu or the keyboard. Opening and closing a pane beside text keeps that text's
scroll and undo; the keyboard goes with the new, active pane. Drags between two and three panes, before and after; drops
that change nothing; a drop over a card's text and over a canvas inserting nothing;
nothing to drag with one pane or while one is maximized; Move pane left/right;
Alt+Shift+Page Up/Down; the words announced; focus and caret after a move; widths
kept; the order kept after a reload; a layout saved before this job restoring as
before; the marker and the menu in all four styles. Against the scratch server on
8765 (never the real data), in the frozen fixture world, deleted at the end.
Placeholder strings only.

Usage: pa1_move.py [folder for screenshots]"""
import json
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


FILLER = "\n".join(f"Filler line {i}." for i in range(300))
one = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Pane card one",
                                    "body": [fixture_world.text_row("Filler", FILLER)]}).json()["id"]
two = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Pane card two",
                                    "body": [fixture_world.text_row("Filler", "short filler")]}).json()["id"]
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Placeholder board"}).json()["id"]
CANVAS = f"{W}/documents/{canvas}"
api.post(f"{CANVAS}/items", json={"cards": [{"card_id": two, "x": 0, "y": 0}]})
ONE, TWO, BOARD = f"card:{one}", f"card:{two}", f"canvas:{canvas}"
NAMES = {ONE: "Pane card one", TWO: "Pane card two", BOARD: "Placeholder board"}

# --- in the page ---
ORDER = "worldbuilder.workspace.panes.map((p) => p.tabKey)"
PANE_EL = "(key) => worldbuilder.workspace.panes.find((p) => p.tabKey === key)"
RECT = f"""([key, part]) => {{
  const pane = ({PANE_EL})(key);
  const el = part === 'title' ? pane.title.querySelector('.pane-title-text') : part === 'text' ? pane.el.querySelector('.section-body')
    : part === 'surface' ? pane.el.querySelector('.cv-surface') : pane.el;
  const r = el.getBoundingClientRect(); return {{ x: r.x, y: r.y, w: r.width, h: r.height }};
}}"""
WIDTHS = "Object.fromEntries(worldbuilder.workspace.panes.map((p) => [p.tabKey, Math.round(p.el.getBoundingClientRect().width)]))"
SCROLL = f"(key) => ({PANE_EL})(key).scroll.scrollTop"
FOCUS_IN = f"(key) => ({PANE_EL})(key).el.contains(document.activeElement)"
FOCUS = "(() => { const a = document.activeElement; return a.classList.contains('section-body') ? 'text' : a.classList.contains('pane-scroll') ? 'panel' : a.getAttribute('aria-label') || a.className; })()"
SAID = "document.getElementById('announcer').textContent"
TABS = "worldbuilder.workspace.tabs.map((t) => t.key)"
SECTION = f"(key) => ({PANE_EL})(key).el.querySelector('.section-body').textContent"
# Only the pane type, straight at an element: what a drop there would do without the layer.
BARE_DROP = """(sel) => {
  const el = document.querySelector(sel); const dt = new DataTransfer();
  dt.setData('application/x-worldbuilder-pane', 'pane-x');
  const r = el.getBoundingClientRect();
  const o = { bubbles: true, cancelable: true, dataTransfer: dt, clientX: r.left + 8, clientY: r.top + 8 };
  const accepted = !el.dispatchEvent(new DragEvent('dragover', o));
  el.dispatchEvent(new DragEvent('drop', o));
  return accepted;
}"""
# The marker's colour against what's behind it, as a non-text contrast ratio.
MARKER_CONTRAST = """() => {
  const marker = document.querySelector('.pane-drop-marker.is-shown');
  if (!marker) return null;
  const probe = document.createElement('canvas').getContext('2d');
  const rgba = (v) => { probe.clearRect(0, 0, 1, 1); probe.fillStyle = '#000'; probe.fillStyle = v; probe.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; };
  const over = (t, u) => [0, 1, 2].map((i) => t[i] * t[3] + u[i] * (1 - t[3])).concat(1);
  const r = marker.getBoundingClientRect();
  const under = document.elementsFromPoint(r.left + r.width / 2, r.top + r.height / 2).find((e) => !e.closest('.pane-drop-layer'));
  const layers = [];
  for (let n = under; n && n.nodeType === 1; n = n.parentElement) { const c = rgba(getComputedStyle(n).backgroundColor); if (c[3] > 0) layers.push(c); }
  let bg = rgba(getComputedStyle(document.body).backgroundColor);
  for (const l of layers.reverse()) bg = over(l, bg);
  const fg = over(rgba(getComputedStyle(marker).borderTopColor), bg);  // the region's outline (workspace-drag P1)
  const lum = ([r, g, b]) => { const f = (c) => { c /= 255; return c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4; }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const [x, y] = [lum(fg), lum(bg)].sort((p, q) => q - p);
  return (x + .05) / (y + .05);
}"""


def wait_until(test, limit=5):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.05)
    return False


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1500, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        order = lambda: page.evaluate(ORDER)  # noqa: E731
        rect = lambda key, part="pane": page.evaluate(RECT, [key, part])  # noqa: E731
        widths = lambda: page.evaluate(WIDTHS)  # noqa: E731

        def said(text, limit=3000):
            try:
                page.wait_for_function("t => document.getElementById('announcer').textContent === t", arg=text, timeout=limit)
                return True
            except Exception:
                return False

        def hold(key, x, y):
            """Press a pane's title and drag to (x, y), still holding."""
            t = rect(key, "title")
            page.mouse.move(t["x"] + min(20, t["w"] / 2), t["y"] + t["h"] / 2)
            page.mouse.down()
            page.mouse.move(t["x"] + 30, t["y"] + 30, steps=4)
            page.wait_for_timeout(60)
            page.mouse.move(x, y, steps=8)
            page.wait_for_timeout(120)

        def drag(key, x, y):
            hold(key, x, y)
            page.mouse.up()
            page.wait_for_timeout(200)

        def spot(key, side, part="pane"):
            """A point over a pane (or one of its parts): its left or right edge zone
            (workspace-drag P1 made the middle a zone of its own)."""
            r, pr = rect(key, part), rect(key)
            x = pr["x"] + pr["w"] * (0.1 if side == "left" else 0.9)
            top, bottom = max(r["y"], pr["y"] + 50), min(r["y"] + r["h"], pr["y"] + pr["h"] - 10)  # the part in view
            return x, (top + bottom) / 2

        def menu_item(label):
            return page.locator("[role=menu] [role=menuitem]", has_text=label)

        def open_menu(key):
            page.evaluate(f"(key) => ({PANE_EL})(key).moreButton.click()", key)
            page.wait_for_selector("[role=menu][aria-label='Pane actions']")

        # --- one pane: nothing to drag ---
        page.evaluate(f"worldbuilder.workspace.open('card', '{one}')")
        page.wait_for_selector(".pane.is-active .section-body")
        check("one pane: its title isn't a drag handle", page.evaluate(f"(key) => ({PANE_EL})(key).title.draggable", ONE) is False
              and page.locator(".pane-title.is-handle").count() == 0)
        open_menu(ONE)
        check("...and Move pane left and right are in its menu, disabled",
              menu_item("Move pane left").is_disabled() and menu_item("Move pane right").is_disabled())
        check("...after Open in split and Split down", page.locator("[role=menu] .menu-label").nth(2).inner_text() == "Move pane left")
        page.keyboard.press("Escape")
        page.keyboard.press("Alt+Shift+PageUp")
        check("...Alt+Shift+Page Up says so", said("There's only one pane."))

        # --- Q1: opening and closing a pane beside text keeps its scroll, focus and undo ---
        body = page.locator(".pane.is-active .section-body").first
        body.click()
        page.keyboard.press("Control+End")
        page.keyboard.type("Q")
        top = page.evaluate(SCROLL, ONE)
        page.evaluate(f"worldbuilder.workspace.open('card', '{two}', {{ beside: true }})")
        page.wait_for_function(f"{ORDER}.length === 2")
        page.wait_for_timeout(200)
        check("opening a pane beside: the other pane keeps its scroll", top > 1000 and page.evaluate(SCROLL, ONE) == top, f"{top} -> {page.evaluate(SCROLL, ONE)}")
        check("...the keyboard goes to the new pane, the active one", page.evaluate(FOCUS) == "panel" and page.evaluate(FOCUS_IN, TWO)
              and page.evaluate("worldbuilder.workspace.activePane.tabKey") == TWO)
        # Ctrl+K then Esc hands focus back to where it was: the active pane must not change.
        page.keyboard.press("Control+k")
        page.wait_for_selector(".sp-input")
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        check("...and stays there after the search box opens and closes", page.evaluate("worldbuilder.workspace.activePane.tabKey") == TWO
              and page.evaluate(FOCUS_IN, TWO))
        # Back to the text (the caret isn't kept: a click there places it anew).
        page.evaluate(f"(key) => ({PANE_EL})(key).el.querySelector('.section-body').focus({{ preventScroll: true }})", ONE)
        check("...back in the text, it hasn't scrolled", page.evaluate(FOCUS) == "text" and page.evaluate(SCROLL, ONE) == top, f"{page.evaluate(SCROLL, ONE)} vs {top}")
        page.keyboard.press("Control+z")
        check("...and Ctrl+Z still undoes what was typed", page.evaluate(SECTION, ONE).endswith("Filler line 299."), page.evaluate(SECTION, ONE)[-12:])
        page.evaluate(f"worldbuilder.workspace.closePane(({PANE_EL})('{TWO}'))")
        page.wait_for_function(f"{ORDER}.length === 1")
        check("closing the pane beside it keeps its scroll too", page.evaluate(SCROLL, ONE) == top)

        # --- two panes, unequal widths ---
        page.evaluate(f"worldbuilder.workspace.open('card', '{two}', {{ beside: true }})")
        page.wait_for_function(f"{ORDER}.length === 2")
        check("two panes: both titles are drag handles", page.locator(".pane-title.is-handle").count() == 2
              and page.locator(".pane-title.is-handle").first.get_attribute("title") == "Drag to move this pane")
        page.locator(".gutter").focus()
        for _ in range(5):
            page.keyboard.press("ArrowRight")
        before = widths()
        tabs = page.evaluate(TABS)

        # the marker while dragging, and the layer keeping the drag off the text
        x, y = spot(ONE, "left", "text")
        hold(TWO, x, y)
        marker = page.evaluate("(() => { const m = document.querySelector('.pane-drop-marker.is-shown'); return m && m.getBoundingClientRect().left; })()")
        check("dragging: a marker shows where it lands, at the left edge", marker is not None and abs(marker - rect(ONE)["x"]) < 6, f"{marker} vs {rect(ONE)['x']}")
        check("...the layer is over the text, not the text", page.evaluate(f"document.elementFromPoint({x}, {y})?.className") == "pane-drop-layer"
              and page.evaluate(f"document.elementsFromPoint({x}, {y})[1]?.closest('.section-body') !== null"))
        check("...and the dragged pane is dimmed", page.locator(".pane.is-moving").count() == 1)
        page.mouse.up()
        page.wait_for_timeout(200)
        check("a drop over the left pane's text puts the right pane first", order() == [TWO, ONE], order())
        check("...says so in words", said("Moved Pane card two to column 1 of 2."))
        check("...the moved pane is active and focused", page.evaluate("worldbuilder.workspace.activePane.tabKey") == TWO and page.evaluate(FOCUS_IN, TWO))
        check("...nothing went into the text", page.evaluate(SECTION, ONE).endswith("Filler line 299.") and
              fixture_world.texts(api.get(f"{W}/cards/{one}").json()["card"])[0][1] == FILLER)
        check("...each pane keeps its width", widths() == before, f"{before} -> {widths()}")
        check("...the other pane keeps its scroll", page.evaluate(SCROLL, ONE) == top)
        check("...the tab bar's order is left alone", page.evaluate(TABS) == tabs)
        check("...and nothing is left of the drag", page.locator(".pane-drop-layer").count() == 0 and page.locator(".pane.is-moving").count() == 0)

        # the moved pane had the caret: it comes back, and so does Ctrl+Z
        body = page.evaluate_handle(f"(key) => ({PANE_EL})(key).el.querySelector('.section-body')", ONE)
        body.as_element().click()
        page.keyboard.press("Control+End")
        page.keyboard.type("Z")
        caret = page.evaluate("getSelection().anchorOffset")
        x, y = spot(TWO, "left")
        drag(ONE, x, y)
        check("dragging the pane with the caret: it moves", order() == [ONE, TWO], order())
        check("...its caret comes back where it was", page.evaluate(FOCUS) == "text" and page.evaluate(FOCUS_IN, ONE)
              and page.evaluate("getSelection().anchorOffset") == caret)
        page.keyboard.press("Control+z")
        check("...and Ctrl+Z still undoes", page.evaluate(SECTION, ONE).endswith("Filler line 299."), page.evaluate(SECTION, ONE)[-12:])

        # drops that change nothing
        saved_widths = widths()
        x, y = spot(ONE, "right", "text")
        hold(ONE, x, y)
        check("over itself: no marker", page.locator(".pane-drop-marker.is-shown").count() == 0)
        page.mouse.up()
        page.wait_for_timeout(200)
        check("...and the drop changes nothing", order() == [ONE, TWO] and widths() == saved_widths)
        check("...the caret is given back", page.evaluate(FOCUS) == "text" and page.evaluate(FOCUS_IN, ONE))
        x, y = spot(TWO, "left")
        hold(ONE, x, y)
        check("the gap right beside it: no marker either", page.locator(".pane-drop-marker.is-shown").count() == 0)
        page.mouse.up()
        page.wait_for_timeout(200)
        check("...and nothing changes", order() == [ONE, TWO])

        # what a pane drop does to things that take drops, without the layer
        page.evaluate(BARE_DROP, ".pane .section-body")
        check("only the pane type, straight at a card's text: nothing inserted", page.evaluate(SECTION, ONE).endswith("Filler line 299."))

        # --- three panes, with a canvas (opened beside the second pane, so third) ---
        page.evaluate(f"worldbuilder.workspace.setActive(({PANE_EL})('{TWO}'))")
        page.evaluate(f"worldbuilder.workspace.open('canvas', '{canvas}', {{ beside: true }})")
        page.wait_for_selector(".pane .cv-surface .cv-tile")
        check("three panes: canvas third", order() == [ONE, TWO, BOARD], order())
        items = api.get(CANVAS).json()["data"]["items"]
        check("...the canvas doesn't take a pane's type", page.evaluate(BARE_DROP, ".pane .cv-surface") is False)
        x, y = spot(TWO, "right", "text")
        drag(BOARD, x, y)
        check("after the middle pane is where the canvas already is: nothing changes", order() == [ONE, TWO, BOARD], order())
        x, y = spot(TWO, "left", "text")
        drag(BOARD, x, y)
        check("drop before the middle pane: the canvas moves to second", order() == [ONE, BOARD, TWO], order())
        check("...in words", said("Moved Placeholder board to column 2 of 3."))
        x, y = spot(BOARD, "right", "surface")
        drag(ONE, x, y)
        check("a drop over the canvas: the pane goes after it", order() == [BOARD, ONE, TWO], order())
        check("...and nothing was put on the canvas", api.get(CANVAS).json()["data"]["items"] == items and page.locator(".pane .cv-tile").count() == 1)
        x, y = spot(BOARD, "left", "surface")
        drag(TWO, x, y)
        check("before the first of three", order() == [TWO, BOARD, ONE], order())
        check("...in words", said("Moved Pane card two to column 1 of 3."))

        # --- the menu ---
        open_menu(TWO)
        check("first pane: Move pane left disabled, right enabled", menu_item("Move pane left").is_disabled() and menu_item("Move pane right").is_enabled())
        check("...the shortcut is shown and named", "Alt+Shift+PgDn" in menu_item("Move pane right").inner_text()
              and "Alt+Shift+Page Down" in menu_item("Move pane right").text_content())
        menu_item("Move pane right").click()
        check("Move pane right, alone in its column: it joins the next column, at the bottom", order() == [BOARD, TWO, ONE]
              and said("Moved Pane card two to column 1 of 2, row 2 of 2."), order())
        check("...focus is back on that pane's ⋯ button", page.evaluate(FOCUS) == "More actions" and page.evaluate(FOCUS_IN, TWO))
        page.keyboard.press("Enter")
        page.wait_for_selector("[role=menu][aria-label='Pane actions']")
        page.keyboard.press("ArrowDown")  # Open in split is first, then Split down, then Move pane left
        page.keyboard.press("ArrowDown")
        check("from the keyboard: Move pane left is two down from Open in split", page.evaluate("document.activeElement.textContent").startswith("Move pane left"))
        page.keyboard.press("Enter")
        check("...and Enter moves it: sharing a column, it leaves for a column of its own", order() == [TWO, BOARD, ONE]
              and said("Moved Pane card two to column 1 of 3."), order())
        open_menu(ONE)
        check("last pane: Move pane right disabled", menu_item("Move pane right").is_disabled() and menu_item("Move pane left").is_enabled())
        page.keyboard.press("Escape")

        # --- the shortcut, from inside text ---
        page.evaluate(f"(key) => ({PANE_EL})(key).el.querySelector('.section-body').focus()", ONE)
        page.keyboard.press("Control+End")
        caret = page.evaluate("getSelection().anchorOffset")
        page.keyboard.press("Alt+Shift+PageUp")
        check("Alt+Shift+Page Up moves the active pane left: into the next column", order() == [TWO, BOARD, ONE]
              and said("Moved Pane card one to column 2 of 2, row 2 of 2."), order())
        check("...the caret stays where it was", page.evaluate(FOCUS) == "text" and page.evaluate("getSelection().anchorOffset") == caret)
        for _ in range(4):  # a column of its own, into the first column, a column of its own, then the end
            page.keyboard.press("Alt+Shift+PageUp")
        check("...at the end it says so", order() == [ONE, TWO, BOARD] and said("Pane card one is already in the first column."), order())
        page.keyboard.press("Alt+Shift+PageDown")
        check("Alt+Shift+Page Down moves it right: into the next column, at the bottom", order() == [TWO, ONE, BOARD]
              and said("Moved Pane card one to column 1 of 2, row 2 of 2."), order())
        check("...nothing was typed into the text", page.evaluate(SECTION, ONE).endswith("Filler line 299."))

        # --- maximized: nothing to move ---
        page.evaluate(f"(key) => ({PANE_EL})(key).maximizeButton.click()", ONE)
        check("maximized: no title is a drag handle", page.locator(".pane-title.is-handle").count() == 0
              and page.evaluate(f"(key) => ({PANE_EL})(key).title.draggable", ONE) is False)
        open_menu(ONE)
        check("...Move pane left and right are disabled", menu_item("Move pane left").is_disabled() and menu_item("Move pane right").is_disabled())
        page.keyboard.press("Escape")
        page.keyboard.press("Alt+Shift+PageUp")
        check("...and the shortcut says why", said("Restore the pane to move it.") and order() == [TWO, ONE, BOARD])
        page.evaluate(f"(key) => ({PANE_EL})(key).maximizeButton.click()", ONE)
        check("restored: handles again", page.locator(".pane-title.is-handle").count() == 3)

        # --- after a reload ---
        before = {"order": order(), "columns": page.evaluate("worldbuilder.workspace.serialize().columns")}
        page.wait_for_timeout(500)
        page.reload()
        page.wait_for_selector(".pane .cv-surface")
        after = {"order": order(), "columns": page.evaluate("worldbuilder.workspace.serialize().columns")}
        check("the order and widths come back after a reload", after == before, f"{before} -> {after}")

        # --- a layout saved before this job restores as before ---
        # Before per-window layouts (workspace-drag P3) the layout had one key per world;
        # it's read only by a window with no layout of its own while no other is open.
        # Every window saves when its page goes, so that's all cleared from a neutral
        # page of the same site, and the tab forgets its window id.
        key = f"worldbuilder:workspace:{world}"
        saved = {"sidebar": {}}
        old = {"v": 1, "tabs": [{"kind": "card", "id": one}, {"kind": "card", "id": two}],
               "recent": [{"kind": "card", "id": two}, {"kind": "card", "id": one}],
               "panes": [{"key": TWO, "weight": 0.7}, {"key": ONE, "weight": 1.3}],
               "active": 1, "maximized": -1, "sidebar": saved["sidebar"]}
        page.goto(f"{BASE}/static/css/theme.css")
        page.evaluate("w => Object.keys(localStorage).filter((k) => k === `worldbuilder:workspace:${w}` || k.startsWith(`worldbuilder:workspace:${w}:`) || k.startsWith(`worldbuilder:window-alive:${w}:`)).forEach((k) => localStorage.removeItem(k))", world)
        page.evaluate("([k, v]) => { localStorage.setItem(k, v); sessionStorage.removeItem('worldbuilder:window'); }", [key, json.dumps(old)])
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".pane .section-body")
        # v: 1 becomes one column per pane (workspace-drag P2): the widths are the columns' now.
        got = page.evaluate("(() => { const w = worldbuilder.workspace; return { order: w.panes.map((p) => p.tabKey), weights: w.model.columns.map((c) => c.weight), active: w.panes.indexOf(w.activePane), max: w.maximized }; })()")
        check("an old saved layout restores as it did", got == {"order": [TWO, ONE], "weights": [0.7, 1.3], "active": 1, "max": None}, got)

        # --- the four styles, once: the marker and the menu ---
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".pane .section-body")
            if page.evaluate("document.documentElement.dataset.style") != style:
                faults.append(f"{style}: not applied")
            x, y = spot(TWO, "left")
            hold(ONE, x, y)
            ratio = page.evaluate(MARKER_CONTRAST)
            if ratio is None or ratio < 3:
                faults.append(f"{style}: marker contrast {ratio}")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"pa1_drag_{style}.png"))
            x, y = spot(ONE, "right")
            page.mouse.move(x, y, steps=4)
            page.wait_for_timeout(80)
            page.mouse.up()
            page.wait_for_timeout(200)
            open_menu(ONE)
            found = page.evaluate(UNNAMED, ".panes") + page.evaluate(CONTRAST, ".panes .pane-bar") + page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"pa1_menu_{style}.png"))
            page.keyboard.press("Escape")
            faults += [f"{style}: {f}" for f in found]
        check("all four styles: the drop marker shows (3:1), the bars and the menu named and legible", not faults, "; ".join(map(str, faults[:4])))
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
