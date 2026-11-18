// Map modules (map/tiles.js, map/terrain.js's downsample, map/model.js, map/session.js) under Node, run by
// tests/test_map_js.py. Prints "ok" last when every check passes; a line starting
// "KNOWN:" before it marks a suspected bug that is recorded but doesn't fail.
import assert from "node:assert/strict";
import { setTimeout as wait } from "node:timers/promises";
import {
  ZOOMS, MAX_LEVEL, TILE, levelOf, tileCells, tilePixels, tileCount, stepZoom,
  fitZoom, visibleTiles,
} from "../../app/static/js/map/tiles.js";
import { downsample, pixel as paletteColour } from "../../app/static/js/map/terrain.js";
import { MapModel, regionsOf, LAYER_KINDS } from "../../app/static/js/map/model.js";
import { MapSession } from "../../app/static/js/map/session.js";
import { CHUNK, CELLS, RAW_SIZE, GROUND, POLITICAL } from "../../app/static/js/map/format.js";

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const known = (what, fn) => {
  try { fn(); } catch { console.log(`KNOWN: ${what}`); }
};

// ---------------------------------------------------------------- tiles.js

test("levelOf", () => {
  for (const z of ZOOMS.filter((v) => v >= 1)) assert.equal(levelOf(z), 0);
  assert.equal(levelOf(0.5), 1);
  assert.equal(levelOf(0.25), 2);
  assert.equal(levelOf(0.125), 3);
  assert.equal(MAX_LEVEL, 3);
});

test("tileCells, tilePixels, tileCount", () => {
  assert.equal(TILE, 64);
  assert.deepEqual([0, 1, 2, 3].map(tileCells), [64, 128, 256, 512]);
  for (const z of [0.125, 0.25, 0.5]) assert.equal(tilePixels(z), 64);
  for (const z of [1, 2, 3, 4, 16]) assert.equal(tilePixels(z), 64 * z);
  assert.deepEqual([0, 1, 2, 3].map((l) => tileCount(4096, l)), [64, 32, 16, 8]);
  assert.deepEqual([0, 1, 2, 3].map((l) => tileCount(200, l)), [4, 2, 1, 1]);
  assert.equal(tileCount(64, 0), 1);
  assert.equal(tileCount(65, 0), 2);
});

test("stepZoom", () => {
  for (let i = 0; i < ZOOMS.length - 1; i += 1) {
    assert.equal(stepZoom(ZOOMS[i], 1), ZOOMS[i + 1]);
    assert.equal(stepZoom(ZOOMS[i + 1], -1), ZOOMS[i]);
  }
  assert.equal(stepZoom(ZOOMS[0], -1), ZOOMS[0]);
  assert.equal(stepZoom(ZOOMS.at(-1), 1), ZOOMS.at(-1));
  assert.equal(stepZoom(1.4, 1), 2);     // snaps to 1 first
  assert.equal(stepZoom(1.4, -1), 0.5);
  assert.equal(stepZoom(0.3, -1), 0.125);   // snaps to 0.25 first
  assert.equal(stepZoom(100, 1), 16);
  assert.equal(stepZoom(0.001, -1), 0.125);
});

test("fitZoom", () => {
  assert.equal(fitZoom(100, 100, 232, 232), 2);       // 200 <= 232 - 32 exactly
  assert.equal(fitZoom(100, 100, 231, 231), 1);       // one pixel short
  assert.equal(fitZoom(100, 100, 232, 231), 1);       // only the height short
  assert.equal(fitZoom(100, 100, 231, 232), 1);
  assert.equal(fitZoom(100, 100, 600, 600), 4);       // 400 <= 568, 600 > 568
  assert.equal(fitZoom(10000, 10000, 500, 500), 0.125);
  assert.equal(fitZoom(100, 1000, 1000, 232), 0.125);
  assert.equal(fitZoom(1, 1, 5000, 5000), 16);
  assert.equal(fitZoom(100, 100, 220, 220, 10), 2);   // own margin
  assert.equal(fitZoom(100, 100, 219, 219, 10), 1);
});

