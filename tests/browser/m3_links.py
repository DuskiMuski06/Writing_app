"""M3 in Edge: links and marks in a chapter. Card names marked only as spelled,
dictionary words as in card text, nothing marked twice inside a link; links
drawn by their state (reaching one thing, missing, ambiguous) and said in words
in their tooltip and the side panel; opening a card, a chapter or a tag from a
link; choosing for an ambiguous link (one, or all with the count, a history
copy and one Undo); the [[ list (filtering, kinds, the alias typed, an untitled
chapter, Escape, no paired brackets, one Ctrl+Z); a rename never rewriting the
text; composition with marks on; Reading mode; names and contrast in all four
styles. Against the scratch server on 8765 (a copy of the data, never the real
one), in the frozen fixture world, removed at the end. Synthetic filler only.

Usage: m3_links.py"""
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
kel = card("Kel")
kel2 = card("Kél", "place")
ember = card("Ember", "place")
quiet = card("Hidden One", track_mentions=False)
card("Tagged", tags=["Magic"])
language = api.post(f"{W}/languages", data={"name": "Testlang", "script": "none"}).json()
api.patch(f"{W}/documents/{language['id']}", json={"data": {"detect": True}})
api.post(f"{W}/languages/{language['id']}/words", json={"spelling": "zub", "senses": [{"definition": "a river stone"}]})
plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
c1, c2, c3, c4 = [api.post(f"{W}/documents/{plan}/chapters", json={"title": t}).json()["chapter_id"]
                  for t in ("First", "Crossing", "Ember", "")]
START = ("Varn walked. varn lower. Old Man came with a Zub. [[Varn]] and [[Old Man|him]].\n"
         "[[Nobody]] then [[Kel]] and [[Crossing]] and [[#magic]].\n"
         "Dal [[Hidden One]] and [[Varn]] again.")
TEXT_URL = f"{W}/documents/{plan}/chapters/{c1}/text"
api.put(TEXT_URL, json={"text": START, "base_revision": 0})
PANE = ".pane.is-active"
EDITOR = f"{PANE} .ms-text"
READ = f"import('/static/js/manuscript/text.js').then((m) => m.readText(document.querySelector('{EDITOR}')))"
HL = """(name) => [...(CSS.highlights.get(name) || [])].filter((r) => r.startContainer.parentElement?.closest('.pane.is-active'))
  .map((r) => r.toString()).sort()"""


def marks(page, name):
    return page.evaluate(HL, name)


def point(page, text, names=("ms-link", "ms-link-missing", "ms-link-ambiguous", "mention")):
    return page.evaluate("""([t, names]) => { const r = names.flatMap((n) => [...(CSS.highlights.get(n) || []), ...(CSS.highlights.get(n + '-hover') || [])])
      .find((x) => x.toString() === t && x.startContainer.parentElement?.closest('.pane.is-active'));
      const b = r.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; }""", [text, list(names)])


def server_text():
    return api.get(TEXT_URL).json()["text"]


