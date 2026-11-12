"""Phase 1 of the maps-performance job in Edge: the sidebar's list draws only the
rows in view (virtuallist.js), and everything it did still works. In a throwaway
world of 240 cards (two folders, two cards with pictures, a hidden card, a
canvas): the rows in the page are few, the list is exactly as tall as when every
row was drawn and each row sits where it sat; scrolling draws the rows it
reaches, with no gap or overlap; each row says its place in the whole list; the
arrow keys walk the whole list in order, Home and End reach its ends, there is
one tab stop; a focused row keeps the focus when it's scrolled far out of view
and when the list redraws; folders open and close by keyboard and stay so after
a reload; a row drags onto a folder, and stays in the page while it's dragged;
right-click and the Menu key open a row's menu far down the list; a row opened
there is marked, and still is after scrolling away and back; the search box
filters and Enter opens the first match; names and contrast. Then the numbers on
the synthetic world (2,000 cards). Against the scratch server on 8765 (never the
real data). Placeholder names only.

Usage: pf1_sidebar.py <synthetic world id> [folder for screenshots]"""
import io
import sys
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

BIG = sys.argv[1]
SHOTS = Path(sys.argv[2]) if len(sys.argv) > 2 else None
BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


# --- the world: 240 cards, 30 of them in Folder A, 2 with pictures, 1 hidden ---
folder_a = api.post(f"{W}/folders", json={"name": "Folder A"}).json()["id"]
folder_b = api.post(f"{W}/folders", json={"name": "Folder B"}).json()["id"]
cards = []
for n in range(1, 241):
    body = {"type": types["Fixture type"], "title": f"Card {n:04d}"}
    cards.append(api.post(f"{W}/cards", json=body).json()["id"])
for card in cards[:30]:
    api.patch(f"{W}/cards/{card}", json={"folder_id": folder_a}).raise_for_status()
picture = io.BytesIO()
Image.new("RGB", (48, 60), (90, 90, 120)).save(picture, "PNG")
for card in (cards[40], cards[41]):
    api.post(f"{W}/cards/{card}/images", files={"file": ("placeholder.png", picture.getvalue(), "image/png")}, data={"as_hero": "true"}).raise_for_status()
api.patch(f"{W}/cards/{cards[50]}", json={"visible": False}).raise_for_status()
board = api.post(f"{W}/documents", json={"kind": "canvas", "title": "Placeholder board"}).json()["id"]

