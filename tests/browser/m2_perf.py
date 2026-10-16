"""M2 speed in Edge, on the scratch copy's synthetic world with its manuscript
(tests/synthetic_world.py --manuscript): opening a 3,000-word and the long
chapter (from a blank tab, and with the planner's Write); typing in the long chapter against a bare editor of the same text,
alternated (the machine drifts between fast and slow states); the longest
browser task while it's saved; reading its text back; and pasting 50,000 words.
Nothing it types is kept: the long chapter's text is put back at the end.

Usage: m2_perf.py"""
import statistics
import sys
import time

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = "http://127.0.0.1:8765"
WORLD = "synthetic-large-world-6e9b16"
W = f"/api/worlds/{WORLD}"
api = httpx.Client(base_url=BASE, timeout=120)
plans = [d for d in api.get(f"{W}/documents").json() if d["kind"] == "plan"]
summaries = {p["id"]: api.get(f"{W}/documents/{p['id']}/manuscript").json()["chapters"] for p in plans}
big_plan = next(pid for pid, chs in summaries.items() if "p0c0" in chs)
long_plan = next(pid for pid, chs in summaries.items() if "p1c0" in chs)
SHORT, LONG = f"{big_plan}~p0c0", f"{long_plan}~p1c0"
long_url = f"{W}/documents/{long_plan}/chapters/p1c0/text"
original = api.get(long_url).json()
print(f"chapters: 3,000-word {summaries[big_plan]['p0c0']['words']:,} words; long {summaries[long_plan]['p1c0']['words']:,} words "
      f"({summaries[long_plan]['p1c0']['characters']:,} characters)")

