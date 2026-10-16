"""M3 speed in Edge, on the scratch copy's synthetic world with its manuscript
(tests/synthetic_world.py --manuscript): opening chapters with marks on; typing
in the long chapter with marks, against a bare editor of the same text,
alternated (the machine drifts between fast and slow states), as it is and with
1,000 [[links]] added (reaching cards, missing and ambiguous); Enter and
Backspace across lines; typing inside a link; the [[ list over 2,000 cards; the
first full scan; a save; and pasting 50,000 words with marks on. Nothing it
types is kept: the long chapter's text is put back at the end.

Usage: m3_perf.py"""
import random
import statistics
import sys

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = "http://127.0.0.1:8765"
WORLD = "synthetic-large-world-6e9b16"
W = f"/api/worlds/{WORLD}"
api = httpx.Client(base_url=BASE, timeout=120)
docs = api.get(f"{W}/documents").json()
plans = [d for d in docs if d["kind"] == "plan"]
cards = [d for d in docs if d["kind"] == "card"]
summaries = {p["id"]: api.get(f"{W}/documents/{p['id']}/manuscript").json()["chapters"] for p in plans}
big_plan = next(pid for pid, chs in summaries.items() if "p0c0" in chs)
long_plan = next(pid for pid, chs in summaries.items() if "p1c0" in chs)
SHORT, LONG = f"{big_plan}~p0c0", f"{long_plan}~p1c0"
long_url = f"{W}/documents/{long_plan}/chapters/p1c0/text"
original = api.get(long_url).json()
EDITOR = ".pane.is-active .ms-text"
print(f"chapters: 3,000-word {summaries[big_plan]['p0c0']['words']:,} words; long {summaries[long_plan]['p1c0']['words']:,} words "
      f"({summaries[long_plan]['p1c0']['characters']:,} characters); {len(cards):,} cards")


