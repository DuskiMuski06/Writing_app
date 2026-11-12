"""Timelines saved before S4 draw exactly as they did (after place_id and the
scenes lane were added).

    s4_oldtimeline.py setup <scratch data/worlds dir>  a world with old-format timelines; prints its id
    s4_oldtimeline.py capture <world id> <out.json> [--width W] [--port P]
                                                       what each timeline draws, with the code being served
                                                       (W: the window's width, default 1400; P: default 8765)
    s4_oldtimeline.py compare <before.json> <after.json>
    s4_oldtimeline.py teardown <world id>

Capture once with the code before S4 and once after, against the same world. The
timelines are written as files in the pre-S4 format (no place_id, no
scene_plans), as they'd be on disk. "What it draws": every item on the axis
(key, classes, position from the line, size, spoken name, text), the ticks,
the line's caps, the undated tray, the edge buttons, the summary, and the List
layout's rows. The line's own height on the stage is reported, not compared. The toolbar is recorded
but not compared (S4 adds a Scenes menu). Placeholder names only."""
import json
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

def option(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


BASE = f"http://127.0.0.1:{option('--port', '8765')}"
api = httpx.Client(base_url=BASE, timeout=60)
DOCS = ("old-dated-0001", "old-focus-0001", "old-order-0001", "old-list-00001")

SIGNATURE = """() => {
  const pane = document.querySelector('.pane.is-active');
  const round = (n) => Math.round(parseFloat(n || 0) * 10) / 10;
  const axis = pane.querySelector('.tla');
  const shown = axis && !axis.hidden;
  return {
    items: shown ? [...pane.querySelectorAll('.tla-item')].map((n) => [n.dataset.key, n.className, round(n.style.left), round(n.style.top),
      round(n.style.width), round(n.style.height), n.getAttribute('aria-label'), n.textContent]).sort() : [],
    ticks: shown ? [...pane.querySelectorAll('.tla-tick')].map((t) => [t.className, round(t.style.left), t.textContent]) : [],
    line: shown ? pane.querySelector('.tla-line')?.style.top || '' : '',
    // The axis's width: entries wholly outside it needn't be in the page (see in_view).
    viewWidth: shown ? pane.querySelector('.tla-body').clientWidth : 0,
    // Where the drawing sits in the window: the stage's top (moves if the toolbar gains a row).
    stageTop: shown ? Math.round(pane.querySelector('.tla-stage').getBoundingClientRect().top) : null,
    toolbarHeight: pane.querySelector('.rel-toolbar')?.offsetHeight || 0,
    caps: shown ? [...pane.querySelectorAll('.tla-cap')].map((c) => [round(c.style.left), c.style.top]) : [],
    undated: shown ? pane.querySelector('.tla-undated')?.textContent || '' : '',
    edges: shown ? [...pane.querySelectorAll('.tla-edge')].map((e) => [e.hidden, e.textContent]) : [],
    list: [...pane.querySelectorAll('.tl-list:not([hidden]) > *')].map((r) => r.textContent),
    summary: pane.querySelector('.rel-summary')?.textContent || '',
    toolbar: pane.querySelector('.rel-toolbar')?.textContent || '',
  };
}"""


def setup(data_dir):
    world = api.post("/api/worlds", json={"name": "Old timeline check"}).json()["id"]
    W = f"/api/worlds/{world}"
    calendar = api.put(f"{W}/calendar", json={"eras": [{"name": "First Age", "short": "FA", "length": 1200}, {"name": "Second Age", "short": "SA"}],
                                              "months": [{"name": "Thawmonth", "days": 30}, {"name": "Highsun", "days": 30}]}).json()
    fa, sa = (era["id"] for era in calendar["eras"])
    hero = api.post(f"{W}/card-types", json={"name": "Hero", "fields": [{"label": "Born", "kind": "world_date"}]}).json()
    born = hero["fields"][0]["key"]
    ada = api.post(f"{W}/cards", json={"type": hero["id"], "title": "Ada", "fields": {born: {"era": fa, "year": 1150}}}).json()["id"]
    ilan = api.post(f"{W}/cards", json={"type": "character", "title": "Ilan"}).json()["id"]
    varn = api.post(f"{W}/cards", json={"type": "place", "title": "Varn"}).json()["id"]
    api.post(f"{W}/cards/{ada}/links", json={"target_card_id": ilan, "relation": "ally-of"})
    entries = [
        {"id": "e1", "title": "Founding", "card_id": varn, "start": {"era": fa, "year": 1100}, "end": None, "note": "", "lane": ""},
        {"id": "e2", "title": "The Long War", "card_id": "", "start": {"era": sa, "year": 3}, "end": {"era": sa, "year": 40}, "note": "a note", "lane": "Wars"},
        {"id": "e3", "title": "Ada crowned", "card_id": ada, "start": {"era": fa, "year": 1180, "month": 2, "day": 12}, "end": None, "note": "", "lane": ""},
        {"id": "e4", "title": "A rumour", "card_id": "", "start": {"era": sa, "year": 12, "approx": True}, "end": None, "note": "", "lane": "Wars"},
        {"id": "e5", "title": "Ilan's flight", "card_id": ilan, "start": {"era": sa, "year": 20}, "end": {"era": sa, "year": 25, "approx": True}, "note": "", "lane": ""},
        {"id": "e6", "title": "Someday", "card_id": "", "start": None, "end": None, "note": "", "lane": ""},
    ]
    docs = {
        "old-dated-0001": {"mode": "dated", "entries": entries, "card_dates": [born], "layout": "axis", "axis": {"x": 120, "k": 6}, "focus": "", "focus_depth": 1},
        "old-focus-0001": {"mode": "dated", "entries": entries, "card_dates": [], "layout": "axis", "axis": None, "focus": ada, "focus_depth": 1},
        "old-order-0001": {"mode": "sequence", "entries": entries, "card_dates": [], "layout": "axis", "axis": None, "focus": "", "focus_depth": 1},
        "old-list-00001": {"mode": "dated", "entries": entries, "card_dates": [born], "layout": "list", "axis": None, "focus": "", "focus_depth": 1},
    }
    for doc_id, data in docs.items():
        # Files in the pre-S4 format, as they'd be on disk.
        path = Path(data_dir) / world / "documents" / f"{doc_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"id": doc_id, "kind": "timeline", "title": doc_id, "folder_id": "", "data": data, "revision": 1,
            "schema_version": 1, "created_at": "2026-10-04T00:00:00+00:00", "updated_at": "2026-10-04T00:00:00+00:00"}), encoding="utf-8")
    print(world)


