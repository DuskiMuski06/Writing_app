"""Card-blocks speed: opening and saving cards, the code before the job (`master`,
sections) against this branch (blocks), alternated round by round so the machine's
fast and slow states fall on both. Two scratch servers, each on its OWN copy of the
synthetic world (never the real data): the old code on its schema-2 files, the new
code on the same files migrated at its start.

    cb_speed.py --old http://127.0.0.1:8771 --new http://127.0.0.1:8772 --world <id> [--rounds 12] [--settle ms]

Measures, per side:
- open: a card not opened before in that page, from workspace.open() to its text
  drawn (every section/text block in the page) and two frames later;
- type-to-saved: one key typed at the end of the card's first text, to the autosave's
  PATCH answered (includes the autosave's pause, the same on both);
- save: PATCH of the whole body (sections on the old side) with one character
  changed, over HTTP, 20 per side.
Prints medians and the new/old ratio. Placeholder text only; every edit is put back.
"""
import statistics
import sys
import time

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
args = sys.argv[1:]


def arg(name, default=None):
    return args[args.index(name) + 1] if name in args else default


OLD, NEW, WORLD = arg("--old"), arg("--new"), arg("--world")
ROUNDS = int(arg("--rounds", "12"))
SETTLE = int(arg("--settle", "0"))  # ms to wait after each save before the next open (0: at once; -1: until no request is in flight)
SIDES = {"new": NEW, "old": OLD} if "--new-first" in args else {"old": OLD, "new": NEW}  # page creation order
clients = {k: httpx.Client(base_url=v, timeout=120) for k, v in SIDES.items()}


def text_size(card):
    if "sections" in card:
        return sum(len(s["body"]) for s in card["sections"]), len(card["sections"])
    blocks = [b for r in card["body"] for b in r["blocks"] if b["kind"] == "text"]
    return sum(len(b["data"]["body"]) for b in blocks), len(blocks)


# The same cards on both sides (same ids): the ones with the most text first.
docs = [d for d in clients["old"].get(f"/api/worlds/{WORLD}/documents").json() if d["kind"] == "card"]
docs.sort(key=lambda d: d["id"])
sample = docs[:: max(1, len(docs) // 400)][:400]
sized = []
for d in sample:
    card = clients["old"].get(f"/api/worlds/{WORLD}/cards/{d['id']}").json()["card"]
    sized.append((text_size(card), d["id"]))
sized.sort(reverse=True)
cards = [cid for _, cid in sized[: ROUNDS * 2 + 2]]
# Read the chosen cards from BOTH servers once before measuring: the sampling above
# read them only from the old side, leaving its files warm (the OS's file cache and
# the virus scanner's look at files the last run changed) and the new side's cold.
for api in clients.values():
    for cid in cards:
        api.get(f"/api/worlds/{WORLD}/cards/{cid}")
print(f"cards: {len(cards)}, text {sized[0][0][0]:,}–{sized[len(cards) - 1][0][0]:,} characters, "
      f"{sized[len(cards) - 1][0][1]}–{sized[0][0][1]} sections")

OPEN = """async (id) => {
  performance.clearResourceTimings();
  const t0 = performance.now();
  worldbuilder.workspace.open('card', id);
  const pane = () => document.querySelector('.pane.is-active .card-view:not([aria-busy])');
  while (!(pane() && worldbuilder.workspace.activePane.tabKey === 'card:' + id && pane().querySelector('.sections'))) {
    await new Promise((r) => setTimeout(r, 2));
  }
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const main = performance.getEntriesByType('resource').filter((e) => e.name.endsWith('/cards/' + id)).at(-1);
  return [performance.now() - t0, main ? main.responseEnd - t0 : 0, main ? main.startTime - t0 : 0, main ? main.responseStart - main.requestStart : 0];
}"""


def patch_once(side, cid):
    api = clients[side]
    url = f"/api/worlds/{WORLD}/cards/{cid}"
    card = api.get(url).json()["card"]
    key = "sections" if "sections" in card else "body"
    value = card[key]
    if key == "sections":
        value[0]["body"] += "z"
    else:
        next(b for r in value for b in r["blocks"] if b["kind"] == "text")["data"]["body"] += "z"
    t = time.perf_counter()
    saved = api.patch(url, json={key: value, "base_revision": card["revision"]})
    ms = (time.perf_counter() - t) * 1000
    assert saved.status_code == 200, saved.text
    # put it back
    if key == "sections":
        value[0]["body"] = value[0]["body"][:-1]
    else:
        b = next(b for r in value for b in r["blocks"] if b["kind"] == "text")
        b["data"]["body"] = b["data"]["body"][:-1]
    api.patch(url, json={key: value})
    return ms


def main():
    results = {s: {"open": [], "fetch": [], "start": [], "wait": [], "draw": [], "type": [], "save": []} for s in SIDES}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        pages = {}
        for side, base in SIDES.items():
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.goto(f"{base}/worlds/{WORLD}")
            page.wait_for_selector(".doc-group")
            page.evaluate(OPEN, cards[-1])  # warm the page's code paths on a card not measured
            pages[side] = page
        for n in range(ROUNDS):
            order = ("old", "new") if n % 2 == 0 else ("new", "old")
            cid = cards[n]
            for side in order:
                page = pages[side]
                total, fetched, started, waited = page.evaluate(OPEN, cid)
                results[side]["start"].append(started)
                results[side]["wait"].append(waited)
                results[side]["open"].append(total)
                results[side]["fetch"].append(fetched)
                results[side]["draw"].append(total - fetched)
                body = page.locator(".pane.is-active .section-body").first
                body.click()
                page.keyboard.press("End")
                t = time.perf_counter()
                with page.expect_response(lambda r: r.request.method == "PATCH" and f"/cards/{cid}" in r.url, timeout=20000):
                    page.keyboard.type("z")
                results[side]["type"].append((time.perf_counter() - t) * 1000)
                with page.expect_response(lambda r: r.request.method == "PATCH" and f"/cards/{cid}" in r.url, timeout=20000):
                    page.keyboard.press("Backspace")
                if SETTLE < 0:
                    page.wait_for_load_state("networkidle")  # the save's refetches (mentions, ...) done
                elif SETTLE:
                    page.wait_for_timeout(SETTLE)
        browser.close()
    for n in range(20):
        for side in (("old", "new") if n % 2 == 0 else ("new", "old")):
            results[side]["save"].append(patch_once(side, cards[n % len(cards)]))

    print(f"{'':16}{'old (master)':>16}{'new (branch)':>16}{'new/old':>10}")
    for what, label in (("open", "open a card"), ("fetch", "  card data in"), ("start", "    asked at"),
                        ("wait", "    server time"), ("draw", "  then drawn"),
                        ("type", "type to saved"), ("save", "save (PATCH)")):
        o, w = statistics.median(results["old"][what]), statistics.median(results["new"][what])
        print(f"{label:16}{o:>13.1f} ms{w:>13.1f} ms{w / o:>10.2f}")
    worst = {s: {k: round(max(v), 1) for k, v in results[s].items()} for s in SIDES}
    print("worst:", worst)


if __name__ == "__main__":
    main()
