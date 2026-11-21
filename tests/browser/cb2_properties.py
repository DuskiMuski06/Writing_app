"""Card-blocks Phase 2 in Edge: typed properties (spec 1-6). Scratch server on 8765;
a throwaway world (fixture_world) with the built-in types, a Place subtype and a
few cards, deleted at the end. Placeholder strings only.
    cb2_properties.py <screenshot dir> [--styles]
Ember Tide throughout; --styles also screenshots the new surfaces in all six styles
(once, for this new surface) and runs the contrast probe in each."""
import sys
from pathlib import Path

import httpx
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


def card(cid):
    return api.get(f"{W}/cards/{cid}").json()["card"]


def world_types():
    return {t["id"]: t for t in api.get(W).json()["card_types"]}


# A subtype of Place, and cards to point at.
place = world_types()["place"]
api.put(f"{W}/card-types/place", json={**place, "fields": place["fields"]})
sub = api.post(f"{W}/card-types", json={"name": "Zubtype", "parent": "place", "fields": []})
assert sub.status_code == 201, sub.text
SUB = sub.json()["id"]
mk = lambda type_, title: api.post(f"{W}/cards", json={"type": type_, "title": title}).json()["id"]  # noqa: E731
HOLDER = mk("character", "Holder zub")
OTHER = mk("character", "Other zub")
PLACE = mk("place", "Plok place")
SUBCARD = mk(SUB, "Vend sub")
api.patch(f"{W}/cards/{HOLDER}", json={"properties": ["age", "home", "status"], "fields": {"age": "12"}})

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1400, "height": 1000})
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" and "409" not in m.text else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('card', '{HOLDER}')")
        page.wait_for_selector(f"{PANE} .add-property")
        S = f"worldbuilder.store.sessions.get('{HOLDER}')"
        saved = lambda: page.wait_for_function(f"{S}.status === 'saved'", timeout=10000)  # noqa: E731
        pop = ".popover.pp-popover"
        row = lambda text: page.locator(f"{pop} .pp-row", has=page.locator(".pp-text", has_text=text)).first  # noqa: E731
        toast = page.locator(".toast").last

        # --- 1. Add property: name, filter, Type and References sections ---
        page.locator(f"{PANE} .add-property").click()
        page.wait_for_selector(pop)
        check("Add property opens a popover with a name field, Type and References",
              page.locator(f"{pop} .pp-name").count() == 1 and page.locator(f"{pop} .pp-head", has_text="Type").count() == 1
              and page.locator(f"{pop} .pp-head", has_text="References").count() == 1)
        check("...the type's fields not shown yet are offered", page.locator(f"{pop} .pp-fields .pp-row").count() >= 3)
        page.fill(f"{pop} .pp-name", "speci")
        check("...typing filters them", page.locator(f"{pop} .pp-fields .pp-row").count() == 1
              and "Species" in page.locator(f"{pop} .pp-fields").inner_text())
        page.fill(f"{pop} .pp-name", "Zubnum")
        row("Number").click()
        saved()
        props = card(HOLDER)["custom_properties"]
        zub = next((x for x in props if x["label"] == "Zubnum"), None)
        check("choosing Number makes a number property of this card only", zub and zub["kind"] == "number", str(props))
        ZID = zub["id"]
        zrow = f"{PANE} .prop[data-key='c:{ZID}']"
        page.fill(f"{zrow} input.prop-input", "12")
        saved()
        check("...its value saves as a number", next(x for x in card(HOLDER)["custom_properties"] if x["id"] == ZID)["value"] == 12)

        # --- 2. Edit from the label: rename, kind ticked, conversions ---
        page.locator(f"{zrow} .prop-label").click()
        page.wait_for_selector(pop)
        check("the label opens the popover with the current kind ticked",
              row("Number").get_attribute("aria-pressed") == "true" and page.input_value(f"{pop} .pp-name") == "Zubnum")
        page.fill(f"{pop} .pp-name", "Zubs")
        page.press(f"{pop} .pp-name", "Enter")
        saved()
        check("...renames in place", any(x["label"] == "Zubs" for x in card(HOLDER)["custom_properties"]))
        row("Text").click()
        saved()
        z = next(x for x in card(HOLDER)["custom_properties"] if x["id"] == ZID)
        check("number -> text keeps the value, without asking", z["kind"] == "text" and z["value"] == "12", str(z))
        page.locator(f"{zrow} .prop-text").click()
        page.keyboard.press("Control+a")
        page.keyboard.type("abc")
        saved()
        page.locator(f"{zrow} .prop-label").click()
        row("Number").click()
        dialog = page.locator("dialog[open]")
        dialog.wait_for()
        check("text -> number with 'abc': says the value can't be converted and Undo restores it",
              "1 value can't be converted and will be removed. Undo restores it." in dialog.inner_text(), dialog.inner_text())
        dialog.get_by_role("button", name="Change").click()
        saved()
        z = next(x for x in card(HOLDER)["custom_properties"] if x["id"] == ZID)
        check("...after confirming, the value is removed", z["kind"] == "number" and z["value"] is None, str(z))
        toast.get_by_role("button", name="Undo").click()
        saved()
        z = next(x for x in card(HOLDER)["custom_properties"] if x["id"] == ZID)
        check("...Undo restores kind and value", z["kind"] == "text" and z["value"] == "abc", str(z))

        # --- 3/4. References: subtypes, the picker, Create ---
        page.locator(f"{PANE} .add-property").click()
        page.fill(f"{pop} .pp-name", "Plokrefs")
        place_row = row("Place")
        check("References lists the top-level types; Place has a ▸ for its subtype",
              place_row.get_attribute("aria-haspopup") == "dialog" and row("Zubtype").count() == 0)
        place_row.click()
        child = page.locator(".popover.pp-popover").last
        check("...the submenu offers Any Place and the subtype",
              "Any Place" in child.inner_text() and "Zubtype" in child.inner_text(), child.inner_text())
        child.locator(".pp-row", has_text="Any Place").click()
        saved()
        refprop = next(x for x in card(HOLDER)["custom_properties"] if x["label"] == "Plokrefs")
        check("...a several-cards reference limited to Place", refprop["kind"] == "card_refs" and refprop["ref_types"] == ["place"], str(refprop))
        rrow = f"{PANE} .prop[data-key='c:{refprop['id']}']"
        page.locator(f"{rrow} .prop-pick").click()
        picker = page.locator(".popover.picker-popover")
        picker.wait_for()
        text = picker.inner_text()
        check("the picker lists Place cards with the subtype's card under Place, marked",
              "Plok place" in text and "Vend sub" in text and "Zubtype" in text and "Holder zub" not in text, text)
        page.keyboard.type("plok")
        page.keyboard.press("Enter")
        saved()
        check("Enter toggles the highlighted card on", next(x for x in card(HOLDER)["custom_properties"] if x["id"] == refprop["id"])["value"] == [PLACE])
        page.fill(".popover.picker-popover .picker-search", "Newzub")
        check("...no match offers Create Place “Newzub”", picker.locator(".picker-create", has_text="Create Place “Newzub”").count() == 1)
        page.keyboard.press("Enter")
        page.wait_for_function(f"{S}.value.custom_properties.find((p) => p.id === '{refprop['id']}').value.length === 2", timeout=10000)
        saved()
        made = [d for d in api.get(f"{W}/documents").json() if d["kind"] == "card" and d["title"] == "Newzub"]
        check("...which creates the card and adds it", len(made) == 1 and made[0]["type"] == "place")
        page.keyboard.press("Escape")
        check("Escape closes the picker and returns focus", page.locator(".popover").count() == 0
              and page.evaluate("document.activeElement.classList.contains('prop-pick')"))
        chips = page.locator(f"{rrow} .ref-chip")
        check("values show as chips with the type's icon", chips.count() == 2 and chips.first.locator("svg").count() >= 1)
        chips.nth(1).locator(".chip-x").click()
        saved()
        check("× removes a card", next(x for x in card(HOLDER)["custom_properties"] if x["id"] == refprop["id"])["value"] == [PLACE])
        home = f"{PANE} .prop[data-key='f:home']"
        check("the single reference (Home) uses the picker, not a native select",
              page.locator(f"{home} select").count() == 0 and page.locator(f"{home} .prop-pick").count() == 1)

        # --- 5. Select options made while filling in ---
        page.locator(f"{PANE} .add-property").click()
        page.fill(f"{pop} .pp-name", "Vendsel")
        row("Select").click()
        lists = page.locator(".popover.pp-popover").last
        lists.locator(".pp-row", has_text="New list").wait_for()
        check("Select ▸ offers New list and the world's lists to copy",
              "copy a list" in lists.inner_text().lower() and "Status" in lists.inner_text(), lists.inner_text())
        lists.locator(".pp-row", has_text="New list").click()
        saved()
        sel = next(x for x in card(HOLDER)["custom_properties"] if x["label"] == "Vendsel")
        srow = f"{PANE} .prop[data-key='c:{sel['id']}']"
        page.locator(f"{srow} .prop-pick").click()
        page.keyboard.type("alpha")
        check("typing a new option offers Create “alpha”", picker.locator(".picker-create", has_text="Create “alpha”").count() == 1)
        page.keyboard.press("Enter")
        saved()
        sel = next(x for x in card(HOLDER)["custom_properties"] if x["id"] == sel["id"])
        check("...creating adds it with the next unused tone and chooses it",
              sel["options"] == ["alpha"] and sel["option_colors"].get("alpha") == "tone-1" and sel["value"] == "alpha", str(sel))
        page.locator(f"{srow} .prop-pick").click()
        opt = picker.locator(".picker-row", has_text="alpha")
        opt.click(button="right")
        page.locator(".menu .menu-item", has_text="Colour").click()
        page.locator(".popover.tone-popover .tone-swatch").nth(3).click()
        saved()
        check("right-click > Colour sets a tone", next(x for x in card(HOLDER)["custom_properties"] if x["id"] == sel["id"])["option_colors"].get("alpha") == "tone-4")
        page.screenshot(path=str(SHOTS / "cb2-option-picker.png"))
        page.keyboard.press("Escape")
        page.keyboard.press("Escape")

        # A type's select: a new option goes to the type, said in the row.
        status = f"{PANE} .prop[data-key='f:status']"
        page.locator(f"{status} .prop-pick").click()
        check("a type field's picker says new options go to the type", "Character type's options" in picker.inner_text(), picker.inner_text())
        page.keyboard.type("Zubbed")
        page.keyboard.press("Enter")
        page.wait_for_function(f"{S}.value.fields.status === 'Zubbed'", timeout=10000)
        saved()
        check("...creating adds it to the type and to this card",
              "Zubbed" in world_types()["character"]["fields"][3]["options"] and card(HOLDER)["fields"]["status"] == "Zubbed")
        page.keyboard.press("Escape")

        # --- 2. A type's field: rename on every card, with the count and Undo ---
        page.locator(f"{PANE} .prop[data-key='f:age'] .prop-label").click()
        note = page.locator(f"{pop} .pp-note")
        page.wait_for_function(f"document.querySelector('{pop} .pp-note')?.textContent.includes('Character cards')")
        check("a type field's popover says it changes all N cards", "Changes this property on all 2 Character cards." in note.inner_text(), note.inner_text())
        page.fill(f"{pop} .pp-name", "Zubage")
        page.press(f"{pop} .pp-name", "Enter")
        dialog.wait_for()
        check("...renaming asks, naming the count", "all 2 Character cards" in dialog.inner_text(), dialog.inner_text())
        dialog.get_by_role("button", name="Rename").click()
        page.wait_for_function("worldbuilder.store.world.card_types.find((t) => t.id === 'character').fields.find((f) => f.key === 'age').label === 'Zubage'", timeout=10000)
        check("...the type's field is renamed", world_types()["character"]["fields"][1]["label"] == "Zubage")
        toast.get_by_role("button", name="Undo").click()
        page.wait_for_function("worldbuilder.store.world.card_types.find((t) => t.id === 'character').fields.find((f) => f.key === 'age').label === 'Age'", timeout=10000)
        check("...Undo renames it back", world_types()["character"]["fields"][1]["label"] == "Age")
        page.keyboard.press("Escape")

        # --- 1. Add to card type ---
        page.locator(f"{zrow} .prop-handle").click()
        page.locator(".menu .menu-item", has_text="Add to card type").click()
        dialog.wait_for()
        check("Add to card type asks, naming the type", "Character" in dialog.inner_text() and "all 2 Character cards" in dialog.inner_text(), dialog.inner_text())
        dialog.get_by_role("button", name="Add to type").click()
        page.wait_for_function(f"!{S}.value.custom_properties.some((p) => p.id === '{ZID}')", timeout=10000)
        h, o, t = card(HOLDER), card(OTHER), world_types()["character"]
        newfield = next((f for f in t["fields"] if f["label"] == "Zubs"), None)
        check("...the type gains the field; the value stays on this card; the other card shows it",
              newfield and h["fields"].get(newfield["key"]) == "abc" and newfield["key"] in o["properties"], str(newfield))

        # --- 6. Two columns: keyboard, menu, narrow ---
        handle = page.locator(f"{PANE} .prop[data-key='f:age'] .prop-handle")
        handle.focus()
        page.keyboard.press("Alt+ArrowRight")
        saved()
        check("Alt+→ on the handle moves the row to the second column", card(HOLDER)["property_columns"].get("f:age") == 1)
        check("...it's drawn there and keeps focus",
              page.locator(f"{PANE} .prop-col[data-col='1'] .prop[data-key='f:age']").count() == 1
              and page.evaluate("document.activeElement.closest('.prop')?.dataset.key") == "f:age")
        page.keyboard.press("Alt+ArrowLeft")
        saved()
        check("Alt+← moves it back", "f:age" not in card(HOLDER)["property_columns"])
        before = card(HOLDER)["properties"]
        page.locator(f"{PANE} .prop[data-key='f:home'] .prop-handle").focus()
        page.keyboard.press("Alt+ArrowUp")
        saved()
        after = card(HOLDER)["properties"]
        check("Alt+↑ reorders within the column", after.index("home") == before.index("home") - 1, f"{before} -> {after}")
        page.locator(f"{PANE} .prop[data-key='f:home'] .prop-handle").press("Enter")
        check("the handle's menu has Move up, Move down and Move to other column",
              all(page.locator(".menu .menu-item", has_text=x).count() == 1 for x in ("Move up", "Move down", "Move to other column")))
        page.locator(".menu .menu-item", has_text="Move to other column").click()
        saved()
        check("...Move to other column works", card(HOLDER)["property_columns"].get("f:home") == 1)
        # drag the Status row into the second column
        src = page.locator(f"{PANE} .prop[data-key='f:status'] .prop-handle")
        dst = page.locator(f"{PANE} .prop-col[data-col='1']")
        src.hover()
        sb, db = src.bounding_box(), dst.bounding_box()
        page.mouse.move(sb["x"] + 6, sb["y"] + 6)
        page.mouse.down()
        page.mouse.move(db["x"] + 40, db["y"] + db["height"] + 4, steps=8)
        check("dragging shows a drop line", page.locator(f"{PANE} .prop-drop:not([hidden])").count() == 1)
        page.mouse.up()
        saved()
        check("...and drops the row in the other column", card(HOLDER)["property_columns"].get("f:status") == 1)
        page.screenshot(path=str(SHOTS / "cb2-two-columns.png"))
        page.set_viewport_size({"width": 700, "height": 1000})
        page.wait_for_function(f"document.querySelector('{PANE} .props-block').classList.contains('is-narrow')", timeout=5000)
        check("a narrow pane shows one column", page.evaluate(f"getComputedStyle(document.querySelector('{PANE} .props')).gridTemplateColumns.split(' ').length") == 1)
        page.locator(f"{PANE} .prop[data-key='f:home'] .prop-handle").press("Enter")
        check("...and the menu has no column move", page.locator(".menu .menu-item", has_text="Move to other column").count() == 0)
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 1400, "height": 1000})

        # --- names, focus, contrast ---
        page.locator(f"{PANE} .add-property").click()
        page.wait_for_selector(pop)
        check("every control in the rows and the popover has a name",
              not page.evaluate(UNNAMED, f"{PANE} .props-block") and not page.evaluate(UNNAMED, pop),
              str(page.evaluate(UNNAMED, f"{PANE} .props-block")) + str(page.evaluate(UNNAMED, pop)))
        page.keyboard.press("Tab")
        page.keyboard.press("ArrowDown")
        check("rows in the popover move with the arrow keys", page.evaluate("document.activeElement.classList.contains('pp-row')"))
        page.screenshot(path=str(SHOTS / "cb2-add-popover.png"))
        page.keyboard.press("Escape")
        check("Escape closes the popover and returns to Add property",
              page.locator(".popover").count() == 0 and page.evaluate("document.activeElement.classList.contains('add-property')"))
        for style in (STYLES if ALL_STYLES else ["ember-tide"]):
            page.evaluate(f"document.documentElement.dataset.style = '{style}'; document.dispatchEvent(new CustomEvent('stylechange', {{ detail: {{ style: '{style}' }} }}))")
            page.wait_for_timeout(150)
            page.locator(f"{PANE} .prop[data-key='c:{refprop['id']}'] .prop-label").click()
            page.wait_for_selector(pop)
            bad = page.evaluate(CONTRAST, f"{PANE} .props-block") + page.evaluate(CONTRAST, pop)
            check(f"contrast of the rows and the popover in {style}", not bad, str(bad[:4]))
            if ALL_STYLES:
                page.screenshot(path=str(SHOTS / f"cb2-{style}.png"))
            page.keyboard.press("Escape")
        check("no page errors", not errors, str(errors[:5]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
