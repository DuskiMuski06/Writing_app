"""P1 in Edge: a card's images. Adding, captions in place (saved beside typing in a
section, one over the limit refused and kept), Alt+Left and Alt+Right only on a
tile (blocking the browser's Back there), the options menu by keyboard, the larger
view, delete with Undo, the Trash view, dragging, version history, a printed card,
a missing file, a hidden card, and names and contrast in all four styles. Against
the scratch server on 8765 (never the real data), in the frozen fixture world.
Everything it makes is removed at the end. Placeholder strings only.

Usage: p1_gallery.py [folder for screenshots]"""
import io
import sys
import time
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
api.patch(W, json={"style": "ember-tide"})
results = []
PANE = ".pane.is-active"
GALLERY = f"{PANE} .gallery"
TILES = f"{GALLERY} .gallery-item"


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def png(colour, size=(240, 300)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


card = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": "Pictured",
                                    "body": [fixture_world.text_row("One", "placeholder")]}).json()["id"]
URL = f"{W}/cards/{card}"


def now():
    return api.get(URL).json()["card"]


def order():
    return [i["original_name"] for i in now()["images"]]


def caption(name):
    return next(i["caption"] for i in now()["images"] if i["original_name"] == name)


def hero():
    held = now()
    return next((i["original_name"] for i in held["images"] if i["id"] == held["hero_image"]), "")


