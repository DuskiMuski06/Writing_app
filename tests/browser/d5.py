"""D5 in Edge: language settings. Scratch server on 8765 (a scratch copy of the
data). Placeholder strings only; test languages are deleted at the end."""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

repo, scratch = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(repo), str(repo / "tests"), str(Path(__file__).resolve().parent)]
from conftest import build_font, build_png  # noqa: E402
from probes import open_same_tabs, CONTRAST, SHOW_ROW, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
world = api.get("/api/worlds").json()[0]["id"]
W = f"/api/worlds/{world}"
A = api.post(f"{W}/languages", data={"name": "Testlang", "script": "vellum"}).json()
B = api.post(f"{W}/languages", data={"name": "Otherlang", "script": "maya"}).json()
zub = api.post(f"{W}/languages/{A['id']}/words", json={"spelling": "zub"}).json()["word"]
api.post(f"{W}/languages/{A['id']}/words", json={"spelling": "thalo"})
far = api.post(f"{W}/languages/{B['id']}/words", json={"spelling": "qux"}).json()["word"]
api.post(f"{W}/languages/{B['id']}/words/{far['id']}/relations", json={"type": "related_to", "target_word_id": zub["id"]})
png = scratch / "settings.png"
png.write_bytes(build_png(60))
font = scratch / "settings.woff"
font.write_bytes(build_font(flavor="woff", chars="abcdefghijklmnopqrstuvwxyz"))
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def probes(page, label, root):
    unnamed, low = page.evaluate(UNNAMED, root), page.evaluate(CONTRAST, root)
    check(f"{label}: every control has a name", not unnamed, "; ".join(unnamed[:4]))
    check(f"{label}: text contrast at least AA", not low, "; ".join(low[:4]))


def lang():
    return api.get(f"{W}/documents/{A['id']}").json()


SESSION = f"worldbuilder.store.docSessions.get('{A['id']}')"


def saved(page):
    page.wait_for_function(f"['saved', 'idle'].includes({SESSION}?.status)", timeout=10000)


