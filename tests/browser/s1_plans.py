"""S1 in Edge: the story plan document kind. A throwaway world on the scratch server
(port 8765), placeholder strings only.

Usage: s1_plans.py <screenshot dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

shots = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
from probes import open_same_tabs, CONTRAST, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Sone check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, type_="character"):
    return api.post(f"{W}/cards", json={"type": type_, "title": title}).json()["id"]


ada, varn, ilan = card("Ada"), card("Varn", "place"), card("Ilan")
PANE = ".pane.is-active"


# What the board shows: chapter titles and each scene card as it reads aloud (S2).
BOARD = f"""() => [...document.querySelectorAll('{PANE} .pl-col-title, {PANE} .pl-card')]
  .map((el) => el.getAttribute('aria-label') || el.textContent).join('\\n')"""


def plans():
    return [d for d in api.get(f"{W}/documents").json() if d["kind"] == "plan"]


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1500, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        # --- the kind: sidebar group, quick-create, icon ---
        group = page.locator(".doc-group[aria-label='Plans']")
        check("the sidebar has a Plans group, empty at first", group.count() == 1 and "No plans yet." in group.inner_text(), group.inner_text() if group.count() else "")
        quick = page.locator("#quick-create button[aria-label='New story plan']")
        check("the quick-create row has New story plan", quick.count() == 1)
        icon_ok = page.evaluate("""() => { const s = document.querySelector('#i-plan');
          return Boolean(s) && !/#[0-9a-f]{3,8}\\b|rgb|hsl/i.test(s.outerHTML) && s.getAttribute('stroke') === 'currentColor'; }""")
        check("the plan icon is in the sprite, drawn in currentColor with no colour of its own", icon_ok)

        quick.click()
        dialog = page.locator("dialog.dialog")
        check("the name dialog opens with the name field focused", page.evaluate("document.activeElement.tagName") == "INPUT")
        dialog.locator("input").fill("Book one")
        dialog.locator("button[type=submit]").click()
        page.wait_for_selector(f"{PANE} .pl-view")
        page.wait_for_function(f"document.querySelector('{PANE} .pl-empty-state:not([hidden])')?.textContent.includes('No chapters yet.')")
        check("it opens in a tab with an empty plan", page.locator("[role=tab][aria-selected=true]", has_text="Book one").count() == 1)
        check("the sidebar lists it under Plans", group.locator(".doc-item", has_text="Book one").count() == 1)
        plan_id = plans()[0]["id"]
        url = f"{W}/documents/{plan_id}"
        check("it was stored with the default statuses", api.get(url).json()["data"]["statuses"] == ["Idea", "Outlined", "Drafted", "Revised", "Done"])

        # --- content, numbered from the order ---
        one = api.post(f"{url}/chapters", json={"title": "Arrival"}).json()["chapter_id"]
        two = api.post(f"{url}/chapters", json={}).json()["chapter_id"]
        api.post(f"{url}/scenes", json={"chapter_id": one, "title": "Gate", "pov": ada, "place": varn, "start": {"era": "year", "year": 12}})
        api.post(f"{url}/scenes", json={"chapter_id": one, "title": ""})
        api.post(f"{url}/scenes", json={"chapter_id": two, "title": "Road", "status": "Done"})
        page.reload()
        page.wait_for_function(f"document.querySelector('{PANE} .pl-card')")
        text = page.evaluate(BOARD)
        check("reload restores the tab", page.locator("[role=tab][aria-selected=true]", has_text="Book one").count() == 1)
        check("chapters are numbered from their order, titled or not", "Chapter 1: Arrival" in text and "Chapter 2\n" in text, text)
        check("scenes are numbered n.m with their status, POV, place and date",
              "1.1 Gate. Idea. POV Ada. At Varn. Year 12." in text and "1.2 Untitled scene. Idea." in text and "2.1 Road. Done." in text, text)

        # --- two windows ---
        other = context.new_page()
        other.on("pageerror", lambda e: errors.append(f"other pageerror: {e}"))
        other.goto(f"{BASE}/worlds/{world}")
        open_same_tabs(page, other)   # a second window starts with the new-tab page (workspace-drag P3)
        other.wait_for_function(f"document.querySelector('{PANE} .pl-card')")
        # A change made in one window (as the planner will make them) reaches the other.
        page.evaluate("""async ([url, chapter]) => {
          const r = await fetch(url + '/scenes', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({chapter_id: chapter, title: 'Ferry'})});
          worldbuilder.store.setDocument((await r.json()).document);
        }""", [url, two])
        other.wait_for_function(f"({BOARD})().includes('Ferry')", timeout=5000)
        check("a change in one window shows in the other", "2.2 Ferry" in other.evaluate(BOARD))

        # --- the ⋯ menu: rename, duplicate, move to folder, delete ---
        def pane_menu(item):
            page.locator(f"{PANE} button[aria-label='More actions']").click()
            page.locator("[role=menu] [role=menuitem]", has_text=item).click()

        pane_menu("Rename")
        page.locator("dialog.dialog input").fill("Book 1")
        page.locator("dialog.dialog button[type=submit]").click()
        page.wait_for_selector("[role=tab][aria-selected=true]:has-text('Book 1')")
        other.wait_for_selector(".doc-group[aria-label='Plans'] .doc-item:has-text('Book 1')", timeout=5000)
        check("rename from the pane menu; the other window's sidebar follows", api.get(url).json()["title"] == "Book 1")

        pane_menu("Duplicate story plan")
        page.wait_for_selector("[role=tab]:has-text('Copy of Book 1')")
        copy = [d for d in plans() if d["title"] == "Copy of Book 1"]
        check("Duplicate copies the plan and opens it beside",
              len(copy) == 1 and api.get(f"{W}/documents/{copy[0]['id']}").json()["data"] == api.get(url).json()["data"]
              and page.locator(".pane").count() == 2)
        page.locator("[role=tab]", has_text="Book 1").first.click()

        page.locator(".doc-group[aria-label='Plans'] .doc-item", has_text="Copy of Book 1").click()
        pane_menu("Move to folder")
        page.locator("[role=menu] [role=menuitem]", has_text="New folder").click()
        page.locator("dialog.dialog input").fill("Drafts")
        page.locator("dialog.dialog button[type=submit]").click()
        page.wait_for_timeout(800)
        moved = [d for d in plans() if d["title"] == "Copy of Book 1"][0]
        check("Move to folder files it, shown in a folder inside Plans",
              moved["folder_id"] != "" and page.locator(".doc-group[aria-label='Plans']", has_text="Drafts").count() == 1)

        pane_menu("Delete story plan")
        confirm = page.locator("dialog.dialog")
        check("Delete asks first and says the cards stay", "the cards they name stay" in confirm.inner_text(), confirm.inner_text())
        confirm.locator("button", has_text="Delete story plan").click()
        # Wait for the tab to close rather than a fixed second (the delete, then the
        # documents refresh, can take longer on a busy machine).
        try:
            page.wait_for_function("![...document.querySelectorAll('[role=tab]')].some((t) => t.textContent.includes('Copy of'))", timeout=10000)
        except Exception:
            pass
        check("the copy is deleted and its tab closes", len(plans()) == 1 and page.locator("[role=tab]", has_text="Copy of").count() == 0,
              f"plans {len(plans())}, tabs still open {page.locator('[role=tab]', has_text='Copy of').count()}")

        # --- search ---
        page.keyboard.press("Control+k")
        page.locator(".sp-input").fill("book 1")
        page.wait_for_selector(".sp-option")
        option = page.locator(".sp-option").first.inner_text()
        check("Ctrl+K finds the plan, labelled Story plan", "Book 1" in option and "Story plan" in option, option)
        page.keyboard.press("Escape")

        # --- a deleted card leaves the scenes ---
        api.delete(f"{W}/cards/{ada}")
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.wait_for_function(f"!({BOARD})().includes('POV')", timeout=5000)
        check("deleting a card takes it out of the open plan", "1.1 Gate. Idea. At Varn. Year 12." in page.evaluate(BOARD))

        # --- accessibility ---
        unnamed = page.evaluate(UNNAMED, None)
        low = page.evaluate(CONTRAST, None)
        check("no unnamed controls", not unnamed, str(unnamed[:3]))
        check("no text below AA", not low, str(low[:3]))
        page.screenshot(path=str(shots / "s1_plan.png"))

        # Closing the other window's tab and the main one: delete the plan.
        pane_menu("Delete story plan")
        page.locator("dialog.dialog button", has_text="Delete story plan").click()
        other.wait_for_function("!document.querySelector('[role=tablist]')?.textContent.includes('Book 1')", timeout=5000)
        check("deleting closes the tab in the other window too", other.locator("[role=tab]", has_text="Book 1").count() == 0)

        check("no page or console errors", not errors, "\n".join(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
    print(f"{sum(results)} of {len(results)} passed")
