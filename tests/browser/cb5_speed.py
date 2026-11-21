"""Card-blocks Phase 5 speed (spec Part D): opening a card with 3 embeds and 20
blocks on this branch, against the same card without the embeds on `master`
(17 sections), alternated round by round. Two scratch servers, each on its OWN
copy of the synthetic world (never the real data).

    cb5_speed.py --old http://127.0.0.1:8771 --new http://127.0.0.1:8772 --world <id> [--rounds 20] [--new-first]

Per side: open = from workspace.open() to the card's text drawn and two frames
later (as cb_speed.py). The branch also reports when the on-screen embed's view
was built (it's built lazily, after the card is open). Placeholder text only;
the cards made here are deleted at the end.
"""
import statistics
import sys

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
args = sys.argv[1:]


def arg(name, default=None):
    return args[args.index(name) + 1] if name in args else default


OLD, NEW, WORLD = arg("--old"), arg("--new"), arg("--world")
ROUNDS = int(arg("--rounds", "20"))
SIDES = {"new": NEW, "old": OLD} if "--new-first" in args else {"old": OLD, "new": NEW}
clients = {k: httpx.Client(base_url=v, timeout=120) for k, v in SIDES.items()}
W = f"/api/worlds/{WORLD}"
TEXT = ("zub vend plok " * 48).strip()
EMBED_AT = {1: "canvas", 9: "timeline", 18: "map"}   # 0-based places among the 20 blocks


def documents(side, kind):
    return [d for d in clients[side].get(f"{W}/documents").json() if d["kind"] == kind]


