// Phase 4 of the map under Node: hillshade, sea depth, contours, the height view and
// downsampling (map/shading.js, map/terrain.js), rivers (map/rivers.js), the height brush
// (map/elevation.js) and the model's clamped window and river plane (map/model.js), run by
// tests/test_map_water.py. Prints "ok" last when every check passes; a line starting "KNOWN:"
// before it marks a suspected bug that is recorded but doesn't fail. Expected values are
// worked out by hand from the rules in the code comments, not taken from the code.
import assert from "node:assert/strict";
import {
  LIGHTS, BAND_RANGE, shadeShift, sobel, depthBand, onContour, meanDownsample, lineDownsample, tint,
} from "../../app/static/js/map/shading.js";
import { compileStyle, renderRect, pixel } from "../../app/static/js/map/terrain.js";
import {
  centreCells, riverTip, riverBox, paintRiver, rasterizeRivers, riverAt, simplifyPath, traceDownhill,
} from "../../app/static/js/map/rivers.js";
import { heightValue, meanAround } from "../../app/static/js/map/elevation.js";
import { MapModel } from "../../app/static/js/map/model.js";

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const known = (what, fn) => {
  try { fn(); } catch { console.log(`KNOWN: ${what}`); }
};

const bytes = (colour) => Array.from(new Uint8Array(new Uint32Array([colour]).buffer));

// ------------------------------------------------------------ a small world to draw

const TERRAINS = [
  { id: "terrain-a", ramp: ["#00ff00"], priority: 1 },
  { id: "terrain-b", ramp: ["#ff0000"], priority: 1, keep_above_water: true },
  { id: "terrain-w", ramp: ["#0000ff"], priority: 1, is_water: true },
  { id: "terrain-p", ramp: ["#404040"], priority: 1, pattern: { width: 1, height: 1, pixels: ["#808080"] } },
  { id: "terrain-r", ramp: ["#000000", "#808080", "#ffffff"], priority: 1 },
];
const A = 1, B = 2, W = 3, P = 4, R = 5;   // their values in the map
const TABLE = ["terrain-a", "terrain-b", "terrain-w", "terrain-p", "terrain-r"];
const SEA_COLOURS = ["#101010", "#202020", "#303030"];
const SHORE = "#aaaa00", FOAM = "#00aaaa", RIVER_COLOUR = "#ff00ff";
const styleOf = (extra = {}) => compileStyle({
  table: TABLE, terrains: TERRAINS, shore: SHORE, foam: FOAM, river: RIVER_COLOUR, sea: SEA_COLOURS, depthStep: 10, ...extra,
});

// A (w + 2) x (h + 2) grid with the map around it: fn(x, y) for every place, pads included.
function padded(w, h, fn) {
  const out = new Uint8Array((w + 2) * (h + 2));
  for (let j = 0; j < h + 2; j += 1) for (let i = 0; i < w + 2; i += 1) out[j * (w + 2) + i] = fn(i - 1, j - 1);
  return out;
}
// Terrain and river are unpainted past the map; elevation is whatever e says there too.
function render(w, h, { t = () => A, e = null, r = null }, style, level = 0) {
  // The style is told the map's size unless the test set it: nothing past the map is sea.
  if (style.width === 1 << 30) { style.width = w; style.height = h; }
  const inMap = (x, y) => x >= 0 && y >= 0 && x < w && y < h;
  const cells = padded(w, h, (x, y) => (inMap(x, y) ? t(x, y) : 0));
  const planes = {};
  if (e) planes.elevation = padded(w, h, e);
  if (r) planes.river = padded(w, h, (x, y) => (inMap(x, y) ? r(x, y) : 0));
  return renderRect(cells, w, h, 0, 0, level, style, planes);
}
// One cell on its own: its neighbours are unpainted.
const one = (value, elevation, style) => render(1, 1, { t: () => value, e: () => elevation }, style)[0];

// ============================================================ shading.js

test("shadeShift: flat ground and no bands are no shift", () => {
  assert.equal(shadeShift(0, 0, 1, LIGHTS.nw, 3), 0);
  assert.equal(shadeShift(32, 0, 1, LIGHTS.nw, 0), 0);
  assert.equal(shadeShift(0, 0, 1, LIGHTS.w, 5), 0);
});

test("shadeShift: a gentle slope toward the light is lighter, away from it darker", () => {
  // Rising to the east, sx = 32: nx = -1 (k = 0.25 / 8). Light nw (-.5, -.5, .7071):
  // lit = (.5 + .7071) / sqrt(2) = .8536; (.8536 - .7071) / .12 = 1.22 -> +1.
  assert.equal(shadeShift(32, 0, 1, LIGHTS.nw, 3), 1);
  // Rising to the west: lit = (-.5 + .7071) / sqrt(2) = .1464; (.1464 - .7071) / .12 = -4.67 -> -5, held at -1.
  assert.equal(shadeShift(-32, 0, 1, LIGHTS.nw, 3), -1);
});