function brute(view) {
  const level = levelOf(view.zoom), size = tilePixels(view.zoom);
  const across = tileCount(view.width, level), down = tileCount(view.height, level);
  const xs = [], ys = [];
  for (let i = 0; i < across; i += 1) {
    if (view.left + i * size < view.viewWidth && view.left + (i + 1) * size > 0) xs.push(i);
  }
  for (let j = 0; j < down; j += 1) {
    if (view.top + j * size < view.viewHeight && view.top + (j + 1) * size > 0) ys.push(j);
  }
  return { level, xs, ys };
}

test("visibleTiles", () => {
  const views = [
    { left: 10, top: 10, zoom: 1, viewWidth: 800, viewHeight: 600, width: 200, height: 130 },
    { left: -100, top: -70, zoom: 1, viewWidth: 80, viewHeight: 60, width: 200, height: 130 },
    { left: -100, top: -70, zoom: 1, viewWidth: 150, viewHeight: 100, width: 200, height: 130 },
    { left: -300, top: -10, zoom: 4, viewWidth: 400, viewHeight: 400, width: 200, height: 130 },
    { left: 0, top: 0, zoom: 4, viewWidth: 256, viewHeight: 256, width: 200, height: 130 },
    { left: 0, top: 0, zoom: 4, viewWidth: 257, viewHeight: 257, width: 200, height: 130 },
    { left: 5, top: 7, zoom: 0.25, viewWidth: 300, viewHeight: 300, width: 4096, height: 2000 },
    { left: -64, top: -64, zoom: 0.25, viewWidth: 64, viewHeight: 64, width: 4096, height: 4096 },
    { left: -1000, top: -500, zoom: 0.5, viewWidth: 300, viewHeight: 300, width: 4096, height: 4096 },
    { left: -300, top: -200, zoom: 0.125, viewWidth: 3000, viewHeight: 3000, width: 4096, height: 4096 },
    { left: -33, top: -65, zoom: 3, viewWidth: 500, viewHeight: 500, width: 1000, height: 1000 },
  ];
  for (const view of views) {
    const got = visibleTiles(view), want = brute(view);
    assert.equal(got.level, want.level);
    assert.deepEqual(want.xs, want.xs.map((_, i) => want.xs[0] + i));   // contiguous
    assert.equal(got.x0, want.xs[0]);
    assert.equal(got.x1, want.xs.at(-1) + 1);
    assert.equal(got.y0, want.ys[0]);
    assert.equal(got.y1, want.ys.at(-1) + 1);
  }
  assert.deepEqual(visibleTiles(views[0]), { level: 0, x0: 0, y0: 0, x1: 4, y1: 3 });
  // entirely off-screen
  for (const view of [
    { left: 1000, top: 0, zoom: 1, viewWidth: 800, viewHeight: 600, width: 200, height: 130 },
    { left: 0, top: 700, zoom: 1, viewWidth: 800, viewHeight: 600, width: 200, height: 130 },
    { left: -500, top: 0, zoom: 1, viewWidth: 400, viewHeight: 600, width: 200, height: 130 },
    { left: 0, top: -500, zoom: 1, viewWidth: 400, viewHeight: 400, width: 200, height: 130 },
  ]) {
    const t = visibleTiles(view);
    assert.ok(t.x1 <= t.x0 || t.y1 <= t.y0, JSON.stringify(t));
  }
});

// Distinct colour for each terrain value; 0 stays clear.
const palette = new Uint32Array(256);
for (let v = 1; v < 256; v += 1) palette[v] = (0xff000000 | (v * 37 & 255) << 16 | (v * 11 & 255) << 8 | v) >>> 0;
const asWords = (bytes) => new Uint32Array(bytes.buffer, bytes.byteOffset, TILE * TILE);

// A tile through a flat palette: each pixel the colour of the terrain most of
// its cells have (terrain.js's downsample; the texture and edges that go on top
// are tested in map_render_test.mjs).
function tilePixelsOf(cells, level, colours) {
  const grid = level ? downsample(cells, TILE << level, TILE, TILE, 1 << level) : cells;
  const out = new Uint32Array(TILE * TILE);
  for (let i = 0; i < out.length; i += 1) out[i] = colours[grid[i]];
  return new Uint8ClampedArray(out.buffer);
}

