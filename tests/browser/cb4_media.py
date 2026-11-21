"""Card-blocks Phase 4 in Edge: media blocks and the asset browser (spec 12).
Scratch server on 8765; a throwaway world (fixture_world), deleted at the end.
Placeholder strings and generated pictures only.
    cb4_media.py <screenshot dir> [--styles]
Ember Tide throughout; --styles also checks contrast and screenshots the media
block and the asset browser in all six styles (once, for this new surface)."""
import base64
import io
import re
import sys
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
SHOTS = Path(sys.argv[1])
SHOTS.mkdir(parents=True, exist_ok=True)
ALL_STYLES = "--styles" in sys.argv
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world, _types = fixture_world.create(api)
W = f"/api/worlds/{world}"
PANE = ".pane.is-active"
STYLES = ["classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"]
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def png(colour, size=(60, 48)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def card(cid):
    return api.get(f"{W}/cards/{cid}").json()["card"]


def media_of(cid):
    return next((b for r in card(cid)["body"] for b in r["blocks"] if b["kind"] == "media"), None)


def upload(cid, data, name):
    answer = api.post(f"{W}/cards/{cid}/images", files={"file": (name, data, "image/png")})
    assert answer.status_code == 201, answer.text
    return answer.json()


mk = lambda title: api.post(f"{W}/cards", json={"type": "character", "title": title, "body": []}).json()["id"]  # noqa: E731
SOURCE = mk("Source zub")
TARGET = mk("Target plok")
OTHER = mk("Other vend")
PICS = [upload(SOURCE, png((200, 60, 40)), "zub.png"), upload(SOURCE, png((40, 90, 200)), "plok.png")]
api.patch(f"{W}/cards/{SOURCE}/images/{PICS[0]['id']}", json={"caption": "zub gallery"})

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 1000})
        context.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" and "409" not in m.text and "404" not in m.text else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_card(cid):
            page.evaluate(f"worldbuilder.workspace.open('card', '{cid}')")
            page.wait_for_selector(f"{PANE} .quick-add-bar")

        def saved(cid):
            page.wait_for_function(f"worldbuilder.store.sessions.get('{cid}').status === 'saved'", timeout=10000)

        def settle(cid, test, timeout=8000):
            """Wait until the server's copy of the card passes `test`."""
            end = page.evaluate("Date.now()") + timeout
            while True:
                data = card(cid)
                if test(data) or page.evaluate("Date.now()") > end:
                    return data
                page.wait_for_timeout(150)

        def menu_item(label):
            menu = page.locator(".pmenu-popover").last
            return menu.locator(".pmenu-item").filter(has=page.locator(".pmenu-label", has_text=re.compile(f"^{re.escape(label)}$")))

        def open_menu(bid):
            page.hover(f"{PANE} .block[data-id='{bid}']")
            page.locator(f"{PANE} .block[data-id='{bid}'] .block-more").click()
            page.wait_for_selector(".pmenu-popover")

        def columns(scope=PANE):
            return page.evaluate(f"getComputedStyle(document.querySelector(\"{scope} .blk-media-grid\")).gridTemplateColumns.split(' ').length")

        # --- the bar offers Media; a new one asks for pictures ---
        open_card(TARGET)
        names = [n.strip() for n in page.locator(f"{PANE} .quick-add-button:visible").all_inner_texts()]
        check("the bar offers Media after Text", names[1:3] == ["Text", "Media"], str(names))
        page.locator(f"{PANE} .quick-add-bar [data-kind='media']").click()
        saved(TARGET)
        block = media_of(TARGET)
        BID = block["id"]
        MB = f"{PANE} .block[data-id='{BID}']"
        check("Media adds an empty media block", block["data"] == {"images": [], "show_captions": True}, str(block["data"]))
        check("...focused on 'Click to add media'", page.evaluate("document.activeElement.classList.contains('blk-media-empty')")
              and "Click to add media" in page.locator(f"{MB} .blk-media-empty").inner_text())

        # --- the asset browser: this world, grouped by card, with a search ---
        page.keyboard.press("Enter")
        page.wait_for_selector(".asset-browser")
        tabs = page.locator(".asset-browser [role=tab]")
        check("the asset browser has This card and This world", tabs.all_inner_texts() == ["This card", "This world"], str(tabs.all_inner_texts()))
        check("...a card with no pictures starts on This world", tabs.nth(1).get_attribute("aria-selected") == "true"
              and page.evaluate("document.activeElement.getAttribute('role')") == "tab")
        page.wait_for_selector(".asset-browser .asset-group")
        groups = page.locator(".asset-browser .asset-card").all_text_contents()  # offscreen groups skip layout (content-visibility)
        check("...every card with pictures, by card", any("Source zub" in g for g in groups) and not any("Target plok" in g for g in groups)
              and page.locator(".asset-browser .asset-group").filter(has_text="Source zub").locator(".asset-tile").count() == 2, str(groups))
        page.fill(".asset-browser .asset-search", "nothing-like-it")
        check("...the search by card name hides the rest", page.locator(".asset-browser .asset-group:visible").count() == 0
              and page.locator(".asset-browser .asset-empty:visible").count() == 1)
        page.fill(".asset-browser .asset-search", "SOURCE ZUB")
        check("...and finds it, ignoring case", page.locator(".asset-browser .asset-group:visible").count() == 1)
        tabs.nth(1).focus()
        page.keyboard.press("ArrowLeft")
        check("arrow keys move between the tabs", tabs.nth(0).get_attribute("aria-selected") == "true"
              and "no images yet" in page.locator(".asset-browser .asset-panel:visible").inner_text())
        page.keyboard.press("ArrowRight")
        tiles = page.locator(".asset-browser .asset-panel:visible .asset-tile")
        tiles.nth(0).focus()
        page.keyboard.press("Space")
        check("Space picks a picture", tiles.nth(0).get_attribute("aria-pressed") == "true"
              and page.locator(".asset-browser .button.primary").inner_text() == "Add 1 image")
        tiles.nth(1).click()
        check("...several can be picked", page.locator(".asset-browser .button.primary").inner_text() == "Add 2 images")
        page.screenshot(path=str(SHOTS / "cb4-asset-browser.png"))
        page.locator(".asset-browser .button.primary").click()
        data = settle(TARGET, lambda c: len(c["images"]) == 2 and len((media_of(TARGET) or {}).get("data", {}).get("images", [])) == 2)
        ids = [i["id"] for i in data["images"]]
        block = media_of(TARGET)
        check("Add copies them onto this card, with ids of its own", len(ids) == 2 and not set(ids) & {p["id"] for p in PICS}, str(ids))
        check("...the block names this card's copies", [i["image_id"] for i in block["data"]["images"]] == ids, str(block["data"]))
        check("...the source card is unchanged", [i["id"] for i in card(SOURCE)["images"]] == [p["id"] for p in PICS])
        page.wait_for_selector(f"{MB} .blk-media-item img")
        check("two pictures draw in two columns", page.locator(f"{MB} .blk-media-item").count() == 2 and columns() == 2)
        check("...the gallery lists every picture the card holds", page.locator(f"{PANE} .gallery-item").count() == 2)
        page.wait_for_function(f"[...document.querySelectorAll(\"{MB} .blk-media-item img\")].every((i) => i.complete && i.naturalWidth > 0)")
        check("...their pictures load", True)

        # --- captions ---
        page.hover(f"{MB} .blk-media-item >> nth=0")
        page.locator(f"{MB} .blk-media-caption").first.click()
        page.keyboard.type("vend caption")
        saved(TARGET)
        check("a caption is typed in place and saved in the block", media_of(TARGET)["data"]["images"][0]["caption"] == "vend caption")
        check("...not in the gallery's caption", card(TARGET)["images"][0]["caption"] != "vend caption")
        open_menu(BID)
        check("the menu offers Hide captions", menu_item("Hide captions").count() == 1)
        menu_item("Hide captions").click()
        saved(TARGET)
        check("...which hides them", media_of(TARGET)["data"]["show_captions"] is False and page.locator(f"{MB} .blk-media-caption:visible").count() == 0)
        open_menu(BID)
        menu_item("Show captions").click()
        saved(TARGET)
        check("...and Show captions shows them again, text kept", media_of(TARGET)["data"]["show_captions"] is True
              and page.locator(f"{MB} .blk-media-caption").first.inner_text() == "vend caption")

        # --- opening a picture: the gallery's viewer ---
        page.locator(f"{MB} .blk-media-open").first.click()
        page.wait_for_selector("dialog.gallery-viewer[open]")
        check("a picture opens in the gallery's viewer, with the block's caption",
              page.locator("dialog.gallery-viewer .gallery-viewer-caption").inner_text() == "vend caption"
              and "Image 1 of 2" in page.locator("dialog.gallery-viewer h2").inner_text())
        page.keyboard.press("ArrowRight")
        check("...the arrows step through the block's pictures", "Image 2 of 2" in page.locator("dialog.gallery-viewer h2").inner_text())
        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        check("...Escape closes it, back on the picture last shown",
              page.evaluate(f"document.activeElement === document.querySelectorAll(\"{MB} .blk-media-open\")[1]"))

        # --- removing from the block keeps it on the card ---
        page.hover(f"{MB} .blk-media-item >> nth=1")
        page.locator(f"{MB} .blk-media-remove").nth(1).click()
        saved(TARGET)
        check("trash removes a picture from the block", [i["image_id"] for i in media_of(TARGET)["data"]["images"]] == ids[:1])
        check("...it stays on the card and in its gallery", [i["id"] for i in card(TARGET)["images"]] == ids
              and page.locator(f"{PANE} .gallery-item").count() == 2)
        check("...and says so, with Undo", "still in the card's images" in page.locator(".toast").last.inner_text()
              and "Undo" in page.locator(".toast").last.inner_text())
        page.keyboard.press("Alt+z")
        saved(TARGET)
        check("Undo puts it back", [i["image_id"] for i in media_of(TARGET)["data"]["images"]] == ids)

        # --- "+": This card first; pictures in the block can't be picked twice ---
        page.hover(MB)
        page.locator(f"{MB} .blk-media-add").click()
        page.wait_for_selector(".asset-browser .asset-tile")
        check("+ opens the browser on This card when the card has pictures", tabs.nth(0).get_attribute("aria-selected") == "true")
        check("...those in the block are marked and can't be picked", page.locator(".asset-browser .asset-tile[aria-disabled='true']").count() == 2
              and "In this block" in page.locator(".asset-browser .asset-tile").first.inner_text())
        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        check("...Escape closes it, back on +", page.evaluate("document.activeElement.classList.contains('blk-media-add')"))
        # The same source picture again: an identical file is on the card, so nothing is copied.
        page.locator(f"{MB} .blk-media-add").click()
        tabs.nth(1).click()
        page.wait_for_selector(".asset-browser .asset-group .asset-tile")
        page.locator(".asset-browser .asset-group").filter(has_text="Source zub").locator(".asset-tile").first.dblclick()
        page.wait_for_timeout(800)
        check("picking an identical picture again copies nothing and adds nothing",
              len(card(TARGET)["images"]) == 2 and len(media_of(TARGET)["data"]["images"]) == 2)

        # --- uploads: the browser's Upload, and a drop on the block ---
        page.locator(f"{MB} .blk-media-add").click()
        page.wait_for_selector(".asset-browser")
        page.locator(".asset-browser input[type=file]").set_input_files(files=[{"name": "vend.png", "mimeType": "image/png", "buffer": png((30, 160, 90))}])
        data = settle(TARGET, lambda c: len(c["images"]) == 3 and len((media_of(TARGET) or {})["data"]["images"]) == 3)
        saved(TARGET)
        check("Upload adds the file to the card and the block", len(data["images"]) == 3
              and media_of(TARGET)["data"]["images"][-1]["image_id"] == data["images"][-1]["id"])
        check("...three pictures draw in three columns in a wide block", columns() == 3)
        page.evaluate("""async ([sel, b64]) => {
          const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
          const dt = new DataTransfer();
          dt.items.add(new File([bytes], 'drop.png', { type: 'image/png' }));
          const el = document.querySelector(sel);
          el.dispatchEvent(new DragEvent('dragover', { dataTransfer: dt, bubbles: true, cancelable: true }));
          el.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
        }""", [f"{MB} .blk-media", base64.b64encode(png((220, 200, 40))).decode()])
        data = settle(TARGET, lambda c: len(c["images"]) == 4 and len((media_of(TARGET) or {})["data"]["images"]) == 4)
        saved(TARGET)
        check("dropping a file on the block uploads it into the block", len(data["images"]) == 4
              and len(media_of(TARGET)["data"]["images"]) == 4)
        page.screenshot(path=str(SHOTS / "cb4-media.png"), full_page=True)

        # --- a picture deleted from the gallery: drawn as missing; the card still saves ---
        gone = ids[1]
        entry = api.delete(f"{W}/cards/{TARGET}/images/{gone}").json()["trash"]
        page.evaluate(f"worldbuilder.store.refreshCard('{TARGET}')")
        page.wait_for_selector(f"{MB} .blk-media-item.is-missing")
        check("a picture deleted from the gallery shows as no longer on this card",
              "No longer on this card" in page.locator(f"{MB} .blk-media-item.is-missing").inner_text())
        page.locator(f"{MB} .blk-media-caption").first.click()
        page.keyboard.press("End")
        page.keyboard.type(" zub")
        saved(TARGET)
        check("...the card still saves with the block naming it", media_of(TARGET)["data"]["images"][0]["caption"] == "vend caption zub"
              and gone in [i["image_id"] for i in media_of(TARGET)["data"]["images"]])
        api.post(f"{W}/trash/{entry}/restore")
        page.evaluate(f"worldbuilder.store.refreshCard('{TARGET}')")
        page.wait_for_function(f"!document.querySelector(\"{MB} .blk-media-item.is-missing\")", timeout=5000)
        check("...and shows again once it's back from the trash", True)
        # The same through the gallery itself: Delete on its tile, then the toast's Undo.
        page.locator(f"{PANE} .gallery-item[data-image='{gone}'] .gallery-tile").focus()
        page.keyboard.press("Delete")
        page.wait_for_selector(f"{MB} .blk-media-item.is-missing")
        check("deleting a block's picture in the gallery shows it missing in the block, and offers Undo",
              gone not in [i["id"] for i in card(TARGET)["images"]] and "Undo" in page.locator(".toast").last.inner_text())
        page.keyboard.press("Alt+z")
        page.wait_for_function(f"!document.querySelector(\"{MB} .blk-media-item.is-missing\")", timeout=5000)
        data = card(TARGET)
        check("...Undo brings it back on the card and in the block, its caption kept",
              gone in [i["id"] for i in data["images"]] and gone in [i["image_id"] for i in media_of(TARGET)["data"]["images"]]
              and page.locator(f"{MB} .blk-media-item:not(.is-missing)").count() == 4)

        # --- copy and paste into another card: pictures copied in ---
        open_menu(BID)
        menu_item("Copy block").click()
        open_card(OTHER)
        page.locator(f"{PANE} .quick-add-bar .quick-add-button", has_text="Paste block").click()
        data = settle(OTHER, lambda c: len(c["images"]) == 4 and media_of(OTHER) is not None)
        saved(OTHER)
        pasted = media_of(OTHER)
        own = [i["id"] for i in data["images"]]
        check("pasting into another card copies its pictures onto that card", len(own) == 4
              and [i["image_id"] for i in pasted["data"]["images"]] == own and not set(own) & {i["id"] for i in card(TARGET)["images"]}, str(pasted["data"]))
        check("...captions come with it", pasted["data"]["images"][0]["caption"] == "vend caption zub")
        check("...the copied card is unchanged", len(card(TARGET)["images"]) == 4)
        page.wait_for_selector(f"{PANE} .block[data-id='{pasted['id']}'] .blk-media-item img")

        # --- Open in panel: the block alone, its pictures shown ---
        open_card(TARGET)
        open_menu(BID)
        menu_item("Open in panel").click()
        page.wait_for_selector(".pane .block-view .blk-media-item img")
        check("Open in panel shows the media block's pictures", page.locator(".pane .block-view .blk-media-item").count() == 4)
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")

        # --- accessibility ---
        open_card(TARGET)
        page.locator(f"{MB} .blk-media-open").first.focus()
        check("no unnamed controls in the media block", not page.evaluate(UNNAMED, MB), str(page.evaluate(UNNAMED, MB)))
        page.locator(f"{MB} .blk-media-add").click()
        page.wait_for_selector(".asset-browser .asset-tile")
        check("no unnamed controls in the asset browser", not page.evaluate(UNNAMED, ".asset-browser"), str(page.evaluate(UNNAMED, ".asset-browser")))
        page.keyboard.press("Escape")
        for style in (STYLES if ALL_STYLES else ["ember-tide"]):
            page.evaluate(f"document.documentElement.dataset.style = '{style}'; document.dispatchEvent(new CustomEvent('stylechange', {{ detail: {{ style: '{style}' }} }}))")
            page.wait_for_timeout(150)
            page.locator(f"{MB} .blk-media-open").first.focus()
            bad = page.evaluate(CONTRAST, MB)
            page.locator(f"{MB} .blk-media-add").click()
            page.wait_for_selector(".asset-browser .asset-tile")
            tabs.nth(1).click()
            page.wait_for_selector(".asset-browser .asset-group .asset-tile")
            page.locator(".asset-browser .asset-group").filter(has_text="Source zub").locator(".asset-tile").first.click()  # one picked
            bad += page.evaluate(CONTRAST, ".asset-browser")
            check(f"contrast of the media block and the asset browser in {style}", not bad, str(bad[:4]))
            if ALL_STYLES:
                page.screenshot(path=str(SHOTS / f"cb4-{style}.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)
        page.evaluate("document.documentElement.dataset.style = 'ember-tide'; document.dispatchEvent(new CustomEvent('stylechange', { detail: { style: 'ember-tide' } }))")

        # --- narrow: at most two columns ---
        page.evaluate(f"document.querySelector('{PANE} .card-body').style.width = '420px'")
        page.wait_for_timeout(300)
        check("a narrow block shows two columns at most", columns() == 2)
        page.screenshot(path=str(SHOTS / "cb4-narrow.png"))

        check("no page errors", not errors, str(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