test("shadeShift: the light's direction matters", () => {
  // The same slope seen from the opposite corner is turned round.
  assert.equal(shadeShift(32, 0, 1, LIGHTS.se, 3), -1);
  assert.equal(shadeShift(-32, 0, 1, LIGHTS.se, 3), 1);
  // Rising to the south (sy = 32) faces north-west light too: ny = -1, same sum.
  assert.equal(shadeShift(0, 32, 1, LIGHTS.nw, 3), 1);
  assert.equal(shadeShift(0, -32, 1, LIGHTS.nw, 3), -1);
  // Light from the east on a slope rising east: lit = (-.7071 + .7071) / sqrt(2) = 0 -> deep shadow.
  assert.equal(shadeShift(32, 0, 1, LIGHTS.e, 5), -2);
});

test("shadeShift: steep slopes stop at the ends of BAND_RANGE", () => {
  assert.deepEqual(BAND_RANGE, { 2: [-1, 0], 3: [-1, 1], 4: [-2, 1], 5: [-2, 2] });
  // Facing the light dead on: sx = 32 gives nx = -1, light w: lit = 2 * .7071 / sqrt(2) = 1.0;
  // (1.0 - .7071) / .12 = 2.44 -> 2 before the range holds it.
  assert.equal(shadeShift(32, 0, 1, LIGHTS.w, 5), 2);
  assert.equal(shadeShift(32, 0, 1, LIGHTS.w, 4), 1);
  assert.equal(shadeShift(32, 0, 1, LIGHTS.w, 3), 1);
  assert.equal(shadeShift(32, 0, 1, LIGHTS.w, 2), 0);
  // Facing away: lit = 0, (0 - .7071) / .12 = -5.9 -> -6 before the range.
  assert.equal(shadeShift(-32, 0, 1, LIGHTS.w, 5), -2);
  assert.equal(shadeShift(-32, 0, 1, LIGHTS.w, 4), -2);
  assert.equal(shadeShift(-32, 0, 1, LIGHTS.w, 3), -1);
  assert.equal(shadeShift(-32, 0, 1, LIGHTS.w, 2), -1);
});

test("shadeShift: the slope is per cell, so a pixel of 2 cells needs twice the sums", () => {
  assert.equal(shadeShift(64, 0, 2, LIGHTS.w, 5), 2);
  // Half the tilt (t = .5): lit = 1.5 * .7071 / sqrt(1.25) = .9487; (.9487 - .7071) / .12 = 2.01 -> 2.
  assert.equal(shadeShift(32, 0, 2, LIGHTS.w, 5), 2);
  assert.equal(shadeShift(32, 0, 2, LIGHTS.w, 4), 1);
});

