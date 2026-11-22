"""S2 in Edge: the planner (board, outline, details panel, pickers, moves, filter,
statuses, search and mentions). A throwaway world on the scratch server (port
8765), placeholder strings only.

Usage: s2_planner.py <screenshot dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # check names use arrows
shots = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
from probes import open_same_tabs, CONTRAST, FOCUS, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Stwo check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, type_="character"):
    return api.post(f"{W}/cards", json={"type": type_, "title": title}).json()["id"]


api.put(f"{W}/calendar", json={"eras": [{"id": "year", "name": "First Age", "short": "FA", "length": 1200}], "months": []})
ada, varn, ilan, kalud = card("Ada"), card("Varn", "place"), card("Ilan"), card("Kalud", "place")
language = api.post(f"{W}/languages", data={"name": "Testlang", "script": "none"}).json()
api.patch(f"{W}/documents/{language['id']}", json={"data": {"detect": True}})
api.post(f"{W}/languages/{language['id']}/words", json={"spelling": "zub", "senses": [{"definition": "a stone"}]})
PANE = ".pane.is-active"


def plan_doc():
    plan = [d for d in api.get(f"{W}/documents").json() if d["kind"] == "plan"][0]
    return api.get(f"{W}/documents/{plan['id']}").json()


def titles(doc=None):
    doc = doc or plan_doc()
    return [[s["title"] for s in c["scenes"]] for c in doc["data"]["chapters"]]


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1600, "height": 950})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        refused = []
        page.on("response", lambda r: refused.append(f"{r.request.method} {r.url} {r.status} {r.text()[:200]}") if r.status >= 400 else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        announced = lambda: page.evaluate("document.getElementById('announcer').textContent")  # noqa: E731
        focused = lambda: page.evaluate("document.activeElement.dataset.key || document.activeElement.getAttribute('aria-label') || ''")  # noqa: E731

        def settle(ms=900):
            page.wait_for_timeout(ms)

        # --- a new plan: empty, then a chapter ---
        page.locator("#quick-create button[aria-label='New story plan']").click()
        page.locator("dialog.dialog input").fill("Book one")
        page.locator("dialog.dialog button[type=submit]").click()
        page.wait_for_selector(f"{PANE} .pl-view .rel-toolbar")
        page.wait_for_function(f"!document.querySelector('{PANE} .pl-empty-state').hidden")
        check("an empty plan says so, and New scene waits for a chapter",
              page.locator(f"{PANE} .pl-empty-state").inner_text() == "No chapters yet."
              and page.locator(f"{PANE} button", has_text="New scene").is_disabled())
        page.locator(f"{PANE} button", has_text="New chapter").click()
        page.wait_for_selector(f"{PANE} .pl-col")
        settle(300)
        check("New chapter adds Chapter 1, selects it and puts the cursor in its title",
              page.evaluate("document.activeElement.getAttribute('aria-label')") == "Chapter title"
              and page.locator(f"{PANE} .pl-inspector-title").inner_text().lower() == "chapter 1"
              and "Added Chapter 1." in announced(), announced())
        page.keyboard.type("Arrival")
        settle()
        check("the chapter title saves itself and the column follows",
              plan_doc()["data"]["chapters"][0]["title"] == "Arrival"
              and page.locator(f"{PANE} .pl-col-title").first.inner_text() == "Chapter 1: Arrival")

        # --- a scene, edited in the details panel ---
        page.locator(f"{PANE} .pl-col-add").first.click()
        page.wait_for_selector(f"{PANE} .pl-card")
        check("Add scene adds 1.1 with the cursor in its title, status the first one",
              page.evaluate("document.activeElement.getAttribute('aria-label')") == "Scene title"
              and plan_doc()["data"]["chapters"][0]["scenes"][0]["status"] == "Idea")
        page.keyboard.type("Gate")
        inspector = page.locator(f"{PANE} .pl-inspector")
        inspector.locator("select").first.select_option("Drafted")

        def pick(label, typed, title):
            box = inspector.get_by_role("combobox", name=label)
            box.click()
            box.type(typed)
            page.wait_for_selector(f"{PANE} .cp-list:not([hidden]) li")
            option = page.locator(f"{PANE} .cp-list:not([hidden]) li").first.inner_text()
            page.keyboard.press("Enter")
            return option

        option = pick("Point of view: choose a card", "AD", "Ada")
        check("the card picker matches as typed (case ignored), with the card's type", "Ada" in option and "Character" in option, option)
        pick("Place: choose a card", "var", "Varn")
        pick("Cards present: add a card", "il", "Ilan")
        pick("Cards present: add a card", "kal", "Kalud")
        settle()
        scene = plan_doc()["data"]["chapters"][0]["scenes"][0]
        check("title, status, POV, place and cards present are saved",
              (scene["title"], scene["status"], scene["pov"], scene["place"], scene["cards"]) == ("Gate", "Drafted", ada, varn, [ilan, kalud]), str(scene))
        chips = inspector.locator(".cf-chip").all_inner_texts()
        check("chosen cards show as removable chips", chips == ["Ada", "Varn", "Ilan", "Kalud"], str(chips))
        inspector.get_by_role("button", name="Remove Ilan from Cards present").click()
        settle(400)
        check("a chip's remove button takes the card out", plan_doc()["data"]["chapters"][0]["scenes"][0]["cards"] == [kalud]
              and "Removed Ilan from Cards present." in announced())

        inspector.get_by_label("Start: year").fill("12")
        inspector.get_by_label("End: year").fill("10")
        settle()
        end_error = inspector.locator(".pl-field-error").filter(has_text="The end comes before the start.")
        check("an end before the start is refused and said under the field, nothing saved",
              end_error.count() == 1 and plan_doc()["data"]["chapters"][0]["scenes"][0]["start"] is None)
        inspector.get_by_label("End: year").fill("14")
        settle()
        scene = plan_doc()["data"]["chapters"][0]["scenes"][0]
        check("fixed, the dates save (same rules as timeline entries)",
              scene["start"] == {"era": "year", "year": 12} and scene["end"] == {"era": "year", "year": 14} and end_error.count() == 0)

        note = inspector.get_by_role("textbox", name="Note")
        note.click()
        page.keyboard.type("Ada waits by the zub with plokwind.")
        settle()
        check("the note saves itself", plan_doc()["data"]["chapters"][0]["scenes"][0]["note"] == "Ada waits by the zub with plokwind.")
        page.wait_for_function("(CSS.highlights.get('mention')?.size || 0) > 0 && (CSS.highlights.get('lexicon')?.size || 0) > 0", timeout=8000)
        marked = page.evaluate("[...CSS.highlights.get('mention'), ...CSS.highlights.get('lexicon')].map((r) => r.toString()).sort()")
        check("the note marks card names and dictionary words", marked == ["Ada", "zub"], str(marked))
        card_text = page.locator(f"{PANE} .pl-card").first.inner_text()
        check("the card shows title, status, POV and place chips, present marks and dates",
              all(part in card_text for part in ("1.1", "Gate", "Drafted", "POV", "Ada", "Varn", "12 FA – 14 FA")), card_text)
        label = page.locator(f"{PANE} .pl-card").first.get_attribute("aria-label")
        check("the card reads out in full", label == "1.1 Gate. Drafted. POV Ada. At Varn. With Kalud. 12 FA to 14 FA.", label)

        # A click on the marked name opens the card (F7), and its Mentioned in lists the scene.
        rect = page.evaluate("""() => { const r = [...CSS.highlights.get('mention')][0].getBoundingClientRect();
          return {x: r.left + r.width / 2, y: r.top + r.height / 2}; }""")
        page.mouse.move(rect["x"], rect["y"])
        page.mouse.click(rect["x"], rect["y"])
        page.wait_for_function("worldbuilder.workspace.activePane.tabKey.startsWith('card:')", timeout=5000)
        check("clicking the name in the note opens the card (F7)", page.evaluate("worldbuilder.workspace.activePane.tabKey") == f"card:{ada}")
        source = page.locator(f"{PANE} .mt-sources button.ref, {PANE} button.ref", has_text="1.1 Gate")
        source.first.wait_for(timeout=8000)
        check("the card's Mentioned in lists the scene", source.count() >= 1)
        source.first.click()
        page.wait_for_selector(f"{PANE} .pl-view")
        page.wait_for_function(f"document.querySelector('{PANE} .pl-inspector-title')?.textContent.toLowerCase() === 'scene 1.1'")
        check("…and opens the plan with that scene selected", page.locator(f"{PANE} .pl-card.is-selected").count() == 1)

        # --- more content, from the API, then a reload ---
        doc = plan_doc()
        url = f"{W}/documents/{doc['id']}"
        one = doc["data"]["chapters"][0]["id"]
        for t in ("Bridge", "Ford"):
            api.post(f"{url}/scenes", json={"chapter_id": one, "title": t, "start": {"era": "year", "year": 5 if t == "Ford" else 30}})
        two = api.post(f"{url}/chapters", json={"title": "Road"}).json()["chapter_id"]
        for t in ("Inn", "Hill"):
            api.post(f"{url}/scenes", json={"chapter_id": two, "title": t, "status": "Done" if t == "Inn" else "Idea"})
        page.reload()
        page.wait_for_selector(f"{PANE} .pl-card")
        check("reload keeps the plan and the selected scene", page.locator(f"{PANE} .pl-card.is-selected").inner_text().startswith("1.1"))
        check("the board shows both chapters", titles() == [["Gate", "Bridge", "Ford"], ["Inn", "Hill"]]
              and page.locator(f"{PANE} .pl-col").count() == 2)

        # --- keyboard on the board ---
        page.locator(f"{PANE} .pl-card").first.focus()
        page.keyboard.press("ArrowDown")
        check("↓ moves to the next scene, one Tab stop", focused().startswith("scene:")
              and page.evaluate(f"document.querySelectorAll('{PANE} .pl-board [tabindex=\"0\"]').length") == 1)
        ring = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        check("the focused card shows a focus ring", ring != "none", ring)
        page.keyboard.press("Alt+ArrowDown")
        settle(700)
        check("Alt+↓ moves the scene down, announced, focus kept",
              titles() == [["Gate", "Ford", "Bridge"], ["Inn", "Hill"]] and "Moved Bridge to 1.3." in announced()
              and page.evaluate("document.activeElement.textContent").startswith("1.3"), announced())
        page.keyboard.press("Alt+ArrowDown")
        settle(700)
        check("Alt+↓ past the chapter's end goes to the next chapter's start", titles() == [["Gate", "Ford"], ["Bridge", "Inn", "Hill"]], str(titles()))
        page.keyboard.press("Alt+ArrowLeft")
        settle(700)
        check("Alt+← moves it to the chapter before, at the same height", titles() == [["Bridge", "Gate", "Ford"], ["Inn", "Hill"]], str(titles()))
        page.keyboard.press("ArrowRight")
        check("→ goes to the next chapter at the same height", page.evaluate("document.activeElement.textContent").startswith("2.1"))
        page.keyboard.press("Home")
        check("Home goes to the chapter's heading", focused() == f"chapter:{two}")
        page.keyboard.press("Alt+ArrowLeft")
        settle(700)
        check("Alt+← on a heading moves the chapter", [c["title"] for c in plan_doc()["data"]["chapters"]] == ["Road", "Arrival"]
              and "Moved to Chapter 1: Road." in announced(), announced())
        page.keyboard.press("Alt+ArrowRight")
        settle(700)

        # Move to… from the menu (Shift+F10).
        page.locator(f"{PANE} .pl-card", has_text="Gate").focus()
        page.keyboard.press("Shift+F10")
        menu = page.locator("[role=menu]")
        check("Shift+F10 opens the scene's actions", menu.get_attribute("aria-label") == "Scene actions")
        menu.locator("[role=menuitem]", has_text="Move to").click()
        page.locator("[role=menu] [role=menuitemradio]", has_text="Chapter 2: Road").click()
        settle(700)
        check("Move to… sends it to the end of the chosen chapter", titles() == [["Bridge", "Ford"], ["Inn", "Hill", "Gate"]], str(titles()))

        # --- dragging ---
        def drag(source_text, target_text, below=False):
            src = page.locator(f"{PANE} .pl-card", has_text=source_text).bounding_box()
            dst = page.locator(f"{PANE} .pl-card", has_text=target_text).bounding_box()
            page.mouse.move(src["x"] + 40, src["y"] + 15)
            page.mouse.down()
            for step in range(1, 9):
                page.mouse.move(src["x"] + 40 + (dst["x"] - src["x"]) * step / 8,
                                src["y"] + 15 + (dst["y"] + (dst["height"] - 4 if below else 4) - src["y"] - 15) * step / 8)
                page.wait_for_timeout(16)
            marker = page.locator(f"{PANE} .pl-drop").count()
            page.mouse.up()
            settle(800)
            return marker

        marker = drag("Gate", "Bridge")
        check("dragging shows a drop marker and moves the scene across chapters", marker == 1 and titles() == [["Gate", "Bridge", "Ford"], ["Inn", "Hill"]], str(titles()))
        drag("Gate", "Ford", below=True)
        check("…and within a chapter", titles() == [["Bridge", "Ford", "Gate"], ["Inn", "Hill"]], str(titles()))
        check("a drag doesn't also select or open anything else", page.locator(f"{PANE} .pl-ghost, .pl-ghost").count() == 0)

        # --- status filter ---
        page.locator(f"{PANE} button[aria-haspopup=menu]", has_text="Status").click()
        page.locator("[role=menu] [role=menuitemcheckbox]", has_text="Drafted").click()
        settle(600)
        shown = page.locator(f"{PANE} .pl-card").all_inner_texts()
        check("the status filter hides those scenes and says how many",
              not any("Gate" in t for t in shown) and "1 hidden by the status filter" in page.locator(f"{PANE} .pl-summary").inner_text()
              and plan_doc()["data"]["hidden_statuses"] == ["Drafted"])
        check("the menu stays open for more choices", page.locator("[role=menu]").count() == 1)
        page.locator("[role=menu] [role=menuitem]", has_text="Show all").click()
        settle(600)
        check("Show all brings them back", page.locator(f"{PANE} .pl-card", has_text="Gate").count() == 1 and plan_doc()["data"]["hidden_statuses"] == [])

        # --- duplicate and delete ---
        page.locator(f"{PANE} .pl-card", has_text="Ford").focus()
        page.keyboard.press("Shift+F10")
        page.locator("[role=menu] [role=menuitem]", has_text="Duplicate scene").click()
        settle(700)
        check("Duplicate puts a copy just after, selected", titles()[0] == ["Bridge", "Ford", "Ford", "Gate"]
              and page.locator(f"{PANE} .pl-card.is-selected").inner_text().startswith("1.3"))
        page.locator(f"{PANE} .pl-card.is-selected").focus()
        page.keyboard.press("Delete")
        dialog = page.locator("dialog.dialog")
        check("Delete asks first, with Cancel focused", dialog.count() == 1 and page.evaluate("document.activeElement.textContent") == "Cancel")
        dialog.locator("button", has_text="Delete scene").click()
        settle(700)
        check("the scene is deleted and focus moves to its neighbour", titles()[0] == ["Bridge", "Ford", "Gate"]
              and page.evaluate("document.activeElement.textContent").startswith("1.3"))

        # --- statuses ---
        page.locator(f"{PANE} button", has_text="Statuses…").click()
        statuses = page.locator("dialog.dialog")
        rows = statuses.locator("input[type=text]")
        check("Statuses lists the plan's labels, the first focused", rows.count() == 5 and page.evaluate("document.activeElement.value") == "Idea")
        rows.nth(2).fill("Written")
        statuses.get_by_role("button", name="Remove Idea").click()
        unnamed = page.evaluate(UNNAMED, "dialog.dialog")
        low = page.evaluate(CONTRAST, "dialog.dialog")
        check("the statuses dialog: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        statuses.locator("button[type=submit]").click()
        settle(800)
        data = plan_doc()["data"]
        statuses_now = [s["status"] for c in data["chapters"] for s in c["scenes"]]
        check("a renamed status follows its scenes; a removed one stays as other",
              data["statuses"] == ["Outlined", "Written", "Revised", "Done"] and "Written" in statuses_now and "Idea" in statuses_now, str(statuses_now))
        check("…shown as “other” on the board", page.locator(f"{PANE} .pl-status.is-other").count() >= 1
              and "Idea · other" in " ".join(page.locator(f"{PANE} .pl-status.is-other").first.inner_text().split()),
              str(page.locator(f"{PANE} .pl-status").all_inner_texts()))

        # --- the outline ---
        page.locator(f"{PANE} .rel-mode", has_text="Outline").click()
        page.wait_for_selector(f"{PANE} .pl-outline .pl-row")
        rows_text = page.locator(f"{PANE} .pl-outline .pl-row").all_inner_texts()
        check("Outline lists chapters and scenes in telling order", rows_text[0].startswith("Chapter 1: Arrival") and "1.1" in rows_text[1], str(rows_text[:3]))
        check("no stray 'null' text in the outline", "null" not in page.locator(f"{PANE} .pl-outline").inner_text().split())
        check("the view is saved with the plan", plan_doc()["data"]["view"] == "outline")
        page.locator(f"{PANE} .pl-row", has_text="Ford").focus()
        page.keyboard.press("Alt+ArrowUp")
        settle(700)
        check("Alt+↑ moves a scene in the outline", titles()[0] == ["Ford", "Bridge", "Gate"], str(titles()))
        page.locator(f"{PANE} .rel-mode", has_text="Story time").click()
        settle(600)
        order = [t.split("\n")[0] for t in page.locator(f"{PANE} .pl-outline .pl-row").all_inner_texts()]
        groups = [g.lower() for g in page.locator(f"{PANE} .pl-group-title").all_inner_texts()]
        check("Story time lists dated scenes by date, then the undated", groups == ["in story time (3)", "undated (2)"]
              and order == ["1.1", "1.3", "1.2", "2.1", "2.2"], str((groups, order)))
        page.locator(f"{PANE} .pl-row", has_text="Ford").focus()
        page.keyboard.press("Alt+ArrowDown")
        settle(300)
        check("in story time Alt+arrows explain instead of moving", "Telling order" in announced() and titles()[0] == ["Ford", "Bridge", "Gate"])
        unnamed = page.evaluate(UNNAMED, PANE)
        low = page.evaluate(CONTRAST, PANE)
        check("outline and details: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        page.screenshot(path=str(shots / "s2_outline.png"))
        page.locator(f"{PANE} .rel-mode", has_text="Telling order").click()
        page.locator(f"{PANE} .rel-mode", has_text="Board").click()
        settle(600)

        # --- search ---
        page.keyboard.press("Control+k")
        page.locator(".sp-input").fill("plokwind")
        page.wait_for_selector(".sp-option:has-text('Gate')")
        option = page.locator(".sp-option").first.inner_text()
        check("Ctrl+K finds the scene's note, with plan and number", "Gate" in option and "Book one · 1.3" in option, option)
        page.keyboard.press("Enter")
        page.wait_for_function(f"document.querySelector('{PANE} .pl-inspector-title')?.textContent.toLowerCase() === 'scene 1.3'")
        check("Enter opens the plan with that scene selected and focused", page.evaluate("document.activeElement.textContent").startswith("1.3"))

        # --- two windows ---
        other = context.new_page()
        other.on("pageerror", lambda e: errors.append(f"other pageerror: {e}"))
        other.goto(f"{BASE}/worlds/{world}")
        open_same_tabs(page, other)   # a second window starts with the new-tab page (workspace-drag P3)
        other.wait_for_selector(f"{PANE} .pl-card")
        page.locator(f"{PANE} .pl-card", has_text="Bridge").click()
        title = page.locator(f"{PANE} .pl-inspector").get_by_role("textbox", name="Scene title")
        title.click()
        page.keyboard.press("End")
        page.keyboard.type(" Two")
        other.wait_for_function(f"document.querySelector('{PANE} .pl-board').textContent.includes('Bridge Two')", timeout=6000)
        check("an edit in one window shows in the other", True)
        other.locator(f"{PANE} .pl-card", has_text="Hill").focus()
        other.keyboard.press("Alt+ArrowUp")
        page.wait_for_timeout(1500)
        check("a move in the other window shows here", page.locator(f"{PANE} .pl-col").nth(1).inner_text().find("Hill") < page.locator(f"{PANE} .pl-col").nth(1).inner_text().find("Inn"))

        # --- accessibility on the board ---
        page.locator(f"{PANE} .pl-card", has_text="Gate").click()
        unnamed = page.evaluate(UNNAMED, PANE)
        low = page.evaluate(CONTRAST, PANE)
        check("board and details: no unnamed controls, no text below AA", not unnamed and not low, str(unnamed[:2] + low[:2]))
        page.locator(f"{PANE} button", has_text="New chapter").focus()
        stops = []
        for _ in range(40):
            page.keyboard.press("Tab")
            page.wait_for_timeout(30)
            stop = page.evaluate(FOCUS)
            if not page.evaluate(f"document.querySelector('{PANE}').contains(document.activeElement)"):
                break
            stops.append(stop)
        missing = [s["label"] for s in stops if not s["ring"]]
        check("every Tab stop in the planner shows focus, the board being one stop",
              not missing and sum(1 for s in stops if s["label"].startswith(("1.", "2.", "Chapter"))) == 1, str(missing or [s["label"] for s in stops][:12]))
        page.screenshot(path=str(shots / "s2_board.png"))

        # --- a narrow pane ---
        page.set_viewport_size({"width": 900, "height": 900})
        page.wait_for_timeout(400)
        below = page.evaluate(f"""() => {{ const i = document.querySelector('{PANE} .pl-inspector').getBoundingClientRect();
          const m = document.querySelector('{PANE} .pl-main').getBoundingClientRect(); return i.top >= m.bottom - 1; }}""")
        sideways = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
        check("in a narrow pane the details go under the board, with no sideways page scroll", below and not sideways)
        page.screenshot(path=str(shots / "s2_narrow.png"))
        page.set_viewport_size({"width": 1600, "height": 950})

        # --- deleting a chapter ---
        page.locator(f"{PANE} .pl-col-head", has_text="Road").focus()
        page.keyboard.press("Delete")
        message = page.locator("dialog.dialog .dialog-message").inner_text()
        check("deleting a chapter names its scene count", "and its 2 scenes" in message, message)
        page.locator("dialog.dialog button", has_text="Delete chapter").click()
        for _ in range(20):
            settle(200)
            if len(plan_doc()["data"]["chapters"]) == 1:
                break
        check("the chapter and its scenes are gone", len(plan_doc()["data"]["chapters"]) == 1,
              f"{[c['title'] for c in plan_doc()['data']['chapters']]} {announced()} {refused[-3:]} {page.locator('dialog').count()}")

        # The one refusal on purpose: an end before the start (the browser logs it too).
        deliberate = [r for r in refused if "The end comes before the start." in r]
        errors = [e for e in errors if not (len(deliberate) == 1 and "status of 422" in e)]
        check("no page or console errors (apart from the deliberate 422)", not errors and len(refused) == len(deliberate) == 1,
              "\n".join(errors[:5] + refused[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
    print(f"{sum(results)} of {len(results)} passed")
