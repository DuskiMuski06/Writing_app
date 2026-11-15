// Map terrain rendering (map/terrain.js) under Node, run by tests/test_map_render.py.
// Golden images on small fixture grids live in tests/fixtures/map_render/<name>.txt:
// a legend (one "<letter> #rrggbb" line per colour, in order of first appearance, "."
// for a clear pixel), a blank line, then 16 rows of 16 letters.
//   node tests/js/map_render_test.mjs           compare with the goldens
//   node tests/js/map_render_test.mjs --write   regenerate the goldens
// Besides the goldens each case checks the RULES on its own, worked out from the
// fixture, so a wrong golden can't hide a wrong picture. Prints "ok" last when every
// check passes; a line starting "KNOWN:" before it marks a suspected bug that is
// recorded but doesn't fail.
import assert from "node:assert/strict";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import { pixel, cellHash, compileStyle, textureAt, downsample, renderRect } from "../../app/static/js/map/terrain.js";

const WRITE = process.argv.includes("--write");
const GOLDEN_DIR = fileURLToPath(new URL("../fixtures/map_render/", import.meta.url));

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const known = (what, fn) => {
  try { fn(); } catch { console.log(`KNOWN: ${what}`); }
};

// ------------------------------------------------------------------ library

const SHORE = "#d8c690", FOAM = "#e6f2f4", UNKNOWN = "#808080";
const PATTERN = ["#ff0000", "#00ff00", "#0000ff", "#ffff00"];   // a 2 x 2 pattern, row by row
const LIBRARY = [
  { id: "terrain-a", name: "Terrain A", ramp: ["#102030", "#203040", "#304050", "#405060", "#506070"], priority: 30, is_water: false },
  { id: "terrain-b", name: "Terrain B", ramp: ["#a01010", "#c02020", "#e03030"], priority: 50, is_water: false },
  { id: "terrain-c", name: "Terrain C", ramp: ["#103090", "#1040b0", "#1050d0", "#1060f0"], priority: 10, is_water: true },
  { id: "terrain-d", name: "Terrain D", ramp: ["#206020", "#40a040"], priority: 70, is_water: false, outline: "#000000" },
  { id: "terrain-e", name: "Terrain E", ramp: ["#808000"], priority: 40, is_water: false, pattern: { width: 2, height: 2, pixels: PATTERN } },
];
const TABLE = ["terrain-a", "terrain-b", "terrain-c", "terrain-d", "terrain-e"];   // cell values 1 to 5
const OUTLINE_D = "#000000";
const style = (seed = 7) => compileStyle({ table: TABLE, terrains: LIBRARY, seed, shore: SHORE, foam: FOAM, unknown: UNKNOWN });

// The same facts the renderer uses, kept here by hand to judge its output against.
const priorityOf = (v) => LIBRARY[v - 1].priority;
const wetOf = (v) => LIBRARY[v - 1].is_water;
const colours = (v) => new Set((v === 5 ? PATTERN : LIBRARY[v - 1].ramp).map(pixel));

// ------------------------------------------------------------------ helpers

// Rows of digits ("." = unpainted) as cell values, with `margin` cells of `marginValue` all round.
function padGrid(rows, margin = 1, marginValue = 0) {
  const width = rows[0].length, height = rows.length, stride = width + 2 * margin;
  assert.ok(rows.every((row) => row.length === width), "rows of different lengths");
  const grid = new Uint8Array(stride * (height + 2 * margin)).fill(marginValue);
  rows.forEach((row, y) => [...row].forEach((c, x) => {
    grid[(y + margin) * stride + x + margin] = c === "." ? 0 : Number(c);
  }));
  return grid;
}

// Pixels of a 16 x 16 picture from rows of cells (level 0: one cell a pixel; level 1: 32 x 32 cells).
function render(rows, { level = 0, seed = 7, marginValue = 0 } = {}) {
  const step = 1 << level;
  const grid = padGrid(rows, step, marginValue);
  return renderRect(grid, rows[0].length / step, rows.length / step, 0, 0, level, style(seed));
}