test("sobel: the sums across and down of a 3 x 3", () => {
  // Rows 1 2 3 / 4 5 6 / 7 8 9, stride 3, at the middle:
  // across = (3 + 12 + 9) - (1 + 8 + 7) = 8; down = (7 + 16 + 9) - (1 + 4 + 3) = 24.
  const z = Uint8Array.from([1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assert.deepEqual(sobel(z, 4, 3), [8, 24]);
});

test("tint: toward white above 0, black below, a sixth a step, opaque", () => {
  const grey = pixel("#808080");
  assert.deepEqual(bytes(tint(grey, 1)), [149, 149, 149, 255]);   // 128 + 127 / 6 = 149.2
  assert.deepEqual(bytes(tint(grey, -1)), [107, 107, 107, 255]);  // 128 - 128 / 6 = 106.7
  assert.deepEqual(bytes(tint(grey, 0)), [128, 128, 128, 255]);
  assert.deepEqual(bytes(tint(grey, 6)), [255, 255, 255, 255]);
  assert.deepEqual(bytes(tint(grey, 9)), [255, 255, 255, 255]);   // no further than white
  assert.deepEqual(bytes(tint(grey, -6)), [0, 0, 0, 255]);
  assert.deepEqual(bytes(tint(pixel("#0080ff"), 3)), [128, 192, 255, 255]);   // half way: 127.5, 191.5, 255
});

test("depthBand: above the sea -1, then a band every depthStep, the last going on down", () => {
  assert.equal(depthBand(50, 50, 10, 3), -1);
  assert.equal(depthBand(50, 51, 10, 3), -1);
  assert.equal(depthBand(50, 255, 10, 3), -1);
  assert.equal(depthBand(50, 49, 10, 3), 0);
  assert.equal(depthBand(50, 40, 10, 3), 0);   // (49 - 40) / 10 = 0.9
  assert.equal(depthBand(50, 39, 10, 3), 1);   // 10 / 10
  assert.equal(depthBand(50, 30, 10, 3), 1);   // 19 / 10
  assert.equal(depthBand(50, 29, 10, 3), 2);   // 20 / 10
  assert.equal(depthBand(50, 0, 10, 3), 2);    // 49 / 10 = 4, held at bands - 1
  assert.equal(depthBand(50, 0, 10, 1), 0);
});

test("onContour: a cell is on the line when a 4-neighbour is on a lower level", () => {
  // n, s, w, e and the four corners around a centre, stride 3.
  const grid = (centre, n = 10, s = 10, w = 10, e = 10, corner = 10) =>
    Uint8Array.from([corner, n, corner, w, centre, e, corner, s, corner]);
  assert.equal(onContour(grid(20), 4, 3, 10), true);                  // level 2 above level 1
  assert.equal(onContour(grid(10, 20), 4, 3, 10), false);             // the high side draws, not the low
  assert.equal(onContour(grid(15, 19, 10, 11, 10), 4, 3, 10), false); // all level 1
  assert.equal(onContour(grid(10, 9), 4, 3, 10), true);               // 9 is level 0, 10 level 1
  assert.equal(onContour(grid(20, 20, 20, 20, 10), 4, 3, 10), true);  // one lower neighbour is enough
  assert.equal(onContour(grid(20, 20, 20, 20, 20, 0), 4, 3, 10), false);   // corners don't count
});

test("meanDownsample: the floor of each block's mean", () => {
  // Two 2 x 2 blocks in rows of 4: (1 + 2 + 2 + 2) / 4 = 1.75 -> 1; (10 + 10 + 10 + 11) / 4 = 10.25 -> 10.
  const cells = Uint8Array.from([1, 2, 10, 10, 2, 2, 10, 11]);
  assert.deepEqual(Array.from(meanDownsample(cells, 4, 2, 1, 2)), [1, 10]);
  // Step 1 copies.
  assert.deepEqual(Array.from(meanDownsample(cells, 4, 4, 2, 1)), Array.from(cells));
  // 255s don't overflow the sum.
  assert.deepEqual(Array.from(meanDownsample(new Uint8Array(16).fill(255), 4, 1, 1, 4)), [255]);
});

test("lineDownsample: a line one cell wide still shows; one cell alone only at step 2", () => {
  const grid = (cells) => {
    const g = new Uint8Array(64);
    for (const [x, y] of cells) g[y * 8 + x] = 1;
    return g;
  };
  const column = grid(Array.from({ length: 8 }, (_, y) => [3, y]));
  // Step 2: any one cell in the 2 x 2 will do (2 >> 1 = 1): block column 1 only (x = 2 and 3).
  const s2 = lineDownsample(column, 8, 4, 4, 2);
  for (let py = 0; py < 4; py += 1) assert.deepEqual(Array.from(s2.subarray(py * 4, py * 4 + 4)), [0, 1, 0, 0]);
  // Step 4: 2 cells of 16 are enough; x = 3 is in the first block column.
  assert.deepEqual(Array.from(lineDownsample(column, 8, 2, 2, 4)), [1, 0, 1, 0]);
  // Step 8: 4 cells of 64 are enough; the column has 8.
  assert.deepEqual(Array.from(lineDownsample(column, 8, 1, 1, 8)), [1]);
  // A single cell: counts at step 2, not at step 4.
  const single = grid([[5, 5]]);
  assert.equal(lineDownsample(single, 8, 4, 4, 2).filter(Boolean).length, 1);
  assert.equal(lineDownsample(single, 8, 2, 2, 4).some(Boolean), false);
  // Step 4 needs 2 cells in one block: 2 do; step 8 needs 4: 3 do not.
  assert.equal(lineDownsample(grid([[0, 0], [0, 1]]), 8, 2, 2, 4)[0], 1);
  assert.equal(lineDownsample(grid([[0, 0], [0, 1], [0, 2]]), 8, 1, 1, 8)[0], 0);
  assert.equal(lineDownsample(grid([[0, 0], [0, 1], [0, 2], [0, 3]]), 8, 1, 1, 8)[0], 1);
});

// ============================================================ terrain.js: hillshade

const ramp3 = [pixel("#000000"), pixel("#808080"), pixel("#ffffff")];
const indexOf = (colour) => ramp3.indexOf(colour);

test("compileStyle: bands and contour are kept only when valid", () => {
  assert.equal(styleOf({ bands: 3 }).bands, 3);
  assert.equal(styleOf({ bands: 1 }).bands, 0);
  assert.equal(styleOf({ bands: 6 }).bands, 0);
  assert.equal(styleOf({ contour: 1 }).contour, 0);
  assert.equal(styleOf({ contour: 10 }).contour, 10);
  assert.equal(styleOf({}).needsElevation, false);
  assert.equal(styleOf({ seaLevel: 5 }).needsElevation, true);
});

test("hillshade: flat ground draws exactly as no relief at all", () => {
  const bare = render(8, 8, { t: () => R }, styleOf({ bands: 3 }));
  const flat = render(8, 8, { t: () => R, e: () => 450 }, styleOf({ bands: 3 }));
  assert.deepEqual(flat, bare);
  // And with the bands off, a slope changes nothing.
  const slopeNoBands = render(8, 8, { t: () => R, e: (x) => 100 + 4 * x }, styleOf({ bands: 0 }));
  assert.deepEqual(slopeNoBands, bare);
});

test("hillshade: a slope facing the light moves every pixel one step lighter, one facing away darker", () => {
  const style = styleOf({ bands: 3, light: "nw" });
  const flat = render(8, 8, { t: () => R, e: () => 450 }, style);
  assert.ok(flat.some((c) => c === ramp3[1]), "the flat picture uses the middle colour");
  const lit = render(8, 8, { t: () => R, e: (x) => 100 + 4 * x }, style);        // rises east: shift +1
  const shadow = render(8, 8, { t: () => R, e: (x) => 140 - 4 * x }, style);     // rises west: shift -1
  for (let k = 0; k < 64; k += 1) {
    const base = indexOf(flat[k]);
    assert.ok(base >= 0);
    assert.equal(indexOf(lit[k]), Math.min(2, base + 1), `lit pixel ${k}`);
    assert.equal(indexOf(shadow[k]), Math.max(0, base - 1), `shadowed pixel ${k}`);
  }
});

test("hillshade: more bands reach further along the ramp", () => {
  // Light w, rising east: +2 with 5 bands (the ramp has only 3 colours, so held at its ends).
  const flat = render(8, 8, { t: () => R, e: () => 450 }, styleOf({ bands: 5, light: "w" }));
  const lit = render(8, 8, { t: () => R, e: (x) => 100 + 4 * x }, styleOf({ bands: 5, light: "w" }));
  for (let k = 0; k < 64; k += 1) assert.equal(indexOf(lit[k]), Math.min(2, indexOf(flat[k]) + 2));
  // With 2 bands the lit side goes no lighter than flat.
  const two = render(8, 8, { t: () => R, e: (x) => 100 + 4 * x }, styleOf({ bands: 2, light: "w" }));
  const twoFlat = render(8, 8, { t: () => R, e: () => 450 }, styleOf({ bands: 2, light: "w" }));
  assert.deepEqual(two, twoFlat);
});

test("hillshade: a pattern is tinted, not moved along a ramp", () => {
  const style = styleOf({ bands: 3, light: "nw" });
  const flat = render(4, 4, { t: () => P, e: () => 450 }, style);
  const lit = render(4, 4, { t: () => P, e: (x) => 100 + 4 * x }, style);
  const shadow = render(4, 4, { t: () => P, e: (x) => 140 - 4 * x }, style);
  for (let k = 0; k < 16; k += 1) {
    assert.deepEqual(bytes(flat[k]), [128, 128, 128, 255]);
    assert.deepEqual(bytes(lit[k]), [149, 149, 149, 255]);
    assert.deepEqual(bytes(shadow[k]), [107, 107, 107, 255]);
  }
});

// ============================================================ terrain.js: sea

test("sea: cells below the sea level draw the sea's depth bands", () => {
  const style = styleOf({ seaLevel: 50 });
  assert.equal(one(A, 49, style), pixel("#101010"));
  assert.equal(one(A, 40, style), pixel("#101010"));
  assert.equal(one(A, 39, style), pixel("#202020"));
  assert.equal(one(A, 29, style), pixel("#303030"));
  assert.equal(one(A, 0, style), pixel("#303030"));
});

test("sea: at or above the sea level a cell is unchanged", () => {
  const style = styleOf({ seaLevel: 50 });
  assert.equal(one(A, 50, style), pixel("#00ff00"));
  assert.equal(one(A, 200, style), pixel("#00ff00"));
});

test("sea: unpainted cells below sea become sea, land that keeps above water does not", () => {
  const style = styleOf({ seaLevel: 50 });
  assert.equal(one(0, 45, style), pixel("#101010"));
  assert.equal(one(0, 60, style), 0);                      // unpainted above the sea stays clear
  assert.equal(one(B, 10, style), pixel("#ff0000"));       // keep_above_water
});

test("sea: a water terrain below the sea becomes sea; above it stays itself", () => {
  const style = styleOf({ seaLevel: 50 });
  assert.equal(one(W, 45, style), pixel("#101010"));
  assert.equal(one(W, 60, style), pixel("#0000ff"));
});

test("sea: a sea level of 0 makes nothing sea, however low", () => {
  const style = styleOf({ seaLevel: 0 });
  assert.equal(one(A, 0, style), pixel("#00ff00"));
  assert.equal(one(0, 0, style), 0);
});

test("sea: land beside sea takes the shore colour, sea beside land the foam", () => {
  const style = styleOf({ seaLevel: 50 });
  const row = [60, 40, 60];
  const out = render(3, 1, { e: (x) => (x >= 0 && x < 3 ? row[x] : 60) }, style);
  assert.deepEqual(Array.from(out), [pixel(SHORE), pixel(FOAM), pixel(SHORE)]);
});

test("water terrain beside land: shore and foam too, without a sea", () => {
  const out = render(2, 1, { t: (x) => (x === 0 ? A : W) }, styleOf({}));
  assert.deepEqual(Array.from(out), [pixel(SHORE), pixel(FOAM)]);
});

test("sea: cells past the map's width are never sea", () => {
  // The map is 2 cells wide (style.width) but 4 are drawn, all low: the last two are land.
  const style = styleOf({ seaLevel: 50, width: 2, height: 1 });
  const out = render(4, 1, { e: () => 45 }, style);
  assert.deepEqual(Array.from(out), [pixel("#101010"), pixel(FOAM), pixel(SHORE), pixel("#00ff00")]);
});

test("sea: cells past the map's height are never sea", () => {
  const style = styleOf({ seaLevel: 50, width: 1, height: 2 });
  const out = render(1, 4, { e: () => 45 }, style);
  assert.deepEqual(Array.from(out), [pixel("#101010"), pixel(FOAM), pixel(SHORE), pixel("#00ff00")]);
});

// ============================================================ terrain.js: contours and height view

test("contour: the high side of a step takes the ramp's darkest colour", () => {
  const style = styleOf({ contour: 10 });
  const step = (x) => (x < 4 ? 5 : 15);
  const lines = render(8, 8, { t: () => R, e: step }, style);
  const plain = render(8, 8, { t: () => R, e: step }, styleOf({}));
  for (let y = 0; y < 8; y += 1) {
    for (let x = 0; x < 8; x += 1) {
      const k = y * 8 + x;
      if (x === 4) assert.equal(lines[k], pixel("#000000"), `contour at ${x},${y}`);
      else assert.equal(lines[k], plain[k], `no contour at ${x},${y}`);
    }
  }
});

test("contour: 0 or 1 draws none", () => {
  const e = (x) => (x < 4 ? 5 : 15);
  const plain = render(8, 4, { t: () => R, e }, styleOf({}));
  assert.deepEqual(render(8, 4, { t: () => R, e }, styleOf({ contour: 0 })), plain);
  assert.deepEqual(render(8, 4, { t: () => R, e }, styleOf({ contour: 1 })), plain);
});

test("height view: every pixel is a grey of its elevation, whatever the terrain", () => {
  const style = styleOf({ heightView: true, seaLevel: 50, bands: 3 });
  const out = render(4, 2, { t: (x) => [A, W, P, 0][x], e: (x, y) => 30 * x + y, r: () => 1 }, style);
  for (let y = 0; y < 2; y += 1) {
    for (let x = 0; x < 4; x += 1) {
      const z = 30 * x + y;
      assert.deepEqual(bytes(out[y * 4 + x]), [z, z, z, 255]);
    }
  }
});

test("height view at 50%: the grey of each block's mean elevation", () => {
  // 2 x 1 pixels: a 4 x 3 grid of pixels of 2 x 2 cells each, so 8 cells across and 6 down.
  const elevation = new Uint8Array(48).fill(40);
  elevation.set([10, 20], 2 * 8 + 2);
  elevation.set([30, 41], 3 * 8 + 2);   // block (1,1): 10 20 / 30 41 -> floor(101 / 4) = 25
  const out = renderRect(new Uint8Array(48), 2, 1, 0, 0, 1, styleOf({ heightView: true }), { elevation });
  assert.deepEqual(bytes(out[0]), [25, 25, 25, 255]);
  assert.deepEqual(bytes(out[1]), [40, 40, 40, 255]);
});

// ============================================================ rivers.js

const key = (x, y) => `${x},${y}`;
const cellSet = (plane, stride, w, h) => {
  const set = new Set();
  for (let y = 0; y < h; y += 1) for (let x = 0; x < w; x += 1) if (plane[y * stride + x]) set.add(key(x, y));
  return set;
};

test("centreCells: segments join without repeating the corner; width 1 drops L-corners", () => {
  const points = [[0, 0], [3, 0], [3, 2]];
  assert.deepEqual(centreCells(points, 2), [[0, 0], [1, 0], [2, 0], [3, 0], [3, 1], [3, 2]]);
  // (3,0) has (2,0) before and (3,1) after: an L-corner.
  assert.deepEqual(centreCells(points, 1), [[0, 0], [1, 0], [2, 0], [3, 1], [3, 2]]);
  assert.deepEqual(centreCells([[5, 5]], 1), [[5, 5]]);
  assert.deepEqual(centreCells([[5, 5]], 3), [[5, 5]]);
});

test("riverTip: 1 cell, a 2 x 2 square, a plus at 3", () => {
  assert.deepEqual(riverTip(1).map(({ dy, x0, x1 }) => [dy + 0, x0 + 0, x1 + 0]), [[0, 0, 0]]);
  const cells = (tip) => tip.flatMap(({ dy, x0, x1 }) => Array.from({ length: x1 - x0 + 1 }, (_, i) => key(x0 + i, dy)));
  assert.equal(cells(riverTip(2)).length, 4);
  assert.deepEqual(new Set(cells(riverTip(2))), new Set(["-1,-1", "0,-1", "-1,0", "0,0"]));
  assert.deepEqual(new Set(cells(riverTip(3))), new Set(["0,-1", "-1,0", "0,0", "1,0", "0,1"]));
});

test("riverBox: the points' box widened by half the width, rounded up", () => {
  assert.deepEqual(riverBox({ width: 1, points: [[2, 5], [10, 5]] }), { x0: 1, y0: 4, x1: 11, y1: 6 });
  assert.deepEqual(riverBox({ width: 4, points: [[2, 5], [3, 9]] }), { x0: 0, y0: 3, x1: 5, y1: 11 });
});

test("paintRiver: a width 3 river is made of plus-shaped tips", () => {
  const plane = new Uint8Array(64);
  paintRiver(plane, 8, 8, 8, { width: 3, points: [[4, 4]] }, { x0: 0, y0: 0, x1: 7, y1: 7 });
  assert.deepEqual(cellSet(plane, 8, 8, 8), new Set(["4,3", "3,4", "4,4", "5,4", "4,5"]));
});

test("rasterizeRivers: clipped to the map, never wrapping to the next row", () => {
  const plane = new Uint8Array(64);
  rasterizeRivers(plane, 8, 8, 8, [{ width: 1, points: [[-3, 2], [3, 2]] }], { x0: -10, y0: -10, x1: 20, y1: 20 });
  assert.deepEqual(cellSet(plane, 8, 8, 8), new Set(["0,2", "1,2", "2,2", "3,2"]));
  const right = new Uint8Array(64);
  rasterizeRivers(right, 8, 8, 8, [{ width: 1, points: [[5, 2], [12, 2]] }], { x0: 0, y0: 0, x1: 20, y1: 20 });
  assert.deepEqual(cellSet(right, 8, 8, 8), new Set(["5,2", "6,2", "7,2"]));
  assert.equal(right.reduce((a, b) => a + b, 0), 3);
  // A box wholly off the map changes nothing.
  rasterizeRivers(right, 8, 8, 8, [], { x0: 20, y0: 20, x1: 30, y1: 30 });
  assert.equal(right.reduce((a, b) => a + b, 0), 3);
});

test("rasterizeRivers: clears its box, then redraws what meets it, keeping a crossing river", () => {
  const a = { id: "a", width: 1, points: [[2, 5], [10, 5]] };   // row 5, x 2 to 10: 9 cells
  const b = { id: "b", width: 1, points: [[6, 2], [6, 9]] };    // column 6, y 2 to 9: 8 cells
  const plane = new Uint8Array(256);
  rasterizeRivers(plane, 16, 16, 16, [a, b], { x0: 0, y0: 0, x1: 15, y1: 15 });
  assert.equal(cellSet(plane, 16, 16, 16).size, 16);   // 9 + 8, the crossing (6,5) once
  // Take b away: clear b's box and redraw what's left of a in it.
  rasterizeRivers(plane, 16, 16, 16, [a], riverBox(b));
  const left = cellSet(plane, 16, 16, 16);
  assert.equal(left.size, 9);
  assert.ok(left.has("6,5") && left.has("2,5") && left.has("10,5"));
  assert.ok(!left.has("6,3") && !left.has("6,9"));
});

test("riverAt: the topmost river over a cell, or null", () => {
  const a = { id: "a", width: 1, points: [[0, 0], [5, 0]] };
  const b = { id: "b", width: 1, points: [[3, 0], [3, 4]] };
  assert.equal(riverAt([a, b], 3, 0), b);
  assert.equal(riverAt([b, a], 3, 0), a);
  assert.equal(riverAt([a, b], 1, 0), a);
  assert.equal(riverAt([a, b], 3, 2), b);
  assert.equal(riverAt([a, b], 7, 7), null);
  assert.equal(riverAt([a, b], 4, 1), null);
  assert.equal(riverAt([], 0, 0), null);
});

test("simplifyPath: keeps the ends and the turns, and draws the same path again", () => {
  assert.deepEqual(simplifyPath([[0, 0], [1, 0], [2, 0], [3, 0], [4, 0]]), [[0, 0], [4, 0]]);
  assert.deepEqual(simplifyPath([[0, 0], [1, 0], [2, 0], [2, 1], [2, 2]]), [[0, 0], [2, 0], [2, 2]]);
  assert.deepEqual(simplifyPath([[1, 1]]), [[1, 1]]);
  assert.deepEqual(simplifyPath([[1, 1], [2, 2]]), [[1, 1], [2, 2]]);
  const paths = [
    [[0, 0], [1, 0], [2, 0], [3, 0], [4, 0]],
    [[0, 0], [1, 0], [2, 0], [2, 1], [2, 2]],
    [[0, 0], [1, 1], [2, 2], [3, 2], [4, 2], [5, 3]],
    [[5, 5], [4, 4], [3, 3], [3, 4], [3, 5], [4, 6], [5, 7]],
    [[0, 3], [0, 2], [0, 1]],
  ];
  assert.deepEqual(simplifyPath(paths[2]), [[0, 0], [2, 2], [4, 2], [5, 3]]);
  for (const path of paths) assert.deepEqual(centreCells(simplifyPath(path), 2), path);
});

test("river pixels draw the river colour, and the land beside them gets no shore", () => {
  const out = render(3, 1, { r: (x) => (x === 1 ? 1 : 0) }, styleOf({}));
  assert.deepEqual(Array.from(out), [pixel("#00ff00"), pixel(RIVER_COLOUR), pixel("#00ff00")]);
});

test("river and sea: the sea covers a river, land that keeps above water doesn't", () => {
  const style = styleOf({ seaLevel: 50 });
  const sea = render(1, 1, { t: () => A, e: () => 45, r: () => 1 }, style)[0];
  assert.equal(sea, pixel("#101010"));
  const keep = render(1, 1, { t: () => B, e: () => 45, r: () => 1 }, style)[0];
  assert.equal(keep, pixel(RIVER_COLOUR));
});

// ============================================================ the tracer

function tmap(w, h, { elev, terr = () => A, riv = null, sea = 0, water = [W], keep = [] }) {
  const stride = w + 3;   // storage rows are longer than the map
  const terrain = new Uint8Array(stride * h), elevation = new Uint8Array(stride * h);
  const river = riv ? new Uint8Array(stride * h) : null;
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      terrain[y * stride + x] = terr(x, y);
      elevation[y * stride + x] = elev(x, y);
      if (river) river[y * stride + x] = riv(x, y) ? 1 : 0;
    }
  }
  const flags = (list) => { const a = new Uint8Array(256); for (const v of list) a[v] = 1; return a; };
  return { terrain, elevation, river, stride, width: w, height: h, water: flags(water), keep: flags(keep), seaLevel: sea };
}
const connected = (path) => path.every(([x, y], i) => !i || (Math.abs(x - path[i - 1][0]) <= 1 && Math.abs(y - path[i - 1][1]) <= 1
  && (x !== path[i - 1][0] || y !== path[i - 1][1])));
