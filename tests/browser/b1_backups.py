"""B1 in Edge: the Data and backups dialog, against the scratch server on 8765 (a
copy of the data; never the real one). Runs in the frozen fixture world. It adds
a hand-made "incomplete" backup and a pre-migration folder copy to the scratch
backups folder, sets a second location in the scratchpad, and removes all of it
at the end. Placeholder strings only.

Usage: b1_backups.py <scratch data/worlds dir> <scratch dir for the second location>"""
import io
import json
import shutil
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
backups_dir.mkdir(parents=True, exist_ok=True)  # a brand-new scratch folder has none yet
second = scratch / "second-location-check"
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, _types = fixture_world.create(api)
results = []
made = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


# A hand-made manual backup whose manifest says one file couldn't be read, and a
# folder copy as the migration used to make.
incomplete = "backup-20261001-090000-manual.zip"
buffer = io.BytesIO()
with zipfile.ZipFile(buffer, "w") as archive:
    archive.writestr("manifest.json", json.dumps({
        "format": 1, "app_version": "0.1.0", "created": "2026-10-01T09:00:00+02:00", "kind": "manual", "label": "hand-made",
        "status": "incomplete", "worlds": [{"id": "w", "name": "Placeholder world", "cards": 1, "documents": 0, "words": 0, "consistent": True}],
        "files": [], "missing": [{"path": "worlds/w/cards/a.json", "error": "Locked by another program (OneDrive or a virus scanner?) and couldn't be read in time."}],
        "fingerprints": {}}))
(backups_dir / incomplete).write_bytes(buffer.getvalue())
folder_copy = backups_dir / "worlds-20260901-080000"
(folder_copy / "w-old" / "cards").mkdir(parents=True, exist_ok=True)
(folder_copy / "w-old" / "world.json").write_text(json.dumps({"id": "w-old", "name": "Old placeholder"}), encoding="utf-8")
(folder_copy / "w-old" / "cards" / "a.json").write_text("{}", encoding="utf-8")
second.mkdir(parents=True, exist_ok=True)

