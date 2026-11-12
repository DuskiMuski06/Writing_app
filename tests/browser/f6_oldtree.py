"""Saved relation trees from before F6 draw exactly as they did.

    f6_oldtree.py setup <scratch data/worlds dir>      a world with old-format trees; prints its id
    f6_oldtree.py capture <world id> <out.json>        what each tree draws, with the code being served
    f6_oldtree.py compare <before.json> <after.json>   identical, or what differs
    f6_oldtree.py teardown <world id>

Capture once with the code before F6 and once after, against the same world. The
trees are written as files in the old format (no F6 keys), as they'd be on disk.
"What it draws" is every card on the stage (position, size, classes), every line
(its path), the labels, the summary line and the saved zoom. The toolbar is
recorded too but not compared: F6 adds buttons to it. Placeholder names only."""
import json
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=60)

SIGNATURE = """() => {
  const pane = document.querySelector('.pane.is-active');
  const round = (n) => Math.round(n * 10) / 10;
  const view = worldbuilder.workspace.activePane?.view;
  const lines = (view?.relations || view)?.edgeSummary?.();
  const probe = document.createElement('span');
  const css = (side, value) => { probe.style[side] = value; return probe.style[side]; };
  return {
    nodes: [...pane.querySelectorAll('.rel-node')].map((n) => [n.dataset.id, round(parseFloat(n.style.left)), round(parseFloat(n.style.top)),
      n.offsetWidth, n.offsetHeight, n.className, n.getAttribute('aria-label')]).sort(),
    // Since the maps-performance job the lines are painted on a canvas: the view
    // lists them (edgeSummary) with the classes and paths their elements had, and
    // each label's place. Older builds are read from their elements. A place is
    // passed through a style, as the browser wrote the elements' own.
    edges: lines ? lines.map((l) => [l.classes, l.d]).sort()
      : [...pane.querySelectorAll('.rel-edge')].map((g) => [g.getAttribute('class'), [...g.querySelectorAll('path')].map((p) => p.getAttribute('d')).join(' ')]).sort(),
    labels: lines ? lines.map((l) => [l.label, css('left', l.left), css('top', l.top)]).sort()
      : [...pane.querySelectorAll('.rel-edge-label')].map((l) => [l.textContent, l.style.left, l.style.top]).sort(),
    summary: pane.querySelector('.rel-summary')?.textContent || '',
    transform: pane.querySelector('.rel-stage')?.style.transform || '',
    // The relation sections only: F6 adds its own sections (Most connected, Groups, …) after them.
    outline: pane.querySelector('.rel-outline')?.hidden === false
      ? [...pane.querySelectorAll('.rel-outline .rel-outline-group')].map((s) => s.textContent).join('') : '',
    outlineExtras: [...pane.querySelectorAll('.rel-outline .rel-outline-extra h3')].map((s) => s.textContent),
    toolbar: pane.querySelector('.rel-toolbar')?.textContent || '',
  };
}"""


def setup(data_dir):
    world = api.post("/api/worlds", json={"name": "Old tree check"}).json()["id"]
    W = f"/api/worlds/{world}"
    names = ["Varn", "Kalud", "Ada", "Ilan", "Rook", "Tesh", "Mira", "Oso", "Pell", "Quin", "Rhea", "Sorn", "Tull", "Uma"]
    cards = [api.post(f"{W}/cards", json={"type": ["character", "place", "item", "faction"][i % 4], "title": n}).json() for i, n in enumerate(names)]
    links = [(0, 1, "located-in"), (2, 0, "member-of"), (3, 2, "ally-of"), (4, 3, "enemy-of"), (5, 1, "located-in"), (6, 5, "parent-of"),
             (7, 6, "owns"), (8, 9, "related-to"), (9, 10, "ally-of"), (11, 12, "created-by"), (2, 3, "sibling-of")]
    for a, b, rel in links:
        api.post(f"{W}/cards/{cards[a]['id']}/links", json={"target_card_id": cards[b]["id"], "relation": rel})
    api.patch(f"{W}/cards/{cards[2]['id']}", json={"fields": {"home": cards[1]["id"]}})  # a card-reference relation
    docs = Path(data_dir) / world / "documents"
    docs.mkdir(parents=True, exist_ok=True)
    trees = {
        "old-graph-0001": {"mode": "graph", "focus": "", "depth": 2, "hidden_relations": ["enemy-of"], "hidden_types": [],
                           "fields": True, "view": {"x": 300, "y": 260, "k": 0.9}},
        "old-tree-00001": {"mode": "tree", "focus": cards[0]["id"], "depth": 2, "hidden_relations": [], "hidden_types": ["item"],
                           "fields": False, "view": None},
        "old-outline-01": {"mode": "outline", "focus": "", "depth": 1, "hidden_relations": [], "hidden_types": [], "fields": True, "view": None},
    }
    for doc_id, data in trees.items():
        (docs / f"{doc_id}.json").write_text(json.dumps({"id": doc_id, "kind": "tree", "title": doc_id, "data": data, "revision": 1,
            "schema_version": 1, "created_at": "2026-10-03T00:00:00+00:00", "updated_at": "2026-10-03T00:00:00+00:00"}), encoding="utf-8")
    print(world)


def capture(world, out):
    result = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1400, "height": 900}).new_page()
        page.on("dialog", lambda d: d.accept())
        for doc_id in ("old-graph-0001", "old-tree-00001", "old-outline-01"):
            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_selector(".doc-group")
            page.evaluate("localStorage.clear()")
            page.evaluate(f"worldbuilder.workspace.open('tree', '{doc_id}')")
            page.wait_for_function("document.querySelector('.pane.is-active .rel-summary')?.textContent", timeout=15000)
            page.wait_for_timeout(1200)
            result[doc_id] = page.evaluate(SIGNATURE)
        browser.close()
    Path(out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"captured {len(result)} trees: " + ", ".join(f"{k}: {len(v['nodes'])} cards, {len(v['edges'])} lines" for k, v in result.items()))


def compare(a, b):
    before = json.loads(Path(a).read_text(encoding="utf-8"))
    after = json.loads(Path(b).read_text(encoding="utf-8"))
    same = True
    for doc_id in before:
        for key in ("nodes", "edges", "labels", "summary", "transform", "outline"):
            if before[doc_id][key] != after[doc_id][key]:
                same = False
                print(f"DIFFERENT {doc_id} {key}:\n  before {str(before[doc_id][key])[:400]}\n  after  {str(after[doc_id][key])[:400]}")
        print(f"toolbar {doc_id}: before {before[doc_id]['toolbar']!r}\n  after {after[doc_id]['toolbar']!r}")
    print("IDENTICAL drawing for every old tree" if same else "the drawings differ")
    sys.exit(0 if same else 1)


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "setup":
        setup(sys.argv[2])
    elif command == "capture":
        capture(sys.argv[2], sys.argv[3])
    elif command == "compare":
        compare(sys.argv[2], sys.argv[3])
    elif command == "teardown":
        api.delete(f"/api/worlds/{sys.argv[2]}")
