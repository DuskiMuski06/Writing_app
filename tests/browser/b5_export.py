"""B5 in Edge: export and print. Export as Markdown… from the world menu and the
Data dialog (the zip it downloads, the hidden-cards option); Export as Markdown
for a card (with unsaved typing saved first), a plan and a language; Print… for a
card, a plan, a timeline and a dictionary (the page handed to the print dialog;
the dialog itself is replaced by a spy). Against the scratch server on 8765 (a
copy of the data; never the real one), in the frozen fixture world. Everything
it makes is removed at the end. Placeholder strings only.

Usage: b5_export.py <scratch dir>"""
import io
import sys
import zipfile
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402
from test_export import broken_links  # noqa: E402

BASE = "http://127.0.0.1:8765"
SCRATCH = Path(sys.argv[1])
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


card = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Exported",
                                    "sections": [{"heading": "One", "body": "placeholder text"}]}).json()["id"]
hidden = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Kept back"}).json()["id"]
api.patch(f"{W}/cards/{hidden}", json={"visible": False})
plan = api.post(f"{W}/documents", json={"kind": "plan", "title": "A plan"}).json()["id"]
chapter = api.post(f"{W}/documents/{plan}/chapters", json={"title": "One"}).json()["chapter_id"]
api.post(f"{W}/documents/{plan}/scenes", json={"chapter_id": chapter, "title": "A scene", "pov": card, "cards": [hidden]})
timeline = api.post(f"{W}/documents", json={"kind": "timeline", "title": "A timeline"}).json()["id"]
api.post(f"{W}/documents/{timeline}/entries", json={"title": "An entry", "card_id": card, "start": {"era": "year", "year": 3}})
lang = api.post(f"{W}/languages", data={"name": "Testlang", "script": "vellum"}).json()["id"]
api.post(f"{W}/languages/{lang}/words", json={"spelling": "zub", "senses": [{"definition": "placeholder"}]})
PANE = ".pane.is-active"
DIALOG = "dialog.ex-dialog"
SPY = """window.print = () => { try { window.top.__printed = [...(window.top.__printed || []),
  document.querySelector('.pr-page')?.innerText || '']; } catch (e) {} };"""

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900}, accept_downloads=True)
        context.add_init_script(SPY)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def zip_from(download):
            target = SCRATCH / "b5_downloads" / download.suggested_filename
            target.parent.mkdir(exist_ok=True)
            download.save_as(target)
            return zipfile.ZipFile(io.BytesIO(target.read_bytes())), download.suggested_filename

        def pane_menu(item):
            page.locator(f"{PANE} button[aria-label='More actions']").click()
            page.locator("[role=menu] [role=menuitem]", has_text=item).click()

        # --- the whole world ---
        page.click("#world-menu")
        page.get_by_role("menuitem", name="Export as Markdown…").click()
        page.wait_for_selector(DIALOG)
        dialog = page.locator(DIALOG)
        check("Export as Markdown… (world menu): this world ticked, hidden cards included, Export focused",
              dialog.get_by_label("Regression fixture").is_checked() and dialog.get_by_label("Include cards hidden from readers").is_checked()
              and page.evaluate("document.activeElement.textContent").strip() == "Export (.zip)")
        check("...names and contrast", not page.evaluate(UNNAMED, DIALOG) and not page.evaluate(CONTRAST, DIALOG),
              f"{page.evaluate(UNNAMED, DIALOG)} {page.evaluate(CONTRAST, DIALOG)}")
        with page.expect_download() as caught:
            dialog.get_by_role("button", name="Export (.zip)").click()
        archive, name = zip_from(caught.value)
        names = archive.namelist()
        check("...downloads a zip: a folder for the world, its cards, plan, timeline, dictionary, README and reference",
              name.startswith("Regression fixture Markdown") and {"Regression fixture/README.md", "Regression fixture/Reference.md",
                                                                   "Regression fixture/Cards/Exported.md", "Regression fixture/Cards/Kept back.md",
                                                                   "Regression fixture/Plans/A plan.md", "Regression fixture/Timelines/A timeline.md",
                                                                   "Regression fixture/Dictionaries/Testlang.md"} <= set(names), str(names[:12]))
        check("...every link in it resolves", broken_links(archive) == [], str(broken_links(archive)[:3]))
        page.wait_for_function(f"document.querySelector('{DIALOG} [role=status]').textContent.includes('Exported')", timeout=10000)
        check("...and it's announced in the dialog", "Exported Regression fixture" in dialog.locator("[role=status]").inner_text())
        dialog.get_by_label("Include cards hidden from readers").uncheck()
        check("...unticking says what's left out", "left out" in dialog.inner_text())
        with page.expect_download() as caught:
            dialog.get_by_role("button", name="Export (.zip)").click()
        archive, _ = zip_from(caught.value)
        everything = "\n".join(archive.read(n).decode("utf-8") for n in archive.namelist() if n.endswith(".md"))
        check("...without the hidden card, or any mention of it", "Kept back" not in everything
              and not [n for n in archive.namelist() if "Kept back" in n])
        page.keyboard.press("Escape")

        page.click("#world-menu")
        page.get_by_role("menuitem", name="Data and backups…").click()
        page.wait_for_selector("dialog.bk-dialog")
        page.locator("dialog.bk-dialog").get_by_role("button", name="Export as Markdown…").click()
        page.wait_for_selector(DIALOG)
        check("the Data dialog's Export as Markdown… opens the same dialog", page.locator(DIALOG).count() == 1)
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")

        # --- one card, with typing not saved yet ---
        page.evaluate(f"worldbuilder.workspace.open('card', '{card}', {{focus: true}})")
        page.wait_for_function(f"document.querySelector('{PANE} .card-title-text')?.textContent === 'Exported'")
        page.locator(f"{PANE} .section-body").first.click()
        page.keyboard.press("Control+End")
        page.keyboard.type(" typed-just-now")
        with page.expect_download() as caught:
            pane_menu("Export as Markdown")
        target = SCRATCH / "b5_downloads" / caught.value.suggested_filename
        caught.value.save_as(target)
        text = target.read_text(encoding="utf-8")
        check("a card's Export as Markdown: Exported.md, with the typing just done", caught.value.suggested_filename == "Exported.md"
              and "placeholder text typed-just-now" in text and text.startswith('---\nid: "'), text[:120])

        # --- printing ---
        def printed(menu_item, expect):
            before = len(page.evaluate("window.__printed || []"))
            pane_menu(menu_item)
            page.wait_for_function(f"(window.__printed || []).length > {before}", timeout=15000)
            got = page.evaluate("window.__printed.at(-1)")
            return expect in got, got

        ok, got = printed("Print…", "Exported")
        check("a card's Print… hands its printable page to the print dialog", ok and "placeholder text typed-just-now" in got, got[:120])
        frame = page.locator("iframe.print-frame")
        check("...from a frame the page can't see or reach", frame.count() == 1 and frame.get_attribute("aria-hidden") == "true"
              and frame.bounding_box()["width"] == 0)
        page.evaluate(f"worldbuilder.workspace.open('plan', '{plan}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .pl-board")
        ok, got = printed("Print…", "1.1 A scene")
        check("a plan's Print…: its outline", ok and "Exported" in got, got[:120])
        with page.expect_download() as caught:
            pane_menu("Export as Markdown")
        check("a plan's Export as Markdown", caught.value.suggested_filename == "A plan.md")
        page.evaluate(f"worldbuilder.workspace.open('timeline', '{timeline}', {{focus: true}})")
        page.wait_for_function("document.querySelector('.pane.is-active .tla-item, .pane.is-active .tl-list > *')", timeout=15000)
        ok, got = printed("Print…", "An entry")
        check("a timeline's Print…: as a list", ok and "Year 3" in got, got[:120])
        page.evaluate(f"worldbuilder.workspace.open('language', '{lang}', {{focus: true}})")
        page.wait_for_selector(f"{PANE} .lx-row-spelling, {PANE} .lx-spelling-text", timeout=15000)
        ok, got = printed("Print the dictionary…", "zub")
        check("a language's Print the dictionary…", ok, got[:120])
        with page.expect_download() as caught:
            pane_menu("Export as Markdown")
        check("a language's Export as Markdown", caught.value.suggested_filename == "Testlang.md")
        check("no page or console errors", not errors, "; ".join(errors[:5]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    for w in api.get("/api/trash/worlds").json()["worlds"]:
        if w["title"] == "Regression fixture":
            api.delete(f"/api/trash/worlds/{w['entry']}")
print(f"\n{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
