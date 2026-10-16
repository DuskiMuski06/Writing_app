"""S3 in Edge: where a card appears. The card's "Appears in", the plan's Matrix,
and the saved-filter choice. A throwaway world on the scratch server (port 8765),
placeholder strings only.

Usage: s3_appears.py <screenshot dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
shots = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
from probes import CONTRAST, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Sthree check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, type_="character", **extra):
    return api.post(f"{W}/cards", json={"type": type_, "title": title, **extra}).json()["id"]


def year(n):
    return {"era": "year", "year": n}


ada, ilan = card("Ada", tags=["Hero"]), card("Ilan", tags=["Hero"])
varn, kalud = card("Varn", "place"), card("Kalud", "place")
book = api.post(f"{W}/documents", json={"kind": "plan", "title": "Book one"}).json()
URL = f"{W}/documents/{book['id']}"
ch = [api.post(f"{URL}/chapters", json={"title": t}).json()["chapter_id"] for t in ("Arrival", "", "Road")]
gate = api.post(f"{URL}/scenes", json={"chapter_id": ch[0], "title": "Gate", "pov": ada, "cards": [ada, ilan], "start": year(40)}).json()["scene_id"]
api.post(f"{URL}/scenes", json={"chapter_id": ch[1], "title": "Inn", "place": varn, "cards": [ada]})
ford = api.post(f"{URL}/scenes", json={"chapter_id": ch[2], "title": "Ford", "cards": [ada, ilan], "place": varn, "start": year(5)}).json()["scene_id"]
other = api.post(f"{W}/documents", json={"kind": "plan", "title": "A prequel"}).json()
OTHER = f"{W}/documents/{other['id']}"
api.post(f"{OTHER}/scenes", json={"chapter_id": api.post(f"{OTHER}/chapters", json={}).json()["chapter_id"], "title": "Before", "cards": [ada]})
PANE = ".pane.is-active"

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1600, "height": 950})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        announced = lambda: page.evaluate("document.getElementById('announcer').textContent")  # noqa: E731

        # --- the card's "Appears in" ---
        page.evaluate(f"worldbuilder.workspace.open('card', '{ada}', {{focus: true}})")
        section = page.locator(f"{PANE} .appears")
        section.wait_for(state="visible", timeout=10000)
        text = section.inner_text()
        check("Appears in names the plans, sorted, with counts",
              "appears in (2 plans)" in text.lower() and text.index("A prequel") < text.index("Book one")
              and "3 scenes in 3 of 3 chapters" in text and "1 scene in 1 of 1 chapter" in text, text[:300])
        check("first and last, in telling order and in story time",
              "First 1.1 Gate" in " ".join(text.split()) and "Last 3.1 Ford" in " ".join(text.split())
              and "In story time: first 3.1 Ford (Year 5)" in " ".join(text.split()) and "last 1.1 Gate (Year 40) · 1 undated" in " ".join(text.split()),
              " ".join(text.split())[:400])
        book_strip = section.locator(".ap-plan", has_text="Book one").locator(".ap-cell")
        labels = [book_strip.nth(i).get_attribute("aria-label") for i in range(book_strip.count())]
        check("the strip: a cell per chapter, its roles in words",
              labels == ["Chapter 1: Arrival: POV and present, 1 scene", "Chapter 2: present, 1 scene", "Chapter 3: Road: present, 1 scene"], str(labels))
        classes = [book_strip.nth(i).get_attribute("class") for i in range(3)]
        check("…drawn by shape: POV filled, present outlined", "is-pov" in classes[0] and "is-present" in classes[1], str(classes))
        page.evaluate(f"worldbuilder.workspace.open('card', '{ilan}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .appears:not([hidden]) .ap-cell")
        ilan_labels = page.locator(f"{PANE} .ap-cell").evaluate_all("(els) => els.map((e) => e.getAttribute('aria-label'))")
        check("a chapter without the card reads 'absent'", ilan_labels[1] == "Chapter 2: absent"
              and "is-absent" in page.locator(f"{PANE} .ap-cell").nth(1).get_attribute("class"), str(ilan_labels))
        page.locator(f"{PANE} .ap-cell").first.focus()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        check("the strip is one Tab stop; arrows move", page.evaluate("document.activeElement.getAttribute('aria-label')").startswith("Chapter 3")
              and page.locator(f"{PANE} .ap-cell[tabindex='0']").count() == 1)
        unnamed = page.evaluate(UNNAMED, PANE)
        low = page.evaluate(CONTRAST, PANE)
        check("Appears in: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        page.keyboard.press("Enter")
        page.wait_for_function(f"document.querySelector('{PANE} .pl-inspector-title')?.textContent.toLowerCase() === 'scene 3.1'", timeout=8000)
        check("Enter on a cell opens the plan at the card's scene in that chapter, in the same pane",
              page.evaluate("worldbuilder.workspace.activePane.tabKey") == f"plan:{book['id']}" and page.locator(".pane").count() == 1)

        page.evaluate(f"worldbuilder.workspace.open('card', '{ada}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .appears:not([hidden])")
        scene_link = page.locator(f"{PANE} .ap-groups .ap-scene", has_text="2.1 Inn")
        check("scenes grouped by chapter, with roles", scene_link.count() == 1
              and "Chapter 2" in page.locator(f"{PANE} .ap-plan", has_text="Book one").locator(".ap-groups").inner_text())
        scene_link.click(modifiers=["Control"])
        page.wait_for_function("document.querySelectorAll('.pane').length === 2", timeout=8000)
        page.wait_for_function(f"document.querySelector('{PANE} .pl-inspector-title')?.textContent.toLowerCase() === 'scene 2.1'", timeout=8000)
        check("Ctrl+click on a scene opens the plan beside, at that scene", True)

        # A card in nothing has no section; it appears once a scene names it (live).
        page.evaluate(f"worldbuilder.workspace.open('card', '{kalud}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .card-title")
        page.wait_for_timeout(900)
        check("a card in no plan has no Appears in", page.locator(f"{PANE} .appears").is_hidden())
        page.evaluate("""async ([url, scene, kalud]) => {
          const r = await fetch(url + '/scenes/' + scene, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({cards: [kalud]})});
          worldbuilder.store.setDocument((await r.json()).document);
        }""", [URL, gate, kalud])
        page.wait_for_selector(f"{PANE} .appears:not([hidden])", timeout=5000)
        check("…and shows once a scene names it", "1 scene in 1 of 3 chapters" in page.locator(f"{PANE} .appears").inner_text())
        api.patch(f"{URL}/scenes/{gate}", json={"cards": [ada, ilan]})

        # --- the Matrix ---
        page.evaluate(f"worldbuilder.workspace.open('plan', '{book['id']}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .pl-card")
        page.locator(f"{PANE} .rel-mode", has_text="Matrix").click()
        page.wait_for_selector(f"{PANE} .mx-cell")
        names = lambda: page.locator(f"{PANE} .mx-name").all_inner_texts()  # noqa: E731
        check("Matrix rows are the cards that appear, by first appearance", names() == ["Ada", "Ilan", "Varn"], str(names()))
        check("no stray 'null' text in the Matrix's controls",
              page.evaluate(f"[...document.querySelectorAll('{PANE} .mx-controls select')].every((s) => !s.textContent.includes('null'))"))
        grid = page.locator(f"{PANE} [role=grid]")
        check("the grid says its size", grid.get_attribute("aria-rowcount") == "4" and grid.get_attribute("aria-colcount") == "4")
        check("the view is saved with the plan", api.get(URL).json()["data"]["view"] == "matrix")
        cell = page.locator(f"{PANE} .mx-row[aria-rowindex='3'] .mx-cell[aria-colindex='3']")
        check("a cell says its chapter and roles", cell.get_attribute("aria-label") == "Chapter 2: absent", cell.get_attribute("aria-label"))
        page.locator(f"{PANE} .mx-rowhead").first.focus()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowDown")
        label = page.evaluate("document.activeElement.getAttribute('aria-label')")
        check("one Tab stop; arrows move between cells", label == "Chapter 1: Arrival: present, 1 scene; planned only (nothing written yet)"  # M5: written beside planned
              and page.locator(f"{PANE} [role=grid] [tabindex='0']").count() == 1, label)
        ring = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        check("…with a focus ring", ring != "none")
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        detail = page.locator(f"{PANE} .mx-detail")
        check("Enter lists the cell's scenes, announced", "Ilan in Chapter 1: Arrival" in detail.inner_text() and "1.1 Gate" in detail.inner_text()
              and "Ilan in Chapter 1: Arrival: 1 scene." in announced(), detail.inner_text())
        detail.locator("button.ref").first.click()
        page.wait_for_timeout(400)
        check("a listed scene is selected in the details panel", page.locator(f"{PANE} .pl-inspector-title").inner_text().lower() == "scene 1.1")
        page.locator(f"{PANE} .mx-row[aria-rowindex='3'] .mx-cell[aria-colindex='3']").click()
        check("an empty cell says the card isn't there, and that it's a gap", "between its first and last chapters" in detail.inner_text())
        page.locator(f"{PANE} button", has_text="Highlight gaps").click()
        page.wait_for_timeout(500)
        gap = page.locator(f"{PANE} .mx-row[aria-rowindex='3'] .mx-cell[aria-colindex='3']")
        check("Highlight gaps marks it (a bar across) and says so", "is-gap" in gap.get_attribute("class") and gap.get_attribute("aria-label") == "Chapter 2: absent, a gap"
              and api.get(URL).json()["data"]["matrix_gaps"] is True)

        controls = page.locator(f"{PANE} .mx-controls")
        controls.get_by_label("Card type").select_option(label="Place")
        page.wait_for_timeout(500)
        check("the type filter narrows the rows, and the count says so", names() == ["Varn"] and "1 of 3 cards planned or written" in controls.inner_text(), str(names()))
        controls.get_by_label("Card type").select_option("")
        controls.get_by_label("Tag").select_option(label="#Hero")
        page.wait_for_timeout(500)
        check("the tag filter", names() == ["Ada", "Ilan"], str(names()))
        controls.get_by_label("Tag").select_option("")
        controls.get_by_label("Sort cards by").select_option("count")
        page.wait_for_timeout(500)
        check("sort by count", names() == ["Ada", "Ilan", "Varn"] and api.get(URL).json()["data"]["matrix_sort"] == "count", str(names()))
        controls.get_by_label("Sort cards by").select_option("title")
        page.wait_for_timeout(500)
        check("sort by title", names() == ["Ada", "Ilan", "Varn"])
        places = api.post(f"{W}/documents", json={"kind": "filter", "title": "Places", "data": {"types": ["place"]}}).json()
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.wait_for_timeout(500)
        controls.get_by_label("Saved filter").select_option(label="Places")
        page.wait_for_function(f"[...document.querySelectorAll('{PANE} .mx-name')].map((e) => e.textContent).join() === 'Varn'", timeout=5000)
        check("a saved filter narrows the rows", names() == ["Varn"])
        api.delete(f"{W}/documents/{places['id']}")
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.wait_for_timeout(800)
        check("a deleted saved filter is ignored and said so", "Ignored: the saved filter chosen no longer exists" in controls.inner_text()
              and len(names()) == 3, controls.inner_text())
        controls.get_by_label("Saved filter").select_option("")
        page.locator(f"{PANE} .mx-rowhead").first.focus()
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.workspace.activePane.tabKey === 'card:{ada}'", timeout=8000)
        check("Enter on a card's name opens the card (here brought forward: it was open beside)", page.locator(".pane").count() == 2)
        page.evaluate(f"worldbuilder.workspace.open('plan', '{book['id']}', {{focus: true}})")
        unnamed = page.evaluate(UNNAMED, PANE)
        low = page.evaluate(CONTRAST, PANE)
        check("Matrix: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        page.screenshot(path=str(shots / "s3_matrix.png"))

        # --- the saved filter's Story plans choice ---
        page.locator("#quick-create button[aria-label='New saved filter']").click()
        page.locator("dialog.dialog input").fill("Unused")
        page.locator("dialog.dialog button[type=submit]").click()
        page.wait_for_selector(f"{PANE} .fl-editor")
        page.locator(f"{PANE} select[data-fk='plans']").select_option(label="Appears in no scene")
        page.wait_for_function(f"document.querySelector('{PANE} .fl-count')?.textContent.startsWith('1 ')", timeout=8000)
        check("Story plans: Appears in no scene", page.locator(f"{PANE} .fl-row .fl-row-title").all_inner_texts() == ["Kalud"])
        page.locator(f"{PANE} select[data-fk='plans']").select_option(label="Appears in A prequel")
        page.wait_for_function(f"document.querySelector('{PANE} .fl-count')?.textContent.startsWith('1 ')", timeout=8000)
        page.wait_for_timeout(700)
        check("Story plans: Appears in a plan", page.locator(f"{PANE} .fl-row .fl-row-title").all_inner_texts() == ["Ada"])
        saved = [d for d in api.get(f"{W}/documents").json() if d["kind"] == "filter"][0]
        data = api.get(f"{W}/documents/{saved['id']}").json()["data"]
        check("…saved with the filter", (data["plans"], data["plan_id"]) == ("in", other["id"]), str(data))

        check("no page or console errors", not errors, "\n".join(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
    print(f"{sum(results)} of {len(results)} passed")