test("tilePixelsOf level 0", () => {
  const cells = new Uint8Array(CELLS);
  for (let i = 0; i < CELLS; i += 1) cells[i] = i % 7;
  const out = tilePixelsOf(cells, 0, palette);
  assert.ok(out instanceof Uint8ClampedArray);
  assert.equal(out.length, CELLS * 4);
  const words = asWords(out);
  for (let i = 0; i < CELLS; i += 1) assert.equal(words[i], palette[cells[i]]);
  assert.deepEqual([...out.subarray(0, 4)], [0, 0, 0, 0]);   // value 0
  assert.equal(out[4 + 3], 255);                             // value 1 is opaque
});

// Writes `values` (reading order) into the 2^level block of the tile at pixel (px, py).
function block(cells, level, px, py, values) {
  const step = 1 << level, side = TILE * step;
  assert.equal(values.length, step * step);
  values.forEach((v, i) => {
    cells[(py * step + Math.floor(i / step)) * side + px * step + (i % step)] = v;
  });
}
const newCells = (level) => new Uint8Array((TILE << level) ** 2);
const pixel = (out, px, py) => asWords(out)[py * TILE + px];

test("tilePixelsOf level 1: majority, ties, transparency, reset", () => {
  const cells = newCells(1);
  block(cells, 1, 0, 0, [3, 3, 3, 4]);   // 3 of one + 1 of another
  block(cells, 1, 1, 0, [4, 3, 3, 3]);
  block(cells, 1, 2, 0, [3, 3, 4, 4]);   // tie, 3 met first
  block(cells, 1, 3, 0, [4, 4, 3, 3]);   // tie, 4 met first
  block(cells, 1, 4, 0, [0, 0, 0, 5]);   // majority is 0
  block(cells, 1, 5, 0, [0, 0, 5, 5]);   // tie, 0 met first -> clear
  block(cells, 1, 6, 0, [6, 6, 6, 6]);   // all the same ...
  block(cells, 1, 7, 0, [7, 8, 8, 7].slice(0, 0).concat([8, 7, 7, 7]));
  block(cells, 1, 8, 0, [9, 9, 9, 9]);   // reset: pixel after all-9 ...
  block(cells, 1, 9, 0, [10, 10, 10, 9]);   // ... would be 9 if counts were stale
  const out = tilePixelsOf(cells, 1, palette);
  assert.equal(out.length, CELLS * 4);
  assert.equal(pixel(out, 0, 0), palette[3]);
  assert.equal(pixel(out, 1, 0), palette[3]);
  assert.equal(pixel(out, 2, 0), palette[3]);
  assert.equal(pixel(out, 3, 0), palette[4]);
  assert.equal(pixel(out, 4, 0), 0);
  assert.equal(pixel(out, 5, 0), 0);
  assert.equal(pixel(out, 6, 0), palette[6]);
  assert.equal(pixel(out, 7, 0), palette[7]);
  assert.equal(pixel(out, 8, 0), palette[9]);
  assert.equal(pixel(out, 9, 0), palette[10]);
  assert.equal(pixel(out, 10, 0), 0);   // untouched cells
  // second row of pixels reads its own cells
  block(cells, 1, 0, 1, [12, 12, 13, 12]);
  assert.equal(pixel(tilePixelsOf(cells, 1, palette), 0, 1), palette[12]);
  assert.equal(pixel(tilePixelsOf(cells, 1, palette), 0, 0), palette[3]);
});

test("tilePixelsOf: a tie goes to the value that got to the count first", () => {
  const cells = newCells(1);
  block(cells, 1, 0, 0, [4, 3, 3, 4]);   // 4 is met first; 3 reaches two first
  assert.equal(pixel(tilePixelsOf(cells, 1, palette), 0, 0), palette[3]);
});

test("tilePixelsOf levels 2 and 3", () => {
  for (const level of [2, 3]) {
    const n = (1 << level) ** 2;
    const cells = newCells(level);
    const nonZero = (a, b, k) => Array.from({ length: n }, (_, i) => (i < k ? a : b));
    block(cells, level, 0, 0, nonZero(20, 21, n / 2 + 1));   // 20 is the majority
    block(cells, level, 1, 0, nonZero(20, 21, n / 2 - 1));   // 21 is the majority
    block(cells, level, 2, 0, nonZero(0, 22, n / 2 + 1));    // majority 0 -> clear
    block(cells, level, 3, 0, nonZero(23, 24, n / 2));       // tie: first met
    block(cells, level, 4, 0, nonZero(30, 31, n));           // all one
    const out = tilePixelsOf(cells, level, palette);
    assert.equal(pixel(out, 0, 0), palette[20]);
    assert.equal(pixel(out, 1, 0), palette[21]);
    assert.equal(pixel(out, 2, 0), 0);
    assert.equal(pixel(out, 3, 0), palette[23]);
    assert.equal(pixel(out, 4, 0), palette[30]);
    // Never a blend: every pixel is a palette colour.
    const seen = new Set([...palette]);
    for (const w of asWords(out)) assert.ok(seen.has(w));
  }
});

