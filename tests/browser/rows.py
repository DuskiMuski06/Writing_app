"""How words look at list-row size with the app's CSS: each script, a short and a
long placeholder word side by side, glyph tiles, and the font path."""
import functools, http.server, sys, threading
from pathlib import Path
repo = Path(sys.argv[1]); out = Path(sys.argv[2])
sys.path[:0] = [str(repo), str(repo / "tests")]
import test_glyph_logic as harness  # noqa: E402
from conftest import build_font  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

harness.Handler.font = build_font(chars="abcdefghijklmnopqrstuvwxyz")
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(harness.Handler, directory=str(harness.STATIC)))
threading.Thread(target=server.serve_forever, daemon=True).start()
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge"); page = b.new_page(viewport={"width": 760, "height": 700}, device_scale_factor=2)
    page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
    page.add_style_tag(content="body{background:var(--bg);color:var(--text);font-family:var(--font-serif);margin:0;padding:16px}"
                       ".row{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:6px 10px;border-bottom:1px solid var(--hairline)}"
                       ".tiles{display:grid;grid-template-columns:repeat(15,36px);gap:4px;margin:8px 0 14px}.tiles span{height:36px;display:block}")
    page.evaluate("""async (fontId) => {
      const tok = await import("/static/js/scripts/tokenize.js");
      const s = await import("/static/js/scripts/index.js");
      const out = document.getElementById("out");
      out.style.fontSize = "16px";
      for (const id of ["vellum", "dune", "maya", "aztec", "font"]) {
        const lang = {id: "l1", data: {script: id, letter_maps: {glyph: tok.defaultGlyphMap(), font: tok.defaultFontMap()},
                      fused_pairs: [[19, 7]], font: {id: fontId, file: fontId + ".ttf"}}};
        for (const w of ["zub", "thalorand quix"]) {
          out.append(Object.assign(document.createElement("div"), {className: "row"}));
          out.lastChild.append(w, s.writeWord(lang, w, {worldId: "w1"}));
        }
        if (id !== "font") {
          const tiles = Object.assign(document.createElement("div"), {className: "tiles"});
          for (let slot = 0; slot < 30; slot += 1) {
            const cell = document.createElement("span"); cell.append(s.glyphTile(id, slot)); tiles.append(cell);
          }
          out.append(tiles);
        }
      }
      await document.fonts.ready;
    }""", harness.FONT_ID)
    page.wait_for_timeout(300)
    page.screenshot(path=str(out), full_page=True)
    b.close()
server.shutdown()
