"""P2 of the panes job in Edge: right-click menus where a menu already exists.
Pane bars and pane backgrounds of every kind give the pane's ⋯ menu; a card's
hero image and gallery images their own; sidebar rows and folders the Menu key's
menu; the planner's scenes and chapters theirs. The browser keeps its menu in
text you can type in, over selected text, on Shift+right-click, and on items
inside a pane that stand for something else. Right-click selects, opens and
activates nothing; Esc gives focus back, caret included. The Menu key and
Shift+F10 reach the same menus, with no second (browser) menu. Menus near the
edges stay on screen. The target's outline and the menus in all four styles.
Against the scratch server on 8765 (never the real data), in the frozen fixture
world, deleted at the end. Placeholder strings only.

Usage: pa2_context.py [folder for screenshots]"""
import io
import sys
from pathlib import Path

import httpx
from PIL import Image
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


def png(colour):
    out = io.BytesIO()
    Image.new("RGB", (240, 200), colour).save(out, "PNG")
    return out.getvalue()


FT = types["Fixture type"]
one = api.post(f"{W}/cards", json={"type": FT, "title": "Context card one", "sections": [{"heading": "Filler", "body": "filler words here"}]}).json()["id"]
two = api.post(f"{W}/cards", json={"type": FT, "title": "Context card two"}).json()["id"]
filed = api.post(f"{W}/cards", json={"type": FT, "title": "Context card filed"}).json()["id"]
api.post(f"{W}/cards/{one}/links", json={"target_card_id": two, "relation": "ally-of"})
api.post(f"{W}/cards/{one}/images", files={"file": ("hero.png", png("#335577"), "image/png")}, data={"as_hero": "true"})
api.post(f"{W}/cards/{one}/images", files={"file": ("more.png", png("#557733"), "image/png")})
folder = api.post(f"{W}/folders", json={"name": "Context shelf"}).json()["id"]
api.patch(f"{W}/cards/{filed}", json={"folder_id": folder})
plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "Context plan"}).json()["id"]
chapter = api.post(f"{W}/documents/{plan}/chapters", json={"title": "Filler chapter"}).json()["chapter_id"]
api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": chapter, "title": "Filler scene"})
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Context board"}).json()["id"]
api.post(f"{W}/documents/{canvas}/items", json={"cards": [{"card_id": two, "x": 0, "y": 0}]})
timeline = api.post(f"{W}/documents", json={"kind": "timeline", "title": "Context timeline"}).json()["id"]
filt = api.post(f"{W}/documents", json={"kind": "filter", "title": "Context filter", "data": {}}).json()["id"]
language = api.post(f"{W}/languages", data={"name": "Contextlang", "script": "none"}).json()["id"]

