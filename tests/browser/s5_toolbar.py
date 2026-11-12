"""Old timelines sit exactly where they did, at narrow, medium and wide panes: the
timeline toolbar never gains a row for the Overlays button (it shows only where
it fits, and the pane's ⋯ menu has "Scenes and overlays…" otherwise).

    s5_toolbar.py <old timelines world id> --reference P [--also P2]

Compares what this build (port 8765) draws with the build on port P (the code
before S4, which had neither button) at three window widths: every item's
position and size (not measured from the line, as s4_oldtimeline does, but in
the window), the line, the stage's top, the toolbar's height, the ticks, the
undated tray, the List rows and the summary. They must be identical. With
--also, the same comparison with another build (the S4 build) is reported, not
judged. The world comes from `s4_oldtimeline.py setup`."""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from s4_oldtimeline import DOCS, SIGNATURE, in_view, strays  # noqa: E402

WIDTHS = {"narrow": 1000, "medium": 1250, "s4-check (where S4 moved the line)": 1400, "wide": 1700}
KEYS = ("items", "ticks", "line", "stageTop", "toolbarHeight", "caps", "undated", "edges", "list", "summary")
world = sys.argv[1]
reference = sys.argv[sys.argv.index("--reference") + 1]
also = sys.argv[sys.argv.index("--also") + 1] if "--also" in sys.argv else None


def capture(port, width):
    out = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.on("dialog", lambda d: d.accept())
        for doc_id in DOCS:
            page.goto(f"http://127.0.0.1:{port}/worlds/{world}")
            page.wait_for_selector(".doc-group")
            page.evaluate("localStorage.clear()")
            page.evaluate(f"worldbuilder.workspace.open('timeline', '{doc_id}')")
            page.wait_for_function("document.querySelector('.pane.is-active .tla-item, .pane.is-active .tl-list > *')", timeout=15000)
            page.wait_for_timeout(1200)
            out[doc_id] = page.evaluate(SIGNATURE)
        browser.close()
    return out


# Entries are compared where they can be seen (s4_oldtimeline.in_view: an entry
# out of view is no longer in the page); anything else this build draws must be
# drawn as the reference draws it.
def differences(a, b):
    found = [(doc, key) for doc in DOCS for key in KEYS if in_view(a[doc])[key] != in_view(b[doc])[key]]
    return found + [(doc, "items") for doc in DOCS if strays(a[doc], b[doc]) and (doc, "items") not in found]


ok = True
for name, width in WIDTHS.items():
    now = capture(8765, width)
    ref = capture(reference, width)
    diff = differences(ref, now)
    rows = {doc: (ref[doc]["toolbarHeight"], now[doc]["toolbarHeight"]) for doc in DOCS}
    print(f"{name} ({width} px window): toolbar heights before/now {rows}")
    if diff:
        ok = False
        for doc, key in diff:
            print(f"  DIFFERENT {doc} {key}: before {str(ref[doc][key])[:200]} / now {str(now[doc][key])[:200]}")
    else:
        print(f"  IDENTICAL to the build on port {reference}: every position, the line, the stage and the toolbar")
    if also:
        other = capture(also, width)
        moved = [(doc, other[doc]["line"], now[doc]["line"]) for doc in DOCS if other[doc]["line"] != now[doc]["line"]]
        print(f"  versus the build on port {also}: " + ("the same" if not differences(other, now) else
              f"differs; lines {moved or 'unchanged'}; toolbar heights {[(d, other[d]['toolbarHeight'], now[d]['toolbarHeight']) for d in DOCS]}"))
print("PASS every width identical" if ok else "FAIL the drawings differ")
sys.exit(0 if ok else 1)