const westSlope = (x) => 100 + 5 * x;

test("tracer: down a slope toward the west edge goes straight west", () => {
  const { path, reason } = traceDownhill(tmap(11, 9, { elev: westSlope }), 5, 4);
  assert.equal(reason, "");
  assert.deepEqual(path, [[5, 4], [4, 4], [3, 4], [2, 4], [1, 4], [0, 4]]);
  assert.ok(connected(path));
});

test("tracer: stops at the first water terrain", () => {
  const { path } = traceDownhill(tmap(11, 9, { elev: westSlope, terr: (x, y) => (x === 3 && y === 4 ? W : A) }), 5, 4);
  assert.deepEqual(path, [[5, 4], [4, 4], [3, 4]]);
});

test("tracer: stops in the sea, unless the land keeps above water", () => {
  // Cells with x <= 2 stand at 110 or less, under a sea level of 112.
  const sea = traceDownhill(tmap(11, 9, { elev: westSlope, sea: 112 }), 5, 4);
  assert.deepEqual(sea.path, [[5, 4], [4, 4], [3, 4], [2, 4]]);
  const kept = traceDownhill(tmap(11, 9, { elev: westSlope, sea: 112, keep: [A] }), 5, 4);
  assert.deepEqual(kept.path, [[5, 4], [4, 4], [3, 4], [2, 4], [1, 4], [0, 4]]);
});

