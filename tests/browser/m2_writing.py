"""M2 in Edge: the writing page. Opening it from the planner; autosave, Ctrl+S and
saving on blur, with the state in words; undo surviving a save; Enter, paste and
IME; find and replace (with its history copy and one-step Undo); display
settings remembered; focus mode; the chapter's language; the word target;
previous and next; the scenes panel; reading mode; a conflict with another
window and a save arriving from one; the server unreachable and the text kept
on this computer, then offered back. Against the scratch server on 8765 (a copy
of the data, never the real one), in the frozen fixture world, removed at the
end. Synthetic filler only.

Usage: m2_writing.py"""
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


plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
chapters = [api.post(f"{W}/documents/{plan}/chapters", json={"title": t}).json()["chapter_id"] for t in ("First", "Second", "Third")]
c1, c2, c3 = chapters
api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": c1, "title": "A scene", "note": "Placeholder scene note"})
START = "Kaveroli dal tor.\n\nSen **ma** qu ith.\n\nDal ith ma dal."
api.put(f"{W}/documents/{plan}/chapters/{c1}/text", json={"text": START, "base_revision": 0})
TEXT_URL = f"{W}/documents/{plan}/chapters/{c1}/text"
PANE = ".pane.is-active"
EDITOR = f"{PANE} .ms-text"
READ = f"import('/static/js/manuscript/text.js').then((m) => m.readText(document.querySelector('{EDITOR}')))"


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
        # Refused saves (409) and the saves this check blocks on purpose (ERR_FAILED) aren't faults.
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" and "409" not in m.text and "ERR_FAILED" not in m.text else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_chapter():
            page.evaluate(f"worldbuilder.workspace.open('plan', '{plan}', {{focus: true}})")
            page.wait_for_selector(f"{PANE} .pl-board")
            page.locator(f"{PANE} [data-more='chapter:{c1}']").click()
            page.locator("[role=menu] [role=menuitem]", has_text="Write").click()
            page.wait_for_function(f"document.querySelector('{EDITOR}')?.children.length > 1")

        # --- opening ---
        open_chapter()
        check("Write on a chapter opens its writing page in a pane",
              page.locator(f"{PANE} .ms-title").inner_text() == "Chapter 1: First"
              and page.locator("[role=tab][aria-selected=true]").inner_text().strip() == "Chapter 1: First")
        check("...with its text, exactly", page.evaluate(READ) == START)
        check("...the word and character count in words", page.locator(f"{PANE} .ms-count").inner_text() == f"{len(START.split())} words · {len(START)} characters",
              page.locator(f"{PANE} .ms-count").inner_text())
        check("...the editor named, spellchecked, no autocorrect or capitals",
              page.get_attribute(EDITOR, "role") == "textbox" and page.get_attribute(EDITOR, "spellcheck") == "true"
              and page.get_attribute(EDITOR, "autocorrect") == "off" and page.get_attribute(EDITOR, "autocapitalize") == "off")
        check("...names and contrast", not page.evaluate(UNNAMED, f"{PANE} .ms-view") and not page.evaluate(CONTRAST, f"{PANE} .ms-view"),
              f"{page.evaluate(UNNAMED, f'{PANE} .ms-view')} {page.evaluate(CONTRAST, f'{PANE} .ms-view')}")

        # --- autosave, Ctrl+S, blur ---
        page.locator(f"{EDITOR} > div").last.click()
        page.keyboard.press("End")
        page.keyboard.type(" Ka")
        status = page.locator(f"{PANE} .ms-status").inner_text()
        check("typing: the state says so in words", status in ("Not saved yet", "Saving…"), status)
        check("...autosaved a moment later", wait_saved(page, START + " Ka"))
        page.wait_for_function(f"document.querySelector('{PANE} .ms-status').textContent.startsWith('Saved ')")
        check("...and it says when: “Saved HH:MM”", page.locator(f"{PANE} .ms-status").inner_text().startswith("Saved "))
        page.keyboard.type(" ve")
        page.keyboard.press("Control+s")
        check("Ctrl+S saves at once", wait_saved(page, START + " Ka ve", timeout=1.5))
        page.keyboard.type(" ro")
        page.locator(f"{PANE} .ms-crumb").focus()
        check("leaving the text (blur) saves at once", wait_saved(page, START + " Ka ve ro", timeout=1.5))

        # --- undo survives the saves ---
        page.locator(f"{EDITOR} > div").last.click()
        page.keyboard.press("End")
        page.keyboard.type(" li")
        wait_saved(page, START + " Ka ve ro li")
        # Edge undoes typed text a few characters at a time: undo until it's gone.
        for _ in range(3):
            if page.evaluate(READ) == START + " Ka ve ro":
                break
            page.keyboard.press("Control+z")
            page.wait_for_timeout(80)
        check("Ctrl+Z after an autosave still undoes the typing (the undo stack survived the save)",
              page.evaluate(READ) == START + " Ka ve ro", page.evaluate(READ)[-20:])
        for _ in range(3):
            if page.evaluate(READ) == START + " Ka ve ro li":
                break
            page.keyboard.press("Control+y")
            page.wait_for_timeout(80)
        check("...and Ctrl+Y redoes it", page.evaluate(READ) == START + " Ka ve ro li")

        # --- Enter, Shift+Enter, formatting refused, paste ---
        before = page.evaluate(READ)
        page.keyboard.press("Enter")
        page.keyboard.type("New line")
        page.keyboard.press("Shift+Enter")
        page.keyboard.type("Another")
        page.keyboard.press("Control+b")  # an empty pair of markers, taken back: e1_format.py checks the rest
        page.keyboard.press("Control+b")
        page.keyboard.type(" plain")
        check("Enter and Shift+Enter each start a line; Ctrl+B adds only markers, never the browser's bold",
              page.evaluate(READ) == before + "\nNew line\nAnother plain"
              and page.evaluate(f"document.querySelector('{EDITOR}').querySelectorAll('b,strong,font').length") == 0)
        pasted = "Pasted one.\n\nPasted <b>two</b> & three."
        page.evaluate("""(text) => {
          const data = new DataTransfer(); data.setData('text/plain', text); data.setData('text/html', '<b>bold</b>');
          document.querySelector('.pane.is-active .ms-text').dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
        }""", pasted)
        check("paste is plain text, exact, paragraphs kept", page.evaluate(READ) == before + "\nNew line\nAnother plainPasted one.\n\nPasted <b>two</b> & three.",
              page.evaluate(READ)[-60:])
        page.keyboard.press("Control+z")
        check("...and one Ctrl+Z takes the whole paste back", page.evaluate(READ) == before + "\nNew line\nAnother plain")

        # --- IME and Spanish ---
        page.keyboard.press("Enter")
        cdp = page.context.new_cdp_session(page)
        cdp.send("Input.imeSetComposition", {"text": "´", "selectionStart": 1, "selectionEnd": 1})
        cdp.send("Input.insertText", {"text": "é"})
        cdp.send("Input.insertText", {"text": " ¿qué? ¡sí! ñandú"})
        expected = before + "\nNew line\nAnother plain\né ¿qué? ¡sí! ñandú"
        check("IME composition and ¿ ¡ ñ go in exactly, and are saved", page.evaluate(READ) == expected and wait_saved(page, expected), page.evaluate(READ)[-25:])

        # --- find and replace ---
        page.keyboard.press("Control+f")
        find = page.locator(f"{PANE} .ms-find")
        check("Ctrl+F opens find, focused", find.is_visible() and page.evaluate("document.activeElement.classList.contains('ms-find-input')"))
        page.keyboard.type("dal")
        page.wait_for_function(f"document.querySelector('{PANE} .ms-find-count').textContent === '1 of 3'")
        page.keyboard.press("Enter")
        check("...counts matches, Enter moves to the next", page.locator(f"{PANE} .ms-find-count").inner_text() == "2 of 3"
              and page.evaluate("CSS.highlights.get('ms-find-current')?.size") == 1)
        find.get_by_label("Replace with").fill("Zor")
        find.get_by_role("button", name="Replace", exact=True).click()
        check("Replace changes the current match only", page.evaluate(READ).count("Zor") == 1 and page.locator(f"{PANE} .ms-find-count").inner_text() == "2 of 2",
              page.locator(f"{PANE} .ms-find-count").inner_text())
        text_before_all = page.evaluate(READ)
        find.get_by_role("button", name="Replace all…").click()
        sure = page.locator("dialog.dialog").last
        check("Replace all… asks first with the count, and says history keeps it", "all 2 matches" in sure.inner_text() and "version history" in sure.inner_text())
        sure.get_by_role("button", name="Replace all").click()
        page.wait_for_timeout(400)
        check("...every match replaced", page.evaluate(READ).count("Zor") == 3 and "dal" not in page.evaluate(READ).lower())
        history = api.get(f"{W}/history/chapter/{plan}/{c1}").json()["versions"]
        kept = next((v for v in history if v["note"].startswith("Before replacing")), None)
        check("...the chapter as it was is in its version history, labelled", kept is not None
              and api.get(f"{W}/history/chapter/{plan}/{c1}/{kept['name']}").json()["version"]["text"] == text_before_all)
        page.locator(".toast").last.get_by_role("button", name="Undo").click()
        page.wait_for_timeout(200)
        check("...and one Undo puts every match back", page.evaluate(READ) == text_before_all)
        page.locator(f"{PANE} .ms-find-input").first.focus()
        page.keyboard.press("Escape")
        check("Escape closes find, back in the text", find.is_hidden() and page.evaluate(f"document.activeElement === document.querySelector('{EDITOR}')"))

        # --- display settings, remembered ---
        page.locator(f"{PANE} button", has_text="Display").click()
        page.get_by_role("menuitemradio", name="Large", exact=True).click()
        page.keyboard.press("Escape")
        check("Display → Large: bigger text", page.evaluate(f"getComputedStyle(document.querySelector('{EDITOR}')).fontSize") == "20px")
        page.reload()
        page.wait_for_function(f"document.querySelector('{EDITOR}')?.children.length > 1")
        check("...remembered after a reload (this viewer's own)", page.evaluate(f"getComputedStyle(document.querySelector('{EDITOR}')).fontSize") == "20px")
        page.evaluate("localStorage.removeItem('worldbuilder:writing')")

        # --- focus mode ---
        page.locator(f"{PANE} button", has_text="Focus").click()
        check("Focus mode hides the sidebar and the scenes panel, the pane maximized",
              page.evaluate("getComputedStyle(document.querySelector('.sidebar')).display") == "none"
              and page.locator(f"{PANE} .ms-side").is_hidden() and page.locator(".pane.is-maximized").count() == 1)
        page.locator(f"{PANE} button", has_text="Focus").click()
        check("...and off again shows them", page.evaluate("getComputedStyle(document.querySelector('.sidebar')).display") != "none"
              and page.locator(f"{PANE} .ms-side").is_visible() and page.locator(".pane.is-maximized").count() == 0)

        # --- language, target ---
        page.locator(f"{PANE} button[aria-haspopup=menu]", has_text="Language").click()
        page.locator("[role=menu] [role=menuitemradio]", has_text="(es)").first.click()
        page.wait_for_function(f"document.querySelector('{EDITOR}').getAttribute('lang') === 'es'")
        page.wait_for_timeout(1500)
        check("Language → Spanish: the editor's lang (spellcheck) and saved", api.get(TEXT_URL).json()["language"] == "es")
        page.locator(f"{PANE} button", has_text="Word target").click()
        target_dialog = page.locator("dialog.dialog").last
        target_dialog.locator("input").fill("10")
        target_dialog.get_by_role("button", name="Save").click()
        page.wait_for_function(f"document.querySelector('{PANE} .ms-count').textContent.includes('/ 10 words')")
        bar = page.locator(f"{PANE} .ms-target")
        check("Word target 10: count/target in words, and a bar described in words",
              bar.is_visible() and "of 10 words" in bar.get_attribute("aria-label") and api.get(TEXT_URL).json()["target"] == 10)
        check("...target reached says so (shape and words)", page.locator(f"{PANE} .ms-target-done").is_visible())

        # --- the four styles: names and contrast, writing (with find open) and reading ---
        original_style = api.get(W).json()["style"]
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
            page.wait_for_function(f"document.querySelector('{EDITOR}')?.children.length > 1")
            page.locator(EDITOR).click()
            page.keyboard.press("Control+f")
            page.locator(f"{PANE} input[type=search].ms-find-input").fill("dal")
            for mode in ("Write", "Read"):
                page.locator(f"{PANE} .rel-mode", has_text=mode).click()
                found = page.evaluate(UNNAMED, f"{PANE} .ms-view") + page.evaluate(CONTRAST, f"{PANE} .ms-view")
                if page.evaluate("document.documentElement.dataset.style") != style or not page.locator(f"{PANE} .ms-target-done").is_visible():
                    found.append("style or target mark not shown")
                faults += [f"{style}/{mode}: {f}" for f in found]
            page.locator(f"{PANE} .rel-mode", has_text="Write").click()
            page.locator(f"{PANE} input[type=search].ms-find-input").press("Escape")
        check("all four styles: names and contrast in writing (find open) and reading, the target mark shown", not faults, "; ".join(map(str, faults[:4])))
        api.patch(W, json={"style": original_style})
        page.reload()
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        page.wait_for_function(f"document.querySelector('{EDITOR}')?.children.length > 1")

        # --- previous, next, scenes, reading ---
        check("Previous is off on the first chapter; Next names the next", page.locator(f"{PANE} .ms-prev").is_disabled()
              and "Chapter 2: Second" in page.locator(f"{PANE} .ms-next").get_attribute("aria-label"))
        page.locator(f"{PANE} .ms-next").click()
        page.wait_for_function(f"document.querySelector('{PANE} .ms-title')?.textContent === 'Chapter 2: Second'")
        check("Next opens Chapter 2 (empty: nothing written yet)", page.locator(f"{PANE} .ms-status").inner_text() == "Nothing written yet")
        page.locator(f"{PANE} .ms-prev").click()
        page.wait_for_function(f"document.querySelector('{PANE} .ms-title')?.textContent === 'Chapter 1: First'")
        scene = page.locator(f"{PANE} .ms-scene-open")
        check("the scenes panel lists the chapter's planned scenes, read-only", scene.inner_text() == "1.1 A scene"
              and "Placeholder scene note" in page.locator(f"{PANE} .ms-side").inner_text())
        scene.click()
        page.wait_for_function("worldbuilder.workspace.activePane?.view?.selected?.kind === 'scene'")
        check("...clicking one opens it in the planner", page.evaluate("worldbuilder.workspace.activePane.view.selected.id") is not None)
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        page.wait_for_selector(EDITOR)
        page.locator(f"{PANE} .rel-mode", has_text="Read").click()
        check("Reading mode shows it formatted: **ma** in bold", page.locator(f"{PANE} .ms-read strong", has_text="ma").count() == 1
              and page.locator(EDITOR).is_hidden())
        page.locator(f"{PANE} .rel-mode", has_text="Write").click()

        # --- another window: a save arriving, then a conflict ---
        other = context.new_page()
        other.on("dialog", lambda d: d.accept())
        other.goto(f"{BASE}/worlds/{world}")
        other.wait_for_selector(".doc-group")
        other.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        other.wait_for_function(f"document.querySelector('{EDITOR}')?.children.length > 1")
        other.locator(f"{EDITOR} > div").first.click()
        other.keyboard.press("Home")
        other.keyboard.type("Other. ")
        other.keyboard.press("Control+s")
        arrived = False
        for _ in range(40):
            if page.evaluate(READ).startswith("Other. "):
                arrived = True
                break
            page.wait_for_timeout(200)
        check("a save from another window shows here (nothing unsaved here)", arrived, page.evaluate(READ)[:30])
        page.locator(f"{EDITOR} > div").last.click()
        page.keyboard.press("End")
        other.locator(f"{EDITOR} > div").first.click()
        other.keyboard.press("End")
        other.keyboard.type(" theirs")
        page.keyboard.type(" mine")
        other.keyboard.press("Control+s")
        page.wait_for_timeout(300)
        page.keyboard.press("Control+s")
        page.wait_for_selector(f"{PANE} .ms-banner:not([hidden])", timeout=8000)
        banner = page.locator(f"{PANE} .ms-banner")
        check("both edited: a conflict, never an overwrite; the choice offered", "changed in another window" in banner.inner_text()
              and server_text().endswith(" mine") is False and "Not saved" in page.locator(f"{PANE} .ms-status").inner_text())
        aside = [v for v in api.get(f"{W}/history/chapter/{plan}/{c1}").json()["versions"] if v["note"].startswith("Your text, set aside")]
        check("...this window's text kept in history at once, labelled", aside
              and api.get(f"{W}/history/chapter/{plan}/{c1}/{aside[0]['name']}").json()["version"]["text"].endswith(" mine"))
        banner.get_by_role("button", name="Keep mine").click()
        check("Keep mine: saved on top", wait_saved(page, page.evaluate(READ)) and server_text().endswith(" mine"))
        replaced = [v for v in api.get(f"{W}/history/chapter/{plan}/{c1}").json()["versions"] if v["note"].startswith("Replaced by a save")]
        check("...the other window's text kept in history, labelled", replaced
              and " theirs" in api.get(f"{W}/history/chapter/{plan}/{c1}/{replaced[0]['name']}").json()["version"]["text"])
        other.close()

        # --- the server unreachable: the text stays, is kept here, then offered back ---
        page.route("**/chapters/*/text", lambda route: route.abort() if route.request.method == "PUT" else route.continue_())
        page.locator(f"{EDITOR} > div").last.click()
        page.keyboard.press("End")
        page.keyboard.type(" offline-words")
        page.wait_for_function(f"document.querySelector('{PANE} .ms-status').textContent.startsWith('Not saved, retrying')", timeout=10000)
        check("server unreachable: “Not saved, retrying…”, the text still here",
              "Your text is still here" in page.locator(f"{PANE} .ms-status").inner_text() and page.evaluate(READ).endswith(" offline-words"))
        draft = page.evaluate(f"JSON.parse(localStorage.getItem('worldbuilder:chapter-draft:{world}:{plan}:{c1}'))")
        check("...and kept on this computer", draft and draft["text"].endswith(" offline-words"))
        page.close()
        page = context.new_page()
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('chapter', '{plan}~{c1}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .ms-banner:not([hidden])", timeout=10000)
        check("reopened: the text kept here is offered back", "wasn't saved was kept on this computer" in page.locator(f"{PANE} .ms-banner").inner_text())
        page.locator(f"{PANE} .ms-banner").get_by_role("button", name="Recover it").click()
        check("...Recover it saves it", wait_saved(page, page.evaluate(READ)) and server_text().endswith(" offline-words"))
        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    for w in api.get("/api/trash/worlds").json()["worlds"]:
        if w["title"] == "Regression fixture":
            api.delete(f"/api/trash/worlds/{w['entry']}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
