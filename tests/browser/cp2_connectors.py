"""§25 P2 in Edge: connectors on a canvas, and the P1 follow-ups (Ctrl+X; the
history cleared by a change from another window).

Connect mode (drag item to item, and to empty space), C with two selected, the
label typed in place, direction, shape, dashed and tone kept and drawn, Reverse,
the ends following a moved item, an end dragged to another item and let go,
follow (F), keyboard names, Delete taking a connector off and an item's removal
taking its connectors (Undo bringing both back), copy and paste with connectors,
"Make this a relation…" (a real relation, its Undo, the line kept or taken off),
Ctrl+X, the history cleared from another window; names and contrast in all six
styles. Against the scratch server on 8765 (never the real data), in a fixture
world it makes and deletes. Placeholder strings only.

Usage: cp2_connectors.py [folder for screenshots]"""
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
BASE = "http://127.0.0.1:8765"
STYLES = ["classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"]
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []
PANE = ".pane.is-active"
VIEW = f"{PANE} .cv-view"


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


card = lambda title: api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": title}).json()["id"]  # noqa: E731
alpha, beta, gamma = card("Alpha placeholder"), card("Beta placeholder"), card("Gamma placeholder")
api.put(f"{W}/relation-types", json=[{"id": "rel-one", "label": "placeholder relation"}])
canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board one"}).json()["id"]
other = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Board two"}).json()["id"]
URL = f"{W}/documents/{canvas}"
URL2 = f"{W}/documents/{other}"
api.post(f"{URL}/items", json={"cards": [{"card_id": alpha, "x": 0, "y": 0}, {"card_id": beta, "x": 400, "y": 0}, {"card_id": gamma, "x": 0, "y": 300}]})
for u in (URL, URL2):
    api.patch(u, json={"data": {"view": {"x": 150, "y": 150, "k": 1}, "show_relations": False}})


def items(url=URL):
    return api.get(url).json()["data"]["items"]


def by_card(card_id, url=URL):
    return next((i for i in items(url) if i.get("card_id") == card_id), None)


