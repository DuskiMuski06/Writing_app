"""F6 in Edge: the relations graph's connections, isolated cards, groups, the
mentions layer and scope. A throwaway world on the scratch server (port 8765),
placeholder strings only.

Usage: f6_graph.py <screenshot dir>"""
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

shots = Path(sys.argv[1])
sys.path.insert(0, str(Path(__file__).resolve().parent))  # probes.py
import fixture_world  # noqa: E402
from probes import CONTRAST, FOCUS, UNNAMED  # noqa: E402

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)
world = api.post("/api/worlds", json={"name": "Fsix check"}).json()["id"]
W = f"/api/worlds/{world}"
results = []


# The mention lines the active relations view draws. The lines are painted on a
# canvas since the maps-performance job; the view lists them (edgeSummary) with the
# classes their SVG elements carried. (A saved tree's pane hands its view out as
# .relations.)
MENTION_LINES = ("((v) => ((v?.relations || v)?.edgeSummary?.() || []).filter((l) => l.classes.split(' ').includes('is-mention')))"
                 "(worldbuilder.workspace.activePane?.view)")


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def card(title, type_="character", **extra):
    made = api.post(f"{W}/cards", json={"type": type_, "title": title}).json()
    if extra:
        made = api.patch(f"{W}/cards/{made['id']}", json=extra).json()
    return made


def link(a, b, rel="ally-of"):
    api.post(f"{W}/cards/{a['id']}/links", json={"target_card_id": b["id"], "relation": rel})


hub = card("Hubert", "faction", tags=["Coast"])
b1, b2, b3 = card("Bree", tags=["Coast"]), card("Cato"), card("Dora")
d1, d2 = card("Eld", "place"), card("Fen", "place")
lone1, lone2 = card("Lonely One"), card("Lonely Two", "item")
writer = card("Writer", body=[fixture_world.text_row("", "Hubert and Hubert again.")], tags=["hubert"])
for other in (b1, b2, b3):
    link(hub, other)
