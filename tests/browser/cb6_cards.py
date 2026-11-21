"""Card-blocks Phase 6 in Edge: templates (spec 14), the old title offered as an
alias (15) and the sticky card header (16). Scratch server on 8765; a throwaway
world (fixture_world), deleted at the end. Placeholder strings only.
    cb6_cards.py <screenshot dir> [--styles]
Ember Tide throughout; --styles also checks contrast and screenshots the new
surfaces in all six styles (once)."""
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


def kinds(cid):
    return [b["kind"] for r in card(cid)["body"] for b in r["blocks"]]


def templates():
    return api.get(f"{W}/workspace").json()["templates"]


mk = lambda title, body, **rest: api.post(f"{W}/cards", json={"type": "character", "title": title, "body": body, **rest}).json()["id"]  # noqa: E731
SOURCE = mk("Source zub", [fixture_world.text_row("Plok heading", "zub vend"),
                           {"id": "rn1", "widths": [1], "blocks": [{"id": "n1aaaaaaaa", "kind": "note", "title": "Vend note", "show_title": True,
                            "title_size": 2, "collapsed": False, "data": {"body": "plok", "tone": "tone-2"}}]}])
TARGET = mk("Target plok", [fixture_world.text_row("", "mine zub")])
EMPTY = mk("Empty vend", [])
EMPTY2 = mk("Empty zub", [])
RENAMED = mk("Oldname plok", [fixture_world.text_row("", "zub")])
TAGGED = mk("Tagged vend", [], tags=["Oldname plok"])
UNTITLED = mk("Untitled character", [fixture_world.text_row("", "zub")])
LONG = mk("Long plok", [fixture_world.text_row(f"Zub {n}", "vend plok\n" * 10) for n in range(12)])

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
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

        def settle(test, timeout=8000):
            end = page.evaluate("Date.now()") + timeout
            while True:
                value = test()
                if value or page.evaluate("Date.now()") > end:
                    return value
                page.wait_for_timeout(150)

        def pmenu_item(label):
            return page.locator(".pmenu-popover").last.locator(".pmenu-item").filter(
                has=page.locator(".pmenu-label", has_text=re.compile(f"^{re.escape(label)}$")))

        # --- Save as template… from the card's ⋯ menu ---
        open_card(SOURCE)
        page.locator(f"{PANE} .pane-bar [aria-label='More actions']").click()
        page.locator("[role=menu] [role=menuitem]", has_text="Save as template…").click()
        page.wait_for_selector("dialog[open] input[name=name]")
        check("Save as template asks for a name (empty) and the type, the card's preselected",
              page.locator("dialog[open] input[name=name]").input_value() == ""
              and page.locator("dialog[open] select[name=type_id]").input_value() == card(SOURCE)["type"]
              and "Any type" in page.locator("dialog[open] select[name=type_id]").inner_text())
        page.fill("dialog[open] input[name=name]", "Zub layout")
        page.keyboard.press("Enter")
        saved_list = settle(lambda: templates())
        check("...and saves it, structure only", len(saved_list) == 1 and saved_list[0]["name"] == "Zub layout"
              and [b["data"] for r in saved_list[0]["body"] for b in r["blocks"]] == [{"body": ""}, {"body": "", "tone": "tone-2"}], str(saved_list))

        # --- Templates on the bar: this type's, then Manage ---
        open_card(TARGET)
        page.locator(f"{PANE} .quick-add-templates").click()
        page.wait_for_selector(".pmenu-popover")
        check("the bar's Templates lists this type's templates and Manage templates…",
              pmenu_item("Zub layout").count() == 1 and pmenu_item("Manage templates…").count() == 1)
        pmenu_item("Zub layout").click()
        after = settle(lambda: kinds(TARGET) == ["text", "text", "note"] and kinds(TARGET))
        check("applying adds its rows after the card's own", after == ["text", "text", "note"], str(kinds(TARGET)))
        check("...the card's own text untouched", card(TARGET)["body"][0]["blocks"][0]["data"]["body"] == "mine zub")
        page.wait_for_selector(f"{PANE} .block-note")
        check("...and offers Undo", "Undo" in page.locator(".toast").last.inner_text())
        page.keyboard.press("Alt+z")
        back = settle(lambda: kinds(TARGET) == ["text"])
        page.wait_for_function(f"!document.querySelector('{PANE} .block-note')", timeout=5000)
        check("Undo takes it back in one step", back and page.locator(f"{PANE} .block-note").count() == 0, str(kinds(TARGET)))

        # --- an empty card: Get started with, the guided row ---
        open_card(EMPTY)
        guided = f"{PANE} .guided-templates"
        check("an empty card shows Get started with and a button per template, then Freeform",
              page.locator(f"{PANE} .quick-add-start").is_visible() and page.locator(f"{guided} .guided-button").all_inner_texts() == ["Zub layout", "Freeform"])
        page.locator(f"{guided} .guided-button", has_text="Zub layout").click()
        check("a guided template fills the card", settle(lambda: kinds(EMPTY) == ["text", "note"]) is not None and kinds(EMPTY) == ["text", "note"])
        page.wait_for_timeout(300)
        check("...and the guided row goes", page.locator(guided).is_hidden())
        open_card(EMPTY2)
        page.locator(f"{guided} .guided-button", has_text="Freeform").click()
        saved(EMPTY2)
        check("Freeform closes the row and starts a text block, focused", page.locator(guided).is_hidden() and kinds(EMPTY2) == ["text"]
              and page.evaluate("Boolean(document.activeElement.closest('.block-text'))"))
        page.screenshot(path=str(SHOTS / "cb6-templates.png"))

        # --- Manage templates: rename, Use for new cards, delete ---
        open_card(TARGET)
        page.locator(f"{PANE} .quick-add-templates").click()
        pmenu_item("Manage templates…").click()
        page.wait_for_selector("dialog.template-manager[open] .tm-row")
        name = page.locator("dialog.template-manager .tm-name").first
        name.fill("Plok layout")
        name.press("Tab")
        check("renaming in Manage templates saves", settle(lambda: templates()[0]["name"] == "Plok layout"))
        page.locator("dialog.template-manager .tm-new input").check()
        check("Use for new cards saves", settle(lambda: templates()[0]["use_for_new"]))
        made = mk("Made zub", [fixture_world.text_row()])
        check("...and a new card of the type starts with it", kinds(made) == ["text", "note"] and card(made)["body"][0]["blocks"][0]["title"] == "Plok heading")
        page.screenshot(path=str(SHOTS / "cb6-manage.png"))
        page.locator("dialog.template-manager .tm-delete").first.click()
        page.locator("dialog[open] .button", has_text="Delete").last.click()
        check("Delete removes it (after asking)", settle(lambda: templates() == []) == [] or templates() == [])
        page.locator("dialog.template-manager .button.primary", has_text="Done").click()

        # --- the old title, offered as an alias ---
        open_card(RENAMED)
        title = page.locator(f"{PANE} .card-title-text")
        title.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("Newname plok")
        saved(RENAMED)
        offer = page.locator(f"{PANE} .alias-offer")
        offer.wait_for(state="visible", timeout=6000)
        check("after a rename settles, '+ old title' is offered after the aliases", "Oldname plok" in offer.inner_text()
              and offer.get_attribute("title") == "Add as alias")
        tag_offer = page.locator(".toast").filter(has_text="tagged “Oldname plok”")
        check("...beside the existing offer to update the tag that named the card", tag_offer.count() == 1)
        offer.click()
        saved(RENAMED)
        check("clicking it adds the old title as an alias, and it goes", card(RENAMED)["aliases"] == ["Oldname plok"] and offer.is_hidden())
        check("...and the tag offer it made unnecessary goes too", tag_offer.count() == 0)
        # The next title edit takes it away.
        title.click()
        page.keyboard.press("End")
        page.keyboard.type(" zub")
        saved(RENAMED)
        offer.wait_for(state="visible", timeout=6000)
        title.click()
        page.keyboard.press("End")
        page.keyboard.type("x")
        check("...the next title edit takes the offer away", offer.is_hidden())
        saved(RENAMED)
        open_card(UNTITLED)
        page.locator(f"{PANE} .card-title-text").click()
        page.keyboard.press("Control+a")
        page.keyboard.type("Named vend")
        saved(UNTITLED)
        page.wait_for_timeout(1800)
        check("a default 'Untitled…' name is never offered", page.locator(f"{PANE} .alias-offer").is_hidden(),
              page.locator(f"{PANE} .alias-offer").inner_text() + " / " + card(UNTITLED)["title"])

        # --- the sticky header ---
        open_card(LONG)
        bar = f"{PANE} .pane-bar"
        height = page.locator(bar).evaluate("e => e.offsetHeight")
        check("the header isn't shown while the title is in view", page.locator(f"{bar} .pane-sticky").is_hidden())
        page.locator(f"{PANE} .pane-scroll, {PANE} [role=tabpanel]").first.evaluate("e => e.scrollTo(0, 900)")
        page.wait_for_selector(f"{bar} .pane-sticky:not([hidden])", timeout=3000)
        sticky = page.locator(f"{bar} .pane-sticky")
        check("scrolled past the title, the pane's bar shows the card's type icon and title", "Long plok" in sticky.inner_text()
              and page.locator(f"{bar} .pane-sticky .pane-sticky-icon .icon").count() == 1)
        check("...the bar keeps its height", page.locator(bar).evaluate("e => e.offsetHeight") == height)
        page.screenshot(path=str(SHOTS / "cb6-sticky.png"))
        sticky.click()
        page.wait_for_function(f"document.querySelector('{PANE} .pane-bar .pane-sticky').hidden", timeout=3000)
        check("...clicking it goes back to the top", page.locator(f"{PANE} .pane-scroll, {PANE} [role=tabpanel]").first.evaluate("e => e.scrollTop") < 5)

        # --- accessibility and styles ---
        open_card(EMPTY2)
        page.evaluate(f"worldbuilder.store.refreshWorld()")
        check("no unnamed controls on the card", not page.evaluate(UNNAMED, PANE), str(page.evaluate(UNNAMED, PANE)))
        api.post(f"{W}/templates", json={"card_id": SOURCE, "name": "Vend layout", "type_id": card(SOURCE)["type"]})
        page.evaluate("worldbuilder.store.refreshWorld()")
        open_card(mk("Fresh plok", [], use_template=False))
        page.wait_for_selector(f"{PANE} .guided-templates:not([hidden])")
        for style in (STYLES if ALL_STYLES else ["ember-tide"]):
            page.evaluate(f"document.documentElement.dataset.style = '{style}'; document.dispatchEvent(new CustomEvent('stylechange', {{ detail: {{ style: '{style}' }} }}))")
            page.wait_for_timeout(150)
            bad = page.evaluate(CONTRAST, f"{PANE} .quick-add")
            page.locator(f"{PANE} .quick-add-templates").click()
            bad += page.evaluate(CONTRAST, ".pmenu-popover")
            pmenu_item("Manage templates…").click()
            page.wait_for_selector("dialog.template-manager[open]")
            bad += page.evaluate(CONTRAST, "dialog.template-manager")
            check(f"contrast of the guided row, the Templates menu and Manage templates in {style}", not bad, str(bad[:4]))
            if ALL_STYLES:
                page.screenshot(path=str(SHOTS / f"cb6-{style}.png"))
            page.locator("dialog.template-manager .button.primary", has_text="Done").click()
            page.wait_for_selector("dialog.template-manager", state="detached")

        check("no page errors", not errors, str(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
