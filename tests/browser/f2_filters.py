"""F2 in Edge: saved filters, and the sidebar/server parity check. Throwaway worlds
on the scratch server (port 8765), placeholder strings only; parity and speed
also use the synthetic world from tests/synthetic_world.py.

Usage: f2_filters.py <scratch dir for screenshots> <synthetic world id>"""
import random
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
world = api.post("/api/worlds", json={"name": "Ftwo check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, type_="character", **extra):
    return api.post(f"{W}/cards", json={"type": type_, "title": title, **extra}).json()


alpha = card("Alpha", tags=["Sea"], body=[fixture_world.text_row("Notes", "Once upon a quartz evening the tide turned.")])
beta = card("Beta Quartz", tags=["Sea", "Lore"])
gamma = card("Gamma", "place", tags=["Lore"])
delta = card("Delta")
api.patch(f"{W}/cards/{delta['id']}", json={"fields": {"status": "Dead"}, "visible": False})
api.patch(f"{W}/cards/{alpha['id']}", json={"fields": {"status": "Alive"}})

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
        pane = ".pane.is-active"
        rows = lambda: page.evaluate(  # noqa: E731
            f"[...document.querySelectorAll('{pane} .fl-row .fl-row-title')].map((t) => t.textContent)")

        def settle(n=None):
            page.wait_for_timeout(700)
            if n is not None:
                page.wait_for_function(f"document.querySelector('{pane} .fl-count')?.textContent.startsWith('{n} ')", timeout=5000)

        def saved():
            docs = [d for d in api.get(f"{W}/documents").json() if d["kind"] == "filter"]
            return api.get(f"{W}/documents/{docs[0]['id']}").json()["data"] if docs else None

        # --- creating one ---
        quick = page.locator("#quick-create button[aria-label='New saved filter']")
        check("the quick-create row has New saved filter", quick.count() == 1)
        quick.click()
        dialog = page.locator("dialog.dialog")
        dialog.locator("input").fill("Sea cards")
        dialog.locator("button[type=submit]").click()
        page.wait_for_selector(f"{pane} .fl-editor")
        check("it opens in a tab with the text field focused", page.evaluate("document.activeElement.classList.contains('fl-query')"))
        check("the sidebar lists it under Saved filters",
              page.locator(".doc-group[aria-label='Saved filters'] .doc-item", has_text="Sea cards").count() == 1)
        settle(4)
        check("an empty filter shows every card", sorted(rows()) == ["Alpha", "Beta Quartz", "Delta", "Gamma"], str(rows()))

        # --- editing in place, live results ---
        page.keyboard.type("QUÁRTZ")
        settle(2)
        check("typing filters live (case and accents ignored)", rows() == ["Alpha", "Beta Quartz"], str(rows()))
        check("...and the count is announced", "2 cards match" in announced(), announced())
        marks = page.evaluate(f"[...document.querySelectorAll('{pane} mark.fl-hit')].map((m) => m.textContent)")
        check("matches are emphasised in the title and in a snippet, from the server's ranges", sorted(marks) == ["Quartz", "quartz"], str(marks))
        snippet = page.locator(f"{pane} .fl-snippet").first.inner_text()
        check("the snippet says where it matched", snippet.startswith("Notes: ") and "quartz evening" in snippet, snippet)
        check("no markup came from the server (marks are built elements)", page.evaluate(
            f"[...document.querySelectorAll('{pane} .fl-snippet')].every((s) => [...s.querySelectorAll('*')].every((e) => ['SPAN', 'MARK'].includes(e.tagName)))"))
        page.wait_for_timeout(500)
        check("the edit saved itself", saved()["query"] == "QUÁRTZ", str(saved()))
        page.locator(f"{pane} .fl-query").fill("")

        page.locator(f"{pane} .fl-type", has_text="Character").click()
        settle(3)
        check("a type toggle narrows (pressed state shown)", sorted(rows()) == ["Alpha", "Beta Quartz", "Delta"]
              and page.locator(f"{pane} .fl-type", has_text="Character").get_attribute("aria-pressed") == "true")
        check("focus stays on the toggle after the editor rebuilds", "Character" in page.evaluate("document.activeElement.textContent"))
        check("one type chosen: property conditions appear", page.locator(f"{pane} .fl-cond-head").text_content() == "Properties of Character")
        page.locator(f"{pane} .fl-conditions button", has_text="Add condition").click()
        page.locator(f"{pane} [data-fk='cond:0:field']").select_option(label="Status")
        page.locator(f"{pane} [data-fk='cond:0:op']").select_option(label="is")
        page.locator(f"{pane} [data-fk='cond:0:value']").select_option("Alive")
        settle(1)
        check("a property condition filters", rows() == ["Alpha"], str(rows()))
        page.locator(f"{pane} [data-fk='cond:0:op']").select_option(label="is empty")
        settle(1)
        check("is empty needs no value", rows() == ["Beta Quartz"] and page.locator(f"{pane} [data-fk='cond:0:value']").count() == 0, str(rows()))
        page.locator(f"{pane} button[aria-label='Remove condition 1']").click()
        settle(3)

        page.locator(f"{pane} .fl-tags .chip-add").click()
        page.keyboard.type("sea")
        page.keyboard.press("Enter")
        page.keyboard.press("Escape")
        settle(2)
        check("tags use the tag editor (and adopt the world's spelling)", sorted(rows()) == ["Alpha", "Beta Quartz"]
              and saved()["tags"] == ["Sea"], str(saved()))
        page.locator(f"{pane} [data-fk='visibility']").select_option("hidden")
        settle(0)
        check("visibility narrows", rows() == [], str(rows()))
        check("an empty result says so", "No cards match" in page.locator(f"{pane} .fl-empty").inner_text())
        page.locator(f"{pane} [data-fk='visibility']").select_option("all")
        settle(2)
        page.locator(f"{pane} [data-fk='sort']").select_option("created")
        settle(2)
        expected = [r["title"] for r in api.post(f"{W}/filter", json={"spec": {"types": ["character"], "tags": ["Sea"], "sort": "created"}}).json()["rows"]]
        check("sort by recently created (the server's order)", rows() == expected and sorted(rows()) == ["Alpha", "Beta Quartz"], str(rows()))
        page.wait_for_timeout(700)
        check("the sort is saved with the filter", saved()["sort"] == "created")

        # --- unknown ids are flagged, kept, removable ---
        doc_id = page.evaluate(f"document.querySelector('{pane}').closest('.pane') && worldbuilder.workspace.activePane.tabKey").split(":", 1)[1]
        api.patch(f"{W}/documents/{doc_id}", json={"data": {"types": ["character", "gone-type"], "tags": ["Sea", "Nowhere"]}})
        other = context.new_page()
        other.goto(f"{BASE}/worlds/{world}")
        other.wait_for_selector(".doc-group")
        other.evaluate(f"worldbuilder.workspace.open('filter', '{doc_id}')")
        other.wait_for_selector(".pane.is-active .fl-missing")
        problems = other.locator(".pane.is-active .fl-problems").inner_text()
        check("unknown type and tag are flagged in the pane (not dropped)",
              "gone-type" in problems and "#Nowhere" in problems
              and "Deleted type" in other.locator(".pane.is-active .fl-missing").inner_text(), problems)
        other.locator(".pane.is-active .fl-missing .chip-remove").click()
        other.wait_for_timeout(900)
        check("removing the flag removes the id", api.get(f"{W}/documents/{doc_id}").json()["data"]["types"] == ["character"])
        page.wait_for_function(f"!document.querySelector('{pane} .fl-missing')", timeout=5000)
        check("another window's pane follows the change", True)
        check("names and contrast in the pane (with flags)", not other.evaluate(UNNAMED, ".pane.is-active")
              and not other.evaluate(CONTRAST, ".pane.is-active"), str(other.evaluate(CONTRAST, ".pane.is-active")))
        other.screenshot(path=str(shots / "f2-pane.png"))
        other.close()

        # --- results: open, beside, keyboard, live refresh, drag onto a canvas ---
        page.reload()
        page.wait_for_selector(f"{pane} .fl-row")
        check("the filter tab comes back after a reload", page.locator(f"{pane} .fl-editor").count() == 1)
        first = page.locator(f"{pane} .fl-row").first
        second_id = page.locator(f"{pane} .fl-row").nth(1).get_attribute("data-id")
        second_title = page.locator(f"{pane} .fl-row .fl-row-title").nth(1).text_content()
        tabbable = page.evaluate(f"[...document.querySelectorAll('{pane} .fl-row')].filter((r) => r.tabIndex === 0).length")
        check("the result rows are one Tab stop", tabbable == 1)
        first.focus()
        page.keyboard.press("ArrowDown")
        ring = page.evaluate(FOCUS)
        check("ArrowDown moves to the next row, with a focus ring", ring["ring"] and ring["label"].startswith(second_title), str(ring))
        panes = page.evaluate("worldbuilder.workspace.panes.length")
        page.keyboard.press("Control+Enter")
        page.wait_for_function(f"worldbuilder.workspace.panes.length === {panes + 1}")
        check("Ctrl+Enter opens the card beside", page.evaluate("worldbuilder.workspace.activePane.tabKey") == f"card:{second_id}")
        # Live: give Gamma the tag Sea from the card pane; the filter (Character only) shouldn't change;
        # give Delta the tag instead and it should appear.
        page.evaluate(f"worldbuilder.workspace.open('card', '{delta['id']}')")
        page.wait_for_selector(".pane.is-active .chip-row.tags")
        page.locator(".pane.is-active .chip-row.tags .chip-add").click()
        page.keyboard.type("Sea")
        page.keyboard.press("Enter")
        page.keyboard.press("Escape")
        page.wait_for_function(
            "[...document.querySelectorAll('.fl-row .fl-row-title')].some((t) => t.textContent === 'Delta')", timeout=6000)
        check("results refresh when a card changes elsewhere", True)

        canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board"}).json()
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.evaluate(f"worldbuilder.workspace.open('canvas', '{canvas['id']}')")
        page.wait_for_selector(".pane.is-active .cv-surface, .pane.is-active .rel-canvas")
        target = page.locator(".cv-surface").first
        page.locator(".fl-row", has_text="Beta Quartz").drag_to(target)
        page.wait_for_timeout(800)
        items = api.get(f"{W}/documents/{canvas['id']}").json()["data"]["items"]
        check("a result row drags onto a canvas", [i["card_id"] for i in items] == [beta["id"]], str(items))

        # --- Save as filter from the sidebar ---
        page.fill("#doc-search", "a")
        page.evaluate("worldbuilder.sidebar.filterByTag('Lore')")
        page.locator("#doc-filter").click()
        page.locator(".menu .menu-item", has_text="Save as filter").click()
        dialog = page.locator("dialog.dialog")
        check("Save as filter suggests a name from the tags", dialog.locator("input").input_value() == "#Lore")
        dialog.locator("button[type=submit]").click()
        page.wait_for_function("worldbuilder.workspace.activePane.tabKey.startsWith('filter:') && worldbuilder.store.getDoc('filter', worldbuilder.workspace.activePane.tabKey.slice(7))?.title === '#Lore'")
        page.wait_for_selector(".pane.is-active .fl-editor")
        new_id = page.evaluate("worldbuilder.workspace.activePane.tabKey").split(":", 1)[1]
        data = api.get(f"{W}/documents/{new_id}").json()["data"]
        check("it copies the sidebar's filter and search text", data["tags"] == ["Lore"] and data["query"] == "a", str(data))
        settle(2)
        check("...and shows the same cards", sorted(rows()) == ["Beta Quartz", "Gamma"], str(rows()))
        page.fill("#doc-search", "")
        page.evaluate("worldbuilder.sidebar.clearFilters(); worldbuilder.sidebar.render()")

        # --- keyboard and names across the whole pane ---
        page.locator(".pane.is-active .fl-query").focus()
        stops = []
        for _ in range(14):
            page.keyboard.press("Tab")
            stops.append(page.evaluate(FOCUS))
        check("keyboard: every Tab stop in the editor shows a ring", all(s["ring"] for s in stops),
              str([s["label"] for s in stops if not s["ring"]]))
        check("names and contrast in the pane", not page.evaluate(UNNAMED, ".pane.is-active")
              and not page.evaluate(CONTRAST, ".pane.is-active"), str(page.evaluate(CONTRAST, ".pane.is-active")))
        page.screenshot(path=str(shots / "f2-saveas.png"))

        # --- parity: the sidebar and the server agree on types, tags, visibility, text ---
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        cases = [("quartz", []), ("QUÁRTZ", ["character"]), ("al", []), ("sea", []), ("lore", ["place"])]
        mismatches = []
        for query, types in cases:
            side = page.evaluate("""([query, types]) => { const sb = worldbuilder.sidebar; sb.clearFilters(); sb.query = query; sb.types = types;
              const ids = [...worldbuilder.store.documents.values()].filter((d) => d.kind === 'card' && sb.matches(d)).map((d) => d.id).sort();
              sb.query = ''; sb.types = []; return ids; }""", [query, types])
            server = sorted(r["id"] for r in api.post(f"{W}/filter", json={"spec": {"query": query, "types": types}}).json()["rows"])
            # The server also reads sections and fields; on titles, aliases and tags they must agree.
            name_hits = sorted(r["id"] for r in api.post(f"{W}/filter", json={"spec": {"query": query, "types": types}}).json()["rows"]
                               if r["title_ranges"] or (r["snippet"] and r["snippet"]["where"] in ("Alias", "Tag")))
            if side != name_hits:
                mismatches.append((query, types, side, name_hits, server))
        check("parity on text (titles, aliases, tags) in a small world", not mismatches, str(mismatches))

        page.goto(f"{BASE}/worlds/{big_world}")
        page.wait_for_selector(".doc-group")
        big = f"/api/worlds/{big_world}"
        tags = [g["tag"] for g in api.get(f"{big}/tags").json()["tags"]]
        type_ids = [t["id"] for t in api.get(f"{big}/card-types").json()]
        rng = random.Random(5)
        mismatches = []
        for _ in range(40):
            spec = {"types": rng.sample(type_ids, rng.randint(0, 2)), "tags": rng.sample(tags, rng.randint(0, 3)),
                    "tag_mode": rng.choice(["any", "all"]), "visibility": rng.choice(["all", "visible", "hidden"])}
            if rng.random() < 0.3:
                spec["tags"] = [t.upper() for t in spec["tags"]]  # case doesn't matter on either side
            side = page.evaluate("""(s) => { const sb = worldbuilder.sidebar; sb.clearFilters(); sb.query = ''; sb.types = s.types; sb.tags = s.tags; sb.tagMode = s.tag_mode; sb.visibility = s.visibility;
              const ids = [...worldbuilder.store.documents.values()].filter((d) => d.kind === 'card' && sb.matches(d)).map((d) => d.id).sort();
              sb.clearFilters(); return ids; }""", spec)
            server = sorted(r["id"] for r in api.post(f"{big}/filter", json={"spec": spec}).json()["rows"])
            if side != server:
                mismatches.append((spec, len(side), len(server)))
        check("parity on types, tags (any/all, any case) and visibility: 40 random filters on 2,000 cards", not mismatches, str(mismatches[:3]))

        # --- speed on the synthetic world ---
        times = []
        for q in ("vero", "ka", "tor ka", "zzz", ""):
            start = time.perf_counter()
            api.post(f"{big}/filter", json={"spec": {"query": q, "types": [type_ids[0]]}})
            times.append((time.perf_counter() - start) * 1000)
        check(f"2,000 cards: a filter request takes {min(times):.0f}–{max(times):.0f} ms (warm, including HTTP)", max(times) < 150, str(times))
        doc = api.post(f"{big}/documents", json={"kind": "filter", "title": "Speed", "data": {}}).json()
        page.evaluate("worldbuilder.store.refreshDocuments()")
        start = time.perf_counter()
        page.evaluate(f"worldbuilder.workspace.open('filter', '{doc['id']}')")
        page.wait_for_function("document.querySelectorAll('.pane.is-active .fl-row').length > 0", timeout=10000)
        opened = (time.perf_counter() - start) * 1000
        shown = page.evaluate("document.querySelectorAll('.pane.is-active .fl-row').length")
        # Every card in the synthetic world (2,000, plus the 12 people S5 added to it).
        total = sum(1 for d in api.get(f"{big}/documents").json() if d["kind"] == "card")
        check(f"opening a filter that matches all {total:,} cards shows {shown} rows in {opened:.0f} ms (then Show all)",
              opened < 2000 and shown == 200 and f"Show all {total}" in page.locator(".pane.is-active .fl-more").inner_text())
        latency = page.evaluate("""() => new Promise((done) => {
          const count = document.querySelector('.pane.is-active .fl-count');
          const input = document.querySelector('.pane.is-active .fl-query');
          let t0;
          new MutationObserver((_, obs) => { obs.disconnect(); requestAnimationFrame(() => done(performance.now() - t0)); })
            .observe(count, { childList: true, characterData: true, subtree: true });
          t0 = performance.now(); input.value = 'ka'; input.dispatchEvent(new Event('input', { bubbles: true }));
        })""")
        check(f"typing to results on screen: {latency:.0f} ms, of which 250 ms is the deliberate pause", latency < 600, str(latency))
        api.delete(f"{big}/documents/{doc['id']}")

        check("no page or console errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