test("paletteColour", () => {
  const word = paletteColour("#4080c0");
  const bytes = new Uint8Array(new Uint32Array([word]).buffer);
  assert.deepEqual([...bytes], [0x40, 0x80, 0xc0, 0xff]);
  assert.deepEqual([...new Uint8Array(new Uint32Array([paletteColour("#000000")]).buffer)], [0, 0, 0, 255]);
  assert.deepEqual([...new Uint8Array(new Uint32Array([paletteColour("#ffffff")]).buffer)], [255, 255, 255, 255]);
});

// ---------------------------------------------------------------- model.js

const newModel = () => new MapModel({ width: 200, height: 130, default_elevation: 5 });

test("MapModel construction", () => {
  const m = newModel();
  assert.equal(m.across, 4);
  assert.equal(m.down, 3);
  assert.equal(m.stride, 256);
  assert.equal(m.rows, 192);
  assert.equal(m.terrain.length, 256 * 192);
  assert.ok(m.terrain.every((v) => v === 0));
  assert.ok(m.elevation.every((v) => v === 5));
  assert.equal(m.territory, null);
  assert.equal(m.bytes, 256 * 192 * 2);
  assert.equal(m.unsaved, 0);
  assert.deepEqual(m.damaged, []);
  m.territories();
  assert.equal(m.bytes, 256 * 192 * 4);
  assert.equal(new MapModel({ width: 64, height: 64 }).elevation[0], 0);   // default default
  assert.deepEqual(LAYER_KINDS, { ground: GROUND, political: POLITICAL });
});

test("setTerrain, setElevation, setTerritory", () => {
  const m = newModel();
  assert.equal(m.setTerrain(10, 10, 3), true);
  assert.equal(m.terrain[10 * 256 + 10], 3);
  assert.equal(m.setTerrain(10, 10, 3), false);
  assert.deepEqual([...m.dirty.ground], [0]);
  assert.equal(m.dirty.political.size, 0);
  assert.equal(m.unsaved, 1);
  assert.equal(m.setTerrain(70, 70, 1), true);     // chunk (1, 1) = 1 * 4 + 1
  assert.deepEqual([...m.dirty.ground].sort(), [0, 5]);
  assert.equal(m.setTerrain(199, 129, 2), true);   // chunk (3, 2) = 11
  assert.ok(m.dirty.ground.has(11));
  assert.equal(m.unsaved, 3);
  for (const [x, y] of [[200, 5], [210, 5], [-1, 0], [0, -1], [5, 130], [5, 150], [250, 180]]) {
    assert.equal(m.setTerrain(x, y, 9), false, `${x},${y}`);
    assert.equal(m.setElevation(x, y, 9), false);
    assert.equal(m.setTerritory(x, y, 9), false);
  }
  assert.equal(m.unsaved, 3);
  assert.equal(m.setElevation(10, 10, 5), false);   // the default
  assert.equal(m.setElevation(130, 10, 6), true);   // chunk (2, 0)
  assert.equal(m.elevation[10 * 256 + 130], 6);
  assert.ok(m.dirty.ground.has(2));
  const p = newModel();
  assert.equal(p.territory, null);
  assert.equal(p.setTerritory(70, 5, 300), true);
  assert.equal(p.territory[5 * 256 + 70], 300);
  assert.equal(p.setTerritory(70, 5, 300), false);
  assert.deepEqual([...p.dirty.political], [1]);
  assert.equal(p.dirty.ground.size, 0);
  assert.equal(p.unsaved, 1);
});

