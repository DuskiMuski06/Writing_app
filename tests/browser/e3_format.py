"""P3 of the formatting job in Edge: blocks and page layout. The Block menu from the
keyboard and the mouse, the caret staying put; verse, epigraph, in-world document;
scene and page breaks; the drop cap and its storage; the scene-break ornament (a card's
picture by reference, what happens when it's gone, print and the world export); saved
text exact; all four styles. Against the scratch server on 8765 (a copy of the data,
never the real one), in the frozen fixture world, removed at the end. Synthetic filler.

Usage: e3_format.py [folder for the style screenshots]"""
import json
import struct
import sys
import time
import zlib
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


def tiny_png(width=8, height=4):
    """A small synthetic picture, built here so the check needs no file."""
    rows = b"".join(b"\x00" + b"".join(bytes((x * 30 % 256, y * 60 % 256, 120)) for x in range(width)) for y in range(height))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
c1 = api.post(f"{W}/documents/{plan}/chapters", json={"title": "First"}).json()["chapter_id"]
TEXT_URL = f"{W}/documents/{plan}/chapters/{c1}/text"
api.put(TEXT_URL, json={"text": "Start.", "base_revision": 0})
ornament_card = api.post(f"{W}/cards", json={"title": "Ornament holder", "type": types[next(iter(types))]}).json()["id"]
uploaded = api.post(f"{W}/cards/{ornament_card}/images", files={"file": ("mark.png", tiny_png(), "image/png")})
uploaded.raise_for_status()
image_id = uploaded.json()["id"]
PANE = ".pane.is-active"
EDITOR = f"{PANE} .ms-text"
TEXT = "import('/static/js/manuscript/text.js')"
READ = f"{TEXT}.then((m) => m.readText(document.querySelector('{EDITOR}')))"
SELECTION = f"{TEXT}.then((m) => {{ const s = m.selectionOffsets(document.querySelector('{EDITOR}')); return s && [s.from, s.to]; }})"
TRUE = f"""{TEXT}.then((m) => {{
  const root = document.querySelector('{EDITOR}');
  const look = (r) => m.blocks(r).map((b) => b.outerHTML).join('|');
  const copy = document.createElement('div');
  m.setLines(copy, m.readText(root));
  return look(root) === look(copy) ? '' : look(root) + ' WANTED ' + look(copy);
}})"""
ATTR = f"""(name) => import('/static/js/manuscript/text.js').then((m) => m.blocks(document.querySelector('{EDITOR}')).map((b) => b.getAttribute(name)))"""


def server():
    return api.get(TEXT_URL).json()