def with_links(text, count=1000):
    """The text with `count` words replaced by links: most reach a card, some by an
    alias-less missing name, some ambiguous (a title two cards share, if any)."""
    rng = random.Random(7)
    words = text.split(" ")
    titles = [c["title"] for c in cards if "|" not in c["title"] and "[" not in c["title"] and "]" not in c["title"]]
    seen, shared = set(), []
    for title in titles:
        key = title.lower()
        if key in seen:
            shared.append(title)
        seen.add(key)
    step = max(1, len(words) // count)
    for n, i in enumerate(range(0, len(words), step)):
        if n >= count or "\n" in words[i]:
            continue
        kind = n % 10
        if kind == 8:
            words[i] = f"[[Nobody{n}]]"
        elif kind == 9 and shared:
            words[i] = f"[[{shared[n % len(shared)]}]]"
        else:
            words[i] = f"[[{rng.choice(titles)}|{words[i]}]]" if n % 2 else f"[[{rng.choice(titles)}]]"
    return " ".join(words)


OPEN = """async (key) => {
  const ws = worldbuilder.workspace;
  for (const tab of [...ws.tabs]) if (tab.kind === 'chapter' || tab.kind === 'plan') ws.closeTab(tab.key);
  ws.newTab();
  await new Promise((r) => setTimeout(r, 1000));
  const t = performance.now();
  ws.open('chapter', key, { focus: true });
  const until = performance.now() + 15000;
  while (performance.now() < until) {
    const el = document.querySelector('.pane.is-active .ms-text');
    const count = document.querySelector('.pane.is-active .ms-count')?.textContent || '';
    if (el && el.children.length > 2 && count.includes('words')) break;
    await new Promise((r) => requestAnimationFrame(r));
  }
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  return performance.now() - t;
}"""

MARKS = """async () => {
  const { engine } = await import('/static/js/marks.js');
  const el = document.querySelector('.pane.is-active .ms-text');
  const out = { scan: engine.lastScanMs };
  for (const s of engine.sources) out[s.name] = [s.editors.get(el)?.ranges.length ?? 0, s.editors.get(el)?.shown.size ?? 0];
  return out;
}"""

# Put the caret in the middle of a line in the middle of the text.
CARET = """async (selector) => {
  const el = document.querySelector(selector);
  const lines = [...el.children].filter((d) => d.textContent.length > 40);
  const mid = lines[Math.floor(lines.length / 2)];
  el.focus();
  const node = mid.firstChild;
  const r = document.createRange(); r.setStart(node, Math.floor(node.data.length / 2)); r.collapse(true);
  getSelection().removeAllRanges(); getSelection().addRange(r);
  mid.scrollIntoView({ block: 'center' });
  await new Promise((res) => setTimeout(res, 800));
}"""

# Each command, then two frames: the keystroke as the user sees it.
TIMED = """async ([commands]) => {
  const times = [];
  for (const [command, value] of commands) {
    const t = performance.now();
    document.execCommand(command, false, value);
    await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
    times.push(performance.now() - t);
  }
  return times;
}"""

BARE = """(text) => {
  document.getElementById('m3bare')?.remove();
  const host = document.createElement('div');
  host.id = 'm3bare';
  host.style.cssText = 'position:fixed;inset:60px 80px 60px 420px;overflow:auto;z-index:99999;background:var(--main);padding:24px';
  const el = document.createElement('div');
  el.contentEditable = 'true';
  el.className = 'ms-text';
  el.style.cssText = 'max-width:38em;margin:0 auto;font-family:var(--font-serif);font-size:18px;line-height:1.6;white-space:pre-wrap';
  for (const line of text.split('\\n')) { const d = document.createElement('div'); if (line) d.textContent = line; else d.append(document.createElement('br')); el.append(d); }
  host.append(el); document.body.append(host);
  return true;
}"""

KEYS = [["insertText", ch] for ch in " kaveroli dal tor mesh " * 2][:30]


def stats(values):
    values = sorted(values)
    return statistics.median(values), values[max(0, int(len(values) * 0.95) - 1)]


def alternate(page, text, rounds=3):
    times = {"page": [], "bare": []}
    for _ in range(rounds):
        page.evaluate("document.getElementById('m3bare')?.remove()")
        page.evaluate(OPEN, LONG)
        page.evaluate(CARET, EDITOR)
        times["page"] += page.evaluate(TIMED, [KEYS])
        page.evaluate(BARE, text)
        page.evaluate(CARET, "#m3bare .ms-text")
        times["bare"] += page.evaluate(TIMED, [KEYS])
    page.evaluate("document.getElementById('m3bare')?.remove()")
    (pm, pp), (bm, bp) = stats(times["page"]), stats(times["bare"])
    return pm, pp, bm, bp


def put(text):
    current = api.get(long_url).json()
    api.put(long_url, json={"text": text, "base_revision": current["revision"]}).raise_for_status()


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{WORLD}")
        page.wait_for_selector(".doc-group")
        page.wait_for_timeout(1500)

        for label, key in (("3,000 words", SHORT), ("long chapter", LONG)):
            runs = [page.evaluate(OPEN, key) for _ in range(4)]
            print(f"open the {label} with marks on, text shown and counted: median {statistics.median(runs[1:]):.0f} ms (first {runs[0]:.0f} ms)")
        page.evaluate(OPEN, LONG)
        page.wait_for_timeout(1500)
        marks = page.evaluate(MARKS)
        print(f"long chapter as it is: {marks['mention'][0]:,} card-name marks, {marks['lexicon'][0]:,} dictionary words, "
              f"{marks['ms-link'][0]:,} links; first full scan {marks['scan']:.0f} ms")

        pm, pp, bm, bp = alternate(page, original["text"])
        print(f"typing, as it is: writing page median {pm:.0f} ms, p95 {pp:.0f} ms; bare editor median {bm:.0f} ms, p95 {bp:.0f} ms; ratio {pm / bm:.2f}")

        linked = with_links(original["text"])
        put(linked)
        page.evaluate(OPEN, LONG)
        page.wait_for_timeout(1500)
        marks = page.evaluate(MARKS)
        print(f"with links added: {marks['ms-link'][0]:,} links, {marks['mention'][0]:,} card-name marks; first full scan {marks['scan']:.0f} ms")
        pm, pp, bm, bp = alternate(page, linked)
        print(f"typing, with 1,000 links: writing page median {pm:.0f} ms, p95 {pp:.0f} ms; bare editor median {bm:.0f} ms, p95 {bp:.0f} ms; ratio {pm / bm:.2f}")

        # Enter and Backspace: a new line, then joining it back (each a change of lines).
        page.evaluate(OPEN, LONG)
        page.evaluate(CARET, EDITOR)
        lines = page.evaluate(TIMED, [[["insertParagraph", None], ["delete", None]] * 10])
        page.evaluate(BARE, linked)
        page.evaluate(CARET, "#m3bare .ms-text")
        bare_lines = page.evaluate(TIMED, [[["insertParagraph", None], ["delete", None]] * 10])
        page.evaluate("document.getElementById('m3bare')?.remove()")
        (lm, lp), (blm, blp) = stats(lines), stats(bare_lines)
        print(f"Enter and Backspace (20 line changes): writing page median {lm:.0f} ms, p95 {lp:.0f} ms; bare editor median {blm:.0f} ms, p95 {blp:.0f} ms")

        # Typing inside a link: its line is read again on every bracket; here, letters.
        page.evaluate(OPEN, LONG)
        inside = page.evaluate("""async () => {
          const el = document.querySelector('.pane.is-active .ms-text');
          const line = [...el.children].find((d) => d.textContent.includes('[[') && d.textContent.length > 200 && d.getBoundingClientRect().top > 0);
          const node = line.firstChild;
          const at = node.data.indexOf('[[') + 3;
          el.focus();
          const r = document.createRange(); r.setStart(node, at); r.collapse(true);
          getSelection().removeAllRanges(); getSelection().addRange(r);
          line.scrollIntoView({ block: 'center' });
          await new Promise((res) => setTimeout(res, 800));
          const times = [];
          for (const ch of 'abcdefghij|klmnopqrst') {
            const t = performance.now();
            document.execCommand('insertText', false, ch);
            await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
            times.push(performance.now() - t);
          }
          return times;
        }""")
        im, ip = stats(inside)
        print(f"typing inside a link (letters and a bar): median {im:.0f} ms, p95 {ip:.0f} ms")

        # The [[ list: from "[[" to the list shown, and each letter filtering 2,000 cards.
        page.evaluate(OPEN, LONG)
        page.evaluate(CARET, EDITOR)
        picker = page.evaluate("""async () => {
          const frames = () => new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
          const out = { open: 0, filter: [] };
          document.execCommand('insertText', false, ' [');
          let t = performance.now();
          document.execCommand('insertText', false, '[');
          await frames();
          out.open = performance.now() - t;
          out.shown = !document.querySelector('.ms-picker').hidden;
          for (const ch of 'anbri') {
            t = performance.now();
            document.execCommand('insertText', false, ch);
            await frames();
            out.filter.push(performance.now() - t);
          }
          out.options = document.querySelectorAll('.ms-picker [role=option]').length;
          document.querySelector('.pane.is-active .ms-text').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
          return out;
        }""")
        fm, fp = stats(picker["filter"])
        print(f"the [[ list over {len(cards):,} cards: shown {picker['shown']} after {picker['open']:.0f} ms; "
              f"each letter filtering it median {fm:.0f} ms, p95 {fp:.0f} ms ({picker['options']} shown)")

        # Saving the long chapter with links: the longest task while it's read, saved and answered.
        page.evaluate(OPEN, LONG)
        result = page.evaluate("""async () => {
          const view = worldbuilder.workspace.activePane.view;
          const tasks = [];
          const observer = new PerformanceObserver((l) => { for (const e of l.getEntries()) tasks.push(e.duration); });
          observer.observe({ type: 'longtask' });
          const el = document.querySelector('.pane.is-active .ms-text');
          el.focus();
          document.execCommand('insertText', false, ' measured');
          const t = performance.now();
          await view.session.flush();
          const saved = performance.now() - t;
          await new Promise((r) => setTimeout(r, 1500));
          observer.disconnect();
          return { saved, longest: Math.max(0, ...tasks), status: view.session.status };
        }""")
        print(f"saving the long chapter with links: answered in {result['saved']:.0f} ms; longest browser task meanwhile "
              f"{result['longest']:.0f} ms ({result['status']})")

        # Pasting 50,000 words (with links) into an empty chapter, marks on.
        words = (linked + "\n\n" + linked).split(" ")
        fifty = " ".join(words[:50_000])
        added = api.post(f"{W}/documents/{big_plan}/chapters", json={"title": "Paste measure"}).json()["chapter_id"]
        page.evaluate(OPEN, f"{big_plan}~{added}")
        paste = page.evaluate("""async (text) => {
          const el = document.querySelector('.pane.is-active .ms-text');
          el.focus();
          const tasks = [];
          const observer = new PerformanceObserver((l) => { for (const e of l.getEntries()) tasks.push(e.duration); });
          observer.observe({ type: 'longtask' });
          const data = new DataTransfer(); data.setData('text/plain', text);
          const t = performance.now();
          el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
          await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
          const shown = performance.now() - t;
          await new Promise((r) => setTimeout(r, 2500));
          observer.disconnect();
          const view = worldbuilder.workspace.activePane.view;
          return { shown, longest: Math.max(0, ...tasks), exact: view.session.read() === text };
        }""", fifty)
        print(f"pasting 50,000 words with links, marks on: shown after {paste['shown']:.0f} ms, longest task {paste['longest']:.0f} ms, "
              f"text exact: {paste['exact']}")
        page.wait_for_timeout(2500)
        browser.close()
        api.delete(f"{W}/documents/{big_plan}/chapters/{added}")
finally:
    put(original["text"])
    for entry in api.get(f"{W}/trash").json()["items"]:
        if entry["title"].endswith("Paste measure"):
            api.delete(f"{W}/trash/{entry['entry']}")