ACTIVE = ".pane.is-active"
deleted = False
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('language', '{A['id']}')")
        page.wait_for_selector(f"{ACTIVE} .lx-settings-toggle")

        # --- opening ---
        page.locator(f"{ACTIVE} .lx-settings-toggle").click()
        page.wait_for_selector(f"{ACTIVE} .lx-settings")
        check("Settings is pressed and the name has focus", page.locator(f"{ACTIVE} .lx-settings-toggle").get_attribute("aria-pressed") == "true"
              and page.evaluate("document.activeElement.classList.contains('lx-name-input')"))

        # --- name ---
        name = page.locator(f"{ACTIVE} .lx-settings .lx-name-input")
        name.press("End"); page.keyboard.type("x")
        saved(page)
        # (The first world may hold thousands of cards: the language's row is far down the list.)
        page.wait_for_function("[...worldbuilder.store.documents.values()].some((d) => d.title === 'Testlangx')", timeout=8000)
        page.evaluate(SHOW_ROW, ["language", A["id"]])
        check("rename saves; tab and sidebar follow", lang()["title"] == "Testlangx"
              and page.locator(".tab.is-selected .tab-title").inner_text() == "Testlangx"
              and page.locator('.doc-item[data-kind="language"]', has_text="Testlangx").count() == 1)
        name.fill("")
        page.wait_for_timeout(800)
        check("an empty name shows an error and isn't saved", "needs a name" in page.locator(f"{ACTIVE} .lx-settings .lx-field-error").first.inner_text()
              and lang()["title"] == "Testlangx")
        name.fill("Testlang")
        saved(page)
        check("pane status shows the settings' save", "Saved" in page.locator(f"{ACTIVE} .pane-status").inner_text())

        # --- detection through the session ---
        page.locator(f"{ACTIVE} .lx-switch").click()
        saved(page)
        check("the detection switch saves through the settings session", lang()["data"]["detect"] is True)

        # --- icon ---
        page.locator(f"{ACTIVE} .lx-settings .lx-icon-row input[type=file]").set_input_files(str(png))
        page.wait_for_selector(f"{ACTIVE} .lx-icon-static img")
        first_icon = lang()["data"]["icon"]["id"]
        page.wait_for_function("[...worldbuilder.store.documents.values()].some((d) => d.kind === 'language' && d.thumb)", timeout=15000)
        page.evaluate(SHOW_ROW, ["language", A["id"]])
        page.wait_for_selector('.doc-item[data-kind="language"] img.doc-thumb')
        check("icon uploaded: preview and sidebar thumbnail", True)
        page.locator(f"{ACTIVE} .lx-settings .lx-icon-row button", has_text="Remove").click()
        page.wait_for_function(f"!document.querySelector('{ACTIVE} .lx-icon-static img')")
        check("icon removed", lang()["data"]["icon"] is None)
        page.locator(".toast button", has_text="Undo").last.click()
        page.wait_for_selector(f"{ACTIVE} .lx-icon-static img")
        check("Undo uploads it again", lang()["data"]["icon"] and lang()["data"]["icon"]["id"] != first_icon)

        # --- script switch ---
        page.locator(f'{ACTIVE} .lx-script-option[data-script="dune"]').click()
        saved(page)
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-row-script svg')?.dataset.script === 'dune'")
        check("switching script saves and redraws the word list", lang()["data"]["script"] == "dune")
        check("the glyph letter map is kept", len(lang()["data"]["letter_maps"]["glyph"]) == 26)

        # --- letter map ---
        page.locator(f"{ACTIVE} .lx-map-actions .lx-add", has_text="Add a row").click()
        check("a new row focuses its letters", page.evaluate("document.activeElement.classList.contains('lx-map-seq')"))
        page.keyboard.type("th")
        row = page.locator(f"{ACTIVE} .lx-map-table tbody tr").last
        row.locator(".lx-map-glyph").click()
        page.wait_for_selector(".lx-glyph-picker")
        check("the glyph picker opens on the row's glyph", page.evaluate("document.activeElement.classList.contains('lx-glyph-cell')")
              and page.locator(".lx-glyph-cell").count() == 30)
        probes(page, "glyph picker", ".lx-glyph-picker")
        page.keyboard.press("Home"); page.keyboard.press("ArrowDown"); page.keyboard.press("ArrowDown"); page.keyboard.press("ArrowDown")
        page.keyboard.press("ArrowDown"); page.keyboard.press("ArrowRight"); page.keyboard.press("ArrowRight")  # slot 26
        page.keyboard.press("Enter")
        saved(page)
        rows = lang()["data"]["letter_maps"]["glyph"]
        check("arrow keys and Enter choose glyph 27 (slot 26) for th", {"seq": "th", "slot": 26} in rows, str(rows[-2:]))
        check("focus returns to the row's glyph button", page.evaluate("document.activeElement.classList.contains('lx-map-glyph')"))
        page.locator(f"{ACTIVE} .lx-map-actions .lx-add", has_text="Add a row").click()
        page.keyboard.type("A")
        page.wait_for_timeout(700)
        check("a duplicate row is flagged and not saved", "already in the map" in page.locator(f"{ACTIVE} .lx-map-table tbody tr").last.inner_text()
              and len(lang()["data"]["letter_maps"]["glyph"]) == 27)
        page.keyboard.press("Control+a"); page.keyboard.type("abcde")
        check("too many letters is flagged", "At most 4" in page.locator(f"{ACTIVE} .lx-map-table tbody tr").last.inner_text())
        page.locator(f"{ACTIVE} .lx-map-table tbody tr").last.locator(".lx-map-remove").click()
        tr_th = page.locator(f"{ACTIVE} .lx-map-table tbody tr").last
        tr_th.locator(".lx-map-remove").click()
        saved(page)
        check("removing a row", {"seq": "th", "slot": 26} not in lang()["data"]["letter_maps"]["glyph"])
        page.locator(".toast button", has_text="Undo").last.click()
        saved(page)
        check("Undo puts the row back", {"seq": "th", "slot": 26} in lang()["data"]["letter_maps"]["glyph"])
        page.locator(f"{ACTIVE} .lx-map-actions .lx-add", has_text="Reset").click()
        saved(page)
        check("Reset to default", len(lang()["data"]["letter_maps"]["glyph"]) == 26)
        page.locator(".toast button", has_text="Undo").last.click()
        saved(page)
        check("Undo brings the edited map back", {"seq": "th", "slot": 26} in lang()["data"]["letter_maps"]["glyph"])
        page.locator(f"{ACTIVE} .lx-try-input").fill("thalo")
        same = page.evaluate(f"""async () => {{
          const s = await import('/static/js/scripts/index.js');
          const doc = {SESSION}.value;
          const shown = document.querySelector('{ACTIVE} .lx-try-out svg').innerHTML;
          const withMap = s.writeWord(doc, 'thalo').innerHTML;
          const plain = s.writeWord({{...doc, data: {{...doc.data, letter_maps: {{...doc.data.letter_maps,
            glyph: doc.data.letter_maps.glyph.filter((r) => r.seq !== 'th')}}}}}}, 'thalo').innerHTML;
          return [shown === withMap, shown !== plain];
        }}""")
        check("the preview uses the map (th drawn as its own glyph)", same == [True, True], str(same))

        # --- fused pairs ---
        page.locator(f"{ACTIVE} .lx-pair-letters").nth(0).fill("a")
        page.locator(f"{ACTIVE} .lx-pair-letters").nth(1).fill("l")
        check("typed letters resolve to glyphs and show the fused result", page.locator(f"{ACTIVE} .lx-pair-form .lx-pair-result svg").count() == 1)
        page.locator(f"{ACTIVE} .lx-pair-form button", has_text="Add pair").click()
        saved(page)
        check("the pair saves", lang()["data"]["fused_pairs"] == [[0, 11]])
        page.locator(f"{ACTIVE} .lx-pair-letters").nth(0).fill("a")
        page.locator(f"{ACTIVE} .lx-pair-letters").nth(1).fill("l")
        page.locator(f"{ACTIVE} .lx-pair-form button", has_text="Add pair").click()
        check("a duplicate pair is pointed out", "already" in page.locator(f"{ACTIVE} .lx-pair-form + .lx-settings-note").inner_text())
        check("the listed pair names its letters", "a + l" in page.locator(f"{ACTIVE} .lx-pairs").inner_text())
        page.locator(f"{ACTIVE} .lx-pairs .lx-remove").click()
        saved(page)
        check("removing a pair", lang()["data"]["fused_pairs"] == [])
        page.locator(".toast button", has_text="Undo").last.click()
        saved(page)
        check("Undo restores the pair", lang()["data"]["fused_pairs"] == [[0, 11]])
        probes(page, "settings (built-in script)", f"{ACTIVE} .lx-settings")
        page.screenshot(path=str(scratch / "d5-settings.png"))

        # --- font ---
        page.locator(f"{ACTIVE} .lx-font-row input[type=file]").set_input_files(str(font))
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-script-option[data-script=font]')?.classList.contains('is-chosen')", timeout=10000)
        saved(page)
        check("a font upload is used at once", lang()["data"]["script"] == "font")
        check("the font card names it and counts its characters", "27 characters" in page.locator(f'{ACTIVE} .lx-script-option[data-script="font"]').inner_text())
        check("the map switches to the font map", page.locator(f"{ACTIVE} .lx-map-out").count() == 26)
        page.locator(f"{ACTIVE} .lx-map-actions .lx-add", has_text="Add a row").click()
        page.keyboard.type("ng")
        page.locator(f"{ACTIVE} .lx-map-table tbody tr").last.locator(".lx-map-pick").click()
        page.wait_for_selector("dialog.lx-chars .lx-char-cell")
        blocks = page.locator("dialog.lx-chars .lx-char-block h3").all_inner_texts()
        check("the character picker groups by Unicode block", [b.split(" ")[0] for b in blocks] == ["Basic", "Private"], str(blocks))
        probes(page, "character picker", "dialog.lx-chars")
        page.locator("dialog.lx-chars .lx-chars-search").fill("E000")
        check("searching by code point", page.locator("dialog.lx-chars .lx-char-cell").count() == 1)
        page.keyboard.press("ArrowDown"); page.keyboard.press("Enter")
        saved(page)
        check("picking writes the character into the row", {"seq": "ng", "out": ""} in lang()["data"]["letter_maps"]["font"])
        out = page.locator(f"{ACTIVE} .lx-map-table tbody tr").last.locator(".lx-map-out")
        out.fill("é")
        check("a character the font lacks is warned about", "no glyph" in page.locator(f"{ACTIVE} .lx-map-table tbody tr").last.inner_text())
        out.fill("")
        saved(page)
        probes(page, "settings (font)", f"{ACTIVE} .lx-settings")

        # Remove the font: Latin letters, then Undo.
        page.locator(f"{ACTIVE} .lx-font-row button", has_text="Remove font").click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-script-option[data-script=none]')?.classList.contains('is-chosen')", timeout=10000)
        check("removing the font falls back to Latin letters, keeping the font map", lang()["data"]["font"] is None
              and lang()["data"]["script"] == "none" and {"seq": "ng", "out": ""} in lang()["data"]["letter_maps"]["font"])
        check("the toast says so", "Latin letters" in page.locator(".toasts").inner_text())
        page.locator(".toast button", has_text="Undo").last.click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-script-option[data-script=font]')?.classList.contains('is-chosen')", timeout=10000)
        saved(page)
        check("Undo uploads the font again and uses it", lang()["data"]["font"] is not None and lang()["data"]["script"] == "font")
        page.locator(f'{ACTIVE} .lx-script-option[data-script="dune"]').click()
        saved(page)
        check("back to a built-in script: its map was kept", {"seq": "th", "slot": 26} in lang()["data"]["letter_maps"]["glyph"])

        # --- a conflict on the name ---
        name.press("End"); page.keyboard.type(" mine")
        current = lang()
        api.patch(f"{W}/documents/{A['id']}", json={"base_revision": current["revision"], "title": "Theirs"})
        page.wait_for_function(f"{SESSION}.status === 'conflict'", timeout=10000)
        check("a same-key conflict prompts", "Changed elsewhere" in page.locator(f"{ACTIVE} .pane-status").inner_text())
        page.locator(f"{ACTIVE} .pane-status button", has_text="Keep mine").click()
        saved(page)
        check("Keep mine", lang()["title"] == "Testlang mine")

        # --- another window follows a settings change ---
        other = context.new_page()
        other.on("pageerror", lambda e: errors.append(f"other: {e}"))
        other.goto(f"{BASE}/worlds/{world}")
        open_same_tabs(page, other)   # a second window starts with the new-tab page (workspace-drag P3)
        other.wait_for_selector(".lx-settings")
        check("the other window, opening the language with this window's tab state, shows the settings view", other.locator(".lx-settings-toggle").get_attribute("aria-pressed") == "true")
        other.locator(".lx-settings-toggle").click()
        other.wait_for_selector(".lx-row")
        page.locator(f'{ACTIVE} .lx-script-option[data-script="aztec"]').click()
        saved(page)
        other.wait_for_function("document.querySelector('.lx-row-script svg')?.dataset.script === 'aztec'", timeout=8000)
        check("another window redraws its word list", True)
        other.close()

        # --- delete ---
        page.locator(f"{ACTIVE} .lx-settings .lx-delete").click()
        message = page.locator(f"{ACTIVE} .lx-settings .lx-confirm-text").inner_text()
        check("Delete language asks inline with the word count, focus on Cancel", "2 words" in message
              and page.evaluate("document.activeElement.textContent === 'Cancel'"), message)
        page.locator(f"{ACTIVE} .lx-settings .lx-confirm .button.danger").click()
        page.wait_for_function(f"![...document.querySelectorAll('.tab-title')].some((t) => t.textContent.startsWith('Testlang'))", timeout=10000)
        deleted = True
        check("the language is gone and its tab closed", api.get(f"{W}/documents/{A['id']}").status_code == 404)
        check("links to its words from another language are removed",
              api.get(f"{W}/languages/{B['id']}/words/{far['id']}").json()["word"]["relations"] == [])

        errors = [e for e in errors if "status of 409" not in e]
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    for language in ([B] if deleted else [A, B]):
        api.delete(f"{W}/documents/{language['id']}")
print(f"\n{sum(results)} of {len(results)} passed")
