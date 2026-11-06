"""M5 in Edge: the manuscript in the planner. Words written in the outline's and
the board's chapter headings and the plan's summary; the Matrix's written
beside planned (a bar and words: planned and written, planned only, written
only; cards only written get a row; a cell opening the chapter there; Written
off and on); deleting a chapter with text (its word count asked, Undo, and
Restore from Trash…); a plan's delete saying how much text goes; duplicating a
plan asking about its text; text without a chapter in Trash… (Export, Attach);
Compile manuscript… (its count, Export (.md), the options, Print); names and
contrast. Against the scratch server on 8765 (a copy of the data, never the real
one), in the frozen fixture world, removed at the end. Synthetic filler only.

Usage: m5_planner.py <scratch data/worlds>"""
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

DATA = Path(sys.argv[1])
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


varn, kel, ember = card("Varn"), card("Kel", "place"), card("Ember", "place")
plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "The Book"}).json()["id"]
c1, c2, c3 = [api.post(f"{W}/documents/{plan}/chapters", json={"title": t}).json()["chapter_id"] for t in ("One", "Two", "Three")]
api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": c1, "title": "Arrival", "cards": [varn]})
api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": c2, "title": "Watch", "pov": kel})
TEXT = {c1: "Varn walked. Kel watched.\n---\nDal tor.", c3: "Ember burned. Kaveroli dal tor ma sen ith wa lo."}
api.put(f"{W}/documents/{plan}/chapters/{c1}/text", json={"text": TEXT[c1], "base_revision": 0})
api.put(f"{W}/documents/{plan}/chapters/{c3}/text", json={"text": TEXT[c3], "base_revision": 0, "target": 20})
PANE = ".pane.is-active"
SPY = """window.print = () => { try { window.top.__printed = [...(window.top.__printed || []),
  document.querySelector('.pr-page')?.innerHTML || '']; } catch (e) {} };"""