OPEN = """async (key) => {
  const ws = worldbuilder.workspace;
  // From a blank tab, with nothing else drawing: closing a tab shows the one under it
  // (here, possibly a 1,000-scene planner), which mustn't be counted.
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

FROM_PLAN = """async ([plan, chapter]) => {
  const ws = worldbuilder.workspace;
  for (const tab of [...ws.tabs]) if (tab.kind === 'chapter' || tab.kind === 'plan') ws.closeTab(tab.key);
  ws.open('plan', plan, { focus: true });
  await new Promise((r) => setTimeout(r, 2500));
  const t = performance.now();
  ws.activePane.view.write(chapter);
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

TYPE = """async ([selector, count]) => {
  const el = document.querySelector(selector);
  const mid = el.children[Math.floor(el.children.length / 2)];
  el.focus();
  const node = mid.firstChild || mid;
  const r = document.createRange(); r.setStart(node, node.nodeType === 3 ? Math.floor(node.data.length / 2) : 0); r.collapse(true);
  getSelection().removeAllRanges(); getSelection().addRange(r);
  mid.scrollIntoView({ block: 'center' });
  await new Promise((res) => setTimeout(res, 600));
  const times = [];
  for (const ch of ' kaveroli dal tor mesh '.repeat(4).slice(0, count)) {
    const t = performance.now();
    document.execCommand('insertText', false, ch);
    await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
    times.push(performance.now() - t);
  }
  return times;
}"""

BARE = """(text) => {
  document.getElementById('m2bare')?.remove();
  const host = document.createElement('div');
  host.id = 'm2bare';
  host.style.cssText = 'position:fixed;inset:60px 80px 60px 420px;overflow:auto;z-index:99999;background:var(--main);padding:24px';
  const el = document.createElement('div');
  el.contentEditable = 'true';
  el.className = 'ms-text';
  el.style.cssText = 'max-width:38em;margin:0 auto;font-family:var(--font-serif);font-size:18px;line-height:1.6;white-space:pre-wrap';
  for (const line of text.split('\\n')) { const d = document.createElement('div'); if (line) d.textContent = line; else d.append(document.createElement('br')); el.append(d); }
  host.append(el); document.body.append(host);
  return true;
}"""


def stats(values):
    values = sorted(values)
    return statistics.median(values), values[max(0, int(len(values) * 0.95) - 1)]


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1400, "height": 900}).new_page()
        page.goto(f"{BASE}/worlds/{WORLD}")
        page.wait_for_selector(".doc-group")
        page.wait_for_timeout(1500)
        for label, key in (("3,000 words", SHORT), ("long chapter", LONG)):
            runs = [page.evaluate(OPEN, key) for _ in range(4)]
            print(f"open the {label}, text shown and counted: median {statistics.median(runs[1:]):.0f} ms (first {runs[0]:.0f} ms)")
        runs = [page.evaluate(FROM_PLAN, [big_plan, "p0c1"]) for _ in range(4)]
        print(f"open a 3,000-word chapter with the planner's Write (the plan's tab active), text shown and counted: "
              f"median {statistics.median(runs[1:]):.0f} ms (first {runs[0]:.0f} ms)")

        # Typing: the writing page against a bare editor of the same text, alternated.
        times = {"writing page": [], "bare editor": []}
        for _ in range(3):
            page.evaluate("document.getElementById('m2bare')?.remove()")
            page.evaluate(OPEN, LONG)
            times["writing page"] += page.evaluate(TYPE, [".pane.is-active .ms-text", 30])
            page.evaluate(BARE, original["text"])
            times["bare editor"] += page.evaluate(TYPE, ["#m2bare .ms-text", 30])
        page.evaluate("document.getElementById('m2bare')?.remove()")
        page_median, page_p95 = stats(times["writing page"])
        bare_median, bare_p95 = stats(times["bare editor"])
        print(f"typing in the long chapter: writing page median {page_median:.0f} ms, p95 {page_p95:.0f} ms; "
              f"bare editor median {bare_median:.0f} ms, p95 {bare_p95:.0f} ms; ratio {page_median / bare_median:.2f}")

        # Saving the long chapter: the longest task while it's read, saved and answered.
        page.evaluate(OPEN, LONG)
        result = page.evaluate("""async () => {
          const view = worldbuilder.workspace.activePane.view;
          const tasks = [];
          const observer = new PerformanceObserver((l) => { for (const e of l.getEntries()) tasks.push(e.duration); });
          observer.observe({ type: 'longtask' });
          const reads = [];
          for (let i = 0; i < 5; i += 1) { const t = performance.now(); view.session.read(); reads.push(performance.now() - t); }
          const el = document.querySelector('.pane.is-active .ms-text');
          el.focus();
          document.execCommand('insertText', false, ' measured');
          const t = performance.now();
          await view.session.flush();
          const saved = performance.now() - t;
          await new Promise((r) => setTimeout(r, 1500));
          observer.disconnect();
          reads.sort((a, b) => a - b);
          return { read: reads[2], saved, longest: Math.max(0, ...tasks), status: view.session.status };
        }""")
        print(f"saving the long chapter: reading its text back {result['read']:.1f} ms; the save answered in {result['saved']:.0f} ms; "
              f"longest browser task meanwhile {result['longest']:.0f} ms ({result['status']})")

        # Pasting 50,000 words into an empty chapter of the 100-chapter plan.
        filler = (original["text"] + "\n\n" + original["text"])
        words = filler.split(" ")
        fifty = " ".join(words[:50_000])
        empty_plan = big_plan
        chapters = api.get(f"{W}/documents/{empty_plan}").json()["data"]["chapters"]
        added = api.post(f"{W}/documents/{empty_plan}/chapters", json={"title": "Paste measure"}).json()["chapter_id"]
        page.evaluate(OPEN, f"{empty_plan}~{added}")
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
        print(f"pasting 50,000 words: shown after {paste['shown']:.0f} ms, longest task {paste['longest']:.0f} ms, text exact: {paste['exact']}")
        page.wait_for_timeout(2500)
        browser.close()
        api.delete(f"{W}/documents/{empty_plan}/chapters/{added}")
finally:
    current = api.get(long_url).json()
    api.put(long_url, json={"text": original["text"], "base_revision": current["revision"]})
    for entry in api.get(f"{W}/trash").json()["items"]:
        if entry["title"].endswith("Paste measure"):
            api.delete(f"{W}/trash/{entry['entry']}")