# --- in the page ---
LIST = "document.getElementById('doc-list')"
ROWS = f"[...{LIST}.querySelectorAll('.doc-item')].map((b) => b.querySelector('.doc-title').textContent)"
ORDER = "worldbuilder.sidebar.order.map((e) => e.el ? 'folder:' + e.folder : e.doc.title)"
FOCUSED = "(() => { const a = document.activeElement; return a?.classList.contains('folder-head') ? 'folder:' + a.dataset.folder : a?.querySelector?.('.doc-title')?.textContent || a?.id || a?.tagName; })()"
SAID = "document.getElementById('announcer').textContent"
# Every row as it would be with all of them in the page: a plain list built from
# the sidebar's own rows, measured, and taken out again. [title, top, height].
REFERENCE = """() => {
  const sb = worldbuilder.sidebar;
  const out = [];
  for (const list of document.querySelectorAll('#doc-list ul.doc-items')) {
    const entries = sb.order.filter((e) => e.section && e.section.container === list);
    const plain = document.createElement('ul');
    plain.className = list.className.replace('is-virtual', '');
    plain.style.cssText = 'position:absolute;visibility:hidden;left:0;right:0;top:0';
    for (const e of entries) { const li = document.createElement('li'); li.append(sb.item(e.doc, e.kind, e.doc.folder_id || '')); plain.append(li); }
    list.parentElement.append(plain);
    const top = plain.getBoundingClientRect().top;
    const rows = [...plain.children].map((li) => { const r = li.getBoundingClientRect(); return [li.textContent.trim(), Math.round((r.top - top) * 100) / 100, r.height]; });
    out.push({ height: plain.getBoundingClientRect().height, virtual: list.getBoundingClientRect().height, rows,
      offsets: [...entries.map((e) => e.section.offsets[e.index])], heights: entries.map((e) => e.section.heightOf(e.index)) });
    plain.remove();
  }
  sb.render();  // (item() noted the sample rows as drawn: draw the real ones again)
  return out;
}"""
# The rows in the page, top to bottom: [title, top, bottom, posinset, setsize], per list.
PLACED = f"""() => [...{LIST}.querySelectorAll('ul.doc-items')].map((list) => [...list.children].map((li) => {{
  const r = li.getBoundingClientRect();
  return [li.textContent.trim(), r.top, r.bottom, Number(li.getAttribute('aria-posinset')), Number(li.getAttribute('aria-setsize'))];
}}))"""
VIEW = f"(() => {{ const r = {LIST}.getBoundingClientRect(); return [r.top, r.bottom]; }})()"
TABSTOPS = f"[...{LIST}.querySelectorAll('.doc-item, .folder-head')].filter((el) => el.tabIndex === 0).length"
DRAG = """([kind, from, to]) => {
  const item = document.querySelector(`#doc-list .doc-item[data-id="${from}"]`);
  const dt = new DataTransfer();
  const fire = (el, type) => el.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
  fire(item, 'dragstart');
  if (kind === 'start') return item.classList.contains('is-dragging');
  const target = document.querySelector(`#doc-list .folder-head[data-folder="${to}"]`);
  fire(target, 'dragover'); fire(target, 'drop'); fire(item, 'dragend');
  return true;
}"""
SCROLL_STATS = """async () => {
  const list = document.getElementById('doc-list');
  list.scrollTop = 0;
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const long = [];
  const observer = new PerformanceObserver((found) => { for (const e of found.getEntries()) long.push(e.duration); });
  observer.observe({ type: 'longtask' });
  const gaps = []; let blank = 0;
  let last = await new Promise((r) => requestAnimationFrame(r));
  const end = list.scrollHeight - list.clientHeight;
  while (list.scrollTop < end - 1 && gaps.length < 700) {
    list.scrollTop += 40;
    const now = await new Promise((r) => requestAnimationFrame(r));
    gaps.push(now - last); last = now;
    // Is the middle of the view covered by a row (or a heading) at this very frame?
    const box = list.getBoundingClientRect();
    const hit = document.elementFromPoint(box.left + 60, box.top + box.height / 2);
    if (!hit || !hit.closest('.doc-item, .folder-row, .doc-group-head, .doc-empty')) blank += 1;
  }
  await new Promise((r) => setTimeout(r, 100));
  observer.disconnect();
  gaps.sort((a, b) => a - b);
  return { median: gaps[gaps.length >> 1], p95: gaps[Math.floor(gaps.length * 0.95)], worst: gaps.at(-1), frames: gaps.length, blank,
    long: long.length, longest: Math.max(0, ...long) };
}"""
REDRAW = """async () => { const times = [];
  for (let i = 0; i < 7; i += 1) { const t = performance.now(); worldbuilder.sidebar.render();
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); times.push(performance.now() - t); }
  times.sort((a, b) => a - b); return times[3]; }"""

