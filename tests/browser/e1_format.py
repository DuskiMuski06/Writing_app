"""P1 of the formatting job in Edge: the formatting row and its shortcuts; bold, italic
and underline shown while writing with the markers faded; one Ctrl+Z for an action,
undo and redo of typing through spans; Enter and paste inside a run; composition
(dead keys and IMEs: nothing is rebuilt until it ends); find and replace, links, the
link picker and card-name marks inside formatted text; a save from elsewhere; the
word count; Reading mode against the parity table; export and print; Focus mode; all
four styles. Against the scratch server on 8765 (a copy of the data, never the real
one), in the frozen fixture world, removed at the end. Synthetic filler only.

Usage: e1_format.py [folder for the style screenshots]"""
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
CASES = json.loads((Path(__file__).resolve().parents[1] / "fixtures/format_cases.json").read_text(encoding="utf-8"))
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail != "" and not ok else ""))


plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
c1 = api.post(f"{W}/documents/{plan}/chapters", json={"title": "First"}).json()["chapter_id"]
TEXT_URL = f"{W}/documents/{plan}/chapters/{c1}/text"
card_name = api.get(f"{W}/cards").json()[0]["title"]
api.put(TEXT_URL, json={"text": "Start.", "base_revision": 0})
PANE = ".pane.is-active"
EDITOR = f"{PANE} .ms-text"
TEXT = "import('/static/js/manuscript/text.js')"
READ = f"{TEXT}.then((m) => m.readText(document.querySelector('{EDITOR}')))"
HTML = f"document.querySelector('{EDITOR}').innerHTML"
SELECTION = f"{TEXT}.then((m) => {{ const s = m.selectionOffsets(document.querySelector('{EDITOR}')); return s && [s.from, s.to]; }})"
TRUE = f"""{TEXT}.then(async (m) => {{
  const root = document.querySelector('{EDITOR}');
  const html = m.blocks(root).map((b) => b.innerHTML).join('|');
  const copy = document.createElement('div');
  m.setLines(copy, m.readText(root));
  const wanted = m.blocks(copy).map((b) => b.innerHTML).join('|');
  return html === wanted ? '' : html + ' WANTED ' + wanted;
}})"""
PRESSED = f"[...document.querySelectorAll('{PANE} .ms-format-button')].slice(0, 3).map((b) => b.getAttribute('aria-pressed') === 'true')"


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
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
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

        def read():
            return page.evaluate(READ)

        def is_true():
            return page.evaluate(TRUE) == ""

        # --- the row ---
        bar = page.locator(f"{PANE} .ms-format")
        check("the row: a named toolbar, in Write mode, below the page's toolbar", bar.get_attribute("role") == "toolbar" and bar.is_visible()
              and bar.bounding_box()["y"] >= page.locator(f"{PANE} .ms-toolbar").bounding_box()["y"])
        buttons = page.locator(f"{PANE} .ms-format-button")
        check("...each button has its name, shortcut and a tooltip with it",
              [buttons.nth(i).get_attribute("aria-label") for i in range(3)] == ["Bold", "Italic", "Underline"]
              and [buttons.nth(i).get_attribute("aria-keyshortcuts") for i in range(3)] == ["Control+B", "Control+I", "Control+U"]
              and [buttons.nth(i).get_attribute("title") for i in range(3)] == ["Bold (Ctrl+B)", "Italic (Ctrl+I)", "Underline (Ctrl+U)"])
        fresh("one two three\nnext line", (4, 7))
        buttons.nth(0).focus()
        page.keyboard.press("ArrowRight")
        focused = page.evaluate("document.activeElement.getAttribute('aria-label')")
        page.keyboard.press("End")
        last = page.evaluate("document.activeElement.getAttribute('aria-label')")
        page.keyboard.press("ArrowRight")
        wrapped = page.evaluate("document.activeElement.getAttribute('aria-label')")
        check("...arrow keys, Home and End move inside it, one tab stop", (focused, last, wrapped) == ("Italic", None, "Bold")
              and page.evaluate(f"[...document.querySelectorAll('{PANE} .ms-format-button')].filter((b) => b.tabIndex === 0).length") == 1)

        # --- the shortcuts: only markers, one Ctrl+Z, the selection kept ---
        for key, kind, marker, cls in (("b", "Bold", "**", "ms-b"), ("i", "Italic", "*", "ms-i"), ("u", "Underline", "++", "ms-u")):
            fresh("one two three\nnext line", (4, 7))
            page.keyboard.press(f"Control+{key}")
            page.wait_for_timeout(50)
            n = len(marker)
            check(f"Ctrl+{key.upper()}: the markers round the selection, nothing else",
                  read() == f"one {marker}two{marker} three\nnext line" and page.evaluate(SELECTION) == [4 + n, 7 + n] and is_true()
                  and page.locator(f"{EDITOR} .{cls}").count() == 1, f"{read()!r} {page.evaluate(SELECTION)}")
            check("...the button says so, and it's announced", page.evaluate(PRESSED)[["b", "i", "u"].index(key)]
                  and page.wait_for_function(f"document.querySelector('{PANE} .visually-hidden[role=status]').textContent === '{kind} on.'", timeout=2000) is not None)
            page.keyboard.press("Control+z")
            check("...one Ctrl+Z takes it back, selection and all", read() == "one two three\nnext line" and page.evaluate(SELECTION) == [4, 7] and is_true(),
                  f"{read()!r} {page.evaluate(SELECTION)}")
            page.keyboard.press("Control+y")
            check("...Ctrl+Y puts it back", read() == f"one {marker}two{marker} three\nnext line" and is_true())
            pick(4 + n, 7 + n)
            page.keyboard.press(f"Control+{key}")
            page.wait_for_timeout(50)
            check("...pressing again removes it, the selection on the same letters", read() == "one two three\nnext line" and page.evaluate(SELECTION) == [4, 7] and is_true())
        prevented = page.evaluate(f"""() => {{ const el = document.querySelector('{EDITOR}');
          return ['b', 'i', 'u'].map((key) => {{ const e = new KeyboardEvent('keydown', {{ key, ctrlKey: true, bubbles: true, cancelable: true }}); el.dispatchEvent(e); return e.defaultPrevented; }}); }}""")
        check("Ctrl+U and the rest are kept from the browser (the real Ctrl+U: checklist 42)", prevented == [True, True, True])
        page.keyboard.press("Control+z")
        page.keyboard.press("Control+z")
        page.keyboard.press("Control+z")

        # --- the buttons ---
        fresh("one two three\nnext line", (4, 7))
        buttons.nth(0).click()
        page.wait_for_timeout(50)
        check("clicking a button: markers added, the selection and focus stay in the text",
              read() == "one **two** three\nnext line" and page.evaluate(SELECTION) == [6, 9]
              and page.evaluate(f"document.activeElement === document.querySelector('{EDITOR}')"))
        fresh("one two three", (4, 7))
        buttons.nth(1).focus()
        page.keyboard.press("Enter")
        page.wait_for_timeout(50)
        check("from the keyboard: Enter on a focused button, the only line of a chapter, keeps its line",
              read() == "one *two* three" and page.locator(f"{EDITOR} > div").count() == 1 and is_true(), page.evaluate(HTML))
        fresh("a **b c** d\ne *f* g", (4, 4))
        page.wait_for_timeout(100)
        on_bold = page.evaluate(PRESSED)
        pick(15, 16)
        page.wait_for_timeout(100)
        on_italic = page.evaluate(PRESSED)
        pick(0, 1)
        page.wait_for_timeout(100)
        check("the buttons follow the caret and the selection", on_bold == [True, False, False] and on_italic == [False, True, False] and page.evaluate(PRESSED) == [False, False, False],
              f"{on_bold} {on_italic}")
        fresh("one\ntwo\n\nthree", (0, 14))
        page.keyboard.press("Control+i")
        page.wait_for_timeout(50)
        check("a selection across lines: each line wrapped, blank lines left alone", read() == "*one*\n*two*\n\n*three*" and is_true(), read())
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z", read() == "one\ntwo\n\nthree" and is_true(), read())
        fresh("one", (1, 1))
        page.keyboard.press("Control+b")
        page.wait_for_timeout(50)
        check("a caret in a word: that word, the caret on its letter", read() == "**one**" and page.evaluate(SELECTION) == [3, 3], f"{read()!r} {page.evaluate(SELECTION)}")
        fresh("one ", (4, 4))
        page.keyboard.press("Control+b")
        page.keyboard.type("x")
        page.wait_for_timeout(50)
        check("a caret elsewhere: an empty pair, typing goes between and is bold", read() == "one **x**" and page.locator(f"{EDITOR} .ms-b").count() == 1 and is_true(), read())

        # --- typing markers by hand: shown at once, the markers faded ---
        fresh("alpha beta", (5, 5))
        page.keyboard.type(" **gamma**")
        page.wait_for_timeout(50)
        check("typing **word**: bold at once", read() == "alpha **gamma** beta" and is_true() and page.locator(f"{EDITOR} .ms-b").count() == 1, page.evaluate(HTML))
        look = page.evaluate(f"""() => {{ const b = document.querySelector('{EDITOR} .ms-b'); const m = b.querySelector('.ms-mk');
          const root = getComputedStyle(document.querySelector('{EDITOR}'));
          return {{ weight: getComputedStyle(b).fontWeight, marker: getComputedStyle(m).color, text: root.color, muted: getComputedStyle(document.documentElement).getPropertyValue('--text-muted') }}; }}""")
        check("...really bold, the markers in a fainter colour", int(look["weight"]) >= 600 and look["marker"] != look["text"], str(look))
        check("...the caret just after the marker", page.evaluate(SELECTION) == [15, 15])
        page.keyboard.type(" delta")
        page.wait_for_timeout(50)
        check("typing on after the closing marker lands outside the run", read() == "alpha **gamma** delta beta" and is_true() and page.locator(f"{EDITOR} .ms-b").inner_text() == "**gamma**",
              page.evaluate(HTML))
        typed = read()
        seen = [typed]
        while read() != "alpha beta" and len(seen) < 40:
            page.keyboard.press("Control+z")
            seen.append(read())
        check("Ctrl+Z through all of it, every press changing the text, back to the start",
              seen[-1] == "alpha beta" and len(set(seen)) == len(seen), str(seen))
        presses = len(seen) - 1
        for _ in range(presses):
            page.keyboard.press("Control+y")
        check("...Ctrl+Y the same number of times, spans back", read() == typed and is_true(), read())
        fresh("one **two three** four", (9, 9))
        page.keyboard.press("Enter")
        page.wait_for_timeout(50)
        check("Enter inside a run: exact, the markers no longer pair", read() == "one **two\n three** four" and is_true() and page.locator(f"{EDITOR} .ms-b").count() == 0, page.evaluate(HTML))
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z: one line, bold again", read() == "one **two three** four" and page.locator(f"{EDITOR} .ms-b").count() == 1)
        fresh("one **two** three", (6, 6))
        page.keyboard.press("Backspace")
        page.wait_for_timeout(50)
        check("deleting a marker character: exact, plain, the caret kept", read() == "one *two** three" and is_true() and page.evaluate(SELECTION) == [5, 5], f"{read()!r} {page.evaluate(SELECTION)}")
        fresh("aa **bb** cc\ndd *ee* ff\ngg")
        before = read()
        pick(6, 17)
        page.keyboard.press("Delete")
        page.wait_for_timeout(50)
        check("deleting across lines", read() == "aa **bee* ff\ngg" and is_true(), read())
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z", read() == before and is_true(), read())

        # --- paste ---
        def paste(text):
            page.evaluate(f"""(text) => {{ const el = document.querySelector('{EDITOR}'); const data = new DataTransfer(); data.setData('text/plain', text);
              el.dispatchEvent(new ClipboardEvent('paste', {{ clipboardData: data, bubbles: true, cancelable: true }})); }}""", text)
            page.wait_for_timeout(50)

        fresh("a **bold** z", (6, 6))
        pasted = "one **x**\n\n*two* <b>&amp;\nthree"
        paste(pasted)
        check("pasting lines into a run: exact, spans true", read() == "a **bo" + "one **x**\n\n*two* <b>&amp;\nthree" + "ld** z" and is_true(), read() + " / " + page.evaluate(HTML))
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z", read() == "a **bold** z" and is_true(), read())
        fresh("a b", (2, 2))
        paste("**x** ")
        check("pasting one line with markers: bold", read() == "a **x** b" and is_true() and page.locator(f"{EDITOR} .ms-b").count() == 1, page.evaluate(HTML))

        # --- several lines going in anywhere: exact, one Ctrl+Z ---
        places = [
            ("the only line, empty", "", (0, 0)),
            ("the only line, its end", "abc", (3, 3)),
            ("the only line, its start", "abc", (0, 0)),
            ("an empty line in the middle", "x\n\ny", (2, 2)),
            ("an empty first line", "\ny", (0, 0)),
            ("an empty last line", "x\n", (2, 2)),
            ("inside a line", "abc\nz", (1, 1)),
            ("inside a run", "a **bold** z\nq", (6, 6)),
            ("all selected", "abc\ndef\nghi", (0, 11)),
            ("the first two lines selected", "abc\ndef\nghi", (0, 7)),
            ("the last two lines selected", "abc\ndef\nghi", (4, 11)),
            ("a middle line selected", "abc\ndef\nghi", (4, 7)),
            ("from a line's start into the next", "abc\ndef\nghi", (0, 5)),
            ("from inside a line to inside another", "abc\ndef\nghi", (1, 9)),
        ]
        faults = []
        for pasted in ("L1\n\n*L3*", "L1\nL2", "\nL2", "L1\n", "\n\n"):
            for label, text, (a, b) in places:
                fresh(text, (a, b))
                want = text[:a] + pasted + text[b:]
                paste(pasted)
                got, true, spot = read(), is_true(), page.evaluate(SELECTION)
                page.keyboard.press("Control+z")
                page.wait_for_timeout(20)
                back = read()
                if got != want or not true or spot != [a + len(pasted), a + len(pasted)] or back != text:
                    faults.append(f"{pasted!r} at {label}: got {got!r} caret {spot} true {true} back {back!r}")
        check("pasting lines, with blank ones first or last, in 14 places: exact, the caret after them, one Ctrl+Z", not faults, "; ".join(faults[:3]))

        # A paste into an empty line nests its blocks; each is still a line.
        fresh("before\n\nafter", (7, 7))
        paste("one\ntwo\nthree")
        pick(14, 14)
        page.keyboard.type("**x**")
        page.wait_for_timeout(50)
        check("a line pasted into an empty line: positions right, markers format only that line, every line break kept",
              read() == "before\none\ntwo**x**\nthree\nafter" and page.locator(f"{EDITOR} .ms-b").count() == 1 and is_true(), f"{read()!r} {page.evaluate(HTML)}")
        pick(8, 10)
        page.keyboard.press("Control+i")
        page.wait_for_timeout(50)
        check("...a button on such a line, the selection on the same letters", read() == "before\n*one*\ntwo**x**\nthree\nafter" and page.evaluate(SELECTION) == [9, 11] and is_true(), f"{read()!r} {page.evaluate(SELECTION)}")
        fresh("one\ntwo\nthree\nfour", (4, 13))
        page.keyboard.press("Control+b")
        page.wait_for_timeout(50)
        check("a button over whole lines in the middle: each wrapped, the rest untouched", read() == "one\n**two**\n**three**\nfour" and is_true(), f"{read()!r} {page.evaluate(HTML)}")
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z, the selection back", read() == "one\ntwo\nthree\nfour" and page.evaluate(SELECTION) == [4, 13], f"{read()!r} {page.evaluate(SELECTION)}")

        # --- composition: dead keys and IMEs own the text until they finish ---
        page.evaluate("""() => { window.commands = []; const real = document.execCommand.bind(document);
          document.execCommand = (...args) => { window.commands.push(args[0]); return real(...args); }; }""")
        cdp = page.context.new_cdp_session(page)

        def compose(*steps):
            for step in steps:
                cdp.send("Input.imeSetComposition", {"text": step, "selectionStart": len(step), "selectionEnd": len(step)})

        def rebuilds():
            return page.evaluate("window.commands.filter((c) => c === 'insertHTML').length")

        fresh("hola **mundo** fin", (8, 8))
        page.evaluate("window.commands = []")
        compose("´")
        page.wait_for_timeout(50)
        mid = read()
        compose("á")
        page.wait_for_timeout(50)
        mid_rebuilds = rebuilds()
        cdp.send("Input.insertText", {"text": "á"})
        page.wait_for_timeout(50)
        check("a dead key inside a run: the accent goes in, nothing rebuilt", mid == "hola **m´undo** fin" and mid_rebuilds == 0 and rebuilds() == 0
              and read() == "hola **máundo** fin" and is_true(), f"{mid!r} {read()!r} {rebuilds()}")
        fresh("uno **dos*", (10, 10))
        page.evaluate("window.commands = []")
        compose("*")
        page.wait_for_timeout(50)
        during, spans_during = rebuilds(), page.locator(f"{EDITOR} .ms-b").count()
        page.keyboard.press("Control+b")
        buttons.nth(0).evaluate("(b) => b.click()")
        page.wait_for_timeout(50)
        pressed_nothing = read() == "uno **dos**"
        cdp.send("Input.insertText", {"text": "*"})
        page.wait_for_timeout(50)
        check("a composition that closes a marker: no rebuild until it ends, then one", during == 0 and spans_during == 0 and rebuilds() == 1 and page.locator(f"{EDITOR} .ms-b").count() == 1 and is_true(),
              f"{during} {spans_during} {rebuilds()} {page.evaluate(HTML)}")
        check("...Ctrl+B and the button do nothing during it", pressed_nothing, read())
        check("...the caret after the marker", page.evaluate(SELECTION) == [11, 11], page.evaluate(SELECTION))
        cdp.send("Input.insertText", {"text": " ¿qué? ¡sí! ñandú ü"})
        page.wait_for_timeout(50)
        check("...Spanish after it goes in exactly", read() == "uno **dos** ¿qué? ¡sí! ñandú ü" and is_true(), read())

        # --- what's already there ---
        fresh(f"Plain {card_name} here and **in {card_name} bold** and *[[{card_name}|shown]]* end.")
        page.wait_for_timeout(400)
        marks = page.evaluate(f"""() => {{ const root = document.querySelector('{EDITOR}');
          const inside = (name) => [...(CSS.highlights.get(name) || [])].filter((r) => root.contains(r.startContainer));
          return {{ names: inside('mention').map((r) => [r.toString(), r.startContainer.parentElement.className]), links: inside('ms-link').concat(inside('ms-link-missing')).map((r) => r.toString()) }}; }}""")
        check("card names are marked in formatted text and plain, links as links",
              [n[0] for n in marks["names"]] == [card_name, card_name] and any(n[1] == "ms-b" for n in marks["names"]) and marks["links"] == [f"[[{card_name}|shown]]"], str(marks))
        box = page.evaluate(f"""() => {{ const r = [...CSS.highlights.get('mention')].find((x) => x.startContainer.parentElement.className === 'ms-b').getBoundingClientRect();
          return [r.left + r.width / 2, r.top + r.height / 2]; }}""")
        panes = page.locator(".pane").count()
        page.keyboard.down("Control")
        page.mouse.click(box[0], box[1])
        page.keyboard.up("Control")
        page.wait_for_timeout(400)
        check("...Ctrl+click on a name inside bold opens its card beside", page.locator(".pane").count() == panes + 1, str(page.locator(".pane").count()))
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        page.wait_for_timeout(200)
        page.evaluate("worldbuilder.workspace.closeTab?.(worldbuilder.workspace.tabs.find((t) => t.kind === 'card')?.key)")
        page.wait_for_timeout(200)

        fresh("a [[Name]] b", (5, 5))
        page.keyboard.press("Control+b")
        page.wait_for_timeout(50)
        check("Ctrl+B touching a [[link]] wraps it whole", read() == "a **[[Name]]** b", read())
        fresh("[[a*b*c|d]] *e*")
        check("markers inside a link aren't formatting", page.locator(f"{EDITOR} .ms-i").count() == 1 and page.locator(f"{EDITOR} .ms-i").inner_text() == "*e*" and is_true(), page.evaluate(HTML))
        fresh("start **", (8, 8))
        page.keyboard.type("[[")
        page.keyboard.type(card_name[:3])
        page.wait_for_selector(f"{PANE} .ms-picker-option, .ms-picker-option", timeout=3000)
        page.keyboard.press("Enter")
        page.keyboard.type("**")
        page.wait_for_timeout(100)
        check("the link picker, inside a run being typed", read().startswith("start **[[") and read().endswith("]]**") and page.locator(f"{EDITOR} .ms-b").count() == 1 and is_true(), read())

        fresh("the word and **a word here** and *word*")
        page.keyboard.press("Control+f")
        find = page.locator(f"{PANE} .ms-find-input[type=search]")
        find.fill("word")
        page.wait_for_timeout(100)
        check("find inside formatted text: all counted", page.locator(f"{PANE} .ms-find-count").inner_text() == "1 of 3")
        page.keyboard.press("Enter")
        page.locator(f"{PANE} .ms-find input[type=text]").fill("WRD")
        page.locator(f"{PANE} .ms-find").get_by_role("button", name="Replace", exact=True).click()
        page.wait_for_timeout(100)
        check("...Replace inside a run keeps its markers", read() == "the word and **a WRD here** and *word*" and is_true(), read())
        page.locator(f"{PANE} .ms-find").get_by_role("button", name="Replace all…").click()
        page.locator(".dialog, [role=dialog]").get_by_role("button", name="Replace all").click()
        page.wait_for_timeout(600)
        check("...Replace all", read() == "the WRD and **a WRD here** and *WRD*" and is_true(), read())
        page.keyboard.press("Escape")
        page.locator(EDITOR).focus()
        page.keyboard.press("Control+z")
        page.wait_for_timeout(100)
        check("...one Ctrl+Z takes back Replace all", read() == "the word and **a WRD here** and *word*" and is_true(), read())
        page.locator(f"{PANE} .ms-find input[type=search]").evaluate("(el) => el.blur()")

        fresh("kept **line**\nchanged line\nlast", (3, 3))
        page.evaluate(f"{TEXT}.then((m) => m.applyText(document.querySelector('{EDITOR}'), 'kept **line**\\nchanged *now* line\\nlast'))")
        page.wait_for_timeout(50)
        check("a save from elsewhere: shown formatted, the caret kept", read() == "kept **line**\nchanged *now* line\nlast" and is_true() and page.evaluate(SELECTION) == [3, 3], page.evaluate(HTML))

        # --- the count, and what's saved ---
        fresh("# Title here\n---\n**one** two *three*\n\n- four\n> five", (0, 0))
        page.keyboard.type("")
        page.evaluate(f"{TEXT}.then((m) => {{ m.select(document.querySelector('{EDITOR}'), 0, 0); document.execCommand('insertText', false, ' '); }})")
        page.wait_for_timeout(700)
        counted = page.locator(f"{PANE} .ms-count").inner_text()
        check("the word count leaves out what's only markup, in the footer", counted.startswith("7 words"), counted)
        typed = read()
        check("...and on the server, the stored text exactly what's on the page", wait_saved(page, typed) and api.get(TEXT_URL).json()["words"] == 7, str(api.get(TEXT_URL).json()["words"]))

        # --- Reading mode against the table ---
        faults = page.evaluate("""async (cases) => {
          const { renderReading } = await import('/static/js/manuscript/reading.js');
          const names = { STRONG: 'b', EM: 'i', U: 'u', BLOCKQUOTE: 'quote', P: 'p', UL: 'ul', OL: 'ol', LI: 'li', HR: 'break' };
          const kids = (el) => {
            const out = [];
            for (const c of el.childNodes) {
              const piece = c.nodeType === 3 ? c.data : c.classList?.contains('ms-link-text') ? c.textContent : c.classList?.contains('ms-script-word') ? ['script', c.dataset.language + c.dataset.letters] : shape(c);
              if (typeof piece === 'string' && typeof out[out.length - 1] === 'string') out[out.length - 1] += piece;
              else out.push(piece);
            }
            return out;
          };
          const layout = (el) => { const l = {}; for (const c of el.classList) { let m; if ((m = /^ms-align-(.+)/.exec(c))) l.align = m[1]; if (c === 'ms-first') l.first = true; if ((m = /^ms-indent-(\\d)/.exec(c))) l.indent = Number(m[1]); if (c === 'ms-verse' || c === 'ms-epigraph' || c === 'ms-document') l.block = c.slice(3); } if (l.block) { const { block, ...rest } = l; return [{ block, ...rest }]; } return Object.keys(l).length ? [l] : []; };
          const shape = (el) => (/^H\\d$/.test(el.nodeName) ? ['h', Number(el.nodeName[1]) - 1, ...layout(el), ...kids(el)] : el.nodeName === 'DIV' ? ['passage', ...layout(el), ...[...el.children].map(shape)] : el.classList.contains('ms-by') ? ['by', ...kids(el)] : el.classList.contains('ms-verse-line') ? ['line', ...layout(el), ...kids(el)] : [names[el.nodeName], ...layout(el), ...kids(el)]);
          const norm = (b) => { const head = b[0] === 'h' ? 2 : 1; const out = b.slice(0, head); for (const n of b.slice(head)) { const p = Array.isArray(n) ? norm(n) : n; if (typeof p === 'string' && out.length > head && typeof out[out.length - 1] === 'string') out[out.length - 1] += p; else out.push(p); } return out; };
          const bad = [];
          for (const [text, want] of cases) {
            const noBreaks = (b) => b.filter((n) => !(Array.isArray(n) && n[0] === 'pagebreak')).map((n) => (Array.isArray(n) ? noBreaks(n) : n));
            const clamped = noBreaks(want).map((b) => (b[0] === 'h' ? ['h', Math.min(5, b[1]), ...b.slice(2)] : b));
            const got = JSON.stringify(renderReading(text).map(shape));
            if (got !== JSON.stringify(clamped.map(norm))) bad.push(text + ' -> ' + got);
          }
          return bad;
        }""", CASES)
        check(f"Reading mode draws all {len(CASES)} cases of the parity table", not faults, "; ".join(faults[:4]))
        fresh("**bold** *it* ++under++", (23, 23))
        page.keyboard.type(" x")
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        check("Reading mode: formatted, no markers, the row hidden", page.locator(f"{PANE} .ms-read strong").count() == 1 and page.locator(f"{PANE} .ms-read em").count() == 1 and page.locator(f"{PANE} .ms-read u").count() == 1
              and "*" not in page.locator(f"{PANE} .ms-read").inner_text() and "+" not in page.locator(f"{PANE} .ms-read").inner_text() and not bar.is_visible())
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
        check("...back in Write mode: the row again", bar.is_visible() and read() == "**bold** *it* ++under++ x")
        page.keyboard.press("Control+s")
        wait_saved(page, read())
        exported = api.get(f"{W}/export/manuscript/{plan}").text
        printed = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
        check("the Markdown export and the printable page", "**bold** *it* <u>under</u>" in exported and "<strong>bold</strong> <em>it</em> <u>under</u>" in printed, exported[-80:])

        # --- Focus mode: quiet, not gone ---
        fresh("**bold** word", (2, 6))
        page.locator(f"{PANE} .ms-toolbar").get_by_role("button", name="Focus").click()
        page.mouse.move(700, 600)
        page.locator(EDITOR).focus()
        quiet = page.evaluate(f"getComputedStyle(document.querySelector('{PANE} .ms-format')).opacity")
        buttons.nth(0).focus()
        loud = page.evaluate(f"getComputedStyle(document.querySelector('{PANE} .ms-format')).opacity")
        check("Focus mode: the row is quiet, and full again with keyboard focus", float(quiet) < 1 and float(loud) == 1 and bar.is_visible(), f"{quiet} {loud}")
        page.locator(f"{PANE} .ms-toolbar").get_by_role("button", name="Focus").click()

        # --- all four styles, once ---
        original_style = api.get(W).json()["style"]
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(f"{EDITOR} div")
            page.wait_for_timeout(300)
            fresh(f"**bold** word and *italic* and ++under++ and {card_name}\n**pressed** here", (17 + len(card_name) + 32, 17 + len(card_name) + 32))
            page.wait_for_timeout(250)
            if page.evaluate(PRESSED) != [True, False, False]:
                faults.append(f"{style}: the caret isn't shown in bold: {page.evaluate(PRESSED)}")
            found = page.evaluate(UNNAMED, f"{PANE} .ms-view") + page.evaluate(CONTRAST, f"{PANE} .ms-view")
            if page.evaluate("document.documentElement.dataset.style") != style or page.locator(f"{EDITOR} .ms-mk").count() < 8:
                found.append("style or markers not shown")
            faults += [f"{style}: {f}" for f in found]
            if SHOTS:
                page.locator(f"{PANE} .ms-view").screenshot(path=str(SHOTS / f"e1_{style}.png"))
        check("all four styles: names and contrast, the row and faded markers", not faults, "; ".join(map(str, faults[:4])))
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
