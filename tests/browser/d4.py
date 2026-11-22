"""D4 in Edge: the word editor, links, delete, autosave, conflicts, drafts and
sync. Scratch server on 8765 (a scratch copy of the data). Placeholder strings
only. Runs in the frozen fixture world (tests/fixtures/regress_world.json), built
for the run and deleted at the end with its two test languages."""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

scratch = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
from probes import open_same_tabs, CONTRAST, UNNAMED  # noqa: E402
import fixture_world  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
world, _types = fixture_world.create(api)
W = f"/api/worlds/{world}"
A = api.post(f"{W}/languages", data={"name": "Testlang", "script": "vellum"}).json()
B = api.post(f"{W}/languages", data={"name": "Otherlang", "script": "maya"}).json()


def new(lang, spelling, **fields):
    return api.post(f"{W}/languages/{lang['id']}/words", json={"spelling": spelling, **fields}).json()["word"]


def get(lang, word):
    return api.get(f"{W}/languages/{lang['id']}/words/{word['id']}").json()


zub = new(A, "zub", senses=[{"definition": "first meaning"}])
plok = new(A, "plok")
qux1 = new(B, "qux", part_of_speech="noun", senses=[{"definition": "one thing"}])
qux2 = new(B, "qux", part_of_speech="verb", senses=[{"definition": "another thing"}])
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def probes(page, label, root):
    unnamed, low = page.evaluate(UNNAMED, root), page.evaluate(CONTRAST, root)
    check(f"{label}: every control has a name", not unnamed, "; ".join(unnamed[:4]))
    check(f"{label}: text contrast at least AA", not low, "; ".join(low[:4]))


def saved(page):
    page.wait_for_function("(() => { const s = [...worldbuilder.store.wordSessions.values()]; return s.length && s.every((x) => x.status === 'saved' || x.status === 'idle'); })()", timeout=10000)