const rgb = (value) => {
  const [r, g, b] = new Uint8Array(Uint32Array.of(value).buffer);
  return `#${[r, g, b].map((n) => n.toString(16).padStart(2, "0")).join("")}`;
};

// The golden text for 16 x 16 pixels.
function toText(out) {
  const letters = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
  const legend = new Map();
  const rows = [];
  for (let y = 0; y < 16; y += 1) {
    let row = "";
    for (let x = 0; x < 16; x += 1) {
      const value = out[y * 16 + x];
      if (!value) { row += "."; continue; }
      if (!legend.has(value)) legend.set(value, letters[legend.size]);
      row += legend.get(value);
    }
    rows.push(row);
  }
  return `${[...legend].map(([value, letter]) => `${letter} ${rgb(value)}`).join("\n")}\n\n${rows.join("\n")}\n`;
}

function golden(name, out) {
  const file = `${GOLDEN_DIR}${name}.txt`;
  const text = toText(out);
  if (WRITE) {
    fs.mkdirSync(GOLDEN_DIR, { recursive: true });
    fs.writeFileSync(file, text);
    console.log(`wrote golden ${name}.txt`);
    return;
  }
  assert.ok(fs.existsSync(file), `missing golden ${name}.txt (run with --write)`);
  // Git on Windows may check the file out with CRLF line endings.
  assert.equal(text, fs.readFileSync(file, "utf8").replaceAll("\r\n", "\n"), `golden ${name}.txt differs`);
}

// Judge every pixel of a picture of 16 x 16 pixels by the rules in terrain.js, from the cells
// it was drawn from (`cells`: 16 strings of the pixels' own terrain, "." = unpainted).
function checkRules(cells, out, marginValue = 0) {
  const at = (x, y) => (x < 0 || y < 0 || x >= 16 || y >= 16 ? marginValue : (cells[y][x] === "." ? 0 : Number(cells[y][x])));
  const shore = pixel(SHORE), foam = pixel(FOAM), outline = pixel(OUTLINE_D);
  for (let y = 0; y < 16; y += 1) {
    for (let x = 0; x < 16; x += 1) {
      const v = at(x, y), got = out[y * 16 + x], where = `${x},${y}`;
      if (!v) { assert.equal(got, 0, `${where} is unpainted but drawn`); continue; }
      const wet = wetOf(v);
      if (near4(x, y).some(([nx, ny]) => at(nx, ny) && wetOf(at(nx, ny)) !== wet)) {
        assert.equal(got, wet ? foam : shore, `${where} should be ${wet ? "foam" : "shore"}`);
        continue;
      }
      assert.ok(got !== shore && got !== foam && got !== 0, `${where} wrongly shore, foam or clear`);
      const higher = near8(x, y).map(([nx, ny]) => at(nx, ny)).filter((o) => o && o !== v && priorityOf(o) > priorityOf(v));
      if (!higher.length) { assert.ok(colours(v).has(got), `${where} should be its own terrain's colour`); continue; }
      const top = higher.reduce((best, o) => (priorityOf(o) > priorityOf(best) || (priorityOf(o) === priorityOf(best) && o < best) ? o : best));
      if (top === 4) assert.equal(got, outline, `${where} should be the outline`);
      else assert.ok(colours(v).has(got) || colours(top).has(got), `${where} should be its own or the neighbour's colour`);
    }
  }
}
const near4 = (x, y) => [[x, y - 1], [x, y + 1], [x - 1, y], [x + 1, y]];
const near8 = (x, y) => [...near4(x, y), [x - 1, y - 1], [x + 1, y - 1], [x - 1, y + 1], [x + 1, y + 1]];

const flat = (v) => Array.from({ length: 16 }, () => String(v).repeat(16));
const cellAt = (rows, x, y) => rows[y][x];
const pixelAt = (out, x, y) => out[y * 16 + x];

// ------------------------------------------------------------- fixtures