test("chunkRaw ground", () => {
  const m = newModel();
  assert.equal(m.chunkRaw("ground", 0, 0), null);
  assert.equal(m.chunkRaw("ground", 3, 2), null);
  m.setTerrain(3, 2, 9);
  m.setElevation(1, 0, 7);
  const raw = m.chunkRaw("ground", 0, 0);
  assert.equal(raw.length, RAW_SIZE);
  assert.equal(raw[2 * 64 + 3], 9);
  assert.equal(raw[1], 0);
  assert.equal(raw[CELLS + 1], 7);
  assert.equal(raw[CELLS + 2 * 64 + 3], 5);   // default elevation elsewhere
  assert.equal(m.chunkRaw("ground", 1, 0), null);
  m.setTerrain(64 + 63, 63, 4);   // last cell of chunk (1, 0)
  assert.equal(m.chunkRaw("ground", 1, 0)[63 * 64 + 63], 4);
  // back to plain
  m.setTerrain(3, 2, 0);
  m.setElevation(1, 0, 5);
  assert.equal(m.chunkRaw("ground", 0, 0), null);
  // elevation alone makes a chunk worth saving
  m.setElevation(100, 100, 0);
  assert.notEqual(m.chunkRaw("ground", 1, 1), null);
  assert.equal(m.chunkRaw("ground", 1, 1)[CELLS + (100 - 64) * 64 + (100 - 64)], 0);
});

test("chunkRaw political", () => {
  const m = newModel();
  assert.equal(m.chunkRaw("political", 0, 0), null);
  m.setTerritory(3, 2, 0x1234);
  const raw = m.chunkRaw("political", 0, 0);
  assert.equal(raw.length, RAW_SIZE);
  const at = (2 * 64 + 3) * 2;
  assert.equal(raw[at], 0x34);   // little endian
  assert.equal(raw[at + 1], 0x12);
  assert.equal(raw.reduce((a, b) => a + (b ? 1 : 0), 0), 2);
  assert.equal(m.chunkRaw("political", 1, 0), null);
  m.setTerritory(3, 2, 0);
  assert.equal(m.chunkRaw("political", 0, 0), null);
});

test("takeDirty and putBack", () => {
  const m = newModel();
  m.setTerrain(1, 1, 1);
  m.setTerrain(70, 1, 1);
  m.setTerrain(1, 129, 1);   // chunk (0, 2)
  m.setTerritory(1, 1, 4);
  const taken = m.takeDirty("ground");
  const key = (c) => `${c.cx},${c.cy}`;
  assert.deepEqual(taken.chunks.map(key).sort(), ["0,0", "0,2", "1,0"]);
  assert.equal(m.dirty.ground.size, 0);
  assert.equal(m.dirty.political.size, 1);   // other layer untouched
  assert.equal(m.unsaved, 1);
  taken.putBack();
  assert.equal(m.dirty.ground.size, 3);
  // a change made after taking stays dirty though the save succeeded
  const second = m.takeDirty("ground");
  m.setTerrain(2, 2, 3);
  assert.deepEqual([...m.dirty.ground], [0]);
  assert.equal(m.takeDirty("ground").chunks.length, 1);
  assert.equal(second.chunks.length, 3);
  const empty = m.takeDirty("ground");
  assert.deepEqual(empty.chunks, []);
  empty.putBack();
  assert.equal(m.dirty.ground.size, 0);
  m.setTerrain(2, 2, 4);
  const again = m.takeDirty("ground");
  m.setTerrain(3, 3, 4);   // changed meanwhile, same chunk
  assert.equal(m.dirty.ground.size, 1);
  again.putBack();         // a failed save: nothing is lost
  assert.equal(m.dirty.ground.size, 1);
});

function groundRegion(side, extra = {}) {
  const w = side * 64;
  const terrain = new Uint8Array(w * w), elevation = new Uint8Array(w * w);
  for (let y = 0; y < w; y += 1) {
    for (let x = 0; x < w; x += 1) {
      terrain[y * w + x] = (x * 3 + y * 5) % 251 + 1;
      elevation[y * w + x] = (x + y * 7) % 200;
    }
  }
  return { kind: GROUND, side, present: [], corrupt: [], terrain, elevation, territory: null, ...extra };
}

