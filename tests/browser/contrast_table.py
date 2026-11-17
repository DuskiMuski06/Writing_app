"""Contrast of every style's colour roles, for the table in theme.css's header.

Grounds are rendered in Edge, then the worst point taken (after a 4px blur, so
the paper's specks don't count, its mottling does):
  Classic   --bg and --surface (flat).
  Glass     each pane over the whole backdrop, seen through the pane's own blur
            (backdrop-filter: blur(var(--blur)), as the app draws it); its
            brightest point (the text is light, so that is where it reads worst).
            The sidebar also as rendered, sheen included, in a bare workspace at
            three window sizes; the brighter of the two counts. (A sheen belongs
            to the pane's box, so the whole-backdrop ground can't place it.)
  Folio     each surface with its wash and paper; its darkest point.
Role colours are composited over the ground (several are translucent).
Needs the empty scratch server on 8766. Usage: contrast_table.py [--grounds] [style ...]
(--grounds also prints the --tone-grounds line for each style.)
"""
import sys
from io import BytesIO

from PIL import Image, ImageFilter
from playwright.sync_api import sync_playwright

STYLES = ("classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow")
FULL = (1400, 860)
# name: (background layers, size)
GROUNDS = {
    "classic": {"bg": ("var(--bg)", (200, 200)), "surface": ("var(--surface)", (200, 200))},
    "glass": {   # the pane's layers; the backdrop goes behind them, through the blur
        "side": ("linear-gradient(var(--side), var(--side))", FULL),
        "main": ("linear-gradient(var(--main), var(--main))", FULL),
        "surface": ("linear-gradient(var(--surface), var(--surface)), linear-gradient(var(--main), var(--main))", FULL),
        "raised": ("linear-gradient(var(--surface-raised), var(--surface-raised))", FULL),
        "rail": ("linear-gradient(var(--rail), var(--rail))", FULL),
    },
    "weathered-folio": {
        "side": ("linear-gradient(var(--paper-wash-side), var(--paper-wash-side)), var(--paper), var(--side)", (276, 814)),
        "main": ("linear-gradient(var(--paper-wash-main), var(--paper-wash-main)), var(--paper), var(--main)", (1068, 814)),
        "surface": ("var(--surface)", (200, 200)),
        "raised": ("linear-gradient(var(--paper-wash-raised), var(--paper-wash-raised)), var(--paper), var(--surface-raised)", (320, 420)),
        "rail": ("var(--rail)", (200, 200)),   # the leather spine: opaque, no paper
    },
}
# (role, CSS colour, what it's for, target, grounds it's drawn on: P = both panes, M = the
# main pane only, S = surfaces such as chips, nodes and inputs, R = menus and dialogs,
# Q = the sidebar only (its own label and selection colours), L = the rail;
# Classic is measured on bg and surface throughout, as its table always was)
ROLES = [
    ("--text", "var(--text)", "body text", 4.5, "PSR"),
    ("--text-muted", "var(--text-muted)", "secondary text", 4.5, "PSR"),
    ("--text-faint", "var(--text-faint)", "placeholders (in inputs)", 4.5, "SR"),
    ("--accent", "var(--accent)", "as text: errors, danger, era names", 4.5, "MR"),
    ("--accent ", "var(--accent)", "as icons (filter, open menus)", 3, "P"),
    ("--select", "var(--select)", "selection marks, toggles", 3, "MS"),   # the sidebar uses --side-select
    ("--link", "var(--link)", "links and card mentions", 4.5, "PSR"),
    ("--edge", "var(--edge)", "relation lines", 3, "M"),
    ("--edge-dim", "var(--edge-dim)", "lines not in hand", 3, "M"),
    ("--edge-axis", "var(--edge-axis)", "timeline line and ticks", 3, "M"),
    ("--hairline-strong", "var(--hairline-strong)", "input and node borders", 3, "PR"),
    ("--side-label", "var(--side-label)", "the sidebar's section labels", 4.5, "Q"),
    ("--side-select", "var(--side-select)", "the sidebar's selection bar", 3, "Q"),
    ("--rail-ink", "var(--rail-ink)", "rail icons and monograms", 4.5, "L"),
    ("--rail-on", "var(--rail-on)", "the current world's button", 3, "L"),
]
WINDOWS = ((1000, 700), (1400, 860), (1920, 1080))
SKELETON = ('<nav class=rail></nav><div class=topbar><div class=topbar-lead></div><div class=tabstrip></div></div>'
            '<aside class=sidebar></aside><main class=main></main>')
GROUND_CLASS = {"bg": "PMSRQL", "surface": "S", "side": "PQ", "main": "PM", "raised": "R", "rail": "L"}


def lum(c):
    v = [x / 255 for x in c[:3]]
    v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def ratio(a, b):
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def over(top, ground):
    a = top[3]
    return [top[i] * a + ground[i] * (1 - a) for i in range(3)]