test("tracer: stops at a river", () => {
  const { path } = traceDownhill(tmap(11, 9, { elev: westSlope, riv: (x, y) => x === 3 && y === 4 }), 5, 4);
  assert.deepEqual(path, [[5, 4], [4, 4], [3, 4]]);
});

test("tracer: a hollow fills and spills over its lowest rim cell", () => {
  // A 3 x 3 pit at 10 around (4,4), a rim ring at 100 whose one low cell is (6,4) at 80, land at 60 beyond.
  const elev = (x, y) => {
    const d = Math.max(Math.abs(x - 4), Math.abs(y - 4));
    if (d <= 1) return 10;
    if (d === 2) return x === 6 && y === 4 ? 80 : 100;
    return 60;
  };
  const { path, reason } = traceDownhill(tmap(9, 9, { elev }), 4, 4);
  assert.equal(reason, "");
  assert.deepEqual(path, [[4, 4], [5, 4], [6, 4], [7, 4], [8, 4]]);
  assert.ok(connected(path));
});

test("tracer: flat ground goes straight toward the nearest outlet, the same every time", () => {
  const make = () => tmap(11, 9, { elev: () => 50, terr: (x) => (x === 9 ? W : A) });
  const first = traceDownhill(make(), 6, 4);
  assert.deepEqual(first.path, [[6, 4], [7, 4], [8, 4], [9, 4]]);
  assert.deepEqual(traceDownhill(make(), 6, 4), first);
});

