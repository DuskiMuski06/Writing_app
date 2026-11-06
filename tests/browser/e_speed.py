"""Speed of formatted text in Edge, on the scratch copy's synthetic world with its
manuscript (tests/synthetic_world.py --manuscript): the code on `master` against the
working tree, alternated on the long chapter, so the machine's fast and slow states
fall on both. The acceptance run of the formatting job (PROGRESS.md section 18): a
chapter without markers, one with 4% of its words marked, and one whose whole text is a
passage (synthetic filler).

The script's typing time has a floor of two frames (14 ms on this machine), which
hides any difference, so when the old code reads near it, the CPU is slowed the same
on both until the old code reads about what the machine's slow state gives (20 ms or
more). The rate used is printed. Nothing it types is kept.

Each round types 30 keys on each side. A closing key's p95 has a limit of its own.

"tw" is the chapter without markers with typewriter scrolling on, against the old code.

Usage: e_speed.py [rounds] [none,4,passage,tw]   (rounds 0: only the paste at the end)"""
import re
import statistics
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = "http://127.0.0.1:8765"
WORLD = "synthetic-large-world-6e9b16"
W = f"/api/worlds/{WORLD}"
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 2
WHICH = (sys.argv[2] if len(sys.argv) > 2 else "none,4,passage").split(",")
REPO = Path(__file__).resolve().parents[2]
api = httpx.Client(base_url=BASE, timeout=120)
source = (REPO / "tests/browser/m2_perf.py").read_text(encoding="utf-8")
TYPE = re.search(r'TYPE = """(.*?)"""', source, re.S).group(1)
OPEN = re.search(r'OPEN = """(.*?)"""', source, re.S).group(1)


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, check=True).stdout


untracked = set(git("ls-files", "--others", "--exclude-standard", "app/static").decode().split())
OLD = {name[len("app"):]: git("show", f"master:{name}") for name in git("diff", "--name-only", "--diff-filter=MT", "master", "--", "app/static").decode().split() if name not in untracked}


def serve_master(route):
    path = urlparse(route.request.url).path
    if path in OLD:
        route.fulfill(body=OLD[path], content_type="text/css" if path.endswith(".css") else "text/javascript")
    else:
        route.continue_()


plans = [d for d in api.get(f"{W}/documents").json() if d["kind"] == "plan"]
long_plan = next(p["id"] for p in plans if "p1c0" in api.get(f"{W}/documents/{p['id']}/manuscript").json()["chapters"])
url = f"{W}/documents/{long_plan}/chapters/p1c0/text"
LONG = f"{long_plan}~p1c0"
plain = api.get(url).json()


def marked(scale):
    if not scale or scale == "tw":
        return plain["text"], 0
    if scale == "passage":
        return "::: justify first\n" + plain["text"] + "\n:::", 0
    n = {"i": 0, "m": 0}

    def mark(match):
        n["i"] += 1
        if n["i"] % (307 * scale) == 0 and not set(match.group(0)) & set("{}|[]"):
            n["m"] += 1
            return "{{script:a-language|" + match.group(0) + "}}"
        for every, marker in ((211, "++"), (97, "**"), (40, "*")):
            if n["i"] % (every * scale) == 0:
                n["m"] += 1
                return f"{marker}{match.group(0)}{marker}"
        return match.group(0)
    text = re.sub(r"[^\s*+]+", mark, plain["text"])
    return text, n["m"] / n["i"]


def reset(text):
    now = api.get(url).json()
    api.put(url, json={"text": text, "base_revision": now["revision"]})


def p95(values):
    values = sorted(values)
    return values[max(0, int(len(values) * 0.95) - 1)]


# The key that closes a marker (the line rebuilt, the marks scanned again), and Ctrl+Z after it.
CLOSE = """async () => {
  const el = document.querySelector('.pane.is-active .ms-text');
  el.focus();
  let rebuilt = 0;
  const real = document.execCommand.bind(document);
  document.execCommand = (...a) => { if (a[0] === 'insertHTML') rebuilt += 1; return real(...a); };
  const closing = [];
  for (let i = 0; i < 6; i += 1) {
    let line = el.children[Math.floor(el.children.length / 2) + i * 4];
    while (!line.firstChild || line.firstChild.nodeType !== 3 || line.firstChild.data.indexOf(' ', 20) < 0) line = line.nextElementSibling;
    const node = line.firstChild;
    const r = document.createRange(); r.setStart(node, node.data.indexOf(' ', 20)); r.collapse(true);
    getSelection().removeAllRanges(); getSelection().addRange(r);
    line.scrollIntoView({ block: 'center' });
    await new Promise((res) => setTimeout(res, 100));
    for (const ch of ' *ab') { real('insertText', false, ch); await new Promise((res) => requestAnimationFrame(res)); }
    const t = performance.now();
    real('insertText', false, '*');
    await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
    closing.push(performance.now() - t);
  }
  const enter = [];
  for (let i = 0; i < 6; i += 1) {
    const t = performance.now();
    real('insertParagraph');
    await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
    enter.push(performance.now() - t);
  }
  const undo = [];
  const text = await import('/static/js/manuscript/text.js');
  if (text.historyStep) for (let i = 0; i < 6; i += 1) {
    const t = performance.now();
    text.historyStep(el, 'undo');
    await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
    undo.push(performance.now() - t);
  }
  return { closing, enter, undo, rebuilt };
}"""
PASTE = """async (text) => {
  const el = document.querySelector('.pane.is-active .ms-text');
  el.focus();
  const data = new DataTransfer(); data.setData('text/plain', text);
  const t = performance.now();
  el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const shown = performance.now() - t;
  await new Promise((r) => setTimeout(r, 1500));
  return { shown, exact: worldbuilder.workspace.activePane.view.session.read() === text };
}"""


