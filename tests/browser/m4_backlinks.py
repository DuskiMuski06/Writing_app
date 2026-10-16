"""M4 in Edge: backlinks both ways, Ctrl+K over chapters, and renames. A card's
"Written in chapters" (separate from the plan's "Appears in"), its snippets
opening the chapter at that place with a brief outline (still, with less motion
asked for); a chapter's "Mentions here" (Linked / By name, Previous and Next,
Open beside) and "Linked from" (chapters and planner notes); Ctrl+K finding
chapter text and opening it there; a card renamed in its pane and a chapter
renamed in the planner offering "Update links" (asked with the count, the words
kept, one Undo), never changing the text on their own; names and contrast in all
four styles. Against the scratch server on 8765 (a copy of the data, never the
real one), in the frozen fixture world, removed at the end. Synthetic filler only.

Usage: m4_backlinks.py"""
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, type_="character", **extra):
    made = api.post(f"{W}/cards", json={"type": type_, "title": title}).json()
    if extra:
        made = api.patch(f"{W}/cards/{made['id']}", json=extra).json()
    return made["id"]


varn = card("Varn", aliases=["Old Man"])
kel = card("Kel", "place")
plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
c1, c2, c3 = [api.post(f"{W}/documents/{plan}/chapters", json={"title": t}).json()["chapter_id"] for t in ("The Crossing", "Two", "Three")]
api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": c1, "title": "A scene", "cards": [varn]})
api.patch(f"{W}/documents/{plan}/chapters/{c3}", json={"note": "Echo [[The Crossing]] here."})
TEXTS = {
    c1: "Varn walked to the lighthouse. varn lower.\nThe Old Man waited by [[Kel]].\nThen [[Varn|he]] left.",
    c2: "Back at [[The Crossing]] with [[Varn]].",
    c3: "Nothing here.",
}
for chapter, text in TEXTS.items():
    api.put(f"{W}/documents/{plan}/chapters/{chapter}/text", json={"text": text, "base_revision": 0})
PANE = ".pane.is-active"
EDITOR = f"{PANE} .ms-text"


def text_of(chapter):
    return api.get(f"{W}/documents/{plan}/chapters/{chapter}/text").json()["text"]


