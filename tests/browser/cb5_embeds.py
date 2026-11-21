"""Card-blocks Phase 5 in Edge: embedded documents (spec 13). Scratch server on
8765; a throwaway world (fixture_world), deleted at the end. Placeholder strings only.
    cb5_embeds.py <screenshot dir> [--styles]
Ember Tide throughout; --styles also checks contrast and screenshots the embeds
in all six styles (once, for this new surface)."""
import re
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
SHOTS = Path(sys.argv[1])
SHOTS.mkdir(parents=True, exist_ok=True)
ALL_STYLES = "--styles" in sys.argv
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world, _types = fixture_world.create(api)
W = f"/api/worlds/{world}"
PANE = ".pane.is-active"
STYLES = ["classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"]
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(cid):
    return api.get(f"{W}/cards/{cid}").json()["card"]


def doc(did):
    return api.get(f"{W}/documents/{did}").json()


def blocks(cid):
    return [b for r in card(cid)["body"] for b in r["blocks"]]


def embeds(cid):
    return [b for b in blocks(cid) if b["kind"] == "embed"]


def embed_row(bid, kind, doc_id, title):
    return {"id": f"r{bid}", "widths": [1], "blocks": [{"id": bid, "kind": "embed", "title": title, "show_title": True, "title_size": 2,
            "collapsed": False, "data": {"doc_kind": kind, "doc_id": doc_id, "view": None, "height": 420}}]}


