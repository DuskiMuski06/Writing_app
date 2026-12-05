"""§24 phase 1: the relations view's family layout, in Edge.

    p24_family.py [screenshot dir] [--only sections]

A throwaway world on the scratch server (port 8765), deleted at the end; Ember
Tide, and all six styles once for the layout's own surface. Placeholder names.
Sections: layout, toolbar, offer, keys, saved, outline, styles."""
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from probes import CONTRAST, UNNAMED  # noqa: E402

SECTIONS = ["layout", "toolbar", "offer", "keys", "saved", "outline", "styles"]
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


# --- the world: three generations up and down, partners, half and bracketed siblings ---
world = api.post("/api/worlds", json={"name": "Family layout check"}).json()["id"]
W = f"/api/worlds/{world}"
api.patch(W, json={"style": "ember-tide"})
person = api.post(f"{W}/card-types", json={"name": "Person", "fields": [{"label": "Born", "kind": "world_date"}]}).json()
BORN = person["fields"][0]["key"]
IDS = {}
for name, year in [("Gran A", 10), ("Gran B", 12), ("Parent One", 40), ("Parent Two", 42), ("Other Mate", 45), ("Focus Card", 70),
                   ("Elder Sib", 65), ("Younger Sib", 75), ("Half Sib", 72), ("Mate M", 71), ("Mate N", 73), ("Kid Late", 100),
                   ("Kid Early", 95), ("Kid Three", 98), ("Kid Mate", 96), ("Grandkid", 125), ("Bracket Sib", None)]:
    fields = {BORN: {"era": "year", "year": year}} if year else {}
    IDS[name] = api.post(f"{W}/cards", json={"type": person["id"], "title": name, "fields": fields}).json()["id"]


def link(a, b, rel):
    api.post(f"{W}/cards/{IDS[a]}/links", json={"target_card_id": IDS[b], "relation": rel}).raise_for_status()


for a, b in [("Gran A", "Gran B"), ("Parent One", "Parent Two"), ("Parent One", "Other Mate"), ("Focus Card", "Mate M"),
             ("Focus Card", "Mate N"), ("Kid Early", "Kid Mate")]:
    link(a, b, "partner-of")
for a, b in [("Gran A", "Parent One"), ("Gran B", "Parent One"), ("Parent One", "Focus Card"), ("Parent Two", "Focus Card"),
             ("Parent One", "Elder Sib"), ("Parent Two", "Elder Sib"), ("Parent One", "Younger Sib"), ("Parent Two", "Younger Sib"),
             ("Parent One", "Half Sib"), ("Other Mate", "Half Sib"), ("Focus Card", "Kid Late"), ("Mate M", "Kid Late"),
             ("Focus Card", "Kid Early"), ("Mate M", "Kid Early"), ("Focus Card", "Kid Three"), ("Mate N", "Kid Three"),
             ("Kid Early", "Grandkid"), ("Kid Mate", "Grandkid"), ("Gran A", "Kid Mate")]:  # the last: shared ancestry
    link(a, b, "parent-of")
link("Focus Card", "Bracket Sib", "sibling-of")
link("Focus Card", "Parent One", "ally-of")  # not a family relation: never drawn here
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


def family_open(page, focus="Focus Card"):
    """A fresh live view centred on the card, in the family layout (any older
    relations tab is closed first, so no settings carry over)."""
    page.evaluate("localStorage.clear()")
    page.evaluate("for (const tab of [...worldbuilder.workspace.tabs]) if (tab.kind === 'relations') worldbuilder.workspace.closeTab(tab.key)")
    page.evaluate(f"worldbuilder.workspace.open('relations', '{IDS[focus]}')")
    page.wait_for_selector(f"{PANE} .rel-node")
    page.click(f"{PANE} .rel-mode[data-mode=family]")
    page.wait_for_function(f"{REL}.state.mode === 'family' && {REL}.family && !document.querySelector('{PANE} .rel-canvas').hidden")
    page.wait_for_timeout(300)


def positions(page):
    return page.evaluate(f"Object.fromEntries([...{REL}.layout].map(([id, at]) => [id, [at.x, at.y, at.gen]]))")


def lines(page):
    return page.evaluate(f"{REL}.edgeSummary()")