DIALOG = "dialog.bk-dialog"
said = lambda page: page.evaluate(f"document.querySelector('{DIALOG} [role=status]').textContent")  # noqa: E731

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        # Opening from the world menu.
        page.click("#world-menu")
        page.get_by_role("menuitem", name="Data and backups…").click()
        page.wait_for_selector(f"{DIALOG} .bk-table")
        dialog = page.locator(DIALOG)
        check("the world menu opens Data and backups, focus on Back up now",
              page.evaluate("document.activeElement.textContent.trim()") == "Back up now")
        rows = dialog.locator("tbody tr")
        texts = rows.all_inner_texts()
        check("the list shows the launch's automatic backup, the folder copy and the hand-made one",
              any("Automatic" in t for t in texts) and any("Before a migration" in t and "Folder copy, read-only" in t for t in texts)
              and any("hand-made" in t for t in texts), str([t[:80] for t in texts]))
        auto_row = rows.filter(has_text="Automatic").first
        check("an automatic backup: Download and Verify, no Delete",
              auto_row.get_by_role("link", name="Download").count() == 1 and auto_row.get_by_role("button", name="Verify").count() == 1
              and auto_row.get_by_role("button", name="Delete").count() == 0)
        folder_row = rows.filter(has_text="Folder copy").first
        check("a folder copy: read-only, its world counted; Restore… and Browse… only (since B2), no Download, Verify or Delete",
              "Old placeholder: 1 card, 0 documents, 0 words" in folder_row.inner_text()
              and [t.strip() for t in folder_row.locator("button, a").all_inner_texts()] == ["Restore…", "Browse…"],
              str(folder_row.locator("button, a").all_inner_texts()))
        hand = rows.filter(has_text="hand-made").first
        check("an incomplete backup says how many files couldn't be read",
              "Incomplete: 1 file couldn't be read" in hand.inner_text(), hand.inner_text())
        hand.locator("summary").click()
        check("...and names them", "worlds/w/cards/a.json" in hand.inner_text() and "Locked by another program" in hand.inner_text())
        check("automatic backups explained", "every 6 hours" in dialog.inner_text() and "one a week for 6 months" in dialog.inner_text())
        check("names and contrast in the dialog", not page.evaluate(UNNAMED, DIALOG) and not page.evaluate(CONTRAST, DIALOG),
              f"{page.evaluate(UNNAMED, DIALOG)} {page.evaluate(CONTRAST, DIALOG)}")

        # Back up now, with a label, by keyboard.
        page.get_by_label("Label").fill("placeholder label")
        page.get_by_label("Label").press("Enter")
        page.wait_for_function(f"document.querySelector('{DIALOG} [role=status]').textContent.includes('Backup made')", timeout=120000)
        check("Back up now: announced in the dialog", said(page).startswith("Backup made and verified"), said(page))
        newest = rows.first
        # The row fills in as the list is redrawn after the backup: read it whole, once complete.
        complete = lambda text: ("placeholder label" in text and "Manual" in text and "Verified" in text  # noqa: E731
                                 and "Regression fixture: 2 cards" in text)
        for _ in range(40):
            if complete(newest.inner_text()):
                break
            page.wait_for_timeout(150)
        check("...the new backup on top, labelled, manual, verified, with its worlds",
              complete(newest.inner_text()), newest.inner_text().replace("\n", " | "))  # the whole row, to see what was missing
        name = newest.get_attribute("data-name")
        made.append(name)
        check("...the label field cleared", page.get_by_label("Label").input_value() == "")

        # Download.
        with page.expect_download() as download:
            newest.get_by_role("link", name="Download").click()
        saved = Path(download.value.path())
        check("Download gives the zip itself", download.value.suggested_filename == name and saved.read_bytes() == (backups_dir / name).read_bytes())

        # Verify, sound then damaged.
        newest.get_by_role("button", name="Verify").click()
        page.wait_for_function(f"document.querySelector('{DIALOG} tbody tr')?.textContent.includes('every file matches')")
        check("Verify: announced, and shown on the row", "every file matches" in rows.first.inner_text())
        check("...focus back on the row", page.evaluate("document.activeElement.closest('tr')?.dataset.name") == name)
        damaged = backups_dir / name
        content = damaged.read_bytes()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = {n: archive.read(n) for n in archive.namelist()}
        victim = next(n for n in members if n.endswith(".json") and n != "manifest.json")
        rebuilt = io.BytesIO()
        with zipfile.ZipFile(rebuilt, "w") as archive:
            for n, b in members.items():
                archive.writestr(n, b + b" " if n == victim else b)
        damaged.write_bytes(rebuilt.getvalue())
        rows.first.get_by_role("button", name="Verify").click()
        page.wait_for_function(f"document.querySelector('{DIALOG} [role=status]').textContent.includes('damaged')")
        page.wait_for_function(f"document.querySelector('{DIALOG} tbody tr')?.textContent.includes('damaged')")
        check("a damaged backup: said, and the file named on the row",
              "damaged" in rows.first.inner_text() and victim in rows.first.inner_text(), rows.first.inner_text()[:300])

        # Delete (manual only), with a confirmation naming it.
        rows.first.get_by_role("button", name="Delete").click()
        confirm = page.locator("dialog[open]").last
        page.wait_for_function("document.activeElement.textContent === 'Cancel'")
        check("Delete asks first, naming the backup and its label, with Cancel focused",
              "placeholder label" in confirm.inner_text() and "Your worlds aren't touched" in confirm.inner_text())
        confirm.get_by_role("button", name="Delete").click()
        page.wait_for_function(f"document.querySelector('{DIALOG} [role=status]').textContent.includes('deleted')")
        check("...deleted, said, and gone from the list and the folder",
              not (backups_dir / name).exists() and dialog.locator(f'tr[data-name="{name}"]').count() == 0)
        made.remove(name)

        # The second location.
        dialog.get_by_role("button", name="Choose a folder…").click()
        field = dialog.get_by_label("Folder for a second copy")
        check("Choose a folder…: the field focused", page.evaluate("document.activeElement.id") == field.get_attribute("id"))
        field.fill(str(second / "missing"))
        field.press("Enter")
        page.wait_for_selector(f"{DIALOG} .bk-location .form-error:not(:empty)")
        check("a folder that doesn't exist is refused, said under the field, focus kept",
              dialog.locator(".bk-location .form-error").inner_text() == "That folder doesn't exist."
              and page.evaluate("document.activeElement.tagName") == "INPUT")
        dialog.get_by_label("Folder for a second copy").fill(str(second))
        dialog.get_by_role("button", name="Save").click()
        page.wait_for_function(f"document.querySelector('{DIALOG} .bk-location').textContent.includes('also copied to')")
        check("...a good folder is saved and shown", str(second) in dialog.locator(".bk-location").inner_text())
        page.get_by_label("Label").fill("with a second copy")
        top = rows.first.get_attribute("data-name")
        dialog.get_by_role("button", name="Back up now").click()
        page.wait_for_function(f"document.querySelector('{DIALOG} [role=status]').textContent.includes('Backup made')", timeout=120000)
        # The list redraws after the status: wait for the new backup's row on top.
        page.wait_for_function(f"document.querySelector('{DIALOG} tbody tr')?.dataset.name !== '{top}'", timeout=30000)
        name2 = rows.first.get_attribute("data-name")
        made.append(name2)
        check("a new backup is copied there too, byte for byte", (second / name2).read_bytes() == (backups_dir / name2).read_bytes())
        dialog.get_by_role("button", name="Change…").click()
        dialog.get_by_role("button", name="Stop copying").click()
        page.wait_for_function(f"document.querySelector('{DIALOG} .bk-location').textContent.includes('Optional')")
        check("Stop copying clears it", "Choose a folder…" in dialog.locator(".bk-location").inner_text())

        # Keyboard: every stop in the dialog shows focus; Escape returns to the menu button.
        page.get_by_label("Label").focus()
        stops, unringed = 0, []
        for _ in range(60):
            page.keyboard.press("Tab")
            info = page.evaluate("""() => { const el = document.activeElement; const s = getComputedStyle(el);
              return { inside: !!el.closest('dialog.bk-dialog'), ring: s.outlineStyle !== 'none' || s.boxShadow !== 'none', text: (el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 40) }; }""")
            if not info["inside"]:
                break  # past the last control: the native modal hands Tab to the browser
            stops += 1
            if not info["ring"]:
                unringed.append(info["text"])
            if info["text"] == "Close":
                break
        check(f"Tab through the dialog: every stop ringed ({stops} stops, all its controls)", stops >= 10 and not unringed, f"{stops} {unringed[:5]}")
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        check("Escape closes it, focus back on the world menu", page.evaluate("document.activeElement.id") == "world-menu")

        # A narrow window: the table stays inside the dialog.
        page.set_viewport_size({"width": 900, "height": 800})
        page.click("#world-menu")
        page.get_by_role("menuitem", name="Data and backups…").click()
        page.wait_for_selector(f"{DIALOG} .bk-table")
        check("at 900 px: no sideways page scroll", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        page.keyboard.press("Escape")

        errors = [e for e in errors if "status of 422" not in e]  # the folder refused on purpose
        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    for name in made:
        api.delete(f"/api/backups/{name}")
    (backups_dir / incomplete).unlink(missing_ok=True)
    shutil.rmtree(folder_copy, ignore_errors=True)
    shutil.rmtree(second, ignore_errors=True)
    api.put("/api/backups/settings", json={"second_location": ""})
    fixture_world.delete(api, world)
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