mk = lambda title, body: api.post(f"{W}/cards", json={"type": "character", "title": title, "body": body}).json()["id"]  # noqa: E731
ZUB, PLOK = mk("Zub one", []), mk("Plok two", [])
CANVAS = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Vend canvas", "data": {}}).json()["id"]
api.post(f"{W}/documents/{CANVAS}/items", json={"cards": [{"card_id": ZUB, "x": 0, "y": 0}, {"card_id": PLOK, "x": 320, "y": 40}]})
TIMELINE = api.post(f"{W}/documents", json={"kind": "timeline", "title": "Zub timeline", "data": {"mode": "sequence"}}).json()["id"]
api.post(f"{W}/documents/{TIMELINE}/entries", json={"title": "plok entry"})
TREE = api.post(f"{W}/documents", json={"kind": "tree", "title": "Plok tree", "data": {}}).json()["id"]
MAP = api.post(f"{W}/maps", json={"title": "Vend map", "width": 64, "height": 64}).json()["id"]
HOST = mk("Host vend", [])
# A long card: twenty text blocks, then an embed far below them.
LONG = mk("Long zub", [fixture_world.text_row(f"Plok {n}", "zub vend\n" * 12) for n in range(20)] + [embed_row("e9aaaaaaaa", "canvas", CANVAS, "Far canvas")])
CANVAS_DATA = doc(CANVAS)["data"]

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" and "409" not in m.text and "404" not in m.text else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_card(cid):
            page.evaluate(f"worldbuilder.workspace.open('card', '{cid}')")
            page.wait_for_selector(f"{PANE} .quick-add-bar")

        def saved(cid):
            page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'", timeout=10000)

        def settle(test, timeout=8000):
            end = page.evaluate("Date.now()") + timeout
            while True:
                value = test()
                if value or page.evaluate("Date.now()") > end:
                    return value
                page.wait_for_timeout(150)

        def menu_item(label):
            menu = page.locator(".pmenu-popover").last
            return menu.locator(".pmenu-item").filter(has=page.locator(".pmenu-label", has_text=re.compile(f"^{re.escape(label)}$")))

        blk = lambda bid: f"{PANE} .block[data-id='{bid}']"  # noqa: E731

        # --- the bar offers the four kinds; a picker chooses the document ---
        open_card(HOST)
        names = [n.strip() for n in page.locator(f"{PANE} .quick-add-button[data-kind]").all_text_contents()]
        check("the bar offers Map, Canvas, Timeline and Relation tree after Stats",
              names == ["Text", "Media", "Stats", "Map", "Canvas", "Timeline", "Relation tree", "Note", "Conversation"], str(names))
        count_before = 0
        page.locator(f"{PANE} .quick-add-bar [data-kind='embed:canvas']").click()
        page.wait_for_selector(".embed-popover")
        check("the canvas picker has a search, New canvas and the world's canvases",
              page.locator(".embed-popover .embed-search").is_visible() and page.locator(".embed-popover .embed-new").inner_text().strip() == "New canvas"
              and page.locator(".embed-popover .embed-option[data-id]").all_inner_texts() == ["Vend canvas"]
              and page.evaluate("document.activeElement.classList.contains('embed-search')"))
        page.keyboard.type("vend")
        page.keyboard.press("Enter")
        made = settle(lambda: embeds(HOST) and embeds(HOST)[0])
        CB = made["id"] if made else ""
        check("Enter picks the match: an embed of it, titled as it is", made and made["data"]["doc_id"] == CANVAS and made["title"] == "Vend canvas"
              and made["data"]["height"] == 420, str(made))
        page.wait_for_selector(f"{blk(CB)} .cv-view.is-embed .cv-tile", timeout=8000)
        check("...its canvas is drawn in the block, read-only (no toolbar)", page.locator(f"{blk(CB)} .cv-tile").count() == 2
              and page.locator(f"{blk(CB)} .cv-view .rel-toolbar").is_hidden())
        check("...inert until clicked", page.locator(f"{blk(CB)} .blk-embed-host[inert]").count() == 1
              and page.locator(f"{blk(CB)} .blk-embed-shield").is_visible())
        page.hover(f"{blk(CB)} .blk-embed-shield")
        check("...saying 'Click to interact' on hover", page.locator(f"{blk(CB)} .blk-embed-hint").evaluate("e => getComputedStyle(e).opacity") == "1")

        # --- interacting: panning works, editing doesn't, the view is the block's ---
        page.locator(f"{blk(CB)} .blk-embed-shield").click()
        check("a click makes it interactive", page.locator(f"{blk(CB)} .blk-embed.is-active").count() == 1
              and page.locator(f"{blk(CB)} .blk-embed-host[inert]").count() == 0)
        box = page.locator(f"{blk(CB)} .cv-surface").bounding_box()
        tile = page.locator(f"{blk(CB)} .cv-tile").first.bounding_box()
        page.mouse.move(tile["x"] + 20, tile["y"] + 20)
        page.mouse.down()
        page.mouse.move(tile["x"] + 120, tile["y"] + 60, steps=6)
        page.mouse.up()
        page.mouse.move(box["x"] + box["width"] - 30, box["y"] + box["height"] - 30)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] - 130, box["y"] + box["height"] - 80, steps=6)
        page.mouse.up()
        view = settle(lambda: next(iter(e for e in embeds(HOST) if e["id"] == CB))["data"]["view"])
        check("dragging pans, and where it's left is saved in the block", view and {"x", "y", "k"} <= set(view), str(view))
        now = doc(CANVAS)["data"]
        check("...dragging a card moves nothing on the canvas", [(i["x"], i["y"]) for i in now["items"]] == [(i["x"], i["y"]) for i in CANVAS_DATA["items"]])
        check("...and the canvas's own view is unchanged", now.get("view") == CANVAS_DATA.get("view"))
        page.mouse.dblclick(box["x"] + box["width"] - 40, box["y"] + 40)
        page.wait_for_timeout(300)
        check("double-clicking the board adds nothing (no dialog)", page.locator("dialog[open]").count() == 0)
        page.keyboard.press("Escape")
        check("Escape makes it inert again, back on the block", page.locator(f"{blk(CB)} .blk-embed.is-active").count() == 0
              and page.evaluate("document.activeElement.classList.contains('blk-embed-shield')"))
        page.locator(f"{blk(CB)} .blk-embed-shield").click()
        page.mouse.click(5, 500)
        check("...and so does a press outside it", page.locator(f"{blk(CB)} .blk-embed.is-active").count() == 0)
        transform = page.locator(f"{blk(CB)} .rel-stage").evaluate("e => e.style.transform")

        # --- height ---
        page.locator(f"{blk(CB)} .blk-embed-resize").focus()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(700)
        saved(HOST)
        check("the arrow keys on its bottom edge resize it, and the height is saved", embeds(HOST)[0]["data"]["height"] == 460
              and page.locator(f"{blk(CB)} .blk-embed-frame").evaluate("e => e.offsetHeight") == 460)
        handle = page.locator(f"{blk(CB)} .blk-embed-resize").bounding_box()
        page.mouse.move(handle["x"] + handle["width"] / 2, handle["y"] + 5)
        page.mouse.down()
        page.mouse.move(handle["x"] + handle["width"] / 2, handle["y"] - 155, steps=5)
        page.mouse.up()
        saved(HOST)
        check("...and so does dragging it", 290 <= embeds(HOST)[0]["data"]["height"] <= 320, str(embeds(HOST)[0]["data"]["height"]))

        # --- opening the document: its own tab, or full view beside ---
        page.hover(blk(CB))
        page.locator(f"{blk(CB)} .block-own-tab").click()
        page.wait_for_selector(f"{PANE} .cv-view:not(.is-embed)")
        check("↗ opens the canvas as a tab of its own", page.evaluate("worldbuilder.workspace.activeKey()") == f"canvas:{CANVAS}")
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")
        open_card(HOST)
        page.hover(blk(CB))
        page.locator(f"{blk(CB)} .block-more").click()
        check("the menu says Open in full view (not Open in panel)", menu_item("Open in full view").count() == 1 and menu_item("Open in panel").count() == 0)
        menu_item("Open in full view").click()
        page.wait_for_selector(".pane .cv-view:not(.is-embed)")
        check("...which opens it beside the card", page.locator(".pane").count() == 2)
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")

        # --- reopened: the view it was left at ---
        page.evaluate(f"worldbuilder.workspace.closeTab('card:{HOST}')")
        open_card(HOST)
        page.wait_for_selector(f"{blk(CB)} .cv-tile")
        check("reopened, it shows the view it was left at", page.locator(f"{blk(CB)} .rel-stage").evaluate("e => e.style.transform") == transform,
              f"{transform} / {page.locator(f'{blk(CB)} .rel-stage').evaluate('e => e.style.transform')}")

        # --- New timeline: an untitled one, in the card's folder ---
        count_before = 1
        page.locator(f"{PANE} .quick-add-bar [data-kind='embed:timeline']").click()
        page.wait_for_selector(".embed-popover .embed-new")
        page.locator(".embed-popover .embed-new").click()
        made = settle(lambda: len(embeds(HOST)) == 2 and embeds(HOST)[1])
        TB = made["id"] if made else ""
        new_doc = doc(made["data"]["doc_id"]) if made else {}
        check("New timeline makes an untitled timeline and embeds it", made and new_doc.get("kind") == "timeline"
              and new_doc.get("title") == "Untitled timeline" and made["title"] == "Untitled timeline", str(made))
        check("...in the card's folder", new_doc.get("folder_id", "") == card(HOST).get("folder_id", ""))
        page.wait_for_selector(f"{blk(TB)} .tl-view.is-embed")
        # The other timeline, with an entry: read-only.
        api.patch(f"{W}/cards/{HOST}", json={"body": card(HOST)["body"] + [embed_row("t9aaaaaaaa", "timeline", TIMELINE, "Zub timeline")]})
        page.evaluate(f"worldbuilder.store.refreshCard('{HOST}')")
        page.wait_for_selector(blk("t9aaaaaaaa"))
        page.locator(blk("t9aaaaaaaa")).scroll_into_view_if_needed()
        page.wait_for_selector(f"{blk('t9aaaaaaaa')} .tla-item", timeout=8000)
        page.locator(f"{blk('t9aaaaaaaa')} .blk-embed-shield").click()
        page.locator(f"{blk('t9aaaaaaaa')} .tla-item").first.click()
        page.wait_for_timeout(300)
        check("a timeline entry clicked in an embed opens no editor", page.locator("dialog[open], .tla-draft:not([hidden])").count() == 0,
              page.evaluate("[...document.querySelectorAll('dialog[open], .tla-draft:not([hidden])')].map((e) => e.outerHTML.slice(0, 160)).join(' | ')"))
        page.keyboard.press("Escape")

        # --- relation tree and map ---
        api.patch(f"{W}/cards/{HOST}", json={"body": card(HOST)["body"] + [embed_row("g9aaaaaaaa", "tree", TREE, "Plok tree"), embed_row("m9aaaaaaaa", "map", MAP, "Vend map")]})
        page.evaluate(f"worldbuilder.store.refreshCard('{HOST}')")
        page.locator(blk("g9aaaaaaaa")).scroll_into_view_if_needed()
        page.wait_for_selector(f"{blk('g9aaaaaaaa')} .rel-view.is-embed", timeout=8000)
        check("a relation tree is drawn in its block, without its toolbar", page.locator(f"{blk('g9aaaaaaaa')} .rel-view .rel-toolbar").is_hidden())
        page.locator(blk("m9aaaaaaaa")).scroll_into_view_if_needed()
        page.wait_for_selector(f"{blk('m9aaaaaaaa')} .map-view.is-embed .map-canvas", timeout=10000)
        page.wait_for_timeout(600)
        check("a map is drawn in its block, only to look at: no tools, no 'edited elsewhere' notice",
              page.locator(f"{blk('m9aaaaaaaa')} .map-notice").is_hidden() and page.locator(f"{blk('m9aaaaaaaa')} .map-tools").count() in (0,)
              or page.locator(f"{blk('m9aaaaaaaa')} .map-tools").is_hidden())
        page.evaluate(f"worldbuilder.workspace.open('map', '{MAP}', {{ beside: true }})")
        page.wait_for_selector(".pane .map-view:not(.is-embed) .map-canvas")
        page.wait_for_timeout(800)
        check("...and the map opened in a pane still edits (the embed never takes editing)",
              page.locator(".pane .map-view:not(.is-embed).is-view-only").count() == 0)
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")
        page.screenshot(path=str(SHOTS / "cb5-embeds.png"), full_page=True)

        # --- lazy: far down, built only when near; taken down when away ---
        page.evaluate("window.worldbuilderEmbedUnmountMs = 400")
        open_card(LONG)
        page.wait_for_timeout(500)
        far = blk("e9aaaaaaaa")
        check("an embed far down the card isn't built when the card opens", page.locator(f"{far} .cv-view").count() == 0
              and page.locator(f"{far} .blk-embed-placeholder").is_visible())
        page.locator(far).scroll_into_view_if_needed()
        page.wait_for_selector(f"{far} .cv-view .cv-tile", timeout=8000)
        check("...it's built once scrolled near", True)
        page.locator(f"{PANE} .block").first.scroll_into_view_if_needed()
        settle(lambda: page.locator(f"{far} .cv-view").count() == 0, 4000)
        check("...and taken down once away for a while", page.locator(f"{far} .cv-view").count() == 0)
        page.evaluate("delete window.worldbuilderEmbedUnmountMs")

        # --- a document that's gone ---
        open_card(HOST)
        api.delete(f"{W}/documents/{TREE}")
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.wait_for_selector(f"{blk('g9aaaaaaaa')} .blk-embed-missing:not([hidden])")
        check("a deleted document draws 'Missing relation tree'", "Missing relation tree" in page.locator(f"{blk('g9aaaaaaaa')} .blk-embed-missing").inner_text())
        page.locator(f"{blk('g9aaaaaaaa')} .blk-embed-missing button").click()
        saved(HOST)
        check("...with Remove block, which removes it", "g9aaaaaaaa" not in [b["id"] for b in blocks(HOST)])

        # --- copy and paste keeps pointing at the same document ---
        page.hover(blk(CB))
        page.locator(f"{blk(CB)} .block-more").click()
        menu_item("Copy block").click()
        open_card(LONG)
        page.locator(f"{PANE} .quick-add-bar .quick-add-button", has_text="Paste block").click()
        saved(LONG)
        pasted = [b for b in blocks(LONG) if b["kind"] == "embed"]
        check("a pasted embed points at the same document", len(pasted) == 2 and pasted[-1]["data"]["doc_id"] == CANVAS and pasted[-1]["id"] != CB)

        # --- accessibility ---
        open_card(HOST)
        page.locator(f"{blk(CB)} .blk-embed-shield").focus()
        check("no unnamed controls in the embeds", not page.evaluate(UNNAMED, f"{PANE} .card-body-wrap"), str(page.evaluate(UNNAMED, f"{PANE} .card-body-wrap")))
        page.keyboard.press("Enter")
        check("Enter on an inert embed makes it interactive", page.locator(f"{blk(CB)} .blk-embed.is-active").count() == 1)
        page.keyboard.press("Escape")
        for style in (STYLES if ALL_STYLES else ["ember-tide"]):
            page.evaluate(f"document.documentElement.dataset.style = '{style}'; document.dispatchEvent(new CustomEvent('stylechange', {{ detail: {{ style: '{style}' }} }}))")
            page.wait_for_timeout(150)
            page.locator(f"{blk(CB)} .blk-embed-shield").focus()
            bad = page.evaluate(CONTRAST, f"{blk(CB)}")
            if page.locator(f"{PANE} .quick-add-bar [data-kind='embed:canvas']").is_hidden():
                page.locator(f"{PANE} .quick-add-more").click()  # the bar folds what doesn't fit behind More
            page.locator(f"{PANE} .quick-add-bar [data-kind='embed:canvas']").click()
            page.wait_for_selector(".embed-popover")
            bad += page.evaluate(CONTRAST, ".embed-popover")
            check(f"contrast of an embed and its picker in {style}", not bad, str(bad[:4]))
            if ALL_STYLES:
                page.screenshot(path=str(SHOTS / f"cb5-{style}.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)

        check("no page errors", not errors, str(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
