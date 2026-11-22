"""P3 of the workspace-drag job in Edge: panes in other windows of the same world.

Two (or three) pages of one browser context are the windows: they share
localStorage and BroadcastChannel as real windows do. Each window keeps its own
layout through reloads and closes; a fresh window while another is open starts
with the new-tab page; numbers in titles. "Move to window…" and "Move to new
window" for panes and tabs, both windows saying what happened; a document typed
in just before a move reaching the server exactly once (a card and a chapter); a
map keeping exactly one editor; a document already open there focused, not opened
twice; a save that fails, and a window that doesn't answer, moving nothing; a drop
from another window (synthetic drag events: Playwright can't drag between pages);
the window picker in all six styles.

Against the scratch server on 8765 (never the real data), in the frozen fixture
world, deleted at the end. Placeholder strings only.

Usage: pa5_windows.py [--only SECTION[,SECTION]] [folder for screenshots]
Sections: layouts, menu, move, unsaved, existing, fail, new, map, drop, styles."""
import json
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fixture_world  # noqa: E402
from probes import CONTRAST, UNNAMED  # noqa: E402

SECTIONS = ["layouts", "menu", "move", "unsaved", "existing", "fail", "new", "map", "drop", "styles"]
args = sys.argv[1:]
ONLY = None
if "--only" in args:
    i = args.index("--only")
    ONLY = set(args[i + 1].split(","))
    del args[i:i + 2]
    unknown = ONLY - set(SECTIONS)
    if unknown:
        sys.exit(f"unknown section(s): {', '.join(sorted(unknown))}; choose from {', '.join(SECTIONS)}")
SHOTS = Path(args[0]) if args else None
STYLES = ["classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow"]

BASE = "http://127.0.0.1:8765"
api = httpx.Client(base_url=BASE, timeout=120)
world, types = fixture_world.create(api)
W = f"/api/worlds/{world}"
api.patch(W, json={"style": "ember-tide"})
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


FILLER = "\n".join(f"Filler line {i}." for i in range(300))
NAMES = {}


def card(title, body="short filler"):
    cid = api.post(f"{W}/cards", json={"type": types["Fixture type"], "title": title,
                                        "body": [fixture_world.text_row("Filler", body)]}).json()["id"]
    NAMES[f"card:{cid}"] = title
    return f"card:{cid}"


A = card("Card 0001", FILLER)
B = card("Card 0002")
C = card("Card 0003")
PLAN = api.post(f"{W}/documents", json={"kind": "plan", "title": "Plan 01"}).json()["id"]
CHAPTER = api.post(f"{W}/documents/{PLAN}/chapters", json={"title": "Chapter 01"}).json()["chapter_id"]
api.put(f"{W}/documents/{PLAN}/chapters/{CHAPTER}/text", json={"text": "Opening line.", "base_revision": 0})
CH = f"chapter:{PLAN}~{CHAPTER}"
MAP = "map:" + api.post(f"{W}/maps", json={"title": "Map 01", "width": 256, "height": 128}).json()["id"]

PANE = "(key) => worldbuilder.workspace.panes.find((p) => p.tabKey === key)"
LAYOUT = "worldbuilder.workspace.model.columns.map((c) => c.panes.map((p) => p.tabKey))"
KEYS = "worldbuilder.workspace.panes.map((p) => p.tabKey)"
TABS = "worldbuilder.workspace.tabs.map((t) => t.key)"
CLEAR = "w => Object.keys(localStorage).filter((k) => k.startsWith(`worldbuilder:workspace:${w}`) || k.startsWith(`worldbuilder:window-alive:${w}:`)).forEach((k) => localStorage.removeItem(k))"
SAID = "document.getElementById('announcer').textContent"
EDITING = "worldbuilder.workspace.panes.filter((p) => p.tabKey.startsWith('map:')).map((p) => Boolean(p.view?.editing))"


def card_text(key):
    return fixture_world.texts(api.get(f"{W}/cards/{key.split(':', 1)[1]}").json()["card"])[0][1]


