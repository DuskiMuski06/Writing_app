"""§24 phase 2: the relations view's hierarchy (org-chart) layout, in Edge.

    p24_hierarchy.py [screenshot dir] [--only sections]

A throwaway world on the scratch server (port 8765), deleted at the end; Ember
Tide, and all six styles once for the layout's own surface. Placeholder names.
Sections: layout, toolbar, fold, keys, saved, outline, styles."""
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from probes import CONTRAST, UNNAMED  # noqa: E402

args = sys.argv[1:]
ONLY = None
if "--only" in args:
    i = args.index("--only")
    ONLY = set(args[i + 1].split(","))
    del args[i:i + 2]
SHOTS = Path(args[0]) if args else None
STYLES = ["classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"]
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def wanted(section):
    return ONLY is None or section in ONLY


# --- the world: an order five levels deep, a card in two groups, a loop, Leaders ---
world = api.post("/api/worlds", json={"name": "Hierarchy layout check"}).json()["id"]
W = f"/api/worlds/{world}"
api.patch(W, json={"style": "ember-tide"})
IDS = {}
for name in ["Empire", "Realm", "Guild", "Court", "Alder", "Birch", "Cedar", "Smiths", "Masons", "Both", "Page"]:
    IDS[name] = api.post(f"{W}/cards", json={"type": "faction", "title": name}).json()["id"]
IDS["Hero Person"] = api.post(f"{W}/cards", json={"type": "character", "title": "Hero Person"}).json()["id"]
api.patch(f"{W}/cards/{IDS['Guild']}", json={"fields": {"leader": IDS["Hero Person"]}}).raise_for_status()


def link(a, b, rel="member-of"):
    api.post(f"{W}/cards/{IDS[a]}/links", json={"target_card_id": IDS[b], "relation": rel}).raise_for_status()


for a, b in [("Realm", "Empire"), ("Guild", "Realm"), ("Court", "Realm"), ("Page", "Court"), ("Alder", "Guild"), ("Birch", "Guild"),
             ("Cedar", "Guild"), ("Smiths", "Alder"), ("Masons", "Alder"), ("Both", "Birch"), ("Both", "Cedar"),
             ("Guild", "Smiths")]:  # the last: a loop (Guild inside its own member)
    link(a, b)
link("Guild", "Court", "ally-of")  # another relation: never drawn here
NAME = {v: k for k, v in IDS.items()}

VIEW = "worldbuilder.workspace.activePane.view"
REL = f"({VIEW}.relations || {VIEW})"
PANE = ".pane.is-active"


def fresh(context):
    page = context.new_page()
    page.on("dialog", lambda d: d.accept())
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.goto(f"{BASE}/worlds/{world}")
    page.wait_for_selector(".doc-group")
    return page


def hierarchy_open(page, focus="Guild"):
    """A fresh live view centred on the card, in the hierarchy layout."""
    page.evaluate("localStorage.clear()")
    page.evaluate("for (const tab of [...worldbuilder.workspace.tabs]) if (tab.kind === 'relations') worldbuilder.workspace.closeTab(tab.key)")
    page.evaluate(f"worldbuilder.workspace.open('relations', '{IDS[focus]}')")
    page.wait_for_selector(f"{PANE} .rel-node")
    page.click(f"{PANE} .rel-mode[data-mode=hierarchy]")
    page.wait_for_function(f"{REL}.state.mode === 'hierarchy' && {REL}.hierarchy && !document.querySelector('{PANE} .rel-canvas').hidden")
    page.wait_for_timeout(300)


def positions(page):
    return {NAME[i]: v for i, v in page.evaluate(f"Object.fromEntries([...{REL}.layout].map(([id, at]) => [id, [at.x, at.y, at.gen]]))").items()}


def lines(page):
    return page.evaluate(f"{REL}.edgeSummary()")


def node(page, name):
    return page.locator(f"{PANE} .rel-node[data-id='{IDS[name]}']")