const FIXTURE_D = [
  ...Array.from({ length: 8 }, () => "1111111122222222"),
  ...Array.from({ length: 8 }, () => "1111111112222222"),
];
const FIXTURE_E = [
  ...flat(1).slice(0, 5),
  ...Array.from({ length: 4 }, () => "1111114444111111"),
  ...flat(1).slice(0, 4),
  "1141111111111111",
  ...flat(1).slice(0, 2),
];
const FIXTURE_F = [
  ...flat(1).slice(0, 2),
  "1111111111111311",
  ...flat(1).slice(0, 2),
  "1111113333311111",   // the lake's corner (5, 5) is land: water at (6, 6) touches land only diagonally
  ...Array.from({ length: 5 }, () => "1111133333311111"),
  ...flat(1).slice(0, 5),
];
const FIXTURE_G = [
  "................",
  ".11111111111111.",
  ".1111..1111222..",
  ".1111.1111122222",
  ".1111.1111.22222",
  "11111111112222..",
  "...111111122222.",
  "..1111111.222222",
  "1.1.1.1.1.2.2.2.",
  "................",
  "................",
  "111............2",
  ".1.1.1.1.1.1.1.1",
  "1111111111111111",
  "................",
  "2222222222222222",
];

// Level 1: a 16 x 16 layout of pixels, each drawn by a 2 x 2 block of cells; most blocks have one
// odd cell (the majority still wins) and three have two of each (a tie).
const COARSE_H = [
  "1111111111111111",
  "1111111111111111",
  "1111111113333111",
  "1112111113333111",
  "1111111113333111",
  "1111111113333111",
  "1111111111111111",
  "1111111111111111",
  "1111111111111222",
  "1111111111111222",
  "1111111111111222",
  "1111111111111222",
  "....111111111222",
  "....111111111222",
  "....111111111222",
  "....111111111222",
];
// Row 3's cells 3, 4, 5 are ties: [1 2 / 2 1] -> 2 (2 reached two first), [1 1 / 2 2] -> 1, [1 2 / 1 2] -> 1.
const TIES = { 3: ["12", "21"], 4: ["11", "22"], 5: ["12", "12"] };
function fineH() {
  const rows = Array.from({ length: 32 }, () => new Array(32).fill("."));
  COARSE_H.forEach((row, cy) => [...row].forEach((c, cx) => {
    const block = [[c, c], [c, c]];
    if (c !== ".") {
      const odd = c === "1" ? "2" : "1";
      if ((cx + cy) % 3 === 0) block[((cx + cy) % 4) >> 1][(cx + cy) % 2] = odd;
    }
    if (cy === 3 && TIES[cx]) TIES[cx].forEach((pair, j) => [...pair].forEach((v, i) => { block[j][i] = v; }));
    block.forEach((line, j) => line.forEach((v, i) => { rows[cy * 2 + j][cx * 2 + i] = v; }));
  }));
  return rows.map((r) => r.join(""));
}

// ------------------------------------------------------- unit tests

test("pixel: the bytes in memory are R, G, B, A", () => {
  const bytes = new Uint8Array(Uint32Array.of(pixel("#102030")).buffer);
  assert.deepEqual([...bytes], [0x10, 0x20, 0x30, 0xff]);
  assert.deepEqual([...new Uint8Array(Uint32Array.of(pixel("#ff0080")).buffer)], [255, 0, 128, 255]);
  assert.deepEqual([...new Uint8Array(Uint32Array.of(pixel("#000000")).buffer)], [0, 0, 0, 255]);
  assert.notEqual(pixel("#000000"), 0);   // opaque black is not "clear"
  assert.equal(rgb(pixel("#abcdef")), "#abcdef");
});

