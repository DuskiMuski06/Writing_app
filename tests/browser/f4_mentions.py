"""F4 in Edge: tags that name cards, and "Mentioned in". A throwaway world on the
scratch server (port 8765), placeholder strings only; speed on the synthetic world.

Usage: f4_mentions.py <screenshot dir> <synthetic world id>"""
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
world = api.post("/api/worlds", json={"name": "Ffour check"}).json()["id"]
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


varn = card("Varn", "place")
city = card("Varn City", "place")
keep_a = card("Keep", "place")
keep_b = card("Keep", "item")
holder = card("Holder", tags=["Varn", "Keep", "plain"],
              body=[fixture_world.text_row("Travels", "We left Varn for Varn City, then Varn again.")])
other = card("Other", tags=["Varn"])
fans = [card(f"Fan {n}", tags=["Varn"]) for n in range(11)]
language = api.post(f"{W}/languages", data={"name": "Testlang", "script": "none"}).json()
api.post(f"{W}/languages/{language['id']}/words", json={"spelling": "zub", "senses": [{"definition": "a stone of Varn"}]})
timeline = api.post(f"{W}/documents", json={"kind": "timeline", "title": "Ages"}).json()
api.post(f"{W}/documents/{timeline['id']}/entries", json={"title": "Founding", "note": "Varn was founded."})