test("tracer: the start already in water or on the edge is water", () => {
  const m = tmap(11, 9, { elev: westSlope, terr: (x, y) => (x === 5 && y === 4 ? W : A) });
  assert.deepEqual(traceDownhill(m, 5, 4), { path: null, reason: "water" });   // water terrain
  assert.deepEqual(traceDownhill(m, 0, 4), { path: null, reason: "water" });   // the edge
  assert.deepEqual(traceDownhill(m, 5, 8), { path: null, reason: "water" });   // the bottom row
  assert.deepEqual(traceDownhill(m, 10, 4), { path: null, reason: "water" });  // the right column
});

test("tracer: a start below the sea, or off the map, is water", () => {
  const m = tmap(11, 9, { elev: () => 100, sea: 120 });
  assert.deepEqual(traceDownhill(m, 5, 4), { path: null, reason: "water" });
  assert.deepEqual(traceDownhill(m, 50, 4), { path: null, reason: "water" });
  assert.deepEqual(traceDownhill(m, -1, 4), { path: null, reason: "water" });
});

test("tracer: a small limit with a far outlet gives up as far", () => {
  const m = tmap(40, 40, { elev: () => 50 });
  assert.deepEqual(traceDownhill(m, 20, 20, 10), { path: null, reason: "far" });
  const done = traceDownhill(m, 20, 20);
  assert.equal(done.reason, "");
  assert.equal(done.path.length, 20);   // 19 steps to the nearer (east) edge, start included
});

