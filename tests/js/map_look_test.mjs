// The day and night look of painted terrain (map/terrain.js with app/map_data/looks.json),
// under Node, run by tests/test_map_render.py. Prints "ok" last when every check passes.
// The plain rules without a look are tests/js/map_render_test.mjs's.
import assert from "node:assert/strict";
import fs from "node:fs";
import { compileStyle, renderRect, pixel, nightColour, nightPixels, motifLayer, FIELDS, NOISE } from "../../app/static/js/map/terrain.js";

const read = (path) => JSON.parse(fs.readFileSync(new URL(path, import.meta.url), "utf8"));
const LIB = read("../../app/map_data/terrains.json");
const LOOK = read("../../app/map_data/looks.json");
const OWN = { id: "own-moss", name: "Moss", ramp: ["#204020", "#306030", "#408040"], priority: 33 };
const PATTERNED = { id: "own-tiles", name: "Tiles", ramp: ["#101010", "#808080", "#f0f0f0"], priority: 34,
  pattern: { width: 2, height: 1, pixels: ["#ff0000", "#0000ff"] } };
const TERRAINS = [...LIB.terrains, OWN, PATTERNED];
const TABLE = TERRAINS.map((t) => t.id);
const V = Object.fromEntries(TABLE.map((id, i) => [id, i + 1]));   // terrain id -> cell value

const styleOf = (extra = {}) => compileStyle({
  table: TABLE, terrains: TERRAINS, seed: 4242, shore: LIB.shore, foam: LIB.foam, sea: LIB.sea, river: LIB.river,
  look: LOOK, ...extra,
});

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

// A W x H map of cells from a function of the place, with the style's margin all round
// (cells past the edge repeat the edge's, as the model's window does for elevation).
function mapOf(width, height, at) {
  const cells = new Uint8Array(width * height);
  for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) cells[y * width + x] = at(x, y);
  return { width, height, cells };
}
function windowOf(map, x0, y0, w, h, m, step = 1) {
  const W = (w + 2 * m) * step, H = (h + 2 * m) * step, out = new Uint8Array(W * H);
  for (let y = 0; y < H; y += 1) {
    for (let x = 0; x < W; x += 1) {
      const cx = (x0 - m) * step + x, cy = (y0 - m) * step + y;
      out[y * W + x] = cx < 0 || cy < 0 || cx >= map.width || cy >= map.height ? 0 : map.cells[cy * map.width + cx];
    }
  }
  return out;
}
const draw = (map, style, x0 = 0, y0 = 0, w = map.width, h = map.height, level = 0) =>
  renderRect(windowOf(map, x0, y0, w, h, style.margin, 1 << level), w, h, x0, y0, level, style);

// Blobs of every terrain: bands with wavy edges, and a lake.
const MIXED = mapOf(160, 96, (x, y) => {
  if ((x - 120) ** 2 + (y - 70) ** 2 < 200) return V.lake;
  const band = Math.floor((x + 6 * Math.sin(y / 5)) / 20) + 8 * Math.floor(y / 48);
  return 1 + (band % 16);
});

test("without a look nothing of the look is compiled", () => {
  const s = compileStyle({ table: TABLE, terrains: TERRAINS, seed: 4242 });
  assert.equal(s.margin, 1);
  assert.equal(s.rims, false);
  assert.equal(s.coastRing, 0);
  assert.equal(s.motifs.length, 0);
  assert.ok(s.mode.every((m) => m === 0));
});

test("with a look: noise fills, fields for farmland, motifs, and a margin as big as the largest motif", () => {
  const s = styleOf();
  const biggest = Math.max(...Object.values(LOOK.sprites).flatMap((rows) => [rows.length, rows[0].length]));
  assert.equal(s.margin, biggest);
  assert.equal(s.mode[V.farmland], FIELDS);
  for (const id of ["grassland", "forest", "desert", "snow", "own-moss"]) assert.equal(s.mode[V[id]], NOISE, id);
  const withMotifs = new Set(s.motifs.map((m) => m.value));
  for (const id of ["forest", "mountains", "desert", "jungle"]) assert.ok(withMotifs.has(V[id]), id);
  assert.ok(!withMotifs.has(V["own-moss"]), "a world's own terrain has no motifs");
  assert.ok(!withMotifs.has(V["own-tiles"]), "nor does a patterned one");
  assert.equal(s.time, "day");
});

