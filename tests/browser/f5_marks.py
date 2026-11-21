"""F5 in Edge: card names marked in writing. A throwaway world on the scratch server
(port 8765), placeholder strings only.

Usage: f5_marks.py <screenshot dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

shots = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Ffive check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, type_="character", **extra):
    made = api.post(f"{W}/cards", json={"type": type_, "title": title}).json()
    if extra:
        made = api.patch(f"{W}/cards/{made['id']}", json=extra).json()
    return made


language = api.post(f"{W}/languages", data={"name": "Testlang", "script": "none"}).json()
api.patch(f"{W}/documents/{language['id']}", json={"data": {"detect": True}})
for spelling, gloss in (("zub", "a river stone"), ("taln ar", "the long road"), ("varn hold", "a keep"), ("bay kip", "a cove")):
    api.post(f"{W}/languages/{language['id']}/words", json={"spelling": spelling, "senses": [{"definition": gloss}]})

kalud = card("Kalud", "place", aliases=["The Reach"], body=[fixture_world.text_row("Overview", "A windy coast where Kalud stands.")])
zub = card("Zub", "item")                       # same span as the word "zub"
river = card("Zub River", "place")              # contains the word "zub"
taln = card("Taln")                             # inside the word "taln ar"
old = card("Old Varn", "place")                 # partly overlaps "varn hold" (word is longer)
bay = card("Red Bay", "place")                  # partly overlaps "bay kip" (equal length: the card)
keep_a = card("Keep", "place")
keep_b = card("Keep", "item")
quiet = card("Rose", track_mentions=False)
secret = card("Hidden Vale", "place", visible=False, body=[fixture_world.text_row("", "Nobody goes there.")])
short = card("Al")
ctype = next(t for t in api.get(f"{W}/card-types").json() if t["id"] == "character")
TEXT_KEY = next(f["key"] for f in ctype["fields"] if f["kind"] == "text")
typed_in = card("Typed in", "character", properties=[TEXT_KEY], fields={TEXT_KEY: ""})
BODY = ("Kalud and the reach. A zub, the Zub River, taln ar and Taln. Old Varn hold. Red Bay kip. "
        "Keep. A rose. Hidden Vale. Al went. Kaludian.")
writer = card("Writer", body=[fixture_world.text_row("", BODY)])


def names(page):
    return sorted(page.evaluate("[...(CSS.highlights.get('mention') || [])].map((r) => r.toString())"))


def words(page):
    return sorted(page.evaluate("[...(CSS.highlights.get('lexicon') || [])].map((r) => r.toString())"))


def point(page, text):
    """The middle of the first marked range reading `text`, in either layer."""
    return page.evaluate("""(t) => { const r = [...CSS.highlights.get('mention'), ...CSS.highlights.get('lexicon'),
      ...CSS.highlights.get('mention-hover'), ...CSS.highlights.get('lexicon-hover')].find((x) => x.toString() === t);
      const b = r.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; }""", text)


def caret_in(page, text, offset=1):
    page.evaluate("""([t, k]) => { const el = document.querySelector('.pane.is-active .section-body'); const node = el.firstChild;
      const at = node.data.indexOf(t) + k; el.focus(); const r = document.createRange(); r.setStart(node, at); r.collapse(true);
      getSelection().removeAllRanges(); getSelection().addRange(r); }""", [text, offset])


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1600, "height": 950})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        pane = ".pane.is-active"
        announced = lambda: page.evaluate("document.getElementById('announcer').textContent")  # noqa: E731
        page.evaluate(f"worldbuilder.workspace.open('card', '{writer['id']}')")
        page.wait_for_selector(f"{pane} .section-body")
        page.wait_for_function("(CSS.highlights.get('mention')?.size || 0) > 0 && (CSS.highlights.get('lexicon')?.size || 0) > 0", timeout=8000)

        # --- what's marked, and the overlap rule ---
        got = names(page)
        check("card names and aliases are marked as whole words, ignoring case",
              {"Kalud", "the reach", "Hidden Vale"} - set(got) == set() and "Kaludian" not in " ".join(got), str(got))
        check("track_mentions off and names under 3 characters aren't marked", "rose" not in got and "Al" not in got, str(got))
        check("identical span: the card name shows, not the word", "zub" in got and "zub" not in words(page), f"{got} / {words(page)}")
        check("one inside another: the outer wins (Zub River over zub; taln ar over the taln in it)",
              "Zub River" in got and "taln ar" in words(page) and got.count("Taln") == 1 and "taln" not in got, f"{got} / {words(page)}")
        check("partly overlapping: the longer wins (Varn hold over Old Varn)", "Varn hold" in words(page) and "Old Varn" not in got)
        check("partly overlapping, equal length: the card name (Red Bay over bay kip)", "Red Bay" in got and "bay kip" not in words(page))
        check("the text has no markup added", page.evaluate(f"document.querySelector('{pane} .section-body').children.length") == 0)

        # A card's own name isn't marked in its own text.
        page.evaluate(f"worldbuilder.workspace.open('card', '{kalud['id']}', {{ beside: true }})")
        page.wait_for_function("[...document.querySelectorAll('.pane .section-body')].length === 2")
        page.wait_for_timeout(500)
        own = page.evaluate(f"""[...CSS.highlights.get('mention')].filter((r) => r.startContainer.parentElement.closest('.pane.is-active')).map((r) => r.toString())""")
        check("a card's own name isn't marked in its own text", own == [], str(own))
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(300)

        # --- the preview ---
        x, y = point(page, "Kalud")
        page.mouse.move(x, y)
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-card", timeout=4000)
        tip = page.locator(".lx-tip").inner_text()
        check("hover shows the card's preview: type, title, aliases, first lines", "Place" in tip and "Kalud" in tip
              and "Also called The Reach" in tip and "Overview: A windy coast" in tip, tip)
        check("the hovered name brightens (its own highlight)", page.evaluate("CSS.highlights.get('mention-hover').size") == 1)
        check("the preview never takes the pointer", page.evaluate("getComputedStyle(document.querySelector('.lx-tip')).pointerEvents") == "none")
        check("no dictionary line when no word is hidden", "Also in" not in tip)
        check("names and contrast in the preview", not page.evaluate(UNNAMED, ".lx-tip") and not page.evaluate(CONTRAST, ".lx-tip"),
              str(page.evaluate(CONTRAST, ".lx-tip")))
        page.screenshot(path=str(shots / "f5-preview.png"))
        page.mouse.move(5, 5)
        x, y = point(page, "zub")
        page.mouse.move(x, y)
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-also", timeout=4000)
        check("a card name hiding a dictionary word shows it: Also in Testlang", "Also in Testlang:" in page.locator(".lx-tip").inner_text()
              and "a river stone" in page.locator(".lx-tip").inner_text())
        page.mouse.move(5, 5)
        x, y = point(page, "Hidden Vale")
        page.mouse.move(x, y)
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-card", timeout=4000)
        check("a hidden card is marked like any other, its preview says so", "Hidden from readers" in page.locator(".lx-tip").inner_text())
        page.mouse.move(5, 5)

        # The preview is never older than the card pane: unsaved typing shows.
        page.evaluate(f"worldbuilder.workspace.open('card', '{kalud['id']}', {{ beside: true }})")
        page.wait_for_function("document.querySelectorAll('.pane .section-body').length === 2")
        kalud_body = page.locator(f"{pane} .section-body")
        kalud_body.click()
        page.keyboard.press("Control+Home")
        page.keyboard.type("Freshly typed. ")
        writer_pane = page.locator(".pane").nth(0)
        x, y = page.evaluate("""() => { const r = [...CSS.highlights.get('mention')].find((x) => x.toString() === 'Kalud'
          && x.startContainer.parentElement.closest('.pane') === document.querySelectorAll('.pane')[0]);
          const b = r.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; }""")
        page.mouse.move(x, y)
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-card", timeout=4000)
        check("the preview shows text typed in the card's pane, even before it's saved",
              "Freshly typed." in page.locator(".lx-tip").inner_text(), page.locator(".lx-tip").inner_text())
        page.mouse.move(5, 5)
        page.wait_for_timeout(800)
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(300)

        # --- the keyboard: Ctrl+. and Ctrl/Cmd+Enter ---
        page.evaluate("""() => { window.__prevented = []; window.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === '.') window.__prevented.push([e.key, e.ctrlKey || e.metaKey, e.defaultPrevented]); }); }""")
        caret_in(page, "Kalud")
        page.keyboard.press("Control+.")
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-card", timeout=3000)
        page.wait_for_timeout(100)
        check("Ctrl+. inside a name shows the preview and reads it out", "Kalud, Place" in announced() and "Ctrl+Enter opens it beside" in announced(), announced())
        page.keyboard.press("Escape")
        panes = page.evaluate("worldbuilder.workspace.panes.length")
        caret_in(page, "Kalud")
        page.keyboard.press("Control+Enter")
        page.wait_for_function(f"worldbuilder.workspace.panes.length === {panes + 1}")
        page.wait_for_timeout(100)
        check("Ctrl+Enter inside a name opens the card beside and says so", page.evaluate("worldbuilder.workspace.activePane.tabKey") == f"card:{kalud['id']}"
              and "Opened Kalud beside" in announced() and page.evaluate("window.__prevented.at(-1)") == ["Enter", True, True], announced())
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(300)
        caret_in(page, "Red Bay")
        page.keyboard.press("Meta+Enter")
        page.wait_for_function(f"worldbuilder.workspace.panes.length === {panes + 1}")
        check("Cmd+Enter does the same", page.evaluate("worldbuilder.workspace.activePane.tabKey") == f"card:{bay['id']}")
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(300)
        caret_in(page, "Keep")
        page.keyboard.press("Control+Enter")
        page.wait_for_selector(".menu")
        items = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => b.textContent)")
        check("a name shared by two cards opens a menu to choose", len(items) == 2 and all(i.startswith("Keep") for i in items), str(items))
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        check("Escape closes it and puts the caret back in the text",
              page.evaluate("document.activeElement.classList.contains('section-body') && getSelection().focusNode.data.indexOf('Keep') + 1 === getSelection().focusOffset"))
        before_text = fixture_world.texts(api.get(f"{W}/cards/{writer['id']}").json()["card"])[0][1]
        caret_in(page, "Kaludian", 3)  # not a name
        page.keyboard.press("Control+Enter")
        check("Ctrl+Enter outside a name is left alone", page.evaluate("window.__prevented.at(-1)") == ["Enter", True, False])
        caret_in(page, "Kalud", 2)
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{writer['id']}').status === 'saved'", timeout=6000)
        page.wait_for_timeout(800)
        after_text = fixture_world.texts(api.get(f"{W}/cards/{writer['id']}").json()["card"])[0][1]
        check("plain Enter inside a name still breaks the line", after_text == before_text.replace("Kalud", "Ka\nlud", 1), repr(after_text[:30]))
        page.keyboard.press("Backspace")
        page.wait_for_timeout(1200)

        # Ctrl+click.
        x, y = point(page, "Hidden Vale")
        panes = page.evaluate("worldbuilder.workspace.panes.length")
        page.keyboard.down("Control")
        page.mouse.click(x, y)
        page.keyboard.up("Control")
        page.wait_for_function(f"worldbuilder.workspace.panes.length === {panes + 1}")
        check("Ctrl+click on a name opens the card beside", page.evaluate("worldbuilder.workspace.activePane.tabKey") == f"card:{secret['id']}")
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(300)

        # --- live changes: a rename, an alias ---
        api.patch(f"{W}/cards/{river['id']}", json={"title": "Zub Stream"})
        page.evaluate(f"worldbuilder.store.refreshCard('{river['id']}')")
        page.wait_for_function("![...CSS.highlights.get('mention')].some((r) => r.toString() === 'Zub River')", timeout=5000)
        check("a renamed card's old name stops being marked, without a reload", "zub" in words(page) or "zub" in names(page))
        page.evaluate(f"worldbuilder.store.setCard({{...worldbuilder.store.cachedCard('{taln['id']}') || {{}}, id: '{taln['id']}', type: 'character', title: 'Taln', aliases: ['went'], tags: [], revision: 99, updated_at: 'x'}}, 'server')")
        page.wait_for_function("[...CSS.highlights.get('mention')].some((r) => r.toString() === 'went')", timeout=5000)
        check("a new alias is marked at once (from the store's summaries)", True)

        # --- typing in a marked one-line property (P3) ---
        page.evaluate(f"worldbuilder.workspace.open('card', '{typed_in['id']}', {{ focus: true }})")
        field = f"{pane} .prop-text:not(.is-multiline)"
        page.wait_for_selector(field)
        page.locator(field).first.click()
        in_field = lambda: sorted(page.evaluate("""(sel) => [...CSS.highlights.get('mention')].filter((r) => r.startContainer.parentElement.closest(sel)).map((r) => r.toString())""", field))  # noqa: E731
        page.keyboard.type("Guard of Kalu")
        check("typing in a one-line property: not marked until the name is whole", in_field() == [], str(in_field()))
        page.keyboard.type("d and the reach, a bay kip")
        page.wait_for_function("(sel) => [...CSS.highlights.get('mention')].filter((r) => r.startContainer.parentElement.closest(sel)).length === 2", arg=field, timeout=3000)
        check("...then names and aliases mark as they're typed", in_field() == ["Kalud", "the reach"], str(in_field()))
        check("...and no dictionary word", not page.evaluate("""(sel) => [...CSS.highlights.get('lexicon')].some((r) => r.startContainer.parentElement.closest(sel))""", field))
        text = "Guard of Kalud and the reach, a bay kip"
        check("...the text is exactly as typed, with no markup added", page.locator(field).first.inner_text() == text and page.evaluate("(sel) => document.querySelector(sel).children.length", field) == 0, page.locator(field).first.inner_text())
        check("...the caret stays at the end, in the field", page.evaluate("""(sel) => { const s = getSelection(); return document.querySelector(sel).contains(s.focusNode) && s.isCollapsed && s.focusOffset === s.focusNode.data.length; }""", field))
        page.keyboard.press("Home")
        page.keyboard.type("Old ")
        page.wait_for_timeout(100)
        check("...typing before a mark moves it, still on the name", in_field() == ["Kalud", "the reach"], str(in_field()))
        page.wait_for_timeout(1500)
        check("...and it's saved as typed", api.get(f"{W}/cards/{typed_in['id']}").json()["card"]["fields"][TEXT_KEY] == f"Old {text}")
        page.evaluate(f"worldbuilder.workspace.open('card', '{writer['id']}', {{ focus: true }})")
        page.wait_for_selector(f"{pane} .section-body")
        page.wait_for_timeout(300)

        # --- tag chips reuse the preview ---
        api.patch(f"{W}/cards/{writer['id']}", json={"tags": ["Kalud"]})
        page.evaluate(f"worldbuilder.store.refreshCard('{writer['id']}')")
        page.wait_for_selector(f"{pane} .chip-row.tags .tag-card")
        page.locator(f"{pane} .chip-row.tags .tag-card").hover()
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-card", timeout=4000)
        check("hovering a tag chip's card button shows the same preview", "Also called The Reach" in page.locator(".lx-tip").inner_text())
        page.mouse.move(5, 5)

        # --- the switch ---
        page.locator("#world-menu").click()
        item = page.locator(".menu .menu-item", has_text="Mark card names in writing")
        check("the world menu has the switch, on by default", item.get_attribute("aria-checked") == "true")
        item.click()
        page.wait_for_function("CSS.highlights.get('mention').size === 0", timeout=4000)
        check("turning it off removes the marks (dictionary marks stay)", words(page) != [])
        page.wait_for_timeout(600)
        page.reload()
        page.wait_for_selector(f"{pane} .section-body")
        page.wait_for_function("(CSS.highlights.get('lexicon')?.size || 0) > 0", timeout=8000)
        page.wait_for_timeout(500)
        check("off is remembered for this world across a reload", page.evaluate("CSS.highlights.get('mention').size") == 0)
        page.locator("#world-menu").click()
        page.locator(".menu .menu-item", has_text="Mark card names in writing").click()
        page.wait_for_function("CSS.highlights.get('mention').size > 0", timeout=4000)
        check("and on again", True)

        # --- the look in each style (screenshots, checked by eye) ---
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(f"{pane} .section-body")
            page.wait_for_function("(CSS.highlights.get('mention')?.size || 0) > 0", timeout=8000)
            page.wait_for_timeout(500)
            page.locator(f"{pane} .section-body").screenshot(path=str(shots / f"f5-look-{style}.png"))
        api.patch(W, json={"style": "classic"})

        check("no page or console errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