def until(page, test, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if test():
            return True
        page.wait_for_timeout(150)
    return False


def chapters_of(plan_id):
    return [c["id"] for c in api.get(f"{W}/documents/{plan_id}").json()["data"]["chapters"]]


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
        context.add_init_script(SPY)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_plan(view):
            api.patch(f"{W}/documents/{plan}", json={"data": {"view": view}})
            page.evaluate("worldbuilder.store.refreshDocuments()")
            page.evaluate(f"for (const t of [...worldbuilder.workspace.tabs]) if (t.kind === 'plan') worldbuilder.workspace.closeTab(t.key)")
            page.evaluate(f"worldbuilder.workspace.open('plan', '{plan}', {{focus: true}})")
            page.wait_for_selector(f"{PANE} .pl-summary, {PANE} .pl-toolbar")
            page.wait_for_timeout(1200)

        def pane_menu(item):
            page.locator(f"{PANE} button[aria-label='More actions']").click()
            page.locator("[role=menu] [role=menuitem]", has_text=item).click()

        # --- words in the outline, the board and the summary ---
        open_plan("outline")
        heads = page.locator(f"{PANE} .pl-row-chapter").all_inner_texts()
        check("the outline's chapter headings show the words written (and the target)",
              "1 scene · 6 words" in heads[0] and heads[1].endswith("1 scene") and "0 scenes · 10 / 20 words" in heads[2], str(heads))
        summary = page.locator(f"{PANE} .pl-summary").inner_text()
        check("...and the plan's summary the total written", "16 words written" in summary, summary)
        open_plan("board")
        cols = page.locator(f"{PANE} .pl-col-count").all_inner_texts()
        check("the board's chapter headings too", cols[0] == "1 scene · 6 words" and cols[2] == "0 scenes · 10 / 20 words", str(cols))

        # --- the Matrix: written beside planned ---
        open_plan("matrix")
        label = lambda title, n: page.evaluate(f"""(() => {{ const row = [...document.querySelectorAll('{PANE} .mx-row')]
          .find((r) => r.querySelector('.mx-name')?.textContent === '{title}');
          return row?.querySelector('.mx-cell[aria-colindex="{n + 2}"]')?.getAttribute('aria-label') || ''; }})()""")  # noqa: E731
        check("a card planned and written in a chapter says so", label("Varn", 0).endswith("planned and written (1 time)"), label("Varn", 0))
        check("...planned only, in a chapter with nothing written", label("Kel", 1).endswith("planned only (nothing written yet)"), label("Kel", 1))
        check("...written only, not planned", label("Kel", 0) == "Chapter 1: One: written only (1 time), not planned", label("Kel", 0))
        check("a card only written gets its row", label("Ember", 2) == "Chapter 3: Three: written only (1 time), not planned", label("Ember", 2))
        bars = page.locator(f"{PANE} .mx-cell.is-written .mx-written").count()
        check("written cells carry a bar (shape, not colour), and the legend names it",
              bars == 3 and "written in the text" in page.locator(f"{PANE} .ap-legend").inner_text(), str(bars))
        check("names and contrast in the Matrix", not page.evaluate(UNNAMED, f"{PANE} .pl-matrix") and not page.evaluate(CONTRAST, f"{PANE} .pl-matrix"),
              f"{page.evaluate(UNNAMED, f'{PANE} .pl-matrix')} {page.evaluate(CONTRAST, f'{PANE} .pl-matrix')}")
        page.locator(f"{PANE} .mx-row", has_text="Kel").locator('.mx-cell[aria-colindex="2"]').click()
        detail = page.locator(f"{PANE} .mx-detail")
        check("a written-only cell's details say so", "Not planned in this chapter (written only)." in detail.inner_text()
              and "Written 1 time (1 by name)" in detail.inner_text(), detail.inner_text())
        detail.get_by_role("button", name="Open the chapter there").click()
        page.wait_for_function(f"document.querySelector('{PANE} .ms-title')?.textContent === 'Chapter 1: One'")
        check("...and opens the chapter where the card is written", until(page, lambda: page.evaluate("getSelection().toString()") == "Kel"))
        open_plan("matrix")
        page.locator(f"{PANE} .mx-controls button", has_text="Written").click()
        page.wait_for_timeout(500)
        check("Written off: only what's planned (no bars, no written-only row)",
              page.locator(f"{PANE} .mx-written").count() == 0 and page.locator(f"{PANE} .mx-name", has_text="Ember").count() == 0
              and api.get(f"{W}/documents/{plan}").json()["data"]["matrix_written"] is False)
        page.locator(f"{PANE} .mx-controls button", has_text="Written").click()
        page.wait_for_timeout(500)

        # --- deleting a chapter with text ---
        open_plan("outline")
        page.locator(f"{PANE} [data-more='chapter:{c3}']").click()
        page.locator("[role=menu] [role=menuitem]", has_text="Delete chapter").click()
        sure = page.locator("dialog.dialog").last
        check("deleting a chapter with text gives its word count and says the text goes to the trash",
              "Its written text (10 words) goes to the trash with it" in sure.inner_text(), sure.inner_text())
        sure.get_by_role("button", name="Delete chapter").click()
        toast = page.locator(".toast", has_text="Moved Chapter 3: Three and its written text (10 words)")
        toast.wait_for(timeout=6000)
        check("...gone from the plan, Undo offered", c3 not in chapters_of(plan))
        toast.locator(".toast-action").click()
        check("Undo brings back the chapter and its text", until(page, lambda: c3 in chapters_of(plan))
              and api.get(f"{W}/documents/{plan}/chapters/{c3}/text").json()["text"] == TEXT[c3])
        check("...and the planner shows it again", until(page, lambda: page.locator(f"{PANE} [data-more='chapter:{c3}']").count() == 1))
        page.locator(f"{PANE} [data-more='chapter:{c3}']").click()
        page.locator("[role=menu] [role=menuitem]", has_text="Delete chapter").click()
        page.locator("dialog.dialog").last.get_by_role("button", name="Delete chapter").click()
        until(page, lambda: c3 not in chapters_of(plan))
        page.click("#world-menu")
        page.get_by_role("menuitem", name="Trash…").click()
        trash = page.locator("dialog.tr-dialog")
        row = trash.locator(".bk-list").first.locator("tr", has_text="Three")  # this world's list, not deleted worlds
        row.wait_for(timeout=6000)
        check("in Trash…, the chapter with its text and word count", "Chapter, with its written text · 10 words" in row.inner_text(), row.inner_text())
        row.get_by_role("button", name="Restore").click()
        check("Restore puts it back in its plan, the planner showing it", until(page, lambda: c3 in chapters_of(plan))
              and until(page, lambda: page.evaluate("worldbuilder.workspace.activePane?.view?.selected?.id") == c3))

        # --- the plan: delete says how much text; duplicate asks ---
        pane_menu("Delete story plan")
        sure = page.locator("dialog.dialog").last
        check("deleting a plan says how much written text goes with it",
              "Its written text (16 words in 2 chapters) goes to the trash with it" in sure.inner_text(), sure.inner_text())
        sure.get_by_role("button", name="Cancel").click()
        before = {d["id"] for d in api.get(f"{W}/documents").json() if d["kind"] == "plan"}
        pane_menu("Duplicate story plan")
        dup = page.locator("dialog.dialog").last
        check("duplicating a plan with text asks; the plan only by default",
              dup.get_by_label("The plan only: chapters, scenes and notes").is_checked() and "16 words in 2 chapters" in dup.inner_text(), dup.inner_text())
        dup.get_by_label("The plan and its written text", exact=False).check()
        dup.get_by_role("button", name="Duplicate").click()
        until(page, lambda: len({d["id"] for d in api.get(f"{W}/documents").json() if d["kind"] == "plan"} - before) == 1)
        copy = next(iter({d["id"] for d in api.get(f"{W}/documents").json() if d["kind"] == "plan"} - before))
        copied = api.get(f"{W}/documents/{copy}/manuscript").json()["chapters"]
        check("...the copy with its text, when chosen", len(copied) == 2 and sum(c["words"] for c in copied.values()) == 16, str(copied))
        api.delete(f"{W}/documents/{copy}")

        # --- text without a chapter ---
        page.keyboard.press("Escape")
        folder = DATA / world / "manuscript" / plan
        (folder / "lost00001.json").write_text(json.dumps({"format": 1, "plan_id": plan, "chapter_id": "lost00001",
                                                          "text": "Left behind filler.", "revision": 1}), encoding="utf-8")
        page.click("#world-menu")
        page.get_by_role("menuitem", name="Trash…").click()
        orphans = page.locator("dialog.tr-dialog .tr-orphans")
        orphans.wait_for(timeout=6000)
        check("Trash… lists text without a chapter, with its plan, words and why, never to be deleted",
              "Chapter text without a chapter (1)" in orphans.text_content() and "The Book" in orphans.inner_text()
              and "Its chapter isn't in the plan any more." in orphans.inner_text() and "never deleted" in orphans.inner_text(), orphans.inner_text())
        check("names and contrast in that list", not page.evaluate(UNNAMED, "dialog.tr-dialog .tr-orphans")
              and not page.evaluate(CONTRAST, "dialog.tr-dialog .tr-orphans"), str(page.evaluate(CONTRAST, "dialog.tr-dialog .tr-orphans")))
        with page.expect_download() as caught:
            orphans.get_by_role("button", name="Export", exact=False).click()
        check("Export saves it as a file", Path(caught.value.path()).read_text(encoding="utf-8") == "Left behind filler.")
        orphans.get_by_role("button", name="Attach", exact=False).click()
        page.locator("dialog.dialog").last.get_by_role("button", name="Attach").click()
        check("Attach gives it a new chapter at the end of the plan", until(page, lambda: chapters_of(plan)[-1] == "lost00001")
              and api.get(f"{W}/documents/{plan}/chapters/lost00001/text").json()["text"] == "Left behind filler.")

        # --- compiling ---
        open_plan("outline")
        pane_menu("Compile manuscript")
        dialog = page.locator("dialog.ex-dialog")
        page.wait_for_function("/have written text/.test(document.querySelector('dialog.ex-dialog .dialog-message').textContent)")
        check("Compile manuscript… says how many chapters have text, and words",
              "3 chapters of 4 have written text (19 words)" in dialog.locator(".dialog-message").inner_text(), dialog.locator(".dialog-message").inner_text())
        check("names and contrast in the compile dialog", not page.evaluate(UNNAMED, "dialog.ex-dialog") and not page.evaluate(CONTRAST, "dialog.ex-dialog"),
              str(page.evaluate(CONTRAST, "dialog.ex-dialog")))
        with page.expect_download() as caught:
            dialog.get_by_role("button", name="Export (.md)").click()
        text = Path(caught.value.path()).read_text(encoding="utf-8")
        check("Export (.md): chapters in order, with titles and * * * for a scene break",
              text.startswith("# The Book\n\n## Chapter 1: One\n\nVarn walked. Kel watched.\n* * *\nDal tor.") and text.index("Chapter 3") < text.index("Chapter 4"), text[:200])
        dialog.get_by_label("Chapter titles").uncheck()
        dialog.get_by_label("Scene break", exact=False).fill("~ ~")
        with page.expect_download() as caught:
            dialog.get_by_role("button", name="Export (.md)").click()
        text = Path(caught.value.path()).read_text(encoding="utf-8")
        check("...without titles, with another marker", "## " not in text and "\n~ ~\n" in text, text[:200])
        dialog.get_by_role("button", name="Print…").click()
        page.wait_for_function("(window.__printed || []).length > 0", timeout=15000)
        printed = page.evaluate("window.__printed.at(-1)")
        check("Print… hands the compiled manuscript to the print dialog, a section per chapter, the marker centred",
              printed.count('class="pr-ms-chapter"') == 3 and "pr-break" in printed and "~ ~" in printed and "<h2>" not in printed, printed[:200])
        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    for w in api.get("/api/trash/worlds").json()["worlds"]:
        if w["title"] == "Regression fixture":
            api.delete(f"/api/trash/worlds/{w['entry']}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
