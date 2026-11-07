"""P5 of the formatting job in Edge: the font, typewriter scrolling, smart punctuation, all in
the Display menu. Against the scratch server on 8765 (a copy of the data, never the real
one), in the frozen fixture world, removed at the end. Synthetic filler only.

Usage: e5_format.py [folder for the style screenshots]"""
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

BASE = "http://127.0.0.1:8765"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail != "" and not ok else ""))


plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
c1 = api.post(f"{W}/documents/{plan}/chapters", json={"title": "First"}).json()["chapter_id"]
c2 = api.post(f"{W}/documents/{plan}/chapters", json={"title": "Second"}).json()["chapter_id"]
TEXT_URL = f"{W}/documents/{plan}/chapters/{c1}/text"
STORED = '"Word" it\'s -- wait...'
api.put(TEXT_URL, json={"text": STORED, "base_revision": 0})
PANE = ".pane.is-active"
EDITOR = f"{PANE} .ms-text"
TEXT = "import('/static/js/manuscript/text.js')"
READ = f"{TEXT}.then((m) => m.readText(document.querySelector('{EDITOR}')))"


def stored():
    return api.get(TEXT_URL).json()


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        page.wait_for_selector(f"{EDITOR} div")
        display = page.locator(f"{PANE} .ms-toolbar").get_by_role("button", name="Display")

        def fresh(text, at=None):
            page.evaluate(f"{TEXT}.then((m) => {{ const r = document.querySelector('{EDITOR}'); m.setLines(r, {json.dumps(text)}); r.focus(); }})")
            if at is not None:
                page.evaluate(f"{TEXT}.then((m) => m.select(document.querySelector('{EDITOR}'), {at}, {at}))")

        def menu_item(label):
            return page.locator(".menu .menu-item", has_text=label).first

        def family(selector=EDITOR):
            return page.evaluate(f"getComputedStyle(document.querySelector('{selector}')).fontFamily")

        # --- the font ---
        original = family()
        display.click()
        labels = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => b.textContent.trim())")
        for face in ("The style's own", "Crimson Pro", "Spectral", "EB Garamond", "IM Fell English", "IM Fell English SC", "Barlow", "Syncopate", "Typewriter scrolling", "Smart punctuation (this chapter)"):
            check(f"the Display menu has {face}", any(l.startswith(face) for l in labels), str(labels)[:200])
        notes = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].filter((b) => b.querySelector('.menu-hint')).map((b) => [b.querySelector('.menu-label').textContent, b.querySelector('.menu-hint').textContent])")
        check("...saying what a face lacks", dict(map(tuple, notes)) == {"IM Fell English": "no real bold", "IM Fell English SC": "no bold, italic", "Barlow": "no real italic", "Syncopate": "bold doesn't show"}, str(notes))
        clipped = page.evaluate("[...document.querySelectorAll('.menu .menu-label')].filter((l) => l.scrollWidth > l.clientWidth + 1).map((l) => l.textContent)")
        check("...nothing clipped in the menu", not clipped, str(clipped))
        check("...the style's own is chosen by default", page.get_by_role("menuitemradio", name="The style's own").get_attribute("aria-checked") == "true")
        menu_item("Barlow").click()
        page.wait_for_timeout(60)
        check("choosing a face: the editor uses it", "Barlow" in family(), family())
        page.keyboard.press("Escape")
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        check("...Reading mode too", "Barlow" in family(f"{PANE} .ms-read"), family(f"{PANE} .ms-read"))
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
        printed_css = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
        check("...print is untouched", "Barlow" not in printed_css)
        page.reload()
        page.wait_for_selector(f"{EDITOR} div")
        check("...remembered after a reload", "Barlow" in family(), family())
        display.click()
        menu_item("The style's own").click()
        page.wait_for_timeout(60)
        page.keyboard.press("Escape")
        check("The style's own puts it back", family() == original, family())

        # --- typewriter scrolling, in the other chapter: typing here gets saved ---
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c2}', {{focus: true}})")
        page.wait_for_timeout(300)
        page.wait_for_selector(f"{EDITOR}")
        filler = "\n".join(f"Filler line {i} of synthetic words." for i in range(300))
        fresh(filler, 0)
        scroller = f"document.querySelector('{EDITOR}').parentElement"
        def middle():
            return page.evaluate(f"""() => {{ const page = {scroller}; const box = page.getBoundingClientRect();
              const r = getSelection().getRangeAt(0).getClientRects()[0] || getSelection().anchorNode.parentElement.getBoundingClientRect();
              return Math.abs(r.top + r.height / 2 - (box.top + page.clientHeight / 2)); }}""")
        def top():
            return page.evaluate(f"{scroller}.scrollTop")

        at = len(filler) // 2
        page.evaluate(f"{TEXT}.then((m) => m.select(document.querySelector('{EDITOR}'), {at}, {at}))")
        page.keyboard.type("q")
        page.wait_for_timeout(120)
        off_top = top()
        check("off by default: typing doesn't centre the line", middle() > 20 or off_top == 0, str(middle()))
        display.click()
        menu_item("Typewriter scrolling").click()
        page.wait_for_timeout(60)
        page.keyboard.press("Escape")
        page.locator(EDITOR).focus()
        page.evaluate(f"{TEXT}.then((m) => m.select(document.querySelector('{EDITOR}'), {at}, {at}))")
        page.keyboard.type("q")
        page.wait_for_timeout(120)
        check("on: the line being typed is at the middle of the pane", middle() <= 3, str(middle()))
        page.keyboard.press("Enter")
        page.wait_for_timeout(120)
        empty = page.evaluate(f"""() => {{ const page = {scroller}; const box = page.getBoundingClientRect(); let n = getSelection().anchorNode; while (n && n.nodeName !== 'DIV') n = n.parentNode; const r = n.getBoundingClientRect();
          return Math.abs(r.top + r.height / 2 - (box.top + page.clientHeight / 2)); }}""")
        check("...Enter, on an empty line: still there", empty <= 3, str(empty))
        for _ in range(5):
            page.keyboard.press("ArrowDown")
        page.wait_for_timeout(120)
        check("...arrow keys keep it there", middle() <= 3, str(middle()))
        before = top()
        page.keyboard.press("Shift+ArrowDown")
        page.keyboard.press("Shift+ArrowDown")
        page.wait_for_timeout(120)
        check("...not with a selection", top() == before, f"{before} {top()}")
        page.keyboard.press("ArrowLeft")
        page.wait_for_timeout(120)
        before = top()
        page.mouse.click(700, 300)
        page.wait_for_timeout(120)
        check("...a mouse click doesn't jump", top() == before, f"{before} {top()}")
        page.keyboard.press("Control+End")
        page.wait_for_timeout(120)
        check("...the last line can reach the middle", middle() <= 3, str(middle()))
        before_undo = page.evaluate(READ)
        page.keyboard.type("zz")
        page.wait_for_timeout(100)
        page.keyboard.press("Control+z")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(100)
        check("...undo still works, the text exact", page.evaluate(READ) == before_undo)
        page.keyboard.press("Control+Home")
        page.keyboard.type("[[")
        page.wait_for_timeout(200)
        before = top()
        page.keyboard.type("x")
        page.wait_for_timeout(120)
        check("...not under the open link list", top() == before, f"{before} {top()}")
        page.keyboard.press("Escape")
        display.click()
        menu_item("Typewriter scrolling").click()
        page.wait_for_timeout(40)
        page.keyboard.press("Escape")

        # --- smart punctuation ---
        page.wait_for_timeout(1200)  # the last typing saved, before leaving that chapter
        page.reload()
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        page.wait_for_selector(f"{EDITOR} div")
        check("a new chapter: on", stored()["smart_punctuation"] is True, str(stored()["smart_punctuation"]))
        check("Writing mode shows what's typed", page.evaluate(READ) == STORED)
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        read_text = page.locator(f"{PANE} .ms-read").inner_text()
        check("Reading mode: curly quotes, an em dash, an ellipsis", read_text.strip() == "“Word” it’s — wait…", read_text)
        display.click()
        check("...the setting shows on", page.get_by_role("menuitemcheckbox", name="Smart punctuation (this chapter)").get_attribute("aria-checked") == "true")
        menu_item("Smart punctuation").click()
        page.wait_for_timeout(100)
        page.keyboard.press("Escape")
        check("...off: straight again at once, in Reading mode", page.locator(f"{PANE} .ms-read").inner_text().strip() == STORED, page.locator(f"{PANE} .ms-read").inner_text())
        end = time.time() + 6
        while time.time() < end and stored()["smart_punctuation"]:
            page.wait_for_timeout(150)
        check("...saved with the chapter, the text not touched", stored()["smart_punctuation"] is False and stored()["text"] == STORED, str(stored())[:200])
        check("...the export and print follow", STORED in api.get(f"{W}/export/manuscript/{plan}").text)
        display.click()
        menu_item("Smart punctuation").click()
        page.wait_for_timeout(100)
        page.keyboard.press("Escape")
        end = time.time() + 6
        while time.time() < end and not stored()["smart_punctuation"]:
            page.wait_for_timeout(150)
        check("...on again, the text still as typed", stored()["smart_punctuation"] is True and stored()["text"] == STORED)
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()

        # The chapter's language picks the quote marks.
        # Every Spanish tag reads as English does; German shows the setting at work.
        for tag, shown in (("es", "“Word” it’s — wait…"), ("es-ES", "“Word” it’s — wait…"), ("es-MX", "“Word” it’s — wait…"), ("de", "„Word“ it’s — wait…")):
            page.locator(f"{PANE} .ms-toolbar").get_by_role("button", name="Language").click()
            page.get_by_role("menuitemradio", name=f"({tag})").click()
            page.wait_for_timeout(300)
            page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
            read_text = page.locator(f"{PANE} .ms-read").inner_text().strip()
            check(f"{tag}: Reading mode", read_text == shown, read_text)
            page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
            end = time.time() + 6
            while time.time() < end and stored()["language"] != tag:
                page.wait_for_timeout(150)
            exported = api.get(f"{W}/export/manuscript/{plan}").text
            printed = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
            check(f"{tag}: Markdown and print the same", shown in exported and shown in printed, exported[-100:])
        check("the stored text is still what was typed", stored()["text"] == STORED, stored()["text"])

        # A dead key, typewriter on or off, is untouched: nothing here writes to the text.
        cdp = page.context.new_cdp_session(page)
        display.click()
        menu_item("Typewriter scrolling").click()
        page.wait_for_timeout(40)
        page.keyboard.press("Escape")
        fresh("hola", 2)
        cdp.send("Input.imeSetComposition", {"text": "´", "selectionStart": 1, "selectionEnd": 1})
        page.wait_for_timeout(100)
        cdp.send("Input.insertText", {"text": "á"})
        page.wait_for_timeout(100)
        check("a dead key with typewriter scrolling on: exact", page.evaluate(READ) == "hoála", page.evaluate(READ))
        display.click()
        menu_item("Typewriter scrolling").click()
        page.wait_for_timeout(40)
        page.keyboard.press("Escape")

        # --- all four styles, once ---
        original_style = api.get(W).json()["style"]
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(f"{EDITOR} div")
            page.wait_for_timeout(300)
            display.click()
            found = page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"e5_{style}.png"))
            page.keyboard.press("Escape")
            page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
            page.wait_for_timeout(100)
            found += page.evaluate(UNNAMED, f"{PANE} .ms-view") + page.evaluate(CONTRAST, f"{PANE} .ms-view")
            page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
            faults += [f"{style}: {f}" for f in found]
        check("all four styles: names and contrast, the menu and reading", not faults, "; ".join(map(str, faults[:4])))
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
