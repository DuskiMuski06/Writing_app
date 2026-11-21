"""F5 speed: keystroke-to-frame while typing in sections dense with marks.

Works on the code before and after F5, so the two can be compared. A throwaway
world on the scratch server (port 8765) with 2,000 detected dictionary words and
2,000 cards (written as files, placeholder names only). Sections:
  dense both    65,000 characters, about 2,400 dictionary words and 2,400 card names
  dense words   65,000 characters, about 2,400 dictionary words and no card names
  plain         65,000 characters with nothing to mark
  short both    about 2,000 characters with both kinds
Each is typed into twice (12 keystrokes, then a pause, then 12 more), as in d6.

Usage: f5_speed.py <scratch data/worlds dir> [label]"""
import json
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture_world  # noqa: E402

data_dir = Path(sys.argv[1])
label = sys.argv[2] if len(sys.argv) > 2 else ""
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world = api.post("/api/worlds", json={"name": "Ffive speed"}).json()["id"]
W = f"/api/worlds/{world}"

language = api.post(f"{W}/languages", data={"name": "Speedlang", "script": "none"}).json()
api.patch(f"{W}/documents/{language['id']}", json={"data": {"detect": True}})
for prefix in ("zq", "zr"):
    api.post(f"{W}/languages/{language['id']}/words/import",
             json={"text": "\n".join(f"{prefix}{i:04d} = placeholder" for i in range(1000)), "dry_run": False})

# 2,000 cards, written straight into the scratch folder (the API would take minutes).
cards_dir = data_dir / world / "cards"
stamp = "2026-01-01T00:00:00+00:00"
for i in range(2000):
    card_id = f"kard{i:04d}-000000"
    (cards_dir / f"{card_id}.json").write_text(json.dumps({
        "id": card_id, "type": "character", "title": f"Kard{i:04d}", "schema_version": 2,
        "created_at": stamp, "updated_at": stamp}), encoding="utf-8")


def section(text):
    return api.post(f"{W}/cards", json={"type": "place", "title": f"Text {time.time_ns()}",
                                        "body": [fixture_world.text_row("", text)]}).json()


both = section(" ".join(f"word zq{i % 1000:04d} and Kard{i % 2000:04d} here" for i in range(2400)))
words = section(" ".join(f"word zq{i % 1000:04d} and more text here" for i in range(2400)))
plain = section(" ".join("word plain and more text here" for _ in range(2400)))
short = section(" ".join(f"word zq{i:04d} and Kard{i:04d} here" for i in range(70)))

TYPE = """async () => {
  const el = document.querySelector('.pane.is-active .section-body');
  const times = [];
  for (let run = 0; run < 2; run += 1) {
    for (const ch of ' zq0001 xyzw') {
      const t = performance.now();
      document.execCommand('insertText', false, ch);
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      times.push(performance.now() - t);
    }
    await new Promise((r) => setTimeout(r, 900));
  }
  times.sort((a, b) => a - b);
  return { chars: el.textContent.length, median: times[times.length >> 1], p90: times[Math.floor(times.length * 0.9)], worst: times.at(-1) };
}"""

COUNTS = """() => ({ lexicon: [...(CSS.highlights.get('lexicon') || [])].length,
  mention: [...(CSS.highlights.get('mention') || [])].length })"""

try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1500, "height": 950}).new_page()
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        print(f"--- {label}")
        for name, card in (("dense both", both), ("dense words", words), ("plain", plain), ("short both", short)):
            page.evaluate(f"worldbuilder.workspace.open('card', '{card['id']}')")
            page.wait_for_selector(".pane.is-active .section-body")
            page.wait_for_timeout(2500)  # marks built and registered
            counts = page.evaluate(COUNTS)
            page.locator(".pane.is-active .section-body").click()
            page.keyboard.press("Control+End")
            page.wait_for_timeout(800)
            result = page.evaluate(TYPE)
            print(f"{name:12} {result['chars']:>6,} chars; registered marks {counts['lexicon']} words, {counts['mention']} names; "
                  f"keystroke-to-frame median {result['median']:.1f} ms, p90 {result['p90']:.1f} ms, worst {result['worst']:.1f} ms")
            page.wait_for_timeout(1500)  # let it save before moving on
        browser.close()
finally:
    api.delete(f"/api/worlds/{world}")