// ============================================================ elevation.js

test("heightValue: raise and lower by strength, held to 0..255", () => {
  assert.equal(heightValue("raise", 100), 108);
  assert.equal(heightValue("raise", 100, { strength: 20 }), 120);
  assert.equal(heightValue("raise", 250, { strength: 20 }), 255);
  assert.equal(heightValue("lower", 100, { strength: 20 }), 80);
  assert.equal(heightValue("lower", 3, { strength: 20 }), 0);
});

test("heightValue: flatten, smooth and set", () => {
  assert.equal(heightValue("flatten", 100, { target: 50, strength: 50 }), 75);
  assert.equal(heightValue("flatten", 100, { target: 50, strength: 30 }), 85);
  assert.equal(heightValue("flatten", 10, { target: 13, strength: 50 }), 12);   // 1.5 rounds up
  assert.equal(heightValue("flatten", 100, { strength: 50 }), 100);              // target defaults to itself
  assert.equal(heightValue("smooth", 100, { mean: 120, strength: 25 }), 105);
  assert.equal(heightValue("smooth", 100, { mean: 40, strength: 100 }), 40);
  assert.equal(heightValue("set", 100, { value: 200 }), 200);
  assert.equal(heightValue("set", 100, { value: 300 }), 255);
  assert.equal(heightValue("set", 100, { value: -5 }), 0);
  assert.equal(heightValue("set", 100, { value: 127.6 }), 128);
});