errors = []
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    context = browser.new_context(viewport={"width": 1500, "height": 950})
    page = fresh(context)

    if wanted("layout"):
        page.evaluate("worldbuilder.workspace.open('relations', 'world')")
        page.wait_for_selector(f"{PANE} .rel-node")
        button = page.locator(f"{PANE} .rel-mode[data-mode=hierarchy]")
        check("Hierarchy is disabled until a card is chosen, and says why", button.is_disabled()
              and "Select a card first" in (button.get_attribute("title") or ""))
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")
        hierarchy_open(page)
        pos = positions(page)
        g = {k: v[2] for k, v in pos.items()}
        check("the chain up and the tree below, each card once, on its level",
              g == {"Empire": -2, "Realm": -1, "Guild": 0, "Alder": 1, "Birch": 1, "Cedar": 1, "Smiths": 2, "Masons": 2, "Both": 2}, str(g))
        x = {k: v[0] for k, v in pos.items()}
        check("the chain in a column over the centre card", x["Empire"] == x["Realm"] == x["Guild"])
        check("members in title order, left to right", x["Alder"] < x["Birch"] < x["Cedar"] and x["Masons"] < x["Smiths"])
        check("a group centred over its members", abs(x["Guild"] - (x["Alder"] + x["Cedar"]) / 2) < 1 and abs(x["Alder"] - (x["Masons"] + x["Smiths"]) / 2) < 1)
        summary = lines(page)
        dashed = [(NAME[page.evaluate(f"{REL}.edgeItems[{i}].ids[0]")], NAME[page.evaluate(f"{REL}.edgeItems[{i}].ids[1]")], "is-loop" in l["classes"])
                  for i, l in enumerate(summary) if l["kind"] == "extra"]
        check("a card in two groups stands under the first by title, dashed to the other", ("Cedar", "Both", False) in dashed, str(dashed))
        check("the loop is found: its closing line dashed and marked", ("Smiths", "Guild", True) in dashed, str(dashed))
        check("solid lines for the rest", sum(1 for l in summary if l["kind"] == "descent") == 8)
        check("no other relation drawn (ally of), no labels", all(l["label"] == "member of" for l in summary)
              and page.locator(f"{PANE} .rel-edge-label").count() == 0)
        loop_cards = page.evaluate(f"[...document.querySelectorAll('{PANE} .rel-node.is-loop')].map((n) => n.dataset.id)")
        check("the loop's cards are marked", sorted(NAME[i] for i in loop_cards) == ["Guild", "Smiths"], str(loop_cards))
        text = page.text_content(f"{PANE} .rel-summary")
        check("the summary: cards, levels, reading, dashed and the loop",
              "8 cards around the centre card, 2 levels up and 2 down" in text and "“has member” points down" in text
              and "1 dashed" in text and "a loop" in text, text)
        check("the Leader shows on the card", node(page, "Guild").locator(".rel-node-leader").text_content() == "Leader: Hero Person")
        label = node(page, "Guild").get_attribute("aria-label")
        check("…and is said, with what it holds and the loop", "Guild, Faction, centre, leader Hero Person, 6 cards below, part of a loop." in label, label)
        check("cards say their level", "Smiths, Faction, 2 levels down" in node(page, "Smiths").get_attribute("aria-label"))
        badge = node(page, "Alder").locator(".rel-node-fold").text_content()
        check("a count badge on a card that holds others", badge == "2", badge)
        node(page, "Birch").click()
        page.wait_for_function(f"{REL}.state.focus === '{IDS['Birch']}'")
        page.wait_for_timeout(200)
        g2 = {k: v[2] for k, v in positions(page).items()}
        check("a click recentres on that card", g2.get("Birch") == 0 and g2.get("Guild") == -1 and g2.get("Both") == 1 and "Alder" not in g2, str(g2))
        page.evaluate(f"{REL}.centreOn('{IDS['Guild']}')")
        page.wait_for_timeout(200)
        page.evaluate(f"{REL}.applyFilter('hiddenTypes', ['character'], 'x')")
        page.wait_for_timeout(200)
        check("filters still apply", len(positions(page)) == 9)
        page.evaluate(f"{REL}.clearFilters()")
        if SHOTS:
            page.wait_for_timeout(300)
            page.screenshot(path=str(SHOTS / "p24_hierarchy.png"))

    if wanted("toolbar"):
        hierarchy_open(page)
        pick = page.locator(f"{PANE} select[aria-label='Relation the hierarchy is built from']")
        opts = pick.evaluate("(s) => [...s.options].map((o) => o.textContent)")
        check("built from member of by default, one-way types offered", pick.input_value() == "member-of" and "located in" in opts
              and "sibling of" not in opts, str(opts))
        check("the depth control and the family pickers are hidden", page.locator(f"{PANE} .rel-toolbar > .rel-depth").is_hidden()
              and page.locator(f"{PANE} .rel-family-tools:not(.rel-hierarchy-tools)").is_hidden())
        page.click(f"{PANE} .rel-flip")
        page.wait_for_timeout(200)
        g = {k: v[2] for k, v in positions(page).items()}
        check("Flip reads it the other way: the groups now below", page.get_attribute(f"{PANE} .rel-flip", "aria-pressed") == "true"
              and g.get("Realm") == 1 and g.get("Alder") == -1, str(g))
        page.click(f"{PANE} .rel-flip")
        page.wait_for_timeout(200)
        pick.select_option("located-in")
        page.wait_for_timeout(300)
        check("another relation: none here, so it says so", "has no “located in” relations" in page.text_content(f"{PANE} .rel-message"))
        page.click(f"{PANE} .rel-mode[data-mode=graph]")
        page.click(f"{PANE} .rel-mode[data-mode=hierarchy]")
        page.wait_for_timeout(200)
        page.select_option(f"{PANE} select[aria-label='Relation the hierarchy is built from']", "member-of")
        page.wait_for_timeout(300)
        check("back to member of", len(positions(page)) == 9)
        page.click(f"{PANE} .rel-fold-all >> text=Fold all")
        page.wait_for_timeout(200)
        check("Fold all: only the centre's members stay", sorted(positions(page)) == ["Alder", "Birch", "Cedar", "Empire", "Guild", "Realm"])
        page.click(f"{PANE} .rel-fold-all >> text=Unfold all")
        page.wait_for_timeout(200)
        check("Unfold all", len(positions(page)) == 9 and page.locator(f"{PANE} .rel-fold-all >> text=Unfold all").is_disabled())

    if wanted("fold"):
        hierarchy_open(page)
        page.evaluate(f"{REL}.setView({{ ...{REL}.view, k: 1 }})")
        box = node(page, "Alder").bounding_box()
        node(page, "Alder").locator(".rel-node-fold").click()
        page.wait_for_timeout(200)
        names = positions(page)
        check("the badge folds the branch", "Smiths" not in names and "Masons" not in names and page.evaluate(f"{REL}.state.focus") == IDS["Guild"])
        check("…shows +2 on the folded card", node(page, "Alder").locator(".rel-node-fold").text_content() == "+2"
              and "is-folded" in node(page, "Alder").get_attribute("class"))
        after = node(page, "Alder").bounding_box()
        check("…and the card stays where it was on screen", abs(after["x"] + after["width"] / 2 - box["x"] - box["width"] / 2) < 2 and abs(after["y"] - box["y"]) < 2, f"{box} {after}")
        check("…said on the card", "2 cards below, folded" in node(page, "Alder").get_attribute("aria-label"))
        node(page, "Alder").locator(".rel-node-fold").click()
        page.wait_for_timeout(200)
        check("and unfolds it", "Smiths" in positions(page))
        node(page, "Alder").focus()
        page.keyboard.press("Space")
        page.wait_for_timeout(150)
        check("Space folds", "Smiths" not in positions(page) and page.evaluate("document.activeElement.dataset.id") == IDS["Alder"])
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(150)
        check("Right unfolds a folded card", "Smiths" in positions(page) and page.evaluate("document.activeElement.dataset.id") == IDS["Alder"])
        page.keyboard.press("ArrowLeft")
        page.wait_for_timeout(150)
        check("Left folds an open one", "Smiths" not in positions(page))
        page.keyboard.press("ArrowLeft")
        check("Left on a folded card moves along the row (none to its left)", page.evaluate("document.activeElement.dataset.id") == IDS["Alder"])
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        check("Right on a folded card unfolds, then on an open one moves on", page.evaluate("document.activeElement.dataset.id") == IDS["Birch"])
        node(page, "Masons").focus()
        page.keyboard.press("Space")
        page.wait_for_timeout(200)
        check("Space on a card that holds nothing centres on it", page.evaluate(f"{REL}.state.focus") == IDS["Masons"])

    if wanted("keys"):
        hierarchy_open(page)
        node(page, "Guild").focus()
        page.keyboard.press("ArrowUp")
        check("Up goes to the card above", page.evaluate("document.activeElement.dataset.id") == IDS["Realm"])
        ring = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        check("the usual focus ring", ring == "solid", ring)
        node(page, "Guild").focus()
        page.keyboard.press("ArrowDown")
        check("Down goes to the nearest card below", page.evaluate("document.activeElement.dataset.id") == IDS["Birch"])
        node(page, "Smiths").focus()
        page.keyboard.press("ArrowLeft")
        check("Left along the level", page.evaluate("document.activeElement.dataset.id") == IDS["Masons"])
        page.keyboard.press("Shift+Space")
        page.wait_for_timeout(200)
        check("Shift+Space centres", page.evaluate(f"{REL}.state.focus") == IDS["Masons"])
        page.evaluate(f"{REL}.centreOn('{IDS['Guild']}')")
        page.wait_for_timeout(200)
        node(page, "Guild").focus()
        panes = page.evaluate("worldbuilder.workspace.panes.length")
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.workspace.panes.length > {panes}")
        check("Enter opens the card beside", page.evaluate("worldbuilder.workspace.activeKey()").startswith("card:"))
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")
        help_text = page.evaluate(f"document.getElementById(document.querySelector('{PANE} .rel-canvas').getAttribute('aria-describedby')).textContent")
        check("the canvas describes the hierarchy's keys", "Space folds or unfolds a branch" in help_text, help_text)

    if wanted("saved"):
        hierarchy_open(page)
        node(page, "Alder").locator(".rel-node-fold").click()
        page.click(f"{PANE} .rel-save")
        page.wait_for_selector("dialog[open] input")
        check("the suggested name", page.input_value("dialog[open] input") == "Guild hierarchy")
        page.fill("dialog[open] input", "Hierarchy check tree")
        page.keyboard.press("Enter")
        page.wait_for_function("worldbuilder.workspace.activeKey()?.startsWith('tree:')")
        tree = page.evaluate("worldbuilder.workspace.activeKey()").split(":", 1)[1]
        data = api.get(f"{W}/documents/{tree}").json()["data"]
        check("Save as tree… keeps the hierarchy and its folds", data["mode"] == "hierarchy" and data["hierarchy_collapsed"] == [IDS["Alder"]]
              and data["hierarchy_relation"] == "" and data["hierarchy_flip"] is False, str(data))
        page.wait_for_function(f"{REL}?.hierarchy")
        other = fresh(context)
        other.evaluate(f"worldbuilder.workspace.open('tree', '{tree}')")
        other.wait_for_function(f"{REL}?.state.mode === 'hierarchy'", timeout=10000)
        page.click(f"{PANE} .rel-node[data-id='{IDS['Alder']}'] .rel-node-fold")
        other.wait_for_function(f"{REL}.state.hierarchyCollapsed.length === 0", timeout=10000)
        check("another window follows the change", True)
        time.sleep(1)
        check("autosaved", api.get(f"{W}/documents/{tree}").json()["data"]["hierarchy_collapsed"] == [])
        other.close()
        page.reload()
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('tree', '{tree}')")
        page.wait_for_function(f"{REL}?.hierarchy", timeout=10000)
        check("the saved tree reopens in the hierarchy", page.evaluate(f"{REL}.state.mode") == "hierarchy")

    if wanted("outline"):
        hierarchy_open(page)
        node(page, "Alder").locator(".rel-node-fold").click()
        page.click(f"{PANE} .rel-mode[data-mode=outline]")
        page.wait_for_selector(f"{PANE} .rel-outline-hierarchy")
        heads = page.evaluate(f"[...document.querySelectorAll('{PANE} .rel-outline-hierarchy h4')].map((h) => h.textContent)")
        check("the Outline lists the hierarchy first: above, then centre and below", heads == ["Above", "Centre and below"], str(heads))
        chain = page.evaluate(f"[...document.querySelectorAll('{PANE} .rel-outline-hierarchy ol > li')].map((l) => l.textContent)")
        check("the chain from the top", chain == ["Empire", "Realm"], str(chain))
        rows = page.evaluate(f"""(() => {{ const li = [...document.querySelectorAll('{PANE} .rel-outline-hierarchy li')]
          .find((l) => l.querySelector(':scope > .rel-family-row')?.textContent.startsWith('Guild'));
          return [li.querySelector(':scope > .rel-family-row').textContent, li.querySelector(':scope > ul').getAttribute('aria-label'),
            [...li.querySelectorAll(':scope > ul > li > .rel-family-row')].map((r) => r.textContent)]; }})()""")
        check("members nested under their group, with Leader, loop and folds", rows[0].startswith("Guildleader Hero Personpart of a loop")
              and rows[1] == "Inside Guild" and rows[2][0] == "Alder2 cards below, folded" and rows[2][1] == "Birch", str(rows))
        faults = page.evaluate(UNNAMED, PANE) + page.evaluate(CONTRAST, PANE)
        check("Outline: no unnamed controls, no low contrast", not faults, "; ".join(faults[:3]))
        page.click(f"{PANE} .rel-mode[data-mode=tree]")
        page.click(f"{PANE} .rel-mode[data-mode=outline]")
        page.wait_for_timeout(200)
        check("from another layout the Outline is as before", page.locator(f"{PANE} .rel-outline-hierarchy").count() == 0)

    if wanted("styles"):
        faults = []
        for style in STYLES:
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            hierarchy_open(page)
            node(page, "Alder").locator(".rel-node-fold").click()
            page.evaluate(f"document.querySelector('{PANE} .rel-node[data-id=\"{IDS['Guild']}\"]').focus()")
            found = page.evaluate(UNNAMED, PANE) + page.evaluate(CONTRAST, PANE)
            faults += [f"{style}: {f}" for f in found]
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"p24_hierarchy_{style}.png"))
        api.patch(W, json={"style": "ember-tide"})
        check("all six styles: the hierarchy, its badges, Leaders and toolbar named and legible", not faults, "; ".join(faults[:4]))

    check("no page or console errors", not errors, "; ".join(errors[:4]))
    browser.close()

api.delete(W)
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