def capture(world, out, width=1400):
    result = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.on("dialog", lambda d: d.accept())
        for doc_id in DOCS:
            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_selector(".doc-group")
            page.evaluate("localStorage.clear()")
            page.evaluate(f"worldbuilder.workspace.open('timeline', '{doc_id}')")
            page.wait_for_function("document.querySelector('.pane.is-active .tla-item, .pane.is-active .tl-list > *')", timeout=15000)
            page.wait_for_timeout(1200)
            result[doc_id] = page.evaluate(SIGNATURE)
            # And with everything brought into view (not saved): a timeline whose saved
            # view leaves its entries off-screen is compared entry by entry here.
            if result[doc_id]["viewWidth"]:
                page.evaluate("worldbuilder.workspace.activePane.view.axis.fit({ quiet: true })")
                page.wait_for_timeout(300)
                result[f"{doc_id} (fitted)"] = page.evaluate(SIGNATURE)
        browser.close()
    Path(out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"captured {len(result)} timelines: " + ", ".join(f"{k}: {len(v['items'])} items, {len(v['list'])} list rows" for k, v in result.items()))


def in_view(sig):
    """Only the entries in view. Since the maps-performance job (Phase 1) the axis
    puts an entry in the page only while it's in view or within a margin of it, so
    an entry far off-screen, which older builds drew anyway, is no longer there.
    What can be seen is what's compared; `not_drawn_in_view` and `strays` (below)
    check the rest: nothing in view may be missing, and anything extra that is
    drawn (in the margin) must be drawn exactly as the older build drew it."""
    width = sig.get("viewWidth") or 0
    sig = dict(sig)
    sig["items"] = [item for item in sig["items"] if item[2] < width and item[2] + item[4] > 0]
    return sig


def strays(before, after):
    """Entries the newer build drew that the older one drew differently, or not at all."""
    known = {json.dumps(item) for item in before["items"]}
    return [item for item in after["items"] if json.dumps(item) not in known]


def relative(sig):
    """Vertical positions measured from the time line. The line itself sits at 42%
    of the stage's height, so a taller toolbar (S4 adds a Scenes button, which can
    wrap it onto another row) moves everything with it; that's reported apart."""
    line = float((sig["line"] or "0").replace("px", "") or 0)
    sig = dict(sig)
    sig["items"] = [[k, c, left, round(top - line, 1), w, hgt, label, text] for k, c, left, top, w, hgt, label, text in sig["items"]]
    sig["caps"] = [[left, round(float(top.replace("px", "")) - line, 1)] for left, top in sig["caps"]]
    return sig


def compare(a, b):
    before = {k: relative(v) for k, v in json.loads(Path(a).read_text(encoding="utf-8")).items()}
    after = {k: relative(v) for k, v in json.loads(Path(b).read_text(encoding="utf-8")).items()}
    same = True
    for doc_id in before:
        extra = strays(before[doc_id], after[doc_id])
        if extra:
            same = False
            print(f"DIFFERENT {doc_id}: drawn now but not so before: {str(extra)[:500]}")
        left_out = len(before[doc_id]["items"]) - len(after[doc_id]["items"])
        before[doc_id], after[doc_id] = in_view(before[doc_id]), in_view(after[doc_id])
        if left_out:
            print(f"{doc_id}: {left_out} entries out of view are no longer in the page; {len(after[doc_id]['items'])} in view compared")
        if before[doc_id]["line"] != after[doc_id]["line"]:
            print(f"line {doc_id}: {before[doc_id]['line']} before, {after[doc_id]['line']} after (the stage's height changed with the toolbar)")
        for key in ("items", "ticks", "caps", "undated", "edges", "list", "summary"):
            if before[doc_id][key] != after[doc_id][key]:
                same = False
                print(f"DIFFERENT {doc_id} {key}:\n  before {str(before[doc_id][key])[:500]}\n  after  {str(after[doc_id][key])[:500]}")
        print(f"toolbar {doc_id}: before {before[doc_id]['toolbar']!r}\n  after {after[doc_id]['toolbar']!r}")
    print("IDENTICAL drawing for every old timeline" if same else "the drawings differ")
    sys.exit(0 if same else 1)


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "setup":
        setup(sys.argv[2])
    elif command == "capture":
        capture(sys.argv[2], sys.argv[3], int(option("--width", "1400")))
    elif command == "compare":
        compare(sys.argv[2], sys.argv[3])
    elif command == "teardown":
        api.delete(f"/api/worlds/{sys.argv[2]}")