def wanted(section):
    return ONLY is None or section in ONLY


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        context = browser.new_context(viewport={"width": 1400, "height": 860})
        errors = []

        def window():
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" and "Failed to load resource" not in m.text else None)
            page.on("dialog", lambda d: d.accept())
            page.goto(f"{BASE}/worlds/{world}")
            page.wait_for_selector(".doc-group")
            page.wait_for_function("window.worldbuilder?.windows?.ready")
            return page

        def shut(page):
            """Close a window as the browser does, its pagehide included
            (Playwright's plain close() skips the page's unload handlers)."""
            page.close(run_before_unload=True)
            until(page.is_closed, 5)

        def fresh(n=2):
            """n new windows in a new browser context: no window, saved layout or
            channel left from the section before."""
            global context
            context.close()
            context = browser.new_context(viewport={"width": 1400, "height": 860})
            return [window() for _ in range(n)]

        def opened(page, key, beside=False):
            kind, did = key.split(":", 1)
            page.evaluate(f"worldbuilder.workspace.open('{kind}', '{did}', {{ beside: {str(beside).lower()} }})")

        def said(page, text, limit=4000):
            try:
                page.wait_for_function("t => document.getElementById('announcer').textContent === t", arg=text, timeout=limit)
                return True
            except Exception:
                return False

        def until(test, limit=5):
            end = time.monotonic() + limit
            while time.monotonic() < end:
                if test():
                    return True
                time.sleep(0.05)
            return False

        def pane_menu(page, key):
            page.bring_to_front()
            # A menu left open (Escape pressed in a window not in front doesn't reach it) would just be closed by the click.
            page.evaluate("import('/static/js/menu.js').then((m) => m.closeMenu())")
            page.evaluate(f"(key) => ({PANE})(key).moreButton.click()", key)
            page.wait_for_selector("[role=menu][aria-label='Pane actions']")

        def item(page, label):
            return page.locator("[role=menu] [role=menuitem]", has_text=label)

        def move_to(page, key, number):
            pane_menu(page, key)
            if item(page, "Move to window…").is_disabled():
                print("  (Move to window… is off: roster", page.evaluate("JSON.stringify(worldbuilder.windows.others())"), "tabs", page.evaluate(TABS), ")")
            item(page, "Move to window…").click()
            page.wait_for_selector("[role=menu][aria-label='Move to window']")
            page.locator("[role=menu] [role=menuitem]", has_text=f"Window {number}").click()

        # --- layouts: each window its own, through reloads and closes ---
        if wanted("layouts"):
            w1, w2 = fresh(2)
            opened(w1, A)
            w1.wait_for_timeout(400)
            w2.reload()
            w2.wait_for_function("window.worldbuilder?.windows?.ready")
            check("layouts: a fresh window while another is open: the new-tab page", w2.evaluate(TABS)[0].startswith("newtab:") and len(w2.evaluate(TABS)) == 1, w2.evaluate(TABS))
            opened(w2, B)
            opened(w2, C, True)
            w2.wait_for_timeout(400)
            check("...each window has its number, in its title", "Window 1" in w1.title() and "Window 2" in w2.title(), f"{w1.title()} / {w2.title()}")
            w1.reload()
            w1.wait_for_selector(".pane .section-body")
            check("window 1 reloaded: its own layout, not the other's", w1.evaluate(KEYS) == [A], w1.evaluate(KEYS))
            w2.reload()
            w2.wait_for_selector(".pane .section-body")
            check("window 2 reloaded: its own", w2.evaluate(KEYS) == [B, C], w2.evaluate(KEYS))
            check("...and keeps its number", until(lambda: "Window 2" in w2.title()), w2.title())
            shut(w2)
            w1.wait_for_timeout(300)
            check("the other window closed: the title loses its number", "Window" not in w1.title(), w1.title())
            w1.reload()
            w1.wait_for_selector(".pane .section-body")
            check("...and window 1's layout is still its own after a reload", w1.evaluate(KEYS) == [A])
            shut(w1)
            w3 = window()
            w3.wait_for_selector(".pane .section-body")
            check("with every window closed, a new one brings back the newest closed layout", w3.evaluate(KEYS) == [A], w3.evaluate(KEYS))
            entries = w3.evaluate("w => Object.keys(localStorage).filter((k) => k.startsWith(`worldbuilder:workspace:${w}:`)).length", world)
            check("...the one it took over is saved again under this window (no copy left)", entries == 2, entries)

        # --- menu: the two items, and the picker ---
        if wanted("menu"):
            w1, w2 = fresh(2)
            pane_menu(w1, w1.evaluate(KEYS)[0])
            states = w1.locator("[role=menu] [role=menuitem]").evaluate_all("(els) => els.map((e) => e.textContent + (e.disabled ? ' (off)' : ''))")
            check("menu: a blank new tab can't move", item(w1, "Move to new window").is_disabled() and item(w1, "Move to window…").is_disabled(), f"{w1.evaluate(TABS)} {states}")
            w1.keyboard.press("Escape")
            opened(w1, A)
            opened(w2, B)
            w2.wait_for_timeout(500)
            pane_menu(w1, A)
            labels = w1.locator("[role=menu] .menu-label").all_inner_texts()
            check("the pane's menu: Move to new window, Move to window… after the moves", labels[6:8] == ["Move to new window", "Move to window…"], labels)
            item(w1, "Move to window…").click()
            w1.wait_for_selector("[role=menu][aria-label='Move to window']")
            rows = w1.locator("[role=menu] [role=menuitem]").all_inner_texts()
            check("the picker names the other window by what it shows, and its number", len(rows) == 1 and "Card 0002" in rows[0] and "Window 2" in rows[0], rows)
            w1.keyboard.press("Escape")
            w1.bring_to_front()
            w1.locator(f".tab[data-key='{A}']").click(button="right")
            w1.wait_for_selector("[role=menu]")
            check("a tab's menu has them too", item(w1, "Move to new window").count() == 1 and item(w1, "Move to window…").is_enabled())
            w1.keyboard.press("Escape")
            shut(w2)
            w1.wait_for_timeout(300)
            pane_menu(w1, A)
            check("with no other window, Move to window… is disabled", item(w1, "Move to window…").is_disabled())
            w1.keyboard.press("Escape")

        # --- move: a pane and a tab to the other window ---
        if wanted("move"):
            w1, w2 = fresh(2)
            opened(w1, B)
            opened(w1, A, True)
            opened(w2, C)
            w1.wait_for_timeout(500)
            w1.evaluate(f"(key) => ({PANE})(key).scroll.scrollTop = 2000", A)
            top = w1.evaluate(f"(key) => ({PANE})(key).scroll.scrollTop", A)
            move_to(w1, A, 2)
            check("move: the pane leaves this window", until(lambda: w1.evaluate(KEYS) == [B]) and A not in w1.evaluate(TABS), w1.evaluate(KEYS))
            check("...and shows in the other, beside its active pane", w2.evaluate(KEYS) == [C, A], w2.evaluate(KEYS))
            check("...both say so", said(w1, "Moved Card 0001 to window 2.") and said(w2, "Card 0001 moved here from window 1."))
            check("...its scroll went with it", until(lambda: abs(w2.evaluate(f"(key) => ({PANE})(key).scroll.scrollTop", A) - top) < 2), f"{top} -> {w2.evaluate(f'(key) => ({PANE})(key).scroll.scrollTop', A)}")
            w1.evaluate(f"(() => {{ const w = worldbuilder.workspace; w.tabs.push({{ key: '{CH}', kind: 'chapter', id: '{PLAN}~{CHAPTER}' }}); w.renderTabs(); }})()")
            w1.bring_to_front()
            w1.locator(f".tab[data-key='{CH}']").click(button="right")
            w1.wait_for_selector("[role=menu]")
            item(w1, "Move to window…").click()
            w1.locator("[role=menu] [role=menuitem]", has_text="Window 2").click()
            check("a tab (in no pane) moves too: gone here, shown there", until(lambda: CH not in w1.evaluate(TABS) and CH in w2.evaluate(KEYS)), f"{w1.evaluate(TABS)} {w2.evaluate(KEYS)}")
            moved = w1.evaluate(KEYS)
            last = w1.evaluate(KEYS)[0]
            move_to(w1, last, 2)
            check("the last pane leaving a window: the new-tab page there", until(lambda: w1.evaluate(TABS)[0].startswith("newtab:")) and len(w1.evaluate(KEYS)) == 1, f"{moved} -> {w1.evaluate(TABS)}")

        # --- unsaved: typed just before a move, saved exactly once ---
        if wanted("unsaved"):
            w1, w2 = fresh(2)
            opened(w1, B)
            opened(w2, C)
            w1.wait_for_selector(".pane .section-body")
            saves = []
            for page in (w1, w2):
                page.on("request", lambda r: saves.append((r.method, r.url)) if r.method in ("PATCH", "PUT") and (f"/cards/{B.split(':')[1]}" in r.url or "/text" in r.url) else None)
            w2.wait_for_timeout(400)
            w1.locator(".pane .section-body").first.click()
            w1.keyboard.press("Control+End")
            w1.keyboard.type(" typed then moved")
            move_to(w1, B, 2)
            until(lambda: B in w2.evaluate(KEYS), 6)
            w1.wait_for_timeout(1500)
            card_saves = [s for s in saves if "/cards/" in s[1]]
            check("unsaved: the typed text reached the server", card_text(B) == "short filler typed then moved", card_text(B))
            check("...exactly once", len(card_saves) == 1, card_saves)
            check("...and the other window shows it", until(lambda: w2.evaluate(f"(key) => ({PANE})(key)?.el.querySelector('.section-body')?.textContent", B) == "short filler typed then moved"))
            # A chapter's text, the same way.
            opened(w1, CH)
            w1.wait_for_selector(".pane .ms-text")
            saves.clear()
            w1.locator(".pane .ms-text").click()
            w1.keyboard.press("Control+End")
            w1.keyboard.type(" Then more.")
            move_to(w1, CH, 2)
            until(lambda: CH in w2.evaluate(KEYS), 6)
            w1.wait_for_timeout(1500)
            text = api.get(f"{W}/documents/{PLAN}/chapters/{CHAPTER}/text").json()["text"]
            text_saves = [s for s in saves if "/text" in s[1]]
            check("a chapter typed in just before a move: saved, exactly once", text == "Opening line. Then more." and len(text_saves) == 1, f"{text!r} {text_saves}")

        # --- existing: already open in the other window ---
        if wanted("existing"):
            w1, w2 = fresh(2)
            opened(w1, A)
            opened(w1, B, True)
            opened(w2, A)
            opened(w2, C, True)
            w2.wait_for_timeout(400)
            move_to(w1, A, 2)
            check("existing: already open there: its pane is focused, not opened twice", until(lambda: w2.evaluate("worldbuilder.workspace.activeKey()") == A)
                  and w2.evaluate(KEYS).count(A) == 1 and len(w2.evaluate(KEYS)) == 2, w2.evaluate(KEYS))
            check("...the pane here closes", until(lambda: w1.evaluate(KEYS) == [B]))
            check("...both say so", said(w1, "Card 0001 is already open in window 2.") and said(w2, "Card 0001 is already open."))

        # --- fail: a save that fails, a window that doesn't answer ---
        if wanted("fail"):
            w1, w2 = fresh(2)
            opened(w1, B)
            opened(w1, A, True)
            opened(w2, C)
            w1.wait_for_selector(".pane .section-body")
            w1.route(f"**/cards/{B.split(':')[1]}", lambda route: route.abort() if route.request.method == "PATCH" else route.continue_())
            w1.evaluate(f"(key) => ({PANE})(key).el.querySelector('.section-body').focus()", B)
            w1.keyboard.press("Control+End")
            w1.keyboard.type(" kept")
            move_to(w1, B, 2)
            check("fail: a save that fails: nothing moves", said(w1, "Couldn't move Card 0002: its changes aren't saved yet. Nothing moved.", 8000)
                  and w1.evaluate(KEYS) == [B, A] and B not in w2.evaluate(KEYS), w1.evaluate(SAID))
            check("...the text is still there", w1.evaluate(f"(key) => ({PANE})(key).el.querySelector('.section-body').textContent", B).endswith(" kept"))
            check("...and the reason shows on screen", w1.locator(".toast", has_text="its changes aren't saved yet").count() >= 1)
            w1.unroute(f"**/cards/{B.split(':')[1]}")
            w1.evaluate("worldbuilder.store.flushAll()")
            until(lambda: card_text(B).endswith(" kept"), 8)
            w2.evaluate("worldbuilder.windows.channel.close()")   # still listed, but deaf
            move_to(w1, A, 2)
            check("a window that doesn't answer: nothing moves, and it says why", said(w1, "Couldn't move Card 0001: window 2 didn't answer. Nothing moved.", 8000)
                  and w1.evaluate(KEYS) == [B, A] and A not in w2.evaluate(KEYS), w1.evaluate(SAID))

        # --- new: Move to new window ---
        if wanted("new"):
            (w1,) = fresh(1)
            opened(w1, B)
            opened(w1, A, True)
            w1.wait_for_selector(".pane .section-body")
            pane_menu(w1, A)
            with context.expect_page() as info:
                item(w1, "Move to new window").click()
            w2 = info.value
            w2.on("pageerror", lambda e: errors.append(f"pageerror (new window): {e}"))
            w2.wait_for_selector(".doc-group")
            check("new: a new window opens and shows the pane", until(lambda: w2.evaluate(f"worldbuilder.workspace.panes.map((p) => p.tabKey)") == [A], 10), w2.evaluate(KEYS))
            check("...it leaves this window", until(lambda: w1.evaluate(KEYS) == [B]))
            check("...with no blank tab left over there", w2.evaluate(TABS) == [A], w2.evaluate(TABS))
            check("...its address has no move id left", "move=" not in w2.url, w2.url)
            check("...and it's window 2", until(lambda: "Window 2" in w2.title()), w2.title())
            check("...both say so", said(w1, "Moved Card 0001 to window 2.") and said(w2, "Card 0001 moved here from window 1."))

        # --- map: exactly one editor after a move ---
        if wanted("map"):
            w1, w2 = fresh(2)
            opened(w1, MAP)
            opened(w2, B)
            w1.wait_for_selector(".pane canvas", timeout=15000)
            check("map: window 1 edits it", until(lambda: w1.evaluate(EDITING) == [True], 6), w1.evaluate(EDITING))
            move_to(w1, MAP, 2)
            check("...moved to window 2", until(lambda: MAP in w2.evaluate(KEYS) and MAP not in w1.evaluate(KEYS), 8))
            check("...where it's the one editor", until(lambda: w2.evaluate(EDITING) == [True], 8) and w1.evaluate(EDITING) == [], f"{w1.evaluate(EDITING)} {w2.evaluate(EDITING)}")
            opened(w1, MAP)
            w1.wait_for_timeout(1500)
            check("...opened again in window 1, it only looks on: still one editor", w1.evaluate(EDITING) == [False] and w2.evaluate(EDITING) == [True], f"{w1.evaluate(EDITING)} {w2.evaluate(EDITING)}")

        # --- drop: a pane dragged in from another window ---
        if wanted("drop"):
            w1, w2 = fresh(2)
            opened(w1, B)
            opened(w1, A, True)
            opened(w2, C)
            w2.wait_for_timeout(400)
            payload = w1.evaluate(f"(key) => {{ const p = ({PANE})(key); return JSON.stringify({{ window: worldbuilder.windows.id, pane: p.id, key }}); }}", A)
            DROP = """([payload, zone]) => {
              const pane = worldbuilder.workspace.panes[0].el.getBoundingClientRect();
              const x = zone === 'right' ? pane.right - 10 : pane.left + pane.width / 2, y = pane.top + pane.height / 2;
              const dt = new DataTransfer(); dt.setData('application/x-worldbuilder-pane', payload);
              const o = { bubbles: true, cancelable: true, dataTransfer: dt, clientX: x, clientY: y };
              document.elementFromPoint(x, y).dispatchEvent(new DragEvent('dragenter', o));
              const layer = document.querySelector('.pane-drop-layer');
              if (!layer) return 'no layer';
              layer.dispatchEvent(new DragEvent('dragover', o));
              const region = document.querySelector('.pane-drop-marker.is-shown') ? 'region' : 'none';
              layer.dispatchEvent(new DragEvent('drop', o));
              return region;
            }"""
            got = w2.evaluate(DROP, [payload, "right"])
            check("drop: a pane from another window over this one's right edge: the layer and its region", got == "region", got)
            check("...dropped: it comes here, on that side", until(lambda: w2.evaluate(LAYOUT) == [[C], [A]], 6), w2.evaluate(LAYOUT))
            check("...and leaves the window it came from", until(lambda: w1.evaluate(KEYS) == [B]))
            check("...both say so", said(w1, "Moved Card 0001 to window 2.") and said(w2, "Card 0001 moved here from window 1."))
            check("...nothing of the drag is left", w2.locator(".pane-drop-layer").count() == 0)

        # --- styles: the window picker in all six styles ---
        if wanted("styles"):
            faults = []
            for style in STYLES:
                api.patch(W, json={"style": style})
                w1, w2 = fresh(2)
                opened(w1, A)
                opened(w2, B)
                w2.wait_for_timeout(400)
                pane_menu(w1, A)
                item(w1, "Move to window…").click()
                w1.wait_for_selector("[role=menu][aria-label='Move to window']")
                found = w1.evaluate(UNNAMED, ".menu") + w1.evaluate(CONTRAST, ".menu")
                faults += [f"{style}: {f}" for f in found]
                if SHOTS:
                    w1.screenshot(path=str(SHOTS / f"pa5_picker_{style}.png"))
                w1.keyboard.press("Escape")
            api.patch(W, json={"style": "ember-tide"})
            check("all six styles: the window picker named and legible", not faults, "; ".join(faults[:4]))

        check("no page or console errors", not errors, "; ".join(errors[:4]))
        browser.close()
finally:
    fixture_world.delete(api, world)
print(f"{sum(results)} of {len(results)}")
sys.exit(0 if all(results) else 1)
