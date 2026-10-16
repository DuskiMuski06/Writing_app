"""M4 speed (and M5 for Ctrl+K), on the scratch copy's synthetic world with its manuscript (2,012
cards, 101 chapters, 330,000 words; tests/synthetic_world.py --manuscript):

- in this process, reading the scratch copy (WORLDBUILDER_DATA is set to it
  before the app is imported; nothing is written): the manuscript index's full
  build, re-indexing one chapter (the 33,348-word one and a 3,000-word one),
  "Written in chapters", "Linked from", a rename's count, and chapter search;
- over HTTP against the scratch server on 8765: Ctrl+K's search (all kinds, so
  chapters with everything else), and saving the long chapter, re-index included
  (its text is put back at the end);
- in Edge: Ctrl+K from typing to results on screen, and a card's "Written in
  chapters" after opening it.

Usage: m4_perf.py <scratch dir>"""
import os
import statistics
import sys
import time
from pathlib import Path

SCRATCH = Path(sys.argv[1])
os.environ["WORLDBUILDER_DATA"] = str(SCRATCH / "data" / "worlds")  # the scratch copy, before the app is imported
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import httpx  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from app import manuscript_index, search  # noqa: E402
from app.storage import manuscript, paths, snapshot  # noqa: E402

assert str(paths.DATA_DIR).startswith(str(SCRATCH)), "only ever the scratch copy"
BASE = "http://127.0.0.1:8765"
WORLD = "synthetic-large-world-6e9b16"
W = f"/api/worlds/{WORLD}"
api = httpx.Client(base_url=BASE, timeout=120)


def ms(run, times=7):
    values = []
    for _ in range(times):
        start = time.perf_counter()
        run()
        values.append((time.perf_counter() - start) * 1000)
    values.sort()
    return statistics.median(values), values[-1]


# --- in this process ---
cards = snapshot.cards(WORLD)  # warm, as the running app is
manuscript_index.reset()
start = time.perf_counter()
index = manuscript_index.index_for(WORLD)
build = (time.perf_counter() - start) * 1000
chapters = list(index.chapters.values())
words = sum(manuscript.words(c.text) for c in chapters)
print(f"full build of the manuscript index: {build:.0f} ms for {len(chapters)} chapters ({words:,} words, "
      f"{sum(len(c.text) for c in chapters):,} characters, {len(index.matcher.names):,} card names)")
start = time.perf_counter()
manuscript_index.index_for(WORLD)
print(f"a question with nothing changed (the folder sweep): {(time.perf_counter() - start) * 1000:.1f} ms")

long = max(chapters, key=lambda c: len(c.text))
short = next(c for c in chapters if c.chapter_id == "p0c0")
for label, chapter in (("the 33,348-word chapter", long), ("a 3,000-word chapter", short)):
    data = manuscript.get(WORLD, chapter.plan_id, chapter.chapter_id).model_dump(mode="json")
    median, worst = ms(lambda: manuscript_index.chapter_saved(WORLD, chapter.plan_id, chapter.chapter_id, data), 10)
    print(f"re-indexing {label} after a save: median {median:.1f} ms, slowest {worst:.1f} ms")

named = sorted(index.matcher.names.items(), key=lambda kv: -sum(t.count(kv[0]) for t in (c.text for c in chapters[:5])))
busy = next(iter(named[0][1]))
median, worst = ms(lambda: manuscript_index.written_in(WORLD, busy))
found = manuscript_index.written_in(WORLD, busy)
print(f"“Written in chapters” for the most named card ({found['count']:,} times in {len(found['chapters'])} chapters): "
      f"median {median:.1f} ms, slowest {worst:.1f} ms")
median, worst = ms(lambda: manuscript_index.linked_from(WORLD, long.plan_id, long.chapter_id))
print(f"“Linked from” for a chapter: median {median:.1f} ms")
card = next(c for c in cards if c.id == busy)
median, worst = ms(lambda: manuscript_index.renamed(WORLD, "card", busy, {"title": card.title, "aliases": card.aliases}))
print(f"a rename's count of links left behind: median {median:.1f} ms")
for query in ("kaveroli", "dal tor", "zzqqx"):
    terms, _ = search.parse(query)
    median, worst = ms(lambda: manuscript_index.search(WORLD, terms))
    hits = len(manuscript_index.search(WORLD, terms))
    print(f"chapter search “{query}”: {hits} chapters, median {median:.1f} ms, slowest {worst:.1f} ms")

# --- over HTTP ---
api.get(f"{W}/search", params={"q": "warm"})
for query in ("kaveroli", "dal tor", "an bri"):
    median, worst = ms(lambda: api.get(f"{W}/search", params={"q": query, "limit": "40"}).raise_for_status())
    result = api.get(f"{W}/search", params={"q": query, "limit": "40"}).json()
    kinds = {}
    for hit in result["hits"]:
        kinds[hit["kind"]] = kinds.get(hit["kind"], 0) + 1
    print(f"Ctrl+K search “{query}” over HTTP, every kind: median {median:.0f} ms, slowest {worst:.0f} ms ({result['total']:,} results; shown {kinds})")