test("tiles agree where they meet, at 100% and zoomed out", () => {
  for (const time of ["day", "night"]) {
    const s = styleOf({ time });
    for (const level of [0, 1]) {
      const step = 1 << level, w = MIXED.width / step, h = MIXED.height / step;
      const whole = draw(MIXED, s, 0, 0, w, h, level);
      for (const [x0, y0, pw, ph] of [[0, 0, 40, 24], [40, 24, 40, 24], [13, 7, 29, 31], [w - 17, h - 11, 17, 11]]) {
        const part = draw(MIXED, s, x0, y0, pw, ph, level);
        for (let y = 0; y < ph; y += 1) {
          for (let x = 0; x < pw; x += 1) assert.equal(part[y * pw + x], whole[(y + y0) * w + x + x0], `${time} level ${level} at ${x + x0},${y + y0}`);
        }
      }
    }
  }
});

test("the same cells and seed give the same picture; another seed another", () => {
  const a = draw(MIXED, styleOf()), b = draw(MIXED, styleOf());
  assert.deepEqual(a, b);
  const c = draw(MIXED, compileStyle({ table: TABLE, terrains: TERRAINS, seed: 7, look: LOOK }));
  assert.notDeepEqual(a, c);
});

// Forest on the left, grassland on the right.
const SPLIT = mapOf(64, 48, (x) => (x < 30 ? V.forest : V.grassland));

test("a crisp rim: grassland beside forest takes the forest's rim, and only there", () => {
  const s = styleOf(), out = draw(SPLIT, s);
  const rim = pixel(LOOK.times.day.terrains.forest.rim);
  for (let y = 0; y < 48; y += 1) assert.equal(out[y * 64 + 30], rim, `30,${y}`);
  // Forest's own ink is the same colour as its rim: on grass further in, it never shows.
  for (let y = 0; y < 48; y += 1) for (let x = 31; x < 64; x += 1) assert.notEqual(out[y * 64 + x], rim, `${x},${y}`);
});

test("motifs stay on their own terrain", () => {
  const s = styleOf();
  const layer = motifLayer(windowOf(SPLIT, 0, 0, 64, 48, s.margin), 64, 48, 0, 0, 0, s);
  assert.ok(layer, "trees and tufts were placed");
  const forestColours = new Set([...LIB.terrains.find((t) => t.id === "forest").ramp, LOOK.times.day.terrains.forest.ink].map(pixel));
  let trees = 0;
  for (let y = 0; y < 48; y += 1) {
    for (let x = 0; x < 64; x += 1) {
      const p = layer[y * 64 + x];
      if (!p) continue;
      if (x < 30) {
        assert.ok(forestColours.has(p), `forest motif colour at ${x},${y}`);
        trees += 1;
      } else assert.ok(!forestColours.has(p) || LIB.terrains.find((t) => t.id === "grassland").ramp.map(pixel).includes(p), `a tree on the grass at ${x},${y}`);
    }
  }
  assert.ok(trees > 30 * 48 * 0.4, `the forest is mostly trees (${trees} pixels)`);
});

test("the shallows: water two pixels from land takes the coast ring; beside it the foam", () => {
  const s = styleOf();
  const lake = mapOf(40, 20, (x) => (x < 20 ? V.grassland : V.lake));
  const out = draw(lake, s);
  for (let y = 0; y < 20; y += 1) {
    assert.equal(out[y * 40 + 19], pixel(LIB.shore), `shore 19,${y}`);
    assert.equal(out[y * 40 + 20], pixel(LIB.foam), `foam 20,${y}`);
    assert.equal(out[y * 40 + 21], pixel(LOOK.times.day.coast_ring), `ring 21,${y}`);
    assert.notEqual(out[y * 40 + 23], pixel(LOOK.times.day.coast_ring), `open water 23,${y}`);
  }
});

