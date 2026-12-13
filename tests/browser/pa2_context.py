"""P2 and P3 of the panes job in Edge: right-click menus where a menu already
existed (P2), and on items that had none (P3: tabs, canvas tiles and notes,
timeline entries and scenes, graph nodes, filter rows, words, matrix rows, card
names, tag and alias chips, a card's other rows, a chapter's side, the new-tab
page), each case with its order, separator and danger style.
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
import time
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


def wait_until(test, limit=6):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.1)
    return False


def png(colour):
    out = io.BytesIO()
    Image.new("RGB", (240, 200), colour).save(out, "PNG")
    return out.getvalue()


FT = types["Fixture type"]
one = api.post(f"{W}/cards", json={"type": FT, "title": "Context card one", "body": [fixture_world.text_row("Filler", "filler words here")]}).json()["id"]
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
# P3: what the item menus need.
FA = api.put(f"{W}/calendar", json={"eras": [{"name": "First Age", "short": "FA", "length": 1200}]}).json()["eras"][0]["id"]
api.patch(f"{W}/cards/{one}", json={"tags": ["fillertag", "Context card two"], "aliases": ["Filler alias"]})
api.patch(f"{W}/cards/{filed}", json={"body": [fixture_world.text_row("", "Context card two was here.")]})
api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": chapter, "title": "Dated scene", "cards": [two], "start": {"era": FA, "year": 20}})
api.post(f"{W}/documents/{canvas}/notes", json={"notes": [{"text": "filler note", "x": 400, "y": 40}]})
api.post(f"{W}/documents/{timeline}/entries", json={"title": "Dated filler", "card_id": two, "start": {"era": FA, "year": 10}})
api.post(f"{W}/documents/{timeline}/entries", json={"title": "Undated filler"})
api.post(f"{W}/languages/{language}/words", json={"spelling": "zub"})
saved_tree = api.post(f"{W}/documents", json={"kind": "tree", "title": "Context tree"}).json()["id"]
api.patch(f"{W}/documents/{saved_tree}", json={"data": {"mode": "graph"}})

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
            # Scrolled into view first and settled: a scroll event arriving after the
            # menu opens closes it (menu.js), and a real right-click doesn't scroll.
            locator.scroll_into_view_if_needed()
            page.wait_for_timeout(80)
            page.evaluate("window.__ctx.length = 0")
            locator.click(button="right", **kw)
            page.wait_for_timeout(120)

        def ours(label, name):
            ok = last() is True and page.locator(f"{MENU}[aria-label='{label}']").count() == 1
            check(name, ok, f"prevented={last()} menus={page.locator(MENU).evaluate_all('ms => ms.map((m) => m.getAttribute(`aria-label`))')} last error={errors[-1:] }")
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
        check("...with the same items as the ⋯ button", page.locator(f"{MENU} .menu-label").all_inner_texts()[:3] == ["Open in split", "Split down", "Move pane left"])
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
        ours("Actions for Context card two", "...a card tile on it: its own menu, not the canvas's")
        esc()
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

        # ===================== P3: items with menus of their own =====================
        def labels():
            return page.locator(f"{MENU} .menu-label").all_inner_texts()

        def sep_after(n):
            """The n-th child of the menu is a separator (the document's menu follows)."""
            return page.evaluate(f"document.querySelector('{MENU}').children[{n}]?.classList.contains('menu-sep')")

        def last_danger(label):
            el = page.locator(f"{MENU} .menu-item", has_text=label)
            return el.count() == 1 and "danger" in (el.get_attribute("class") or "")

        def card_menu_follows(n):
            return sep_after(n) and "Duplicate card" in labels()

        load()
        open_doc("card", one)
        page.wait_for_selector(".pane .gallery-item")
        # --- a tab ---
        right(page.locator(f".tab[data-key='card:{one}']"))
        ours("Tab Context card one", "a tab: Close tab, then the card's menu")
        check("...Close tab, Show in active pane, Open beside, Move to new window, Move to window…, a separator, then the card's own items",
              labels()[:5] == ["Close tab", "Show in active pane", "Open beside", "Move to new window", "Move to window…"] and card_menu_follows(5), str(labels()))
        esc()
        page.locator(f".tab[data-key='card:{one}'] [role=tab]").focus()
        page.evaluate("window.__ctx.length = 0")
        page.keyboard.press("ContextMenu")
        page.wait_for_timeout(120)
        check("...the Menu key on a tab: the same menu, no browser menu", page.locator(f"{MENU}[aria-label='Tab Context card one']").count() == 1
              and page.evaluate("window.__ctx.every((p) => p)"))
        esc()

        # --- a card's own items: Links, tags, aliases, a tag naming a card ---
        P1 = pane(f"card:{one}")
        right(P1.locator(".links .ref").first)
        ours("Actions for Context card two", "a card name in Links: its card's menu")
        check("...Open, Open beside, Remove link (danger, last of its group), then the card's", labels()[:3] == ["Open", "Open beside", "Remove link"]
              and last_danger("Remove link") and card_menu_follows(3), str(labels()))
        esc()
        right(P1.locator(".links .link-list li .relation").first)
        ours("Actions for Context card two", "...the rest of the Links row: the same menu")
        esc()
        tag = P1.locator(".chip[data-singular='tag']", has_text="fillertag")
        right(tag)
        ours("Tag fillertag", "a tag chip: its menu")
        check("...Filter by this tag, Add to the filter, Remove tag (danger)", labels() == ["Filter by this tag", "Add to the filter", "Remove tag"] and last_danger("Remove tag"), str(labels()))
        page.locator(f"{MENU} .menu-item", has_text="Remove tag").click()
        check("...Remove tag does what its × does", wait_until(lambda: "fillertag" not in api.get(f"{W}/cards/{one}").json()["card"]["tags"]), api.get(f"{W}/cards/{one}").json()["card"]["tags"])
        right(P1.locator(".chip[data-singular='alias']").first)
        ours("Alias Filler alias", "an alias chip: Remove alias")
        check("...only that, in the danger style", labels() == ["Remove alias"] and last_danger("Remove alias"))
        esc()
        tag_card = P1.locator(".tag-card").first
        if tag_card.count():
            right(tag_card)
            ours("Actions for Context card two", "a tag naming a card: that card's menu")
            esc()
        else:
            check("a tag naming a card shows its button", False, "no .tag-card")

        # --- card two: On timelines, Appears in, Mentioned in ---
        open_doc("card", two)
        P2 = pane(f"card:{two}")
        page.wait_for_selector(".pane .backlinks .ref[data-doc^='timeline:']")
        right(P2.locator(".ref[data-doc^='timeline:']").first)
        ours("Actions for Context timeline", "On timelines: the timeline's menu")
        check("...Open timeline beside, then the timeline's items", labels()[0] == "Open timeline beside" and sep_after(1), str(labels()))
        esc()
        page.wait_for_selector(".pane .ref[data-fk^='plan:']")
        right(P2.locator(".ref[data-fk^='plan:']").first)
        ours("Actions for Context plan", "Appears in, the plan: its menu")
        check("...Open plan, Open plan beside, then the plan's items", labels()[:2] == ["Open plan", "Open plan beside"] and sep_after(2), str(labels()))
        esc()
        right(P2.locator(".ap-scene").first)
        ours("Scene", "...a scene there: the ways to open it only")
        check("...no plan menu after them", labels() == ["Open plan at this scene", "Open it beside"], str(labels()))
        esc()
        page.wait_for_selector(".pane .mt-row .ref", timeout=8000)
        right(P2.locator(".mt-row .ref").first)
        ours("Mentioned in", "Mentioned in: open it, then the source card's menu")
        check("...Open, Open beside, then the card's", labels()[:2] == ["Open", "Open beside"] and card_menu_follows(2), str(labels()))
        esc()

        # --- the canvas: a card tile, a note, the selection ---
        open_doc("canvas", canvas)
        page.wait_for_selector(".pane .cv-tile.cv-note")
        tile = page.locator(f".pane .cv-tile[data-card='{two}']")
        note_tile = page.locator(".pane .cv-tile.cv-note")
        right(tile)
        ours("Actions for Context card two", "a card tile: its menu")
        # Since §25 the tile's Edit commands come between Select and Remove.
        arrange = ["Bring to front", "Bring forward", "Send backward", "Send to back"]
        colours = ["No colour", *[f"Colour {n}" for n in range(1, 7)]]  # §25 P3
        sizes = ["Small", "Medium", "Large"]
        labels_item = ["Make a status label…"]  # §25 P5: the world has none, so the menu offers to make one
        check("...Open beside, Select, Cut, Copy, Lock, Arrange, Colour, Tile size, Status labels, Remove from canvas (danger, last), then the card's",
              labels()[:21] == ["Open beside", "Select", "Cut", "Copy", "Lock", *arrange, *colours, *sizes, *labels_item, "Remove from canvas"]
              and last_danger("Remove from canvas") and card_menu_follows(28), str(labels()))
        esc()
        right(note_tile)
        ours("Note actions", "a note: its own actions")
        check("...Edit note, Select, Cut, Copy, Duplicate, Lock, Arrange, Colour, Status labels, Delete note (danger)",
              labels() == ["Edit note", "Select", "Cut", "Copy", "Duplicate", "Lock", *arrange, *colours, *labels_item, "Delete note"] and last_danger("Delete note"), str(labels()))
        esc()
        note_tile.click()
        right(tile)
        check("outside the selection: Remove acts on that tile only", "Remove from canvas" in labels(), str(labels()))
        esc()
        check("...and the selection is as it was", page.evaluate("[...worldbuilder.workspace.activePane.view.selected].length") == 1)
        tile.click(modifiers=["Control"])
        right(tile)
        check("inside a selection: Remove 1 card and 1 note, as Delete", "Remove 1 card and 1 note from canvas" in labels(), str(labels()))
        esc()
        page.keyboard.press("Escape")  # clear the selection
        before_items = len(api.get(f"{W}/documents/{canvas}").json()["data"]["items"])
        right(tile)
        page.locator(f"{MENU} .menu-item", has_text="Remove from canvas").click()
        check("Remove from canvas takes it off, with Undo", wait_until(lambda: len(api.get(f"{W}/documents/{canvas}").json()["data"]["items"]) == before_items - 1)
              and page.locator(".toast", has_text="Undo").count() >= 1)
        page.locator(".toast button", has_text="Undo").first.click()
        check("...and Undo puts it back", wait_until(lambda: len(api.get(f"{W}/documents/{canvas}").json()["data"]["items"]) == before_items))
        page.wait_for_selector(f".pane .cv-tile[data-card='{two}']")
        page.locator(f".pane .cv-tile[data-card='{two}']").focus()
        page.evaluate("window.__ctx.length = 0")
        page.keyboard.press("ContextMenu")
        page.wait_for_timeout(120)
        check("the Menu key on a tile: its menu, no browser menu", page.locator(f"{MENU}[aria-label='Actions for Context card two']").count() == 1
              and page.evaluate("window.__ctx.every((p) => p)"))
        esc()

        # --- a timeline: on the axis, undated, in the list ---
        api.patch(f"{W}/documents/{timeline}", json={"data": {"layout": "axis", "scene_plans": [plan]}})
        open_doc("timeline", timeline)
        page.wait_for_selector(".pane .tla-item")
        right(page.locator(".pane .tla-item", has_text="Dated filler").first)
        ours("Entry actions", "an entry on the axis: its actions")
        check("...Edit entry…, Open linked card", labels() == ["Edit entry…", "Open linked card"], str(labels()))
        esc()
        right(page.locator(".pane .tla-item.tla-scene").first)
        ours("Scene", "a scene on the axis: the ways to open it only")
        check("...Open plan at this scene, Open it here", labels() == ["Open plan at this scene", "Open it here"], str(labels()))
        esc()
        right(page.locator(".pane .tla-undated-item[data-entry]").first)
        ours("Entry actions", "an undated entry: its actions")
        esc()
        api.patch(f"{W}/documents/{timeline}", json={"data": {"layout": "list"}})
        page.evaluate(f"worldbuilder.workspace.closeTab('timeline:{timeline}')")
        open_doc("timeline", timeline)
        page.wait_for_selector(".pane .tl-row[data-entry]")
        right(page.locator(".pane .tl-row[data-entry] .tl-when").first)
        ours("Entry actions", "an entry in the list: its actions")
        check("...starting with Edit entry…", labels()[0] == "Edit entry…", str(labels()))
        esc()
        right(page.locator(".pane .tl-row .ref[data-card]").first)
        ours("Actions for Context card two", "a card name in a timeline row: Open beside, then the card's")
        check("...Open beside only (a click opens it beside)", labels()[0] == "Open beside" and card_menu_follows(1), str(labels()))
        esc()

        # --- the relation graph: a node, the selected card's name ---
        open_doc("relations", "world")
        page.wait_for_selector(f".pane .rel-node[data-id='{two}']")
        right(page.locator(f".pane .rel-node[data-id='{two}']"))
        ours("Actions for Context card two", "a node in the graph: its menu")
        check("...Centre on this card, Open card beside, then the card's", labels()[:2] == ["Centre on this card", "Open card beside"] and card_menu_follows(2), str(labels()))
        page.locator(f"{MENU} .menu-item", has_text="Centre on this card").click()
        page.wait_for_timeout(300)
        right(page.locator(".pane .rel-centre .ref"))
        ours("Actions for Context card two", "...Centre on worked, and the selected card's name has its menu")
        esc()
        open_doc("tree", saved_tree)
        page.wait_for_selector(f".pane .rel-node[data-id='{two}']")
        right(page.locator(f".pane .rel-node[data-id='{two}']"))
        ours("Actions for Context card two", "a node in a saved relation tree: the same menu")
        check("...Centre on this card first", labels()[:2] == ["Centre on this card", "Open card beside"], str(labels()))
        esc()

        # --- a filter's rows, a language's words, the matrix ---
        open_doc("filter", filt)
        page.wait_for_selector(f".pane .fl-row[data-id='{two}']")
        right(page.locator(f".pane .fl-row[data-id='{two}']"))
        ours("Actions for Context card two", "a filter row: its card's menu")
        check("...Open, Open beside, then the card's", labels()[:2] == ["Open", "Open beside"] and card_menu_follows(2), str(labels()))
        esc()
        page.locator(f".pane .fl-row[data-id='{two}']").focus()
        page.keyboard.press("Shift+F10")
        page.wait_for_timeout(120)
        check("...Shift+F10 on it: the same menu", page.locator(f"{MENU}[aria-label='Actions for Context card two']").count() == 1)
        esc()
        open_doc("language", language)
        page.wait_for_selector(".pane .lx-row")
        right(page.locator(".pane .lx-row").first)
        ours("Word", "a word in a language's list: Open word")
        esc()
        open_doc("plan", plan)
        page.locator(".pane .rel-mode", has_text="Matrix").click()
        page.wait_for_selector(f".pane .mx-rowhead[data-card='{two}']")
        right(page.locator(f".pane .mx-rowhead[data-card='{two}']"))
        ours("Actions for Context card two", "a card's row in the matrix: its menu")
        esc()
        right(page.locator(".pane .mx-cell").first)
        browsers("...a matrix cell has no menu yet: the browser's")
        page.locator(".pane .rel-mode", has_text="Board").click()

        # --- a chapter's side panel ---
        open_doc("chapter", f"{plan}~{chapter}")
        page.wait_for_selector(".pane .ms-text")
        page.locator(".pane .ms-text").click()
        page.keyboard.press("Control+End")
        page.keyboard.type(" Context card two waited.")
        page.wait_for_selector(".pane .ms-mention-row", timeout=8000)
        right(page.locator(".pane .ms-mention-row").first)
        ours("Actions for Context card two", "a card in Mentions here: its menu")
        check("...Previous, Next, Open card beside, then the card's", labels()[:3] == ["Previous mention", "Next mention", "Open card beside"] and card_menu_follows(3), str(labels()))
        esc()
        if page.locator(".pane .ms-scene").count():
            right(page.locator(".pane .ms-scene").first)
            ours("Scene", "a scene in the chapter's side: Open in planner")
            esc()

        # --- the new-tab page ---
        page.evaluate("worldbuilder.workspace.newTab()")
        page.wait_for_selector(".pane .quick-open-item")
        right(page.locator(".pane .quick-open-item").first)
        check("a recent document on the new-tab page: its menu", last() is True and labels()[:2] == ["Open", "Open beside"] and sep_after(2), str(labels()))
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