long_url = f"{W}/documents/{long.plan_id}/chapters/{long.chapter_id}/text"
original = api.get(long_url).json()
try:
    def save():
        current = api.get(long_url).json()
        api.put(long_url, json={"text": original["text"] + " measured", "base_revision": current["revision"]}).raise_for_status()
    median, worst = ms(save, 5)
    print(f"saving the 33,348-word chapter over HTTP, re-index included: median {median:.0f} ms, slowest {worst:.0f} ms (a read before each)")

    # The long chapter with 1,000 links to cards (every 33rd word), for the rename count.
    titles = [c.title for c in cards if not any(ch in c.title for ch in "[]|")]
    words_list = original["text"].split(" ")
    step = max(1, len(words_list) // 1000)
    for n, i in enumerate(range(0, len(words_list), step)):
        if "\n" not in words_list[i]:
            words_list[i] = f"[[{titles[(n * 7) % len(titles)]}]]"
    current = api.get(long_url).json()
    api.put(long_url, json={"text": " ".join(words_list), "base_revision": current["revision"]}).raise_for_status()
    index = manuscript_index.index_for(WORLD)
    linked_chapter = index.chapters[(long.plan_id, long.chapter_id)]
    target = next(c for c in cards if c.title == titles[0])
    before = {"title": target.title + " the elder", "aliases": target.aliases}  # what a real rename's check does, on every link
    median, worst = ms(lambda: manuscript_index.renamed(WORLD, "card", target.id, before))
    print(f"a rename's count of links left behind, with {len(linked_chapter.links):,} links in the chapter: median {median:.1f} ms, slowest {worst:.1f} ms")
    median, worst = ms(lambda: manuscript_index.written_in(WORLD, target.id))
    print(f"“Written in chapters” with those links: median {median:.1f} ms")

    # --- in Edge ---
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.goto(f"{BASE}/worlds/{WORLD}")
        page.wait_for_selector(".doc-group")
        page.wait_for_timeout(1500)
        runs = []
        for query in ("kaveroli", "dal tor", "an bri", "kaveroli", "dal tor"):
            page.keyboard.press("Control+k")
            page.wait_for_selector("dialog.search-palette .sp-input")
            runs.append(page.evaluate("""(q) => new Promise((done) => {
              const input = document.querySelector('dialog.search-palette .sp-input');
              const list = document.querySelector('dialog.search-palette .sp-list');
              const status = document.querySelector('dialog.search-palette .sp-status');
              let t0;
              new MutationObserver((_, obs) => {
                if (!/result/.test(status.textContent)) return;
                obs.disconnect();
                requestAnimationFrame(() => requestAnimationFrame(() => done(performance.now() - t0)));
              }).observe(status, { childList: true, characterData: true, subtree: true });
              t0 = performance.now(); input.value = q; input.dispatchEvent(new Event('input', { bubbles: true }));
            })""", query))
            page.keyboard.press("Escape")
        median = statistics.median(runs[1:])
        print(f"Ctrl+K in Edge, a key after a pause to results on screen (asked at once, M4 option (b)): median {median:.0f} ms; first {runs[0]:.0f} ms")
        # Quick typing: keys 40 ms apart; from the last key, the palette waits 120 ms before asking.
        bursts = []
        for query in ("dal", "bri", "kav", "dal", "tor"):
            page.keyboard.press("Control+k")
            page.wait_for_selector("dialog.search-palette .sp-input")
            bursts.append(page.evaluate("""(q) => new Promise((done) => {
              const input = document.querySelector('dialog.search-palette .sp-input');
              const fetched = window.fetch;
              let t0 = 0;
              // The answer to the whole query, drawn: when its request settles, two frames on.
              window.fetch = async (...args) => {
                const answer = await fetched(...args);
                if (String(args[0]).includes(`q=${encodeURIComponent(q)}&`)) {
                  answer.clone().json().then(() => setTimeout(() => requestAnimationFrame(() => requestAnimationFrame(() => {
                    window.fetch = fetched;
                    done(performance.now() - t0);
                  })), 0));
                }
                return answer;
              };
              (async () => {
                for (let i = 1; i <= q.length; i += 1) {
                  if (i === q.length) t0 = performance.now();
                  input.value = q.slice(0, i); input.dispatchEvent(new Event('input', { bubbles: true }));
                  if (i < q.length) await new Promise((r) => setTimeout(r, 40));
                }
              })();
            })""", query))
            page.keyboard.press("Escape")
        print(f"Ctrl+K in Edge, the last of quick keys to results on screen: median {statistics.median(bursts):.0f} ms")
        shown = []
        for _ in range(3):
            page.evaluate("for (const t of [...worldbuilder.workspace.tabs]) if (t.kind === 'card') worldbuilder.workspace.closeTab(t.key)")
            start = time.perf_counter()
            page.evaluate(f"worldbuilder.workspace.open('card', '{busy}', {{ focus: true }})")
            page.wait_for_selector(".pane.is-active .backlinks.written:not([hidden])", timeout=15000)
            shown.append((time.perf_counter() - start) * 1000)
        print(f"opening that card until “Written in chapters” is shown: median {statistics.median(shown):.0f} ms "
              f"(the section waits until the card is on screen, as “Appears in” does)")
        browser.close()
finally:
    current = api.get(long_url).json()
    api.put(long_url, json={"text": original["text"], "base_revision": current["revision"]})