test("putRegion ground", () => {
  const m = newModel();
  const region = groundRegion(8);
  const covered = m.putRegion(0, 0, region);
  assert.deepEqual(covered, { x: 0, y: 0, width: 256, height: 192 });   // cut: region is 512 wide
  for (const [x, y] of [[0, 0], [255, 0], [0, 191], [255, 191], [100, 77], [200, 150]]) {
    assert.equal(m.terrain[y * 256 + x], region.terrain[y * 512 + x]);
    assert.equal(m.elevation[y * 256 + x], region.elevation[y * 512 + x]);
  }
  assert.equal(m.putRegion(1, 0, region), null);
  assert.equal(m.putRegion(0, 1, region), null);
  assert.equal(m.putRegion(3, 3, region), null);
  assert.equal(m.unsaved, 0);   // loading isn't changing
  assert.equal(m.territory, null);
  // a region that isn't the first
  const wide = new MapModel({ width: 600, height: 64 });
  const r2 = groundRegion(8);
  assert.deepEqual(wide.putRegion(1, 0, r2), { x: 512, y: 0, width: 128, height: 64 });
  assert.equal(wide.terrain[0 * 640 + 512], r2.terrain[0]);
  assert.equal(wide.terrain[63 * 640 + 639], r2.terrain[63 * 512 + 127]);
  assert.equal(wide.terrain[5 * 640 + 511], 0);
  // a small region: side 1 is exactly one chunk
  const tiny = groundRegion(1);
  assert.deepEqual(wide.putRegion(2, 0, tiny), { x: 128, y: 0, width: 64, height: 64 });
  assert.equal(wide.terrain[10 * 640 + 130], tiny.terrain[10 * 64 + 2]);
});

test("putRegion political and damaged", () => {
  const m = newModel();
  const territory = new Uint16Array(512 * 512);
  territory[3 * 512 + 4] = 777;
  territory[191 * 512 + 255] = 888;
  assert.equal(m.territory, null);
  const covered = m.putRegion(0, 0, { kind: POLITICAL, side: 8, present: [], corrupt: [], terrain: null, elevation: null, territory });
  assert.deepEqual(covered, { x: 0, y: 0, width: 256, height: 192 });
  assert.equal(m.territory[3 * 256 + 4], 777);
  assert.equal(m.territory[191 * 256 + 255], 888);
  assert.equal(m.terrain.every((v) => v === 0), true);

  const g = newModel();
  g.putRegion(0, 0, groundRegion(8, { corrupt: [0, 9] }));
  assert.deepEqual(g.damaged, [
    { layer: "ground", cx: 0, cy: 0 },
    { layer: "ground", cx: 1, cy: 1 },
  ]);
  g.putRegion(0, 0, { kind: POLITICAL, side: 8, present: [], corrupt: [10], terrain: null, elevation: null, territory });
  assert.equal(g.damaged.length, 3);
  assert.deepEqual(g.damaged[2], { layer: "political", cx: 2, cy: 1 });
  g.putRegion(0, 0, groundRegion(8));   // ground region clean again
  assert.deepEqual(g.damaged, [{ layer: "political", cx: 2, cy: 1 }]);
  g.putRegion(0, 0, { kind: POLITICAL, side: 8, present: [], corrupt: [], terrain: null, elevation: null, territory });
  assert.deepEqual(g.damaged, []);
  // other regions' damage is kept; coordinates are map chunks
  const wide = new MapModel({ width: 600, height: 64 });
  wide.putRegion(0, 0, groundRegion(8, { corrupt: [3] }));
  wide.putRegion(1, 0, groundRegion(8, { corrupt: [1] }));
  assert.deepEqual(wide.damaged, [{ layer: "ground", cx: 3, cy: 0 }, { layer: "ground", cx: 9, cy: 0 }]);
  wide.putRegion(1, 0, groundRegion(8));
  assert.deepEqual(wide.damaged, [{ layer: "ground", cx: 3, cy: 0 }]);
});

test("terrainWindow", () => {
  const m = newModel();
  m.terrain[10 * 256 + 20] = 5;
  m.terrain[11 * 256 + 21] = 6;
  m.terrain[191 * 256 + 255] = 8;
  const w = m.terrainWindow(20, 10, 4);
  assert.equal(w.length, 16);
  assert.equal(w[0], 5);
  assert.equal(w[1 * 4 + 1], 6);
  assert.equal(w[3], 0);
  const edge = m.terrainWindow(250, 185, 32);
  assert.equal(edge.length, 1024);
  // (255, 191) is in the padding of the last chunks, not the map: it reads as
  // outside, whatever the padding holds (2026-11-15; it used to read through).
  assert.equal(edge[6 * 32 + 5], 0);
  assert.equal(edge.reduce((a, b) => a + b, 0), 0);
  const full = m.terrainWindow(0, 0, 64);
  assert.equal(full[10 * 64 + 20], 5);
  const far = m.terrainWindow(256, 0, 64);
  assert.ok(far.every((v) => v === 0));
});

