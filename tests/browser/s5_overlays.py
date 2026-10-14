"""S5 in Edge: timeline overlays (ages, locations, assumed places, the date
cursor with its readout, the checks and their dismissals). A throwaway world on
the scratch server (port 8765), placeholder strings only.

Usage: s5_overlays.py <screenshot dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
shots = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
from probes import CONTRAST, FOCUS, UNNAMED, open_scenes_menu  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Sfive check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


cal = api.put(f"{W}/calendar", json={"eras": [{"name": "First Age", "short": "FA", "length": 1200}, {"name": "Second Age", "short": "SA"}],
                                     "months": [{"name": "Thaw", "days": 30}, {"name": "High", "days": 30}]}).json()
SA = cal["eras"][1]["id"]
d = lambda year, month=None, day=None: {"era": SA, "year": year, **({"month": month} if month else {}), **({"day": day} if day else {})}  # noqa: E731
person = api.post(f"{W}/card-types", json={"name": "Person", "fields": [{"label": "Born", "kind": "world_date"}, {"label": "Died", "kind": "world_date"}]}).json()
born, died = (f["key"] for f in person["fields"])
kira = api.post(f"{W}/cards", json={"type": person["id"], "title": "Kira", "fields": {born: d(322, 1, 1)}}).json()["id"]
doran = api.post(f"{W}/cards", json={"type": person["id"], "title": "Doran", "fields": {born: d(350), died: d(400)}}).json()["id"]
varn = api.post(f"{W}/cards", json={"type": "place", "title": "Varn"}).json()["id"]
ost = api.post(f"{W}/cards", json={"type": "place", "title": "Ost"}).json()["id"]
book = api.post(f"{W}/documents", json={"kind": "plan", "title": "Book one"}).json()
BOOK = f"{W}/documents/{book['id']}"
ch = api.post(f"{BOOK}/chapters", json={}).json()["chapter_id"]
gate = api.post(f"{BOOK}/scenes", json={"chapter_id": ch, "title": "Gate", "pov": kira, "place": varn, "start": d(345, 1, 1), "end": d(345, 1, 20)}).json()["scene_id"]
timeline = api.post(f"{W}/documents", json={"kind": "timeline", "title": "History", "data": {"scene_plans": [book["id"]]}}).json()
TL = f"{W}/documents/{timeline['id']}"
siege = api.post(f"{TL}/entries", json={"title": "Siege", "card_id": kira, "place_id": ost, "start": d(345, 1, 10)}).json()["entry_id"]
api.post(f"{TL}/entries", json={"title": "Market", "card_id": kira, "place_id": varn, "start": d(345, 2, 1)})
early = api.post(f"{TL}/entries", json={"title": "Early", "card_id": doran, "place_id": varn, "start": d(340)}).json()["entry_id"]
PANE = ".pane.is-active"

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1600, "height": 1000})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        announced = lambda: page.evaluate("document.getElementById('announcer').textContent")  # noqa: E731
        data = lambda: api.get(TL).json()["data"]  # noqa: E731
        readout = lambda: page.locator(f"{PANE} .tl-readout").inner_text()  # noqa: E731

        page.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline['id']}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .tla-item")
        check("an old-style timeline shows no overlays", page.locator(f"{PANE} .tla-ov-row, {PANE} .tla-cursor:not([hidden])").count() == 0
              and page.locator(f"{PANE} .tl-checks").is_hidden())

        # --- choosing cards ---
        open_scenes_menu(page)
        menu = page.locator("[role=menu]")
        disabled = menu.locator("[role=menuitemcheckbox]").evaluate_all("(els) => els.filter((e) => !['Book one'].includes(e.textContent.trim())).map((e) => e.disabled)")
        check("with no card followed, the overlay switches wait", all(disabled), str(disabled))
        menu.locator("[role=menuitem]", has_text="Choose cards").click()
        dialog = page.locator("dialog.dialog")
        box = dialog.get_by_role("combobox", name="Cards followed: add a card")
        for typed in ("ki", "dor"):
            box.click()
            box.type(typed)
            page.wait_for_selector("dialog.dialog .cp-list:not([hidden]) li")
            page.keyboard.press("Enter")
        selects = dialog.locator("select").evaluate_all("(els) => els.map((e) => [e.getAttribute('aria-label'), e.selectedOptions[0].textContent])")
        check("each card gets Birth and Death, guessed from the property names",
              selects == [["Kira: Birth", "Born"], ["Kira: Death", "Died"], ["Doran: Birth", "Born"], ["Doran: Death", "Died"]], str(selects))
        dialog.locator("button[type=submit]").click()
        page.wait_for_timeout(700)
        check("the cards are saved with the timeline",
              data()["overlay_cards"] == [{"card_id": kira, "birth": born, "death": died}, {"card_id": doran, "birth": born, "death": died}])

        def toggle(label):
            open_scenes_menu(page)
            page.locator("[role=menu] [role=menuitemcheckbox]", has_text=label).first.click()
            page.keyboard.press("Escape")
            page.wait_for_timeout(700)

        # --- ages ---
        toggle("Ages")
        # Only what's in view is drawn: Doran's life (from 350 SA) starts past the entries shown.
        check("Ages: a lifespan bar for the card in view, with age ticks", page.locator(f"{PANE} .tla-ov-row[data-card='{kira}']").count() == 1
              and page.locator(f"{PANE} .tla-life").count() == 1 and page.locator(f"{PANE} .tla-age-tick").count() > 0
              and data()["overlay_ages"] is True)
        check("a lifespan with no death runs on", "is-open" in page.locator(f"{PANE} .tla-life").first.get_attribute("class"))

        # --- locations, known and assumed ---
        toggle("Locations")
        bands = page.locator(f"{PANE} .tla-band").all_inner_texts()
        check("Locations: bands named after their places, from entries and scenes", sorted(set(bands)) == ["Ost", "Varn"], str(bands))
        toggle("Assume a card stays")
        assumed = page.locator(f"{PANE} .tla-band.is-assumed").all_inner_texts()
        check("assumed places: hatched bands labelled 'assumed'", assumed and all(t.startswith("assumed: ") for t in assumed), str(assumed))
        no_mix = page.evaluate("""() => worldbuilder.workspace.activePane.view.overlays.model().cards.every((card) => {
          const known = card.bands.filter((b) => !b.assumed);
          return card.bands.filter((b) => b.assumed).every((a) => known.every((k) => !(a.from < k.to && k.from < a.to))); })""")
        check("…never mixed with known places", no_mix)

        # --- the date cursor ---
        toggle("Date cursor")
        handle = page.locator(f"{PANE} .tla-cursor-handle")
        check("the date cursor is a slider on the axis", handle.is_visible() and handle.get_attribute("role") == "slider")
        page.evaluate("""async ([url, at]) => { const r = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({data: {overlay_cursor: at}})}); worldbuilder.store.setDocument(await r.json()); }""",
                      [TL, d(345, 1, 5)])
        page.wait_for_timeout(500)
        check("the readout says each card's age and place, with its source",
              readout() == "At 5 Thaw 345 SA: Kira, 23, in Varn (scene 1.1) · Doran, not yet born", readout())
        handle.focus()
        ring = page.evaluate(FOCUS)
        check("the cursor takes focus, with a ring", ring["ring"], str(ring))
        zoomed = page.evaluate("worldbuilder.workspace.activePane.view.axis.resolution()")
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(700)
        after = readout()
        check("arrow keys move it by the zoom's unit, and the readout follows (announced)",
              after != "At 5 Thaw 345 SA: Kira, 23, in Varn (scene 1.1) · Doran, not yet born" and after in announced() and handle.get_attribute("aria-valuetext"),
              f"{zoomed} {after} / {announced()}")
        page.wait_for_timeout(800)
        check("the cursor's date is saved", data()["overlay_cursor"] is not None and data()["overlay_cursor"] != d(345, 1, 5), str(data()["overlay_cursor"]))
        page.evaluate("""async ([url, at]) => { const r = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({data: {overlay_cursor: at}})}); worldbuilder.store.setDocument(await r.json()); }""",
                      [TL, d(345, 1, 10)])
        page.wait_for_timeout(500)
        check("on a day in two places, the readout says so",
              readout() == "At 10 Thaw 345 SA: Kira, 23, in Varn (scene 1.1) and in Ost (“Siege”) (two places) · Doran, not yet born", readout())
        page.evaluate("""async ([url, at]) => { const r = await fetch(url, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({data: {overlay_cursor: at}})}); worldbuilder.store.setDocument(await r.json()); }""",
                      [TL, d(401)])
        page.wait_for_timeout(500)
        check("assumed and after death", readout() == "At 401 SA: Kira, c. 79, in Varn (assumed) · Doran, died aged c. 50", readout())

        # --- checks ---
        toggle("Checks")
        panel = page.locator(f"{PANE} .tl-checks")
        rows = panel.locator(".tl-flag-row").all_inner_texts()
        joined = " | ".join(" ".join(r.split()) for r in rows)
        check("Checks: two places, definite, naming both items",
              "Kira: in two places, Varn (scene 1.1, 1 Thaw 345 SA – 20 Thaw 345 SA) and Ost (“Siege”, 10 Thaw 345 SA). Definite." in joined, joined)
        check("before birth, possible (a year against a year)", "Doran: present before birth, “Early” (340 SA). Possible." in joined, joined)
        check("flags are marked on the axis (definite filled, possible outlined)",
              page.locator(f"{PANE} .tla-flag.is-definite").count() >= 1 and page.locator(f"{PANE} .tla-flag.is-possible").count() >= 1)
        check("checks say nothing about what to do", not any(w in joined.lower() for w in ("should", "fix", "error", "wrong")), joined)
        panel.locator(".tl-flag-row", has_text="two places").locator("button.ref", has_text="scene 1.1").click()
        page.wait_for_function(f"document.querySelector('{PANE} .pl-inspector-title')?.textContent.toLowerCase() === 'scene 1.1'", timeout=8000)
        check("a flag's scene opens the plan at it", True)
        page.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline['id']}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .tl-checks .tl-flag-row")
        page.locator(f"{PANE} .tl-flag-row", has_text="two places").locator("button.ref", has_text="Siege").click()
        check("…and its entry opens the entry", page.locator("dialog.tl-dialog").count() == 1)
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        # Count what a dismissal redraws: the view, and the axis on its own.
        page.evaluate("""() => { const v = worldbuilder.workspace.activePane.view; window.__redraw = { view: 0, axis: 0 };
          if (!v.__counted) { const r = v.render.bind(v), d = v.axis.draw.bind(v.axis);
            v.render = () => { window.__redraw.view += 1; r(); }; v.axis.draw = () => { window.__redraw.axis += 1; d(); }; v.__counted = true; } }""")
        birth_key = f"before-birth|{doran}|entry:{early}"
        marker = f"{PANE} .tla-flag[data-flag='{birth_key}']"
        size = "worldbuilder.workspace.activePane.view.axis.sizeKey()"
        markers_before, size_before = page.locator(marker).count(), page.evaluate(size)
        page.locator(f"{PANE} .tl-flag-row", has_text="before birth").get_by_role("button", name="Not a conflict").click()
        page.wait_for_timeout(800)
        redraw = page.evaluate("window.__redraw")
        # The axis draws again only if the panel's new height changed the axis's
        # size (its line sits at 42% of the height), and then once.
        resized = page.evaluate(size) != size_before
        check("Not a conflict: no view redraw, the axis only if the panel resized it (once), and its marker off by key",
              markers_before == 1 and page.locator(marker).count() == 0 and redraw == {"view": 0, "axis": 1 if resized else 0},
              f"{markers_before} {redraw} resized {resized}")
        dismissed = data()["overlay_dismissed"]
        check("Not a conflict: dismissed under a stable key, and listed apart",
              dismissed == [f"before-birth|{doran}|entry:{early}"] and "Dismissed (1)" in page.locator(f"{PANE} .tl-dismissed summary").inner_text()
              and "Marked as not a conflict." in announced(), str(dismissed))
        page.locator(f"{PANE} .tl-dismissed summary").click()
        page.wait_for_timeout(300)
        page.evaluate("window.__redraw = { view: 0, axis: 0 }")
        page.locator(f"{PANE} .tl-dismissed").get_by_role("button", name="Restore").click()
        page.wait_for_timeout(800)
        check("Restore brings it back", data()["overlay_dismissed"] == [] and page.locator(f"{PANE} .tl-flag-row", has_text="before birth").count() == 1)
        redraw = page.evaluate("window.__redraw")
        check("…its marker too, by drawing the axis once (not the view)",
              page.locator(marker).count() == 1 and redraw == {"view": 0, "axis": 1}, str(redraw))
        # Dismissals go when what they name goes: an entry (server), a scene (here).
        page.locator(f"{PANE} .tl-flag-row", has_text="two places").get_by_role("button", name="Not a conflict").click()
        page.wait_for_timeout(800)
        page.locator(f"{PANE} .tl-flag-row", has_text="before birth").get_by_role("button", name="Not a conflict").click()
        page.wait_for_timeout(800)
        api.delete(f"{TL}/entries/{early}")
        check("deleting an entry drops its dismissals", data()["overlay_dismissed"] == [f"two-places|{kira}|entry:{siege}|scene:{book['id']}:{gate}"],
              str(data()["overlay_dismissed"]))
        page.evaluate("""async ([url, scene]) => { const r = await fetch(url + '/scenes/' + scene, {method: 'DELETE'});
          worldbuilder.store.setDocument((await r.json()).document); }""", [BOOK, gate])
        page.wait_for_timeout(1500)
        check("a scene deleted in the planner: its dismissal goes too", data()["overlay_dismissed"] == [], str(data()["overlay_dismissed"]))

        # --- the List: a date to read at ---
        page.locator(f"{PANE} .rel-mode", has_text="List").click()
        page.wait_for_selector(f"{PANE} .tl-readout-row:not([hidden])")
        row = page.locator(f"{PANE} .tl-readout-row")
        row.get_by_label("Read the cards at: year").fill("360")
        row.get_by_label("Read the cards at: month").select_option(label="Thaw")
        page.wait_for_timeout(800)
        check("the List reads the cards at a date typed in", readout().startswith("At Thaw 360 SA: Kira, c. 38") and "Doran, c. 10" in readout(), readout())
        unnamed = page.evaluate(UNNAMED, PANE)
        low = page.evaluate(CONTRAST, PANE)
        check("List with overlays: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        page.locator(f"{PANE} .rel-mode", has_text="Axis").click()
        page.wait_for_selector(f"{PANE} .tla-ov-row")
        unnamed = page.evaluate(UNNAMED, PANE)
        low = page.evaluate(CONTRAST, PANE)
        check("Axis with overlays: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        page.screenshot(path=str(shots / "s5_overlays_small.png"))

        # --- a card no longer exists ---
        api.delete(f"{W}/cards/{doran}")
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.wait_for_timeout(1000)
        check("a deleted card is no longer followed", [o["card_id"] for o in data()["overlay_cards"]] == [kira]
              and page.locator(f"{PANE} .tla-ov-row").count() == 1)

        page.set_viewport_size({"width": 1000, "height": 1000})
        page.wait_for_timeout(600)
        toolbar = page.locator(f"{PANE} .rel-toolbar")
        hidden = page.locator(f"{PANE} .rel-toolbar button", has_text="Overlays").is_hidden()
        rows_with = toolbar.evaluate("(t) => t.offsetHeight")
        rows_without = toolbar.evaluate("(t) => { const b = [...t.querySelectorAll('button')].find((x) => x.textContent.includes('Overlays')); const was = b.hidden; b.hidden = true; const h = t.offsetHeight; b.hidden = was; return h; }")
        check("in a narrow pane the Overlays button never adds a toolbar row", rows_with == rows_without, f"{rows_with} vs {rows_without}, hidden {hidden}")
        open_scenes_menu(page)
        check("…and the menu is still there (the pane's ⋯ menu when the button has no room)",
              page.locator("[role=menu][aria-label='Scenes and overlays'] [role=menuitemcheckbox]").count() >= 5)
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 1600, "height": 1000})
        page.wait_for_timeout(400)
        check("no stray 'null' text anywhere in the pane", "null" not in page.locator(PANE).inner_text().split())
        check("no page or console errors", not errors, "\n".join(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
    print(f"{sum(results)} of {len(results)} passed")