test("heightValue: an unknown mode leaves the cell alone", () => {
  assert.equal(heightValue("erode", 77, { strength: 50 }), 77);
});

test("meanAround: only neighbours on the map count", () => {
  const read = (x, y) => x + 10 * y;
  assert.equal(meanAround(read, 0, 0, 4, 4), 5.5);          // 0 + 1 + 10 + 11 over 4
  assert.equal(meanAround(read, 1, 0, 3, 3), 6);            // 0 1 2 10 11 12 over 6
  assert.equal(meanAround(read, 1, 1, 3, 3), 11);           // all nine, symmetric
  assert.equal(meanAround(read, 3, 3, 4, 4), 27.5);         // 22 23 32 33 over 4
  assert.equal(meanAround(() => 9, 0, 0, 1, 1), 9);
});

// ============================================================ model.js

function filledModel() {
  const m = new MapModel({ width: 5, height: 4 });
  for (let y = 0; y < 4; y += 1) for (let x = 0; x < 5; x += 1) m.elevation[y * m.stride + x] = 10 * y + x;
  return m;
}
const clampTo = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

test("MapModel.window with clamp: edge cells run on past the map", () => {
  const m = filledModel();
  const windows = [[-2, -2, 9, 8], [0, 0, 5, 4], [3, 2, 6, 5], [-6, 2, 3, 1], [10, 1, 3, 2], [1, -5, 3, 2], [1, 9, 3, 2], [7, 0, 2, 4], [-1, -1, 7, 6], [4, 3, 1, 1]];
  for (const [x, y, w, h] of windows) {
    const got = m.window("elevation", x, y, w, h, 0, true);
    for (let j = 0; j < h; j += 1) {
      for (let i = 0; i < w; i += 1) {
        const want = 10 * clampTo(y + j, 0, 3) + clampTo(x + i, 0, 4);
        assert.equal(got[j * w + i], want, `window ${[x, y, w, h]} at ${i},${j}`);
      }
    }
  }
});

test("MapModel.window with clamp: fully outside each side reads the nearest edge", () => {
  const m = filledModel();
  assert.deepEqual(Array.from(m.window("elevation", 10, 1, 3, 2, 0, true)), [14, 14, 14, 24, 24, 24]);
  assert.deepEqual(Array.from(m.window("elevation", -6, 2, 3, 1, 0, true)), [20, 20, 20]);
  assert.deepEqual(Array.from(m.window("elevation", 1, -5, 3, 2, 0, true)), [1, 2, 3, 1, 2, 3]);
  assert.deepEqual(Array.from(m.window("elevation", 1, 9, 3, 2, 0, true)), [31, 32, 33, 31, 32, 33]);
});

test("MapModel.window without clamp: outside reads as the given value", () => {
  const m = filledModel();
  const got = m.window("elevation", 3, 2, 4, 3, 7);
  // Rows y = 2, 3, 4 from x = 3: the map holds x 3 and 4 of rows 2 and 3 only.
  assert.deepEqual(Array.from(got), [23, 24, 7, 7, 33, 34, 7, 7, 7, 7, 7, 7]);
  assert.deepEqual(Array.from(m.window("elevation", -1, 0, 2, 1)), [0, 0]);
  assert.deepEqual(Array.from(m.window("elevation", -1, 0, 2, 1, 9)), [9, 0]);
});

test("MapModel: the river plane is made when first asked for, one byte a cell", () => {
  const m = new MapModel({ width: 5, height: 4 });
  assert.equal(m.river, null);
  const plane = m.plane("river");
  assert.ok(plane instanceof Uint8Array);
  assert.equal(plane.length, m.stride * m.rows);
  assert.equal(m.plane("river"), plane);
  assert.equal(m.rivers(), plane);
  plane[2 * m.stride + 3] = 1;
  assert.equal(m.get("river", 3, 2), 1);
  assert.equal(m.get("river", 4, 2), 0);
  assert.deepEqual(Array.from(m.window("river", 2, 2, 3, 1)), [0, 1, 0]);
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