ACTIVE = ".pane.is-active"
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: (errors.append(f"pageerror: {e}"), print("STACK", e.stack, "AFTER CHECK", len(results))))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('language', '{A['id']}')")
        page.wait_for_selector(f"{ACTIVE} .lx-row")
        page.locator(f"{ACTIVE} .lx-row", has_text="zub").click()
        page.wait_for_selector(f"{ACTIVE} .lx-editor .lx-spelling-text")
        spelling = page.locator(f"{ACTIVE} .lx-spelling-text")
        pron = page.locator(f"{ACTIVE} .lx-pron-text")

        # --- spellcheck and the basic fields ---
        check("spellcheck off: spelling and pronunciation", spelling.get_attribute("spellcheck") == "false" and pron.get_attribute("spellcheck") == "false")
        check("spellcheck on: definitions", page.locator(f"{ACTIVE} .lx-definition").first.get_attribute("spellcheck") == "true")
        spelling.click(); page.keyboard.press("End"); page.keyboard.type("b")
        saved(page)
        check("spelling saves", get(A, zub)["word"]["spelling"] == "zubb")
        check("the list row follows", page.locator(f"{ACTIVE} .lx-row[aria-current='true'] .lx-row-spelling").inner_text() == "zubb")
        check("the headword is redrawn and named", page.locator(f"{ACTIVE} .lx-headword svg").get_attribute("aria-label") == "zubb")
        # Emptying the spelling is pointed out, never saved.
        page.keyboard.press("Control+a"); page.keyboard.press("Backspace")
        page.wait_for_timeout(900)
        check("an empty spelling shows an error and isn't saved",
              "needs a spelling" in page.locator(f"{ACTIVE} .lx-inline-error").inner_text() and get(A, zub)["word"]["spelling"] == "zubb")
        page.keyboard.type("zubb9")
        saved(page)
        check("letters the script can't draw are listed", "“9”" in page.locator(f"{ACTIVE} .lx-unmapped").inner_text())
        page.keyboard.press("Backspace")
        page.keyboard.press("Enter")
        check("Enter in the spelling goes to the pronunciation", page.evaluate("document.activeElement.classList.contains('lx-pron-text')"))
        page.keyboard.type("zz-uhb")
        page.keyboard.press("Enter")
        check("Enter in the pronunciation goes to the first definition", page.evaluate("document.activeElement.classList.contains('lx-definition')"))
        saved(page)
        check("pronunciation saves", get(A, zub)["word"]["pronunciation"] == "zz-uhb")

        # --- part of speech ---
        page.locator(f"{ACTIVE} .lx-pos-chip").click()
        items = page.locator(".menu [role=menuitemradio], .menu [role=menuitem]").all_inner_texts()
        check("the part-of-speech menu has the approved list, Other and no None yet",
              all(any(part in i for i in items) for part in ("noun", "postposition", "suffix", "phrase", "Other"))
              and not any(i.strip() == "None" for i in items), str(items[:6]))
        page.locator(".menu button", has_text="verb").first.click()
        saved(page)
        check("choosing one saves it", get(A, zub)["word"]["part_of_speech"] == "verb")
        page.locator(f"{ACTIVE} .lx-pos-chip").click()
        page.locator(".menu button", has_text="Other").click()
        page.keyboard.press("Control+a"); page.keyboard.type("zzpos"); page.keyboard.press("Enter")
        saved(page)
        check("free text saves", get(A, zub)["word"]["part_of_speech"] == "zzpos")
        page.locator(f"{ACTIVE} .lx-pos-chip").click()
        items = page.locator(".menu button").all_inner_texts()
        check("parts already used in the language are offered", any("zzpos" in i for i in items))
        page.keyboard.press("Escape")

        # --- senses ---
        page.locator(f"{ACTIVE} .lx-example").first.click()
        page.keyboard.type("an example line")
        page.locator(f"{ACTIVE} .lx-sense .lx-add", has_text="sub-sense").first.click()
        page.keyboard.type("inner meaning")
        page.locator(f"{ACTIVE} .lx-senses + .lx-add").click()
        page.keyboard.type("second meaning")
        saved(page)
        senses = get(A, zub)["word"]["senses"]
        check("senses, sub-sense and example save", [s["definition"] for s in senses] == ["first meaning", "second meaning"]
              and senses[0]["example"] == "an example line" and senses[0]["subsenses"][0]["definition"] == "inner meaning", str(senses))
        check("several senses are numbered", page.locator(f"{ACTIVE} .lx-senses.is-numbered").count() == 1)
        page.locator(f"{ACTIVE} .lx-sense").nth(1).hover()
        page.locator(f"{ACTIVE} .lx-sense").nth(1).locator("> .lx-remove").click()
        saved(page)
        check("a sense is removed", len(get(A, zub)["word"]["senses"]) == 1)
        page.locator(".toast button", has_text="Undo").click()
        saved(page)
        check("Undo puts it back", [s["definition"] for s in get(A, zub)["word"]["senses"]] == ["first meaning", "second meaning"])

        # --- sections ---
        page.locator(f"{ACTIVE} .lx-add-section").click()
        check("Add a section focuses its heading, spellcheck off",
              page.evaluate("document.activeElement.classList.contains('section-heading-text') && document.activeElement.spellcheck === false"))
        page.keyboard.type("Origin"); page.keyboard.press("Enter"); page.keyboard.type("line one"); page.keyboard.press("Enter"); page.keyboard.type("line two")
        saved(page)
        check("a section saves, with its line break", get(A, zub)["word"]["sections"][0] == {
            **get(A, zub)["word"]["sections"][0], "heading": "Origin", "body": "line one\nline two"})

        # --- links ---
        page.locator(f"{ACTIVE} .lx-links .lx-add").click()
        page.locator(f"{ACTIVE} .lx-link-kind").select_option("related_to")
        page.locator(f"{ACTIVE} .lx-link-input").fill("qux")
        page.wait_for_selector(f"{ACTIVE} .lx-link-option[role=option]")
        metas = page.locator(f"{ACTIVE} .lx-link-option-meta").all_inner_texts()
        check("the picker tells same-spelled words apart, with their language",
              sorted(metas) == ["Otherlang · noun · one thing", "Otherlang · verb · another thing"], str(metas))
        page.keyboard.press("ArrowDown")  # second option
        chosen = page.evaluate(f"document.getElementById(document.querySelector('{ACTIVE} .lx-link-input').getAttribute('aria-activedescendant')).textContent")
        page.keyboard.press("Enter")       # pick
        page.keyboard.press("Enter")       # link
        page.wait_for_selector(f"{ACTIVE} .lx-link-group .lx-word-ref")
        relations = get(A, zub)["word"]["relations"]
        target = qux2 if "another" in chosen else qux1
        check("Related to is saved on this word", relations == [{"type": "related_to", "target_word_id": target["id"]}], str(relations))
        check("the link shows with its language", "Otherlang" in page.locator(f"{ACTIVE} .lx-link-group", has_text="Related to").inner_text())
        page.locator(f"{ACTIVE} .lx-links .lx-add").click()
        page.locator(f"{ACTIVE} .lx-link-kind").select_option("derives")
        page.locator(f"{ACTIVE} .lx-link-input").fill("plo")
        page.wait_for_selector(f"{ACTIVE} .lx-link-option[role=option]")
        page.keyboard.press("Enter"); page.keyboard.press("Enter")
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-link-groups').textContent.includes('Derives')")
        check("Derives is stored on the other word, as its derived from",
              get(A, plok)["word"]["relations"] == [{"type": "derived_from", "target_word_id": zub["id"]}])
        # Linking the same thing again says so.
        page.locator(f"{ACTIVE} .lx-links .lx-add").click()
        page.locator(f"{ACTIVE} .lx-link-kind").select_option("derives")
        page.locator(f"{ACTIVE} .lx-link-input").fill("plo")
        page.wait_for_selector(f"{ACTIVE} .lx-link-option[role=option]")
        page.keyboard.press("Enter"); page.keyboard.press("Enter")
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-link-error').textContent.includes('Already linked')")
        check("an existing link is pointed out", True)
        probes(page, "word editor with the link form", f"{ACTIVE} .lx-main")
        page.keyboard.press("Escape")
        page.screenshot(path=str(scratch / "d4-editor.png"), full_page=False)

        # Follow the link to plok (same language): it shows "Derived from zubb".
        page.locator(f"{ACTIVE} .lx-word-ref", has_text="plok").click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-spelling-text')?.textContent === 'plok'")
        check("a same-language link opens the word here", "Derived from" in page.locator(f"{ACTIVE} .lx-links").inner_text()
              and "zubb" in page.locator(f"{ACTIVE} .lx-links").inner_text())
        check("a word with no senses offers an empty definition", page.locator(f"{ACTIVE} .lx-definition").count() == 1)
        page.locator(f"{ACTIVE} .lx-definition").first.click(); page.keyboard.type("typed into the empty sense")
        saved(page)
        check("typing into it creates the sense", [s["definition"] for s in get(A, plok)["word"]["senses"]] == ["typed into the empty sense"])
        page.locator(f"{ACTIVE} .lx-link-list li").first.hover()
        page.locator(f"{ACTIVE} .lx-link-list .lx-remove").first.click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-link-groups').textContent.includes('No links yet')")
        check("removing a link", get(A, plok)["word"]["relations"] == [])
        page.locator(".toast button", has_text="Undo").last.click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-link-groups').textContent.includes('Derived from')")
        check("Undo restores it on the word that held it", get(A, plok)["word"]["relations"] == [{"type": "derived_from", "target_word_id": zub["id"]}])

        # Follow a link into another language: its tab opens on that word.
        page.locator(f"{ACTIVE} .lx-row", has_text="zubb").click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-spelling-text')?.textContent === 'zubb'")
        page.locator(f"{ACTIVE} .lx-word-ref", has_text="qux").click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-spelling-text')?.textContent === 'qux'")
        check("another language's word opens in its own tab", page.locator(".tab.is-selected .tab-title").inner_text() == "Otherlang")
        check("there it reads Related to zubb (the inverse)", "zubb" in page.locator(f"{ACTIVE} .lx-links").inner_text())
        page.locator(f"{ACTIVE} .lx-link-list li").first.hover()
        page.locator(f"{ACTIVE} .lx-link-list .lx-remove").first.click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-link-groups').textContent.includes('No links yet')")
        check("a two-way link is removed from its other end", get(A, zub)["word"]["relations"] == [])
        page.locator(".tab", has_text="Testlang").locator("[role=tab]").click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-spelling-text')?.textContent === 'zubb'")
        page.wait_for_function(f"!document.querySelector('{ACTIVE} .lx-link-groups').textContent.includes('qux')", timeout=5000)
        check("...and zubb's own links follow", True)

        # --- conflict: same key changed elsewhere, then Load theirs ---
        page.locator(f"{ACTIVE} .lx-definition").first.click(); page.keyboard.press("End"); page.keyboard.type(" mine")
        current = get(A, zub)["word"]
        theirs = [dict(s, definition="theirs") if i == 0 else s for i, s in enumerate(current["senses"])]
        api.patch(f"{W}/languages/{A['id']}/words/{zub['id']}", json={"base_revision": current["revision"], "senses": theirs})
        page.wait_for_function(f"worldbuilder.store.wordSessions.get('{zub['id']}').status === 'conflict'", timeout=10000)
        check("same-key conflict prompts", "Changed elsewhere" in page.locator(f"{ACTIVE} .pane-status").inner_text())
        page.locator(f"{ACTIVE} .pane-status button", has_text="Load theirs").click()
        page.wait_for_function(f"document.querySelector('{ACTIVE} .lx-definition').textContent === 'theirs'")
        check("Load theirs shows theirs", get(A, zub)["word"]["senses"][0]["definition"] == "theirs")
        # Different key changed elsewhere: merges silently.
        pron.click(); page.keyboard.press("End"); page.keyboard.type("x")
        current = get(A, zub)["word"]
        api.patch(f"{W}/languages/{A['id']}/words/{zub['id']}", json={"base_revision": current["revision"], "part_of_speech": "noun"})
        saved(page)
        merged = get(A, zub)["word"]
        check("a different key merges", merged["part_of_speech"] == "noun" and merged["pronunciation"] == "zz-uhbx")

        # --- another window follows ---
        other = context.new_page()
        other.goto(f"{BASE}/worlds/{world}")
        open_same_tabs(page, other)   # a second window starts with the new-tab page (workspace-drag P3)
        other.wait_for_selector(".lx-spelling-text")
        other.locator(".tab", has_text="Testlang").locator("[role=tab]").click()
        other.wait_for_function("document.querySelector('.pane.is-active .lx-spelling-text')?.textContent === 'zubb'")
        pron.click(); page.keyboard.press("End"); page.keyboard.type("y")
        other.wait_for_function("document.querySelector('.pane.is-active .lx-pron-text').textContent.endsWith('xy')", timeout=8000)
        check("another window follows an edit", True)
        other.close()

        # --- a draft survives a reload ---
        page.route("**/words/*", lambda route: route.abort() if route.request.method == "PATCH" else route.continue_())
        pron.click(); page.keyboard.press("End"); page.keyboard.type("z")
        page.wait_for_function(f"worldbuilder.store.wordSessions.get('{zub['id']}').status === 'error'", timeout=10000)
        check("the draft is kept under its own key", "xyz" in (page.evaluate(f"localStorage.getItem('worldbuilder:draft:{world}:word:{zub['id']}')") or ""))
        page.reload()
        page.wait_for_function("document.querySelector('.pane.is-active .lx-pron-text')?.textContent.endsWith('xyz')", timeout=10000)
        check("after reload the draft is back on screen", not get(A, zub)["word"]["pronunciation"].endswith("xyz"))
        page.unroute("**/words/*")
        page.wait_for_function(f"worldbuilder.store.wordSessions.get('{zub['id']}')?.status === 'saved'", timeout=15000)
        check("and saves once reachable", get(A, zub)["word"]["pronunciation"].endswith("xyz"))

        # --- delete ---
        api.post(f"{W}/languages/{A['id']}/words/{plok['id']}/relations", json={"type": "related_to", "target_word_id": zub["id"]})
        page.locator(f"{ACTIVE} .lx-delete").click()
        message = page.locator(f"{ACTIVE} .lx-confirm-text").inner_text()
        check("Delete asks inline, naming the links, focus on Cancel", "zubb" in message and "link" in message
              and page.evaluate("document.activeElement.textContent === 'Cancel'"), message)
        page.keyboard.press("Enter")
        check("Cancel returns to the button", page.evaluate("document.activeElement.classList.contains('lx-delete')"))
        page.locator(f"{ACTIVE} .lx-delete").click()
        page.locator(f"{ACTIVE} .lx-confirm .button.danger").click()
        page.wait_for_function(f"![...document.querySelectorAll('{ACTIVE} .lx-row-spelling')].some((s) => s.textContent === 'zubb')")
        check("the word is gone from the list and the server",
              api.get(f"{W}/languages/{A['id']}/words/{zub['id']}").status_code == 404)
        check("the next word opens", page.locator(f"{ACTIVE} .lx-spelling-text").inner_text() == "plok")
        check("links to it were removed", get(A, plok)["word"]["relations"] == [])
        check("plok's view drops the link", "zubb" not in page.locator(f"{ACTIVE} .lx-links").inner_text())

        errors = [e for e in errors if "ERR_FAILED" not in e and "status of 409" not in e]  # blocked saves; the conflict tests
        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    for lang in (A, B):
        api.delete(f"{W}/documents/{lang['id']}")
    fixture_world.delete(api, world)
print(f"\n{sum(results)} of {len(results)} passed")