errors = []
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    context = browser.new_context(viewport={"width": 1500, "height": 950})
    page = fresh(context)

    if wanted("layout"):
        page.evaluate("worldbuilder.workspace.open('relations', 'world')")
        page.wait_for_selector(f"{PANE} .rel-node")
        family_button = page.locator(f"{PANE} .rel-mode[data-mode=family]")
        check("Family is disabled until a card is chosen, and says why", family_button.is_disabled()
              and "Select a card first" in (family_button.get_attribute("title") or ""))
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")
        family_open(page)
        pos = positions(page)
        g = {NAME[i]: v[2] for i, v in pos.items()}
        check("every family card drawn once, in its generation",
              len(pos) == 17 and g["Gran A"] == -2 and g["Parent One"] == -1 and g["Focus Card"] == 0 and g["Half Sib"] == 0
              and g["Bracket Sib"] == 0 and g["Kid Early"] == 1 and g["Kid Mate"] == 1 and g["Grandkid"] == 2, str(g))
        x = {NAME[i]: v[0] for i, v in pos.items()}
        y = {NAME[i]: v[1] for i, v in pos.items()}
        check("rows top to bottom", y["Gran A"] < y["Parent One"] < y["Focus Card"] < y["Kid Early"] < y["Grandkid"])
        check("siblings by World date: elder left of the centre, younger right",
              x["Elder Sib"] < x["Focus Card"] < x["Younger Sib"] and x["Kid Early"] < x["Kid Late"])
        check("partners side by side: the first (by date) right, the next left", y["Mate M"] == y["Focus Card"] == y["Mate N"]
              and x["Mate N"] < x["Focus Card"] < x["Mate M"])
        check("a half-sibling's other parent beside the parent they share", g["Other Mate"] == -1 and x["Other Mate"] < x["Parent One"] < x["Parent Two"])
        check("the sibling known only from sibling-of stands beyond the rest", x["Bracket Sib"] == max(v for k, v in x.items() if g[k] == 0))
        summary = lines(page)
        kinds = {}
        for line in summary:
            kinds[line["kind"]] = kinds.get(line["kind"], 0) + 1
        check("lines: partners, children, a bracket, one dashed (shared ancestry)",
              kinds.get("partner") == 6 and kinds.get("bracket") == 1 and kinds.get("extra") == 1 and kinds.get("descent") == 9, str(kinds))
        check("the dashed line is the extra parent line, marked", any("is-extra" in l["classes"] and l["kind"] == "extra" for l in summary))
        check("no other relation is drawn (ally of)", all(l["label"] in ("parent of", "partner of", "sibling of") for l in summary))
        text = page.text_content(f"{PANE} .rel-summary")
        check("the summary counts cards, generations and the dashed line",
              "16 cards around the centre card, 2 generations up and 2 down" in text and "1 dashed" in text, text)
        labels = page.evaluate(f"[...document.querySelectorAll('{PANE} .rel-node')].map((n) => n.getAttribute('aria-label'))")
        check("cards say their generation", any("Gran A, Person, grandparents' generation." in l for l in labels)
              and any("Focus Card, Person, centre." in l for l in labels) and any("Grandkid, Person, grandchildren's generation." in l for l in labels))
        check("no edge labels in this layout", page.locator(f"{PANE} .rel-edge-label").count() == 0)
        page.click(f"{PANE} .rel-node[data-id='{IDS['Kid Early']}']")
        page.wait_for_function(f"{REL}.state.focus === '{IDS['Kid Early']}'")
        page.wait_for_timeout(200)
        g2 = {NAME[i]: v[2] for i, v in positions(page).items()}
        check("a click recentres the family on that card", g2.get("Focus Card") == -1 and g2.get("Grandkid") == 1 and g2.get("Kid Early") == 0, str(g2))
        page.evaluate(f"{REL}.centreOn('{IDS['Focus Card']}')")
        page.wait_for_timeout(200)
        page.evaluate(f"{REL}.applyFilter('hiddenRelations', ['partner-of'], 'x')")
        page.wait_for_timeout(200)
        g3 = {NAME[i]: v[2] for i, v in positions(page).items()}
        # Partners who are also a child's other parent still stand beside: they're parents.
        check("filters still apply (partner of hidden: no partner lines; every partner here is also a child's other parent, so still beside)",
              not any(l["kind"].startswith("partner") for l in lines(page)) and "Mate N" in g3, str(g3))
        page.evaluate(f"{REL}.clearFilters()")
        if SHOTS:
            page.evaluate(f"{REL}.centreOn('{IDS['Focus Card']}')")
            page.wait_for_timeout(400)
            page.screenshot(path=str(SHOTS / "p24_family.png"))

    if wanted("toolbar"):
        family_open(page)
        picks = page.evaluate(f"""[...document.querySelectorAll('{PANE} .rel-family-tools select')].map((s) => [s.getAttribute('aria-label'), s.value,
          [...s.options].map((o) => o.textContent)])""")
        names = [p[0] for p in picks]
        check("pickers for parent and partner, and generations up and down, named",
              names == ["Relation read as parent", "Relation read as partner", "Generations up", "Generations down"], str(names))
        check("defaults: parent of, partner of, 2 up, 2 down", [p[1] for p in picks] == ["parent-of", "partner-of", "2", "2"], str([p[1] for p in picks]))
        check("parents offer one-way types, partners two-way ones", "member of" in picks[0][2] and "partner of" not in picks[0][2]
              and "sibling of" in picks[1][2] and "parent of" not in picks[1][2])
        check("generations 1 to 6", picks[2][2] == [f"{n} up" for n in range(1, 7)])
        page.select_option(f"{PANE} select[aria-label='Generations up']", "1")
        page.wait_for_timeout(200)
        g = {NAME[i]: v[2] for i, v in positions(page).items()}
        check("1 up: the grandparents go", "Gran A" not in g and "Parent One" in g)
        page.select_option(f"{PANE} select[aria-label='Generations down']", "1")
        page.wait_for_timeout(200)
        check("1 down: the grandchild goes", "Grandkid" not in {NAME[i] for i in positions(page)})
        check("the depth control is hidden in this layout", page.locator(f"{PANE} .rel-toolbar > .rel-depth").is_hidden())
        page.select_option(f"{PANE} select[aria-label='Generations up']", "2")
        page.select_option(f"{PANE} select[aria-label='Generations down']", "2")
        # A renamed type keeps working (its id doesn't change).
        types = api.get(f"{W}/relation-types").json()
        renamed = [{**t, "label": "begetter of"} if t["id"] == "parent-of" else t for t in types]
        api.put(f"{W}/relation-types", json=renamed).raise_for_status()
        page.evaluate("worldbuilder.store.refreshWorld()")
        page.wait_for_function(f"[...document.querySelector('{PANE} select[aria-label=\"Relation read as parent\"]').options].some((o) => o.textContent === 'begetter of')", timeout=5000)
        check("a renamed parent type: same cards, picker shows its new name", len(positions(page)) == 17)
        api.put(f"{W}/relation-types", json=types).raise_for_status()
        page.evaluate("worldbuilder.store.refreshWorld()")
        page.wait_for_timeout(600)
        page.select_option(f"{PANE} select[aria-label='Relation read as parent']", "member-of")
        page.wait_for_timeout(300)
        g = {NAME[i]: v[2] for i, v in positions(page).items()}
        check("another parent relation is read instead (none here: only the centre row)", set(g.values()) == {0} and "Mate M" in g, str(g))
        page.click(f"{PANE} .rel-mode[data-mode=graph]")
        page.wait_for_timeout(200)
        page.click(f"{PANE} .rel-mode[data-mode=family]")
        page.wait_for_timeout(200)
        page.select_option(f"{PANE} select[aria-label='Relation read as parent']", "parent-of")
        page.wait_for_timeout(300)
        check("back to parent of", len(positions(page)) == 17)

    if wanted("offer"):
        # A world with no "partner of" type: the layout offers to add it.
        types = api.get(f"{W}/relation-types").json()
        api.put(f"{W}/relation-types", json=[t for t in types if t["id"] != "partner-of"]).raise_for_status()
        page.evaluate("worldbuilder.store.refreshWorld()")
        family_open(page)
        offer = page.locator(f"{PANE} .rel-offer")
        try:
            offer.wait_for(state="visible", timeout=5000)  # the view reloads the types 400 ms after the world changes
        except Exception:
            pass
        check("the offer shows when the world lacks the type", offer.is_visible() and offer.text_content() == "Add a “partner of” relation type")
        offer.click()
        page.wait_for_function(f"!document.querySelector('{PANE} .rel-offer').offsetParent", timeout=5000)
        ids = [t["id"] for t in api.get(f"{W}/relation-types").json()]
        check("one click adds it (two-way)", "partner-of" in ids
              and next(t for t in api.get(f"{W}/relation-types").json() if t["id"] == "partner-of")["symmetric"])
        toast = page.locator(".toast", has_text="Added the “partner of” relation type.")
        check("…with an Undo toast", toast.count() == 1)
        toast.locator("button", has_text="Undo").click()
        time.sleep(0.8)
        check("Undo puts the types back", "partner-of" not in [t["id"] for t in api.get(f"{W}/relation-types").json()])
        page.wait_for_function(f"document.querySelector('{PANE} .rel-offer')?.offsetParent", timeout=5000)
        page.click(f"{PANE} .rel-offer-dismiss")
        page.wait_for_timeout(200)
        check("the offer can be dismissed, focus kept in the toolbar", offer.is_hidden()
              and page.evaluate("document.activeElement.getAttribute('aria-label')") == "Relation read as partner")
        page.reload()
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('relations', '{IDS['Focus Card']}')")
        page.wait_for_selector(f"{PANE} .rel-node")
        page.click(f"{PANE} .rel-mode[data-mode=family]")
        page.wait_for_timeout(500)
        check("…and stays dismissed in this world", page.locator(f"{PANE} .rel-offer").is_hidden())
        check("an existing world was never changed by itself", "partner-of" not in [t["id"] for t in api.get(f"{W}/relation-types").json()])
        api.put(f"{W}/relation-types", json=types).raise_for_status()
        page.evaluate("localStorage.clear()")
        page.evaluate("worldbuilder.store.refreshWorld()")
        page.wait_for_timeout(500)

    if wanted("keys"):
        family_open(page)
        node = page.locator(f"{PANE} .rel-node[data-id='{IDS['Focus Card']}']")
        node.focus()
        page.keyboard.press("ArrowUp")
        up = page.evaluate("document.activeElement.dataset.id")
        check("Up goes to a parent", NAME.get(up) in ("Parent One", "Parent Two"), NAME.get(up))
        ring = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        check("the usual focus ring", ring == "solid", ring)
        page.keyboard.press("ArrowUp")
        check("Up again, a grandparent", NAME.get(page.evaluate("document.activeElement.dataset.id")) in ("Gran A", "Gran B"))
        node.focus()
        page.keyboard.press("ArrowDown")
        down = NAME.get(page.evaluate("document.activeElement.dataset.id"))
        check("Down goes to a child", down in ("Kid Early", "Kid Late", "Kid Three"), down)
        node.focus()
        row = page.evaluate(f"{REL}.family.generations.get(0)")
        i = row.index(IDS["Focus Card"])
        page.keyboard.press("ArrowRight")
        right = page.evaluate("document.activeElement.dataset.id")
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("ArrowLeft")
        left = page.evaluate("document.activeElement.dataset.id")
        check("Left and Right along the row (a sibling or partner)", right == row[i + 1] and left == row[i - 1], f"{NAME.get(right)} {NAME.get(left)}")
        panes = page.evaluate("worldbuilder.workspace.panes.length")
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.workspace.panes.length > {panes}")
        check("Enter opens the card beside", page.evaluate("worldbuilder.workspace.activeKey()").startswith("card:"))
        page.evaluate("worldbuilder.workspace.closeTab(worldbuilder.workspace.activeKey())")

    if wanted("saved"):
        family_open(page)
        page.select_option(f"{PANE} select[aria-label='Generations up']", "3")
        page.click(f"{PANE} .rel-save")
        page.wait_for_selector("dialog[open] input")
        page.fill("dialog[open] input", "Family check tree")
        page.keyboard.press("Enter")
        page.wait_for_function("worldbuilder.workspace.activeKey()?.startsWith('tree:')")
        tree = page.evaluate("worldbuilder.workspace.activeKey()").split(":", 1)[1]
        data = api.get(f"{W}/documents/{tree}").json()["data"]
        check("Save as tree… keeps the family settings", data["mode"] == "family" and data["family_up"] == 3 and data["family_down"] == 2
              and data["focus"] == IDS["Focus Card"], str({k: data[k] for k in ("mode", "family_up", "family_down")}))
        page.wait_for_function(f"{REL}?.family")
        other = fresh(context)
        other.evaluate(f"worldbuilder.workspace.open('tree', '{tree}')")
        other.wait_for_function(f"{REL}?.state.mode === 'family'", timeout=10000)
        page.select_option(f"{PANE} select[aria-label='Generations down']", "1")
        other.wait_for_function(f"{REL}.state.familyDown === 1", timeout=10000)
        check("another window follows the change", True)
        time.sleep(1)
        check("autosaved", api.get(f"{W}/documents/{tree}").json()["data"]["family_down"] == 1)
        other.close()
        page.reload()
        page.wait_for_selector(".doc-group")
        page.evaluate(f"worldbuilder.workspace.open('tree', '{tree}')")
        page.wait_for_function(f"{REL}?.family", timeout=10000)
        check("the saved tree reopens in the family layout", page.evaluate(f"{REL}.state.familyUp") == 3)

    if wanted("outline"):
        family_open(page)
        page.click(f"{PANE} .rel-mode[data-mode=outline]")
        page.wait_for_selector(f"{PANE} .rel-outline-family")
        heads = page.evaluate(f"[...document.querySelectorAll('{PANE} .rel-outline-family h4')].map((h) => h.textContent)")
        check("the Outline lists the family first: ancestors, centre row, descendants", heads == ["Ancestors", "Centre row", "Descendants"], str(heads))
        nested = page.evaluate(f"""(() => {{ const li = [...document.querySelectorAll('{PANE} .rel-outline-family li')]
          .find((l) => l.querySelector(':scope > .rel-family-row')?.textContent.includes('Parent One'));
          return [...li.querySelectorAll(':scope > ul > li > .rel-family-row')].map((r) => r.textContent); }})()""")
        check("ancestors nested: Parent One's parents under it", sorted(nested) == ["Gran A", "Gran B"], str(nested))
        kid = page.evaluate(f"""(() => {{ const li = [...document.querySelectorAll('{PANE} .rel-outline-family li')]
          .find((l) => l.querySelector(':scope > .rel-family-row')?.textContent.startsWith('Kid Early'));
          return [li.querySelector(':scope > .rel-family-row').textContent, li.querySelector(':scope > ul')?.getAttribute('aria-label'),
            [...li.querySelectorAll(':scope > ul > li > .rel-family-row')].map((r) => r.textContent)]; }})()""")
        check("descendants nested, with partners: Kid Early with Kid Mate, then Grandkid", kid[0] == "Kid EarlywithKid Mate"
              and kid[1] == "Children of Kid Early" and kid[2] == ["Grandkid"], str(kid))
        check("the relation groups still follow", page.locator(f"{PANE} .rel-outline-group").count() >= 1)
        faults = page.evaluate(UNNAMED, PANE) + page.evaluate(CONTRAST, PANE)
        check("Outline: no unnamed controls, no low contrast", not faults, "; ".join(faults[:3]))
        page.click(f"{PANE} .rel-mode[data-mode=tree]")
        page.click(f"{PANE} .rel-mode[data-mode=outline]")
        page.wait_for_timeout(200)
        check("from another layout the Outline is as before", page.locator(f"{PANE} .rel-outline-family").count() == 0)

    if wanted("styles"):
        faults = []
        for style in STYLES:
            api.patch(W, json={"style": style})
            page.reload()
            page.wait_for_selector(".doc-group")
            family_open(page)
            page.evaluate(f"document.querySelector('{PANE} .rel-node[data-id=\"{IDS['Focus Card']}\"]').focus()")
            found = page.evaluate(UNNAMED, PANE) + page.evaluate(CONTRAST, PANE)
            ink = page.evaluate(f"{REL}.ink")
            faults += [f"{style}: {f}" for f in found] + ([f"{style}: no line colour"] if not ink or not ink.get("edge") else [])
            if SHOTS:
                page.screenshot(path=str(SHOTS / f"p24_family_{style}.png"))
        api.patch(W, json={"style": "ember-tide"})
        check("all six styles: the family layout and its toolbar named and legible", not faults, "; ".join(faults[:4]))

    check("no page or console errors", not errors, "; ".join(errors[:4]))
    browser.close()

api.delete(W)
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
