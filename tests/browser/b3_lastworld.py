"""B3 in Edge: deleting the last world, and getting it back from the start page
(the Undo there, then "Deleted worlds…"). It deletes every world it finds, so it
runs against its OWN empty data folder on its own port, never the scratch copy
or the real data. Placeholder strings only.

Usage: b3_lastworld.py <port>   (a server started with WORLDBUILDER_DATA set to an empty folder)"""
import sys

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = f"http://127.0.0.1:{sys.argv[1]}"
api = httpx.Client(base_url=BASE, timeout=60)
assert api.get("/api/worlds").json() == [], "this check needs a server with an empty data folder"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


world = api.post("/api/worlds", json={"name": "Only world"}).json()["id"]

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_context(viewport={"width": 1200, "height": 800}).new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)

    def delete_from_settings():
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.click("#world-menu")
        page.get_by_role("menuitem", name="World settings…").click()
        page.locator("dialog button", has_text="Delete world").click()
        page.locator("dialog.dialog").last.locator("button", has_text="Delete world").click()
        page.wait_for_selector(".welcome")

    delete_from_settings()
    check("the last world deleted: the start page", api.get("/api/worlds").json() == [])
    toast = page.locator(".toast", has_text="Moved the world “Only world” to the trash")
    check("...offers its Undo there", toast.get_by_role("button", name="Undo").count() == 1)
    check("...and Deleted worlds…", page.get_by_role("button", name="Deleted worlds…").count() == 1)
    page.keyboard.press("Alt+z")
    page.wait_for_url(f"**/worlds/{world}", timeout=10000)
    page.wait_for_selector(".doc-group")
    check("Alt+Z brings it back and opens it", [w["id"] for w in api.get("/api/worlds").json()] == [world])

    delete_from_settings()
    page.goto(BASE)  # later: no Undo any more, only the trash
    page.get_by_role("button", name="Deleted worlds…").click()
    trash = page.locator("dialog.tr-dialog")
    trash.locator("tbody tr").first.wait_for()
    check("Deleted worlds… lists it, and only deleted worlds", "Only world" in trash.inner_text()
          and "In this world" not in trash.inner_text() and trash.get_by_role("button", name="Empty trash…").count() == 0)
    check("...focus on its Restore", page.evaluate("document.activeElement.getAttribute('aria-label')") == "Restore Only world")
    page.keyboard.press("Enter")
    page.wait_for_url(f"**/worlds/{world}", timeout=10000)
    page.wait_for_selector(".doc-group")
    check("...Restore brings it back and opens it", [w["id"] for w in api.get("/api/worlds").json()] == [world])
    check("no page or console errors", not errors, "; ".join(errors[:5]))
    browser.close()

for w in api.get("/api/worlds").json():
    api.delete(f"/api/worlds/{w['id']}")
for w in api.get("/api/trash/worlds").json()["worlds"]:
    api.delete(f"/api/trash/worlds/{w['entry']}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