test("cellHash: deterministic, unsigned 32 bit, depends on place and seed", () => {
  assert.equal(cellHash(3, 4, 7), cellHash(3, 4, 7));
  assert.notEqual(cellHash(3, 4, 7), cellHash(4, 3, 7));
  assert.notEqual(cellHash(3, 4, 7), cellHash(3, 4, 8));
  assert.notEqual(cellHash(3, 4, 7), cellHash(3, 5, 7));
  let swapped = 0, seeded = 0;
  for (let x = 0; x < 40; x += 1) {
    for (let y = 0; y < 40; y += 1) {
      const h = cellHash(x, y, 7);
      assert.ok(Number.isInteger(h) && h >= 0 && h <= 0xffffffff);
      if (x !== y && h !== cellHash(y, x, 7)) swapped += 1;
      if (h !== cellHash(x, y, 8)) seeded += 1;
    }
  }
  assert.ok(swapped >= 1550, `${swapped} of 1560 swapped pairs differ`);
  assert.ok(seeded >= 1590, `${seeded} of 1600 cells differ with another seed`);
  assert.ok(cellHash(-5, -9, 1) >= 0);   // negative places too
});

test("textureAt: weighted toward the middle of the ramp", () => {
  const s = style(7);
  const middle = pixel(LIBRARY[0].ramp[2]);
  const tally = new Map();
  for (let y = 0; y < 64; y += 1) {
    for (let x = 0; x < 64; x += 1) {
      const c = textureAt(s, 1, x, y);
      assert.ok(colours(1).has(c));
      tally.set(c, (tally.get(c) || 0) + 1);
    }
  }
  // The middle colour has 8 sixteenths of the picks: half.
  const share = tally.get(middle) / 4096;
  assert.ok(share > 0.4 && share < 0.6, `middle colour picked ${Math.round(share * 100)}%`);
  for (const c of colours(1)) assert.ok((tally.get(c) || 0) <= tally.get(middle));
  assert.equal(textureAt(s, 1, 9, 9), textureAt(s, 1, 9, 9));
  // A ramp of 3 weights 2, 12, 2 sixteenths: the middle colour about 75%.
  let mid3 = 0;
  for (let i = 0; i < 4096; i += 1) if (textureAt(s, 2, i, 3) === pixel(LIBRARY[1].ramp[1])) mid3 += 1;
  assert.ok(mid3 / 4096 > 0.65 && mid3 / 4096 < 0.85, `3-colour middle ${mid3}`);
});

test("textureAt: a pattern repeats", () => {
  const s = style(7);
  for (let y = 0; y < 6; y += 1) for (let x = 0; x < 6; x += 1) assert.equal(textureAt(s, 5, x, y), pixel(PATTERN[(y % 2) * 2 + (x % 2)]));
});

test("compileStyle: a terrain missing from the library is drawn flat in the unknown colour", () => {
  const s = compileStyle({ table: ["terrain-a", "terrain-gone"], terrains: LIBRARY, seed: 7, shore: SHORE, foam: FOAM, unknown: UNKNOWN });
  for (const v of [2, 9, 200]) {   // 2: id not in the library; 9, 200: nothing in the table at all
    for (let i = 0; i < 50; i += 1) assert.equal(textureAt(s, v, i, i * 3), pixel(UNKNOWN));
    assert.equal(s.flat[v], pixel(UNKNOWN));
    assert.equal(s.priority[v], 0);
    assert.equal(s.water[v], 0);
    assert.equal(s.outline[v], 0);
    assert.equal(s.patternWidth[v], 0);
  }
  // Drawn: every pixel the unknown colour.
  const rows = Array.from({ length: 16 }, () => "2222222222222222");
  const out = renderRect(padGrid(rows), 16, 16, 0, 0, 0, s);
  assert.ok(out.every((p) => p === pixel(UNKNOWN)));
  assert.equal(s.flat[1], pixel(LIBRARY[0].ramp[2]));   // the known terrain's flat colour is its ramp's middle
});