errors = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": 1400, "height": 900}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "beforeunload" not in m.text else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/worlds/{world}")
        page.wait_for_selector(".doc-group")
        page.evaluate("localStorage.clear()")
        page.reload()
        page.wait_for_selector(".doc-item")
        scroll_to = lambda y: page.evaluate(f"(async () => {{ {LIST}.scrollTop = {y}; await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); }})()")  # noqa: E731

        # --- only the rows in view; the list as tall as ever; rows where they were ---
        order = page.evaluate(ORDER)
        rows = page.evaluate(ROWS)
        check("every row has its place in the list's order, few are in the page",
              len([o for o in order if not o.startswith("folder:")]) == 243 and 20 < len(rows) < 120, f"{len(order)} in order, {len(rows)} in the page")
        counts = page.evaluate(f"[...{LIST}.querySelectorAll('.doc-group-head .count')].map((c) => c.textContent)")
        check("the group headings count every document, in the page or not", counts[0] == "242", str(counts))
        reference = page.evaluate(REFERENCE)
        check("each list is exactly as tall as with every row drawn",
              all(abs(r["height"] - r["virtual"]) < 0.01 for r in reference), str([(r["height"], r["virtual"]) for r in reference]))
        check("every row is placed where it sat with every row drawn, at the height it had",
              all([row[1] for row in r["rows"]] == [round(o, 2) for o in r["offsets"]] and [row[2] for row in r["rows"]] == r["heights"] for r in reference),
              str([(r["rows"][:3], r["offsets"][:3]) for r in reference][:2]))
        tall = [row for r in reference for row in r["rows"] if row[2] > min(x[2] for x in r["rows"])]
        check("a row with a picture is taller, and the rows after it allow for that", sorted(t[0] for t in tall) == ["Card 0041", "Card 0042"], str(tall))

        # --- scrolling draws what it reaches, with no gap or overlap ---
        def placed_ok():
            top, bottom = page.evaluate(VIEW)
            faults = []
            for rows_of in page.evaluate(PLACED):
                for a, b in zip(rows_of, rows_of[1:]):
                    if b[3] == a[3] + 1 and abs(b[1] - a[2] - 1) > 0.01:
                        faults.append(f"{a[0]} ends at {a[2]}, {b[0]} starts at {b[1]}")
                    if b[3] <= a[3]:
                        faults.append(f"out of order: {a[0]} then {b[0]}")
                if any(r[4] != rows_of[0][4] for r in rows_of):
                    faults.append("set sizes differ")
            return faults, top, bottom

        faults, top, bottom = placed_ok()
        check("at the top: rows touch, in order, each saying its place in the list", not faults, "; ".join(faults[:3]))
        scroll_to(4000)
        titles = page.evaluate(ROWS)
        faults, top, bottom = placed_ok()
        covered = page.evaluate(f"""(() => {{ const box = {LIST}.getBoundingClientRect(); const out = [];
          for (let y = box.top + 4; y < box.bottom - 4; y += 12) {{ const el = document.elementFromPoint(box.left + 80, y); if (!el?.closest('.doc-item')) out.push(Math.round(y)); }}
          return out; }})()""")
        check("scrolled to the middle: the rows there are drawn, the view is covered, no gap or overlap",
              "Card 0001" not in titles and not faults and not covered, f"{titles[:3]} {faults[:2]} uncovered at {covered[:5]}")
        positions = page.evaluate(f"[...{LIST}.querySelectorAll('ul.doc-items > li')].map((li) => [li.textContent.trim(), Number(li.getAttribute('aria-posinset'))])")
        loose = [pos for pos in positions if pos[0] == "Card 0100"]
        size = page.evaluate(f"{LIST}.querySelector('.doc-item[data-id=\"{cards[99]}\"]').parentElement.getAttribute('aria-setsize')")
        check("a row far down says its place in the whole list (Card 0100 is 70 of the 212 outside the folder)",
              loose == [["Card 0100", 70]] and size == "212", f"{loose} of {size}")
        scroll_to(10 ** 6)
        check("scrolled to the end: the last card and the canvas are in the page", {"Card 0240", "Placeholder board"} <= set(page.evaluate(ROWS)))
        scroll_to(0)
        check("back at the top: the first rows again, the far ones gone", page.evaluate(ROWS)[0] == "Card 0001" and "Card 0240" not in page.evaluate(ROWS))

        # --- keyboard: the whole list, in order; one tab stop ---
        page.locator("#doc-search").focus()
        page.keyboard.press("ArrowDown")
        check("Down from the search box lands on the first row", page.evaluate(FOCUSED) == order[0], page.evaluate(FOCUSED))
        walked = [page.evaluate(FOCUSED)]
        for _ in range(90):
            page.keyboard.press("ArrowDown")
            walked.append(page.evaluate(FOCUSED))
        check("Down walks the list in order, past the rows first drawn", walked == order[:91], f"{walked[-3:]} against {order[88:91]}")
        check("the focused row is in view", page.evaluate(f"(() => {{ const r = document.activeElement.getBoundingClientRect(); const b = {LIST}.getBoundingClientRect(); return r.top >= b.top - 1 && r.bottom <= b.bottom + 1; }})()"))
        check("one tab stop in the list, on the focused row", page.evaluate(TABSTOPS) == 1 and page.evaluate("document.activeElement.tabIndex") == 0)
        page.keyboard.press("End")
        check("End reaches the last row of the whole list", page.evaluate(FOCUSED) == order[-1] == "Placeholder board", page.evaluate(FOCUSED))
        page.keyboard.press("ArrowUp")
        page.keyboard.press("ArrowUp")
        check("Up walks back", page.evaluate(FOCUSED) == order[-3], page.evaluate(FOCUSED))
        page.keyboard.press("Home")
        check("Home reaches the first", page.evaluate(FOCUSED) == order[0])
        page.keyboard.press("ArrowUp")
        check("Up from the first row goes to the search box", page.evaluate(FOCUSED) == "doc-search", page.evaluate(FOCUSED))

        # --- the focused row stays, scrolled out of view and through a redraw ---
        page.locator(f"#doc-list .doc-item[data-id='{cards[35]}']").focus()
        scroll_to(6000)
        check("a focused row scrolled far out of view keeps the focus (it stays in the page)",
              page.evaluate(FOCUSED) == "Card 0036" and "Card 0037" not in page.evaluate(ROWS), page.evaluate(FOCUSED))
        check("...and is still the one tab stop", page.evaluate(TABSTOPS) == 1)
        api.patch(f"{W}/cards/{cards[200]}", json={"title": "Card 0201 renamed"}).raise_for_status()
        page.evaluate("worldbuilder.store.refreshDocuments()")
        page.wait_for_function("worldbuilder.sidebar.order.some((e) => e.doc?.title === 'Card 0201 renamed')")
        check("a redraw (a card renamed elsewhere) keeps the focus on it and the list where it was",
              page.evaluate(FOCUSED) == "Card 0036" and abs(page.evaluate(f"{LIST}.scrollTop") - 6000) < 2, f"{page.evaluate(FOCUSED)} at {page.evaluate(f'{LIST}.scrollTop')}")
        page.keyboard.press("ArrowDown")
        check("Down from it carries on from there, and brings the next row into view",
              page.evaluate(FOCUSED) == "Card 0037" and page.evaluate(f"(() => {{ const r = document.activeElement.getBoundingClientRect(); const b = {LIST}.getBoundingClientRect(); return r.top >= b.top - 1 && r.bottom <= b.bottom + 1; }})()"),
              page.evaluate(FOCUSED))

        # --- folders ---
        scroll_to(0)
        head = page.locator(f"#doc-list .folder-head[data-folder='{folder_a}']").first
        head.focus()
        page.keyboard.press("ArrowLeft")
        check("Left closes a folder: its rows leave the order, the focus stays on the folder",
              "Card 0001" not in page.evaluate(ORDER) and page.evaluate(FOCUSED) == f"folder:{folder_a}" and head.get_attribute("aria-expanded") == "false")
        page.wait_for_timeout(700)  # (the layout is saved after a pause)
        page.reload()
        page.wait_for_selector(".doc-item")
        head = page.locator(f"#doc-list .folder-head[data-folder='{folder_a}']").first
        check("...and it's still closed after a reload", head.get_attribute("aria-expanded") == "false" and "Card 0001" not in page.evaluate(ORDER))
        head.focus()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowDown")
        check("Right opens it; Down goes into it", page.evaluate(FOCUSED) == "Card 0001", page.evaluate(FOCUSED))
        page.keyboard.press("ArrowLeft")
        check("Left on a row inside goes to its folder", page.evaluate(FOCUSED) == f"folder:{folder_a}", page.evaluate(FOCUSED))

        # --- dragging ---
        # Everything announced from here on (the Undo toast speaks right after a move).
        page.evaluate("""() => { window.__said = []; new MutationObserver(() => window.__said.push(document.getElementById('announcer').textContent))
          .observe(document.getElementById('announcer'), { childList: true, characterData: true, subtree: true }); }""")
        scroll_to(1500)
        page.wait_for_selector(f"#doc-list .doc-item[data-id='{cards[60]}']")
        check("a drag marks its row", page.evaluate(DRAG, ["start", cards[60], ""]))
        scroll_to(7000)
        check("a row being dragged stays in the page while the list scrolls away from it",
              page.evaluate(f"Boolean({LIST}.querySelector('.doc-item.is-dragging[data-id=\"{cards[60]}\"]'))") and "Card 0062" not in page.evaluate(ROWS))
        page.evaluate(f"{LIST}.querySelector('.doc-item[data-id=\"{cards[60]}\"]').dispatchEvent(new DragEvent('dragend', {{ bubbles: true }}))")
        check("...and leaves it when the drag ends", page.evaluate(f"!{LIST}.querySelector('.doc-item[data-id=\"{cards[60]}\"]')"))
        scroll_to(1500)
        page.wait_for_selector(f"#doc-list .doc-item[data-id='{cards[61]}']")
        page.evaluate(DRAG, ["drop", cards[61], folder_b])
        page.wait_for_function(f"worldbuilder.store.getDoc('card', '{cards[61]}')?.folder_id === '{folder_b}'", timeout=8000)
        page.wait_for_timeout(300)
        said = page.evaluate("window.__said")
        check("a row dropped on a folder moves there (saved, and said)",
              api.get(f"{W}/cards/{cards[61]}").json()["card"]["folder_id"] == folder_b and any("Moved to Folder B" in text for text in said), str(said))
        in_b = page.evaluate(f"[...{LIST}.querySelectorAll('.doc-items.in-folder[data-drop-folder=\"{folder_b}\"] .doc-title')].map((t) => t.textContent)")
        check("...and is listed in it", in_b == ["Card 0062"], str(in_b))

        # --- menus, far down the list ---
        scroll_to(5000)
        far = page.locator("#doc-list .doc-item", has_text="Card 0170")
        far.wait_for(state="visible", timeout=8000)
        # Brought into view first and settled: a scroll arriving after the menu
        # opens closes it (menu.js), and a real right-click doesn't scroll.
        far.scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        before = page.evaluate(FOCUSED)
        far.click(button="right")
        menu = page.locator("[role=menu]")
        menu.wait_for(state="visible", timeout=5000)
        check("right-click on a row far down opens its menu", "Delete" in menu.inner_text() and "Card 0170" in (menu.get_attribute("aria-label") or ""), menu.get_attribute("aria-label") or "")
        page.keyboard.press("Escape")
        check("...and Escape gives the focus back to where it was (a right-click moves no focus)", page.evaluate(FOCUSED) == before, f"{page.evaluate(FOCUSED)}, was {before}")
        scroll_to(5000)
        far.wait_for(state="visible", timeout=8000)
        far.scroll_into_view_if_needed()
        far.focus()
        page.wait_for_timeout(200)
        page.keyboard.press("ContextMenu")
        menu.wait_for(state="visible", timeout=5000)
        check("the Menu key on a row opens the same menu", "Duplicate" in menu.inner_text() and "Card 0170" in (menu.get_attribute("aria-label") or ""))
        page.keyboard.press("Escape")
        check("...and Escape gives the focus back to the row", page.evaluate(FOCUSED) == "Card 0170", page.evaluate(FOCUSED))

        # --- opening, and the mark of what's open ---
        far.click()
        page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'card:{cards[169]}'", timeout=8000)
        check("a click on a row far down opens it and marks it", far.get_attribute("aria-current") == "true")
        scroll_to(0)
        check("(scrolled away, the row is out of the page)", page.evaluate(f"!{LIST}.querySelector('.doc-item[data-id=\"{cards[169]}\"]')")
              or page.evaluate(FOCUSED) == "Card 0170")
        page.locator("#doc-search").focus()  # the focus leaves the row, so nothing holds it in the page
        scroll_to(0)
        scroll_to(5000)
        page.wait_for_selector(f"#doc-list .doc-item[data-id='{cards[169]}']")
        check("scrolled back, it's drawn again with its mark",
              page.locator(f"#doc-list .doc-item[data-id='{cards[169]}']").get_attribute("aria-current") == "true")
        page.evaluate(f"worldbuilder.workspace.open('card', '{cards[171]}', {{ beside: true }})")
        page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'card:{cards[171]}'", timeout=8000)
        check("another opened beside: the active mark moves, the first keeps the open mark",
              page.locator(f"#doc-list .doc-item[data-id='{cards[171]}']").get_attribute("aria-current") == "true"
              and "is-shown" in page.locator(f"#doc-list .doc-item[data-id='{cards[169]}']").get_attribute("class"))

        # --- search ---
        page.locator("#doc-search").fill("Card 023")
        found = page.evaluate(ROWS)
        check("the search box filters the whole list, not just the rows in the page", found == [f"Card {n:04d}" for n in range(230, 240)], str(found))
        page.keyboard.press("Enter")
        page.wait_for_function(f"worldbuilder.workspace.activeKey() === 'card:{cards[229]}'", timeout=8000)
        check("Enter opens the first match", True)
        page.locator("#doc-search").fill("")
        check("cleared, the whole list is back", len([o for o in page.evaluate(ORDER) if not o.startswith("folder:")]) == 243)
        hidden = page.locator(f"#doc-list .doc-item[data-id='{cards[50]}']")
        scroll_to(700)
        hidden.wait_for(state="visible", timeout=8000)
        check("a hidden card's row still shows its mark", "is-hidden-doc" in hidden.get_attribute("class") and hidden.locator(".doc-hidden").count() == 1)
        found = page.evaluate(UNNAMED, "#sidebar") + page.evaluate(CONTRAST, "#sidebar")
        check("names and contrast in the sidebar", not found, "; ".join(map(str, found[:4])))
        if SHOTS:
            page.screenshot(path=str(SHOTS / "pf1_sidebar.png"))

        # --- the numbers, on the synthetic world ---
        page.goto(f"{BASE}/worlds/{BIG}")
        page.wait_for_selector(".doc-item")
        page.evaluate("localStorage.clear()")
        page.reload()
        page.wait_for_selector(".doc-item")
        page.wait_for_timeout(500)
        total = page.evaluate("[...worldbuilder.store.documents.values()].filter((d) => d.kind === 'card').length")
        in_page = page.evaluate(f"{LIST}.querySelectorAll('.doc-item').length")
        redraw = page.evaluate(REDRAW)
        check(f"{total:,} cards: {in_page} rows in the page; a full redraw {redraw:.0f} ms (under 150)", in_page < 150 and redraw < 150)
        stats = page.evaluate(SCROLL_STATS)
        check(f"scrolling the whole list, 40 px a frame: median {stats['median']:.1f} ms a frame ({1000 / stats['median']:.0f} a second), "
              f"95th percentile {stats['p95']:.1f}, worst {stats['worst']:.1f}; never an empty view ({stats['frames']} frames); "
              f"tasks over 50 ms: {stats['long']}",
              stats["median"] <= 17 and stats["blank"] == 0 and stats["long"] == 0, str(stats))
        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
    if errors and len(results) and results[-1] is not False:
        print("page or console errors so far: " + "; ".join(errors[:4]))
print(f"{sum(results)} of {len(results)} passed")
sys.exit(0 if all(results) else 1)