test("regionsOf", () => {
  assert.deepEqual(regionsOf([]), []);
  assert.deepEqual(regionsOf([{ cx: 0, cy: 0 }, { cx: 7, cy: 7 }, { cx: 1, cy: 1 }]), [[0, 0]]);
  assert.deepEqual(regionsOf([{ cx: 0, cy: 0 }, { cx: 8, cy: 0 }, { cx: 8, cy: 7 }, { cx: 0, cy: 8 }, { cx: 15, cy: 15 }]),
    [[0, 0], [1, 0], [0, 1], [1, 1]]);
  assert.deepEqual(regionsOf([{ cx: 16, cy: 9 }]), [[2, 1]]);
});

// -------------------------------------------------------------- session.js

const hub = new Map();
class FakeChannel {
  constructor(name) {
    this.name = name;
    this.listeners = [];
    this.closed = false;
    if (!hub.has(name)) hub.set(name, new Set());
    hub.get(name).add(this);
  }
  addEventListener(type, fn) { if (type === "message") this.listeners.push(fn); }
  postMessage(data) {
    if (this.closed) throw new Error("closed");
    const copy = structuredClone(data);
    for (const other of hub.get(this.name)) {
      if (other === this) continue;
      queueMicrotask(() => { if (!other.closed) other.listeners.forEach((fn) => fn({ data: copy })); });
    }
  }
  close() { this.closed = true; hub.get(this.name).delete(this); }
}

let room = 0;
function makeRoom() {
  room += 1;
  const sessions = [];
  const make = (options = {}) => {
    const s = new MapSession("w", `room${room}`, { Channel: FakeChannel, ...options });
    s.log = [];
    s.addEventListener("state", (e) => s.log.push(["state", e.detail.editing]));
    s.addEventListener("saved", (e) => s.log.push(["saved", e.detail]));
    sessions.push(s);
    return s;
  };
  return { make, done: () => sessions.forEach((s) => s.close()) };
}
const tick = () => wait(15);

test("session: a lone view becomes the editor", async () => {
  const r = makeRoom();
  const a = r.make();
  a.start();
  assert.equal(a.asked, true);
  assert.equal(a.editing, false);
  await wait(100);
  assert.equal(a.editing, false);   // still inside the answer window
  await wait(200);
  assert.equal(a.editing, true);
  assert.equal(a.asked, false);
  assert.deepEqual(a.log, [["state", true]]);
  r.done();
});

test("session: a later view stays a viewer", async () => {
  const r = makeRoom();
  const a = r.make(), b = r.make();
  a.claim();
  b.start();
  assert.equal(b.asked, true);
  await tick();
  assert.equal(b.asked, false);
  assert.equal(b.editing, false);
  await wait(300);   // its own claim timer was cancelled
  assert.equal(b.editing, false);
  assert.equal(a.editing, true);
  assert.deepEqual(b.log, []);
  r.done();
});

test("session: two views started together, one edits", async () => {
  const r = makeRoom();
  const a = r.make(), b = r.make();
  a.start();
  b.start();
  await wait(350);
  assert.equal([a, b].filter((s) => s.editing).length, 1);
  assert.equal(a.asked || b.asked, false);
  r.done();
});

test("session: simultaneous claims, the lower id keeps editing", async () => {
  for (const first of [0, 1]) {
    const r = makeRoom();
    const pair = [r.make(), r.make()];
    const order = first ? [pair[1], pair[0]] : pair;
    order[0].claim();
    order[1].claim();
    assert.deepEqual(pair.map((s) => s.editing), [true, true]);
    await tick();
    assert.equal(pair.filter((s) => s.editing).length, 1);
    const lower = pair[0].id < pair[1].id ? pair[0] : pair[1];
    assert.equal(lower.editing, true);
    assert.equal(pair[0].asked || pair[1].asked, false);
    r.done();
  }
});