test("downsample: majority, and the first to reach a tie's count wins", () => {
  // Rows of 4 cells, 2 x 1 blocks of 2 x 2 cells.
  const cells = Uint8Array.from([
    1, 2, 1, 1,
    2, 1, 2, 2,
  ]);
  assert.deepEqual([...downsample(cells, 4, 2, 1, 2)], [2, 1]);   // [1 2 / 2 1] -> 2; [1 1 / 2 2] -> 1
  assert.deepEqual([...downsample(Uint8Array.from([1, 2, 1, 2]), 2, 1, 1, 2)], [1]);   // [1 2 / 1 2] -> 1
  assert.deepEqual([...downsample(Uint8Array.from([3, 3, 3, 4]), 2, 1, 1, 2)], [3]);
  assert.deepEqual([...downsample(Uint8Array.from([0, 0, 0, 4]), 2, 1, 1, 2)], [0]);
  // A stride wider than the area read.
  assert.deepEqual([...downsample(Uint8Array.from([5, 5, 9, 9, 5, 5, 9, 9]), 4, 1, 1, 2)], [5]);
});

// ------------------------------------------------------- golden cases

test("(a) texture only", () => {
  const rows = flat(1);
  const out = render(rows);
  const ramp = colours(1), middle = pixel(LIBRARY[0].ramp[2]);
  const tally = new Map();
  for (const p of out) {
    assert.ok(ramp.has(p), "a colour outside the ramp");
    tally.set(p, (tally.get(p) || 0) + 1);
  }
  for (const [p, n] of tally) if (p !== middle) assert.ok(tally.get(middle) > n, "the middle colour should be the most common");
  assert.ok(tally.size >= 3);
  assert.deepEqual(render(rows), out);   // the same input renders the same
  checkRules(rows, out);
  golden("texture", out);
});

test("(b) another seed", () => {
  const rows = flat(1);
  const a = render(rows, { seed: 7 }), b = render(rows, { seed: 9 });
  assert.notDeepEqual(b, a);
  assert.ok(b.every((p) => colours(1).has(p)));
  checkRules(rows, b);
  golden("texture_seed9", b);
});

test("(c) a pattern", () => {
  const rows = flat(5);
  const out = render(rows);
  for (let y = 0; y < 16; y += 1) for (let x = 0; x < 16; x += 1) assert.equal(pixelAt(out, x, y), pixel(PATTERN[(y % 2) * 2 + (x % 2)]), `${x},${y}`);
  checkRules(rows, out);
  golden("pattern", out);
});

test("(d) two land terrains side by side: a dithered edge", () => {
  const out = render(FIXTURE_D);
  checkRules(FIXTURE_D, out);
  let touching = 0, bFromB = 0;
  for (let y = 0; y < 16; y += 1) {
    for (let x = 0; x < 16; x += 1) {
      const v = Number(cellAt(FIXTURE_D, x, y)), p = pixelAt(out, x, y);
      if (v === 2) { assert.ok(colours(2).has(p), `B cell ${x},${y} changed by lower-priority A`); continue; }
      const touchesB = near8(x, y).some(([nx, ny]) => nx >= 0 && ny >= 0 && nx < 16 && ny < 16 && cellAt(FIXTURE_D, nx, ny) === "2");
      if (!touchesB) { assert.ok(colours(1).has(p), `A cell ${x},${y} away from B changed`); continue; }
      touching += 1;
      assert.ok(colours(1).has(p) || colours(2).has(p));
      if (colours(2).has(p)) bFromB += 1;
    }
  }
  assert.ok(touching >= 14 && bFromB >= 1, `${touching} cells touch B, ${bFromB} took its colours`);
  // A cell with three B cells beside it (one side straight) shows B's colour in 3 pixels of 4:
  // the one that stays A's is where the row is odd and the column even.
  for (let y = 1; y <= 6; y += 1) assert.ok(colours(2).has(pixelAt(out, 7, y)), `7,${y}`);   // column 7: odd, always B
  for (let y = 9; y <= 14; y += 1) assert.equal(colours(2).has(pixelAt(out, 8, y)), y % 2 === 0, `8,${y}`);   // column 8: B on even rows only
  golden("edge_dither", out);
});

