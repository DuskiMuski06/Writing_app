"""Card-blocks Phase 3 in Edge: the block editor (spec 7-11) with text, note, stats
and conversation blocks. Scratch server on 8765; a throwaway world (fixture_world),
deleted at the end. Placeholder strings only.
    cb3_blocks.py <screenshot dir> [--styles]
Ember Tide throughout; --styles also screenshots the blocks and the block menu in
all six styles (once, for this new surface) and runs the contrast probe in each."""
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


def layout(cid):
    """[[kind, ...] per row] of a card's body."""
    return [[b["kind"] for b in r["blocks"]] for r in card(cid)["body"]]


def block_ids(cid):
    return [[b["id"] for b in r["blocks"]] for r in card(cid)["body"]]


def find(cid, bid):
    return next((b for r in card(cid)["body"] for b in r["blocks"] if b["id"] == bid), None)


mk = lambda title, body: api.post(f"{W}/cards", json={"type": "character", "title": title, "body": body}).json()["id"]  # noqa: E731
HOLDER = mk("Holder zub", [fixture_world.text_row("Plok", "zub vend", id="t1aaaaaaaa"), fixture_world.text_row("", "vend plok", id="t2aaaaaaaa")])
SPEAKER = mk("Speaker zub", [])
EMPTY = mk("Empty plok", [])
# A block of a kind this version doesn't know: kept as it is.
api.patch(f"{W}/cards/{SPEAKER}", json={"body": [{"id": "ru1", "widths": [1], "blocks": [
    {"id": "u1aaaaaaaa", "kind": "later-kind", "title": "", "data": {"zub": [1, 2]}, "extra": "plok"}]}]})