def wait_saved(page, expected, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if server_text() == expected:
            return True
        page.wait_for_timeout(150)
    return False


def until(page, test, timeout=6):
    end = time.time() + timeout
    while time.time() < end:
        if test():
            return True
        page.wait_for_timeout(100)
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

        def open_chapter(chapter=c1):
            page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{chapter}', {{focus: true}})")
            page.wait_for_function(f"document.querySelector('{EDITOR}')?.children.length > 1")
            page.wait_for_timeout(700)

        def end_of_text():
            page.locator(f"{EDITOR} > div").last.click()
            page.keyboard.press("Control+End")

        open_chapter()

        # --- automatic marks ---
        names = marks(page, "mention")
        check("card names are marked only as spelled on the card (Varn, not varn), aliases too",
              names == ["Old Man", "Varn"], str(names))
        check("dictionary words are marked as in card text, ignoring case", marks(page, "lexicon") == ["Zub"], str(marks(page, "lexicon")))
        check("nothing is marked twice inside a link (no card name or word inside [[ ]])",
              all("[[" not in n for n in names) and names.count("Varn") == 1)

        # --- links, by state ---
        ok = marks(page, "ms-link")
        check("links reaching one thing: a card, an alias with shown text, a chapter, a tag, a card with Find mentions off",
              ok == sorted(["[[Varn]]", "[[Old Man|him]]", "[[Crossing]]", "[[#magic]]", "[[Hidden One]]", "[[Varn]]"]), str(ok))
        check("a link to nothing: Missing target", marks(page, "ms-link-missing") == ["[[Nobody]]"])
        check("a link two cards share: Ambiguous", marks(page, "ms-link-ambiguous") == ["[[Kel]]"])
        shapes = page.evaluate("""() => [...document.styleSheets].flatMap((s) => { try { return [...s.cssRules]; } catch { return []; } })
          .filter((r) => /::highlight\\(ms-link(-missing|-ambiguous)?\\)/.test(r.selectorText || '')).map((r) => r.selectorText + ' ' + r.style.textDecoration)""")
        check("the three states differ in shape (solid, dashed, double), not only in colour",
              any("missing" in s and "dashed" in s for s in shapes) and any("ambiguous" in s and "double" in s for s in shapes)
              and any(s.startswith("::highlight(ms-link) ") and "solid" in s for s in shapes), str(shapes))

        # --- tooltips, in words ---
        x, y = point(page, "[[Nobody]]")
        page.mouse.move(x, y)
        page.wait_for_selector(".lx-tip:not([hidden]) .ms-link-tip", timeout=4000)
        tip = page.locator(".lx-tip").inner_text()
        check("hovering a missing link says so in words", "Missing target" in tip and "named “Nobody”" in tip, tip)
        page.mouse.move(5, 5)
        x, y = point(page, "[[Kel]]")
        page.mouse.move(x, y)
        page.wait_for_selector(".lx-tip:not([hidden]) .ms-link-tip", timeout=4000)
        tip = page.locator(".lx-tip").inner_text()
        check("hovering an ambiguous link lists what shares the name", "Ambiguous" in tip and "Kel (Character)" in tip and "Kél (Place)" in tip, tip)
        page.mouse.move(5, 5)
        x, y = point(page, "[[Crossing]]")
        page.mouse.move(x, y)
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-card", timeout=4000)
        check("a chapter link's preview names the chapter", "Chapter 2: Crossing" in page.locator(".lx-tip").inner_text())
        check("names and contrast in a link's preview", not page.evaluate(UNNAMED, ".lx-tip") and not page.evaluate(CONTRAST, ".lx-tip"),
              str(page.evaluate(CONTRAST, ".lx-tip")))
        page.mouse.move(5, 5)

        # --- opening from a link ---
        x, y = point(page, "[[Crossing]]")
        page.mouse.click(x, y)
        page.wait_for_function("document.querySelector('.pane.is-active .ms-title')?.textContent === 'Chapter 2: Crossing'", timeout=5000)
        check("a click on a chapter link opens that chapter's writing page", True)
        open_chapter()
        x, y = point(page, "[[Varn]]")
        page.mouse.click(x, y)
        page.wait_for_function("worldbuilder.workspace.activePane?.tabKey?.startsWith('card:')", timeout=5000)
        check("a click on a card link opens the card", page.evaluate("worldbuilder.workspace.activePane.tabKey") == f"card:{varn}")
        open_chapter()
        x, y = point(page, "[[#magic]]")
        page.mouse.click(x, y)
        page.wait_for_selector(".doc-filter-note", timeout=5000)
        check("a click on a tag link filters the sidebar by the tag", "#Magic" in page.locator(".doc-filter-note").inner_text())
        page.locator(".doc-filter-note .link-button").click()
        x, y = point(page, "[[Hidden One]]")
        page.keyboard.down("Control")
        page.mouse.click(x, y)
        page.keyboard.up("Control")
        page.wait_for_function("worldbuilder.workspace.panes.length === 2", timeout=5000)
        check("Ctrl+click opens beside, and reaches a card with Find mentions off",
              any(pane["tabKey"] == f"card:{quiet}" for pane in page.evaluate("worldbuilder.workspace.panes.map((p) => ({ tabKey: p.tabKey }))")))
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.panes.find((p) => p.tabKey?.startsWith('card:')))")
        open_chapter()

        # --- the side panel ---
        panel = page.locator(f"{PANE} .ms-links")
        summary = panel.locator(".ms-links-summary").inner_text()
        check("the side panel counts the links and the problems in words", summary == "8 links · 1 with a missing target · 1 ambiguous", summary)
        rows = panel.locator(".ms-link-row")
        first, second = rows.nth(0).inner_text(), rows.nth(1).inner_text()
        check("problems first: Missing target, then Ambiguous with its choices",
              "[[Nobody]]" in first and "Missing target" in first and "[[Kel]]" in second and "Ambiguous" in second and "Which one?" in second, f"{first} / {second}")
        check("names and contrast in the side panel", not page.evaluate(UNNAMED, f"{PANE} .ms-side") and not page.evaluate(CONTRAST, f"{PANE} .ms-side"),
              f"{page.evaluate(UNNAMED, f'{PANE} .ms-side')} {page.evaluate(CONTRAST, f'{PANE} .ms-side')}")
        varn_row = panel.locator(".ms-link-row", has_text="Varn").first.locator(".ms-link-jump")
        varn_row.click()
        picked = [page.evaluate("getSelection().toString()")]
        varn_row.click()
        picked.append(page.evaluate("getSelection().toString()"))
        varn_row.click()
        picked.append(page.evaluate("getSelection().toString()"))
        offsets = page.evaluate(f"import('/static/js/manuscript/text.js').then((m) => m.selectionOffsets(document.querySelector('{EDITOR}')).from)")
        check("a row goes to each use of its link in turn, round to the first",
              picked == ["[[Varn]]", "[[Varn]]", "[[Varn]]"] and offsets == START.index("[[Varn]]"), f"{picked} {offsets}")

        # --- an ambiguous link: one use, then all of them ---
        panel.locator(".ms-link-row", has_text="[[Kel]]").get_by_role("button", name="Kél (Place)").click()
        page.wait_for_timeout(300)
        one = START.replace("[[Kel]]", f"[[card:@{kel2}|Kel]]")
        check("choosing for one ambiguous link points it with a form that reaches only it, its words kept",
              page.evaluate(READ) == one, page.evaluate(READ))
        page.keyboard.press("Control+z")
        check("...and one Ctrl+Z puts it back", page.evaluate(READ) == START, page.evaluate(READ)[-60:])
        end_of_text()
        page.keyboard.type(" [[Kel|him]]")
        two = START + " [[Kel|him]]"
        check("typed: a second ambiguous link", wait_saved(page, two))
        page.wait_for_timeout(800)
        panel.locator(".ms-link-row", has_text="[[Kel]]").get_by_role("button", name="Kel (Character)").click()
        sure = page.locator("dialog.dialog").last
        check("pointing all of them asks first, with the count", "all 2 links" in sure.inner_text() and "version history" in sure.inner_text(), sure.inner_text())
        sure.get_by_role("button", name="Point them").click()
        both = two.replace("[[Kel]]", f"[[card:@{kel}|Kel]]").replace("[[Kel|him]]", f"[[card:@{kel}|him]]")
        check("...both point at the one chosen, each keeping its words", until(page, lambda: page.evaluate(READ) == both), page.evaluate(READ)[-80:])
        kept = [row for row in api.get(f"{W}/history/chapter/{plan}/{c1}").json()["versions"] if row.get("note", "").startswith("Before pointing")]
        check("...the chapter as it was is in its version history, labelled", kept and kept[0]["note"] == "Before pointing [[Kel]] at Kel", str(kept[:1]))
        page.keyboard.press("Control+z")
        check("...and one Undo puts them all back", until(page, lambda: page.evaluate(READ) == two), page.evaluate(READ)[-80:])

        # --- the [[ list ---
        end_of_text()
        page.keyboard.type(" [[Cro")
        picker = page.locator(".ms-picker")
        check("typing [[ opens the list; what follows filters it", picker.is_visible() and "Chapter 2: Crossing" in picker.inner_text(), picker.inner_text() if picker.is_visible() else "hidden")
        check("...the text box points at the list and its chosen option",
              page.get_attribute(EDITOR, "aria-controls") == picker.get_attribute("id")
              and page.get_attribute(EDITOR, "aria-activedescendant") == picker.locator("[role=option][aria-selected=true]").get_attribute("id"))
        check("...and nothing pairs the brackets", page.evaluate(READ).endswith(" [[Cro"))
        page.keyboard.press("Enter")
        check("Enter links the chosen one: [[Crossing]]", page.evaluate(READ).endswith(" [[Crossing]]") and not picker.is_visible())
        page.keyboard.press("Control+z")
        check("...one Ctrl+Z gives back what was typed", page.evaluate(READ).endswith(" [[Cro"), page.evaluate(READ)[-20:])
        page.keyboard.press("End")  # the undone text comes back selected
        for _ in " [[Cro":
            page.keyboard.press("Backspace")
        page.keyboard.type(" [[Emb")
        options = [o.strip() for o in picker.locator("[role=option] .ms-picker-name").all_inner_texts()]
        check("a card and a chapter with one name are both listed", "Ember" in options and "Chapter 3: Ember" in options, str(options))
        page.keyboard.press("Enter")
        check("...the card: [[card:Ember]], the shortest link that reaches only it", page.evaluate(READ).endswith(" [[card:Ember]]"), page.evaluate(READ)[-30:])
        page.keyboard.type(" [[Emb")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Tab")
        check("...the chapter (Down, then Tab): [[chapter:Ember]]", page.evaluate(READ).endswith(" [[chapter:Ember]]"), page.evaluate(READ)[-30:])
        page.keyboard.type(" [[old m")
        page.keyboard.press("Enter")
        check("an alias typed is kept when it reaches only its card: [[Old Man]]", page.evaluate(READ).endswith(" [[Old Man]]"), page.evaluate(READ)[-30:])
        page.keyboard.type(" [[kel")
        page.keyboard.press("Enter")
        check("a name two cards share: the id form, the name kept as its words",
              page.evaluate(READ).endswith(f" [[card:@{kel}|Kel]]"), page.evaluate(READ)[-40:])
        page.keyboard.type(" [[Chapter 4")
        page.keyboard.press("Enter")
        check("an untitled chapter: [[chapter:@id|Chapter 4]]", page.evaluate(READ).endswith(f" [[chapter:@{c4}|Chapter 4]]"), page.evaluate(READ)[-40:])
        page.keyboard.type(" [[#ma")
        page.keyboard.press("Enter")
        check("a tag: [[#Magic]]", page.evaluate(READ).endswith(" [[#Magic]]"), page.evaluate(READ)[-20:])
        page.keyboard.type(" [[zzqq")
        check("nothing matching says so", "Nothing is named “zzqq”" in picker.inner_text())
        page.keyboard.press("Escape")
        check("Escape closes the list and leaves the text as typed", not picker.is_visible() and page.evaluate(READ).endswith(" [[zzqq"))
        page.keyboard.type("]]")
        page.wait_for_timeout(400)
        check("closing it by hand makes a link, marked as missing", "[[zzqq]]" in marks(page, "ms-link-missing"))
        before_names = page.evaluate(READ)

        # --- composition with marks on ---
        page.keyboard.press("Enter")
        page.keyboard.type("Varn ")
        cdp = page.context.new_cdp_session(page)
        cdp.send("Input.imeSetComposition", {"text": "´", "selectionStart": 1, "selectionEnd": 1})
        cdp.send("Input.insertText", {"text": "é"})
        cdp.send("Input.insertText", {"text": " ¿qué? ¡sí! ñandú"})
        page.wait_for_timeout(900)
        composed = before_names + "\nVarn é ¿qué? ¡sí! ñandú"
        check("composition and ¿ ¡ ñ with marks on: the text exact, the name beside it marked", page.evaluate(READ) == composed
              and marks(page, "mention").count("Varn") == 2, page.evaluate(READ)[-30:])
        check("...and saved", wait_saved(page, composed))

        # --- a rename never rewrites the text ---
        api.patch(f"{W}/cards/{varn}", json={"title": "Varno"})
        page.evaluate(f"worldbuilder.store.refreshCard('{varn}')")
        check("a card renamed: its old-name links become missing, without a reload",
              until(page, lambda: marks(page, "ms-link-missing").count("[[Varn]]") == 2), str(marks(page, "ms-link-missing")))
        check("...and the text isn't changed", page.evaluate(READ) == composed and server_text() == composed)
        api.patch(f"{W}/cards/{varn}", json={"title": "Varn"})
        page.evaluate(f"worldbuilder.store.refreshCard('{varn}')")
        check("...named back, they reach it again", until(page, lambda: marks(page, "ms-link").count("[[Varn]]") == 2))

        # --- Reading mode ---
        page.locator(f"{PANE} .rel-mode", has_text="Read").click()
        reading = page.locator(f"{PANE} .ms-read").inner_text()
        check("Reading mode reads links as words: shown text, names, an id form by its card",
              "[[" not in reading and "Varn and him." in reading and "Nobody then Kel and Crossing and magic." in reading
              and [line for line in reading.splitlines() if line.strip()][-2].endswith("him Ember Ember Old Man Kel Chapter 4 Magic zzqq"), reading[-160:])
        page.locator(f"{PANE} .rel-mode", has_text="Write").click()

        # --- the four styles: the marks, the panel and the list ---
        original_style = api.get(W).json()["style"]
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_chapter()
            end_of_text()
            page.keyboard.type(" [[")
            page.wait_for_selector(".ms-picker:not([hidden])")
            for root in (f"{PANE} .ms-view", ".ms-picker"):
                faults += [f"{style} {root}: {f}" for f in page.evaluate(UNNAMED, root) + page.evaluate(CONTRAST, root)]
            if page.evaluate("document.documentElement.dataset.style") != style or len(marks(page, "ms-link-missing")) < 1:
                faults.append(f"{style}: style or marks not shown")
            page.keyboard.press("Escape")
            page.keyboard.press("Backspace")
            page.keyboard.press("Backspace")
            page.keyboard.press("Backspace")
        check("all four styles: names and contrast with marks, the side panel and the [[ list", not faults, "; ".join(map(str, faults[:4])))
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