def until(page, test, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if test():
            return True
        page.wait_for_timeout(150)
    return False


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
        selected = lambda: page.evaluate("getSelection().toString()")  # noqa: E731

        def open_card(card_id):
            page.evaluate(f"worldbuilder.workspace.open('card', '{card_id}', {{focus: true}})")
            page.wait_for_selector(f"{PANE} .card-title-text")

        def open_chapter(chapter):
            page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{chapter}', {{focus: true}})")
            page.wait_for_function(f"document.querySelector('{EDITOR}')?.children.length > 0")
            page.wait_for_timeout(900)

        # --- a card: Written in chapters ---
        open_card(varn)
        written = page.locator(f"{PANE} .backlinks.written")
        written.wait_for(timeout=6000)
        heading = written.locator("h3").text_content()  # shown in capitals by the style
        check("a card lists where it's written: 4 times in 2 chapters", heading == "Written in chapters (4 times in 2 chapters)", heading)
        first = written.locator(".mt-row").first.inner_text()
        check("...by chapter, with the count split into links and names (as spelled: not “varn”)",
              "A plan · Chapter 1: The Crossing" in first and "3 times (1 link, 2 by name)" in first, first)
        check("...kept apart from the plan's “Appears in”",
              page.locator(f"{PANE} .backlinks.appears").is_visible() and page.locator(f"{PANE} .backlinks.appears .ap-plan").count() == 1)
        check("names and contrast in Written in chapters", not page.evaluate(UNNAMED, f"{PANE} .backlinks.written")
              and not page.evaluate(CONTRAST, f"{PANE} .backlinks.written"), str(page.evaluate(CONTRAST, f"{PANE} .backlinks.written")))
        written.locator(".wr-snippet").nth(1).click()  # "Old Man", the second place in chapter 1
        page.wait_for_function(f"document.querySelector('{PANE} .ms-title')?.textContent === 'Chapter 1: The Crossing'")
        check("a snippet opens the chapter at that place, selected", until(page, lambda: selected() == "Old Man"), selected())
        flash = page.locator(f"{PANE} .ms-flash")
        check("...the line outlined for a moment, then not", flash.count() == 1 and until(page, lambda: flash.count() == 0, 4))
        page.emulate_media(reduced_motion="reduce")
        open_card(varn)
        written.locator(".wr-snippet").first.click()
        page.wait_for_selector(f"{PANE} .ms-flash")
        check("...with less motion asked for, the outline is still (no animation)",
              page.evaluate(f"getComputedStyle(document.querySelector('{PANE} .ms-flash')).animationName") == "none" and selected() == "Varn")
        page.emulate_media(reduced_motion="no-preference")

        # --- a chapter: Mentions here ---
        open_chapter(c1)
        mentions = page.locator(f"{PANE} .ms-mentions")
        summary = mentions.locator(".ms-links-summary").inner_text()
        check("Mentions here: the cards by count, links and names apart", summary == "2 cards: 2 links, 2 by name", summary)
        def listed(n):
            rows = mentions.locator(".ms-mentions-list").nth(n).locator(".ms-mention-row")
            return list(zip(rows.locator(".ms-mention-name").all_inner_texts(), rows.locator(".ms-link-count").all_inner_texts()))
        linked, named = listed(0), listed(1)
        check("...Linked: Kel and Varn once each; By name: Varn twice",
              linked == [("Kel", "1×"), ("Varn", "1×")] and named == [("Varn", "2×")], f"{linked} {named}")
        page.locator(f"{EDITOR} > div").first.click()
        page.keyboard.press("Control+Home")
        nxt = mentions.get_by_role("button", name="Next use of the name Varn")
        prev = mentions.get_by_role("button", name="Previous use of the name Varn")
        seen = []
        for _ in range(3):
            nxt.click()
            seen.append(selected())
        prev.click()
        seen.append(selected())
        check("...Next goes through the uses in order, round to the first; Previous goes back",
              seen == ["Varn", "Old Man", "Varn", "Old Man"], str(seen))
        mentions.get_by_role("button", name="Next link to Varn").click()
        check("...links too", selected() == "[[Varn|he]]", selected())
        mentions.get_by_role("button", name="Open Kel beside").click()
        page.wait_for_function("worldbuilder.workspace.panes.length === 2")
        check("...Open beside opens the card beside", any(p["tabKey"] == f"card:{kel}" for p in page.evaluate(
            "worldbuilder.workspace.panes.map((p) => ({ tabKey: p.tabKey }))")))
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.panes.find((p) => p.tabKey?.startsWith('card:')))")

        # --- Linked from ---
        open_chapter(c1)
        linked_from = page.locator(f"{PANE} .ms-linked-from")
        rows = linked_from.locator(".ms-link-row").all_inner_texts()
        check("Linked from: the chapter that links here, and the planner note that does",
              len(rows) == 2 and "Chapter 2: Two" in rows[0] and "1 link" in rows[0] and "Chapter 3: Three (chapter note)" in rows[1], str(rows))
        linked_from.locator(".ms-link-jump").first.click()
        page.wait_for_function(f"document.querySelector('{PANE} .ms-title')?.textContent === 'Chapter 2: Two'")
        check("...a chapter there opens at its link", until(page, lambda: selected() == "[[The Crossing]]"), selected())
        page.locator(f"{EDITOR} > div").last.click()
        page.keyboard.press("End")
        page.keyboard.type(" [[The Crossing|again]]")
        check("typed in chapter 2: saved", until(page, lambda: text_of(c2).endswith("[[The Crossing|again]]")))
        open_chapter(c1)
        check("...and chapter 1 counts it", until(page, lambda: "2 links" in linked_from.locator(".ms-link-row").first.inner_text()))
        linked_from.locator(".ms-link-jump").nth(1).click()
        page.wait_for_function("worldbuilder.workspace.activePane?.tabKey?.startsWith('plan:')")
        check("...a planner note opens the planner at its chapter", page.evaluate("worldbuilder.workspace.activePane.view.selected?.id") == c3)

        # --- Ctrl+K ---
        open_chapter(c3)
        page.keyboard.press("Control+k")
        palette = page.locator("dialog.search-palette")
        palette.locator(".sp-input").fill("lighthouse")
        page.wait_for_function("/result/.test(document.querySelector('dialog.search-palette .sp-status').textContent)")
        option = palette.locator(".sp-option").first.inner_text()
        check("Ctrl+K finds chapter text: the chapter, its plan and a snippet", "Chapter 1: The Crossing" in option and "A plan" in option
              and "lighthouse" in option, option)
        check("...with its own Chapters chip", palette.get_by_role("button", name="Chapters").get_attribute("aria-pressed") == "true")
        check("names and contrast in the search results", not page.evaluate(UNNAMED, "dialog.search-palette")
              and not page.evaluate(CONTRAST, "dialog.search-palette"), str(page.evaluate(CONTRAST, "dialog.search-palette")))
        page.keyboard.press("Enter")
        page.wait_for_function(f"document.querySelector('{PANE} .ms-title')?.textContent === 'Chapter 1: The Crossing'")
        check("...Enter opens it at the match", until(page, lambda: selected() == "lighthouse"), selected())

        # --- a card renamed: the text stays; Update links is offered ---
        open_card(varn)
        title = page.locator(f"{PANE} .card-title-text")
        title.click()
        page.keyboard.press("End")
        page.keyboard.type("o")
        toast = page.locator(".toast", has_text="no longer reach")
        toast.wait_for(timeout=8000)
        check("renaming a card offers to update the links it left behind, counted",
              "2 links in 2 chapters still say “Varn” and no longer reach “Varno”" in toast.inner_text(), toast.inner_text())
        check("...and nothing in the text changed on its own", text_of(c1) == TEXTS[c1] and "[[Varn]]" in text_of(c2))
        toast.locator(".toast-action").click()
        confirm = page.locator("dialog.dialog").last
        check("Update links asks once more, with the count and the history copy", "2 links in 2 chapters" in confirm.inner_text()
              and "version history" in confirm.inner_text(), confirm.inner_text())
        confirm.get_by_role("button", name="Update links").click()
        check("...each link points at the new name, its words kept",
              until(page, lambda: "[[Varno|he]]" in text_of(c1) and "[[Varno|Varn]]" in text_of(c2)), f"{text_of(c1)} / {text_of(c2)}")
        kept = api.get(f"{W}/history/chapter/{plan}/{c1}").json()["versions"]
        check("...each chapter as it was is in its history, labelled", any(v.get("note") == "Before updating links to “Varno”" for v in kept))
        undo = page.locator(".toast", has_text="Updated 2 links")
        check("...with one Undo offered", undo.count() == 1)
        undo.locator(".toast-action").click()
        check("Undo puts every chapter back", until(page, lambda: text_of(c1) == TEXTS[c1] and "[[Varn]]" in text_of(c2)))

        # --- a chapter renamed in the planner ---
        open_chapter(c2)  # open, so it can be seen following the update
        page.evaluate(f"worldbuilder.workspace.open('plan', '{plan}', {{ beside: true, focus: {{ chapter: '{c1}' }} }})")
        field = page.locator(f"{PANE} .pl-field-title")
        field.wait_for()
        field.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("The Ford")
        toast = page.locator(".toast", has_text="“The Crossing”")
        toast.wait_for(timeout=8000)
        check("renaming a chapter offers the same, for its plan's chapters",
              "2 links in 1 chapter still say “The Crossing” and no longer reach “The Ford”" in toast.inner_text(), toast.inner_text())
        toast.locator(".toast-action").click()
        page.locator("dialog.dialog").last.get_by_role("button", name="Update links").click()
        check("...updated, the words kept", until(page, lambda: text_of(c2).startswith("Back at [[The Ford|The Crossing]]")), text_of(c2))
        check("...and the chapter open beside follows, as a save from elsewhere", until(page, lambda: page.evaluate(
            """import('/static/js/manuscript/text.js').then((m) => m.readText([...document.querySelectorAll('.pane .ms-text')][0]))""")
            .startswith("Back at [[The Ford|The Crossing]]")))

        # --- the four styles ---
        original_style = api.get(W).json()["style"]
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_card(varn)
            page.locator(f"{PANE} .backlinks.written").wait_for(timeout=6000)
            open_chapter(c1)
            for root in (f"{PANE} .ms-side",):
                faults += [f"{style} {root}: {f}" for f in page.evaluate(UNNAMED, root) + page.evaluate(CONTRAST, root)]
            open_card(varn)
            page.locator(f"{PANE} .backlinks.written").wait_for(timeout=6000)
            faults += [f"{style} written: {f}" for f in page.evaluate(UNNAMED, f"{PANE} .backlinks.written") + page.evaluate(CONTRAST, f"{PANE} .backlinks.written")]
        check("all four styles: names and contrast in Written in chapters and the chapter's side panel", not faults, "; ".join(map(str, faults[:4])))
        api.patch(W, json={"style": original_style})
        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    for w in api.get("/api/trash/worlds").json()["worlds"]:
        if w["title"] == "Regression fixture":
            api.delete(f"/api/trash/worlds/{w['entry']}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
