"""The glyph engine and script paths, run in headless Edge (there's no Node.js here).

A small local server hands out app/static, the approved reference page and a
generated placeholder font; the tests import the real modules in the page. Skipped
when Playwright or Edge isn't available.
"""

import functools
import http.server
import threading
from pathlib import Path

import pytest
from conftest import build_font

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"
REFERENCE = ROOT / "docs" / "reference" / "glyph-engine-reference.html"
FONT_ID = "aaaaaaaaaaaa"

HARNESS = """<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="/static/css/theme.css"><link rel="stylesheet" href="/static/css/workspace.css">
<body><div id="out" style="font-size: 20px"></div></body>"""


class Handler(http.server.SimpleHTTPRequestHandler):
    font = b""

    def log_message(self, *args):
        pass

    def send_bytes(self, data: bytes, kind: str):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            return self.send_bytes(HARNESS.encode(), "text/html; charset=utf-8")
        if path == "/reference.html":
            return self.send_bytes(REFERENCE.read_bytes(), "text/html; charset=utf-8")
        if path == f"/worlds/w1/languages/l1/files/{FONT_ID}.ttf":
            return self.send_bytes(self.font, "font/ttf")
        if path.startswith("/static/"):
            file = (STATIC / path[len("/static/"):]).resolve()
            if STATIC in file.parents and file.is_file():
                kind = {".js": "text/javascript", ".css": "text/css"}.get(file.suffix, "application/octet-stream")
                return self.send_bytes(file.read_bytes(), kind)
        self.send_error(404)


@pytest.fixture(scope="module")
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    Handler.font = build_font(chars="abc")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(STATIC)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="msedge")
        except Exception as exc:  # no Edge on this machine
            server.shutdown()
            pytest.skip(f"Edge isn't available: {exc}")
        tab = browser.new_page()
        # The reference page asks Google for display fonts; the glyphs don't need them.
        tab.route("**/fonts.googleapis.com/**", lambda route: route.abort())
        errors = []
        tab.on("pageerror", lambda error: errors.append(str(error)))
        tab.base = base
        tab.errors = errors
        tab.goto(base + "/")
        yield tab
        browser.close()
    server.shutdown()


def run(page, body, arg=None):
    """Evaluate `body` (an async function body) with the script modules imported."""
    return page.evaluate(
        """async ([body, arg]) => {
          const tok = await import("/static/js/scripts/tokenize.js");
          const scripts = await import("/static/js/scripts/index.js");
          return await (new Function("tok", "scripts", "arg", `return (async () => { ${body} })();`))(tok, scripts, arg);
        }""",
        [body, arg],
    )


def test_tokenize_longest_first_case_insensitive(page):
    result = run(page, """
      const rows = [...tok.defaultGlyphMap(), {seq: "th", slot: 26}, {seq: "tha", slot: 27}, {seq: "ú", slot: 28}];
      return [
        tok.tokenize("Thalo", rows),
        tok.tokenize("t h", rows),
        tok.tokenize("  a  b  ", rows),
        tok.tokenize("a'b-c9'", rows),
        tok.tokenize("u\\u0301", rows),
        tok.tokenize("", rows),
      ];
    """)
    thalo, spaced, padded, unmapped, decomposed, empty = result
    assert thalo == {"units": [{"t": "one", "a": 27}, {"t": "one", "a": 11}, {"t": "one", "a": 14}], "unmapped": []}
    assert spaced["units"] == [{"t": "one", "a": 19}, {"t": "gap"}, {"t": "one", "a": 7}]
    assert padded["units"] == [{"t": "one", "a": 0}, {"t": "gap"}, {"t": "one", "a": 1}]  # runs collapse, ends trimmed
    assert unmapped == {"units": [{"t": "one", "a": 0}, {"t": "one", "a": 1}, {"t": "one", "a": 2}], "unmapped": ["'", "-", "9"]}
    assert decomposed["units"] == [{"t": "one", "a": 28}]  # NFC before matching
    assert empty == {"units": [], "unmapped": []}


