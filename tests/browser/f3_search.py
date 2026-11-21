"""F3 in Edge: global search (Ctrl+K). A throwaway world on the scratch server
(port 8765), placeholder strings only; speed on the synthetic world.

Usage: f3_search.py <screenshot dir> <synthetic world id>"""
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

shots = Path(sys.argv[1])
big_world = sys.argv[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
import fixture_world  # noqa: E402
from probes import CONTRAST, FOCUS, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Fthree check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, type_="character", **extra):
    return api.post(f"{W}/cards", json={"type": type_, "title": title, **extra}).json()


varn = card("Varn", "place", tags=["Coast"], body=[fixture_world.text_row("Harbour", "Boats come and go.")])
gate = card("Varnish Gate", tags=["Coast"])
other = card("Ilan", body=[fixture_world.text_row("", "Ilan once sailed past varn at dawn.")])
language = api.post(f"{W}/languages", data={"name": "Testlang", "script": "none"}).json()
word = api.post(f"{W}/languages/{language['id']}/words", json={"spelling": "varnek", "senses": [{"definition": "a harbour light"}]}).json()["word"]
timeline = api.post(f"{W}/documents", json={"kind": "timeline", "title": "Coast history"}).json()
entry = api.post(f"{W}/documents/{timeline['id']}/entries", json={"title": "Varn founded", "start": {"era": "year", "year": 12}}).json()["entry_id"]
api.post(f"{W}/documents", json={"kind": "canvas", "title": "Varn board"})

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1500, "height": 950})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        palette = page.locator("dialog.search-palette")
        field = palette.locator(".sp-input")
        options = lambda: page.evaluate(  # noqa: E731
            "[...document.querySelectorAll('.sp-option')].map((o) => o.querySelector('.sp-title').textContent)")
        live = lambda: page.evaluate("document.querySelector('.search-palette [role=status]').textContent")  # noqa: E731

        def search(text):
            field.fill(text)
            page.wait_for_function("(t) => document.querySelector('.sp-status').textContent && !document.querySelector('.sp-status').textContent.startsWith('Recently')"
                                   " && document.querySelector('.sp-input').value === t", arg=text)
            page.wait_for_timeout(250)

        # Open a few documents so there's something recent.
        for kind, doc_id in (("card", other["id"]), ("timeline", timeline["id"]), ("card", varn["id"])):
            page.evaluate(f"worldbuilder.workspace.open('{kind}', '{doc_id}')")
            page.wait_for_timeout(300)
        page.locator(".pane.is-active .section-body").first.click()

        # --- opening ---
        page.keyboard.press("Control+k")
        palette.wait_for()
        check("Ctrl+K opens the palette, even from inside the text being written", palette.is_visible())
        check("the input has focus and is a combobox tied to its listbox",
              page.evaluate("document.activeElement.classList.contains('sp-input')") and field.get_attribute("role") == "combobox"
              and page.locator(f"#{field.get_attribute('aria-controls')}").get_attribute("role") == "listbox")
        page.wait_for_function("document.querySelectorAll('.sp-option').length > 0")
        check("an empty query lists recently opened documents, newest first", options() == ["Varn", "Coast history", "Ilan"], str(options()))
        page.wait_for_function("document.querySelector('.search-palette [role=status]').textContent !== ''")
        check("...and says so through the dialog's live region", "3 recently opened documents" in live(), live())
        page.keyboard.press("Escape")
        check("Escape closes it and focus goes back into the section", page.evaluate("document.activeElement.classList.contains('section-body')"))
        body_text = fixture_world.texts(api.get(f"{W}/cards/{varn['id']}").json()["card"])[0][1]
        check("the shortcut didn't type into the text", body_text == "Boats come and go.")

        page.locator("#open-search").click()
        palette.wait_for()
        check("the top-bar search button opens it too (and says it opens a dialog)", page.locator("#open-search").get_attribute("aria-haspopup") == "dialog")

        # --- searching ---
        search("varn")
        got = options()
        check("results rank exact title, then title prefixes (newest first within a tier), then a body match",
              got[0] == "Varn" and set(got[1:5]) == {"Varnish Gate", "varnek", "Varn founded", "Varn board"} and got[5] == "Ilan", str(got))
        check("words, events and documents are found too", {"varnek", "Varn founded", "Varn board", "Ilan"} <= set(got), str(got))
        check("the count is announced", "result" in live(), live())
        marks = page.evaluate("[...document.querySelectorAll('.sp-option mark.sp-hit')].map((m) => m.textContent)")
        check("matches are emphasised (built from ranges)", "Varn" in marks and "varn" in marks, str(marks))
        ilan = page.locator(".sp-option", has_text="Ilan")
        check("a body match shows its snippet and where it was found", "Section: " in ilan.inner_text() and "sailed past varn" in ilan.inner_text(), ilan.inner_text())
        check("subtitles: type, language, timeline, document kind",
              "Place" in page.locator(".sp-option", has_text="Varn").first.inner_text()
              and "Testlang" in page.locator(".sp-option", has_text="varnek").inner_text()
              and "Coast history" in page.locator(".sp-option", has_text="Varn founded").inner_text()
              and "Canvas" in page.locator(".sp-option", has_text="Varn board").inner_text())
        check("names and contrast in the palette", not page.evaluate(UNNAMED, "dialog.search-palette")
              and not page.evaluate(CONTRAST, "dialog.search-palette"), str(page.evaluate(CONTRAST, "dialog.search-palette")))
        page.screenshot(path=str(shots / "f3-palette.png"))

        # Kinds and filters.
        palette.locator(".sp-kind", has_text="Words").click()
        palette.locator(".sp-kind", has_text="Events").click()
        palette.locator(".sp-kind", has_text="Documents").click()
        page.wait_for_timeout(400)
        check("kind chips narrow (Cards only)", sorted(options()) == ["Ilan", "Varn", "Varnish Gate"], str(options()))
        for label in ("Words", "Events", "Documents"):
            palette.locator(".sp-kind", has_text=label).click()
        palette.locator(".sp-filter").click()
        check("Filter shows type and tag choices in the dialog", palette.locator(".sp-filters").is_visible()
              and palette.locator(".sp-filter").get_attribute("aria-expanded") == "true")
        palette.locator(".sp-filters select").first.select_option(label="Place")
        page.wait_for_timeout(400)
        check("a card type narrows to cards of it", options() == ["Varn"] and "Cards only · Place" in palette.locator(".sp-narrowed").inner_text(), str(options()))
        palette.locator(".sp-narrowed .link-button").click()
        page.wait_for_timeout(400)
        search("#coast")
        check("a #tag term filters by tag", sorted(options()) == ["Varn", "Varnish Gate"], str(options()))
        search("#coast gate")
        check("...and combines with words", options() == ["Varnish Gate"], str(options()))

        # Stale answers are dropped: hold the first request back.
        page.evaluate("""() => { const real = window.fetch; window.__realFetch = real;
          window.fetch = function (...args) { return String(args[0]).includes('q=ilan')
            ? new Promise((r) => setTimeout(() => r(real.apply(window, args)), 700)) : real.apply(window, args); }; }""")
        field.fill("ilan")
        page.wait_for_timeout(200)
        field.fill("gate")
        page.wait_for_timeout(1200)
        check("a slow, older answer never replaces a newer one", options() == ["Varnish Gate"], str(options()))
        page.evaluate("() => { window.fetch = window.__realFetch; }")

        # --- keyboard and opening ---
        search("varn")
        second = options()[1]
        page.keyboard.press("ArrowDown")
        active = field.get_attribute("aria-activedescendant")
        check("ArrowDown moves the active option (aria-activedescendant, aria-selected)",
              active and page.locator(f"#{active}").get_attribute("aria-selected") == "true" and second in page.locator(f"#{active}").inner_text())
        while options()[page.evaluate("[...document.querySelectorAll('.sp-option')].findIndex((o) => o.getAttribute('aria-selected') === 'true')")] != "Varnish Gate":
            page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === 'card:{gate['id']}'")
        page.wait_for_function("!!document.activeElement.closest('.pane.is-active')", timeout=5000)
        check("Enter opens it, closes the palette and puts focus in the card", not palette.is_visible())
        page.keyboard.press("Control+k")
        search("varn")
        page.keyboard.press("Enter")  # Varn is already open in a tab
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === 'card:{varn['id']}'")
        check("an already-open document is brought forward, not opened twice",
              page.evaluate("worldbuilder.workspace.tabs.filter((t) => t.key.startsWith('card:')).length") == 3)
        panes = page.evaluate("worldbuilder.workspace.panes.length")
        page.keyboard.press("Control+k")
        search("varnek")
        page.keyboard.press("Control+Enter")
        page.wait_for_function(f"worldbuilder.workspace.panes.length === {panes + 1}")
        page.wait_for_function("document.querySelector('.pane.is-active .lx-spelling-text')?.textContent === 'varnek'", timeout=8000)
        check("a word opens in its language, beside (Ctrl+Enter)", True)
        page.keyboard.press("Control+k")
        search("founded")
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === 'timeline:{timeline['id']}'")
        page.wait_for_timeout(500)
        focused = page.evaluate("document.activeElement.getAttribute('aria-label') || document.activeElement.textContent")
        check("an event opens its timeline with that entry focused", "Varn founded" in focused, focused)

        # Recents remembered across a reload; Tab stays in the dialog with rings.
        page.reload()
        page.wait_for_selector(".doc-group")
        page.keyboard.press("Control+k")
        page.wait_for_function("document.querySelectorAll('.sp-option').length > 0")
        check("recents survive a reload, newest first", options()[:2] == ["Coast history", "Testlang"], str(options()))
        stops = []
        for _ in range(9):  # from the input: eight kind chips (Scenes since S2, Chapters since M4, Notes since P2, Map places since maps Phase 5), then Filter
            page.keyboard.press("Tab")
            stops.append(page.evaluate(FOCUS))
        field.focus()
        page.keyboard.press("Shift+Tab")  # before the input: the dialog's Close button
        stops.append(page.evaluate(FOCUS))
        labels = [s["label"] for s in stops]
        check("keyboard: Tab goes through the kind chips, Filter and Close, each with a ring",
              all(s["ring"] for s in stops) and labels[:8] == ["Cards", "Words", "Events", "Scenes", "Chapters", "Notes", "Map places", "Documents"]
              and labels[8].startswith("Filter") and labels[-1] == "Close",
              str([(s["label"], s["ring"]) for s in stops]))
        page.keyboard.press("Escape")

        # --- speed on the synthetic world ---
        page.goto(f"{BASE}/worlds/{big_world}")
        page.wait_for_selector(".doc-group")
        api.get(f"/api/worlds/{big_world}/search", params={"q": "warm"})
        times = []
        for q in ("ka", "vero", "tor ka", "rizo", "zzq", "#Rizoan ka", "senli dal"):
            start = time.perf_counter()
            api.get(f"/api/worlds/{big_world}/search", params={"q": q})
            times.append((time.perf_counter() - start) * 1000)
        check(f"2,000 cards: a search request takes {min(times):.0f}–{max(times):.0f} ms including HTTP", max(times) < 100, str(times))
        page.keyboard.press("Control+k")
        palette.wait_for()
        latency = page.evaluate("""() => new Promise((done) => {
          const list = document.querySelector('.sp-list'); const input = document.querySelector('.sp-input'); let t0;
          new MutationObserver((_, obs) => { if (!document.querySelector('.sp-status').textContent.startsWith('Recently')) {
            obs.disconnect(); requestAnimationFrame(() => done(performance.now() - t0)); } })
            .observe(list, { childList: true, subtree: true });
          t0 = performance.now(); input.value = 'rizo'; input.dispatchEvent(new Event('input', { bubbles: true }));
        })""")
        check(f"typing to results on screen: {latency:.0f} ms (a key after a pause asks at once, M4 option (b))", latency < 400, str(latency))

        check("no page or console errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
