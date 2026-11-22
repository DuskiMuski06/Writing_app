"""D3 in Edge against the scratch server (port 8765, a scratch copy of the data).
Placeholder strings only. Usage: d3.py <repo> <scratch dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

repo, scratch = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = [str(repo), str(repo / "tests"), str(Path(__file__).resolve().parent)]
from conftest import build_font, build_png  # noqa: E402
from probes import open_same_tabs, CONTRAST, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
# A throwaway world, so the intro (no languages yet) shows whatever the data holds.
world = api.post("/api/worlds", json={"name": "Dthree check"}).json()["id"]
font_path = scratch / "placeholder.ttf"
font_path.write_bytes(build_font(chars="abcdefghijklmnopqrstuvwxyz"))
png_path = scratch / "placeholder.png"
png_path.write_bytes(build_png(80))

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def probes(page, label, root=None):
    unnamed = page.evaluate(UNNAMED, root)
    low = page.evaluate(CONTRAST, root)
    check(f"{label}: every control has a name", not unnamed, "; ".join(unnamed[:4]))
    check(f"{label}: text contrast at least AA", not low, "; ".join(low[:4]))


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

    # --- sidebar and quick-create ---
    group = page.locator('.doc-group[aria-label="Languages"]')
    check("sidebar has a Languages group, empty", group.count() == 1 and "No languages yet" in group.inner_text())
    quick = page.locator('#quick-create button[aria-label="New language"]')
    check("quick-create has New language", quick.count() == 1 and quick.is_enabled())

    # --- intro ---
    quick.click()
    page.wait_for_selector(".lx-intro")
    check("intro shows four steps", page.locator(".lx-step").count() == 4)
    page.screenshot(path=str(scratch / "d3-intro.png"))
    check("tab is titled New language", page.locator('.tab.is-selected .tab-title').inner_text() == "New language")
    check("Start has focus", page.evaluate("document.activeElement.classList.contains('lx-start')"))
    check("flourish is hidden from screen readers", page.locator(".lx-flourish svg[aria-hidden='true']").count() == 1)
    probes(page, "intro", ".lx-page")
    page.keyboard.press("Enter")
    page.wait_for_selector(".lx-form")
    check("form: name field focused", page.evaluate("document.activeElement.classList.contains('lx-name-input')"))
    check("form: Back (from intro)", page.locator(".lx-back").inner_text().strip() == "Back")
    page.locator(".lx-back").click()
    check("Back returns to the intro", page.locator(".lx-intro").count() == 1)
    page.locator(".lx-start").click()

    # --- form ---
    options = page.locator(".lx-script-option:not([hidden])")
    check("five script options (four scripts + Latin)", options.count() == 5)
    check("Vellum chosen by default", page.locator(".lx-script-option.is-chosen").get_attribute("data-script") == "vellum")
    page.locator(".lx-name-input").fill("Testlang")
    previews = page.evaluate("[...document.querySelectorAll('.lx-script-option')].slice(0, 4).map((o) => o.querySelector('svg.script-word')?.dataset.script)")
    check("live previews in each built-in script", previews == ["vellum", "dune", "maya", "aztec"])
    check("Latin preview shows the name", page.locator('.lx-script-option[data-script="none"] .lx-latin').inner_text() == "Testlang")
    # Keyboard: arrows move between the radios.
    page.locator('.lx-script-option[data-script="vellum"] input').focus()
    page.keyboard.press("ArrowRight")
    check("arrow key chooses Dune", page.locator(".lx-script-option.is-chosen").get_attribute("data-script") == "dune")
    # Empty name: refused under the field, focus returns to it.
    page.locator(".lx-name-input").fill("")
    page.locator(".lx-form button[type=submit]").click()
    page.wait_for_function("document.getElementById(document.querySelector('.lx-name-input').getAttribute('aria-describedby'))?.textContent")
    name_error = page.evaluate("document.getElementById(document.querySelector('.lx-name-input').getAttribute('aria-describedby')).textContent")
    check("empty name refused under its field", "needs a name" in name_error, name_error)
    check("focus back on the name", page.evaluate("document.activeElement.classList.contains('lx-name-input')"))
    page.locator(".lx-name-input").fill("Testlang")
    # Icon.
    page.locator(".lx-icon-row input[type=file]").set_input_files(str(png_path))
    check("icon preview shows", page.locator(".lx-icon-pick img").count() == 1)
    check("icon button renamed", "Change the icon" in page.locator(".lx-icon-pick").get_attribute("aria-label"))
    # Font, previewed locally.
    page.locator(".lx-font-row input[type=file]").set_input_files(str(font_path))
    page.wait_for_selector('.lx-script-option[data-script="font"]:not([hidden]) .script-font')
    check("font option appears and is chosen", page.locator(".lx-script-option.is-chosen").get_attribute("data-script") == "font")
    family = page.evaluate("document.querySelector('.lx-script-option[data-script=font] .script-font').style.fontFamily")
    check("font preview uses the picked file", "wb-preview-" in family, family)
    probes(page, "create form", ".lx-page")
    page.screenshot(path=str(scratch / "d3-form.png"))
    tabs_before = page.locator(".tab").count()
    page.locator(".lx-form button[type=submit]").click()
    page.wait_for_selector(".lx-view .lx-words")
    check("create replaces the temporary tab", page.locator(".tab").count() == tabs_before
          and page.locator(".tab.is-selected .tab-title").inner_text() == "Testlang")
    lang = next(d for d in api.get(f"/api/worlds/{world}/documents").json() if d["kind"] == "language")
    doc = api.get(f"/api/worlds/{world}/documents/{lang['id']}").json()
    check("saved with script font, the font and the icon", doc["data"]["script"] == "font" and doc["data"]["font"] and doc["data"]["icon"])
    check("sidebar lists it with its thumbnail", page.locator('.doc-group[aria-label="Languages"] img.doc-thumb').count() == 1)

    # --- empty language ---
    check("empty state: No words yet", "No words yet" in page.locator(".lx-empty").inner_text())
    page.screenshot(path=str(scratch / "d3-empty.png"))
    check("list says No words yet", page.locator(".lx-list-empty").inner_text() == "No words yet.")
    probes(page, "empty language", ".lx-view")

    # --- new word ---
    page.locator(".lx-words-foot .lx-link", has_text="New word").click()
    check("new-word field focused", page.evaluate("document.activeElement.classList.contains('lx-new-input')"))
    page.keyboard.type("zub")
    page.keyboard.press("Enter")
    page.wait_for_selector(".lx-row")
    check("word added and selected", page.locator('.lx-row[aria-current="true"] .lx-row-spelling').inner_text() == "zub")
    page.wait_for_selector(".lx-entry")
    check("entry shows the spelling", page.locator(".lx-entry-spelling").inner_text() == "zub")
    page.wait_for_function("document.querySelector('.lx-headword .script-font')?.dataset.state === 'ready'")
    check("headword written in the uploaded font", page.locator(".lx-headword .script-font").get_attribute("aria-label") == "zub")
    page.locator(".lx-words-foot .lx-link", has_text="New word").click()
    page.keyboard.type("Zub")
    page.wait_for_function("document.querySelector('.lx-new-notice').textContent.includes('already exists')")
    check("homograph notice with Open it", page.locator(".lx-new-notice .lx-link").inner_text() == "Open it")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelectorAll('.lx-row').length === 2")
    hints = page.locator(".lx-row-hint").all_inner_texts()
    check("same-spelled words show part of speech and first definition", hints == ["no definition yet", "no definition yet"], str(hints))
    # Escape cancels; Open it opens the existing one.
    page.locator(".lx-words-foot .lx-link", has_text="New word").click()
    page.keyboard.type("q")
    page.keyboard.press("Escape")
    check("Escape cancels New word", page.locator(".lx-new").is_hidden())

    # --- paste a list ---
    page.locator(".lx-words-foot .lx-link", has_text="Paste a list").click()
    page.wait_for_selector("dialog.lx-paste")
    page.locator(".lx-paste-text").fill("plok = first meaning\nqux = second meaning\nzub = taken\nno equals")
    page.wait_for_function("document.querySelector('.lx-paste-counts').textContent")
    check("preview counts", page.locator(".lx-paste-counts").inner_text() == "2 new words · 1 already there (skipped) · 1 couldn't be read",
          page.locator(".lx-paste-counts").inner_text())
    check("preview rows with words, not colour alone", page.locator(".lx-paste-table tbody tr").count() == 4
          and "Couldn't read" in page.locator("tr.is-invalid").inner_text())
    check("Import button counts", page.locator("dialog.lx-paste .button.primary").inner_text() == "Import 2 words")
    probes(page, "paste dialog", "dialog.lx-paste")
    page.screenshot(path=str(scratch / "d3-paste.png"))
    page.locator("dialog.lx-paste .button.primary").click()
    page.wait_for_function("document.querySelectorAll('.lx-row').length === 4")
    check("imported words in the list, sorted", page.locator(".lx-row-spelling").all_inner_texts() == ["plok", "qux", "zub", "Zub"]
          or page.locator(".lx-row-spelling").all_inner_texts() == ["plok", "qux", "Zub", "zub"])
    check("import toast, with a check mark", "Imported 2 words; 2 skipped." in page.locator(".toasts").inner_text()
          and page.locator(".toast use[href='#i-check']").count() >= 1)

    # --- search ---
    page.locator(".lx-search input").fill("second")
    check("search matches meanings", page.locator(".lx-row-spelling").all_inner_texts() == ["qux"])
    page.locator(".lx-search input").fill("ZU")
    check("search matches spellings, ignoring case", len(page.locator(".lx-row").all()) == 2)
    page.locator(".lx-search input").fill("nothing-here")
    check("no-match message", "No words match" in page.locator(".lx-list-empty").inner_text())
    page.locator(".lx-search input").fill("")

    # --- keyboard in the list ---
    page.locator(".lx-search input").focus()
    page.keyboard.press("ArrowDown")
    first = page.evaluate("document.activeElement.dataset.id")
    page.keyboard.press("Home")
    page.keyboard.press("ArrowDown")
    second = page.evaluate("document.activeElement.querySelector('.lx-row-spelling')?.textContent")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelector('.lx-entry-spelling')?.textContent === 'qux'")
    check("arrows move, Enter opens", first and second == "qux")
    check("one Tab stop in the list", page.locator(".lx-row[tabindex='0']").count() == 1)
    check("selected row's script drawn", page.locator(".lx-row[aria-current='true'] .lx-row-script .script-font").count() == 1)

    # --- detect switch ---
    switch = page.locator(".lx-switch")
    check("switch off", switch.get_attribute("role") == "switch" and switch.get_attribute("aria-checked") == "false")
    switch.click()
    page.wait_for_timeout(400)
    check("switch on and saved", switch.get_attribute("aria-checked") == "true"
          and api.get(f"/api/worlds/{world}/documents/{lang['id']}").json()["data"]["detect"] is True)
    probes(page, "language view with words", ".lx-view")
    page.screenshot(path=str(scratch / "d3-view.png"))

    # --- second window follows ---
    other = context.new_page()
    other.on("pageerror", lambda e: errors.append(f"other pageerror: {e}"))
    other.goto(f"{BASE}/worlds/{world}")
    open_same_tabs(page, other)   # a second window starts with the new-tab page (workspace-drag P3)
    other.wait_for_selector(".lx-row")
    check("other window, opening the language with this window's tab state, shows the same word", other.locator(".lx-entry-spelling").inner_text() == "qux")
    page.locator(".lx-words-foot .lx-link", has_text="New word").click()
    page.keyboard.type("vrem")
    page.keyboard.press("Enter")
    other.wait_for_function("[...document.querySelectorAll('.lx-row-spelling')].some((s) => s.textContent === 'vrem')", timeout=5000)
    check("a new word reaches the other window", True)
    switch.click()
    other.wait_for_function("document.querySelector('.lx-switch').getAttribute('aria-checked') === 'false'", timeout=5000)
    check("the detect switch follows in the other window", True)
    other.close()

    # --- reload: the open word comes back; a New language tab doesn't ---
    page.locator('#quick-create button[aria-label="New language"]').click()
    page.wait_for_selector(".lx-form")
    check("with a language already, New language goes straight to the form, with Cancel",
          page.locator(".lx-intro").count() == 0 and page.locator(".lx-back").inner_text().strip() == "Cancel")
    page.wait_for_timeout(500)
    page.reload()
    page.wait_for_selector(".lx-entry")
    check("reload restores the open word", page.locator(".lx-entry-spelling").inner_text() == "vrem")
    check("the temporary tab isn't restored", page.locator(".tab-title", has_text="New language").count() == 0)

    # --- pane menu ---
    page.locator(".pane.is-active .pane-controls button[aria-label='More actions']").click()
    items = page.locator(".menu [role=menuitem]").all_inner_texts()
    check("pane menu: rename, move, delete; no duplicate", any("Rename" in i for i in items) and any("Delete language" in i for i in items)
          and not any("Duplicate" in i for i in items), str(items))
    page.locator(".menu [role=menuitem]", has_text="Delete language").click()
    message = page.locator("dialog .dialog-message").inner_text()
    check("delete asks first, with the word count", "5 words" in message, message)
    page.keyboard.press("Escape")

    # --- "Open it" on an existing spelling ---
    page.locator(".lx-words-foot .lx-link", has_text="New word").click()
    page.keyboard.type("plok")
    page.wait_for_selector(".lx-new-notice .lx-link")
    page.locator(".lx-new-notice .lx-link").click()
    page.wait_for_function("document.querySelector('.lx-entry-spelling')?.textContent === 'plok'")
    check("Open it opens the existing word and closes the field", page.locator(".lx-new").is_hidden()
          and page.locator('.lx-row[aria-current="true"] .lx-row-spelling').inner_text() == "plok")

    # --- a built-in script and a long list: scripts drawn only near the screen ---
    seclang = api.post(f"/api/worlds/{world}/languages", data={"name": "Seclang", "script": "maya"}).json()
    api.post(f"/api/worlds/{world}/languages/{seclang['id']}/words/import",
             json={"text": "\n".join(f"zq{i:03d} = placeholder" for i in range(300)), "dry_run": False})
    page.evaluate("worldbuilder.store.refreshDocuments()")
    page.locator('.doc-item[data-kind="language"]', has_text="Seclang").click()
    page.wait_for_function("document.querySelectorAll('.pane.is-active .lx-row').length === 300")
    page.wait_for_timeout(300)
    drawn = page.evaluate("document.querySelectorAll('.pane.is-active .lx-row-script svg[data-script=maya]').length")
    check("long list: only rows near the screen are drawn", 0 < drawn < 80, str(drawn))
    page.evaluate("document.querySelector('.pane.is-active .lx-list-scroll').scrollTop = 1e6")
    page.wait_for_timeout(300)
    last = page.evaluate("[...document.querySelectorAll('.pane.is-active .lx-row')].at(-1).querySelector('svg[data-script=maya]') !== null")
    check("scrolling draws the rest", last)
    check("list rows' scripts are decorative (no extra names)", page.evaluate(
        "[...document.querySelectorAll('.lx-row-script svg')].every((s) => !s.getAttribute('role') && !s.getAttribute('aria-label'))"))
    page.screenshot(path=str(scratch / "d3-maya.png"))
    page.locator('.doc-item[data-kind="language"]', has_text="Testlang").click()
    page.wait_for_selector(".lx-entry")

    # --- narrow pane ---
    page.set_viewport_size({"width": 900, "height": 800})
    page.wait_for_timeout(200)
    check("narrow: the word shows alone, with a Words button", page.locator(".lx-words").is_hidden() and page.locator(".lx-to-list").is_visible())
    page.locator(".lx-to-list").click()
    check("Words goes back to the list, focused on the row", page.locator(".lx-words").is_visible() and page.locator(".lx-main").is_hidden()
          and page.evaluate("document.activeElement.classList.contains('lx-row')"))
    page.keyboard.press("Enter")
    check("opening a word shows it alone", page.locator(".lx-main").is_visible() and page.locator(".lx-words").is_hidden())
    page.screenshot(path=str(scratch / "d3-narrow.png"))
    sideways = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
    check("no sideways scroll at 900px", not sideways)

    # The empty-name submission's 422 is expected; the browser logs it.
    errors = [e for e in errors if "status of 422" not in e]
    check("no page or console errors", not errors, "; ".join(errors[:5]))
    browser.close()

api.delete(f"/api/worlds/{world}")
passed = sum(ok for _, ok in results)
print(f"\n{passed} of {len(results)} passed")