def rendered_side(page):
    """The sidebar and its header as the workspace draws them (blur, sheen, place), empty,
    at each window size; 6px in from the edges, past the pane's ring."""
    px = []
    for vw, vh in WINDOWS:
        page.set_viewport_size({"width": vw, "height": vh})
        page.evaluate(f"() => {{ document.body.className = 'workspace'; document.body.style.margin = ''; document.body.innerHTML = {SKELETON!r}; }}")
        page.wait_for_timeout(200)
        shot = Image.open(BytesIO(page.screenshot())).convert("RGB").filter(ImageFilter.BoxBlur(4))
        for sel in (".sidebar", ".topbar-lead"):
            r = page.locator(sel).bounding_box()
            x0, y0, x1, y1 = int(r["x"]) + 6, int(r["y"]) + 6, int(r["x"] + r["width"]) - 6, int(r["y"] + r["height"]) - 6
            # A rounded corner's square shows the backdrop past its curve, which the blur
            # then spreads inward; nothing is drawn there, so it is left out.
            radii = page.locator(sel).evaluate("(el) => { const s = getComputedStyle(el); return [s.borderTopLeftRadius,"
                                               " s.borderTopRightRadius, s.borderBottomRightRadius, s.borderBottomLeftRadius].map(parseFloat); }")
            corners = [(r["x"], r["y"], radii[0]), (r["x"] + r["width"], r["y"], radii[1]),
                       (r["x"] + r["width"], r["y"] + r["height"], radii[2]), (r["x"], r["y"] + r["height"], radii[3])]
            crop = shot.crop((x0, y0, x1, y1))
            for i, colour in enumerate(crop.get_flattened_data()):
                x, y = x0 + i % crop.width, y0 + i // crop.width
                if not any(rad and abs(x - cx) < rad + 4 and abs(y - cy) < rad + 4 for cx, cy, rad in corners):
                    px.append(colour)
    page.set_viewport_size({"width": FULL[0], "height": FULL[1]})
    page.evaluate("() => { document.body.className = ''; document.body.style.margin = '0'; document.body.innerHTML = ''; }")
    return px


def measure(page, style):
    page.evaluate(f"() => {{ document.documentElement.dataset.style = {style!r}; document.body.innerHTML = '';"
                  " document.body.className = ''; document.body.style.margin = '0'; }")
    grounds = {}
    kind = "classic" if style == "classic" else "weathered-folio" if style == "weathered-folio" else "glass"
    for name, (layers, (w, h)) in GROUNDS[kind].items():
        if kind == "glass":
            page.evaluate(f"() => {{ document.body.innerHTML = '<div id=g style=\"position:relative;width:{w}px;height:{h}px;"
                          "background:var(--backdrop)\"><div id=p style=\"position:absolute;inset:0;backdrop-filter:blur(var(--blur))\">"
                          f"</div></div>'; document.getElementById('p').style.background = {layers!r}; }}")
        else:
            page.evaluate(f"() => {{ document.body.innerHTML = '<div id=g style=\"width:{w}px;height:{h}px\"></div>';"
                          f" document.getElementById('g').style.background = {layers!r}; }}")
        page.wait_for_timeout(200)
        img = Image.open(BytesIO(page.locator("#g").screenshot())).convert("RGB").filter(ImageFilter.BoxBlur(4))
        px = list(img.get_flattened_data())
        if kind == "glass" and name == "side":
            px += rendered_side(page)
        grounds[name] = (min if kind == "weathered-folio" else max)(px, key=lambda p: 0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2])
        grounds[name + "-range"] = (min(px, key=lum), max(px, key=lum))
    colours = page.evaluate("""(roles) => {
      const c = document.createElement('canvas').getContext('2d');
      const el = document.createElement('span'); document.body.append(el);
      return Object.fromEntries(roles.map(([name, css]) => { el.style.color = ''; el.style.color = css;
        c.clearRect(0, 0, 1, 1); c.fillStyle = getComputedStyle(el).color; c.fillRect(0, 0, 1, 1);
        const d = c.getImageData(0, 0, 1, 1).data; return [name, [d[0], d[1], d[2], d[3] / 255]]; }));
    }""", [[r[0], r[1]] for r in ROLES] + [["on-accent", "var(--on-accent)"], ["accent", "var(--accent)"],
                                           ["rail-on-ink", "var(--rail-on-ink)"]])
    return grounds, colours


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": FULL[0], "height": FULL[1]})
        page.goto("http://127.0.0.1:8766/")
        only = [a for a in sys.argv[1:] if not a.startswith("--")]
        for style in only or STYLES:
            grounds, colours = measure(page, style)
            names = [n for n in grounds if not n.endswith("-range")]
            hexes = " / ".join(f"{n} #%02X%02X%02X" % tuple(grounds[n]) for n in names)
            print(f"\n{style}: measured against {hexes}")
            fails = []
            for role, _, use, target, where in ROLES:
                on = [n for n in names if set(GROUND_CLASS[n]) & set(where)] if style != "classic" else names
                values = [ratio(over(colours[role], grounds[n]), grounds[n]) for n in on]
                worst = min(values)
                mark = "" if worst >= target else f"  BELOW {target}"
                if mark:
                    fails.append(role)
                print(f"    {role:18} {' / '.join(f'{v:4.1f}' for v in values):24} on {'/'.join(on):22} {use}{mark}")
            on = ratio(over(colours["on-accent"], over(colours["accent"], grounds[names[0]])), over(colours["accent"], grounds[names[0]]))
            print(f"    {'--on-accent':18} {on:4.1f} on --accent")
            rail = grounds.get("rail", grounds[names[0]])
            on = ratio(over(colours["rail-on-ink"], over(colours["--rail-on"], rail)), over(colours["--rail-on"], rail))
            print(f"    {'--rail-on-ink':18} {on:4.1f} on --rail-on")
            if "--grounds" in sys.argv:
                panes = [n for n in ("side", "main", "surface", "bg") if n in grounds][:2]
                line = ", ".join("#%02X%02X%02X" % tuple(v) for n in panes for v in grounds[n + "-range"])
                print(f"    --tone-grounds: {line};")
        browser.close()


main()
