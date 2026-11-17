"""The card type form's icon picker in Edge: mouse, arrow keys, saving, an old icon
outside the list kept as a custom choice; then, once in every style, the picker
drawn with its choice marked, and every icon drawn in the sidebar and as a card's
image placeholder. Scratch server on 8765 (never the real data), one throwaway world,
deleted at the end. Placeholder text only. Usage: icons_picker.py [screenshot dir]"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
STYLES = ("classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow")
NEW = ["leaf", "paw", "users", "castle", "mountain", "sword", "scroll", "flask", "hourglass", "sun", "ship", "coins"]
api = httpx.Client(base_url=BASE)
shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


world = api.post("/api/worlds", json={"name": "Icon check"}).json()["id"]
types = f"/api/worlds/{world}/card-types"
old = api.post(types, json={"name": "Oldicon", "icon": "Ω", "fields": []}).json()["id"]
made = {name: api.post(types, json={"name": f"Type {name}", "icon": name, "fields": []}).json()["id"] for name in NEW}
cards = {name: api.post(f"/api/worlds/{world}/cards", json={"type": made[name], "title": f"Card {name}"}).json()["id"] for name in NEW}
checked = "() => document.querySelector('input[name=icon]:checked')?.value"

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1200, "height": 900}, reduced_motion="reduce")

        # --- mouse, keyboard, save ---
        page.goto(f"{BASE}/worlds/{world}/types/new")
        values = page.eval_on_selector_all("input[name=icon]", "els => els.map(e => e.value)")
        check("None first, then every icon, no custom entry", values[0] == "" and set(NEW) <= set(values[1:]) and len(values) == 22, values)
        check("a new type starts with None", page.evaluate(checked) == "")
        page.click(".icon-choice[title='Leaf']")
        check("a click chooses an icon", page.evaluate(checked) == "leaf")
        page.focus("input[name=icon]:checked")
        page.keyboard.press("ArrowRight")
        check("ArrowRight moves to the next icon", page.evaluate(checked) == "paw", page.evaluate(checked))
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("ArrowLeft")
        after = page.evaluate(checked)
        check("ArrowLeft moves back past it", after == values[values.index("leaf") - 1], after)
        page.click(".icon-choice[title='Hourglass']")
        label = page.locator(".icon-choice:has(input:checked)")
        check("each choice is labelled for screen readers", label.locator(".visually-hidden").inner_text() == "Hourglass")
        ring = label.evaluate("el => getComputedStyle(el).boxShadow")
        select = page.evaluate("""() => { const s = document.createElement('span'); s.style.color = 'var(--select)';
          document.body.append(s); const c = getComputedStyle(s).color; s.remove(); return c; }""")
        check("the choice is marked in the selection colour", select in ring, f"{ring} / {select}")
        page.fill("#name", "Picked")
        page.click("button[type=submit]")
        page.wait_for_url(f"{BASE}/worlds/{world}/types?saved=type**")
        saved = next(t for t in api.get(types).json() if t["name"] == "Picked")
        check("Save stores the icon's name", saved["icon"] == "hourglass", saved["icon"])
        page.goto(f"{BASE}/worlds/{world}/types/{saved['id']}")
        check("and the form opens on it again", page.evaluate(checked) == "hourglass")

        # --- an old icon outside the list ---
        page.goto(f"{BASE}/worlds/{world}/types/{old}")
        check("an old icon shows as a chosen custom entry", page.evaluate(checked) == "Ω"
              and page.locator(".icon-choice[title='Custom: Ω']").count() == 1)
        page.click("button[type=submit]")
        page.wait_for_url(f"{BASE}/worlds/{world}/types?saved=type**")
        check("saving without a change keeps it", next(t for t in api.get(types).json() if t["id"] == old)["icon"] == "Ω")

        # --- every style, once: the picker, the sidebar and the image placeholder ---
        for style in STYLES:
            api.patch(f"/api/worlds/{world}", json={"style": style})
            page.goto(f"{BASE}/worlds/{world}/types/{made['leaf']}")
            drawn = page.eval_on_selector_all(".icon-choice svg", "els => els.filter(e => e.getBBox().width > 4).length")
            check(f"{style}: every icon in the picker is drawn", drawn == 21, drawn)
            if shots:
                page.locator(".icon-field").screenshot(path=str(shots / f"icons-picker-{style}.png"))

            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_function("window.worldbuilder")
            thumbs = page.evaluate("""(names) => names.map(n => { const item = [...document.querySelectorAll('.doc-item')]
              .find(el => el.textContent.trim() === 'Card ' + n); const svg = item?.querySelector('.doc-thumb svg');
              return svg ? svg.getBBox().width : 0; })""", NEW)
            check(f"{style}: all 12 new icons drawn in the sidebar", all(w > 4 for w in thumbs), thumbs)
            page.evaluate(f"worldbuilder.workspace.open('card', '{cards['castle']}', {{focus: true}})")
            page.wait_for_selector(".card-image-glyph")
            glyph = page.locator(".card-image-glyph").first.evaluate("el => el.getBBox().width")
            check(f"{style}: a new icon is drawn as the image placeholder", glyph > 10, glyph)
            if shots:
                page.locator(".sidebar").screenshot(path=str(shots / f"icons-sidebar-{style}.png"))
                page.locator(".card-image").first.screenshot(path=str(shots / f"icons-placeholder-{style}.png"))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")

print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