def test_slots_out_of_range_are_never_drawn(page):
    units = run(page, 'return tok.tokenize("ab", [{seq: "a", slot: 30}, {seq: "b", slot: -1}]).units;')
    assert units == []


def test_fuse_left_to_right_without_reuse(page):
    result = run(page, """
      const u = (text) => tok.tokenize(text, tok.defaultGlyphMap()).units;
      const withTh = [...tok.defaultGlyphMap(), {seq: "th", slot: 26}];
      return [
        tok.fuse(u("aaa"), [[0, 0]]),
        tok.fuse(u("a a"), [[0, 0]]),
        tok.fuse(u("tha"), [[19, 7], [7, 0]]),
        tok.fuse(tok.tokenize("th", withTh).units, [[19, 7]]),
        tok.fuse(u("ab"), []),
      ];
    """)
    triple, spaced, chain, digraph, none = result
    assert triple == [{"t": "lig", "a": 0, "b": 0}, {"t": "one", "a": 0}]
    assert spaced == [{"t": "one", "a": 0}, {"t": "gap"}, {"t": "one", "a": 0}]  # a space breaks a pair
    assert chain == [{"t": "lig", "a": 19, "b": 7}, {"t": "one", "a": 0}]  # h already used by th
    assert digraph == [{"t": "one", "a": 26}]  # pairs act on slots after tokenising
    assert none == [{"t": "one", "a": 0}, {"t": "one", "a": 1}]


def test_map_to_text(page):
    result = run(page, """
      const rows = [...tok.defaultFontMap().filter((r) => !"kx".includes(r.seq)),
                    {seq: "ng", out: "\\ue000"}, {seq: "k", out: "K"}, {seq: "x", out: "ab"}];
      return [tok.mapToText("Kang x!", rows), tok.mapToText("ÉNG", rows), tok.mapToText("", rows)];
    """)
    assert result == ["Ka ab!", "É", ""]  # unmapped kept as typed, case and all


def test_words_are_svg_built_by_dom_and_deterministic(page):
    result = run(page, """
      const lang = {id: "l", data: {script: "", letter_maps: {glyph: tok.defaultGlyphMap()}, fused_pairs: [[19, 7]]}};
      const out = {};
      for (const id of ["vellum", "dune", "maya", "aztec"]) {
        lang.data.script = id;
        const a = scripts.writeWord(lang, "Thalo rand");
        const b = scripts.writeWord(lang, "Thalo rand");
        out[id] = {
          same: a.outerHTML === b.outerHTML,
          tag: a.tagName, role: a.getAttribute("role"), label: a.getAttribute("aria-label"),
          viewBox: a.getAttribute("viewBox"), width: a.getAttribute("width"), height: a.getAttribute("height"),
          colours: [...a.outerHTML.matchAll(/#[0-9a-f]{3,8}\\b|rgb\\(|hsl\\(/gi)].length,
          currentColor: a.outerHTML.includes("currentColor"),
          fused: a.querySelectorAll("[data-fused]").length > 0,
          script: a.dataset.script,
        };
      }
      lang.data.script = "none";
      out.none = scripts.writeWord(lang, "x");
      out.unmapped = scripts.unmappedLetters({data: {script: "vellum", letter_maps: {glyph: tok.defaultGlyphMap()}}}, "ab'9");
      out.unknown = scripts.writeWord({data: {script: "nope"}}, "x");
      return out;
    """)
    for script in ("vellum", "dune", "maya", "aztec"):
        word = result[script]
        assert word["same"], script
        assert (word["tag"], word["role"], word["label"], word["script"]) == ("svg", "img", "Thalo rand", script)
        assert word["viewBox"] and word["width"] is None and word["height"] is None  # sized by CSS
        assert word["colours"] == 0 and word["currentColor"] and word["fused"]
    assert result["none"] is None and result["unknown"] is None
    assert result["unmapped"] == ["'", "9"]


