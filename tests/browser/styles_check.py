"""World styles in Edge: the picker, no flash, offline fonts, readable floating layers,
Folio's ruled lines. Scratch server on 8765, never the real data, in two throwaway
worlds of its own, deleted at the end.
Placeholder text only. Usage: styles_check.py [screenshot dir]"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402
from probes import CONTRAST  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
first = api.post("/api/worlds", json={"name": "Style check one"}).json()["id"]
second = api.post("/api/worlds", json={"name": "Style check two"}).json()["id"]
shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
results = []

STYLES = ("classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow")
FACES = ['400 1em "Crimson Pro"', '600 1em "Crimson Pro"', 'italic 400 1em "Crimson Pro"', "700 1em Syncopate",
         "400 1em Spectral", "600 1em Spectral", "italic 1em Spectral", "400 1em Barlow", "500 1em Barlow", "600 1em Barlow",
         '1em "IM Fell English"', 'italic 1em "IM Fell English"', '1em "IM Fell English SC"', '400 1em "EB Garamond"',
         '500 1em "EB Garamond"', '600 1em "EB Garamond"', 'italic 1em "EB Garamond"', '400 1em Alegreya', '600 1em Alegreya', 'italic 400 1em Alegreya',
         '400 1em "Nunito Sans"', '600 1em "Nunito Sans"', '700 1em "Nunito Sans"']


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def style(page):
    return page.evaluate("document.documentElement.dataset.style")


def open_world(page, world):
    page.goto(f"{BASE}/worlds/{world}")
    page.wait_for_function("window.worldbuilder")


body = "zub plok " * 60
card = api.post(f"/api/worlds/{first}/cards", json={
    "type": api.get(f"/api/worlds/{first}/card-types").json()[0]["id"], "title": "Stylecheck",
    "body": [fixture_world.text_row("Plok", body + "\n\n" + body)]}).json()

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")

        # --- the picker: live preview, Escape and Cancel revert, Save persists ---
        api.patch(f"/api/worlds/{first}", json={"style": "classic"})
        page = browser.new_page(viewport={"width": 1300, "height": 820}, reduced_motion="reduce")
        open_world(page, first)
        page.click("#open-settings")
        check("the Style field has six tiles", page.locator(".style-radio").count() == 6)
        page.focus(".style-radio:checked")
        seen = []
        for _ in range(5):
            page.keyboard.press("ArrowRight")
            seen.append(style(page))
        check("arrow keys preview each style live", seen == ["ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"], seen)
        if shots:
            page.screenshot(path=str(shots / "picker-folio.png"))
        page.keyboard.press("Escape")
        # The dialog's close event comes a moment after the key.
        restored = page.wait_for_function("document.documentElement.dataset.style === 'classic'", timeout=2000) is not None
        check("Escape restores the saved style", restored)
        page.click("#open-settings")
        page.click(".style-tile:has([value=mirage-dusk])")
        page.click(".dialog .button.ghost:text('Cancel')")
        check("Cancel restores the saved style", style(page) == "classic")
        page.click("#open-settings")
        page.click(".style-tile:has([value=ember-tide])")
        page.click(".dialog button[type=submit]")
        page.wait_for_timeout(400)
        check("Save keeps it and announces", style(page) == "ember-tide"
              and page.text_content("#announcer") == "World settings saved.")
        page.reload()
        page.wait_for_function("window.worldbuilder")
        check("it persists across a reload", style(page) == "ember-tide")
        page.close()

        # --- two worlds, two styles, no flash: the style is in the server's HTML ---
        api.patch(f"/api/worlds/{first}", json={"style": "weathered-folio"})
        api.patch(f"/api/worlds/{second}", json={"style": "mirage-dusk"})
        quiet = browser.new_page(java_script_enabled=False)
        for world, want, page_bg in ((first, "weathered-folio", "rgb(200, 173, 127)"), (second, "mirage-dusk", "rgb(60, 32, 14)")):
            quiet.goto(f"{BASE}/worlds/{world}")
            got = quiet.evaluate("[document.documentElement.dataset.style, getComputedStyle(document.body).backgroundColor]")
            check(f"{want} world opens in its style before any script runs", got == [want, page_bg], got)
        quiet.close()

        # --- fonts load with every outside request blocked ---
        page = browser.new_page()
        outside = []
        page.route("**/*", lambda r: (outside.append(r.request.url), r.abort()) if "127.0.0.1" not in r.request.url else r.continue_())
        open_world(page, second)
        for s in STYLES[1:]:
            page.evaluate(f"document.documentElement.dataset.style = {s!r}")
            missing = page.evaluate("""async (faces) => { const out = [];
              for (const f of faces) if (!(await document.fonts.load(f, 'Ab')).length) out.push(f); return out; }""", FACES)
            check(f"{s}: all {len(FACES)} font faces load locally", not missing, missing)
        check("nothing was requested from outside", not outside, outside)
        page.close()

        # --- menus and dialogs readable on the glass styles ---
        page = browser.new_page(viewport={"width": 1300, "height": 820})
        for s in ("ember-tide", "mirage-dusk", "clearing", "firefly-hollow"):
            api.patch(f"/api/worlds/{second}", json={"style": s})
            open_world(page, second)
            page.click(".world-menu-button")
            menu = page.evaluate(CONTRAST, ".menu")
            page.keyboard.press("Escape")
            page.click("#open-settings")
            dialog = page.evaluate(CONTRAST, ".dialog")
            check(f"{s}: menu and dialog text reach their contrast", not menu and not dialog, menu + dialog)
            page.keyboard.press("Escape")
        page.close()

        # --- Folio: body text on its ruled lines ---
        page = browser.new_page(viewport={"width": 1300, "height": 900})
        open_world(page, first)  # weathered-folio
        page.evaluate(f"worldbuilder.workspace.open('card', {card['id']!r}, {{focus: false}})")
        page.wait_for_selector(".card-view .section-body")
        page.wait_for_timeout(500)
        ruled = page.evaluate("""() => { const el = document.querySelector('.card-view .section-body'); const s = getComputedStyle(el);
          return { lh: parseFloat(s.lineHeight), size: parseFloat(s.fontSize), image: s.backgroundImage }; }""")
        check("Folio: the rule's period is the body line height (1.8em)",
              abs(ruled["lh"] - 1.8 * ruled["size"]) < 0.5 and "repeating-linear-gradient" in ruled["image"], ruled)
        lines = page.evaluate("""() => { const el = document.querySelector('.card-view .section-body');
          const top = el.getBoundingClientRect().top + parseFloat(getComputedStyle(el).paddingTop);
          const lh = parseFloat(getComputedStyle(el).lineHeight);
          const r = document.createRange(); r.selectNodeContents(el);
          const rows = [...new Set([...r.getClientRects()].map((b) => Math.round(b.bottom)))].sort((a, b) => a - b);
          // Where each line's glyphs end against the rule drawn at the bottom of its line box.
          return rows.map((bottom) => { const k = Math.ceil((bottom - top) / lh); return +(top + k * lh - 1 - bottom).toFixed(1); }); }""")
        steady = len(lines) > 3 and max(lines) - min(lines) < 1.5 and all(0 <= gap < 8 for gap in lines)
        check(f"Folio: every line sits the same small distance above its rule ({len(lines)} lines)", steady, lines[:6])
        if shots:
            page.locator(".card-view .section-body").screenshot(path=str(shots / "folio-ruled.png"))
        page.close()
        browser.close()
finally:
    api.delete(f"/api/worlds/{first}")
    api.delete(f"/api/worlds/{second}")
print(f"{sum(results)}/{len(results)} passed")
