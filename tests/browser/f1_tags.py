"""F1 in Edge: tags. Throwaway worlds on the scratch server (port 8765), placeholder
strings only; the speed checks use the synthetic world from tests/synthetic_world.py.

Usage: f1_tags.py <scratch data/worlds dir> <synthetic world id>"""
import json
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

data_dir = Path(sys.argv[1])
big_world = sys.argv[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
from probes import CONTRAST, FOCUS, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Fone check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, tags, type_="character"):
    return api.post(f"{W}/cards", json={"type": type_, "title": title, "tags": tags}).json()


def store_tags(card_id, tags):
    """Write tags straight into the file, as older data might hold them (the API
    would clean them and adopt the world's spelling)."""
    path = data_dir / world / "cards" / f"{card_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["tags"] = tags
    path.write_text(json.dumps(data), encoding="utf-8")


def tags_of(card_id):
    return api.get(f"{W}/cards/{card_id}").json()["card"]["tags"]


alpha = card("Alpha", ["Magic", "Sea"])
beta = card("Beta", ["Magic"])
gamma = card("Gamma", ["Lore"])
delta = card("Delta", [])
eps = card("Epsilon", ["Placeholder"])
store_tags(eps["id"], ["magic", "Mágic"])  # variants of Magic, from "older data"
tree = api.post(f"{W}/documents", json={"kind": "tree", "title": "Some tree"}).json()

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
        shown_titles = lambda: page.evaluate(  # noqa: E731
            "[...document.querySelectorAll('#doc-list .doc-item')].map((b) => b.querySelector('.doc-title').textContent)")

        summaries = api.get(f"{W}/documents").json()
        check("card summaries carry tags", next(d for d in summaries if d["id"] == eps["id"])["tags"] == ["magic", "Mágic"])

        # --- the tag editor: combobox with the world's tags, most used first ---
        page.evaluate(f"worldbuilder.workspace.open('card', '{delta['id']}')")
        page.wait_for_selector(".pane.is-active .chip-row.tags")
        tags_row = page.locator(".pane.is-active .chip-row.tags")
        tags_row.locator(".chip-add").click()
        field = tags_row.locator(".chip-input")
        check("the tag input is a combobox tied to its listbox",
              field.get_attribute("role") == "combobox" and field.get_attribute("aria-autocomplete") == "list"
              and page.locator(f"#{field.get_attribute('aria-controls')}").get_attribute("role") == "listbox")
        options = lambda: page.evaluate(  # noqa: E731
            "[...document.querySelectorAll('.pane.is-active .chip-options li')].map((li) => li.querySelector('.chip-option-text').textContent)")
        check("opening shows the world's tags, most used first (variants counted together)",
              options()[:3] == ["Magic", "Lore", "Sea"] or options()[:1] == ["Magic"], str(options()))
        check("...and the list is expanded", field.get_attribute("aria-expanded") == "true")
        field.type("se")
        check("typing narrows the suggestions", options() == ["Sea"], str(options()))
        page.keyboard.press("ArrowDown")
        active = field.get_attribute("aria-activedescendant")
        check("ArrowDown makes an option active (aria-activedescendant, aria-selected)",
              active and page.locator(f"#{active}").get_attribute("aria-selected") == "true")
        check("options are named with their card count", page.locator(f"#{active}").get_attribute("aria-label") == "Sea, 1 card")
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.store.sessions.get('{delta['id']}').status === 'saved'")
        check("Enter picks it and saves", tags_of(delta["id"]) == ["Sea"])
        field.type("#MÁGIC")
        page.keyboard.press("Enter")
        page.wait_for_timeout(700)
        page.wait_for_function(f"worldbuilder.store.sessions.get('{delta['id']}').status === 'saved'")
        check("a typed tag drops its # and adopts the world's spelling", tags_of(delta["id"]) == ["Sea", "Magic"], str(tags_of(delta["id"])))
        field.type("magic")
        page.keyboard.press("Enter")
        field.type("  new    one ")
        page.keyboard.press("Enter")
        page.wait_for_timeout(700)
        page.wait_for_function(f"worldbuilder.store.sessions.get('{delta['id']}').status === 'saved'")
        check("a repeat (ignoring case and accents) isn't added; inner spaces collapse",
              tags_of(delta["id"]) == ["Sea", "Magic", "new one"], str(tags_of(delta["id"])))
        field.type("x" * 41)
        page.keyboard.press("Enter")
        check("a tag over 40 characters is refused with a message, text kept",
              "40" in tags_row.locator(".chip-error").inner_text() and field.input_value() == "x" * 41)
        field.fill("")
        field.type("e")
        page.keyboard.press("Escape")
        check("Escape closes the suggestions first", field.is_visible() and field.get_attribute("aria-expanded") == "false")
        page.keyboard.press("Escape")
        check("...then the input, back to + Add", page.evaluate("document.activeElement.classList.contains('chip-add')"))
        check("names and contrast in the tag row", not page.evaluate(UNNAMED, ".pane.is-active .chip-row.tags")
              and not page.evaluate(CONTRAST, ".pane.is-active .chip-row.tags"))
        tags_row.locator(".chip-add").click()
        check("no unnamed controls or low contrast with the suggestions open",
              not page.evaluate(UNNAMED, ".pane.is-active .card-head") and not page.evaluate(CONTRAST, ".pane.is-active .chip-options"),
              str(page.evaluate(CONTRAST, ".pane.is-active .chip-options")))
        page.screenshot(path=str(data_dir.parent.parent / "f1-suggest.png"))
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")

        # --- clicking a tag filters the sidebar ---
        tags_row.locator(".chip-link", has_text="Magic").click()
        page.wait_for_timeout(100)
        check("clicking a tag chip filters the sidebar to it (variants included; other documents hidden)",
              sorted(shown_titles()) == ["Alpha", "Beta", "Delta", "Epsilon"], str(shown_titles()))
        note = page.locator(".doc-filter-note").inner_text()
        check("the note says so", "Filtered: 4 of 6" in note and "#Magic" in note, note)
        check("...and it's announced", "Magic: 4 cards" in announced(), announced())
        tags_row.locator(".chip-link", has_text="Sea").click(modifiers=["Control"])
        check("Ctrl+click adds a tag (any of them)", "Filtered: 4 of 6" in page.locator(".doc-filter-note").inner_text()
              and "#Magic, #Sea" in page.locator(".doc-filter-note").inner_text())
        tags_row.locator(".chip-link", has_text="new one").focus()
        page.keyboard.press("Enter")
        check("Enter on a chip filters too (keyboard)", shown_titles() == ["Delta"], str(shown_titles()))
        ring = page.evaluate(FOCUS)
        check("the chip button shows a focus ring", ring["ring"] and "Show cards tagged new one" == ring["label"], str(ring))

        # --- the filter menu: Tags section ---
        page.locator("#doc-filter").click()
        menu = page.locator(".menu")
        items = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => [b.getAttribute('role'), b.textContent.trim(), b.getAttribute('aria-checked')])")
        check("the filter menu lists tags with counts, as checkboxes",
              ["menuitemcheckbox", "Magic4, 4 cards", "false"] in items and ["menuitemcheckbox", "Lore1, 1 card", "false"] in items, str(items))
        check("...the count is spoken as words, not a bare number", page.evaluate(
            "[...document.querySelectorAll('.menu .menu-hint')].every((h) => h.getAttribute('aria-hidden') === 'true')"))
        check("...with Any/All and Manage tags…", any("Any of these tags" in i[1] for i in items) and any("Manage tags" in i[1] for i in items))
        menu.locator(".menu-item", has_text="new one").click()
        check("unticking keeps the menu open (several choices in a row)", menu.is_visible())
        menu.locator(".menu-item", has_text="Magic").click()
        menu.locator(".menu-item", has_text="Sea").click()
        menu.locator(".menu-item", has_text="All of these tags").click()
        check("All: only cards with every chosen tag", shown_titles() == ["Alpha", "Delta"], str(shown_titles()))
        check("focus stays on the item just chosen", "All of these tags" in page.evaluate("document.activeElement.textContent"))
        check("names and contrast in the menu", not page.evaluate(UNNAMED, ".menu") and not page.evaluate(CONTRAST, ".menu"),
              str(page.evaluate(CONTRAST, ".menu")))
        page.keyboard.press("Escape")
        check("Escape returns focus to the filter button", page.evaluate("document.activeElement.id") == "doc-filter")

        page.reload()
        page.wait_for_selector(".doc-group")
        check("the tag filter and All survive a reload", shown_titles() == ["Alpha", "Delta"]
              and "all of #Magic, #Sea" in page.locator(".doc-filter-note").inner_text(), page.locator(".doc-filter-note").inner_text())
        page.locator(".doc-filter-note .link-button").click()
        check("Clear clears tags too", len(shown_titles()) == 6)
        page.fill("#doc-search", "lore")
        check("sidebar search matches tags", shown_titles() == ["Gamma"], str(shown_titles()))
        page.fill("#doc-search", "")

        # --- the tag manager ---
        page.evaluate(f"worldbuilder.workspace.open('card', '{alpha['id']}')")
        page.wait_for_selector(".pane.is-active .chip-row.tags .chip")
        page.locator("#doc-filter").click()
        page.locator(".menu .menu-item", has_text="Manage tags").click()
        dialog = page.locator("dialog.tag-manager")
        dialog.wait_for()
        rows = lambda: page.evaluate(  # noqa: E731
            "[...document.querySelectorAll('.tm-row')].map((r) => r.querySelector('.tm-tag').textContent + ' ' + r.querySelector('.tm-count').textContent)")
        check("the manager lists every tag with its count", rows() == ["#Magic 4 cards", "#Sea 2 cards", "#Lore 1 card", "#new one 1 card"], str(rows()))
        variants = dialog.locator(".tm-row", has_text="#Magic").locator(".tm-variants").inner_text()
        check("variants that differ by case or accents show together", "magic (1)" in variants and "Mágic (1)" in variants, variants)
        check("focus starts in Find", page.evaluate("document.activeElement.classList.contains('tm-find')"))
        check("names and contrast in the manager", not page.evaluate(UNNAMED, "dialog.tag-manager")
              and not page.evaluate(CONTRAST, "dialog.tag-manager"), str(page.evaluate(CONTRAST, "dialog.tag-manager")))
        page.screenshot(path=str(data_dir.parent.parent / "f1-manager.png"))
        stops = []
        for _ in range(13):  # from Find: Tidy, then Rename / Merge into / Delete on each of 4 rows
            page.keyboard.press("Tab")
            stops.append(page.evaluate(FOCUS))
        labels = [s["label"] for s in stops]
        check("keyboard: Tab reaches Find, Tidy and every row's actions, each with a ring, and stays in the dialog",
              all(s["ring"] for s in stops) and labels[0] == "Tidy variants…" and "Rename Magic" in labels
              and labels[-1] == "Delete new one" and page.evaluate("document.activeElement.closest('dialog.tag-manager') !== null"),
              str([(s["label"], s["ring"]) for s in stops if not s["ring"]] or labels))
        find_box = dialog.locator(".tm-find")
        find_box.focus()

        # Tidy, with the count in the confirmation, then Undo.
        dialog.locator("button", has_text="Tidy variants").click()
        confirm = page.locator("dialog.dialog").last
        message = confirm.locator(".dialog-message").inner_text()
        check("Tidy's confirmation states how many cards", "on 1 card" in message and "magic → Magic" in message, message)
        confirm.locator("button", has_text="Tidy").click()
        page.wait_for_function("document.querySelector('.tm-status').textContent.includes('Tidied')")
        check("Tidy unifies the variants to the most-used spelling", tags_of(eps["id"]) == ["Magic"], str(tags_of(eps["id"])))
        check("...and the status offers Undo", dialog.locator(".tm-status .link-button", has_text="Undo").is_visible())
        dialog.locator(".tm-status .link-button", has_text="Undo").click()
        page.wait_for_function("document.querySelector('.tm-status').textContent.includes('Undone')")
        check("Undo puts the old spellings back", tags_of(eps["id"]) == ["magic", "Mágic"], str(tags_of(eps["id"])))

        # A second window follows a rename.
        other = context.new_page()
        other.goto(f"{BASE}/worlds/{world}")
        other.wait_for_selector(".doc-group")
        other.evaluate(f"worldbuilder.workspace.open('card', '{alpha['id']}')")
        other.wait_for_selector(".pane.is-active .chip-row.tags .chip")

        dialog.locator(".tm-row", has_text="#Sea").locator("button", has_text="Rename").click()
        rename = page.locator("dialog.dialog").last
        rename.locator("input").fill("Ocean")
        rename.locator("button[type=submit]").click()
        confirm = page.locator("dialog.dialog").last
        check("Rename confirms with the card count", "on 2 cards" in confirm.locator(".dialog-message").inner_text())
        confirm.locator("button", has_text="Rename").click()
        page.wait_for_function("document.querySelector('.tm-status').textContent.includes('Renamed')")
        check("Rename changes every card", tags_of(alpha["id"]) == ["Magic", "Ocean"] and "Ocean" in tags_of(delta["id"]))
        check("the open card's chips follow", page.locator(".pane.is-active .chip-row.tags .chip-text", has_text="Ocean").count() == 1)
        other.wait_for_function("[...document.querySelectorAll('.pane.is-active .chip-row.tags .chip-text')].some((c) => c.textContent === 'Ocean')", timeout=5000)
        check("...and so does another window's", True)

        # Rename onto an existing tag merges, keeping its spelling.
        dialog.locator(".tm-row", has_text="#Ocean").locator("button", has_text="Rename").click()
        rename = page.locator("dialog.dialog").last
        rename.locator("input").fill("lore")
        rename.locator("button[type=submit]").click()
        confirm = page.locator("dialog.dialog").last
        check("renaming onto an existing tag says it will merge", "already exists" in confirm.locator(".dialog-message").inner_text())
        confirm.locator("button", has_text="Merge").click()
        page.wait_for_function("document.querySelector('.tm-status').textContent.includes('Merged')")
        check("...and the cards take the existing spelling", tags_of(alpha["id"]) == ["Magic", "Lore"], str(tags_of(alpha["id"])))

        # Merge into (a select), then Delete.
        dialog.locator(".tm-row", has_text="#new one").locator("button", has_text="Merge into").click()
        merge = page.locator("dialog.dialog").last
        check("Merge into opens with focus on the list of tags", page.evaluate("document.activeElement.tagName") == "SELECT")
        merge.locator("select").select_option(label="#Magic (4 cards)")
        merge.locator("button[type=submit]").click()
        page.locator("dialog.dialog").last.locator("button", has_text="Merge").click()
        page.wait_for_function("document.querySelector('.tm-status').textContent.includes('Merged #new one')")
        check("Merge into: a card with both keeps one", tags_of(delta["id"]) == ["Lore", "Magic"], str(tags_of(delta["id"])))
        dialog.locator(".tm-row", has_text="#Lore").locator("button", has_text="Delete").click()
        confirm = page.locator("dialog.dialog").last
        check("Delete warns with the count and focuses Cancel", "from 3 cards" in confirm.locator(".dialog-message").inner_text()
              and page.evaluate("document.activeElement.textContent") == "Cancel")
        confirm.locator("button", has_text="Delete tag").click()
        page.wait_for_function("document.querySelector('.tm-status').textContent.includes('Deleted')")
        check("Delete removes it from every card, cards kept", "Lore" not in tags_of(gamma["id"]) and tags_of(alpha["id"]) == ["Magic"])
        page.keyboard.press("Escape")
        check("closing returns focus to the filter button", page.evaluate("document.activeElement.id") == "doc-filter")
        other.close()

        # --- speed on the synthetic world (2,000 cards) ---
        page.goto(f"{BASE}/worlds/{big_world}")
        page.wait_for_selector(".doc-group")
        timing = page.evaluate("""async () => {
          const sb = worldbuilder.sidebar; const tag = (await import('/static/js/tags.js'));
          const t0 = performance.now(); const groups = tag.tagGroups(worldbuilder.store); const t1 = performance.now();
          sb.filterByTag(groups[1].tag); const t2 = performance.now();
          sb.filterByTag(groups[0].tag, { add: true }); const t3 = performance.now();
          // (Listed, not in the page: only the rows in view are in the page since the virtual list.)
          const shown = sb.drawnKeys.size;
          sb.clearFilters(); sb.render(); const t4 = performance.now();
          return { groups: t1 - t0, filter: t2 - t1, add: t3 - t2, clear: t4 - t3, shown, tags: groups.length };
        }""")
        check(f"2,000 cards: tag list {timing['groups']:.1f} ms, filter {timing['filter']:.0f} ms, add {timing['add']:.0f} ms, "
              f"clear {timing['clear']:.0f} ms ({timing['shown']} shown)", timing["groups"] < 30 and timing["filter"] < 200 and timing["add"] < 200, str(timing))
        menu_ms = page.evaluate("""() => { const t0 = performance.now(); worldbuilder.sidebar.openFilterMenu();
          return performance.now() - t0; }""")
        check(f"the filter menu with {timing['tags']} tags opens in {menu_ms:.0f} ms", menu_ms < 100)
        page.keyboard.press("Escape")

        check("no page or console errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
