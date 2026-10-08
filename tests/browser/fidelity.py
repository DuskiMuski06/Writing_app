"""Screenshot fidelity check: "thalorand" (pairs th sh kl or an nd la) on the
reference page vs the port, at the same scale in Edge, compared as ink masks.

The reference page is shown as it is (its amber for fused pairs included); the port
is drawn in the reference's ink colour on its background. Both screenshots are
reduced to "ink or not" and cropped to their ink, then compared pixel by pixel.
"""
import functools
import http.server
import io
import sys
import threading
from pathlib import Path

from PIL import Image, ImageChops

repo = Path(sys.argv[1]); out = Path(sys.argv[2]); out.mkdir(exist_ok=True)
sys.path[:0] = [str(repo), str(repo / "tests")]
import test_glyph_logic as harness  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

harness.Handler.font = b""
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(harness.Handler, directory=str(harness.STATIC)))
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_address[1]}"


def mask(png: bytes, threshold=80):
    image = Image.open(io.BytesIO(png)).convert("L")
    ink = image.point(lambda v: 255 if v > threshold else 0)
    box = ink.getbbox()
    return ink.crop(box) if box else ink


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    ref = browser.new_page(viewport={"width": 1400, "height": 2200}, device_scale_factor=2)
    ref.route("**/fonts.googleapis.com/**", lambda route: route.abort())
    ref.goto(base + "/reference.html")
    port = browser.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=2)
    port.goto(base + "/")
    port.add_style_tag(content="body{background:#262224;color:#ece6e8;margin:0;padding:40px} #out{font-size:16px}")
    report = []
    for index, key in enumerate(["vellum", "dune", "maya", "aztec"]):
        card = ref.locator(".card").nth(index)
        if key in ("vellum", "dune"):
            target = card.locator(".stage svg")
            vb_width = float(target.get_attribute("viewBox").split()[2])
            scale = target.bounding_box()["width"] / vb_width  # px per unit as displayed
        else:
            target = card.locator(".stage .blocks")
            scale = 76 / 100
            row_height = target.bounding_box()["height"]
            assert row_height < 90, f"{key}: the reference wrapped ({row_height}px tall)"
        ref_png = target.screenshot()
        height = port.evaluate("""async ([key, ligs, scale]) => {
          const tok = await import("/static/js/scripts/tokenize.js");
          const scripts = await import("/static/js/scripts/index.js");
          const lang = {id: "x", data: {script: key, letter_maps: {glyph: tok.defaultGlyphMap()}, fused_pairs: ligs}};
          const word = scripts.writeWord(lang, "thalorand");
          const h = +word.getAttribute("viewBox").split(" ")[3] * scale;
          word.style.height = h + "px";
          document.getElementById("out").replaceChildren(word);
          return h;
        }""", [key, harness.LIGS, scale])
        port_png = port.locator("#out > svg").screenshot()
        a, b = mask(ref_png), mask(port_png)
        (out / f"{key}-reference.png").write_bytes(ref_png)
        (out / f"{key}-port.png").write_bytes(port_png)
        size_note = f"ink box reference {a.size}, port {b.size}"
        w, h = max(a.width, b.width), max(a.height, b.height)
        pa, pb = Image.new("L", (w, h)), Image.new("L", (w, h))
        pa.paste(a); pb.paste(b)
        diff = ImageChops.difference(pa, pb)
        union = ImageChops.lighter(pa, pb)
        differing = sum(1 for v in diff.get_flattened_data() if v)
        inked = sum(1 for v in union.get_flattened_data() if v)
        diff.save(out / f"{key}-diff.png")
        report.append(f"{key:7s} scale {scale:.3f} px/unit  {size_note}  differing ink pixels {differing} of {inked} ({100 * differing / inked:.2f}%)")
    browser.close()
server.shutdown()
print("\n".join(report))