def embed_docs():
    """A canvas (with cards on it), a timeline (with entries) and a map, on the branch's copy."""
    api = clients["new"]
    cards = [d["id"] for d in documents("new", "card")][:12]
    canvas = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Zub speed canvas", "data": {}}).json()["id"]
    api.post(f"{W}/documents/{canvas}/items", json={"cards": [{"card_id": c, "x": (i % 4) * 300, "y": (i // 4) * 160} for i, c in enumerate(cards)]})
    timeline = api.post(f"{W}/documents", json={"kind": "timeline", "title": "Zub speed timeline", "data": {"mode": "sequence"}}).json()["id"]
    for n in range(12):
        api.post(f"{W}/documents/{timeline}/entries", json={"title": f"plok {n}"})
    maps = documents("new", "map")
    map_id = maps[0]["id"] if maps else api.post(f"{W}/maps", json={"title": "Zub speed map", "width": 256, "height": 256}).json()["id"]
    return {"canvas": canvas, "timeline": timeline, "map": map_id}


def make_cards(n, embeds):
    """n cards on each side, the same ids: 17 sections (master) / 17 text blocks and 3 embeds (branch)."""
    made = []
    for i in range(n):
        sections = [{"id": f"s{i:02d}{k:02d}aaaa", "heading": f"Plok {k}", "body": TEXT} for k in range(17)]
        old = clients["old"].post(f"{W}/cards", json={"type": "character", "title": f"Zub speed {i:02d}", "sections": sections})
        if old.status_code == 422 or (old.status_code == 201 and not any(r["blocks"] for r in old.json().get("body") or [{"blocks": []}]) and "sections" not in old.json()):
            # The branch on the old side too: the same card as 17 text blocks, without the embeds.
            if old.status_code == 201:
                clients["old"].delete(f"{W}/cards/{old.json()['id']}")
            old = clients["old"].post(f"{W}/cards", json={"type": "character", "title": f"Zub speed {i:02d}", "body": [
                {"id": f"r{s['id']}", "widths": [1], "blocks": [{"id": s["id"], "kind": "text", "title": s["heading"], "show_title": True,
                 "title_size": 2, "collapsed": False, "data": {"body": s["body"]}}]} for s in sections]})
        assert old.status_code == 201, old.text
        cid = old.json()["id"]
        rows, texts = [], iter(sections)
        for place in range(20):
            if place in EMBED_AT:
                kind = EMBED_AT[place]
                block = {"id": f"e{i:02d}{place:02d}aaaa", "kind": "embed", "title": f"Vend {kind}", "show_title": True, "title_size": 2,
                         "collapsed": False, "data": {"doc_kind": kind, "doc_id": embeds[kind], "view": None, "height": 420}}
            else:
                s = next(texts)
                block = {"id": s["id"], "kind": "text", "title": s["heading"], "show_title": True, "title_size": 2, "collapsed": False, "data": {"body": s["body"]}}
            rows.append({"id": f"r{block['id']}", "widths": [1], "blocks": [block]})
        new = clients["new"].post(f"{W}/cards", json={"type": "character", "title": f"Zub speed {i:02d}", "body": rows})
        assert new.status_code == 201, new.text
        # The same card on both sides: give the branch's the master's id if it differs.
        made.append((cid, new.json()["id"]))
    return made


OPEN = """async (id) => {
  const t0 = performance.now();
  worldbuilder.workspace.open('card', id);
  const pane = () => document.querySelector('.pane.is-active .card-view:not([aria-busy])');
  while (!(pane() && worldbuilder.workspace.activePane.tabKey === 'card:' + id && pane().querySelector('.sections .section-body'))) {
    await new Promise((r) => setTimeout(r, 2));
  }
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const open = performance.now() - t0;
  let built = null;
  if (pane().querySelector('.blk-embed')) {
    const until = performance.now() + 5000;
    while (!pane().querySelector('.blk-embed.is-mounted') && performance.now() < until) await new Promise((r) => setTimeout(r, 5));
    built = pane().querySelector('.blk-embed.is-mounted') ? performance.now() - t0 : null;
  }
  return [open, built, pane().querySelectorAll('.blk-embed.is-mounted').length];
}"""


def main():
    embeds = embed_docs()
    pairs = make_cards(ROUNDS + 1, embeds)
    for side, api in clients.items():   # read them once on both sides: no cold files on one only
        for old_id, new_id in pairs:
            api.get(f"{W}/cards/{old_id if side == 'old' else new_id}")
    results = {s: [] for s in SIDES}
    built, mounted = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        pages = {}
        for side, base in SIDES.items():
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.goto(f"{base}/worlds/{WORLD}")
            page.wait_for_selector(".doc-group")
            warm = pairs[-1][0 if side == "old" else 1]
            page.evaluate(OPEN, warm)   # the page's code paths warm, on a card not measured
            pages[side] = page
        for n in range(ROUNDS):
            for side in (("old", "new") if n % 2 == 0 else ("new", "old")):
                cid = pairs[n][0 if side == "old" else 1]
                total, when, count = pages[side].evaluate(OPEN, cid)
                results[side].append(total)
                if side == "new":
                    built.append(when)
                    mounted.append(count)
        browser.close()
    for side in SIDES:
        for old_id, new_id in pairs:
            clients[side].delete(f"{W}/cards/{old_id if side == 'old' else new_id}")
    o, w = statistics.median(results["old"]), statistics.median(results["new"])
    print(f"rounds: {ROUNDS}; master: 17 sections; branch: 17 text blocks + 3 embeds ({', '.join(EMBED_AT.values())})")
    print(f"{'':28}{'old (master)':>14}{'new (branch)':>14}{'new/old':>9}")
    print(f"{'open a card':28}{o:>11.1f} ms{w:>11.1f} ms{w / o:>9.2f}")
    got = [b for b in built if b is not None]
    if got:
        print(f"{'  on-screen embed built at':28}{'':>14}{statistics.median(got):>11.1f} ms")
    print(f"embeds built per open (median): {statistics.median(mounted)} of 3")
    print("worst:", {s: round(max(v), 1) for s, v in results.items()}, "spread:", {s: [round(min(v), 1), round(max(v), 1)] for s, v in results.items()})


if __name__ == "__main__":
    main()