def tags_of(card_id):
    return api.get(f"{W}/cards/{card_id}").json()["card"]["tags"]


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        pane = ".pane.is-active"
        active_key = lambda: page.evaluate("worldbuilder.workspace.activePane.tabKey")  # noqa: E731

        def open_card(card_id):
            page.evaluate(f"worldbuilder.workspace.open('card', '{card_id}')")
            page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === 'card:{card_id}'")
            page.wait_for_selector(f"{pane} .chip-row.tags")

        # --- tag chips name cards ---
        open_card(holder["id"])
        chip = lambda text: page.locator(f"{pane} .chip-row.tags .chip", has=page.locator(".chip-text").get_by_text(text, exact=True))  # noqa: E731
        varn_button = chip("Varn").locator(".tag-card")
        varn_button.hover()
        page.wait_for_selector(".lx-tip:not([hidden]) .mp-card", timeout=4000)
        preview = page.locator(".lx-tip").inner_text()
        check("a tag naming a card shows that card's icon as its own button; hovering it shows the card's title and type (F5's preview)",
              varn_button.get_attribute("aria-label") == "Open card Varn" and "Varn" in preview and "Place" in preview, preview)
        page.mouse.move(5, 5)
        check("a plain tag has no button", chip("plain").locator(".tag-card").count() == 0)
        check("an ambiguous tag's button opens a menu", chip("Keep").locator(".tag-card").get_attribute("aria-haspopup") == "menu")
        check("names and contrast in the tag row", not page.evaluate(UNNAMED, f"{pane} .chip-row.tags")
              and not page.evaluate(CONTRAST, f"{pane} .chip-row.tags"), str(page.evaluate(CONTRAST, f"{pane} .chip-row.tags")))

        # Keyboard: Tab reaches the card button before the chip text.
        chip("Varn").locator(".tag-card").focus()
        ring = page.evaluate(FOCUS)
        check("the card button takes focus with a ring", ring["ring"] and ring["label"] == "Open card Varn", str(ring))
        page.keyboard.press("Tab")
        check("...and Tab moves on to the chip's text (which still filters)", page.evaluate("document.activeElement.classList.contains('chip-link')"))
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === 'card:{varn['id']}'")
        check("Enter on it opens the card", True)
        open_card(holder["id"])
        panes = page.evaluate("worldbuilder.workspace.panes.length")
        chip("Varn").locator(".tag-card").click(modifiers=["Control"])
        page.wait_for_function(f"worldbuilder.workspace.panes.length === {panes + 1}")
        check("Ctrl+click opens it beside", active_key() == f"card:{varn['id']}")
        page.evaluate("worldbuilder.workspace.closePane(worldbuilder.workspace.activePane)")
        page.wait_for_selector(f"{pane} .chip-row.tags")
        chip("Keep").locator(".tag-card").focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(".menu")
        names = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => b.textContent)")
        check("the ambiguous menu lists both cards with their types", len(names) == 2 and all(n.startswith("Keep") for n in names)
              and any("Place" in n for n in names) and any("Item" in n for n in names), str(names))
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        page.wait_for_function("worldbuilder.workspace.activePane.tabKey.startsWith('card:keep')")
        check("choosing from it opens that card (keyboard)", active_key() in (f"card:{keep_a['id']}", f"card:{keep_b['id']}"))
        open_card(holder["id"])
        chip("plain").locator(".chip-link").click()
        check("the chip's text still filters the sidebar", "#plain" in page.locator(".doc-filter-note").inner_text())
        page.locator(".doc-filter-note .link-button").click()

        # --- autocomplete suggests cards, added as their exact title ---
        page.locator(f"{pane} .chip-row.tags .chip-add").click()
        page.keyboard.type("varn c")
        option = page.locator(f"{pane} .chip-option", has_text="Varn City")
        check("autocomplete suggests a card whose title matches, marked with its type icon",
              option.count() == 1 and option.locator(".tag-card-mark").count() == 1
              and option.get_attribute("aria-label") == "Varn City, the Place card", option.get_attribute("aria-label") if option.count() else "")
        for _ in range(12):  # to the card suggestion
            active = page.evaluate(f"document.getElementById(document.querySelector('{pane} .chip-input').getAttribute('aria-activedescendant') || 'none')?.getAttribute('aria-label') || ''")
            if active.startswith("Varn City"):
                break
            page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{holder['id']}').status === 'saved'")
        page.wait_for_timeout(700)
        check("choosing it adds the tag spelled exactly as the title", "Varn City" in tags_of(holder["id"]), str(tags_of(holder["id"])))
        check("...and the new chip names that card", chip("Varn City").locator(".tag-card").get_attribute("aria-label") == "Open card Varn City")

        # --- Mentioned in, on the target ---
        open_card(varn["id"])
        page.wait_for_function(f"document.querySelector('{pane} .mentions h3').textContent.startsWith('Mentioned in (')")
        heading = page.locator(f"{pane} .mentions h3").text_content()
        check("Mentioned in counts every source (13 tagged, 3 in text)", heading == "Mentioned in (16)", heading)
        tagged = page.locator(f"{pane} .mentions .mt-block").first
        check("Tagged with this card lists the first 10, then Show all",
              "Tagged with this card (13)" in tagged.text_content() and tagged.locator(".mt-row").count() == 10
              and tagged.locator(".mt-more").inner_text() == "Show all 13")
        tagged.locator(".mt-more").focus()
        page.keyboard.press("Enter")
        check("Show all shows the rest (keyboard), focus on the first row it added", tagged.locator(".mt-row").count() == 13
              and page.evaluate("document.activeElement.closest('.mt-row') !== null"))
        text = page.locator(f"{pane} .mentions .mt-block").nth(1)
        check("text mentions: the card (2, not counting Varn City), the word and the event",
              "Named in text (4 in 3 places)" in text.text_content() and "2 mentions" in text.locator(".mt-row", has_text="Holder").inner_text(),
              text.inner_text()[:200])
        marks = page.evaluate(f"[...document.querySelectorAll('{pane} .mentions .mt-snippet mark')].map((m) => m.textContent)")
        check("snippets emphasise the name (built from ranges)", marks and all(m == "Varn" for m in marks), str(marks))
        check("names and contrast in Mentioned in", not page.evaluate(UNNAMED, f"{pane} .mentions")
              and not page.evaluate(CONTRAST, f"{pane} .mentions"), str(page.evaluate(CONTRAST, f"{pane} .mentions")))
        page.screenshot(path=str(shots / "f4-mentions.png"), full_page=True)

        # Opening sources: a word in its language, an event on its timeline.
        text.locator(".mt-row", has_text="zub").locator(".ref").focus()
        page.keyboard.press("Enter")
        page.wait_for_function("document.querySelector('.pane.is-active .lx-spelling-text')?.textContent === 'zub'", timeout=8000)
        check("a dictionary word opens in its language", True)
        open_card(varn["id"])
        page.wait_for_selector(f"{pane} .mentions .mt-row")
        # Link… from a tagged row (keyboard), then the row shows as related.
        link = page.locator(f"{pane} .mentions .mt-block").nth(1).locator(".mt-row", has_text="Holder").locator(".mt-link")
        link.focus()
        page.keyboard.press("Enter")
        dialog = page.locator("dialog.dialog")
        check("Link… opens the picker with both ends fixed", "Link “Holder” to “Varn”" in dialog.locator("h2").inner_text()
              and page.evaluate("document.activeElement.classList.contains('link-input')"))
        page.keyboard.type("ally of")
        check("...previewing the link from the mentioning card", "Holder — ally of — Varn" in dialog.locator(".link-preview").inner_text(),
              dialog.locator(".link-preview").inner_text())
        page.keyboard.press("Enter")
        page.wait_for_function(f"[...document.querySelectorAll('{pane} .mentions .mt-row')].filter((r) => r.textContent.includes('Holder')).every((r) => r.querySelector('.mt-related'))", timeout=6000)
        holder_links = api.get(f"{W}/cards/{holder['id']}").json()["card"]["links"]
        check("it saves on the mentioning card, and its rows show as related",
              holder_links == [{"target_card_id": varn["id"], "relation": "ally-of"}], str(holder_links))

        # The switch.
        toggle = page.locator(f"{pane} .mt-switch")
        toggle.focus()
        page.keyboard.press("Space")
        page.wait_for_function(f"document.querySelector('{pane} .mt-switch').getAttribute('aria-checked') === 'false'", timeout=6000)
        page.wait_for_timeout(500)
        check("Find mentions of this card switches off (saved)", api.get(f"{W}/cards/{varn['id']}").json()["card"]["track_mentions"] is False)
        open_card(holder["id"])
        check("...and tags stop naming it, live", chip("Varn").locator(".tag-card").count() == 0)
        open_card(varn["id"])
        page.locator(f"{pane} .mt-switch").click()
        page.wait_for_timeout(1200)

        # --- renaming offers to update the tags ---
        title = page.locator(f"{pane} .card-title-text")
        title.click()
        page.keyboard.press("End")
        page.keyboard.type(" Harbour")
        toast = page.locator(".toast", has_text="tagged “Varn”")
        toast.wait_for(timeout=8000)
        check("after the rename settles, a toast offers to update the tags",
              "13 cards are tagged “Varn”. Update them to “Varn Harbour”?" in toast.inner_text(), toast.inner_text())
        toast.locator(".toast-action").focus()
        page.keyboard.press("Enter")
        confirm = page.locator("dialog.dialog")
        check("Update (keyboard) confirms the count, Cancel focused", "on 13 cards" in confirm.locator(".dialog-message").inner_text()
              and page.evaluate("document.activeElement.textContent") == "Cancel")
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        page.wait_for_function(f"(async () => true)()")
        page.wait_for_timeout(1000)
        check("Update renames the tag on those cards", "Varn Harbour" in tags_of(other["id"]) and "Varn" not in tags_of(fans[0]["id"]))
        check("...with Undo offered", page.locator(".toast", has_text="Updated the tag on 13 cards").count() == 1)
        page.locator(f"{pane} .chip-row.aliases .chip-add").click()
        page.keyboard.type("Old Port")
        page.keyboard.press("Enter")
        page.keyboard.press("Escape")
        page.wait_for_timeout(2500)
        check("adding an alias while the title still names the tags: no toast", page.locator(".toast", has_text="tagged").count() == 0)

        # --- elsewhere: tag manager, saved filter rows, search ---
        page.locator("#doc-filter").click()
        page.locator(".menu .menu-item", has_text="Manage tags").click()
        row = page.locator(".tm-row", has_text="#Varn Harbour")
        check("the tag manager shows the card a tag names", "names" in row.locator(".tm-card").inner_text() and "Varn Harbour" in row.inner_text())
        page.keyboard.press("Escape")
        flt = api.post(f"{W}/documents", json={"kind": "filter", "title": "Holders", "data": {"query": "holder"}}).json()
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.evaluate(f"worldbuilder.workspace.open('filter', '{flt['id']}')")
        page.wait_for_selector(f"{pane} .fl-row")
        page.locator(f"{pane} .fl-row").first.focus()
        page.keyboard.press("ArrowRight")
        focused = page.evaluate("document.activeElement.getAttribute('aria-label')")
        check("saved-filter rows: Right arrow reaches a tag's card button", focused and focused.startswith("Open card"), focused)
        page.keyboard.press("ArrowLeft")
        check("...and Left arrow goes back to the row", page.evaluate("document.activeElement.classList.contains('fl-row')"))
        page.keyboard.press("Control+k")
        page.locator(".sp-input").fill("holder")
        page.wait_for_function("document.querySelector('.sp-option .sp-tags')")
        check("search results show tags with the card they name", page.locator(".sp-option .sp-tag .tag-card-mark").count() >= 1)
        page.keyboard.press("Escape")

        # --- speed on the synthetic world ---
        big = f"/api/worlds/{big_world}"
        busiest = max(((d["id"]) for d in api.get(f"{big}/documents").json() if d["kind"] == "card"), key=lambda i: i)
        start = time.perf_counter()
        api.get(f"{big}/cards/{busiest}/mentions")
        first = (time.perf_counter() - start) * 1000
        warm = []
        for card_id in [d["id"] for d in api.get(f"{big}/documents").json() if d["kind"] == "card"][:20]:
            start = time.perf_counter()
            api.get(f"{big}/cards/{card_id}/mentions")
            warm.append((time.perf_counter() - start) * 1000)
        warm.sort()
        check(f"2,000 cards: mentions {first:.0f} ms the first time, then median {warm[10]:.0f} ms, worst {warm[-1]:.0f} ms", warm[-1] < 200, str(warm))

        check("no page or console errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