test("session: takeOver saves first, then swaps", async () => {
  const r = makeRoom();
  const order = [];
  const a = r.make({
    beforeRelease: async () => {
      order.push("saving");
      await wait(40);
      order.push("saved");
    },
  });
  const b = r.make();
  a.addEventListener("state", (e) => order.push(e.detail.editing ? "a-edits" : "a-let-go"));
  a.claim();
  order.length = 0;
  b.start();
  await tick();
  assert.equal(b.editing, false);
  const done = b.takeOver();
  assert.ok(done instanceof Promise);
  await tick();
  assert.equal(a.editing, true);   // still saving
  assert.equal(b.editing, false);
  await done;
  assert.deepEqual(order, ["saving", "saved", "a-let-go"]);
  assert.equal(b.editing, true);
  assert.equal(a.editing, false);
  await b.takeOver();   // already the editor: resolves at once
  // and back again; a failing beforeRelease doesn't stop the hand-over
  b.beforeRelease = async () => { throw new Error("no"); };
  await a.takeOver();
  assert.equal(a.editing, true);
  assert.equal(b.editing, false);
  r.done();
});

test("session: saved reaches the others, not the sender", async () => {
  const r = makeRoom();
  const a = r.make(), b = r.make(), c = r.make();
  a.claim();
  await tick();
  const detail = { layer: "ground", regions: [[0, 0], [1, 2]] };
  a.saved(detail.layer, detail.regions);
  await tick();
  // Phase 6: a save also says which keyframe it went to ("base" when none).
  assert.deepEqual(b.log, [["saved", { ...detail, keyframe: "base" }]]);
  assert.deepEqual(c.log, [["saved", { ...detail, keyframe: "base" }]]);
  assert.deepEqual(a.log, [["state", true]]);
  r.done();
});

test("session: the editor closes, one viewer takes over", async () => {
  for (const viewers of [1, 2]) {
    const r = makeRoom();
    const a = r.make();
    const rest = Array.from({ length: viewers }, () => r.make());
    a.claim();
    rest.forEach((s) => s.start());
    await tick();
    assert.ok(rest.every((s) => !s.asked && !s.editing));
    a.close();
    await tick();
    assert.ok(rest.every((s) => s.asked));   // they ask again
    await wait(320);
    assert.equal(rest.filter((s) => s.editing).length, 1);
    assert.ok(rest.every((s) => !s.asked));
    assert.equal(a.editing, true);   // a closed session keeps its last flag but is inert
    r.done();
  }
});

test("session: no BroadcastChannel", () => {
  const s = new MapSession("w", "m", { Channel: null });
  assert.equal(s.channel, null);
  s.start();
  assert.equal(s.editing, true);
  assert.equal(s.asked, false);
  s.saved("ground", []);   // nobody to tell, no throw
  s.close();
});

test("session: its own and late messages are ignored", async () => {
  const r = makeRoom();
  const a = r.make();
  a.claim();
  let posts = 0;
  const post = a.channel.postMessage.bind(a.channel);
  a.channel.postMessage = (d) => { posts += 1; post(d); };
  await a.receive({ type: "take", from: a.id });
  assert.equal(a.editing, true);
  await a.receive({ type: "who", from: a.id });
  assert.equal(posts, 0);
  await a.receive(null);
  await a.receive({ type: "nonsense", from: "x" });
  await a.receive({ type: "who", from: "other" });
  assert.equal(posts, 1);   // answered with "editor"
  const b = r.make();
  await b.receive({ type: "saved", from: "other", layer: "ground", regions: [] });
  assert.equal(b.log.length, 1);
  b.close();
  await b.receive({ type: "saved", from: "other", layer: "ground", regions: [] });
  await b.receive({ type: "released", from: "other", to: b.id });
  await b.receive({ type: "bye", from: "other" });
  assert.equal(b.log.length, 1);
  assert.equal(b.editing, false);
  b.claim();   // closed: no effect
  assert.equal(b.editing, false);
  b.close();   // twice is fine
  r.done();
});

test("session: an editor that vanished is taken over after the wait", async () => {
  const r = makeRoom();
  const a = r.make(), b = r.make();
  a.claim();
  b.start();
  await tick();
  hub.get(a.channel.name).delete(a.channel);   // gone without a word
  const t0 = Date.now();
  const done = b.takeOver();
  await wait(500);
  assert.equal(b.editing, false);
  await done;
  const took = Date.now() - t0;
  assert.ok(took >= 2400 && took < 3500, String(took));
  assert.equal(b.editing, true);
  r.done();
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
console.log("ok");
