"""F7 in Edge: a plain click on a card name marked in writing opens that card. A
throwaway world on the scratch server (port 8765), placeholder strings only.

Usage: f7_click.py <screenshot dir>"""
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
world = api.post("/api/worlds", json={"name": "Fseven check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []
WAIT = 900  # ms: well past the click's wait for a second click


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
zub = api.post(f"{W}/languages/{language['id']}/words", json={
    "spelling": "zub", "senses": [{"definition": "a river stone", "example": "They met at Kalud today."}]}).json()["word"]

kalud = card("Kalud", "place", aliases=["The Reach"], body=[fixture_world.text_row("Overview", "A windy coast.")])
keep_a = card("Keep", "place")
keep_b = card("Keep", "item")
BODY = "Kalud stands by the sea.\nKeep the light here.\nPlain words follow and a zub too.\nThe last word is Kalud"
writer = card("Writer", "place", body=[fixture_world.text_row("", BODY)], fields={"features": "Seen from Kalud at dawn."})
api.patch(f"{W}/cards/{writer['id']}", json={"properties": ["features"]})

# P3: an alias in section text, and names and aliases in the three short fields.
ctype = next(t for t in api.get(f"{W}/card-types").json() if t["id"] == "character")
TEXT_KEY = next(f["key"] for f in ctype["fields"] if f["kind"] == "text")
fielded = card("Fielded", "character",
               body=[fixture_world.text_row("Kalud and Fielded and a zub", "We sailed past the reach today.")],
               properties=[TEXT_KEY], fields={TEXT_KEY: "Guard of the reach and a zub"},
               custom_properties=[{"id": "p1", "label": "Own", "value": "Kalud"}])

PANE = ".pane.is-active"
BODY_SEL = ".section-body"
HEADING_SEL = ".section-heading-text"
LINE_SEL = ".prop:not(.is-custom) .prop-text:not(.is-multiline)"
CUSTOM_SEL = ".prop.is-custom dd .prop-text"
PROP_SEL = ".prop-text.is-multiline"
EXAMPLE_SEL = ".lx-example"


def mark_point(page, text, within, nth=0, layer="mention"):
    """The middle of the nth marked range reading `text` inside `within` (in the active pane)."""
    return page.evaluate("""([t, w, n, layer]) => { const rs = [...CSS.highlights.get(layer), ...CSS.highlights.get(layer + '-hover')]
      .filter((x) => x.toString() === t && x.startContainer.parentElement.closest('.pane.is-active ' + w))
      .sort((a, b) => a.compareBoundaryPoints(Range.START_TO_START, b));
      const b = rs[n].getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2, b.left, b.right]; }""", [text, within, nth, layer])


def open_writer(page):
    page.evaluate(f"worldbuilder.workspace.open('card', '{writer['id']}', {{ focus: true }})")
    page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === 'card:{writer['id']}'")
    page.wait_for_selector(f"{PANE} {BODY_SEL}")
    page.wait_for_function("[...CSS.highlights.get('mention'), ...CSS.highlights.get('mention-hover')].some((r) => r.startContainer.parentElement.closest('.pane.is-active .section-body'))", timeout=8000)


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
        announced = lambda: page.evaluate("document.getElementById('announcer').textContent")  # noqa: E731
        active = lambda: page.evaluate("worldbuilder.workspace.activePane.tabKey")  # noqa: E731
        panes = lambda: page.evaluate("worldbuilder.workspace.panes.length")  # noqa: E731
        tabs = lambda: page.evaluate("worldbuilder.workspace.tabs.map((t) => t.key)")  # noqa: E731
        cursor = lambda sel: page.evaluate(f"getComputedStyle(document.querySelector('{PANE} {sel}')).cursor")  # noqa: E731
        selection = lambda: page.evaluate("[getSelection().isCollapsed, getSelection().toString()]")  # noqa: E731
        open_writer(page)
        writer_key = f"card:{writer['id']}"
        kalud_key = f"card:{kalud['id']}"

        # --- discoverability: the pointer and the preview's hint ---
        x, y, *_ = mark_point(page, "Kalud", BODY_SEL)
        page.mouse.move(x, y)
        page.wait_for_function(f"getComputedStyle(document.querySelector('{PANE} {BODY_SEL}')).cursor === 'pointer'", timeout=2000)
        check("on a card name the pointer is a hand", True)
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-hint", timeout=4000)
        hint = page.locator(".lx-tip .mp-hint").inner_text()
        check("the preview has the hint line", hint == "Click to open · Alt+click to place the cursor", hint)
        check("names and contrast in the preview with its hint", not page.evaluate(UNNAMED, ".lx-tip") and not page.evaluate(CONTRAST, ".lx-tip"),
              str(page.evaluate(CONTRAST, ".lx-tip")))
        page.screenshot(path=str(shots / "f7-hint.png"))
        px, py, *_ = mark_point(page, "zub", BODY_SEL, layer="lexicon")
        page.mouse.move(px - 60, py)  # plain text on the same line
        page.wait_for_function(f"getComputedStyle(document.querySelector('{PANE} {BODY_SEL}')).cursor === 'text'", timeout=2000)
        check("off the name it's the text cursor again", True)
        page.mouse.move(px, py)
        page.wait_for_timeout(200)
        check("a dictionary word keeps the text cursor", cursor(BODY_SEL) == "text", cursor(BODY_SEL))

        # --- a plain click opens the card, as the sidebar does ---
        x, y, *_ = mark_point(page, "Kalud", BODY_SEL)
        page.mouse.click(x, y)
        page.wait_for_timeout(100)
        check("not at once: it waits for a possible second click", active() == writer_key)
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{kalud_key}'", timeout=3000)
        page.wait_for_timeout(100)
        check("then a click on a name opens the card in the same pane", panes() == 1)
        check("...announced 'Opened Kalud.'", announced() == "Opened Kalud.", announced())
        check("...with focus in the card", page.evaluate(f"document.querySelector('{PANE}').contains(document.activeElement)"))

        # Already open beside: brought forward and focused, not opened twice.
        open_writer(page)
        page.evaluate(f"worldbuilder.workspace.open('card', '{kalud['id']}', {{ beside: true }})")
        page.wait_for_function("worldbuilder.workspace.panes.length === 2")
        page.locator(".pane").nth(0).locator(BODY_SEL).click(position={"x": 5, "y": 5})
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{writer_key}'")
        before_tabs = tabs()
        x, y, *_ = mark_point(page, "Kalud", BODY_SEL)
        page.mouse.click(x, y)
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{kalud_key}'", timeout=3000)
        page.wait_for_timeout(100)
        check("an already-open card is brought forward and focused, not opened twice",
              panes() == 2 and tabs() == before_tabs and page.evaluate(f"document.querySelector('{PANE}').contains(document.activeElement)"),
              f"{panes()} panes, {tabs()}")
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(300)
        open_writer(page)

        # Ctrl+click: beside, as in F5.
        x, y, *_ = mark_point(page, "Kalud", BODY_SEL)
        page.keyboard.down("Control")
        page.mouse.click(x, y)
        page.keyboard.up("Control")
        page.wait_for_function("worldbuilder.workspace.panes.length === 2", timeout=3000)
        page.wait_for_timeout(100)
        check("Ctrl+click opens it beside, announced", active() == kalud_key and announced() == "Opened Kalud beside.", announced())
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(300)

        # A name shared by two cards: the menu.
        x, y, *_ = mark_point(page, "Keep", BODY_SEL)
        page.mouse.click(x, y)
        page.wait_for_selector(".menu", timeout=3000)
        items = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => b.textContent)")
        check("a shared name opens the pick-one menu", len(items) == 2 and all(i.startswith("Keep") for i in items), str(items))
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        check("...Escape closes it and nothing opens", active() == writer_key)

        # --- clicks that must not open anything ---
        def nothing_opened(name):
            page.wait_for_timeout(WAIT)
            check(name, active() == writer_key and panes() == 1, f"{active()}, {panes()} panes")

        x, y, left, right = mark_point(page, "Kalud", BODY_SEL)
        page.keyboard.down("Alt")
        page.mouse.click(x, y)
        page.keyboard.up("Alt")
        caret = page.evaluate("[getSelection().isCollapsed, getSelection().focusNode.data.slice(0, getSelection().focusOffset)]")
        nothing_opened("Alt+click opens nothing...")
        check("...and puts the cursor in the name", caret[0] and caret[1].startswith("Kal") and len(caret[1]) <= 5, str(caret))

        page.mouse.dblclick(x, y)
        sel = selection()
        nothing_opened("a double click opens nothing, even after the wait")
        check("...and selects the word", not sel[0] and sel[1].strip() == "Kalud", str(sel))  # Windows takes the space after it too
        page.mouse.click(x, y, click_count=3)
        nothing_opened("a triple click opens nothing")

        page.mouse.click(px - 60, py)  # collapse the selection first: pressing inside one would drag it
        page.wait_for_timeout(WAIT)
        page.mouse.move(left + 2, y)  # drag from inside the name into plain text
        page.mouse.down()
        page.mouse.move(right + 120, y, steps=6)
        page.mouse.up()
        sel = selection()
        nothing_opened("dragging to select, starting in a name, opens nothing")
        check("...and selects the text", not sel[0] and sel[1].startswith(("Kalud s", "alud s", "lud s")), str(sel))
        page.mouse.move(left - 2, y + 30)  # from the next line, back across the name
        bx, by, *_ = mark_point(page, "Keep", BODY_SEL)
        page.mouse.move(bx + 60, by)
        page.mouse.down()
        page.mouse.move(left - 4, y, steps=8)
        page.mouse.up()
        nothing_opened("dragging across a name opens nothing")

        lx, ly, lleft, lright = mark_point(page, "Kalud", BODY_SEL, nth=1)  # the last word of the text
        page.mouse.click(lright + 200, ly)
        caret = page.evaluate("[getSelection().isCollapsed, document.activeElement.classList.contains('section-body')]")
        nothing_opened("a click in the blank space after a line's last name opens nothing")
        check("...and places the cursor", caret == [True, True], str(caret))

        page.mouse.click(px - 60, py)
        caret = page.evaluate("[getSelection().isCollapsed, getSelection().focusNode?.parentElement?.closest('.section-body') !== null]")
        nothing_opened("a click on plain text opens nothing...")
        check("...and places the cursor there", caret == [True, True], str(caret))
        page.mouse.click(px, py)
        nothing_opened("a click on a dictionary word only places the cursor")

        # --- the long-text property and a word's example ---
        x, y, *_ = mark_point(page, "Kalud", PROP_SEL)
        page.mouse.click(x, y)
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{kalud_key}'", timeout=3000)
        check("a click on a name in a long-text property opens the card", True)
        page.evaluate(f"worldbuilder.workspace.open('language', '{language['id']}', {{ focus: true }})")
        page.wait_for_selector(f"{PANE} .lx-row")
        page.locator(f"{PANE} .lx-row", has_text="zub").first.click()
        page.wait_for_selector(f"{PANE} {EXAMPLE_SEL}")
        page.wait_for_function("[...CSS.highlights.get('mention')].some((r) => r.startContainer.parentElement.closest('.pane.is-active .lx-example'))", timeout=8000)
        lang_key = page.evaluate("worldbuilder.workspace.activePane.tabKey")
        # Unsaved typing in the example survives the click.
        page.locator(f"{PANE} {EXAMPLE_SEL}").first.click(position={"x": 3, "y": 5})
        page.keyboard.press("Home")
        page.keyboard.type("Fresh. ")
        x, y, *_ = mark_point(page, "Kalud", EXAMPLE_SEL)
        page.mouse.click(x, y)
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{kalud_key}'", timeout=3000)
        check("a click on a name in a word's example opens the card", lang_key != kalud_key)
        page.wait_for_timeout(1500)
        example = api.get(f"/api/worlds/{world}/languages/{language['id']}/words/{zub['id']}").json()
        example = (example.get("word") or example)["senses"][0]["example"]
        check("text typed in the example just before the click is saved", example == "Fresh. They met at Kalud today.", repr(example))

        # Unsaved typing in a card section survives the click.
        open_writer(page)
        page.locator(f"{PANE} {BODY_SEL}").click(position={"x": 3, "y": 5})
        page.keyboard.press("Control+Home")
        page.keyboard.type("Typed now. ")
        x, y, *_ = mark_point(page, "Kalud", BODY_SEL)
        page.mouse.click(x, y)
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{kalud_key}'", timeout=3000)
        page.wait_for_timeout(1500)
        body = fixture_world.texts(api.get(f"{W}/cards/{writer['id']}").json()["card"])[0][1]
        check("text typed in the section just before the click is saved", body == "Typed now. " + BODY, repr(body[:40]))

        # --- an alias: marked, and a click opens its card (P3) ---
        fielded_key = f"card:{fielded['id']}"

        def open_fielded():
            page.evaluate(f"worldbuilder.workspace.open('card', '{fielded['id']}', {{ focus: true }})")
            page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{fielded_key}'")
            page.wait_for_selector(f"{PANE} {BODY_SEL}")
            page.wait_for_function("[...CSS.highlights.get('mention'), ...CSS.highlights.get('mention-hover')].some((r) => r.startContainer.parentElement.closest('.pane.is-active .section-body'))", timeout=8000)

        def caret_in_field(sel, text, offset=1):
            page.evaluate("""([sel, t, k]) => { const el = document.querySelector(sel); const node = el.firstChild;
              const at = node.data.indexOf(t) + k; el.focus(); const r = document.createRange(); r.setStart(node, at); r.collapse(true);
              getSelection().removeAllRanges(); getSelection().addRange(r); }""", [f"{PANE} {sel}", text, offset])

        def marked_in(sel):
            return page.evaluate("""(sel) => [...CSS.highlights.get('mention'), ...CSS.highlights.get('mention-hover')]
              .filter((r) => r.startContainer.parentElement.closest(sel)).map((r) => r.toString())""", f"{PANE} {sel}")

        open_fielded()
        x, y, *_ = mark_point(page, "the reach", BODY_SEL)
        page.mouse.click(x, y)
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{kalud_key}'", timeout=3000)
        check("a click on an alias in section text opens its card", True)
        open_fielded()
        x, y, *_ = mark_point(page, "the reach", BODY_SEL)
        page.keyboard.down("Control")
        page.mouse.click(x, y)
        page.keyboard.up("Control")
        page.wait_for_function("worldbuilder.workspace.panes.length === 2", timeout=3000)
        check("Ctrl+click on an alias opens its card beside", active() == kalud_key, active())
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(300)

        # --- section headings, one-line properties, custom values: marked, a plain click edits (P3) ---
        open_fielded()
        check("a section heading: names and aliases marked, the card's own name and dictionary words not",
              marked_in(HEADING_SEL) == ["Kalud"], str(marked_in(HEADING_SEL)))
        check("a one-line property: an alias marked, a dictionary word not", marked_in(LINE_SEL) == ["the reach"], str(marked_in(LINE_SEL)))
        check("a custom property's value: marked", marked_in(CUSTOM_SEL) == ["Kalud"], str(marked_in(CUSTOM_SEL)))
        check("no dictionary marks in any of the three", not page.evaluate("""(pane) => [...CSS.highlights.get('lexicon')]
              .some((r) => r.startContainer.parentElement.closest(pane + ' .section-heading-text, ' + pane + ' .prop-text'))""", PANE))

        for label, sel, name in (("a heading", HEADING_SEL, "Kalud"), ("a one-line property", LINE_SEL, "the reach"), ("a custom value", CUSTOM_SEL, "Kalud")):
            x, y, *_ = mark_point(page, name, sel)
            page.mouse.move(x, y)
            page.wait_for_selector(".lx-tip:not([hidden]) .mp-hint", timeout=4000)
            hint = page.locator(".lx-tip .mp-hint").inner_text()
            check(f"{label}: hover shows the preview and says how it opens", hint == "Ctrl+click to open beside" and "Kalud" in page.locator(".lx-tip").inner_text(), hint)
            check(f"{label}: no hand pointer", page.evaluate(f"getComputedStyle(document.querySelector('{PANE} {sel}')).cursor") != "pointer")
            page.mouse.click(x, y)
            page.wait_for_timeout(WAIT)
            where = page.evaluate(f"document.activeElement === document.querySelector('{PANE} {sel}')")
            check(f"{label}: a plain click opens nothing and places the cursor there", active() == fielded_key and panes() == 1 and where and page.evaluate("getSelection().isCollapsed"),
                  f"{active()} {panes()} {where}")
            page.keyboard.press("Escape")
            page.mouse.move(5, 5)

            page.keyboard.down("Control")
            page.mouse.click(x, y)
            page.keyboard.up("Control")
            page.wait_for_function("worldbuilder.workspace.panes.length === 2", timeout=3000)
            check(f"{label}: Ctrl+click opens the card beside", active() == kalud_key, active())
            page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
            page.wait_for_timeout(300)

            caret_in_field(sel, name, 2)
            page.keyboard.press("Control+.")
            page.wait_for_selector(".lx-tip:not([hidden]) .mp-card", timeout=3000)
            check(f"{label}: Ctrl+. shows the preview", "Kalud" in page.locator(".lx-tip").inner_text())
            page.keyboard.press("Escape")
            caret_in_field(sel, name, 2)
            page.keyboard.press("Control+Enter")
            page.wait_for_function("worldbuilder.workspace.panes.length === 2", timeout=3000)
            check(f"{label}: Ctrl+Enter opens the card beside", active() == kalud_key, active())
            page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
            page.wait_for_timeout(300)
        saved = api.get(f"{W}/cards/{fielded['id']}").json()["card"]
        check("none of that changed the text", fixture_world.texts(saved)[0][0] == "Kalud and Fielded and a zub"
              and saved["fields"][TEXT_KEY] == "Guard of the reach and a zub" and saved["custom_properties"][0]["value"] == "Kalud")
        open_writer(page)

        # --- the switch ---
        open_writer(page)
        page.locator("#world-menu").click()
        labels = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => b.textContent)")
        at = next((i for i, t in enumerate(labels) if "Mark card names in writing" in t), -1)
        item = page.locator(".menu .menu-item", has_text="Open card names with a click")
        check("the world menu has 'Open card names with a click' under 'Mark card names in writing', on",
              at >= 0 and "Open card names with a click" in labels[at + 1] and item.get_attribute("aria-checked") == "true", str(labels))
        item.click()
        page.wait_for_timeout(200)
        check("...turning it off is announced", "places the cursor" in announced(), announced())
        x, y, *_ = mark_point(page, "Kalud", BODY_SEL)
        page.mouse.move(x, y)
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-hint", timeout=4000)
        check("off: the hint says Ctrl+click", page.locator(".lx-tip .mp-hint").inner_text() == "Ctrl+click to open beside")
        check("off: the text cursor stays over the name", cursor(BODY_SEL) == "text", cursor(BODY_SEL))
        page.mouse.click(x, y)
        caret = page.evaluate("getSelection().isCollapsed")
        nothing_opened("off: a plain click on a name opens nothing...")
        check("...and places the cursor", caret)
        page.keyboard.down("Control")
        page.mouse.click(x, y)
        page.keyboard.up("Control")
        page.wait_for_function("worldbuilder.workspace.panes.length === 2", timeout=3000)
        check("off: Ctrl+click still opens it beside", active() == kalud_key)
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_timeout(800)
        page.reload()
        page.wait_for_selector(f"{PANE} {BODY_SEL}")
        page.wait_for_function("(CSS.highlights.get('mention')?.size || 0) > 0", timeout=8000)
        page.wait_for_timeout(300)
        x, y, *_ = mark_point(page, "Kalud", BODY_SEL)
        page.mouse.click(x, y)
        nothing_opened("off is remembered for this world after a reload")
        page.locator("#world-menu").click()
        page.locator(".menu .menu-item", has_text="Mark card names in writing").click()
        page.wait_for_timeout(300)
        page.locator("#world-menu").click()
        item = page.locator(".menu .menu-item", has_text="Open card names with a click")
        check("with names not marked, the switch is shown disabled", item.is_disabled())
        page.keyboard.press("Escape")
        page.locator("#world-menu").click()
        page.locator(".menu .menu-item", has_text="Mark card names in writing").click()
        page.wait_for_function("(CSS.highlights.get('mention')?.size || 0) > 0", timeout=4000)
        page.locator("#world-menu").click()
        page.locator(".menu .menu-item", has_text="Open card names with a click").click()
        page.wait_for_timeout(300)
        x, y, *_ = mark_point(page, "Kalud", BODY_SEL)
        page.mouse.click(x, y)
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === '{kalud_key}'", timeout=3000)
        check("on again: a click opens the card", True)

        check("no page or console errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
