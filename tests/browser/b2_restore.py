"""B2 in Edge: restoring worlds and recovering items, against the scratch server on
8765 (a copy of the data; never the real one). Runs in the frozen fixture world.
Every world, backup and file it makes is removed at the end. Placeholder strings
only.

Usage: b2_restore.py <scratch data/worlds dir> <scratch dir>"""
import io
import json
import sys
import zipfile
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

data = Path(sys.argv[1])
scratch = Path(sys.argv[2])
backups_dir = data.parent / "backups"
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []
before_backups = {p.name for p in backups_dir.iterdir()} if backups_dir.is_dir() else set()
worlds_before = {w["id"] for w in api.get("/api/worlds").json()}


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def cards_of(world_id):
    return sorted(d["title"] for d in api.get(f"/api/worlds/{world_id}/documents").json() if d["kind"] == "card")


# The backup to restore from: the fixture's two cards. Then the world changes.
job = api.post("/api/backups", json={"label": "b2 check"}).json()["job"]
while (state := api.get(f"/api/backups/jobs/{job['id']}").json())["state"] in ("queued", "running"):
    pass
source = state["record"]["name"]
placeholder_one = next(d["id"] for d in api.get(f"{W}/documents").json() if d.get("title") == "Placeholder one")
api.patch(f"{W}/cards/{placeholder_one}", json={"title": "Changed since"})
api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Added since"})
DATA = "dialog.bk-dialog:not(.rs-dialog):not(.rs-browse)"
RESTORE = "dialog.rs-dialog"
BROWSE = "dialog.rs-browse"

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
        page = context.new_page()
        other = context.new_page()
        errors = []
        for pg in (page, other):
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            pg.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
            pg.goto(f"{BASE}/worlds/{world}")
            pg.wait_for_selector(".doc-group")
        page.bring_to_front()
        said = lambda selector: page.evaluate(f"document.querySelector('{selector} [role=status]')?.textContent || ''")  # noqa: E731

        def open_data():
            page.click("#world-menu")
            page.get_by_role("menuitem", name="Data and backups…").click()
            page.wait_for_selector(f"{DATA} .bk-table")

        def row():
            return page.locator(f'{DATA} tr[data-name="{source}"]')

        # --- restore as a new world ---
        open_data()
        row().locator("button", has_text="Restore…").click()
        page.wait_for_selector(RESTORE)
        dlg = page.locator(RESTORE)
        check("Restore… lists the backup's worlds with their counts and the world now",
              "In the backup: 2 cards" in dlg.inner_text() and "Replace “Regression fixture” (now 3 cards" in dlg.inner_text(), dlg.inner_text()[:400])
        check("...“As a new world” is the default, and focused",
              dlg.get_by_label("As a new world (nothing existing is touched)").first.is_checked()
              and page.evaluate("document.activeElement.value") == "new")
        check("...names and contrast", not page.evaluate(UNNAMED, RESTORE) and not page.evaluate(CONTRAST, RESTORE),
              f"{page.evaluate(UNNAMED, RESTORE)} {page.evaluate(CONTRAST, RESTORE)}")
        dlg.get_by_role("button", name="Restore…").click()
        page.wait_for_function(f"document.querySelector('{RESTORE} .rs-report')", timeout=120000)
        report = dlg.inner_text()
        check("restored as a new world, said, with an Open it link and the safety backup named",
              "Restored as a new world, “Regression fixture (restored 20" in report and "Open it" in report
              and "-pre-restore.zip" in report and "1 of 1 world restored" in report, report[-600:])
        new_world = next(w for w in api.get("/api/worlds").json() if w["id"] not in worlds_before and w["id"] != world)
        check("...the new world holds the backup's cards; the original keeps its own",
              cards_of(new_world["id"]) == ["Placeholder one", "Placeholder two"] and cards_of(world) == ["Added since", "Changed since", "Placeholder two"])
        dlg.locator(".dialog-foot").get_by_role("button", name="Close").click()

        # --- replace, with the name typed; this window and the other one told ---
        row().locator("button", has_text="Restore…").click()
        page.wait_for_selector(RESTORE)
        dlg = page.locator(RESTORE)
        dlg.get_by_role("radio", name="Replace “Regression fixture”").check()
        dlg.get_by_role("button", name="Restore…").click()
        page.wait_for_selector(f"{RESTORE} .rs-confirm")
        text = dlg.inner_text()
        go = dlg.get_by_role("button", name="Replace “Regression fixture”")
        check("Replace asks for the name, saying what's lost and that the safety backup keeps it",
              "everything in it now (3 cards" in text and "is replaced by the backup's copy" in text
              and "It stays in the safety backup taken first" in text and go.is_disabled(), text[:500])
        field = dlg.get_by_label("Type Regression fixture to confirm")
        check("...focus in the name field; names and contrast",
              page.evaluate("document.activeElement.tagName") == "INPUT"
              and not page.evaluate(UNNAMED, RESTORE) and not page.evaluate(CONTRAST, RESTORE))
        field.fill("regression fixture")
        check("...a name typed differently keeps it disabled", go.is_disabled())
        field.fill("Regression fixture")
        go.click()
        page.wait_for_function(f"document.querySelector('{RESTORE} .rs-report')", timeout=120000)
        check("replaced, and said", "Replaced “Regression fixture” with the backup's copy" in dlg.inner_text()
              and "Other windows showing a replaced world are told to reload it." in dlg.inner_text())
        check("...the world is the backup's copy", cards_of(world) == ["Placeholder one", "Placeholder two"], str(cards_of(world)))
        other.wait_for_selector("dialog[open]:has-text('This world was restored from a backup')", timeout=10000)
        check("...the other window is told, and offered a reload", other.locator("dialog[open]").get_by_role("button", name="Reload now").count() == 1)
        page.wait_for_selector("dialog[open]:has-text('This world was restored from a backup')", timeout=10000)
        check("...so is this one (its world was replaced)", True)
        other.locator("dialog[open]").get_by_role("button", name="Reload now").click()
        other.wait_for_selector(".doc-group")
        other.wait_for_function("[...document.querySelectorAll('.doc-group')].some((g) => g.textContent.includes('Placeholder one'))")
        check("...Reload now shows the restored world", "Changed since" not in other.locator("#sidebar").inner_text())
        page.locator("dialog[open]:has-text('This world was restored')").get_by_role("button", name="Cancel").click()
        dlg.locator(".dialog-foot").get_by_role("button", name="Close").click()

        # --- browse and recover ---
        api.delete(f"{W}/cards/{placeholder_one}")
        row().locator("button", has_text="Browse…").click()
        page.wait_for_selector(f"{BROWSE} .rs-items li")
        brw = page.locator(BROWSE)
        check("Browse… lists the backup's items, search focused", brw.locator(".rs-items li").count() >= 2
              and page.evaluate("document.activeElement.type") == "search")
        brw.get_by_label("Search").fill("placeholder one")
        page.wait_for_timeout(200)
        check("...search narrows it, and says how many", brw.locator(".rs-items li").count() == 1 and "1 item" in said(BROWSE))
        brw.locator(".rs-items").focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(f"{BROWSE} .rs-preview h3")
        preview = brw.locator(".rs-preview").inner_text()
        check("...Enter previews it read-only: its section, and that it's gone from this world",
              "Placeholder one" in preview and "placeholder" in preview and "It's not in this world now." in preview
              and brw.locator(".rs-preview [contenteditable]").count() == 0, preview[:300])
        check("...names and contrast in Browse", not page.evaluate(UNNAMED, BROWSE) and not page.evaluate(CONTRAST, BROWSE),
              f"{page.evaluate(UNNAMED, BROWSE)} {page.evaluate(CONTRAST, BROWSE)}")
        brw.get_by_role("button", name="Restore with its original id").click()
        page.wait_for_selector(f"{BROWSE} .rs-done")
        check("Restore with its original id: back, said, references explained",
              "Restored “Placeholder one”" in brw.locator(".rs-done").inner_text()
              and "References to it from other items aren't put back" in brw.locator(".rs-done").inner_text()
              and api.get(f"{W}/cards/{placeholder_one}").status_code == 200)
        brw.get_by_role("button", name="Restore as copy").click()
        page.wait_for_function(f"document.querySelectorAll('{BROWSE} .rs-done').length === 2")
        check("Restore as copy: “Restored: Placeholder one”", "Restored: Placeholder one" in cards_of(world), str(cards_of(world)))
        brw.locator(".rs-done").last.get_by_role("button", name="Open it").click()
        page.wait_for_function("document.querySelector('.pane.is-active .card-title-text')?.textContent === 'Restored: Placeholder one'", timeout=10000)
        check("...Open it opens the copy in a pane", True)
        page.keyboard.press("Escape")

        # --- restore from a file: a good one, then a zip-slip one ---
        downloaded = scratch / "b2-download.zip"
        downloaded.write_bytes(api.get(f"/api/backups/{source}/download").content)
        open_data()
        with page.expect_file_chooser() as chooser:
            page.locator(DATA).get_by_role("button", name="Restore from a file…").click()
        chooser.value.set_files(str(downloaded))
        page.wait_for_selector(RESTORE)
        check("Restore from a file: the uploaded zip's worlds offered", "Regression fixture" in page.locator(RESTORE).inner_text())
        page.locator(RESTORE).get_by_role("button", name="Cancel").click()
        evil = scratch / "b2-evil.zip"
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("worlds/w/../../evil.json", "{}")
            archive.writestr("manifest.json", json.dumps({"format": 1, "files": []}))
        evil.write_bytes(buffer.getvalue())
        with page.expect_file_chooser() as chooser:
            page.locator(DATA).get_by_role("button", name="Restore from a file…").click()
        chooser.value.set_files(str(evil))
        page.wait_for_function(f"document.querySelector('{DATA} .bk-status').textContent.includes('be restored')")
        page.wait_for_timeout(100)  # the live region follows 30 ms after the status line
        check("...a zip with a path escaping its folder is refused, and said",
              "can't be restored" in page.locator(f"{DATA} .bk-status").inner_text() and "can't be restored" in said(DATA)
              and not (data.parent / "evil.json").exists() and not (data / "evil.json").exists())
        page.keyboard.press("Escape")

        errors = [e for e in errors if "status of 422" not in e]  # the refused zip
        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    for w in api.get("/api/worlds").json():
        if w["id"] not in worlds_before and w["id"] != world:
            api.delete(f"/api/worlds/{w['id']}")
    fixture_world.delete(api, world)
    for path in backups_dir.iterdir():
        if path.name not in before_backups:
            path.unlink()
    for name in ("b2-download.zip", "b2-evil.zip"):
        (scratch / name).unlink(missing_ok=True)
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
