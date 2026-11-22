"""D6 in Edge: "Detect in writing". Runs in a throwaway world on the scratch server
(port 8765); placeholder strings only. Usage: d6.py <scratch dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

scratch = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
import fixture_world  # noqa: E402
from probes import CONTRAST  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Dsix check"}).json()["id"]
W = f"/api/worlds/{world}"


def language(name, script, detect=True):
    doc = api.post(f"{W}/languages", data={"name": name, "script": script}).json()
    api.patch(f"{W}/documents/{doc['id']}", json={"data": {"detect": detect}})
    return doc


def word(lang, spelling, **fields):
    return api.post(f"{W}/languages/{lang['id']}/words", json={"spelling": spelling, **fields}).json()["word"]


A = language("Testlang", "vellum")
B = language("Otherlang", "maya")
C = language("Quietlang", "dune", detect=False)
zub = word(A, "zub", pronunciation="zz", part_of_speech="noun",
           senses=[{"definition": "first gloss"}, {"definition": "second gloss"}, {"definition": "third gloss"}])
word(A, "taln ar", senses=[{"definition": "two-word gloss"}])
word(B, "zub", part_of_speech="verb", senses=[{"definition": "other language gloss"}])
word(C, "plok", senses=[{"definition": "not detected"}])
BODY = "The zub and taln ar, plok, zubs, Zub. zubé and é zub."
card = api.post(f"{W}/cards", json={"type": "place", "title": "Card", "body": [fixture_world.text_row("H", BODY)],
                                    "fields": {"features": "a zub here"}}).json()
api.patch(f"{W}/cards/{card['id']}", json={"properties": ["features"]})
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


MARKS = "[...CSS.highlights.get('lexicon'), ...CSS.highlights.get('lexicon-hover')].map((r) => r.toString()).sort()"


def marks(page):
    return page.evaluate(MARKS)


def wait_marks(page, expected, timeout=8000):
    page.wait_for_function(f"JSON.stringify({MARKS}) === JSON.stringify({sorted(expected)!r})".replace("'", '"'), timeout=timeout)


def body_text():
    return fixture_world.texts(api.get(f"{W}/cards/{card['id']}").json()["card"])[0][1]


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1900, "height": 950})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('card', '{card['id']}')")
        page.wait_for_selector(".section-body")
        body = page.locator(".pane.is-active .section-body").first

        # --- what is marked ---
        expected = ["zub", "taln ar", "Zub", "zub", "zub"]  # body (4) + the long-text property (1)
        wait_marks(page, expected)
        check("whole words, any case, two-word spellings; detection-off languages and longer words aren't marked", True)
        check("Unicode boundaries: “zubé” isn't marked, “é zub” is", marks(page).count("zub") == 3)
        check("the long-text property is watched", page.evaluate(
            "[...CSS.highlights.get('lexicon')].some((r) => r.startContainer.parentElement.closest('.prop-text.is-multiline'))"))
        check("the text has no markup added", page.evaluate("document.querySelector('.section-body').children.length") == 0)

        # --- hover ---
        box = page.evaluate("(() => { const r = [...CSS.highlights.get('lexicon')].find((x) => x.toString() === 'zub').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        page.mouse.move(box[0], box[1])
        page.wait_for_selector(".lx-tip:not([hidden])", timeout=3000)
        tip = page.locator(".lx-tip").inner_text()
        check("hovering shows the tooltip after a pause", True)
        check("same spelling in two languages: both listed with their language", "Testlang" in tip and "Otherlang" in tip, tip)
        check("pronunciation, part of speech and only the first two senses", "| zz |" in tip and "noun" in tip
              and "second gloss" in tip and "third gloss" not in tip, tip)
        check("the word is drawn in each language's script", page.locator(".lx-tip svg.script-word").count() == 2)
        check("the hovered mark brightens (its own highlight)", page.evaluate("CSS.highlights.get('lexicon-hover').size") == 1)
        check("tooltip text contrast at least AA", not page.evaluate(CONTRAST, ".lx-tip"), str(page.evaluate(CONTRAST, ".lx-tip")))
        page.screenshot(path=str(scratch / "d6-tooltip.png"))
        page.mouse.move(5, 5)
        page.wait_for_selector(".lx-tip[hidden]", state="attached", timeout=3000)
        check("moving away hides it", page.evaluate("CSS.highlights.get('lexicon-hover').size") == 0)

        # --- Ctrl+. ---
        page.evaluate("""() => {
          window.lastShortcutPrevented = null;
          window.addEventListener('keydown', (e) => { if (e.key === '.') window.lastShortcutPrevented = e.defaultPrevented; });
        }""")
        body.click()
        page.evaluate("""() => {
          const el = document.querySelector('.section-body'); const node = el.firstChild;
          const at = node.data.indexOf('taln ar') + 3; const r = document.createRange(); r.setStart(node, at); r.collapse(true);
          getSelection().removeAllRanges(); getSelection().addRange(r); }""")
        page.keyboard.press("Control+.")
        page.wait_for_selector(".lx-tip:not([hidden])", timeout=3000)
        check("Ctrl+. inside a marked word shows its tooltip", "two-word gloss" in page.locator(".lx-tip").inner_text())
        check("...and takes the key", page.evaluate("window.lastShortcutPrevented") is True)
        page.wait_for_timeout(100)
        check("...and announces it", "taln ar, Testlang" in page.evaluate("document.getElementById('announcer').textContent"))
        page.keyboard.press("Escape")
        check("Escape closes it", page.locator(".lx-tip").is_hidden())
        page.keyboard.press("Home")
        page.keyboard.press("Control+.")
        check("outside a marked word Ctrl+. is left alone", page.evaluate("window.lastShortcutPrevented") is False and page.locator(".lx-tip").is_hidden())

        # --- typing: marks follow, the caret and the text don't change ---
        body.click(); page.keyboard.press("Control+End"); page.keyboard.type(" Now zub")
        wait_marks(page, expected + ["zub"])
        caret = page.evaluate("""() => { const s = getSelection(); const r = document.createRange();
          r.selectNodeContents(document.querySelector('.section-body')); r.setEnd(s.focusNode, s.focusOffset); return r.toString().length; }""")
        check("a typed word is marked; the caret stays at the end", caret == len(BODY) + len(" Now zub"))
        page.wait_for_function(f"worldbuilder.store.sessions.get('{card['id']}').status === 'saved'", timeout=10000)
        check("the saved text is exactly what was typed", body_text() == BODY + " Now zub")
        page.keyboard.press("Control+z")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{card['id']}').status === 'saved'", timeout=10000)
        check("Ctrl+Z still works", "Now zub" not in body_text())
        wait_marks(page, expected)

        # --- the dictionary changes: marks follow without a reload ---
        page.evaluate(f"worldbuilder.workspace.open('language', '{A['id']}', {{ beside: true }})")
        page.wait_for_selector(".lx-switch")
        page.locator(".lx-switch").click()  # Testlang off
        wait_marks(page, ["zub", "Zub", "zub", "zub"])  # Otherlang's zub still marked; taln ar gone
        check("turning a language's detection off removes its marks", True)
        page.locator(".lx-switch").click()
        wait_marks(page, expected)
        check("...and on brings them back", True)
        page.locator(".lx-words-foot .lx-link", has_text="New word").click()
        page.keyboard.type("plok")
        page.keyboard.press("Enter")
        wait_marks(page, expected + ["plok"])
        check("a new word is marked at once", True)
        page.locator(".lx-spelling-text").click(); page.keyboard.press("End"); page.keyboard.type("y")
        wait_marks(page, expected)  # "ploky" is in no text
        check("renaming a word moves its marks", True)

        # --- the word editor: examples and sections, never the word's own spelling ---
        page.locator(".lx-row", has_text="zub").first.click()
        page.wait_for_function("document.querySelector('.pane.is-active .lx-spelling-text')?.textContent === 'zub'")
        page.locator(".pane.is-active .lx-example").first.click()
        page.keyboard.type("zub with taln ar")
        page.wait_for_function("[...CSS.highlights.get('lexicon')].some((r) => r.startContainer.parentElement.closest('.lx-example') && r.toString() === 'taln ar')", timeout=5000)
        own = page.evaluate("[...CSS.highlights.get('lexicon')].filter((r) => r.startContainer.parentElement.closest('.lx-example')).map((r) => r.toString())")
        check("examples are marked, except the word's own spelling", own == ["taln ar"], str(own))
        page.locator(".pane.is-active .lx-add-section").click()
        page.keyboard.type("Notes"); page.keyboard.press("Enter"); page.keyboard.type("see taln ar")
        page.wait_for_function("[...CSS.highlights.get('lexicon')].some((r) => r.startContainer.parentElement.closest('.lx-section-edit'))", timeout=5000)
        check("custom sections are marked", True)
        check("definitions are not", not page.evaluate(
            "[...CSS.highlights.get('lexicon')].some((r) => r.startContainer.parentElement.closest('.lx-definition'))"))

        # --- another window's change reaches this one ---
        other = context.new_page()
        other.goto(f"{BASE}/worlds/{world}")
        other.wait_for_selector(".doc-group")   # a second window starts with the new-tab page (workspace-drag P3)
        other.evaluate(f"worldbuilder.workspace.open('language', '{B['id']}')")
        other.wait_for_selector(".pane.is-active .lx-switch")
        page.evaluate("import('/static/js/detect.js').then((m) => { window.__detector = m.detector; })")
        has_other = f"[...window.__detector.entries.values()].flat().some((e) => e.language.id === '{B['id']}')"
        page.wait_for_function(has_other, timeout=5000)
        other.locator(".pane.is-active .lx-switch").click()  # Otherlang off, in the other window
        page.wait_for_function(f"!{has_other}", timeout=8000)
        tips = page.evaluate("[...window.__detector.editors.values()].flatMap((e) => e.ranges).flatMap((m) => m.entries).map((e) => e.language.title)")
        check("another window's switch reaches this window (no marks left for that language)", "Otherlang" not in tips and "Testlang" in tips)
        other.close()

        errors = [e for e in errors if "status of 409" not in e]  # handled conflicts (e.g. two windows)
        check("no page or console errors", not errors, "; ".join(errors[:4]))

        # --- speed: 2,000 detected words, a long section ---
        api.post(f"{W}/languages/{A['id']}/words/import",
                 json={"text": "\n".join(f"zq{i:04d} = placeholder" for i in range(1000)), "dry_run": False})
        api.post(f"{W}/languages/{A['id']}/words/import",
                 json={"text": "\n".join(f"zr{i:04d} = placeholder" for i in range(1000)), "dry_run": False})
        long_text = " ".join(f"word zq{i % 1000:04d} more text here" for i in range(2400))
        long_card = api.post(f"{W}/cards", json={"type": "place", "title": "Long", "body": [fixture_world.text_row("", long_text)]}).json()
        # The words were imported behind the page's back: a lexicon event rebuilds its index.
        page.evaluate("worldbuilder.store.lexiconChanged('x')")
        page.evaluate(f"worldbuilder.workspace.open('card', '{long_card['id']}')")
        page.evaluate("import('/static/js/detect.js').then((m) => { window.__det = m.detector; })")
        tracked = "[...window.__det.editors.values()].reduce((n, e) => n + e.ranges.length, 0)"
        page.wait_for_function(f"window.__det && {tracked} >= 2400", timeout=15000)
        registered = page.evaluate("CSS.highlights.get('lexicon').size")
        check(f"every mark is tracked, but only those near the screen are registered ({registered} of 2,400+)",
              0 < registered < 600, str(registered))
        page.locator(".pane.is-active .section-body").click()
        page.keyboard.press("Control+End")
        page.wait_for_timeout(1000)
        page.evaluate("window.__det.lastScanMs = 0")
        typing = page.evaluate("""async () => {
          const el = document.querySelector('.pane.is-active .section-body');
          const times = [];
          for (let run = 0; run < 2; run += 1) {
            for (const ch of ' zq0001 xyzw') {
              const t = performance.now();
              document.execCommand('insertText', false, ch);
              await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
              times.push(performance.now() - t);
            }
            await new Promise((r) => setTimeout(r, 900));
          }
          times.sort((a, b) => a - b);
          return { chars: el.textContent.length, median: times[times.length >> 1], worst: times.at(-1),
                   scan: window.__det.lastScanMs };
        }""")
        check(f"typing in a {typing['chars']:,}-character section with 2,000+ words stays smooth "
              f"(keystroke-to-frame median {typing['median']:.0f} ms, worst {typing['worst']:.0f} ms; rescan {typing['scan']:.1f} ms)",
              typing["median"] < 25 and typing["worst"] < 60 and typing["scan"] < 16, str(typing))
        own = "window.__det.editors.get(document.querySelector('.pane.is-active .section-body')).shown.size"
        others = "[...window.__det.editors.entries()].filter(([el]) => el !== document.querySelector('.pane.is-active .section-body')).reduce((n, [, e]) => n + e.shown.size, 0)"
        before_others = page.evaluate(others)
        page.keyboard.type("x")
        paused, still = page.evaluate(own), page.evaluate(others)
        page.wait_for_timeout(900)
        back = page.evaluate(own)
        check("a long section's own marks pause while it's typed in (other editors keep theirs), and come back after",
              paused == 0 and still == before_others and back > 0, f"own {paused} -> {back}, others {before_others} -> {still}")
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