test("fields: hedges at 100%, none far out", () => {
  const s = styleOf();
  const farm = mapOf(64, 64, () => V.farmland);
  const hedge = pixel(LOOK.times.day.terrains.farmland.hedge);
  const near = draw(farm, s).filter((p) => p === hedge).length;
  assert.ok(near > 64 * 64 / 9, `${near} hedge pixels`);
  const far = draw(farm, s, 0, 0, 16, 16, 2).filter((p) => p === hedge).length;
  assert.equal(far, 0);
});

test("night: built-in terrains take their night ramps, everything else is darkened", () => {
  const night = styleOf({ time: "night" }), day = styleOf();
  assert.equal(night.time, "night");
  const ramp = (s, v) => [...s.ramp.slice(s.rampFirst[v], s.rampLast[v] + 1)];
  assert.deepEqual(ramp(night, V.grassland), LOOK.times.night.terrains.grassland.ramp.map(pixel));
  assert.deepEqual(ramp(night, V["own-moss"]), OWN.ramp.map((c) => pixel(nightColour(c, LOOK.derive_night))));
  assert.deepEqual(ramp(day, V["own-moss"]), OWN.ramp.map(pixel));
  assert.equal(night.shore, pixel(LOOK.times.night.shore));
  assert.equal(night.flat[257], pixel(LOOK.times.night.sea[0]));   // the shallowest sea band
  assert.notDeepEqual(draw(MIXED, night), draw(MIXED, day));
  // Every built-in terrain has a night of its own.
  for (const t of LIB.terrains) assert.ok(LOOK.times.night.terrains[t.id]?.ramp?.length >= 3, t.id);
});

test("nightColour: darker, bluer, and stays a colour", () => {
  const luma = (hex) => { const v = parseInt(hex.slice(1), 16); return 0.299 * (v >> 16) + 0.587 * (v >> 8 & 255) + 0.114 * (v & 255); };
  for (const hex of ["#ffffff", "#e2b36b", "#58a645", "#c0c0c0", "#ff0000"]) {
    const dark = nightColour(hex, LOOK.derive_night);
    assert.match(dark, /^#[0-9a-f]{6}$/);
    assert.ok(luma(dark) < luma(hex) * 0.7, `${hex} -> ${dark}`);
    const v = parseInt(dark.slice(1), 16);
    if (hex !== "#ff0000") assert.ok((v & 255) >= (v >> 16), `${dark} leans blue`);   // a strong red keeps some red
  }
  const rgba = Uint8ClampedArray.from([255, 255, 255, 255, 9, 9, 9, 0]);
  nightPixels(rgba, LOOK.derive_night);
  assert.deepEqual([...rgba.slice(4)], [9, 9, 9, 0], "a clear pixel stays clear");
  assert.equal(`#${[...rgba.slice(0, 3)].map((n) => n.toString(16).padStart(2, "0")).join("")}`, nightColour("#ffffff", LOOK.derive_night));
});

test("a pattern still wins over the look, and is darkened by night", () => {
  const tiles = mapOf(20, 10, () => V["own-tiles"]);
  for (const time of ["day", "night"]) {
    const s = styleOf({ time }), out = draw(tiles, s);
    const want = PATTERNED.pattern.pixels.map((c) => pixel(time === "night" ? nightColour(c, LOOK.derive_night) : c));
    for (let y = 1; y < 9; y += 1) for (let x = 1; x < 19; x += 1) assert.equal(out[y * 20 + x], want[x % 2], `${time} ${x},${y}`);
  }
});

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
console.log("ok");
