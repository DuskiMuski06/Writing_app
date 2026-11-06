"""P2 of the formatting job in Edge: alignment and indentation. The buttons and
shortcuts on a line, across lines and inside a passage; one Ctrl+Z with the selection
back; the attributes following the text through typing, Enter, undo, redo, paste and a
save from elsewhere; composition; marker words left out of marks, the side panel, Find,
Replace all, Ctrl+K and backlinks; the word count; export and print; a narrow pane; all
four styles. Against the scratch server on 8765 (a copy of the data, never the real
one), in the frozen fixture world, removed at the end. Synthetic filler only.

Usage: e2_format.py [folder for the style screenshots]"""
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
# A card named like a marker's word, to show it's never taken for one.
marker_card = api.post(f"{W}/cards", json={"title": "Justify", "type": types[next(iter(types))]}).json()["id"]
TEXT_URL = f"{W}/documents/{plan}/chapters/{c1}/text"
api.put(TEXT_URL, json={"text": "Start.", "base_revision": 0})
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
ATTRS = f"""{TEXT}.then((m) => m.blocks(document.querySelector('{EDITOR}')).map((b) => {{
  const d = b.dataset; return [d.align || '', 'first' in d, Number(d.indent || 0), 'fence' in d]; }}))"""


def server_text():
    return api.get(TEXT_URL).json()["text"]