def test_flowing_words_share_one_frame_and_scale_by_css(page):
    result = run(page, """
      const lang = {id: "l", data: {script: "vellum", letter_maps: {glyph: tok.defaultGlyphMap()}, fused_pairs: []}};
      const out = document.getElementById("out");
      const short = scripts.writeWord(lang, "a"), tall = scripts.writeWord(lang, "mmm");
      out.replaceChildren(short, tall);
      const vb = (el) => el.getAttribute("viewBox").split(" ").map(Number);
      const box = tall.getBoundingClientRect();
      const dune = scripts.writeWord({data: {...lang.data, script: "dune"}}, "mmm");
      out.append(dune);
      return {short: vb(short), tall: vb(tall), height: box.height, width: box.width,
              dune: dune.getBoundingClientRect().height};
    """)
    assert result["short"][1] == result["tall"][1] and result["short"][3] == result["tall"][3]  # same vertical frame
    assert result["height"] == pytest.approx(52, abs=0.5)  # Vellum: 2.6em at 20px
    assert result["dune"] == pytest.approx(32, abs=0.5)  # the others: 1.6em
    ratio = result["tall"][2] / result["tall"][3]
    assert result["width"] == pytest.approx(52 * ratio, rel=0.02)  # width follows the viewBox


def test_glyph_tiles(page):
    result = run(page, """
      return ["vellum", "dune", "maya", "aztec"].map((id) => {
        const tiles = Array.from({length: 30}, (_, slot) => scripts.glyphTile(id, slot));
        return {count: new Set(tiles.map((t) => t.innerHTML)).size, hidden: tiles[0].getAttribute("aria-hidden")};
      }).concat([scripts.glyphTile("nope", 0)]);
    """)
    for tiles in result[:4]:
        assert tiles == {"count": 30, "hidden": "true"}  # every slot looks different
    assert result[4] is None


def test_uploaded_font_path(page):
    result = run(page, """
      const lang = {id: "l1", data: {script: "font", font: {id: arg, file: arg + ".ttf"},
                    letter_maps: {font: [...tok.defaultFontMap(), {seq: "ng", out: "\\ue000"}]}}};
      const el = scripts.writeWord(lang, "Bang", {worldId: "w1"});
      const before = {state: el.dataset.state, text: el.textContent, label: el.getAttribute("aria-label"), role: el.getAttribute("role")};
      document.getElementById("out").replaceChildren(el);
      const font = await import("/static/js/scripts/font.js");
      await font.loadFont("w1", "l1", lang.data.font).ready;
      await new Promise((r) => setTimeout(r, 0));
      const after = {state: el.dataset.state, text: el.textContent, family: el.style.fontFamily,
                     loaded: document.fonts.check(`20px "wb-lang-l1-${arg}"`)};
      const missing = {id: "l2", data: {script: "font", font: {id: "bbbbbbbbbbbb", file: "bbbbbbbbbbbb.ttf"}, letter_maps: {font: []}}};
      const broken = scripts.writeWord(missing, "Bang", {worldId: "w1"});
      await font.loadFont("w1", "l2", missing.data.font).ready;
      await new Promise((r) => setTimeout(r, 0));
      const noWorld = scripts.writeWord(lang, "Bang");
      return {before, after, broken: {state: broken.dataset.state, label: broken.getAttribute("aria-label"),
              text: broken.textContent, icon: !!broken.querySelector("svg.icon")}, noWorld: noWorld.dataset.state};
    """, FONT_ID)
    assert result["before"] == {"state": "loading", "text": "Bang", "label": "Bang", "role": "img"}
    assert result["after"]["state"] == "ready" and result["after"]["text"] == "ba"  # case-insensitive map
    assert result["after"]["family"].strip('"') == f"wb-lang-l1-{FONT_ID}" and result["after"]["loaded"]
    assert result["broken"] == {"state": "error", "label": "Bang (its font couldn't be loaded)", "text": "Bang", "icon": True}
    assert result["noWorld"] == "error"