def open_page(browser, build, rate, typewriter=False):
    context = browser.new_context(viewport={"width": 1400, "height": 900})
    page = context.new_page()
    if typewriter and build == "now":
        page.add_init_script("""try { localStorage.setItem('worldbuilder:writing', JSON.stringify({ typewriter: true })); } catch {}""")
    page.on("dialog", lambda d: d.accept())
    if build == "master":
        page.route("**/static/**", serve_master)
    page.goto(f"{BASE}/worlds/{WORLD}")
    page.wait_for_selector(".doc-group")
    page.wait_for_timeout(800)
    if rate > 1:
        context.new_cdp_session(page).send("Emulation.setCPUThrottlingRate", {"rate": rate})
    return context, page


LIMITS = {0: None, "tw": None, 1: 35, "passage": 30}  # the median limit; no markers is compared with the old code
NAMES = {0: "no markers", "tw": "no markers, typewriter scrolling on", 1: "4% marked", "passage": "the whole chapter in ::: justify first"}
failed = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        # How much to slow the CPU, so the old code reads above the script's floor.
        rate = 1
        if ROUNDS:
            reset(plain["text"])
            context, page = open_page(browser, "master", 1)
            cdp = context.new_cdp_session(page)
            page.evaluate(OPEN, LONG)
            for candidate in (1, 1.2, 1.4, 1.6, 2):
                rate = candidate
                cdp.send("Emulation.setCPUThrottlingRate", {"rate": rate})
                reading = statistics.median(page.evaluate(TYPE, [".pane.is-active .ms-text", 24]))
                print(f"the code on master, CPU slowed {rate}x: typing median {reading:.1f} ms", flush=True)
                if reading >= 20:
                    break
            context.close()

        for scale in [{"none": 0, "4": 1, "passage": "passage", "tw": "tw"}[name] for name in WHICH] if ROUNDS else ():
            text, share = marked(scale)
            print(f"\n{NAMES[scale]} ({share:.1%} of words):", flush=True)
            times = {"master": [], "now": []}
            opens = {"master": [], "now": []}
            closing = {"master": [], "now": []}
            enter = {"master": [], "now": []}
            undo = []
            rebuilt = 0
            for _ in range(ROUNDS):
                for build in ("master", "now"):
                    reset(text)
                    context, page = open_page(browser, build, rate, scale == "tw")
                    opens[build].append(page.evaluate(OPEN, LONG))
                    times[build] += page.evaluate(TYPE, [".pane.is-active .ms-text", 30])
                    if scale and scale != "tw":
                        out = page.evaluate(CLOSE)
                        closing[build] += out["closing"]
                        enter[build] += out["enter"]
                        undo += out["undo"]
                        rebuilt += out["rebuilt"] if build == "now" else 0
                    context.close()
            for build in times:
                extra = (f"; closing key median {statistics.median(closing[build]):.1f}, slowest {max(closing[build]):.1f}"
                         f"; Enter median {statistics.median(enter[build]):.1f}, slowest {max(enter[build]):.1f}") if closing[build] else ""
                print(f"  {build}: typing median {statistics.median(times[build]):.1f} ms, p95 {p95(times[build]):.1f}; open median {statistics.median(opens[build]):.0f} ms{extra}", flush=True)
            before, after = statistics.median(times["master"]), statistics.median(times["now"])
            if undo:
                print(f"  Ctrl+Z median {statistics.median(undo):.1f} ms, slowest {max(undo):.1f}; {rebuilt} lines rebuilt by closing keys", flush=True)
                top = p95(closing["now"])
                print(f"  acceptance, the closing key's p95 at or under 100 ms: {'met' if top <= 100 else 'NOT MET'} ({top:.1f} ms; median {statistics.median(closing['now']):.1f})", flush=True)
                failed += [] if top <= 100 else [f"{NAMES[scale]}, closing key"]
            limit = LIMITS[scale]
            if limit is None:
                # Only a slowdown is a miss: being faster than the old code isn't.
                same = after - before <= 2 and p95(times["now"]) - p95(times["master"]) <= 2
                print(f"  acceptance, median and p95 no more than 2 ms over the old code: {'met' if same else 'NOT MET'}", flush=True)
                failed += [] if same else [NAMES[scale]]
            else:
                print(f"  acceptance, median at or under {limit} ms: {'met' if after <= limit else 'NOT MET'} ({after:.1f} ms; the old code {before:.1f} ms)", flush=True)
                failed += [] if after <= limit else [NAMES[scale]]

        # Pasting 50,000 words with markers.
        text, _ = marked(1)
        words = (text + "\n\n" + text).split(" ")
        fifty = " ".join(words[:50_000])
        added = api.post(f"{W}/documents/{long_plan}/chapters", json={"title": "Paste measure"}).json()["chapter_id"]
        context, page = open_page(browser, "now", 1)
        page.evaluate(OPEN, f"{long_plan}~{added}")
        out = page.evaluate(PASTE, fifty)
        print(f"\npasting 50,000 words, 4% marked, CPU not slowed: shown after {out['shown']:.0f} ms, text exact: {out['exact']}", flush=True)
        failed += [] if out["exact"] else ["the paste wasn't exact"]
        context.close()
        browser.close()
        api.delete(f"{W}/documents/{long_plan}/chapters/{added}")
finally:
    reset(plain["text"])
    for entry in api.get(f"{W}/trash").json()["items"]:
        if entry["title"].endswith("Paste measure"):
            api.delete(f"{W}/trash/{entry['entry']}")
print("\nacceptance: " + ("all met" if not failed else "NOT MET: " + ", ".join(failed)))
sys.exit(1 if failed else 0)