test("(d2) the margin counts: a neighbour outside the 16 x 16 draws into its edge", () => {
  const rows = flat(1);
  const plain = render(rows, { marginValue: 0 });
  const bordered = render(rows, { marginValue: 2 });
  assert.notDeepEqual(plain, bordered);
  checkRules(rows, plain, 0);
  checkRules(rows, bordered, 2);
  for (let x = 0; x < 16; x += 1) assert.ok(colours(1).has(pixelAt(plain, x, 7)));
  // The top row has 3 B neighbours above it (2 in the corners) and sits on an even row: B's colour.
  for (let x = 1; x < 15; x += 1) assert.ok(colours(2).has(pixelAt(bordered, x, 0)), `${x},0`);
  // The middle is out of reach of the margin and the same either way.
  for (let y = 1; y < 15; y += 1) for (let x = 1; x < 15; x += 1) assert.equal(pixelAt(bordered, x, y), pixelAt(plain, x, y));
});

test("(e) an outline: a block of D inside A", () => {
  const out = render(FIXTURE_E);
  checkRules(FIXTURE_E, out);
  let outlined = 0;
  for (let y = 0; y < 16; y += 1) {
    for (let x = 0; x < 16; x += 1) {
      const v = Number(cellAt(FIXTURE_E, x, y)), p = pixelAt(out, x, y);
      const touchesD = near8(x, y).some(([nx, ny]) => nx >= 0 && ny >= 0 && nx < 16 && ny < 16 && cellAt(FIXTURE_E, nx, ny) === "4");
      if (v === 1 && touchesD) { assert.equal(p, pixel(OUTLINE_D), `${x},${y}`); outlined += 1; }
      else if (v === 4) assert.ok(colours(4).has(p), `D cell ${x},${y} should keep its own colours`);
      else assert.ok(colours(1).has(p), `${x},${y}`);
    }
  }
  // The 4 x 4 block has a ring of 6 x 6 - 4 x 4 = 20 around it; the single cell, one of 3 x 3 - 1 = 8.
  assert.equal(outlined, 28);
  golden("outline", out);
});

test("(f) a shoreline: water C as a lake inside land A", () => {
  const out = render(FIXTURE_F);
  checkRules(FIXTURE_F, out);
  const wetAt = (x, y) => x >= 0 && y >= 0 && x < 16 && y < 16 && cellAt(FIXTURE_F, x, y) === "3";
  const landAt = (x, y) => x >= 0 && y >= 0 && x < 16 && y < 16 && cellAt(FIXTURE_F, x, y) === "1";
  let shores = 0, foams = 0;
  for (let y = 0; y < 16; y += 1) {
    for (let x = 0; x < 16; x += 1) {
      const p = pixelAt(out, x, y);
      if (wetAt(x, y)) {
        const wantFoam = near4(x, y).some(([nx, ny]) => landAt(nx, ny));
        assert.equal(p === pixel(FOAM), wantFoam, `water ${x},${y}`);
        if (wantFoam) foams += 1;
        assert.notEqual(p, pixel(SHORE));
      } else {
        const wantShore = near4(x, y).some(([nx, ny]) => wetAt(nx, ny));
        assert.equal(p === pixel(SHORE), wantShore, `land ${x},${y}`);
        if (wantShore) shores += 1;
        assert.notEqual(p, pixel(FOAM));
      }
    }
  }
  // Lake edge: 5 + 6 on the top and bottom rows, 2 on each of the 4 rows between = 19; the pond's one cell makes 20.
  assert.equal(foams, 20, "water cells with land beside them");
  // Land beside the lake: 5 above, 5 left, 6 right, 6 below, the corner cell (5, 5) = 23; the pond's four sides make 27.
  assert.equal(shores, 27, "land cells with water beside them");
  // Land touching water only diagonally is not shore: (4, 5) and (5, 4) both touch the water at (5, 6) / (6, 5) corners only.
  for (const [x, y] of [[4, 5], [5, 4]]) assert.ok(colours(1).has(pixelAt(out, x, y)), `${x},${y}`);
  // The water cell (6, 6) touches the land corner (5, 5) only diagonally: not foam.
  assert.notEqual(pixelAt(out, 6, 6), pixel(FOAM));
  assert.ok(colours(3).has(pixelAt(out, 6, 6)) || colours(1).has(pixelAt(out, 6, 6)));
  golden("shoreline", out);
});