LIGS = [[19, 7], [18, 7], [10, 11], [14, 17], [0, 13], [13, 3], [11, 0]]  # th sh kl or an nd la


def test_fidelity_with_the_reference(page):
    """"thalorand" with the reference's fused pairs: the port's geometry must be the
    reference's, exactly (path data, dots, sign elements, tilt and offset)."""
    page.goto(page.base + "/reference.html")
    try:
        result = page.evaluate("""async (ligs) => {
          const tok = await import("/static/js/scripts/tokenize.js");
          const scripts = await import("/static/js/scripts/index.js");
          const units = tok.fuse(tok.tokenize("thalorand", tok.defaultGlyphMap()).units, ligs);
          const parse = (markup) => new DOMParser().parseFromString(markup, "text/html").body;
          const attrs = (el) => [...el.attributes].map((a) => [a.name, a.value]).filter(([n]) => n !== "class" && n !== "data-fused").sort();
          const flows = {};
          for (const key of ["vellum", "dune"]) {
            const ref = parse(renderFlow("thalorand", key)).querySelector("svg");
            const port = scripts.getScript(key).renderWord(units);
            const shapes = (svg) => ({
              paths: [...svg.querySelectorAll("path")].map((p) => [p.getAttribute("d"), p.getAttribute("stroke-width")]),
              dots: [...svg.querySelectorAll("circle")].map((c) => ["cx", "cy", "r"].map((n) => c.getAttribute(n))),
            });
            flows[key] = {ref: shapes(ref), port: shapes(port)};
          }
          const signs = {};
          for (const key of ["maya", "aztec"]) {
            const ref = [...parse(renderFree("thalorand", key)).querySelectorAll(".blocks > svg")].map((svg) => {
              const [, rot, dy] = svg.getAttribute("style").match(/rotate\\(([-\\d.]+)deg\\) translateY\\(([-\\d.]+)px\\)/);
              const parts = svg.querySelectorAll(":scope > g").length
                ? [...svg.querySelectorAll(":scope > g")].map((g) => [g.getAttribute("transform"), [...g.children].map((e) => [e.tagName, attrs(e)])])
                : [["", [...svg.children].map((e) => [e.tagName, attrs(e)])]];
              return {rot: +rot, dy: +dy, sw: svg.getAttribute("stroke-width"), parts};
            });
            const port = [...scripts.getScript(key).renderWord(units).children].map((g) => {
              const [, rot, dy] = g.getAttribute("transform").match(/rotate\\(([-\\d.]+) 50 50\\) translate\\(0 ([-\\d.]+)\\)/);
              const box = g.firstElementChild;
              const fused = [...box.querySelectorAll(":scope > g[data-fused]")];
              const parts = fused.length
                ? fused.map((part) => [part.getAttribute("transform"), [...part.firstElementChild.children].map((e) => [e.tagName, attrs(e)])])
                : [["", [...box.firstElementChild.children].map((e) => [e.tagName, attrs(e)])]];
              return {rot: +rot, dy: Math.round(+dy * 76) / 100, sw: box.getAttribute("stroke-width"), parts};
            });
            signs[key] = {ref, port};
          }
          return {units, flows, signs};
        }""", LIGS)
    finally:
        page.goto(page.base + "/")
    assert [u["t"] for u in result["units"]] == ["lig", "one", "one", "lig", "lig", "one"]  # th a l or an d
    for key, pair in result["flows"].items():
        assert pair["port"]["paths"] and pair["port"] == pair["ref"], key
    for key, pair in result["signs"].items():
        assert len(pair["port"]) == len(pair["ref"]) == 6, key
        for port, ref in zip(pair["port"], pair["ref"]):
            assert port["parts"] == ref["parts"] and port["sw"] == ref["sw"], key
            assert port["rot"] == ref["rot"] and port["dy"] == pytest.approx(ref["dy"], abs=0.01), key


def test_no_page_errors(page):
    assert page.errors == []