def wait_saved(page, expected, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if server()["text"] == expected:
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
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        page.wait_for_selector(f"{EDITOR} div")
        block_button = page.locator(f"{PANE} .ms-format-menu", has_text="Block")

        def fresh(text, sel=None):
            page.evaluate(f"{TEXT}.then((m) => {{ const r = document.querySelector('{EDITOR}'); m.setLines(r, {json.dumps(text)}); r.focus(); }})")
            if sel is not None:
                pick(*sel)

        def pick(a, b=None):
            page.evaluate(f"{TEXT}.then((m) => m.select(document.querySelector('{EDITOR}'), {a}, {a if b is None else b}))")
            page.wait_for_timeout(40)

        def read():
            return page.evaluate(READ)

        def spot():
            return page.evaluate(SELECTION)

        def attr(name):
            return page.evaluate(ATTR, name)

        def is_true():
            return page.evaluate(TRUE) == ""

        def choose(label):
            block_button.click()
            page.get_by_role("menuitem", name=label, exact=True).or_(page.get_by_role("menuitemcheckbox", name=label, exact=True)).click()
            page.wait_for_timeout(60)

        def said(text):
            try:
                page.wait_for_function("(t) => document.querySelector('.pane.is-active .visually-hidden[role=status]').textContent === t", arg=text, timeout=1500)
                return True
            except Exception:
                return False

        def fix_save():
            """A keystroke, so the page has something to save, taken straight back."""
            page.keyboard.type(" ")
            page.keyboard.press("Backspace")

        # --- the menu ---
        check("the Block button: a visible label, says it opens a menu, a tooltip", block_button.inner_text().strip() == "Block" and block_button.get_attribute("aria-haspopup") == "menu" and bool(block_button.get_attribute("title")))
        fresh("one two three", (4, 7))
        block_button.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(".menu")
        names = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => b.textContent.trim())")
        check("it lists every block", names == ["Verse", "Epigraph", "In-world document", "Scene break", "Page break", "Drop cap on the first paragraph", "Scene-break ornament…"], str(names))
        check("...the toggles say whether they're on", page.evaluate("[...document.querySelectorAll('.menu [role=menuitemcheckbox]')].length") == 4)
        page.keyboard.press("Escape")
        page.wait_for_timeout(50)
        pick(4, 7)
        block_button.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(".menu")
        page.keyboard.press("Enter")  # the first item: Verse
        page.wait_for_timeout(60)
        check("from the keyboard: fences round the line, focus and selection back in the text", read() == "::: verse\none two three\n:::" and spot() == [14, 17]
              and page.evaluate(f"document.activeElement === document.querySelector('{EDITOR}')") and said("Verse on."), f"{read()!r} {spot()}")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(60)
        check("...one Ctrl+Z, the selection back", read() == "one two three" and spot() == [4, 7] and is_true(), f"{read()!r} {spot()}")

        # --- verse ---
        fresh("one\ntwo\nthree\nfour", (4, 13))
        choose("Verse")
        check("a selection: one verse", read() == "one\n::: verse\ntwo\nthree\n:::\nfour" and attr("data-block") == [None, None, "verse", "verse", None, None] and attr("data-fence")[1] == "" and is_true(), f"{read()!r} {attr('data-block')}")
        pick(18, 18)
        block_button.click()
        check("...the menu shows it's on", page.get_by_role("menuitemcheckbox", name="Verse", exact=True).get_attribute("aria-checked") == "true")
        page.keyboard.press("Escape")
        pick(18, 18)
        page.keyboard.press("Control+e")
        page.wait_for_timeout(60)
        check("an alignment inside it keeps the block word", read() == "one\n::: verse center\ntwo\nthree\n:::\nfour", read())
        choose("Verse")
        check("...pressing Verse again keeps the alignment", read() == "one\n::: center\ntwo\nthree\n:::\nfour", read())
        choose("Epigraph")
        check("...another block word", read() == "one\n::: epigraph center\ntwo\nthree\n:::\nfour", read())
        fresh("::: verse\n  lead\n\n- not a list\n**b** x\n:::", (0, 0))
        fix_save()
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        lines = page.evaluate(f"[...document.querySelectorAll('{PANE} .ms-read .ms-verse-line')].map((l) => l.textContent)")
        check("Reading: every line kept, leading spaces, blank line, no list", lines == ["  lead", "", "- not a list", "b x"], str(lines))
        check("...the spaces really show, the blank line has height", page.evaluate(f"getComputedStyle(document.querySelector('{PANE} .ms-read .ms-verse-line')).whiteSpace") == "pre-wrap"
              and page.evaluate(f"document.querySelectorAll('{PANE} .ms-read .ms-verse-line')[1].getBoundingClientRect().height") > 5)
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()

        # --- epigraph ---
        fresh("::: epigraph\nA quote.\n-- A Name\n:::", (0, 0))
        check("Epigraph, writing: the attribution to the right", attr("data-by") == [None, None, "", None] and page.evaluate(f"{TEXT}.then((m) => getComputedStyle(m.blocks(document.querySelector('{EDITOR}'))[2]).textAlign)") == "right", str(attr("data-by")))
        pick(13, 13)
        page.keyboard.press("End")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Home")
        page.keyboard.press("Delete")
        page.keyboard.press("Delete")
        page.wait_for_timeout(60)
        check("...taking the dashes off: no longer an attribution", attr("data-by") == [None, None, None, None] and read() == "::: epigraph\nA quote.\n A Name\n:::", f"{attr('data-by')} {read()!r}")
        fresh("::: epigraph\nA quote.\n— A Name\n:::", (0, 0))
        fix_save()
        page.wait_for_timeout(600)
        check("...the attribution's dash isn't a word", page.locator(f"{PANE} .ms-count").inner_text().startswith("4 words"), page.locator(f"{PANE} .ms-count").inner_text())
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        check("Reading: set apart, attributed", page.locator(f"{PANE} .ms-read .ms-epigraph .ms-by").inner_text() == "— A Name" and page.locator(f"{PANE} .ms-read .ms-epigraph p").first.inner_text() == "A quote.")
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()

        # --- document ---
        fresh("::: document\nA letter.\n\n# Heading\n:::", (0, 0))
        fix_save()
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        check("In-world document, Reading: on its own surface, with what's inside it", page.locator(f"{PANE} .ms-read .ms-document").count() == 1 and page.locator(f"{PANE} .ms-read .ms-document h2").count() == 1
              and page.evaluate(f"getComputedStyle(document.querySelector('{PANE} .ms-read .ms-document')).backgroundColor") != "rgba(0, 0, 0, 0)")
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()

        # --- scene and page breaks ---
        fresh("one\n\ntwo", (1, 1))
        choose("Scene break")
        check("Scene break: a line below the caret's, the caret where it was", read() == "one\n---\n\ntwo" and spot() == [1, 1] and is_true() and said("Scene break added."), f"{read()!r} {spot()}")
        check("...faded", page.locator(f"{EDITOR} .ms-mk").first.inner_text() == "---")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(60)
        check("...one Ctrl+Z", read() == "one\n\ntwo" and spot() == [1, 1], f"{read()!r} {spot()}")
        pick(4, 4)
        choose("Page break")
        check("Page break on an empty line: above it, so typing goes on below", read() == "one\n{pagebreak}\n\ntwo" and spot() == [16, 16] and is_true(), f"{read()!r} {spot()}")
        page.keyboard.type("x")
        page.wait_for_timeout(40)
        check("...typing goes below the break", read() == "one\n{pagebreak}\nx\ntwo", read())
        page.keyboard.press("Control+s")
        wait_saved(page, read())
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        check("Reading: a page break shows nothing", "{" not in page.locator(f"{PANE} .ms-read").inner_text() and page.locator(f"{PANE} .ms-read p").count() == 3)
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
        printed = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
        check("Print: a new page", '<div class="pr-pagebreak"></div>' in printed)

        # --- the composition rule ---
        fresh("hola", (2, 2))
        cdp = page.context.new_cdp_session(page)
        cdp.send("Input.imeSetComposition", {"text": "´", "selectionStart": 1, "selectionEnd": 1})
        page.wait_for_timeout(40)
        block_button.evaluate("(b) => b.click()")
        page.wait_for_timeout(60)
        no_menu = page.locator(".menu").count() == 0
        cdp.send("Input.insertText", {"text": "á"})
        page.wait_for_timeout(40)
        check("the menu won't open during a composition; the accent goes in", no_menu and read() == "hoála", f"{no_menu} {read()!r}")

        # --- the drop cap ---
        fresh("# Title\nFirst paragraph here.\nSecond.", (9, 9))
        fix_save()
        page.wait_for_timeout(300)
        wait_saved(page, read())
        check("Drop cap: off by default", server().get("drop_cap") is False, str(server().get("drop_cap")))
        choose("Drop cap on the first paragraph")
        announced = said("Drop cap on.")
        page.keyboard.press("Control+s")
        end = time.time() + 6
        while time.time() < end and not server().get("drop_cap"):
            page.wait_for_timeout(150)
        check("...on: saved with the chapter, the text unchanged, the caret back", server().get("drop_cap") is True and server()["text"] == read() and spot() == [9, 9] and announced, f"{server().get('drop_cap')} {spot()}")
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        check("Reading: on the first paragraph only, a real float", page.locator(f"{PANE} .ms-read p.ms-dropcap").inner_text() == "First paragraph here." and page.locator(f"{PANE} .ms-read .ms-dropcap").count() == 1
              and page.evaluate(f"getComputedStyle(document.querySelector('{PANE} .ms-read p.ms-dropcap'), '::first-letter').float") == "left")
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
        printed = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
        exported = api.get(f"{W}/export/manuscript/{plan}").text
        check("Print has it; Markdown's first letter is unchanged", '<p class="pr-dropcap">First paragraph here.</p>' in printed and "\nFirst paragraph here.\n" in exported, exported[-120:])
        before = server()
        page.reload()
        page.wait_for_selector(f"{EDITOR} div")
        page.locator(EDITOR).click()
        block_button.click()
        check("...remembered after a reload, in the menu", page.get_by_role("menuitemcheckbox", name="Drop cap on the first paragraph", exact=True).get_attribute("aria-checked") == "true" and server()["revision"] == before["revision"])
        page.keyboard.press("Escape")

        # --- the ornament ---
        fresh("One.\n---\nTwo.", (0, 0))
        fix_save()
        page.wait_for_timeout(300)
        wait_saved(page, read())
        choose("Scene-break ornament…")
        dialog = page.locator("dialog.or-dialog")
        dialog.wait_for()
        dialog.locator("input[type=radio]").nth(1).wait_for()
        names = dialog.locator(".or-choice label").all_inner_texts()
        check("the ornament dialog: none, and the world's pictures by card and name", names[0].startswith("None") and any("Ornament holder" in n and "mark.png" in n for n in names), str(names))
        check("...drawn sharp, every choice named", page.evaluate("getComputedStyle(document.querySelector('dialog.or-dialog .or-picture')).imageRendering") == "pixelated" and not page.evaluate(UNNAMED, "dialog.or-dialog"))
        dialog.locator(".or-choice", has_text="Ornament holder").locator("input").first.check()
        dialog.locator("select").select_option("3")
        dialog.get_by_role("button", name="Save").click()
        dialog.wait_for(state="detached")
        doc = api.get(f"{W}/documents/{plan}").json()
        check("...saved on the plan, by reference, the caret back in the text", doc["data"]["ornament"] == {"card_id": ornament_card, "image_id": image_id, "scale": 3} and spot() == [0, 0]
              and page.evaluate(f"document.activeElement === document.querySelector('{EDITOR}')"), f"{doc['data'].get('ornament')} {spot()}")
        page.wait_for_timeout(200)
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        page.wait_for_selector(f"{PANE} .ms-read .ms-ornament", timeout=3000)
        img = page.evaluate(f"""() => {{ const i = document.querySelector('{PANE} .ms-read .ms-ornament'); return [i.getAttribute('width'), getComputedStyle(i).imageRendering, i.closest('[role=separator]').getAttribute('aria-label'), i.complete && i.naturalWidth]; }}""")
        check("Reading: the picture for the scene break, pixelated, at 3×, named in words", img == ["24", "pixelated", "Scene break", 8], str(img))
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
        printed = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
        check("Print: the picture, sized", 'class="pr-ornament"' in printed and 'width="24" height="12"' in printed and f"/images/{image_id}" in printed)
        printed_text = api.get(f"/worlds/{world}/print/manuscript/{plan}", params={"ornament": "false", "scene_break": "~"}).text
        check("...the text marker stays available", "pr-ornament" not in printed_text and ">~</p>" in printed_text)
        single = api.get(f"{W}/export/manuscript/{plan}").text
        check("a single .md: the text marker", "* * *" in single and "<img" not in single, single[-80:])
        summary = api.get(f"{W}/export/manuscript/{plan}/summary").json()
        check("the compile dialog is told", summary["ornament"] == {"set": True, "found": True}, str(summary))

        api.delete(f"{W}/cards/{ornament_card}/images/{image_id}")
        printed = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
        summary = api.get(f"{W}/export/manuscript/{plan}/summary").json()
        check("the picture removed: the text marker, no error, and the dialog says so", "pr-ornament" not in printed and summary["ornament"] == {"set": True, "found": False}, str(summary))
        choose("Scene-break ornament…")
        dialog.wait_for()
        dialog.locator("input[type=radio]").first.wait_for()
        page.wait_for_timeout(300)
        check("...the ornament dialog says so too", "isn't there any more" in dialog.locator(".bk-status").inner_text(), dialog.locator(".bk-status").inner_text())
        dialog.get_by_role("button", name="Cancel").click()
        check("no page or console errors so far", not [e for e in errors if "404" not in e], "; ".join(errors[:5]))
        errors.clear()

        # --- all four styles, once ---
        original_style = api.get(W).json()["style"]
        faults = []
        filler = "::: verse\n  a line of verse\nanother line\n:::\n::: epigraph\nA quote of filler words.\n-- A Name\n:::\n::: document\nA letter of filler words, on its own surface.\n:::\n---\n{pagebreak}\nFirst paragraph of filler words, with a drop cap in Reading mode."
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(f"{EDITOR} div")
            page.wait_for_timeout(300)
            fresh(filler, (12, 12))
            page.wait_for_timeout(200)
            found = page.evaluate(UNNAMED, f"{PANE} .ms-view") + page.evaluate(CONTRAST, f"{PANE} .ms-view")
            if SHOTS:
                page.locator(f"{PANE} .ms-view").screenshot(path=str(SHOTS / f"e3_{style}.png"))
            block_button.click()
            found += page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
            page.keyboard.press("Escape")
            pick(12, 12)
            fix_save()
            page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
            page.wait_for_timeout(150)
            found += page.evaluate(UNNAMED, f"{PANE} .ms-view") + page.evaluate(CONTRAST, f"{PANE} .ms-view")
            if SHOTS:
                page.locator(f"{PANE} .ms-view").screenshot(path=str(SHOTS / f"e3_{style}_read.png"))
            page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
            faults += [f"{style}: {f}" for f in found]
        check("all four styles: names and contrast, writing, the menu, reading", not faults, "; ".join(map(str, faults[:4])))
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