UNKNOWN = find(SPEAKER, "u1aaaaaaaa")
assert UNKNOWN["data"] == {"zub": [1, 2]} and UNKNOWN["extra"] == "plok", UNKNOWN

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 1000})
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" and "409" not in m.text else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_card(cid):
            page.evaluate(f"worldbuilder.workspace.open('card', '{cid}')")
            page.wait_for_selector(f"{PANE} .quick-add-bar")

        def saved(cid):
            page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'", timeout=10000)

        blk = lambda bid: f"{PANE} .block[data-id='{bid}']"  # noqa: E731

        def menu_item(label):
            menu = page.locator(".pmenu-popover").last
            return menu.locator(".pmenu-item").filter(has=page.locator(".pmenu-label", has_text=re.compile(f"^{re.escape(label)}$")))

        def open_menu(bid):
            page.hover(blk(bid))
            page.locator(f"{blk(bid)} .block-more").click()
            page.wait_for_selector(".pmenu-popover")

        def bar_kind(kind, scope=PANE):
            """A kind's button on the bar, opening More first when it's folded behind it."""
            button = page.locator(f"{scope} .quick-add-bar [data-kind='{kind}']")
            page.wait_for_timeout(250)  # the bar fits itself just after the card opens (a ResizeObserver)
            if button.is_hidden() and page.locator(f"{scope} .quick-add-more").is_visible():
                page.locator(f"{scope} .quick-add-more").click()
            return button

        # --- existing text blocks, drawn as sections were ---
        open_card(HOLDER)
        check("text blocks are drawn with their text", page.locator(f"{PANE} .block-text .section-body").count() == 2
              and page.locator(f"{blk('t1aaaaaaaa')} .section-body").inner_text() == "zub vend")
        check("a block with no title shows no title bar (show_title false)",
              page.locator(f"{blk('t2aaaaaaaa')} .block-title").is_hidden() and page.locator(f"{blk('t1aaaaaaaa')} .block-title").is_visible())
        bar = f"{PANE} .quick-add-bar"
        names = [n.strip() for n in page.locator(f"{bar} .quick-add-button:not(.quick-add-more)").all_text_contents()]
        check("the quick-add bar: Templates, Paste block, then one button per kind in the spec's order",
              names == ["Templates", "Paste block", "Text", "Media", "Stats", "Map", "Canvas", "Timeline", "Relation tree", "Note", "Conversation"], str(names))
        check("...Paste block is disabled with nothing copied", page.locator(f"{bar} .quick-add-button", has_text="Paste block").is_disabled())
        check("...no 'Get started with' on a card with blocks", page.locator(f"{PANE} .quick-add-start").is_hidden())

        # --- the bar adds a block at the end, focused ---
        bar_kind("note").click()
        saved(HOLDER)
        rows = card(HOLDER)["body"]
        note = rows[-1]["blocks"][0]
        check("Note adds a note block in a new row at the end", layout(HOLDER) == [["text"], ["text"], ["note"]], str(layout(HOLDER)))
        check("...focused, ready to type", page.evaluate("document.activeElement.closest('.block')?.dataset.id") == note["id"])
        page.keyboard.type("plok note")
        saved(HOLDER)
        check("...typing saves its body", find(HOLDER, note["id"])["data"]["body"] == "plok note")
        NOTE = note["id"]

        # --- Add block ▸ Right ▸ Stats: side by side ---
        open_menu(NOTE)
        check("the block menu lists Open in panel, Add block, moves, title bar, title size, tone, copy, paste, delete",
              all(menu_item(x).count() == 1 for x in ["Open in panel", "Add block", "Move up", "Move down", "Hide title bar", "Title size", "Tone", "Copy block", "Paste block", "Delete block"]))
        check("...Delete block is in the danger colour", "is-danger" in (menu_item("Delete block").get_attribute("class") or ""))
        menu_item("Add block").click()
        menu_item("Right").click()
        menu_item("Stats").click()
        saved(HOLDER)
        check("Add block ▸ Right ▸ Stats puts a stats block beside the note", layout(HOLDER)[-1] == ["note", "stats"], str(layout(HOLDER)))
        STATS = block_ids(HOLDER)[-1][1]
        widths = card(HOLDER)["body"][-1]["widths"]
        check("...the row's widths are even", abs(widths[0] - 0.5) < 0.01 and abs(sum(widths) - 1) < 0.001, str(widths))
        top = lambda bid: page.locator(blk(bid)).bounding_box()["y"]  # noqa: E731
        check("...drawn side by side", abs(top(NOTE) - top(STATS)) < 2)

        # --- resizing ---
        divider = page.locator(f"{PANE} .body-row.is-shared .block-divider").first
        check("a divider between them is a focusable separator with a value",
              divider.get_attribute("role") == "separator" and divider.get_attribute("aria-valuenow") == "50")
        divider.focus()
        page.keyboard.press("ArrowRight")
        saved(HOLDER)
        widths = card(HOLDER)["body"][-1]["widths"]
        check("ArrowRight on it widens the left block by 5%", abs(widths[0] - 0.55) < 0.002, str(widths))
        box = divider.bounding_box()
        row_box = page.locator(f"{PANE} .body-row.is-shared").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 20)
        page.mouse.down()
        page.mouse.move(row_box["x"] + row_box["width"] * 0.35, box["y"] + 20, steps=6)
        page.mouse.up()
        saved(HOLDER)
        widths = card(HOLDER)["body"][-1]["widths"]
        check("dragging it near a third snaps to 1/3", abs(widths[0] - 1 / 3) < 0.002, str(widths))
        divider.dblclick()
        saved(HOLDER)
        widths = card(HOLDER)["body"][-1]["widths"]
        check("double-clicking evens them", abs(widths[0] - 0.5) < 0.002, str(widths))

        # --- a full row ---
        open_menu(STATS)
        menu_item("Add block").click()
        menu_item("Left").click()
        menu_item("Conversation").click()
        saved(HOLDER)
        check("a third block joins the row", layout(HOLDER)[-1] == ["note", "conversation", "stats"], str(layout(HOLDER)))
        CONV = block_ids(HOLDER)[-1][1]
        open_menu(STATS)
        menu_item("Add block").click()
        right = menu_item("Right")
        check("with 3 in the row, Left and Right are disabled and say why",
              right.get_attribute("aria-disabled") == "true" and "A row holds up to 3 blocks" in right.inner_text()
              and menu_item("Left").get_attribute("aria-disabled") == "true")
        check("...Above and Below are still offered", menu_item("Above").get_attribute("aria-disabled") is None)
        page.screenshot(path=str(SHOTS / "cb3-add-block-menu.png"))
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        check("Escape closes the menus one by one", page.locator(".pmenu-popover").count() == 0)

        # --- moving: keyboard, menu, drag ---
        handle = page.locator(f"{blk(CONV)} .block-handle")
        handle.focus()
        page.keyboard.press("Alt+ArrowUp")
        saved(HOLDER)
        check("Alt+↑ on a block sharing its row moves it into its own row above",
              layout(HOLDER) == [["text"], ["text"], ["conversation"], ["note", "stats"]], str(layout(HOLDER)))
        check("...focus stays on its handle", page.evaluate(f"document.activeElement === document.querySelector(\"{blk(CONV)} .block-handle\")"))
        page.keyboard.press("Alt+ArrowUp")
        saved(HOLDER)
        check("Alt+↑ again: alone in its row, the rows swap", layout(HOLDER) == [["text"], ["conversation"], ["text"], ["note", "stats"]], str(layout(HOLDER)))
        open_menu(CONV)
        menu_item("Move down").click()
        saved(HOLDER)
        check("the menu's Move down moves it back", layout(HOLDER) == [["text"], ["text"], ["conversation"], ["note", "stats"]], str(layout(HOLDER)))
        # Drag the first text block onto the conversation's right edge.
        page.hover(blk("t1aaaaaaaa"))
        hb = page.locator(f"{blk('t1aaaaaaaa')} .block-handle").bounding_box()
        target = page.locator(blk(CONV)).bounding_box()
        page.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2)
        page.mouse.down()
        page.mouse.move(target["x"] + target["width"] - 6, target["y"] + target["height"] / 2, steps=10)
        check("dragging shows a drop line", page.locator(f"{PANE} .block-drop").is_visible()
              and "is-vertical" in (page.locator(f"{PANE} .block-drop").get_attribute("class") or ""))
        page.screenshot(path=str(SHOTS / "cb3-drag.png"))
        page.mouse.up()
        saved(HOLDER)
        check("dropping on a block's right edge puts it beside that block",
              block_ids(HOLDER)[1] == [CONV, "t1aaaaaaaa"], str(block_ids(HOLDER)))
        check("...a click doesn't follow the drag (no menu)", page.locator(".pmenu-popover").count() == 0)

        # --- title bar, title size, collapse, tone ---
        open_menu(NOTE)
        menu_item("Hide title bar").click()
        saved(HOLDER)
        check("Hide title bar hides it", find(HOLDER, NOTE)["show_title"] is False and page.locator(f"{blk(NOTE)} .block-title").is_hidden())
        page.hover(blk(NOTE))
        check("...its tools still show on hover", page.locator(f"{blk(NOTE)} .block-more").is_visible())
        open_menu(NOTE)
        menu_item("Show title bar").click()
        saved(HOLDER)
        check("Show title bar brings it back", find(HOLDER, NOTE)["show_title"] is True)
        open_menu(NOTE)
        menu_item("Title size").click()
        check("Title size ▸ ticks the current size (Heading 2)", menu_item("Heading 2").get_attribute("aria-checked") == "true")
        menu_item("Heading 1").click()
        saved(HOLDER)
        check("...Heading 1 saves size 1", find(HOLDER, NOTE)["title_size"] == 1 and "title-size-1" in page.locator(blk(NOTE)).get_attribute("class"))
        open_menu(NOTE)
        menu_item("Tone").click()
        menu_item("Tone 3").click()
        saved(HOLDER)
        check("a note's Tone ▸ Tone 3 saves it and tints the note",
              find(HOLDER, NOTE)["data"]["tone"] == "tone-3" and "has-tone" in page.locator(blk(NOTE)).get_attribute("class"))
        page.hover(blk(NOTE))
        page.locator(f"{blk(NOTE)} .block-fold").click()
        saved(HOLDER)
        check("the chevron collapses the block", find(HOLDER, NOTE)["collapsed"] is True and page.locator(f"{blk(NOTE)} .block-content").is_hidden())
        check("...and says so", page.locator(f"{blk(NOTE)} .block-fold").get_attribute("aria-expanded") == "false")
        page.locator(f"{blk(NOTE)} .block-fold").click()
        saved(HOLDER)
        check("...and expands it again", find(HOLDER, NOTE)["collapsed"] is False)
        page.locator(f"{blk(NOTE)} .section-heading-text").click()
        page.keyboard.type("Zub title")
        saved(HOLDER)
        check("a block's title is editable", find(HOLDER, NOTE)["title"] == "Zub title")

        # --- stats ---
        st = blk(STATS)
        page.locator(f"{st} .blk-stat-label").first.fill("Zub")
        page.locator(f"{st} .blk-stat-value").first.fill("3")
        page.locator(f"{st} .blk-stat-max").first.fill("4")
        saved(HOLDER)
        rows = find(HOLDER, STATS)["data"]["rows"]
        check("stats: label, value and max save", rows[0]["label"] == "Zub" and rows[0]["value"] == "3" and rows[0]["max"] == 4, str(rows))
        bar_el = page.locator(f"{st} .blk-bar").first
        check("...a numeric max draws a bar of value/max", bar_el.is_visible() and bar_el.get_attribute("aria-valuenow") == "3"
              and abs(page.locator(f"{st} .blk-bar-fill").first.bounding_box()["width"] / bar_el.bounding_box()["width"] - 0.75) < 0.03)
        page.locator(f"{st} .blk-stat-value").first.press("Enter")
        page.keyboard.type("Plok")
        saved(HOLDER)
        rows = find(HOLDER, STATS)["data"]["rows"]
        check("...Enter in a value adds the next row, focused on its label", [r["label"] for r in rows] == ["Zub", "Plok"], str(rows))
        page.locator(f"{st} .blk-item-handle").nth(1).focus()
        page.keyboard.press("Alt+ArrowUp")
        saved(HOLDER)
        check("...Alt+↑ on a row's handle reorders", [r["label"] for r in find(HOLDER, STATS)["data"]["rows"]] == ["Plok", "Zub"])
        page.hover(f"{st} tbody tr >> nth=0")
        page.locator(f"{st} .blk-item-x").first.click()
        saved(HOLDER)
        check("...× removes a row", [r["label"] for r in find(HOLDER, STATS)["data"]["rows"]] == ["Zub"])

        # --- conversation ---
        cv = blk(CONV)
        page.locator(f"{cv} .blk-speaker").first.click()
        page.wait_for_selector(".picker-popover")
        page.keyboard.type("Speaker")
        page.keyboard.press("Enter")
        page.locator(f"{cv} .blk-line-text").first.click()
        page.keyboard.type("zub line")
        saved(HOLDER)
        line = find(HOLDER, CONV)["data"]["lines"][0]
        check("conversation: a card speaker, picked like a reference", line["speaker_card_id"] == SPEAKER and line["text"] == "zub line", str(line))
        check("...drawn as the card's chip", "Speaker zub" in page.locator(f"{cv} .blk-speaker.is-card").first.inner_text())
        page.keyboard.press("Enter")
        page.keyboard.type("plok line")
        saved(HOLDER)
        lines = find(HOLDER, CONV)["data"]["lines"]
        check("...Enter adds the next line", len(lines) == 2 and lines[1]["text"] == "plok line", str(lines))
        page.locator(f"{cv} .blk-speaker").nth(1).click()
        page.wait_for_selector(".picker-popover")
        page.keyboard.type("Vend")
        page.locator(".picker-popover .picker-row", has_text="Use “Vend” as the name").click()
        saved(HOLDER)
        check("...or a name typed in", find(HOLDER, CONV)["data"]["lines"][1]["speaker_name"] == "Vend")
        page.locator(f"{cv} .blk-line-text").nth(1).click()
        page.keyboard.press("End")
        page.keyboard.press("Enter")
        page.keyboard.type("vend line")
        saved(HOLDER)
        lines = find(HOLDER, CONV)["data"]["lines"]
        check("...Enter gives the next line the other speaker of the last two", len(lines) == 3 and lines[2]["speaker_card_id"] == SPEAKER, str(lines))
        page.keyboard.press("Shift+Enter")
        page.keyboard.type("zub")
        saved(HOLDER)
        check("...Shift+Enter is a line break in the same line", find(HOLDER, CONV)["data"]["lines"][2]["text"] == "vend line\nzub")
        page.screenshot(path=str(SHOTS / "cb3-blocks.png"), full_page=True)

        # --- copy and paste ---
        open_menu(STATS)
        menu_item("Copy block").click()
        check("Copy block makes Paste block available", page.locator(f"{bar} .quick-add-button", has_text="Paste block").is_enabled())
        clip = page.evaluate("navigator.clipboard.readText()")
        check("...the system clipboard has its text", "Zub" in clip and "3" in clip, clip)
        open_card(EMPTY)
        check("an empty card shows 'Get started with' above the bar", page.locator(f"{PANE} .quick-add-start").is_visible()
              and page.locator(f"{PANE} .quick-add-start").inner_text().strip().lower() == "get started with")
        page.locator(f"{PANE} .quick-add-bar .quick-add-button", has_text="Paste block").click()
        saved(EMPTY)
        pasted = card(EMPTY)["body"][0]["blocks"][0]
        check("pasting into another card copies it with new ids", pasted["kind"] == "stats" and pasted["id"] != STATS
              and pasted["data"]["rows"][0]["label"] == "Zub" and pasted["data"]["rows"][0]["id"] != find(HOLDER, STATS)["data"]["rows"][0]["id"])
        page.locator(f"{blk(pasted['id'])} .block-handle").focus()
        page.keyboard.press("Control+c")
        page.keyboard.press("Control+v")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{EMPTY}').card.body.length === 2", timeout=5000)
        saved(EMPTY)
        check("Ctrl+C / Ctrl+V on a handle copy and paste below it", layout(EMPTY) == [["stats"], ["stats"]], str(layout(EMPTY)))

        # --- delete and undo ---
        open_card(HOLDER)
        before = block_ids(HOLDER)
        page.hover(blk(STATS))
        page.locator(f"{blk(STATS)} .block-delete").click()
        saved(HOLDER)
        check("delete happens at once", find(HOLDER, STATS) is None)
        check("...and offers Undo", "Undo" in page.locator(".toast").last.inner_text())
        page.keyboard.press("Alt+z")
        saved(HOLDER)
        check("Alt+Z puts it back where it was, in its row", block_ids(HOLDER) == before, f"{before} / {block_ids(HOLDER)}")

        # --- Open in panel: a block beside, edited live in both ---
        open_menu(NOTE)
        menu_item("Open in panel").click()
        page.wait_for_selector(".pane .block-view .block")
        check("Open in panel opens the block in a pane beside", page.locator(".pane").count() == 2
              and page.locator(f".pane .block-view .block[data-id='{NOTE}']").count() == 1)
        single = page.locator(f".pane .block-view .block[data-id='{NOTE}'] .section-body")
        single.click()
        page.keyboard.press("End")
        page.keyboard.type(" vend")
        page.wait_for_function(f"document.querySelector(\".card-view:not(.block-view) .block[data-id='{NOTE}'] .section-body\").textContent.endsWith('vend')", timeout=3000)
        check("typing there shows in the card's pane at once", True)
        saved(HOLDER)
        check("...and saves", find(HOLDER, NOTE)["data"]["body"] == "plok note vend")
        check("...the pane's tab names the block and its card", "Zub title" in page.locator(".pane.is-active .pane-title-text").inner_text()
              and "Holder zub" in page.locator(".pane.is-active .pane-title-text").inner_text(), page.locator(".pane.is-active .pane-title-text").inner_text())
        page.screenshot(path=str(SHOTS / "cb3-open-in-panel.png"))
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")

        # --- a kind this version doesn't know ---
        open_card(SPEAKER)
        check("an unknown block draws as 'Unknown block'", "Unknown block" in page.locator(f"{blk('u1aaaaaaaa')}").inner_text())
        bar_kind("text").click()
        page.keyboard.type("zub")
        saved(SPEAKER)
        kept = find(SPEAKER, "u1aaaaaaaa")
        check("...and is kept exactly through other edits", kept == UNKNOWN, str(kept))
        check("...a new text block focuses its title", find(SPEAKER, block_ids(SPEAKER)[-1][0])["title"] == "zub")

        # --- accessibility ---
        open_card(HOLDER)
        check("no unnamed controls in the body and the bar", not page.evaluate(UNNAMED, f"{PANE} .card-body-wrap"), str(page.evaluate(UNNAMED, f"{PANE} .card-body-wrap")))
        open_menu(NOTE)
        menu_item("Add block").click()
        check("the menus are named menus of menu items",
              page.locator(".pmenu-popover [role=menu][aria-label]").count() == 2 and not page.evaluate(UNNAMED, ".pmenu-popover"))
        page.keyboard.press("ArrowLeft")
        check("← in a submenu goes back to its row", page.locator(".pmenu-popover").count() == 1
              and page.evaluate("document.activeElement.textContent.includes('Add block')"))
        page.keyboard.press("Escape")
        check("Escape closes the menu and returns to ⋮", page.evaluate("document.activeElement.classList.contains('block-more')"))

        for style in (STYLES if ALL_STYLES else ["ember-tide"]):
            page.evaluate(f"document.documentElement.dataset.style = '{style}'; document.dispatchEvent(new CustomEvent('stylechange', {{ detail: {{ style: '{style}' }} }}))")
            page.wait_for_timeout(150)
            page.locator(f"{blk(STATS)} .blk-stat-label").first.focus()  # tools and handles showing
            bad = page.evaluate(CONTRAST, f"{PANE} .card-body-wrap")
            open_menu(NOTE)
            bad += page.evaluate(CONTRAST, ".pmenu-popover")
            check(f"contrast of the blocks and the block menu in {style}", not bad, str(bad[:4]))
            if ALL_STYLES:
                page.screenshot(path=str(SHOTS / f"cb3-{style}.png"))
            page.keyboard.press("Escape")

        # --- narrow: rows stack; the bar folds into More ---
        page.set_viewport_size({"width": 760, "height": 1000})
        page.wait_for_timeout(300)
        check("under 640px of body, a shared row stacks", top(NOTE) < top(STATS) - 20)
        more = page.locator(f"{PANE} .quick-add-more")
        page.evaluate(f"document.querySelector('{PANE} .card-body').style.width = '300px'")
        page.wait_for_timeout(300)
        check("buttons that don't fit go behind More", more.is_visible() and page.locator(f"{PANE} .quick-add-button[data-overflow]").count() >= 1)
        more.click()
        page.wait_for_timeout(100)
        check("...More shows them all on two lines", page.locator(f"{PANE} .quick-add-button[data-kind]:visible").count() == 9
              and more.get_attribute("aria-expanded") == "true")
        page.screenshot(path=str(SHOTS / "cb3-narrow.png"))
        more.click()
        check("...and Fewer folds them again", more.get_attribute("aria-expanded") == "false")

        check("no page errors", not errors, str(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
