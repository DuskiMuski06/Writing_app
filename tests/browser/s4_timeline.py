"""S4 in Edge: timeline entries' place, and story plans' scenes on a timeline. A
throwaway world on the scratch server (port 8765), placeholder strings only.

Usage: s4_timeline.py <screenshot dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
shots = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
from probes import CONTRAST, UNNAMED, open_scenes_menu  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Sfour check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


calendar = api.put(f"{W}/calendar", json={"eras": [{"name": "First Age", "short": "FA", "length": 1200}, {"name": "Second Age", "short": "SA"}]}).json()
FA, SA = (era["id"] for era in calendar["eras"])
card = lambda title, type_="character": api.post(f"{W}/cards", json={"type": type_, "title": title}).json()["id"]  # noqa: E731
ada, ilan, varn, kalud = card("Ada"), card("Ilan"), card("Varn", "place"), card("Kalud", "place")
book = api.post(f"{W}/documents", json={"kind": "plan", "title": "Book one"}).json()
BOOK = f"{W}/documents/{book['id']}"
c1 = api.post(f"{BOOK}/chapters", json={"title": "Arrival"}).json()["chapter_id"]
c2 = api.post(f"{BOOK}/chapters", json={}).json()["chapter_id"]
gate = api.post(f"{BOOK}/scenes", json={"chapter_id": c1, "title": "Gate", "pov": ada, "start": {"era": FA, "year": 1100}}).json()["scene_id"]
ford = api.post(f"{BOOK}/scenes", json={"chapter_id": c1, "title": "Ford", "cards": [ilan], "start": {"era": SA, "year": 5}, "end": {"era": SA, "year": 9}}).json()["scene_id"]
inn = api.post(f"{BOOK}/scenes", json={"chapter_id": c2, "title": "Inn", "cards": [ada]}).json()["scene_id"]
prequel = api.post(f"{W}/documents", json={"kind": "plan", "title": "A prequel"}).json()
PRE = f"{W}/documents/{prequel['id']}"
api.post(f"{PRE}/scenes", json={"chapter_id": api.post(f"{PRE}/chapters", json={}).json()["chapter_id"], "title": "Before",
                                "start": {"era": FA, "year": 900, "approx": True}})
timeline = api.post(f"{W}/documents", json={"kind": "timeline", "title": "History"}).json()
TL = f"{W}/documents/{timeline['id']}"
api.post(f"{TL}/entries", json={"title": "Founding", "start": {"era": FA, "year": 1000}})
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

        def entries():
            return api.get(TL).json()["data"]["entries"]

        # --- an entry's place ---
        page.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline['id']}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .tla-item")
        page.locator(f"{PANE} button", has_text="Add entry").click()
        dialog = page.locator("dialog.tl-dialog")
        dialog.locator("input").first.fill("Siege")
        dialog.get_by_label("Start: year").fill("1150")
        box = dialog.get_by_role("combobox", name="Place: choose a card")
        box.click()
        box.type("va")
        page.wait_for_selector("dialog.tl-dialog .cp-list:not([hidden]) li")
        page.keyboard.press("Enter")
        check("the entry dialog has a Place picker that finds cards as typed", dialog.locator(".cf-chip").inner_text() == "Varn")
        dialog.locator("button[type=submit]").click()
        page.wait_for_timeout(800)
        siege = [e for e in entries() if e["title"] == "Siege"][0]
        check("the place is saved with the entry", siege["place_id"] == varn, str(siege))
        item = page.locator(f"{PANE} .tla-item[data-key='{siege['id']}']")
        check("the axis reads the place out", item.get_attribute("aria-label") == "Siege, 1150 SA, at Varn", item.get_attribute("aria-label"))
        item.click()
        dialog = page.locator("dialog.tl-dialog")
        check("editing shows the place", dialog.locator(".cf-chip").inner_text() == "Varn")
        dialog.get_by_role("button", name="Remove Varn from Place").click()
        dialog.locator("button[type=submit]").click()
        page.wait_for_timeout(800)
        check("removing the place saves none", [e for e in entries() if e["title"] == "Siege"][0]["place_id"] == "")
        api.patch(f"{TL}/entries/{siege['id']}", json={"place_id": kalud})
        page.locator(f"{PANE} .rel-mode", has_text="List").click()
        page.wait_for_selector(f"{PANE} .tl-row")
        row = page.locator(f"{PANE} .tl-row", has_text="Siege").inner_text()
        check("the List shows the place", "at Kalud" in " ".join(row.split()), row)
        page.evaluate(f"worldbuilder.workspace.open('card', '{kalud}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .card-title")
        on = page.locator(f"{PANE} .backlinks", has_text="On timelines")
        on.wait_for(state="visible", timeout=8000)
        check("the place's card lists the entry, saying it happens there", "Siege · happens here" in on.inner_text(), on.inner_text())
        api.delete(f"{W}/cards/{kalud}")
        check("deleting the place keeps the entry, without its place",
              [(e["title"], e["place_id"]) for e in entries() if e["title"] == "Siege"] == [("Siege", "")])

        # --- scenes on the timeline ---
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline['id']}', {{focus: true}})")
        page.locator(f"{PANE} .rel-mode", has_text="Axis").click()
        page.wait_for_selector(f"{PANE} .tla-item")
        open_scenes_menu(page)
        menu = page.locator("[role=menu]")
        options = menu.locator("[role=menuitemcheckbox]").all_inner_texts()
        check("the Scenes and overlays menu lists the story plans first", options[:2] == ["A prequel", "Book one"], str(options))
        menu.locator("[role=menuitemcheckbox]", has_text="Book one").click()
        page.keyboard.press("Escape")
        # The scenes' dates lie outside the view the entries were fitted to, and what's
        # out of view is no longer in the page (maps-performance, Phase 1): the lane's
        # name shows at once; "Whole timeline" (0) brings the scenes into view.
        page.wait_for_selector(f"{PANE} .tla-lane-head")
        page.evaluate("worldbuilder.workspace.activePane.view.axis.fit()")
        page.wait_for_selector(f"{PANE} .tla-scene")
        check("the choice is saved with the timeline", api.get(TL).json()["data"]["scene_plans"] == [book["id"]])
        check("a lane names the plan", [t.lower() for t in page.locator(f"{PANE} .tla-lane-head").all_inner_texts()] == ["scenes · book one"])
        scenes = page.locator(f"{PANE} .tla-scene")
        labels = sorted(scenes.evaluate_all("(els) => els.map((e) => e.getAttribute('aria-label'))"))
        check("its dated scenes are drawn, read out with their plan",
              labels == ["1.1 Gate, 1100 FA, a scene in Book one", "1.2 Ford, 5 SA to 9 SA, a scene in Book one"], str(labels))
        check("a span scene is as wide as its dates", "is-span" in page.locator(f"{PANE} .tla-scene", has_text="Ford").get_attribute("class"))
        undated = page.locator(f"{PANE} details.tla-undated-scenes")
        check("undated scenes are listed apart, folded", undated.count() == 1 and undated.get_attribute("open") is None
              and "Undated scenes (1)" in undated.inner_text())
        summary = page.locator(f"{PANE} .rel-summary").inner_text()
        check("the summary counts them", "3 scenes from 1 plan (1 undated)" in summary, summary)

        # Read-only: dragging a scene changes nothing.
        before_plan = api.get(BOOK).json()["data"]
        gate_el = page.locator(f"{PANE} .tla-scene", has_text="Gate").bounding_box()
        page.mouse.move(gate_el["x"] + 20, gate_el["y"] + 10)
        page.mouse.down()
        page.mouse.move(gate_el["x"] + 120, gate_el["y"] + 10, steps=6)
        page.mouse.up()
        page.wait_for_timeout(600)
        check("a scene can't be dragged (the plan is unchanged, nothing opened)",
              api.get(BOOK).json()["data"] == before_plan and page.locator(".pane").count() == 1)

        # Keyboard: scenes sit in the time order; Enter opens the plan at the scene.
        page.locator(f"{PANE} .tla-item", has_text="Founding").focus()
        page.keyboard.press("ArrowRight")
        check("arrows reach scenes in time order", page.evaluate("document.activeElement.getAttribute('aria-label')").startswith("1.1 Gate"))
        page.keyboard.press("Enter")
        page.wait_for_function("document.querySelectorAll('.pane').length === 2", timeout=8000)
        page.wait_for_function(f"document.querySelector('{PANE} .pl-inspector-title')?.textContent.toLowerCase() === 'scene 1.1'", timeout=8000)
        check("Enter opens the plan beside, at that scene", page.evaluate("worldbuilder.workspace.activePane.tabKey") == f"plan:{book['id']}")

        # A scene changed in the planner moves on the timeline (live).
        page.evaluate("""async ([url, scene, era]) => {
          const r = await fetch(url + '/scenes/' + scene, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({start: {era, year: 30}, end: null})});
          worldbuilder.store.setDocument((await r.json()).document);
        }""", [BOOK, ford, SA])
        page.locator(".pane").first.click(position={"x": 5, "y": 5})
        page.wait_for_timeout(600)
        page.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline['id']}', {{focus: true}})")
        page.wait_for_function(f"[...document.querySelectorAll('{PANE} .tla-scene')].some((e) => e.getAttribute('aria-label') === '1.2 Ford, 30 SA, a scene in Book one')", timeout=6000)
        check("a change in the plan reaches the timeline", True)

        # Two plans, two lanes; the focus filter keeps the scenes naming its cards.
        open_scenes_menu(page)
        page.locator("[role=menu] [role=menuitemcheckbox]", has_text="A prequel").click()
        page.keyboard.press("Escape")
        page.wait_for_function(f"document.querySelectorAll('{PANE} .tla-lane-head').length === 2", timeout=6000)
        check("each plan has its lane", sorted(t.lower() for t in page.locator(f"{PANE} .tla-lane-head").all_inner_texts()) == ["scenes · a prequel", "scenes · book one"])
        check("an approximate scene looks approximate", "is-approx" in page.locator(f"{PANE} .tla-scene", has_text="Before").get_attribute("class"))
        page.locator(f"{PANE} select[aria-label='Focus on a card']").select_option(label="Ada")
        page.locator(f"{PANE} select[aria-label='Include related cards']").select_option("0")
        page.wait_for_timeout(800)
        shown = page.locator(f"{PANE} .tla-scene").all_inner_texts()
        check("focused on a card, only scenes naming it stay", shown == ["1.1 Gate"], str(shown))
        page.locator(f"{PANE} select[aria-label='Focus on a card']").select_option("")
        page.wait_for_timeout(600)

        # The List: scenes as rows by date; undated ones folded.
        page.locator(f"{PANE} .rel-mode", has_text="List").click()
        page.wait_for_selector(f"{PANE} .tl-row.is-scene")
        rows = [r.split("\n")[0] for r in page.locator(f"{PANE} .tl-items").first.locator(".tl-row").all_inner_texts()]
        check("the List interleaves scenes by date", rows == ["c. 900 FA", "1000 FA", "1100 FA", "30 SA", "1150 SA"], str(rows))
        check("…with undated scenes folded at the end", page.locator(f"{PANE} details.tl-undated-scenes").count() == 1)
        unnamed = page.evaluate(UNNAMED, PANE)
        low = page.evaluate(CONTRAST, PANE)
        check("List: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        page.locator(f"{PANE} .rel-mode", has_text="Axis").click()
        page.wait_for_selector(f"{PANE} .tla-scene")
        unnamed = page.evaluate(UNNAMED, PANE)
        low = page.evaluate(CONTRAST, PANE)
        check("Axis with lanes: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        page.screenshot(path=str(shots / "s4_lanes.png"))

        # Order only: no lane; a deleted plan is dropped and flagged in the menu.
        page.locator(f"{PANE} .rel-mode", has_text="Order only").click()
        page.wait_for_timeout(700)
        check("an order-only timeline draws no scenes", page.locator(f"{PANE} .tla-scene").count() == 0)
        page.locator(f"{PANE} .rel-mode", has_text="By date").click()
        api.delete(PRE)
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.wait_for_function(f"document.querySelectorAll('{PANE} .tla-lane-head').length === 1", timeout=6000)
        open_scenes_menu(page)
        flagged = page.locator("[role=menu] [role=menuitemcheckbox]", has_text="A deleted plan")
        check("a deleted plan's lane goes, and the menu offers to drop it", flagged.count() == 1 and flagged.get_attribute("aria-checked") == "true")
        flagged.click()
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
        check("…and dropping it saves", api.get(TL).json()["data"]["scene_plans"] == [book["id"]])

        check("no page or console errors", not errors, "\n".join(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
    print(f"{sum(results)} of {len(results)} passed")