test("(g) unpainted cells stay clear and take no part in edges", () => {
  const out = render(FIXTURE_G);
  checkRules(FIXTURE_G, out);
  for (let y = 0; y < 16; y += 1) for (let x = 0; x < 16; x += 1) assert.equal(pixelAt(out, x, y) === 0, cellAt(FIXTURE_G, x, y) === ".", `${x},${y}`);
  // A cell beside only A and unpainted cells is plain A (the isolated cells of row 8; row 13's A, row 12's).
  for (const [x, y] of [[0, 8], [2, 8], [4, 8], [8, 8]]) assert.ok(colours(1).has(pixelAt(out, x, y)), `${x},${y}`);
  assert.ok([...out.slice(15 * 16, 16 * 16)].every((p) => colours(2).has(p)));   // row 15 of B, nothing above but row 14 clear
  assert.ok([...out.slice(13 * 16, 14 * 16)].every((p) => colours(1).has(p)));
  golden("unpainted", out);
});

test("(h) level 1: a majority downsample, then the same rules", () => {
  const fine = fineH();
  assert.equal(fine.length, 32);
  const out = render(fine, { level: 1 });
  checkRules(COARSE_H, out);
  // The blocks that were unpainted all over are clear; none else.
  for (let y = 0; y < 16; y += 1) for (let x = 0; x < 16; x += 1) assert.equal(pixelAt(out, x, y) === 0, COARSE_H[y][x] === ".", `${x},${y}`);
  assert.ok(colours(2).has(pixelAt(out, 3, 3)), "the tie [1 2 / 2 1] goes to 2");
  // The whole downsampled grid is the layout the blocks were made from, ties included (3,3 -> 2; 4,3 and 5,3 -> 1).
  const coarse = downsample(padGrid(fine, 2), 36, 18, 18, 2);
  for (let y = 0; y < 16; y += 1) for (let x = 0; x < 16; x += 1) assert.equal(coarse[(y + 1) * 18 + x + 1], COARSE_H[y][x] === "." ? 0 : Number(COARSE_H[y][x]), `coarse ${x},${y}`);
  assert.deepEqual(render(fine, { level: 1 }), out);
  golden("level1", out);
});

test("renderRect at a pixel offset gives the same picture as the same area of a bigger one", () => {
  // A 16 x 16 piece of a 32-cell-wide area at (8, 8) reads cells and hashes from the same places.
  const big = Array.from({ length: 34 }, (_, y) => Array.from({ length: 34 }, (_, x) => (x < 17 ? 1 : 2)));
  const flatBig = Uint8Array.from(big.flat());
  const whole = renderRect(flatBig, 32, 32, 0, 0, 0, style());
  const piece = new Uint8Array(18 * 18);
  for (let y = 0; y < 18; y += 1) for (let x = 0; x < 18; x += 1) piece[y * 18 + x] = flatBig[(y + 8) * 34 + x + 8];
  const part = renderRect(piece, 16, 16, 8, 8, 0, style());
  for (let y = 0; y < 16; y += 1) for (let x = 0; x < 16; x += 1) assert.equal(part[y * 16 + x], whole[(y + 8) * 32 + x + 8], `${x},${y}`);
});

// ------------------------------------------------------------------ run

const started = Date.now();
for (const [name, fn] of tests) {
  try {
    await fn();
    count += 1;
  } catch (error) {
    console.error(`FAILED: ${name}`);
    throw error;
  }
}
console.error(`${count} tests in ${Date.now() - started} ms`);
if (WRITE) console.log("goldens regenerated; run again without --write to check them");
console.log("ok");