PANE_EL = "(key) => worldbuilder.workspace.panes.find((p) => p.tabKey === key)"
ACTIVE = "worldbuilder.workspace.activePane?.tabKey"
MENU = "[role=menu]"
# The last contextmenu event: did the page take it (our menu) or leave it (the browser's)?
LISTEN = "window.__ctx = []; window.addEventListener('contextmenu', (e) => window.__ctx.push(e.defaultPrevented));"
RECT = "(sel) => { const r = document.querySelector(sel).getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; }"
OUTLINE_CONTRAST = """(sel) => {
  const el = document.querySelector(sel); if (!el) return null;
  const s = getComputedStyle(el); if (s.outlineStyle === 'none' || parseFloat(s.outlineWidth) < 1) return 0;
  const probe = document.createElement('canvas').getContext('2d');
  const rgba = (v) => { probe.clearRect(0, 0, 1, 1); probe.fillStyle = '#000'; probe.fillStyle = v; probe.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; };
  const over = (t, u) => [0, 1, 2].map((i) => t[i] * t[3] + u[i] * (1 - t[3])).concat(1);
  const layers = [];
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) { const c = rgba(getComputedStyle(n).backgroundColor); if (c[3] > 0) layers.push(c); }
  let bg = rgba(getComputedStyle(document.body).backgroundColor);
  for (const l of layers.reverse()) bg = over(l, bg);
  const fg = over(rgba(s.outlineColor), bg);
  const lum = ([r, g, b]) => { const f = (c) => { c /= 255; return c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4; }; return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const [x, y] = [lum(fg), lum(bg)].sort((p, q) => q - p);
  return (x + .05) / (y + .05);
}"""

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1500, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())

        def load():
            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_selector(".doc-group")
            page.evaluate(LISTEN)

        def last():
            return page.evaluate("window.__ctx.at(-1)")

        def right(locator, **kw):
            page.evaluate("window.__ctx.length = 0")
            locator.click(button="right", **kw)
            page.wait_for_timeout(120)

        def ours(label, name):
            ok = last() is True and page.locator(f"{MENU}[aria-label='{label}']").count() == 1
            check(name, ok, f"prevented={last()} menus={page.locator(MENU).evaluate_all('ms => ms.map((m) => m.getAttribute(`aria-label`))')}")
            return ok

        def browsers(name):
            check(name, last() is False and page.locator(MENU).count() == 0, f"prevented={last()} menus={page.locator(MENU).count()}")

        def esc():
            page.keyboard.press("Escape")
            page.wait_for_timeout(80)

        def open_doc(kind, id_, beside=False):
            page.evaluate(f"worldbuilder.workspace.open('{kind}', '{id_}', {{ beside: {str(beside).lower()} }})")
            page.wait_for_timeout(400)

        def pane(key):
            return page.locator(f"#{page.evaluate(f'(key) => ({PANE_EL})(key).id', key)}")

        load()
        open_doc("card", one)
        P1 = pane(f"card:{one}")
        page.wait_for_selector(".pane .gallery-item")

        # --- a pane bar, at the pointer; Esc gives back focus and caret ---
        body = P1.locator(".section-body").first
        body.click()
        page.keyboard.press("End")
        caret = page.evaluate("getSelection().anchorOffset")
        bar = P1.locator(".pane-bar")
        box = bar.bounding_box()
        right(bar, position={"x": box["width"] / 2, "y": 10})
        ours("Pane actions", "right-click a pane bar: the pane's ⋯ menu")
        menu_box = page.locator(MENU).bounding_box()
        check("...opened at the pointer", abs(menu_box["x"] - (box["x"] + box["width"] / 2)) < 2 and abs(menu_box["y"] - (box["y"] + 10)) < 2, str(menu_box))
        check("...with the same items as the ⋯ button", page.locator(f"{MENU} .menu-label").all_inner_texts()[:3] == ["Open in split", "Move pane left", "Move pane right"])
        check("...the pane shown as its target", page.locator(".pane.is-menu-target").count() == 1)
        check("...the text kept its caret and selection under the menu", page.evaluate("getSelection().anchorOffset") == caret)
        esc()
        check("Esc: focus back in the text, caret where it was", page.evaluate("document.activeElement.classList.contains('section-body') && getSelection().anchorOffset") == caret)
        check("...and the target mark is gone", page.locator(".is-menu-target").count() == 0)
        right(bar, position={"x": box["width"] / 2, "y": 10}, modifiers=["Shift"])
        browsers("Shift+right-click on the pane bar: the browser's menu")
        right(P1.locator("button[aria-label='Close pane']"))
        ours("Pane actions", "...the bar's buttons too")
        esc()

        # --- a card's pane ---
        right(P1.locator(".type-badge"))
        ours("Pane actions", "a card's header (the type badge): the pane's menu")
        esc()
        right(P1.locator(".pane-body"), position={"x": 8, "y": 300})
        ours("Pane actions", "the card's empty space: the pane's menu")
        esc()
        right(P1.locator(".card-image"))
        ours("Image", "a hero image: its own menu (Replace, Remove)")
        check("...its items", page.locator(f"{MENU} .menu-label").all_inner_texts() == ["Replace image…", "Remove image"])
        esc()
        right(P1.locator(".gallery-tile").first)
        ours("Options for image 1", "a gallery image: its options")
        check("...the image tile shown as the target", page.locator(".gallery-item.is-menu-target").count() == 1)
        esc()
        right(P1.locator(".gallery"), position={"x": 4, "y": 4})
        ours("Pane actions", "the gallery's background: the card's menu")
        esc()
        right(body)
        browsers("a card's text: the browser's menu (spelling, copy, paste)")
        right(P1.locator(".card-title-text"))
        browsers("...its title too")
        right(P1.locator(".gallery-caption").first)
        browsers("...a caption")
        right(P1.locator(".ref").first)
        browsers("a card name in Links (it stands for another card): the browser's menu until P3")
        heading = P1.locator(".links .links-head h3").first
        heading.evaluate("(el) => { const r = document.createRange(); r.selectNodeContents(el); getSelection().removeAllRanges(); getSelection().addRange(r); }")
        right(heading)
        browsers("selected text: the browser's menu")
        page.evaluate("getSelection().removeAllRanges()")
        right(heading)
        ours("Pane actions", "...the same text unselected: the pane's menu")
        esc()

        # --- the sidebar ---
        tabs_before = page.evaluate("worldbuilder.workspace.tabs.length")
        row = page.locator(f".doc-item[data-id='{two}']")
        roving = page.evaluate("[...document.querySelectorAll('.doc-item, .folder-head')].find((e) => e.tabIndex === 0)?.dataset.id || null")
        right(row)
        ours("Actions for Context card two", "a sidebar card row: its document menu")
        check("...the row is the target, nothing opened", page.locator(".doc-item.is-menu-target").count() == 1 and page.evaluate("worldbuilder.workspace.tabs.length") == tabs_before)
        esc()
        check("...the sidebar's keyboard place unchanged", page.evaluate("[...document.querySelectorAll('.doc-item, .folder-head')].find((e) => e.tabIndex === 0)?.dataset.id || null") == roving)
        for kind, id_, title in (("plan", plan, "Context plan"), ("canvas", canvas, "Context board"), ("timeline", timeline, "Context timeline"),
                                 ("filter", filt, "Context filter"), ("language", language, "Contextlang")):
            right(page.locator(f".doc-item[data-kind='{kind}'][data-id='{id_}']"))
            ours(f"Actions for {title}", f"a sidebar {kind} row: its document menu")
            esc()
        right(page.locator(f".folder-head[data-folder='{folder}']"))
        ours("Folder Context shelf", "a folder: the folder's menu")
        esc()
        right(page.locator("#doc-search"))
        browsers("the sidebar's search box: the browser's menu")
        # The Menu key on a row: our menu, and no browser menu after it.
        page.evaluate("window.__ctx.length = 0")
        row.focus()
        page.keyboard.press("ContextMenu")
        page.wait_for_timeout(150)
        check("the Menu key on a row: its menu, and the browser's is held back", page.locator(f"{MENU}[aria-label='Actions for Context card two']").count() == 1
              and page.evaluate("window.__ctx.every((p) => p)"), str(page.evaluate("window.__ctx")))
        esc()
        check("...Esc returns to the row", page.evaluate(f"document.activeElement.dataset.id === '{two}'"))

        # --- keyboard on a pane: Shift+F10 and the Menu key ---
        P1.locator("button[aria-label='Maximize pane']").focus()
        page.keyboard.press("Shift+F10")
        page.wait_for_timeout(120)
        check("Shift+F10 on a pane bar button: the pane's menu, under it", page.locator(f"{MENU}[aria-label='Pane actions']").count() == 1)
        esc()
        check("...Esc returns to that button", page.evaluate("document.activeElement.getAttribute('aria-label')") == "Maximize pane")
        P1.locator(".pane-scroll").focus()
        page.evaluate("window.__ctx.length = 0")
        page.keyboard.press("ContextMenu")
        page.wait_for_timeout(120)
        check("the Menu key on the pane itself: the pane's menu, no browser menu", page.locator(f"{MENU}[aria-label='Pane actions']").count() == 1
              and page.evaluate("window.__ctx.every((p) => p)"))
        esc()
        body.focus()
        page.evaluate("window.__ctx.length = 0")
        page.keyboard.press("Shift+F10")
        page.wait_for_timeout(120)
        check("Shift+F10 in a card's text: the browser's menu", page.locator(MENU).count() == 0 and page.evaluate("window.__ctx.at(-1)") is False)

        # --- a right-click doesn't make a pane active; choosing works ---
        open_doc("card", two, beside=True)
        check("two panes, the second active", page.evaluate(ACTIVE) == f"card:{two}")
        right(P1.locator(".pane-bar"), position={"x": 200, "y": 10})
        check("right-clicking the other pane's bar leaves the active pane alone", page.evaluate(ACTIVE) == f"card:{two}")
        page.locator(f"{MENU} [role=menuitem]", has_text="Move pane right").click()
        page.wait_for_timeout(200)
        check("...and its Move pane right moves that pane", page.evaluate("worldbuilder.workspace.panes.map((p) => p.tabKey)") == [f"card:{two}", f"card:{one}"])
        page.evaluate(f"worldbuilder.workspace.closePane(({PANE_EL})('card:{two}'))")
        page.wait_for_timeout(200)

        # --- other kinds: background gives the pane's menu, items and text don't ---
        open_doc("canvas", canvas)
        page.wait_for_selector(".pane .cv-tile")
        surface = page.evaluate(RECT, ".pane .cv-surface")
        page.evaluate("window.__ctx.length = 0")
        page.mouse.click(surface["x"] + surface["w"] - 40, surface["y"] + surface["h"] - 40, button="right")
        page.wait_for_timeout(120)
        ours("Pane actions", "a canvas's empty board: the pane's menu")
        esc()
        right(page.locator(".pane .cv-tile").first)
        browsers("...a card tile on it: the browser's menu until P3")
        right(page.locator(".pane .rel-toolbar"), position={"x": 4, "y": 4})
        ours("Pane actions", "...its toolbar: the pane's menu")
        esc()
        for kind, id_, sel in (("timeline", timeline, ".tl-view"), ("filter", filt, ".fl-view"), ("language", language, ".lx-view")):
            open_doc(kind, id_)
            page.wait_for_selector(f".pane {sel}")
            right(page.locator(".pane .pane-body"), position={"x": 6, "y": 6})
            ours("Pane actions", f"a {kind}'s background: the pane's menu")
            esc()

        # --- the planner ---
        open_doc("plan", plan)
        page.wait_for_selector(".pane .pl-card")
        current = page.evaluate("document.querySelector('.pane .pl-board [tabindex=\"0\"]')?.dataset.key")
        right(page.locator(".pane .pl-card").first)
        ours("Scene actions", "a scene on the board: its menu")
        check("...the scene is the target", page.locator(".pl-card.is-menu-target").count() == 1)
        esc()
        check("...the board's current item unchanged", page.evaluate("document.querySelector('.pane .pl-board [tabindex=\"0\"]')?.dataset.key") == current)
        right(page.locator(".pane .pl-col-head").first)
        ours("Chapter actions", "a chapter on the board: its menu")
        esc()
        right(page.locator(".pane .pl-col-add").first)
        ours("Pane actions", "...Add scene isn't an item: the plan's menu")
        esc()
        page.locator(".pane .rel-mode", has_text="Outline").click()
        page.wait_for_selector(".pane .pl-row")
        right(page.locator(".pane .pl-row[data-key^='scene:']").first)
        ours("Scene actions", "a scene in the outline: its menu")
        esc()
        right(page.locator(".pane .pl-row[data-key^='chapter:']").first)
        ours("Chapter actions", "a chapter in the outline: its menu")
        esc()
        page.locator(".pane .pl-row[data-key^='scene:']").first.focus()
        page.evaluate("window.__ctx.length = 0")
        page.keyboard.press("ContextMenu")
        page.wait_for_timeout(120)
        check("the Menu key on a scene: its menu, and no browser menu after it", page.locator(f"{MENU}[aria-label='Scene actions']").count() == 1
              and page.evaluate("window.__ctx.every((p) => p)"), str(page.evaluate("window.__ctx")))
        esc()

        # --- a chapter: its text keeps the browser's menu, the rest is the pane's ---
        open_doc("chapter", f"{plan}~{chapter}")
        page.wait_for_selector(".pane .ms-text")
        right(page.locator(".pane .ms-text"))
        browsers("a chapter's text: the browser's menu")
        right(page.locator(".pane .ms-head"), position={"x": 4, "y": 4})
        ours("Pane actions", "...its header: the pane's menu")
        esc()

        # --- at the edges, the menu stays on screen ---
        bar = page.locator(".pane .pane-bar")
        box = bar.bounding_box()
        page.evaluate("window.__ctx.length = 0")
        page.mouse.click(box["x"] + box["width"] - 100, box["y"] + 10, button="right")
        page.wait_for_timeout(120)
        m = page.locator(MENU).bounding_box()
        check("near the right edge: the menu opens leftwards, on screen", m and m["x"] + m["width"] <= 1500 - 7 and m["x"] >= 8, str(m))
        esc()
        open_doc("canvas", canvas)
        page.wait_for_selector(".pane .cv-tile")
        surface = page.evaluate(RECT, ".pane .cv-surface")
        corner = (surface["x"] + surface["w"] - 12, surface["y"] + surface["h"] - 12)
        page.evaluate("window.__ctx.length = 0")
        page.mouse.click(*corner, button="right")
        page.wait_for_timeout(120)
        m = page.locator(MENU).bounding_box() if page.locator(MENU).count() else None
        check("in the bottom-right corner: it opens up and left, on screen", m and m["y"] + m["height"] <= 900 - 7 and m["y"] >= 8
              and m["x"] + m["width"] <= 1500 - 7 and m["y"] + m["height"] <= corner[1] + 1, f"{m} at {corner}")
        esc()

        # --- the four styles, once: the target's outline and the menu ---
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            load()
            open_doc("card", one)
            page.wait_for_selector(".pane .gallery-item")
            for where, sel, item in ((".pane .pane-bar", ".pane.is-menu-target", None), (f".doc-item[data-id='{two}']", ".doc-item.is-menu-target", None),
                                     (".pane .gallery-tile", ".gallery-item.is-menu-target", None)):
                right(page.locator(where).first, position={"x": 60, "y": 10})
                ratio = page.evaluate(OUTLINE_CONTRAST, sel)
                if ratio is None or ratio < 3:
                    faults.append(f"{style}: outline on {sel} {ratio}")
                if SHOTS and where.startswith(".doc"):
                    page.screenshot(path=str(SHOTS / f"pa2_{style}.png"))
                faults += [f"{style}: {f}" for f in page.evaluate(UNNAMED, MENU) + page.evaluate(CONTRAST, MENU)]
                esc()
        check("all four styles: the target's outline shows (3:1), the menus named and legible", not faults, "; ".join(map(str, faults[:4])))
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