def connectors(url=URL):
    return [i for i in items(url) if i.get("type") == "connector"]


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
        page.on("response", lambda r: errors.append(f"{r.status} {r.request.method} {r.url[-60:]} {r.text()[:200]}") if r.status >= 400 else None)
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")

        def open_canvas(doc=canvas, pg=page):
            pg.evaluate(f"worldbuilder.workspace.open('canvas', '{doc}', {{focus: true}})")
            pg.wait_for_selector(f"{VIEW} .cv-tile" if doc == canvas else f"{VIEW} .cv-surface")

        def said(text, limit=3000):
            try:
                page.wait_for_function("t => document.getElementById('announcer').textContent.includes(t)", arg=text, timeout=limit)
                return True
            except Exception:
                return False

        def tile(card_id):
            return page.locator(f"{VIEW} .cv-tile[data-card='{card_id}']")

        def handle(conn_id):
            return page.locator(f"{VIEW} .cv-conn-handle[data-id='{conn_id}']")

        def centre(locator):
            b = locator.bounding_box()
            return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

        def drag(start, end):
            page.mouse.move(*start)
            page.mouse.down()
            page.mouse.move((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, steps=4)
            page.mouse.move(*end, steps=4)
            page.mouse.up()

        open_canvas()
        connect = page.locator(f"{VIEW} .rel-toolbar button", has_text="Connect")
        check("a Connect button, off, with its key", connect.get_attribute("aria-pressed") == "false" and connect.get_attribute("aria-keyshortcuts") == "C")

        # --- Connect mode: item to item ---
        connect.click()
        check("...on, said", connect.get_attribute("aria-pressed") == "true" and said("Connect: drag from an item"))
        drag(centre(tile(alpha)), centre(tile(beta)))
        check("dragging from Alpha to Beta joins them", wait_until(lambda: len(connectors()) == 1))
        ab = connectors()[0]
        check("...saved with only what isn't a default", ab == {"id": ab["id"], "type": "connector", "x": 0, "y": 0,
                                                              "from_id": by_card(alpha)["id"], "to_id": by_card(beta)["id"]}, ab)
        page.wait_for_selector(f"{VIEW} .cv-conn-handle[data-id='{ab['id']}']")
        check("...drawn, an arrow at its end", page.locator(f"{VIEW} .cv-conn[data-id='{ab['id']}'] .cv-conn-arrow").count() == 1)
        check("...named in words, focused and selected", handle(ab["id"]).get_attribute("aria-label").startswith("Connector from Alpha placeholder to Beta placeholder")
              and page.evaluate("document.activeElement?.dataset.id") == ab["id"] and "is-selected" in handle(ab["id"]).get_attribute("class"))
        # To empty space: a free end there.
        a_c = centre(tile(alpha))
        drag(a_c, (a_c[0] - 60, a_c[1] + 200))
        check("dragging from an item to empty space leaves a free end there", wait_until(lambda: len(connectors()) == 2)
              and "to_id" not in connectors()[1] and abs(connectors()[1]["to_x"] - (by_card(alpha)["x"] + a_c[0] - 60 - tile(alpha).bounding_box()["x"])) < 120)
        free = connectors()[1]["id"]
        page.keyboard.press("Escape")
        check("Escape leaves Connect mode", connect.get_attribute("aria-pressed") == "false")
        page.keyboard.press("Control+z")
        check("Ctrl+Z takes the new connector off", wait_until(lambda: len(connectors()) == 1))

        # --- C with two selected ---
        tile(beta).click()
        tile(gamma).click(modifiers=["Shift"])
        page.keyboard.press("c")
        check("C joins the two selected items", wait_until(lambda: len(connectors()) == 2) and said("Enter names it"))
        bg = connectors()[1]["id"]
        check("...from the first selected to the second", connectors()[1]["from_id"] == by_card(beta)["id"] and connectors()[1]["to_id"] == by_card(gamma)["id"])

        # --- the label, typed in place ---
        handle(bg).focus()
        page.keyboard.press("Enter")
        field = page.locator(f"{VIEW} .cv-conn-input")
        check("Enter opens the label in place, named", field.is_visible() and field.get_attribute("aria-label") == "Connector label")
        page.keyboard.type("placeholder label")
        page.keyboard.press("Enter")
        check("...Enter keeps it", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("label") == "placeholder label"))
        check("...shown on the line, focus back on it", handle(bg).inner_text() == "placeholder label" and page.evaluate("document.activeElement?.dataset.id") == bg)
        page.keyboard.press("Enter")
        page.keyboard.type(" more")
        page.keyboard.press("Escape")
        check("...Escape leaves it as it was", next(c for c in connectors() if c["id"] == bg)["label"] == "placeholder label" and handle(bg).inner_text() == "placeholder label")
        page.keyboard.press("Control+z")
        check("Ctrl+Z takes the label off", wait_until(lambda: "label" not in next(c for c in connectors() if c["id"] == bg)))
        page.keyboard.press("Control+y")
        check("...Ctrl+Y puts it back", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("label") == "placeholder label"))

        # --- the menu: direction, shape, dashed, tone (P3 adds the tone picker), reverse ---
        handle(bg).click(button="right")
        menu = page.locator(".menu[role=menu]")
        labels = menu.locator(".menu-label").all_inner_texts()
        check("the connector's menu", all(x in labels for x in ("Edit label", "Go to the other end", "No arrows", "One way", "Two way", "Reverse", "Straight",
                                                                "Curved", "Elbow", "Dashed", "Let go of the start", "Let go of the end", "Make this a relation…",
                                                                "Delete connector")), labels)
        menu_faults = page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
        check("...One way checked as a radio", menu.locator(".menu-item[role=menuitemradio]", has_text="One way").get_attribute("aria-checked") == "true")
        menu.locator(".menu-item", has_text="Two way").click()
        check("Two way: arrows at both ends", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("arrow") == "both")
              and page.locator(f"{VIEW} .cv-conn[data-id='{bg}'] .cv-conn-arrow").count() == 2)
        handle(bg).click(button="right")
        page.locator(".menu[role=menu] .menu-item", has_text="Elbow").click()
        check("Elbow: drawn with right angles", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("shape") == "elbow")
              and " V" in page.locator(f"{VIEW} .cv-conn[data-id='{bg}'] .cv-conn-line").get_attribute("d"))
        handle(bg).click(button="right")
        page.locator(".menu[role=menu] .menu-item", has_text="Curved").click()
        check("Curved: a curve", wait_until(lambda: " Q" in (page.locator(f"{VIEW} .cv-conn[data-id='{bg}'] .cv-conn-line").get_attribute("d") or "")))
        handle(bg).click(button="right")
        page.locator(".menu[role=menu] .menu-item", has_text="Dashed").click()
        check("Dashed: drawn dashed", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("dashed") is True)
              and page.evaluate(f"getComputedStyle(document.querySelector(\"{VIEW} .cv-conn[data-id='{bg}'] .cv-conn-line\")).strokeDasharray") not in ("none", ""))
        api.patch(f"{URL}/items/{bg}", json={"fields": {"tone": 2}})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        stroke = page.evaluate(f"getComputedStyle(document.querySelector(\"{VIEW} .cv-conn[data-id='{bg}'] .cv-conn-line\")).stroke")
        tone = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--tone-2')")
        check("a tone colours the line (a tone token, not a colour of its own)", stroke and page.evaluate(
            "([a, b]) => { const c = document.createElement('canvas').getContext('2d'); c.fillStyle = a; const x = c.fillStyle; c.fillStyle = b; return x === c.fillStyle; }",
            [stroke, tone.strip()]), (stroke, tone))
        handle(bg).click(button="right")
        page.locator(".menu[role=menu] .menu-item", has_text="Reverse").click()
        check("Reverse swaps its ends", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("from_id") == by_card(gamma)["id"]))
        page.keyboard.press("Control+z")
        check("...undone", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("from_id") == by_card(beta)["id"]))

        # --- ends follow a moved item ---
        before = handle(bg).bounding_box()
        g = centre(tile(gamma))
        drag(g, (g[0] + 120, g[1] + 40))
        wait_until(lambda: by_card(gamma)["x"] == 120)
        after = handle(bg).bounding_box()
        check("the connector follows its item as it's moved", abs(after["x"] - before["x"]) > 30, (before, after))
        page.keyboard.press("Control+z")
        wait_until(lambda: by_card(gamma)["x"] == 0)
        tile(beta).focus()
        page.keyboard.press("Shift+ArrowDown")
        page.wait_for_timeout(50)
        moved = handle(bg).bounding_box()
        check("...and as it's nudged by keys", abs(moved["y"] - before["y"]) > 2)
        wait_until(lambda: by_card(beta)["y"] == 10)

        # --- drag an end to another item, and let go ---
        handle(bg).click()
        grips = page.locator(f"{VIEW} .cv-conn-end")
        check("a selected connector shows its two ends", grips.count() == 2)
        start_grip = page.locator(f"{VIEW} .cv-conn-end[data-end='from']")
        drag(centre(start_grip), centre(tile(alpha)))
        check("dragging its start onto Alpha attaches it there", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("from_id") == by_card(alpha)["id"]))
        page.locator(f"{VIEW} .cv-conn-end[data-end='to']").wait_for()
        end_grip = page.locator(f"{VIEW} .cv-conn-end[data-end='to']")
        e = centre(end_grip)
        drag(e, (e[0] + 150, e[1] + 120))
        check("dragging its end onto empty space lets it go there", wait_until(lambda: "to_id" not in next(c for c in connectors() if c["id"] == bg)
                                                                              and next(c for c in connectors() if c["id"] == bg).get("to_y", 0) > 300))
        page.keyboard.press("Control+z")
        check("...undone: back on Gamma", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("to_id") == by_card(gamma)["id"]))
        page.keyboard.press("Control+z")
        check("...and the start back on Beta", wait_until(lambda: next(c for c in connectors() if c["id"] == bg).get("from_id") == by_card(beta)["id"]))
        # From the menu, by keyboard: attach to the selected item.
        tile(alpha).click()
        handle(bg).click(modifiers=["Shift"])
        handle(bg).focus()
        page.keyboard.press("Shift+F10")
        labels = page.locator(".menu[role=menu] .menu-label").all_inner_texts()
        check("the menu offers attaching an end to the selected item", "Attach the start to Alpha placeholder" in labels, labels)
        page.keyboard.press("Escape")

        # --- follow ---
        handle(bg).focus()
        page.keyboard.press("f")
        check("F on a connector goes to its far end", page.evaluate("document.activeElement?.dataset.card") == gamma)
        page.keyboard.press("f")
        check("F on an item goes to its connectors", page.evaluate("document.activeElement?.dataset.id") == bg)
        page.keyboard.press("f")
        check("...and F again to the end it didn't come from", page.evaluate("document.activeElement?.dataset.card") == beta)
        tile(gamma).focus()
        page.keyboard.press("ArrowUp")
        check("arrows still step between items", page.evaluate("document.activeElement?.dataset.id") in (by_card(alpha)["id"], bg))

        # --- Delete; an item's removal takes its connectors ---
        handle(ab["id"]).click()
        page.keyboard.press("Delete")
        check("Delete takes a connector off", wait_until(lambda: len(connectors()) == 1))
        page.keyboard.press("Control+z")
        check("...Ctrl+Z puts it back", wait_until(lambda: len(connectors()) == 2))
        count = len(items())
        tile(beta).click()
        page.keyboard.press("Delete")
        check("taking Beta off takes both its connectors", wait_until(lambda: len(items()) == count - 3) and connectors() == [])
        page.keyboard.press("Control+z")
        check("...and Undo brings all three back, joined as before", wait_until(lambda: len(items()) == count) and len(connectors()) == 2
              and all(by_card(beta)["id"] in (c.get("from_id"), c.get("to_id")) for c in connectors()))

        # --- copy and paste with connectors ---
        tile(alpha).click()
        tile(beta).click(modifiers=["Shift"])
        handle(ab["id"]).click(modifiers=["Shift"])
        page.keyboard.press("Control+c")
        open_canvas(other)
        page.locator(f"{VIEW} .cv-surface").focus()
        page.keyboard.press("Control+v")
        check("pasted on another canvas: the cards and the connector between them", wait_until(lambda: len(items(URL2)) == 3))
        pasted = connectors(URL2)
        cards2 = {i["id"] for i in items(URL2) if i.get("card_id")}
        check("...joining the pasted cards", len(pasted) == 1 and {pasted[0].get("from_id"), pasted[0].get("to_id")} == cards2)
        open_canvas()

        # --- Make this a relation… ---
        handle(ab["id"]).click(button="right")
        page.locator(".menu[role=menu] .menu-item", has_text="Make this a relation").click()
        dialog = page.locator("dialog.dialog[open]")
        check("Make this a relation opens a dialog, reading the relation in words", dialog.is_visible()
              and "Alpha placeholder placeholder relation Beta placeholder" in dialog.inner_text())
        dialog_faults = page.evaluate(UNNAMED, "dialog.dialog[open]") + page.evaluate(CONTRAST, "dialog.dialog[open]")
        dialog.locator("label", has_text="The other way round").click()
        check("...the other way round reads the other way", "Beta placeholder placeholder relation Alpha placeholder" in dialog.inner_text())
        dialog.locator("label", has_text="Take it off").click()
        dialog.locator("button", has_text="Make relation").click()
        link = lambda: [l for l in api.get(f"{W}/cards/{beta}").json()["card"].get("links", []) if l.get("target_card_id") == alpha]  # noqa: E731
        check("...a real relation, Beta to Alpha", wait_until(lambda: len(link()) == 1) and link()[0]["relation"] == "placeholder-relation", api.get(f"{W}/cards/{beta}").json()["card"].get("links"))
        check("...and the line taken off, as chosen", wait_until(lambda: len(connectors()) == 1) and said("Made a relation"))
        check("...focus back on the board, on the card it started from", wait_until(lambda: page.evaluate("document.activeElement?.dataset.card") == alpha))
        page.keyboard.press("Control+z")
        check("one Ctrl+Z: the relation gone and the line back", wait_until(lambda: not link()) and wait_until(lambda: len(connectors()) == 2), (link(), len(connectors()), page.evaluate("[document.getElementById('announcer').textContent, [...document.querySelectorAll('.toast')].map(t => t.textContent), document.activeElement?.className]")))

        # --- Ctrl+X ---
        api.post(f"{URL}/items/lock", json={"ids": [by_card(gamma)["id"]], "locked": True})
        page.reload()
        page.wait_for_selector(".doc-group")
        open_canvas()
        count = len(items())
        tile(alpha).click()
        tile(gamma).click(modifiers=["Shift"])
        page.keyboard.press("Control+x")
        check("Ctrl+X takes off what's cut (and its connectors); the locked item stays, said", wait_until(lambda: by_card(alpha) is None)
              and by_card(gamma) is not None and said("1 locked item stayed"))
        open_canvas(other)
        page.locator(f"{VIEW} .cv-surface").focus()
        page.keyboard.press("Control+v")
        check("...and it was copied (pasted where Alpha already is: said)", said("Alpha placeholder is already on this canvas"))
        open_canvas()
        page.locator(f"{VIEW} .cv-surface").focus()
        page.keyboard.press("Control+z")
        check("...Ctrl+Z on the canvas brings it back", wait_until(lambda: by_card(alpha) is not None and len(items()) == count))
        tile(beta).click(button="right")
        check("Cut is on the tile's menu", "Cut" in page.locator(".menu[role=menu] .menu-label").all_inner_texts())
        page.keyboard.press("Escape")

        # --- a change from another window clears the history ---
        undo_button = page.locator(f"{VIEW} .cv-edit-tools button", has_text="Undo")
        redo_button = page.locator(f"{VIEW} .cv-edit-tools button", has_text="Redo")
        check("(the history has steps)", not redo_button.is_disabled())
        second = context.new_page()
        second.on("pageerror", lambda e: errors.append(f"pageerror (second): {e}"))
        second.goto(f"{BASE}/worlds/{world}")
        second.wait_for_selector(".doc-group")
        second.evaluate(f"worldbuilder.workspace.open('canvas', '{canvas}', {{focus: true}})")
        second.wait_for_selector(f"{VIEW} .cv-tile")
        second.locator(f"{VIEW} .cv-tile[data-card='{beta}']").focus()
        second.keyboard.press("Shift+ArrowRight")
        page.bring_to_front()
        check("a change from another window clears this window's Undo and Redo", wait_until(lambda: undo_button.is_disabled() and redo_button.is_disabled(), limit=8))
        second.close()

        # --- six styles: names and contrast ---
        faults = [f"menu: {f}" for f in menu_faults] + [f"dialog: {f}" for f in dialog_faults]
        api.patch(f"{URL}/items/{ab['id']}", json={"fields": {"tone": 4, "dashed": True}})
        for style in STYLES:
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            open_canvas()
            handle(bg).click()
            found = page.evaluate(UNNAMED, VIEW) + page.evaluate(CONTRAST, f"{VIEW} .cv-items") + page.evaluate(CONTRAST, f"{VIEW} .rel-toolbar")
            handle(bg).click(button="right")
            found += page.evaluate(UNNAMED, ".menu") + page.evaluate(CONTRAST, ".menu")
            page.keyboard.press("Escape")
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"cp2_{style}.png"))
            faults += [f"{style}: {f}" for f in found]
        check("all six styles: names and contrast on the toolbar, connectors, labels and the menus", not faults, "; ".join(map(str, faults[:4])))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
