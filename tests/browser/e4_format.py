"""P4 of the formatting job in Edge: writing in a script. The Script menu; spans in Writing
mode with their tooltip; glyphs in Reading mode and on the printed page, a word at a
time, with nothing dropped; what's refused, in words; dictionary words and card names
inside a span; find and replace; composition; a language gone; all four styles. Against
the scratch server on 8765 (a copy of the data, never the real one), in the frozen
fixture world, removed at the end. Synthetic filler only.

Usage: e4_format.py [folder for the style screenshots]"""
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
TEXT_URL = f"{W}/documents/{plan}/chapters/{c1}/text"
api.put(TEXT_URL, json={"text": "Start.", "base_revision": 0})
one = api.post(f"{W}/languages", data={"name": "First tongue", "script": "vellum"}).json()["id"]
two = api.post(f"{W}/languages", data={"name": "Second tongue", "script": "dune"}).json()["id"]
plain = api.post(f"{W}/languages", data={"name": "Latin only", "script": "none"}).json()["id"]
# A dictionary word, so it can be shown not to be marked inside a span.
api.post(f"{W}/languages/{one}/words", json={"spelling": "kaveroli"})
api.patch(f"{W}/documents/{one}", json={"data": {"detect": True}})
card_name = api.get(f"{W}/cards").json()[0]["title"]
language_before = api.get(f"{W}/documents/{one}").json()
S = "{{script:" + one + "|"
PANE = ".pane.is-active"
EDITOR = f"{PANE} .ms-text"
TEXT = "import('/static/js/manuscript/text.js')"
READ = f"{TEXT}.then((m) => m.readText(document.querySelector('{EDITOR}')))"
SELECTION = f"{TEXT}.then((m) => {{ const s = m.selectionOffsets(document.querySelector('{EDITOR}')); return s && [s.from, s.to]; }})"
TRUE = f"""{TEXT}.then((m) => {{
  const root = document.querySelector('{EDITOR}');
  const look = (r) => m.blocks(r).map((b) => b.innerHTML).join('|');
  const copy = document.createElement('div');
  m.setLines(copy, m.readText(root));
  return look(root) === look(copy) ? '' : look(root) + ' WANTED ' + look(copy);
}})"""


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
        button = page.locator(f"{PANE} .ms-format-menu", has_text="Script")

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

        def is_true():
            return page.evaluate(TRUE) == ""

        def choose(label):
            button.click()
            page.locator(".menu .menu-item", has_text=label).first.click()
            page.wait_for_timeout(80)

        def said(text):
            try:
                page.wait_for_function("(t) => document.querySelector('.pane.is-active .visually-hidden[role=status]').textContent.includes(t)", arg=text, timeout=1500)
                return True
            except Exception:
                return False

        # --- the menu ---
        check("the Script button: a visible label, a menu", button.inner_text().strip() == "Script" and button.get_attribute("aria-haspopup") == "menu")
        fresh("one two three", (4, 7))
        button.focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(".menu")
        names = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => b.textContent.trim())")
        check("the menu: languages with a script, by name, then Remove script; Latin only isn't there", names == ["First tongue", "Second tongue", "Remove script"], str(names))
        page.keyboard.press("Enter")
        page.wait_for_timeout(80)
        check("from the keyboard: wrapped, the selection on the same letters, focus in the text", read() == f"one {S}two}}}} three" and page.evaluate("getSelection().toString()") == "two"
              and page.evaluate(f"document.activeElement === document.querySelector('{EDITOR}')") and is_true() and said("Written in First tongue."), f"{read()!r} {page.evaluate('getSelection().toString()')!r} {page.evaluate(TRUE)}")
        look = page.evaluate(f"""() => {{ const s = document.querySelector('{EDITOR} .ms-script'); const c = getComputedStyle(s); return [c.textDecorationStyle, s.querySelectorAll('.ms-mk').length, s.spellcheck]; }}""")
        check("...marked by shape, its markers faded, not spellchecked", look == ["dotted", 2, False], str(look))
        page.keyboard.press("Control+z")
        page.wait_for_timeout(60)
        check("...one Ctrl+Z, the selection back", read() == "one two three" and spot() == [4, 7] and is_true(), f"{read()!r} {spot()}")
        page.keyboard.press("Control+y")
        page.wait_for_timeout(60)
        check("...Ctrl+Y", read() == f"one {S}two}}}} three", read())

        # --- changing and removing ---
        at = len(f"one {S}") + 1
        pick(at, at)
        button.click()
        check("the caret in a span: its language is checked", page.get_by_role("menuitemradio", name="First tongue", exact=True).get_attribute("aria-checked") == "true")
        page.keyboard.press("Escape")
        pick(at, at)
        choose("Second tongue")
        check("another language: only the id changes, the caret on its letter", read() == "one {{script:" + two + "|two}} three" and page.evaluate(f"{TEXT}.then(() => getSelection().anchorOffset)") == 1 and is_true(), f"{read()!r}")
        choose("Remove script")
        check("Remove script: the letters stay", read() == "one two three" and is_true() and said("Script removed."), read())
        fresh("one\ntwo", (0, 7))
        choose("First tongue")
        check("across lines: each on its own", read() == f"{S}one}}}}\n{S}two}}}}" and is_true(), read())
        choose("Second tongue")
        check("...the same selection can change their language", read() == "{{script:" + two + "|one}}\n{{script:" + two + "|two}}", read())
        choose("Remove script")
        check("...or take them off", read() == "one\ntwo", read())

        # --- what's refused ---
        for text, sel, why in (("a **b** c", (0, 9), "can't hold formatting"), ("a [[Name]] b", (0, 12), "link"), ("a{b", (0, 3), "can't hold"), ("two ", (4, 4), "Select the letters")):
            fresh(text, sel)
            choose("First tongue")
            check(f"refused, in words, nothing changed: {text!r}", read() == text and said(why), f"{read()!r}")
        fresh("# Heading", (0, 9))
        choose("First tongue")
        check("a whole heading line: the heading stays one", read() == f"# {S}Heading}}}}", read())

        # --- formatting round it ---
        fresh(f"a {S}xyz}}}} b", (len(f"a {S}") + 1, len(f"a {S}") + 1))
        page.keyboard.press("Control+b")
        page.wait_for_timeout(60)
        check("Ctrl+B with the caret in a span goes round it", read() == f"a **{S}xyz}}}}** b" and is_true(), read())

        # --- typing in it ---
        fresh(f"a {S}xyz}}}} b", (len(f"a {S}") + 1, len(f"a {S}") + 1))
        page.keyboard.type("Q")
        page.wait_for_timeout(60)
        check("typing in the letters stays in the span", read() == f"a {S}xQyz}}}} b" and is_true() and page.locator(f"{EDITOR} .ms-script").count() == 1, f"{read()!r} {page.evaluate(TRUE)}")
        page.keyboard.type("}")
        page.wait_for_timeout(60)
        check("a } typed into it: plain text at once, exact", read() == f"a {S}xQ}}yz}}}} b" and is_true() and page.locator(f"{EDITOR} .ms-script").count() == 0, f"{read()!r} {page.evaluate(TRUE)}")
        page.keyboard.press("Control+z")
        page.wait_for_timeout(60)
        check("...Ctrl+Z: a span again", page.locator(f"{EDITOR} .ms-script").count() == 1, read())
        fresh(f"before\n{S}xyz}}}}\nafter", (7 + len(S) + 1, 7 + len(S) + 1))
        page.keyboard.press("Backspace")
        page.keyboard.press("Delete")
        page.keyboard.press("Delete")
        page.wait_for_timeout(60)
        check("deleting its last letter on a line that's only a span: plain, exact, no freeze", read() == f"before\n{S}}}}}\nafter" and is_true(), f"{read()!r} {page.evaluate(TRUE)}")

        # --- a composition ---
        cdp = page.context.new_cdp_session(page)
        fresh(f"{S}hola}}}}", (len(S) + 2, len(S) + 2))
        cdp.send("Input.imeSetComposition", {"text": "´", "selectionStart": 1, "selectionEnd": 1})
        page.wait_for_timeout(40)
        button.evaluate("(b) => b.click()")
        page.wait_for_timeout(100)
        no_menu = page.locator(".menu").count() == 0
        cdp.send("Input.insertText", {"text": "á"})
        page.wait_for_timeout(60)
        check("a dead key in a span: the accent goes in, no menu during it", no_menu and read() == f"{S}hoála}}}}" and is_true(), f"{no_menu} {read()!r}")

        # --- marks ---
        fresh(f"kaveroli and {card_name} outside; {S}kaveroli {card_name}}}}} inside.", (0, 0))
        page.wait_for_timeout(700)
        marks = page.evaluate(f"""() => {{ const root = document.querySelector('{EDITOR}');
          const of = (name) => [...(CSS.highlights.get(name) || [])].filter((r) => root.contains(r.startContainer)).map((r) => r.toString());
          return [of('lexicon'), of('mention'), of('ms-script')]; }}""")
        check("a dictionary word and a card name are marked outside a span, not inside; the span has its own", marks == [["kaveroli"], [card_name], [f"kaveroli {card_name}"]], str(marks))
        box = page.evaluate(f"""() => {{ const letters = document.querySelector('{EDITOR} .ms-script .ms-mk').nextSibling; const range = document.createRange(); range.setStart(letters, 2); range.setEnd(letters, 3); const r = range.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }}""")
        page.mouse.move(box[0], box[1])
        page.wait_for_timeout(700)
        tip = page.locator("#lexicon-tooltip")
        text = tip.inner_text() if tip.count() else ""
        check("the tooltip: the language's name and a glyph preview", "First tongue" in text and tip.locator("svg.script-word").count() >= 1, text[:120])
        page.mouse.move(5, 5)

        # --- find ---
        fresh(f"elf and {S}elf}}}} here", (0, 0))
        page.keyboard.press("Control+f")
        find = page.locator(f"{PANE} .ms-find-input[type=search]")
        find.fill(one[:5])
        page.wait_for_timeout(100)
        check("Find skips a span's markers", page.locator(f"{PANE} .ms-find-count").inner_text() == "No matches", page.locator(f"{PANE} .ms-find-count").inner_text())
        find.fill("elf")
        page.wait_for_timeout(100)
        check("...finds its letters", page.locator(f"{PANE} .ms-find-count").inner_text() == "1 of 2", page.locator(f"{PANE} .ms-find-count").inner_text())
        page.keyboard.press("Escape")

        # --- Reading ---
        long_letters = " ".join(["kaveroli"] * 40)
        fresh(f"Plain {S}kaveroli, 3 Ñu{chr(125)}{chr(125)} end.\n{S}{long_letters}{chr(125)}{chr(125)}", (0, 0))
        page.keyboard.type(" ")
        page.keyboard.press("Backspace")
        typed = read()
        wait_saved(page, typed)
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        page.wait_for_selector(f"{PANE} .ms-read .ms-script-word svg.script-word", timeout=4000)
        first = page.evaluate(f"""() => {{ const s = document.querySelector('{PANE} .ms-read .ms-script-word');
          return [[...s.querySelectorAll('svg.script-word')].map((g) => [g.getAttribute('role'), g.getAttribute('aria-label')]), s.textContent, s.querySelector('.ms-script-latin')?.title]; }}""")
        check("Reading: glyphs, named by their Latin spelling; punctuation and digits as typed", first[0] == [["img", "kaveroli"]] and ", 3 " in first[1], str(first))
        check("...a word it can't draw stays in Latin letters, and says which letter: nothing's dropped", "Ñu" in first[1] and "Ñ" in (first[2] or ""), str(first))
        size = page.evaluate(f"""() => {{ const all = document.querySelectorAll('{PANE} .ms-read .ms-script-word'); const s = all[1]; const page = document.querySelector('{PANE} .ms-read').getBoundingClientRect(); const r = s.getBoundingClientRect();
          return [s.querySelectorAll('svg.script-word').length, s.getClientRects().length > 1, r.right <= page.right + 1]; }}""")
        check("...a long span: a glyph group per word, wrapping, inside the page", size == [40, True, True], str(size))
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()

        # --- print and export ---
        printed = context.new_page()
        printed.goto(f"{BASE}/worlds/{world}/print/manuscript/{plan}")
        drawn = printed.evaluate("window.prScriptsReady")
        glyphs = printed.evaluate("[...document.querySelectorAll('.pr-script svg.script-word')].map((g) => g.getAttribute('aria-label'))")
        check("Print: the same glyphs, ready before printing", drawn is True and glyphs[0] == "kaveroli" and len(glyphs) == 41, f"{drawn} {len(glyphs)}")
        same = printed.evaluate("""() => { const s = document.querySelector('.pr-script'); const g = s.querySelector('svg.script-word').getBoundingClientRect(); return [s.textContent.includes('Ñu'), g.height > 5 && g.height < 60]; }""")
        check("...at a size that fits a line, nothing dropped", same == [True, True], str(same))
        printed.close()
        no_script = api.get(f"/worlds/{world}/print/manuscript/{plan}").text
        assert "pr-languages" in no_script
        exported = api.get(f"{W}/export/manuscript/{plan}").text
        check("Markdown: the Latin letters, saying what they're written in", '<span title="Written in First tongue">kaveroli, 3 Ñu</span>' in exported, exported[:200])
        check("a language's own document isn't changed by any of this", {k: v for k, v in api.get(f"{W}/documents/{one}").json().items() if k != "updated_at"} == {k: v for k, v in language_before.items() if k != "updated_at"})

        # --- a language gone ---
        api.delete(f"{W}/documents/{two}")
        page.reload()
        page.wait_for_selector(f"{EDITOR} div")
        fresh("{{script:" + two + "|gone}} and {{script:" + plain + "|flat}}", (0, 0))
        page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
        page.wait_for_timeout(300)
        spans = page.evaluate(f"[...document.querySelectorAll('{PANE} .ms-read .ms-script-word')].map((s) => [s.textContent, s.title, s.querySelectorAll('svg').length])")
        check("a language gone, or with no script: the letters, no error", spans[1][0] == "flat" and spans[0][2] == 0 and "isn't in this world" in spans[0][1], str(spans))
        page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
        fresh("{{script:" + two + "|gone}}", (0, 15 + len(two)))
        choose("Remove script")
        check("...Remove script still works on it", read() == "gone", read())
        check("no page or console errors", not errors, "; ".join(errors[:5]))

        # --- all four styles, once ---
        original_style = api.get(W).json()["style"]
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(f"{EDITOR} div")
            page.wait_for_timeout(300)
            fresh(f"A line of filler with {S}kaveroli dal}}}} written in a script, and **{S}bold{chr(125)}{chr(125)}** too.", (2, 2))
            page.keyboard.type("x")
            page.wait_for_timeout(200)
            found = page.evaluate(UNNAMED, f"{PANE} .ms-view") + page.evaluate(CONTRAST, f"{PANE} .ms-view")
            if SHOTS:
                page.locator(f"{PANE} .ms-view").screenshot(path=str(SHOTS / f"e4_{style}.png"))
            button.click()
            found += page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
            page.keyboard.press("Escape")
            page.locator(f"{PANE} .rel-mode[data-mode=read]").click()
            page.wait_for_selector(f"{PANE} .ms-read svg.script-word", timeout=4000)
            found += page.evaluate(UNNAMED, f"{PANE} .ms-view") + page.evaluate(CONTRAST, f"{PANE} .ms-view")
            if SHOTS:
                page.locator(f"{PANE} .ms-view").screenshot(path=str(SHOTS / f"e4_{style}_read.png"))
            page.locator(f"{PANE} .rel-mode[data-mode=write]").click()
            faults += [f"{style}: {f}" for f in found]
        check("all four styles: names and contrast, writing, the menu, reading", not faults, "; ".join(map(str, faults[:4])))
        api.patch(W, json={"style": original_style})
        browser.close()
finally:
    fixture_world.delete(api, world)
    for w in api.get("/api/trash/worlds").json()["worlds"]:
        if w["title"] == "Regression fixture":
            api.delete(f"/api/trash/worlds/{w['entry']}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