def wait_saved(page, expected, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if server_text() == expected:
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

        def attrs():
            return page.evaluate(ATTRS)

        def is_true():
            return page.evaluate(TRUE) == ""

        def computed(name):
            return page.evaluate(f"{TEXT}.then((m) => getComputedStyle(m.blocks(document.querySelector('{EDITOR}'))[0])['{name}'])")

        def button(label):
            return page.locator(f"{PANE} .ms-format").get_by_role("button", name=label, exact=True)

        def pressed(label):
            return button(label).get_attribute("aria-pressed") == "true"

        def said(text):
            try:
                page.wait_for_function("(t) => document.querySelector('.pane.is-active .visually-hidden[role=status]').textContent === t", arg=text, timeout=1500)
                return True
            except Exception:
                return False

        # --- the row ---
        names = ["Bold", "Italic", "Underline", "Align left", "Centre", "Align right", "Justify", "First-line indent", "Increase indent", "Decrease indent"]
        row = page.locator(f"{PANE} .ms-format-button")
        check("the row: all ten buttons named, in order", [row.nth(i).get_attribute("aria-label") for i in range(row.count())] == names)
        check("...tooltips carry the shortcuts", button("Centre").get_attribute("title") == "Centre (Ctrl+E)" and button("Increase indent").get_attribute("title") == "Increase indent (Ctrl+M)"
              and button("Decrease indent").get_attribute("title") == "Decrease indent (Ctrl+Shift+M)" and button("Decrease indent").get_attribute("aria-keyshortcuts") == "Control+Shift+M")
        check("...grouped, the groups named", page.locator(f"{PANE} .ms-format [role=group]").count() == 3 and page.locator(f"{PANE} .ms-format [role=group][aria-label=Alignment]").count() == 1)

        # --- one line ---
        for key, label, marker, want, words in (("e", "Centre", "{center} ", "center", "Centred."),):
            fresh("one two\nnext", (1, 1))
            page.keyboard.press(f"Control+{key}")
            page.wait_for_timeout(50)
            check(f"Ctrl+{key.upper()}: the marker on that line only, the caret on its letter", read() == f"{marker}one two\nnext" and spot() == [1 + len(marker), 1 + len(marker)] and is_true(), f"{read()!r} {spot()}")
            check("...shown centred, the marker faded, the next line left", attrs()[0][0] == want and attrs()[1][0] == ""
                  and computed("textAlign") == "center"
                  and page.evaluate(f"document.querySelector('{EDITOR} .ms-mk').textContent") == marker, str(attrs()))
            check("...the marker isn't spellchecked", page.evaluate(f"document.querySelector('{EDITOR} .ms-mk').spellcheck") is False)
            check("...the button shows it, and it's announced", pressed(label) and not pressed("Align left") and said(words))
            page.keyboard.press("Control+z")
            page.wait_for_timeout(50)
            check("...one Ctrl+Z: gone, the caret back, not centred", read() == "one two\nnext" and spot() == [1, 1] and attrs()[0][0] == "" and is_true(), f"{read()!r} {spot()} {attrs()}")
            page.keyboard.press("Control+y")
            page.wait_for_timeout(50)
            check("...Ctrl+Y: back, centred", read() == f"{marker}one two\nnext" and attrs()[0][0] == want and is_true())
            page.keyboard.press(f"Control+{key}")
            page.wait_for_timeout(50)
            check("...pressing again: left", read() == "one two\nnext" and spot() == [1, 1] and pressed("Align left"), f"{read()!r} {spot()}")
        fresh("one", (1, 1))
        for label, marker, css in (("Align right", "{right} ", "right"), ("Justify", "{justify} ", "justify"), ("Centre", "{center} ", "center")):
            button(label).click()
            page.wait_for_timeout(50)
            check(f"{label}: one marker at a time, focus stays in the text", read() == marker + "one" and page.evaluate(f"document.activeElement === document.querySelector('{EDITOR}')")
                  and computed("textAlign") == css, read())
        button("Align left").click()
        page.wait_for_timeout(50)
        check("Align left takes the marker off", read() == "one" and spot() == [1, 1], f"{read()!r} {spot()}")
        button("First-line indent").click()
        page.wait_for_timeout(50)
        check("First-line indent toggles", read() == "{first} one" and pressed("First-line indent") and float(computed("textIndent")[:-2]) > 0)
        button("First-line indent").click()
        page.wait_for_timeout(50)
        check("...off", read() == "one" and not pressed("First-line indent"))
        check("Decrease indent is disabled with nothing to take away", button("Decrease indent").get_attribute("aria-disabled") == "true")
        page.keyboard.press("Control+m")
        page.keyboard.press("Control+m")
        page.wait_for_timeout(50)
        check("Ctrl+M twice: level 2, in words", read() == "{indent 2} one" and attrs()[0][2] == 2 and said("Indent level 2."), read())
        page.keyboard.press("Control+m")
        page.keyboard.press("Control+m")
        page.wait_for_timeout(50)
        check("...up to level 4; Increase is then disabled", read() == "{indent 4} one" and button("Increase indent").get_attribute("aria-disabled") == "true")
        before = read()
        page.keyboard.press("Control+m")
        page.wait_for_timeout(50)
        check("...one more changes nothing, and says why", read() == before and said("The most indent there is: level 4."))
        page.keyboard.press("Control+Shift+m")
        page.wait_for_timeout(50)
        check("Ctrl+Shift+M: a level down", read() == "{indent 3} one", read())
        prevented = page.evaluate(f"""() => {{ const el = document.querySelector('{EDITOR}');
          return [['e', false], ['m', false], ['M', true]].map(([key, shiftKey]) => {{ const e = new KeyboardEvent('keydown', {{ key, shiftKey, ctrlKey: true, bubbles: true, cancelable: true }}); el.dispatchEvent(e); return e.defaultPrevented; }}); }}""")
        check("the shortcuts are kept from the browser (the real keys: checklist 43)", prevented == [True, True, True])

        # --- several lines: one passage ---
        fresh("one\ntwo\nthree\nfour", (4, 13))
        button("Centre").click()
        page.wait_for_timeout(50)
        check("a selection across lines: one passage, the selection on the same letters", read() == "one\n::: center\ntwo\nthree\n:::\nfour" and page.evaluate(f"getSelection().toString().includes('two')") and is_true(), f"{read()!r} {page.evaluate(HTML) if False else ''}")
        check("...fences faded, the lines centred, the others not", [a[0] for a in attrs()] == ["", "", "center", "center", "", ""] and [a[3] for a in attrs()] == [False, True, False, False, True, False], str(attrs()))
        check("...the button says so across both lines", pressed("Centre"))
        page.keyboard.press("Control+z")
        page.wait_for_timeout(50)
        check("...one Ctrl+Z, the selection back, nothing left", read() == "one\ntwo\nthree\nfour" and spot() == [4, 13] and all(a == ["", False, 0, False] for a in attrs()), f"{read()!r} {spot()} {attrs()}")
        fresh("one\n::: center\ntwo\nthree\n:::\nfour", (18, 18))
        page.keyboard.press("Control+m")
        page.wait_for_timeout(50)
        check("the caret inside a passage: the passage changes", read() == "one\n::: center indent\ntwo\nthree\n:::\nfour" and [a[2] for a in attrs()] == [0, 0, 1, 1, 0, 0], f"{read()!r} {attrs()}")
        button("Align right").click()
        page.wait_for_timeout(50)
        check("...its alignment too", read() == "one\n::: right indent\ntwo\nthree\n:::\nfour", read())
        button("Align left").click()
        page.keyboard.press("Control+Shift+m")
        page.wait_for_timeout(50)
        check("...the last word removed: both fences go, the caret on the same letters", read() == "one\ntwo\nthree\nfour" and is_true() and all(a == ["", False, 0, False] for a in attrs()) and spot() == [7, 7], f"{read()!r} {spot()}")
        fresh("a\n::: center\nb\n:::\nc", (0, 14))
        button("Align right").click()
        page.wait_for_timeout(50)
        check("a selection partly over a passage: grown to it, one passage", read() == "::: right\na\nb\n:::\nc" and is_true(), read())
        page.keyboard.press("Control+z")
        page.wait_for_timeout(50)
        check("...one Ctrl+Z", read() == "a\n::: center\nb\n:::\nc" and is_true(), read())
        fresh("\none\ntwo\n\nend", (0, 9))
        page.keyboard.press("Control+e")
        page.wait_for_timeout(50)
        check("blank lines at a selection's edges stay outside", read() == "\n::: center\none\ntwo\n:::\n\nend", read())

        # --- the attributes follow the text ---
        fresh("x", (1, 1))
        page.keyboard.press("Control+a")
        page.keyboard.type("{center} typed")
        page.wait_for_timeout(50)
        check("typing a marker by hand: shown", read() == "{center} typed" and attrs()[0][0] == "center" and is_true(), f"{read()!r} {attrs()}")
        pick(0, 0)
        page.keyboard.press("Delete")
        page.wait_for_timeout(50)
        check("...breaking it: plain at once", read() == "center} typed" and attrs()[0][0] == "" and is_true(), f"{read()!r} {attrs()}")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(50)
        check("...Ctrl+Z: centred again", read() == "{center} typed" and attrs()[0][0] == "center" and is_true(), f"{read()!r} {attrs()}")
        fresh("{center} one two", (12, 12))
        page.keyboard.press("Enter")
        page.wait_for_timeout(50)
        check("Enter on a marked line: the new line isn't centred", read() == "{center} one\n two" and attrs() == [["center", False, 0, False], ["", False, 0, False]] and is_true(), f"{read()!r} {attrs()}")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(50)
        check("...Ctrl+Z: one line, centred", read() == "{center} one two" and attrs() == [["center", False, 0, False]], f"{read()!r} {attrs()}")
        fresh("::: center\none two\n:::\nafter", (14, 14))
        page.keyboard.press("Enter")
        page.keyboard.type("x")
        page.wait_for_timeout(50)
        check("Enter inside a passage: the new line is in it", read() == "::: center\none\nx two\n:::\nafter" and [a[0] for a in attrs()] == ["", "center", "center", "", ""] and is_true(), f"{read()!r} {attrs()}")
        fresh("::: center\none\n:::\nafter", (18, 18))
        page.keyboard.press("Backspace")
        page.wait_for_timeout(50)
        check("breaking a closing fence: the passage is plain at once", read() == "::: center\none\n::\nafter" and [a[0] for a in attrs()] == ["", "", "", ""] and is_true(), f"{read()!r} {attrs()}")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(50)
        check("...Ctrl+Z: a passage again", read() == "::: center\none\n:::\nafter" and attrs()[1][0] == "center", f"{read()!r} {attrs()}")

        # A span that is the whole line: what goes in lands back inside it unless it's handled.
        for text, at, want, plain in (
            ("before\n::: center\nafter", 8, "before\n:: center\nafter", True),
            ("before\n**word**\nafter", 9, "before\n*word**\nafter", True),
            ("before\n*word*\nafter", 8, "before\nword*\nafter", True),
            ("before\n{center} \nafter", 8, "before\ncenter} \nafter", True),
        ):
            fresh(text, (at, at))
            page.keyboard.press("Backspace")
            page.wait_for_timeout(50)
            check(f"breaking a line that's only a span ({text.split(chr(10))[1]!r}): exact, drawn plain, no freeze", read() == want and is_true() and page.locator(f"{EDITOR} .ms-mk").count() == 0, f"{read()!r} {page.evaluate(TRUE)}")
            page.keyboard.press("Control+z")
            page.wait_for_timeout(50)
            check("...Ctrl+Z", read() == text and is_true(), f"{read()!r} {page.evaluate(TRUE)}")
        fresh("before\n{center} \nafter", (16, 16))
        page.keyboard.type("typed")
        page.wait_for_timeout(50)
        check("typing into a line that's only a marker: the words are outside the faded span", read() == "before\n{center} typed\nafter" and is_true() and attrs()[1][0] == "center", f"{read()!r} {page.evaluate(TRUE)}")
        fresh("before\n**word**\nafter", (11, 11))
        page.keyboard.press("Control+b")
        page.wait_for_timeout(50)
        check("Ctrl+B off on a line that's only a run", read() == "before\nword\nafter" and is_true() and page.locator(f"{EDITOR} .ms-b").count() == 0, f"{read()!r} {page.evaluate(TRUE)}")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(50)
        check("...one Ctrl+Z", read() == "before\n**word**\nafter" and is_true(), f"{read()!r} {page.evaluate(TRUE)}")

        def paste(text):
            page.evaluate(f"""(text) => {{ const el = document.querySelector('{EDITOR}'); const data = new DataTransfer(); data.setData('text/plain', text);
              el.dispatchEvent(new ClipboardEvent('paste', {{ clipboardData: data, bubbles: true, cancelable: true }})); }}""", text)
            page.wait_for_timeout(60)

        fresh("before\n\nafter", (7, 7))
        paste("::: right\none\n:::")
        check("pasting a passage into an empty line: formatted, exact", read() == "before\n::: right\none\n:::\nafter" and [a[0] for a in attrs()] == ["", "", "right", "", ""], f"{read()!r} {attrs()}")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(50)
        check("...one Ctrl+Z", read() == "before\n\nafter" and all(a == ["", False, 0, False] for a in attrs()), f"{read()!r} {attrs()}")
        fresh("kept\nline\nlast", (2, 2))
        page.evaluate(f"{TEXT}.then((m) => m.applyText(document.querySelector('{EDITOR}'), 'kept\\n{{right}} line\\nlast'))")
        page.wait_for_timeout(50)
        check("a save from elsewhere: aligned, the caret kept", read() == "kept\n{right} line\nlast" and attrs()[1][0] == "right" and spot() == [2, 2] and is_true(), f"{read()!r} {attrs()} {spot()}")

        # --- composition ---
        cdp = page.context.new_cdp_session(page)
        fresh("{center} hola", (11, 11))
        cdp.send("Input.imeSetComposition", {"text": "´", "selectionStart": 1, "selectionEnd": 1})
        page.wait_for_timeout(40)
        page.keyboard.press("Control+e")
        button("Align right").evaluate("(b) => b.click()")
        page.wait_for_timeout(40)
        during = read()
        cdp.send("Input.imeSetComposition", {"text": "á", "selectionStart": 1, "selectionEnd": 1})
        cdp.send("Input.insertText", {"text": "á"})
        page.wait_for_timeout(50)
        check("a dead key in a centred line: exact; the buttons and shortcuts do nothing during it", during == "{center} ho´la" and read() == "{center} hoála" and attrs()[0][0] == "center" and is_true(), f"{during!r} {read()!r}")

        # --- a marker's words aren't the writer's ---
        fresh("{justify} plain Justify here\n::: justify\nmore\n:::", (0, 0))
        page.keyboard.type(" ")
        page.keyboard.press("Backspace")
        page.wait_for_timeout(800)
        marks = page.evaluate(f"""() => {{ const root = document.querySelector('{EDITOR}');
          return [...CSS.highlights.get('mention')].filter((r) => root.contains(r.startContainer)).map((r) => [r.toString(), r.startContainer.parentElement.className]); }}""")
        check("a card named Justify: marked where it's written, never in {justify} or a fence", marks == [["Justify", ""]], str(marks))
        panel = page.locator(f"{PANE} .ms-mentions").inner_text()
        check("...the side panel counts one", "1 by name" in panel, panel[:120])
        wait_saved(page, read())
        api.put(f"{W}/documents/{plan}/chapters/{c2}/text", json={"text": "{right} only a marker here\n::: center\nnothing\n:::", "base_revision": 0})
        found = api.get(f"{W}/search", params={"q": "right", "kinds": "chapter"}).json()
        in_chapters = found["hits"]
        check("...Ctrl+K: a marker's word doesn't find a chapter", not in_chapters, str(in_chapters)[:200])
        written = api.get(f"{W}/cards/{marker_card}/written").json()
        text = json.dumps(written, ensure_ascii=False)
        check("...its backlink counts one, the snippet without the marker", written["count"] == 1 and "{justify}" not in text and ":::" not in text, text[:240])
        fresh("{right} a right b\n::: right\nright\n:::")
        page.keyboard.press("Control+f")
        find = page.locator(f"{PANE} .ms-find-input[type=search]")
        find.fill("right")
        page.wait_for_timeout(100)
        check("Find skips markers and fences", page.locator(f"{PANE} .ms-find-count").inner_text() == "1 of 2", page.locator(f"{PANE} .ms-find-count").inner_text())
        find.fill("{right}")
        page.wait_for_timeout(100)
        check("...unless the search holds { itself", page.locator(f"{PANE} .ms-find-count").inner_text() == "1 of 1", page.locator(f"{PANE} .ms-find-count").inner_text())
        find.fill("right")
        page.wait_for_timeout(100)
        page.locator(f"{PANE} .ms-find input[type=text]").fill("WRONG")
        page.locator(f"{PANE} .ms-find").get_by_role("button", name="Replace all…").click()
        page.locator(".dialog, [role=dialog]").get_by_role("button", name="Replace all").click()
        page.wait_for_timeout(600)
        check("...Replace all leaves markers alone", read() == "{right} a WRONG b\n::: right\nWRONG\n:::" and is_true(), read())
        page.keyboard.press("Escape")

        # --- a click on a mark in a centred line (f7's ground) ---
        fresh("{center} a Justify here", (0, 0))
        page.wait_for_timeout(400)
        box = page.evaluate(f"""() => {{ const root = document.querySelector('{EDITOR}'); const r = [...CSS.highlights.get('mention')].find((x) => root.contains(x.startContainer)).getBoundingClientRect();
          return [r.left + r.width / 2, r.top + r.height / 2]; }}""")
        panes = page.locator(".pane").count()
        page.keyboard.down("Control")
        page.mouse.click(box[0], box[1])
        page.keyboard.up("Control")
        page.wait_for_timeout(400)
        check("Ctrl+click on a name in a centred line opens its card beside", page.locator(".pane").count() == panes + 1)
        page.evaluate("worldbuilder.workspace.closeTab?.(worldbuilder.workspace.tabs.find((t) => t.kind === 'card')?.key)")
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        page.wait_for_timeout(200)

        # --- the count, Reading, export, print ---
        fresh("{center} one two\n::: justify first\nthree **four**\n\n{right} five\n:::\n{pagebreak}\n---", (0, 0))
        page.keyboard.type(" ")
        page.keyboard.press("Backspace")
        page.wait_for_timeout(700)
        counted = page.locator(f"{PANE} .ms-count").inner_text()
        check("the word count leaves out markers and fences", counted.startswith("5 words"), counted)
        typed = read()
        check("...on the server too, the stored text exactly what's on the page", wait_saved(page, typed) and api.get(TEXT_URL).json()["words"] == 5, str(api.get(TEXT_URL).json()["words"]))
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        read_view = f"{PANE} .ms-read"
        check("Reading mode: aligned, a passage, no markers shown", page.locator(f"{read_view} p.ms-align-center").count() == 1 and page.locator(f"{read_view} .ms-passage.ms-align-justify.ms-first").count() == 1
              and page.locator(f"{read_view} .ms-passage p.ms-align-right").count() == 1 and "{" not in page.locator(read_view).inner_text().replace("{pagebreak}", "") and ":::" not in page.locator(read_view).inner_text())
        check("...really centred, and a passage's first line indented", page.evaluate(f"getComputedStyle(document.querySelector('{read_view} p.ms-align-center')).textAlign") == "center"
              and float(page.evaluate(f"parseFloat(getComputedStyle(document.querySelector('{read_view} .ms-passage p')).textIndent)")) > 0)
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
        exported = api.get(f"{W}/export/manuscript/{plan}").text
        check("the Markdown export", '<p align="center">one two</p>' in exported and '<div align="justify">\n\n&emsp;three **four**\n\n<p align="right">five</p>\n\n</div>' in exported, exported[-200:])
        printed = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
        check("the printable page", '<p class="pr-align-center">one two</p>' in printed and '<div class="pr-passage pr-align-justify pr-first">' in printed and '<p class="pr-align-right">five</p>' in printed, printed[-300:])

        # --- a narrow pane: the row wraps, nothing's cut off ---
        page.set_viewport_size({"width": 620, "height": 800})
        page.wait_for_timeout(200)
        fits = page.evaluate(f"""() => {{ const row = document.querySelector('{PANE} .ms-format'); const box = row.getBoundingClientRect();
          return row.scrollWidth <= row.clientWidth + 1 && [...row.querySelectorAll('button')].every((b) => b.getBoundingClientRect().right <= box.right + 1); }}""")
        check("a narrow window: the row wraps, every button inside", fits)
        page.set_viewport_size({"width": 1400, "height": 900})

        # --- all four styles, once ---
        original_style = api.get(W).json()["style"]
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(f"{EDITOR} div")
            page.wait_for_timeout(300)
            fresh("{center} a centred line\n{right} a right line\n::: justify first\nA passage of filler words that runs on long enough to wrap across the line so its justified edges and first line can be seen in the screenshot of this style.\n:::\n{indent 2} indented", (12, 12))
            page.wait_for_timeout(250)
            found = page.evaluate(UNNAMED, f"{PANE} .ms-view") + page.evaluate(CONTRAST, f"{PANE} .ms-view")
            if page.evaluate("document.documentElement.dataset.style") != style or not pressed("Centre"):
                found.append("style or pressed button not shown")
            faults += [f"{style}: {f}" for f in found]
            if SHOTS:
                page.locator(f"{PANE} .ms-view").screenshot(path=str(SHOTS / f"e2_{style}.png"))
        check("all four styles: names and contrast", not faults, "; ".join(map(str, faults[:4])))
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
