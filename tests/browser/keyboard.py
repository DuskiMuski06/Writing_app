"""Keyboard-only sweep of the dictionary: Tab through the create form, a language
with a word open, and its settings. Every stop must be visible, show a focus
indicator (an outline or ring on the element or, for controls drawn by a
container, on that container), and Tab must keep moving forward. Also checks
names and contrast on each surface. Scratch server on 8765; placeholder strings.
Usage: keyboard.py <scratch dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

scratch = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))
from probes import CONTRAST, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE)
world = api.post("/api/worlds", json={"name": "Keyboard sweep"}).json()["id"]
W = f"/api/worlds/{world}"
lang = api.post(f"{W}/languages", data={"name": "Testlang", "script": "vellum"}).json()
word = api.post(f"{W}/languages/{lang['id']}/words", json={
    "spelling": "zub", "pronunciation": "zz", "part_of_speech": "noun",
    "senses": [{"definition": "one", "example": "eg", "subsenses": [{"definition": "inner"}]}, {"definition": "two"}],
    "sections": [{"heading": "Notes", "body": "text"}]}).json()["word"]
other = api.post(f"{W}/languages/{lang['id']}/words", json={"spelling": "plok"}).json()["word"]
api.post(f"{W}/languages/{lang['id']}/words/{word['id']}/relations", json={"type": "related_to", "target_word_id": other["id"]})
api.patch(f"{W}/documents/{lang['id']}", json={"data": {"fused_pairs": [[0, 1]]}})
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


# The focused element, whether it's visible, and whether something shows focus:
# its own outline or box-shadow, or one on a nearby container (focus-within rings).
PROBE = r"""() => {
  const el = document.activeElement;
  const ring = (n) => { const s = getComputedStyle(n);
    return (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || (s.boxShadow && s.boxShadow !== 'none'); };
  let shown = false;
  for (let n = el, depth = 0; n && depth < 3; n = n.parentElement, depth++) if (ring(n)) { shown = true; break; }
  const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
  const label = el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30) || el.placeholder || el.className;
  const hiddenInput = el.classList.contains('lx-script-radio');  // drawn by its card
  return { label, tag: el.tagName, cls: String(el.className).slice(0, 40), ring: shown,
           visible: (r.width > 0 && r.height > 0 && +s.opacity > 0) || hiddenInput, inPane: !!el.closest('.pane, .lx-page') };
}"""


def sweep(page, label, start, stop_when, limit=200):
    page.locator(start).first.focus()
    stops, seen = [], set()
    for _ in range(limit):
        page.keyboard.press("Tab")
        page.wait_for_timeout(150)  # controls that fade in on focus have finished
        info = page.evaluate(PROBE)
        key = (info["tag"], info["cls"], info["label"])
        if page.evaluate(stop_when) or not info["inPane"]:
            break
        stops.append(info)
        if key in seen and len(stops) > 3 and stops[-2] == info:
            break  # stuck
        seen.add(key)
    no_ring = [s["label"] for s in stops if not s["ring"]]
    invisible = [s["label"] for s in stops if not s["visible"]]
    check(f"{label}: {len(stops)} Tab stops, every one with a focus indicator", stops and not no_ring, "; ".join(no_ring[:6]))
    check(f"{label}: no stop is invisible", not invisible, "; ".join(invisible[:6]))
    return stops


def probes(page, label, root):
    unnamed, low = page.evaluate(UNNAMED, root), page.evaluate(CONTRAST, root)
    check(f"{label}: every control has a name", not unnamed, "; ".join(unnamed[:4]))
    check(f"{label}: text contrast at least AA", not low, "; ".join(low[:4]))


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1500, "height": 950})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        # 1. The create form, reached by keyboard from the sidebar's quick-create.
        page.locator('#quick-create button[aria-label="New language"]').focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(".lx-form")
        check("New language by keyboard: the name field has focus", page.evaluate("document.activeElement.classList.contains('lx-name-input')"))
        stops = sweep(page, "create form", ".lx-back", "!document.activeElement.closest('.lx-form')")
        check("create form: the script cards are one Tab stop", sum(1 for s in stops if "lx-script-radio" in s["cls"]) == 1)
        probes(page, "create form", ".lx-page")
        page.keyboard.press("Shift+Tab")
        page.locator(".lx-back").click()  # Cancel

        # 2. The language with a word open: the list, the head, the editor.
        page.evaluate(f"worldbuilder.workspace.open('language', '{lang['id']}')")
        page.wait_for_selector(".lx-row")
        page.locator(".lx-row", has_text="zub").click()
        page.wait_for_selector(".lx-editor .lx-spelling-text")
        stops = sweep(page, "language view with a word", ".lx-search input", "document.activeElement.classList.contains('lx-delete')")
        check("the word list is one Tab stop", sum(1 for s in stops if "lx-row" in s["cls"]) == 1)
        labels = [s["label"] for s in stops]
        check("the editor's fields come in reading order",
              labels.index("Spelling") < labels.index("Pronunciation") < labels.index("Definition 1") < labels.index("Example for definition 1"), str(labels[:20]))
        probes(page, "word editor", ".pane.is-active .lx-view")
        # Arrow keys in the part-of-speech menu, Escape back to the chip.
        page.locator(".lx-pos-chip").focus(); page.keyboard.press("Enter")
        page.wait_for_selector(".menu")
        page.keyboard.press("ArrowDown"); page.keyboard.press("Escape")
        check("part-of-speech menu: Escape returns focus to the chip", page.evaluate("document.activeElement.classList.contains('lx-pos-chip')"))

        # 3. Settings, by keyboard.
        page.locator(".lx-settings-toggle").focus(); page.keyboard.press("Enter")
        page.wait_for_selector(".lx-settings")
        check("Settings by keyboard: the name has focus", page.evaluate("document.activeElement.classList.contains('lx-name-input')"))
        stops = sweep(page, "settings", ".lx-settings .lx-name-input", "document.activeElement.classList.contains('lx-delete')", limit=300)
        check("settings: the script cards are one Tab stop", sum(1 for s in stops if "lx-script-radio" in s["cls"]) == 1)
        probes(page, "settings", ".pane.is-active .lx-settings")
        # The glyph picker: open with Enter, arrows, Escape back.
        page.locator(".lx-map-glyph").first.focus(); page.keyboard.press("Enter")
        page.wait_for_selector(".lx-glyph-picker")
        page.keyboard.press("ArrowRight")
        ring = page.evaluate(PROBE)
        check("glyph picker: arrows move with a visible focus indicator", ring["ring"] and "Glyph 2" in ring["label"], str(ring))
        page.keyboard.press("Tab")
        check("glyph picker: Tab stays in the grid (one stop)", page.evaluate("!!document.activeElement.closest('.lx-glyph-picker')"))
        page.keyboard.press("Escape")
        check("glyph picker: Escape returns to the row's glyph button", page.evaluate("document.activeElement.classList.contains('lx-map-glyph')"))

        check("no page errors", not errors, "; ".join(errors[:3]))
        page.screenshot(path=str(scratch / "keyboard-settings.png"))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