link(d1, d2, "located-in")
flt = api.post(f"{W}/documents", json={"kind": "filter", "title": "Coastal", "data": {"tags": ["Coast"]}}).json()

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1600, "height": 950})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e} {e.stack}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        pane = ".pane.is-active"
        announced = lambda: page.evaluate("document.getElementById('announcer').textContent")  # noqa: E731
        node = lambda c: page.locator(f"{pane} .rel-node[data-id='{c['id']}']")  # noqa: E731
        page.evaluate("worldbuilder.workspace.open('relations', 'world')")
        page.wait_for_selector(f"{pane} .rel-node")
        page.wait_for_timeout(400)

        # --- the toolbar ---
        extras = page.locator(f"{pane} .rel-extras")
        check("the toolbar says how many cards have no relations, and how many groups",
              "3 with no relations" in extras.inner_text() and "2 groups" in extras.inner_text(), extras.inner_text())
        check("cards with no relations aren't drawn until asked", node(lone1).count() == 0 and node(writer).count() == 0)

        # --- hubs ---
        scale = lambda c: float(node(c).evaluate("(n) => n.style.getPropertyValue('--node-scale') || 1"))  # noqa: E731
        check("Size by connections is on: the hub is drawn bigger than a leaf", scale(hub) > scale(b1) > 1, f"{scale(hub)} {scale(b1)}")
        page.locator(f"{pane} .rel-extras button", has_text="Most connected").focus()
        page.keyboard.press("Enter")
        page.wait_for_selector(".menu")
        first = page.locator(".menu .menu-item").first.inner_text()
        check("Most connected lists the top cards with their counts", first.startswith("Hubert") and "3" in first, first)
        page.keyboard.press("Enter")
        page.wait_for_timeout(300)
        centre = page.locator(f"{pane} .rel-centre").inner_text()
        check("choosing one selects it (keyboard), and the selection shows its connections",
              "Selected" in centre and "Hubert" in centre and "3 relations" in centre and page.evaluate("document.activeElement.dataset.id") == hub["id"], centre)
        check("...and is announced", "Selected Hubert: 3 relations" in announced(), announced())
        check("the selected card's own label includes its count", "3 relations" in node(hub).get_attribute("aria-label"))
        page.keyboard.press("Escape")

        # --- isolated cards ---
        top_of_graph = max(page.evaluate(f"[...document.querySelectorAll('{pane} .rel-node')].map((n) => parseFloat(n.style.top))"))
        iso = page.locator(f"{pane} .rel-extras button", has_text="with no relations")
        iso.click()
        page.wait_for_selector(f"{pane} .rel-node.is-isolated")
        check("the toggle shows them in a labelled tray, below the graph, dimmed",
              node(lone1).get_attribute("class").count("is-isolated") == 1 and "No relations (3)" in page.locator(f"{pane} .rel-tray-label").text_content()
              and float(node(lone1).evaluate("(n) => n.style.top")[:-2]) > top_of_graph and iso.get_attribute("aria-pressed") == "true")
        check("a tray card says it has no relations, and selects like any card",
              "No relations" in node(lone1).get_attribute("aria-label"))
        node(lone1).click()
        page.wait_for_timeout(200)
        check("...selected", "Lonely One" in page.locator(f"{pane} .rel-centre").inner_text())
        check("names and contrast with the tray", not page.evaluate(UNNAMED, pane) and not page.evaluate(CONTRAST, pane), str(page.evaluate(CONTRAST, pane)))
        page.screenshot(path=str(shots / "f6-tray.png"))
        page.keyboard.press("Escape")

        # --- groups ---
        page.locator(f"{pane} .rel-extras button", has_text="groups").click()
        items = page.evaluate("[...document.querySelectorAll('.menu .menu-item')].map((b) => b.textContent)")
        check("the groups menu lists each group with its size", any(i.startswith("4 cards") for i in items) and any(i.startswith("2 cards") for i in items), str(items))
        page.locator(".menu .menu-item", has_text="2 cards").click()
        page.wait_for_timeout(400)
        check("choosing a group dims the rest and says so", node(hub).get_attribute("class").count("is-dimmed") == 1
              and node(d1).get_attribute("class").count("is-dimmed") == 0 and "showing a group of 2" in page.locator(f"{pane} .rel-summary").inner_text())
        zoom = page.locator(f"{pane} .rel-zoom-label").inner_text()
        check("...and fits the view to it (zoomed in)", int(zoom[:-1]) > 100, zoom)
        page.locator(f"{pane} .rel-extras button", has_text="groups").click()
        page.locator(".menu .menu-item", has_text="All groups").click()
        page.wait_for_timeout(300)

        # --- mentions layer ---
        check("before the mentions layer, Writer is a card with no relations", node(writer).get_attribute("class").count("is-isolated") == 1)
        page.locator(f"{pane} .rel-filter").click()
        page.locator(".menu .menu-item", has_text="Mentions").click()
        page.wait_for_function(MENTION_LINES + ".length > 0")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        check("the mentions layer draws dashed arrows (and announces them)", len(page.evaluate(MENTION_LINES)) == 1
              and page.evaluate(MENTION_LINES)[0]["arrow"] is True and "mention link" in announced(), announced())
        check("isolated is measured over the layers that are on: Writer isn't any more",
              node(writer).get_attribute("class").count("is-isolated") == 0 and "2 with no relations" in extras.inner_text(), extras.inner_text())
        node(hub).click()
        page.wait_for_timeout(300)
        centre = page.locator(f"{pane} .rel-centre").inner_text()
        check("the selection label counts relations and mentions apart, with those by tag", "3 relations" in centre and "3 mentions (1 by tag)" in centre, centre)
        label = page.locator(f"{pane} .rel-edge-label.is-mention.is-lit").inner_text()
        check("...and the lit mention arrow is labelled with its counts", label == "3 mentions (1 by tag)", label)
        check("names and contrast with mentions", not page.evaluate(UNNAMED, pane) and not page.evaluate(CONTRAST, pane), str(page.evaluate(CONTRAST, pane)))
        page.screenshot(path=str(shots / "f6-mentions.png"))
        page.keyboard.press("Escape")

        # --- scope ---
        page.locator(f"{pane} .rel-filter").click()
        page.locator(".menu .menu-item", has_text="#Coast").click()
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
        shown = sorted(page.evaluate(f"[...document.querySelectorAll('{pane} .rel-node:not(.is-isolated)')].map((n) => n.textContent)"))
        check("a tag narrows the graph to cards with it", shown == ["Bree", "Hubert"], str(shown))
        page.locator(f"{pane} .rel-filter").click()
        page.locator(".menu .menu-item", has_text="#Coast").click()
        page.locator(".menu .menu-item", has_text="Coastal").click()
        page.keyboard.press("Escape")
        page.wait_for_timeout(800)
        shown = sorted(page.evaluate(f"[...document.querySelectorAll('{pane} .rel-node:not(.is-isolated)')].map((n) => n.textContent)"))
        check("a saved filter narrows it to the cards the filter matches", shown == ["Bree", "Hubert"], str(shown))
        api.delete(f"{W}/documents/{flt['id']}")
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.wait_for_timeout(1000)
        summary = page.locator(f"{pane} .rel-summary").inner_text()
        check("a deleted saved filter is flagged and ignored, not dropped", "no longer exists" in summary
              and page.locator(f"{pane} .rel-node:not(.is-isolated)").count() > 2, summary)
        page.locator(f"{pane} .rel-summary .link-button", has_text="Clear").click()
        page.wait_for_timeout(500)

        # --- the outline: everything new is here ---
        page.locator(f"{pane} .rel-mode", has_text="Outline").click()
        page.wait_for_selector(f"{pane} .rel-outline-extra")
        heads = page.evaluate(f"[...document.querySelectorAll('{pane} .rel-outline-extra h3')].map((h) => h.textContent)")
        check("the Outline has Most connected, Groups, Isolated and Mentions", heads == ["Most connected", "Groups (2)", "Isolated (2)", "Mentions (1 link)"]
              or heads[:2] == ["Most connected", "Groups (2)"] and any(h.startswith("Isolated") for h in heads) and any(h.startswith("Mentions") for h in heads), str(heads))
        hubs_text = page.locator(f"{pane} .rel-outline-extra").first.inner_text()
        check("...with each card's connections", "Hubert" in hubs_text and "3 relations · 3 mentions (1 by tag)" in hubs_text, hubs_text[:200])
        page.locator(f"{pane} .rel-outline-extra summary").first.focus()
        page.keyboard.press("Enter")
        check("a group's members open with the keyboard (details)", page.locator(f"{pane} .rel-outline-extra details[open]").count() == 1)
        page.locator(f"{pane} .rel-outline-extra", has_text="Most connected").locator("button", has_text="Select in graph").first.focus()
        page.keyboard.press("Enter")
        page.wait_for_timeout(400)
        check("Select in graph switches to the graph with the card focused",
              page.locator(f"{pane} .rel-mode.is-on").inner_text() == "Graph" and page.evaluate("document.activeElement.dataset.id") == hub["id"])
        ring = page.evaluate(FOCUS)
        check("...with a focus ring", ring["ring"], str(ring))
        page.locator(f"{pane} .rel-mode", has_text="Outline").click()
        page.wait_for_selector(f"{pane} .rel-outline-extra")
        check("centred on a card, the Outline points to the world's connections", "Connections" in page.locator(f"{pane} .rel-outline-extra h3").first.inner_text())
        page.locator(f"{pane} .rel-outline-extra button", has_text="Show the whole world").click()
        page.wait_for_selector(f"{pane} .rel-outline-extra >> text=Groups (2)")
        page.locator(f"{pane} .rel-outline-extra", has_text="Groups").locator("button", has_text="Show in graph").nth(1).click()
        page.wait_for_timeout(400)
        check("Show in graph (Outline) shows that group", "showing a group of 2" in page.locator(f"{pane} .rel-summary").inner_text())
        page.locator(f"{pane} .rel-mode", has_text="Outline").click()
        page.wait_for_selector(f"{pane} .rel-outline-extra")
        check("names and contrast in the Outline", not page.evaluate(UNNAMED, pane) and not page.evaluate(CONTRAST, pane), str(page.evaluate(CONTRAST, pane)))
        page.locator(f"{pane} .rel-mode", has_text="Graph").click()

        # --- saved as a tree, the options come back ---
        page.locator(f"{pane} .rel-save").click()
        page.locator("dialog.dialog input").fill("Connections tree")
        page.locator("dialog.dialog button[type=submit]").click()
        page.wait_for_function("worldbuilder.workspace.activePane.tabKey.startsWith('tree:')")
        tree_id = page.evaluate("worldbuilder.workspace.activePane.tabKey").split(":", 1)[1]
        page.wait_for_timeout(800)
        data = api.get(f"{W}/documents/{tree_id}").json()["data"]
        check("Save as tree keeps the new options", data["size_by_degree"] is True and data["mentions"] is True
              and data["show_isolated"] is True and data["group"], str({k: data[k] for k in ("size_by_degree", "mentions", "show_isolated", "group")}))
        page.reload()
        page.wait_for_function(MENTION_LINES + ".length > 0", timeout=15000)
        check("...and they're back after a reload", page.locator(f"{pane} .rel-node.is-isolated").count() == 2
              and page.locator(f"{pane} .rel-node.is-dimmed").count() > 0)

        check("no page or console errors", not errors, "; ".join(errors[:3]))
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
print(f"\n{sum(results)} of {len(results)} passed")