def wait_until(test, limit=5):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.05)
    return False


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        # A page before the app, so a Back would leave it and show in the URL. Headless
        # Edge doesn't go Back on Alt+Left, so the check that counts below is that the
        # key's default is prevented; a real Back was tried once in a visible window (§17).
        page.goto(f"{BASE}/static/css/print.css")
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        app_url = page.url

        def open_card():
            page.evaluate(f"worldbuilder.workspace.open('card', '{card}', {{focus: true}})")
            page.wait_for_function(f"document.querySelector('{PANE} .card-title-text')?.textContent === 'Pictured'")

        def said(text, limit=3000):
            page.wait_for_function("t => document.getElementById('announcer').textContent.includes(t)", arg=text, timeout=limit)
            return True

        tile = lambda n: page.locator(f"{TILES}:nth-child({n}) .gallery-tile")  # noqa: E731
        field = lambda n: page.locator(f"{TILES}:nth-child({n}) .gallery-caption")  # noqa: E731
        names = lambda: page.evaluate(f"[...document.querySelectorAll('{TILES} .gallery-tile')].map(t => t.getAttribute('aria-label'))")  # noqa: E731

        # --- a card with no images: only the button ---
        open_card()
        check("no images: Add images and no list or heading", page.locator(f"{GALLERY} .gallery-add").is_visible()
              and page.locator(TILES).count() == 0 and not page.locator(f"{GALLERY} h3").is_visible())

        # --- adding: several at once, a bad one named, the first becomes the main image ---
        page.locator(f"{GALLERY} input[type=file]").set_input_files([
            {"name": "red.png", "mimeType": "image/png", "buffer": png("#882222")},
            {"name": "green.png", "mimeType": "image/png", "buffer": png("#228822")},
            {"name": "bad.png", "mimeType": "image/png", "buffer": b"not a picture"},
            {"name": "blue.png", "mimeType": "image/png", "buffer": png("#222288")},
        ])
        page.wait_for_function(f"document.querySelectorAll('{TILES}').length === 3")
        check("three added in order", order() == ["red.png", "green.png", "blue.png"], order())
        check("...announced in words", said("3 images added."))
        toast = page.locator(".toast").last
        check("...the unreadable one named, not lost silently", "bad.png" in toast.inner_text(), toast.inner_text())
        errors[:] = [e for e in errors if "422" not in e]  # the browser logs that refusal; it was asked for
        check("the first is the main image, in the hero slot and marked on its tile",
              hero() == "red.png" and page.locator(f"{PANE} button.card-image img").count() == 1
              and page.locator(f"{TILES}:nth-child(1) .gallery-main").is_visible()
              and not page.locator(f"{TILES}:nth-child(2) .gallery-main").is_visible())
        check("heading counts them", page.locator(f"{GALLERY} h3").inner_text().lower() == "images (3)")
        check("thumbnails are loaded", wait_until(lambda: page.evaluate(
            f"[...document.querySelectorAll('{TILES} img')].every(i => i.complete && i.naturalWidth > 0)")))
        check("each tile says its place in words", names()[0] == "Image 1 of 3, main image: red.png" and names()[2] == "Image 3 of 3: blue.png", names())

        # --- captions, in place ---
        field(1).click()
        page.keyboard.type("first placeholder")
        check("a caption autosaves while typing", wait_until(lambda: caption("red.png") == "first placeholder"), caption("red.png"))
        check("...focus and caret stay in the field", page.evaluate("document.activeElement.classList.contains('gallery-caption')"))
        page.keyboard.type(" more")
        page.keyboard.press("Enter")
        check("Enter saves and adds no line", wait_until(lambda: caption("red.png") == "first placeholder more") and "\n" not in field(1).input_value())
        check("...announced", said("Caption saved."))
        check("the tile's name follows", wait_until(lambda: "first placeholder more" in names()[0]), names()[0])

        # --- beside typing in a section: neither loses, no conflict ---
        body = page.locator(f"{PANE} .section-body").first
        field(2).click()
        page.keyboard.type("second placeholder")
        body.click()  # blur saves the caption at once, while the section's edit starts
        page.keyboard.press("Control+End")
        page.keyboard.type(" typed beside")
        field(3).click()
        page.keyboard.type("third placeholder")
        check("section text and captions all saved", wait_until(lambda: (lambda c: fixture_world.texts(c)[0][1] == "placeholder typed beside"
              and c["images"][1]["caption"] == "second placeholder" and c["images"][2]["caption"] == "third placeholder")(now()), 6), fixture_world.texts(now())[0][1])
        page.locator(f"{PANE} .card-title-text").click()
        check("...with no conflict shown", wait_until(lambda: page.evaluate(f"worldbuilder.store.sessions.get('{card}').status") in ("saved", "idle", "clean"))
              and page.evaluate(f"worldbuilder.store.sessions.get('{card}').status") != "conflict")

        # --- over the limit: refused, kept, said ---
        long_text = "x" * 301
        field(3).fill(long_text)
        error = page.locator(f"{TILES}:nth-child(3) .gallery-error")
        check("over 300 characters: a message in words", "up to 300" in error.inner_text() and "301" in error.inner_text() and "still here" in error.inner_text(), error.inner_text())
        check("...an alert, and the field marked invalid", error.get_attribute("role") == "alert" and field(3).get_attribute("aria-invalid") == "true")
        field(3).blur()
        time.sleep(1)
        check("...the text stays in the field, whole", field(3).input_value() == long_text)
        check("...and nothing was saved or cut", caption("blue.png") == "third placeholder", caption("blue.png"))
        field(3).fill("third placeholder again")
        check("shortening clears the message and saves", wait_until(lambda: caption("blue.png") == "third placeholder again") and error.inner_text() == "" and field(3).get_attribute("aria-invalid") is None)

        # --- Alt+Left and Alt+Right: only on a tile, and Back blocked there ---
        page.evaluate("""() => {
          window.__keys = [];
          const wanted = (e) => e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight');
          // Read after every handler has run. A tile's handler stops the event going
          // further, so a listener at the end of the path wouldn't see it there.
          window.addEventListener('keydown', (e) => {
            if (!wanted(e)) return;
            const seen = { key: e.key, target: e.target.className };
            window.__keys.push(seen);
            e.__seen = seen;
            setTimeout(() => { seen.prevented ??= e.defaultPrevented; }, 0);
          }, true);
          window.addEventListener('keydown', (e) => {
            if (!wanted(e)) return;
            e.__seen.prevented = e.defaultPrevented;  // what the app did, before the guard below
            if (window.__guard) e.preventDefault();   // keeps the checks elsewhere on this page
          });
        }""")
        keys = lambda: page.evaluate("new Promise(r => setTimeout(() => r(window.__keys.splice(0)), 20))")  # noqa: E731
        field(1).blur()
        before = order()
        history_length = page.evaluate("history.length")

        # Elsewhere: not acted on, not blocked (guarded here so the page stays).
        page.evaluate("window.__guard = true")
        for where, loc in (("a caption", field(2)), ("a section", page.locator(f"{PANE} .section-body").first),
                           ("the title", page.locator(f"{PANE} .card-title-text")), ("the options button", page.locator(f"{TILES}:nth-child(1) .gallery-more"))):
            loc.focus()
            page.keyboard.press("Alt+ArrowRight")
            page.keyboard.press("Alt+ArrowLeft")
            seen = keys()
            time.sleep(0.15)
            check(f"Alt+arrows in {where}: nothing moves, the browser's key isn't blocked",
                  order() == before and len(seen) == 2 and not any(k["prevented"] for k in seen), f"{order()} {seen}")
        page.evaluate("document.activeElement.blur()")
        page.keyboard.press("Alt+ArrowRight")
        seen = keys()
        check("with nothing focused: nothing moves, not blocked", order() == before and not any(k["prevented"] for k in seen), seen)
        page.evaluate("window.__guard = false")

        # On a tile: unguarded, so a real Back would leave the app.
        tile(1).focus()
        page.keyboard.press("Alt+ArrowRight")
        check("Alt+Right on a tile moves it", wait_until(lambda: order() == ["green.png", "red.png", "blue.png"]), order())
        seen = keys()
        check("...and blocks the browser's key", [k["prevented"] for k in seen] == [True], seen)
        check("...focus stays on the moved tile", page.evaluate("document.activeElement.getAttribute('aria-label')").startswith("Image 2 of 3, main image"))
        check("...announced with its position", said("Moved to position 2 of 3."))
        page.keyboard.press("Alt+ArrowLeft")
        check("Alt+Left moves it back", wait_until(lambda: order() == ["red.png", "green.png", "blue.png"]), order())
        check("...blocked too", [k["prevented"] for k in keys()] == [True])
        page.keyboard.press("Alt+ArrowLeft")
        check("at the first place: nothing moves, said in words", said("already the first image") and order() == ["red.png", "green.png", "blue.png"])
        check("...and Back is still blocked at the ends", [k["prevented"] for k in keys()] == [True])
        time.sleep(0.3)
        check("the page never left", page.url == app_url and page.evaluate("history.length") == history_length, page.url)
        page.keyboard.press("Alt+ArrowRight")
        page.keyboard.press("Alt+ArrowRight")
        check("two quick presses both count", wait_until(lambda: order() == ["green.png", "blue.png", "red.png"]), order())
        keys()
        page.keyboard.press("Alt+ArrowLeft")
        page.keyboard.press("Alt+ArrowLeft")
        wait_until(lambda: order()[0] == "red.png")
        keys()

        # --- the options menu, by keyboard ---
        tile(2).focus()
        page.keyboard.press("Shift+F10")
        menu = page.locator("[role=menu]")
        check("Shift+F10 on a tile opens its options, with a name", menu.is_visible() and menu.get_attribute("aria-label") == "Options for image 2")
        page.keyboard.press("Escape")
        page.locator(f"{TILES}:nth-child(2) .gallery-more").focus()
        page.keyboard.press("Enter")
        menu.locator("[role=menuitem]", has_text="Set as main image").click()
        check("Set as main image", wait_until(lambda: hero() == "green.png") and page.locator(f"{TILES}:nth-child(2) .gallery-main").is_visible())
        check("...announced", said("Image 2 is now the main image."))
        check("...the hero slot follows", page.wait_for_function(
            "id => document.querySelector('.pane.is-active button.card-image img')?.src.includes(id)", arg=now()["hero_image"]) is not None)
        page.locator(f"{TILES}:nth-child(2) .gallery-more").click()
        check("the main image's menu says so, disabled", menu.locator("[role=menuitem]", has_text="This is the main image").is_disabled())
        page.keyboard.press("Escape")
        page.locator(f"{TILES}:nth-child(1) .gallery-more").click()
        check("the first image can't move earlier", menu.locator("[role=menuitem]", has_text="Move earlier").is_disabled())
        menu.locator("[role=menuitem]", has_text="Move later").click()
        check("Move later from the menu", wait_until(lambda: order() == ["green.png", "red.png", "blue.png"]), order())
        page.locator(f"{TILES}:nth-child(2) .gallery-more").click()
        menu.locator("[role=menuitem]", has_text="Move earlier").click()
        wait_until(lambda: order()[0] == "red.png")
        api.put(f"{URL}/hero", json={"image_id": now()["images"][0]["id"]})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_card()
        page.wait_for_selector(TILES)

        # --- the larger view ---
        tile(2).focus()
        page.keyboard.press("Enter")
        viewer = page.locator("dialog.gallery-viewer")
        viewer.wait_for()
        picture = viewer.locator("img.gallery-viewer-image")
        check("Enter opens the larger view, the original file", wait_until(lambda: picture.evaluate("i => i.complete && i.naturalWidth === 240"))
              and "thumb" not in picture.get_attribute("src"))
        check("...its place and caption in words", viewer.locator("h2").inner_text().lower() == "image 2 of 3"
              and viewer.locator(".gallery-viewer-caption").inner_text() == "second placeholder" and picture.get_attribute("alt") == "second placeholder")
        page.keyboard.press("ArrowRight")
        check("Right goes to the next, announced", viewer.locator("h2").inner_text().lower() == "image 3 of 3" and said("Image 3 of 3. third placeholder again"))
        check("...Next is off at the end and focus stays in the dialog", viewer.get_by_role("button", name="Next").is_disabled()
              and page.evaluate("document.activeElement.closest('dialog') !== null"))
        page.keyboard.press("Alt+ArrowLeft")
        time.sleep(0.2)
        check("Alt+Left does nothing in the larger view", viewer.locator("h2").inner_text().lower() == "image 3 of 3" and order() == ["red.png", "green.png", "blue.png"])
        page.keyboard.press("Escape")
        viewer.wait_for(state="detached")
        check("Escape closes, back on the tile last shown", page.wait_for_function(
            "document.activeElement.getAttribute('aria-label')?.startsWith('Image 3 of 3')") is not None)

        # --- deleting: Delete key, Undo by Alt+Z, focus to what takes its place ---
        tile(2).focus()
        page.keyboard.press("Delete")
        check("Delete takes the image off the card", wait_until(lambda: order() == ["red.png", "blue.png"]), order())
        check("...focus goes to what took its place", page.wait_for_function("document.activeElement.getAttribute('aria-label')?.startsWith('Image 2 of 2')") is not None)
        page.wait_for_selector(".toast:has-text('Image deleted.')")
        check("...the toast offers Undo and Alt+Z", "Alt+Z" in page.locator(".toast", has_text="Image deleted.").last.inner_text())
        trash = api.get(f"{W}/trash").json()["items"]
        check("...it's in the trash with the retention every entry has", len(trash) == 1 and trash[0]["kind"] == "image" and trash[0]["card_title"] == "Pictured")
        page.keyboard.press("Alt+z")
        check("Alt+Z puts it back at its place, with its caption", wait_until(lambda: order() == ["red.png", "green.png", "blue.png"]) and caption("green.png") == "second placeholder", order())
        check("...its tile is shown and focused", page.wait_for_function(
            "document.activeElement.getAttribute('aria-label')?.startsWith('Image 2 of 3: second placeholder')") is not None)

        # The main image: the hero slot empties, Undo by the toast's button fills it.
        tile(1).focus()
        page.keyboard.press("Delete")
        check("deleting the main image empties the hero slot", wait_until(lambda: hero() == "") and page.wait_for_selector(f"{PANE} button.card-image.is-empty") is not None)
        page.locator(".toast", has_text="Image deleted.").last.get_by_role("button", name="Undo").click()
        check("Undo brings it back as the main image", wait_until(lambda: hero() == "red.png") and page.wait_for_selector(f"{PANE} button.card-image:not(.is-empty)") is not None)
        page.wait_for_function(f"document.querySelectorAll('{TILES}').length === 3")

        # --- the Trash view ---
        tile(3).focus()
        page.keyboard.press("Delete")
        wait_until(lambda: len(order()) == 2)
        page.evaluate("document.querySelector('.toast')?.remove()")
        page.evaluate("import('/static/js/trash.js').then(m => m.openTrash({ store: worldbuilder.store, open: (k, i, o) => worldbuilder.workspace.open(k, i, { focus: true, ...o }), notify: () => {} }))")
        row = page.locator("dialog.tr-dialog tbody tr", has_text="third placeholder again")
        row.wait_for()
        check("Trash… lists it as an image, from its card", "Image from “Pictured”" in row.inner_text(), row.inner_text())
        check("...names and contrast", not page.evaluate(UNNAMED, "dialog.tr-dialog") and not page.evaluate(CONTRAST, "dialog.tr-dialog"))
        row.get_by_role("button", name="Restore third placeholder again").click()
        check("Restore from Trash… puts it back", wait_until(lambda: order() == ["red.png", "green.png", "blue.png"]), order())
        page.wait_for_selector("dialog.tr-dialog", state="detached")
        page.wait_for_function(f"document.querySelectorAll('{TILES}').length === 3")

        # --- dragging ---
        def centre(n):
            box = tile(n).bounding_box()
            return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

        tile(1).scroll_into_view_if_needed()
        x, y = centre(1)
        tx, ty = centre(3)
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(tx + 30, ty, steps=6)
        marker = page.evaluate(f"document.querySelector('{TILES}:nth-child(3)').classList.contains('is-drop-after')")
        ghost = page.locator(".gallery-ghost").count()
        page.keyboard.press("Escape")
        page.mouse.up()
        check("a drag shows a ghost and a marker; Escape cancels it", marker and ghost == 1 and page.locator(".gallery-ghost").count() == 0 and order() == ["red.png", "green.png", "blue.png"], f"{marker} {ghost}")
        check("...and the press doesn't open the larger view", page.locator("dialog.gallery-viewer").count() == 0)
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(tx + 30, ty, steps=6)
        page.mouse.up()
        check("dropped after the last: saved in that order", wait_until(lambda: order() == ["green.png", "blue.png", "red.png"]), order())
        check("...not opened, announced", page.locator("dialog.gallery-viewer").count() == 0 and said("Moved to position 3 of 3."))
        check("...the tiles follow", "second placeholder" in names()[0])

        # --- version history: captions, order and hero, a trashed image back, one gone named ---
        ids = {i["original_name"]: i["id"] for i in now()["images"]}
        api.put(f"{URL}/images/order", json={"ids": [ids["red.png"], ids["green.png"], ids["blue.png"]]})
        api.patch(f"{URL}/images/{ids['red.png']}", json={"caption": "older words"})
        api.delete(f"{URL}/images/{ids['blue.png']}")   # keeps a version naming all three, with "older words"
        api.post(f"{W}/trash/{api.get(f'{W}/trash').json()['items'][0]['entry']}/restore")
        api.patch(f"{URL}/images/{ids['red.png']}", json={"caption": "newer words"})
        gone = api.delete(f"{URL}/images/{ids['green.png']}").json()["trash"]
        api.delete(f"{URL}/images/{ids['blue.png']}")
        api.delete(f"{W}/trash/{gone}")
        versions = api.get(f"{W}/history/card/{card}").json()["versions"]
        named = next(v for v in versions if (lambda d: len(d["images"]) == 3 and d["images"][0]["caption"] == "older words")(api.get(f"{W}/history/card/{card}/{v['name']}").json()["version"]))
        page.reload()
        page.wait_for_selector(".doc-group")
        open_card()
        page.locator(f"{PANE} button[aria-label='More actions']").click()
        page.locator("[role=menu] [role=menuitem]", has_text="Version history").click()
        dialog = page.locator("dialog.hs-dialog")
        dialog.wait_for()
        check("History says what's kept of images", "captions, order and main image" in dialog.inner_text())
        dialog.locator(f".hs-option[data-name='{named['name']}']").click()
        page.wait_for_function("document.querySelector('dialog.hs-dialog .hs-panel')?.textContent.includes('older words')")
        panel = dialog.locator(".hs-panel").inner_text()
        check("Changes lists the caption, the image gone and its order", "older words" in panel and "newer words" in panel and "Order of images" in panel, panel[:300])
        check("...names and contrast", not page.evaluate(UNNAMED, "dialog.hs-dialog") and not page.evaluate(CONTRAST, "dialog.hs-dialog"))
        dialog.get_by_role("button", name="Restore this version…").click()
        page.locator("dialog.dialog:not(.hs-dialog)").last.get_by_role("button", name="Restore", exact=True).click()
        check("Restore: the caption and the trashed image are back, the purged one left out",
              wait_until(lambda: order() == ["red.png", "blue.png"] and caption("red.png") == "older words"), order())
        page.wait_for_selector(".toast:has-text('removed from the trash for good')")
        check("...the one removed for good is named", "second placeholder" in page.locator(".toast", has_text="for good").last.inner_text())
        dialog.locator("button.dialog-close").click()
        check("...the gallery follows", page.wait_for_function(f"document.querySelectorAll('{TILES}').length === 2") is not None
              and wait_until(lambda: field(1).input_value() == "older words"))

        # --- a printed card ---
        printed = context.new_page()
        printed.goto(f"{BASE}/worlds/{world}/print/card/{card}")
        figures = printed.locator(".pr-figure")
        check("a printed card shows each image with its caption", figures.count() == 2
              and printed.locator(".pr-figure figcaption").all_inner_texts() == ["older words", "third placeholder again"], printed.locator(".pr-figure figcaption").all_inner_texts())
        check("...the files load, ink on white", wait_until(lambda: printed.evaluate("[...document.images].every(i => i.complete && i.naturalWidth > 0)"))
              and not printed.evaluate(CONTRAST))
        printed.close()

        # --- a missing file: said in words, and it can still be deleted ---
        lost = now()["images"][1]["id"]
        page.route(f"**/images/{lost}*", lambda route: route.abort())
        page.reload()
        page.wait_for_selector(".doc-group")
        open_card()
        check("a missing file: the tile says so", page.wait_for_selector(f"{TILES}:nth-child(2) .gallery-tile.is-missing", timeout=8000) is not None
              and "File missing" in tile(2).inner_text() and "its file is missing" in tile(2).get_attribute("aria-label"))
        tile(2).focus()
        page.keyboard.press("Enter")
        viewer.wait_for()
        check("...the larger view says so too", page.wait_for_selector("dialog.gallery-viewer p:has-text('file is missing'):visible") is not None)
        page.keyboard.press("Escape")
        viewer.wait_for(state="detached")
        page.unroute(f"**/images/{lost}*")
        errors[:] = [e for e in errors if "ERR_FAILED" not in e]

        # --- a hidden card: the gallery is the writer's as ever ---
        page.locator(f"{PANE} .card-meta button[aria-pressed]").click()
        wait_until(lambda: now()["visible"] is False)
        field(1).click()
        page.keyboard.type(" hidden")
        check("on a card hidden from readers the gallery works as on any other", wait_until(lambda: caption("red.png") == "older words hidden") and page.locator(TILES).count() == 2)
        page.locator(f"{PANE} .card-meta button[aria-pressed]").click()
        wait_until(lambda: now()["visible"] is True)

        # --- in a narrow pane, no overflow ---
        page.set_viewport_size({"width": 620, "height": 800})
        check("a narrow window: the tiles fit", page.evaluate(f"(() => {{ const g = document.querySelector('{GALLERY}'); return g.scrollWidth <= g.clientWidth + 1; }})()"))
        page.set_viewport_size({"width": 1400, "height": 900})

        # --- the four styles, once: names and contrast, with the message and the views open ---
        faults = []
        for style in ("classic", "ember-tide", "mirage-dusk", "weathered-folio"):
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_card()
            page.wait_for_selector(TILES)
            field(2).fill("y" * 301)
            page.locator(f"{GALLERY}").scroll_into_view_if_needed()
            found = page.evaluate(UNNAMED, GALLERY) + page.evaluate(CONTRAST, GALLERY)
            if page.evaluate("document.documentElement.dataset.style") != style or not page.locator(f"{TILES}:nth-child(2) .gallery-error").is_visible():
                found.append("style or message not shown")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"p1_gallery_{style}.png"))
            field(2).fill("third placeholder again")
            wait_until(lambda: caption("blue.png") == "third placeholder again")
            tile(1).focus()
            page.keyboard.press("Enter")
            viewer.wait_for()
            found += page.evaluate(UNNAMED, "dialog.gallery-viewer") + page.evaluate(CONTRAST, "dialog.gallery-viewer")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"p1_viewer_{style}.png"))
            page.keyboard.press("Escape")
            viewer.wait_for(state="detached")
            page.locator(f"{TILES}:nth-child(1) .gallery-more").click()
            found += page.evaluate(UNNAMED, "[role=menu]") + page.evaluate(CONTRAST, "[role=menu]")
            page.keyboard.press("Escape")
            faults += [f"{style}: {f}" for f in found]
        check("all four styles: names and contrast in the gallery (message showing), the larger view and the menu", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
