// Phase 6 political layer under Node: the keyframe rules (map/political.js: keyframeOrder, chunkSource,
// inForce, shared with Python through tests/fixtures/keyframe_cases.json), territory colours and tile
// pixels, and PoliticalStore working on a real MapModel. TerritoryLayer needs OffscreenCanvas and is not
// tested here. Run by tests/test_map_keyframes_js.py. Prints "ok" last when every check passes; a line
// starting "KNOWN:" before it marks a suspected bug that is recorded but doesn't fail. Expected values
// are worked out by hand from the rules in the code comments, not taken from the code.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  BASE, keyframeOrder, chunkSource, inForce, territoryColour, territoryPixels, FILL_ALPHA, EDGE_ALPHA, PoliticalStore,
} from "../../app/static/js/map/political.js";
import { MapModel } from "../../app/static/js/map/model.js";
import { CELLS } from "../../app/static/js/map/format.js";
import { TILE } from "../../app/static/js/map/tiles.js";

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const known = (what, fn) => {
  try { fn(); } catch { console.log(`KNOWN: ${what}`); }
};

const CASES = JSON.parse(readFileSync(new URL("../fixtures/keyframe_cases.json", import.meta.url), "utf8"));

// ------------------------------------------------------------------ the shared case table

test("shared cases: order", () => {
  assert.ok(CASES.order.length > 0);
  for (const c of CASES.order) {
    const keyframes = c.keyframes.map((k) => ({ id: k.id, date: { at: k.at } }));
    const ids = keyframeOrder(keyframes, (date) => date.at).map((k) => k.id);
    assert.deepEqual(ids, c.expect, c.name);
  }
});

test("keyframeOrder does not change its input", () => {
  const input = [{ id: "b", date: { at: 2 } }, { id: "a", date: { at: 1 } }];
  keyframeOrder(input, (date) => date.at);
  assert.deepEqual(input.map((k) => k.id), ["b", "a"]);
});

test("shared cases: source", () => {
  assert.ok(CASES.source.length > 0);
  for (const c of CASES.source) {
    const holds = (id, chunk) => (c.holds[id] || []).includes(chunk);
    for (const q of c.queries) {
      assert.equal(chunkSource(c.ordered, holds, q.chunk, q.upto), q.expect, `${c.name}: chunk ${q.chunk} upto ${q.upto}`);
    }
  }
});

test("shared cases: in_force", () => {
  assert.ok(CASES.in_force.length > 0);
  for (const c of CASES.in_force) {
    assert.equal(inForce(c.positions, c.at), c.expect, `${JSON.stringify(c.positions)} at ${c.at}`);
  }
});

// ------------------------------------------------------------------ colours and pixels

test("territoryColour: a valid hex gives its rgb", () => {
  assert.deepEqual(territoryColour(1, "#ff8000"), [255, 128, 0]);
  assert.deepEqual(territoryColour(1, "#FF8000"), [255, 128, 0]);
  assert.deepEqual(territoryColour(7, "#000000"), [0, 0, 0]);
  assert.deepEqual(territoryColour(7, "#0a0b0c"), [10, 11, 12]);
});

test("territoryColour: no (or a bad) hex gives a stable colour from the number", () => {
  assert.deepEqual(territoryColour(3, ""), territoryColour(3, ""));
  assert.deepEqual(territoryColour(3, null), territoryColour(3, undefined));
  assert.deepEqual(territoryColour(3, "red"), territoryColour(3, null));
  assert.deepEqual(territoryColour(3, "#fff"), territoryColour(3, null));
  const seen = new Set();
  for (let n = 1; n <= 8; n += 1) {
    const colour = territoryColour(n, null);
    assert.equal(colour.length, 3);
    for (const channel of colour) assert.ok(Number.isInteger(channel) && channel >= 0 && channel <= 255);
    seen.add(colour.join(","));
  }
  assert.equal(seen.size, 8);
});

const plane8 = () => new Uint16Array(64);      // an 8 x 8 map, stride 8
const pixel = (out, x, y) => out.subarray((y * TILE + x) * 4, (y * TILE + x) * 4 + 4);
const colourOf = (n) => [n * 10, n * 20, n * 30];

test("territoryPixels: null when no cell has territory", () => {
  assert.equal(territoryPixels(plane8(), 8, 8, 8, 0, 0, 0, colourOf), null);
  assert.equal(territoryPixels(plane8(), 8, 8, 8, 0, 1, 0, colourOf), null);   // a tile wholly off the map
});

test("territoryPixels: fill inside a territory, edge where a neighbour differs", () => {
  const plane = plane8();
  for (let y = 2; y <= 5; y += 1) for (let x = 2; x <= 5; x += 1) plane[y * 8 + x] = 1;
  const out = territoryPixels(plane, 8, 8, 8, 0, 0, 0, colourOf);
  assert.equal(out.length, TILE * TILE * 4);
  // The 4 x 4 block's inner 2 x 2 cells are filled, its ring of 12 is the border.
  for (let y = 2; y <= 5; y += 1) {
    for (let x = 2; x <= 5; x += 1) {
      const inner = x >= 3 && x <= 4 && y >= 3 && y <= 4;
      assert.deepEqual([...pixel(out, x, y)], [10, 20, 30, inner ? FILL_ALPHA : EDGE_ALPHA], `cell ${x},${y}`);
    }
  }
  assert.deepEqual([...pixel(out, 1, 1)], [0, 0, 0, 0]);      // no territory: untouched
  assert.deepEqual([...pixel(out, 6, 6)], [0, 0, 0, 0]);
});

test("territoryPixels: the edge of the map is not a border; two territories meet in one", () => {
  const plane = plane8();
  // The corner: a 3 x 3 block of territory 1 at the map's top-left.
  for (let y = 0; y <= 2; y += 1) for (let x = 0; x <= 2; x += 1) plane[y * 8 + x] = 1;
  // Territory 1 at x 4..5 and territory 2 at x 6..7, rows 4..6 (touching the map's right edge).
  for (let y = 4; y <= 6; y += 1) for (let x = 4; x <= 7; x += 1) plane[y * 8 + x] = x < 6 ? 1 : 2;
  const out = territoryPixels(plane, 8, 8, 8, 0, 0, 0, colourOf);
  const alpha = (x, y) => pixel(out, x, y)[3];
  // Corner block: cell 0,0 has the map edge on two sides (no border there), territory on the others.
  assert.equal(alpha(0, 0), FILL_ALPHA);
  assert.equal(alpha(1, 0), FILL_ALPHA);
  assert.equal(alpha(0, 1), FILL_ALPHA);
  assert.equal(alpha(1, 1), FILL_ALPHA);
  assert.equal(alpha(2, 0), EDGE_ALPHA);   // empty cell to its right
  assert.equal(alpha(2, 2), EDGE_ALPHA);
  // Two territories: both cells of the meeting are a border, each in its own colour.
  assert.deepEqual([...pixel(out, 5, 5)], [10, 20, 30, EDGE_ALPHA]);
  assert.deepEqual([...pixel(out, 6, 5)], [20, 40, 60, EDGE_ALPHA]);
  // Cell 7,5 touches the map's right edge only on one side and territory 2 elsewhere.
  assert.deepEqual([...pixel(out, 7, 5)], [20, 40, 60, FILL_ALPHA]);
  assert.equal(alpha(7, 4), EDGE_ALPHA);   // empty above
});

// ------------------------------------------------------------------ the store

const pos = (date) => date?.at ?? null;
const at = (n) => ({ at: n });
const ROW = 64;     // cells in a chunk row; the cell (x, y) of chunk 0 is at index y * 64 + x

// A 256 x 256 model (4 x 4 chunks) with a store. `base`: [x, y, value] painted as loading would.
function setup({ base = [], keyframes = [] } = {}) {
  const model = new MapModel({ width: 256, height: 256 });
  model.territories();
  for (const [x, y, v] of base) model.set("territory", x, y, v);
  model.dirty.political = new Set();
  const store = new PoliticalStore(model, pos);
  model.political = store;
  store.setKeyframes(keyframes.map(([id, year]) => ({ id, date: at(year) })));
  return { model, store };
}

// A worker region (8 x 8 chunks): chunks maps a chunk index in the region (cy * 8 + cx) to
// { fill, cells: [[x, y, value]] } with x, y across the region.
function region(chunks, corrupt = []) {
  const present = new Uint8Array(64), territory = new Uint16Array(512 * 512);
  for (const [index, spec] of Object.entries(chunks)) {
    present[index] = 1;
    const x0 = (index % 8) * 64, y0 = Math.floor(index / 8) * 64;
    if (spec.fill) for (let y = 0; y < 64; y += 1) for (let x = 0; x < 64; x += 1) territory[(y0 + y) * 512 + x0 + x] = spec.fill;
    for (const [x, y, v] of spec.cells || []) territory[y * 512 + x] = v;
  }
  return { side: 8, present, corrupt, territory };
}

const get = (model, x, y) => model.get("territory", x, y);
const sorted = (list) => [...list].sort((a, b) => a - b);
const itemOf = (saves, source) => saves.find((s) => s.source === source)?.items;

test("target: base with no keyframes, before the first, at one, between, after the last", () => {
  const none = setup();
  assert.equal(none.store.target, null);          // not loaded yet
  none.store.finish(null);
  assert.equal(none.store.target, BASE);
  none.store.setDate(at(50));
  assert.equal(none.store.target, BASE);
  none.store.setDate(null);
  assert.equal(none.store.target, BASE);

  const { store } = setup({ keyframes: [["k1", 10], ["k2", 20]] });
  assert.equal(store.target, null);               // keyframes known, still not finished
  store.finish(at(5));
  assert.equal(store.target, BASE);               // before the first keyframe
  store.setDate(at(10));
  assert.equal(store.target, "k1");
  store.setDate(at(15));
  assert.equal(store.target, null);
  store.setDate(at(20));
  assert.equal(store.target, "k2");
  store.setDate(at(25));
  assert.equal(store.target, null);               // after the last, not on it
  store.setDate(null);
  assert.equal(store.target, BASE);
  store.setDate({ at: null });                    // a date the calendar can't place: the base
  assert.equal(store.target, BASE);
});

test("target: the date is compared to a keyframe's position within a tiny tolerance", () => {
  const { store } = setup({ keyframes: [["k1", 10]] });
  store.finish(at(10 + 1e-12));
  assert.equal(store.target, "k1");
});

test("copy-on-write: the keyframe takes the chunk as it reads there; the base is unchanged", () => {
  const { model, store } = setup({ base: [[1, 1, 3], [2, 2, 4]], keyframes: [["k1", 10]] });
  store.finish(at(10));
  assert.equal(store.holds("k1", 0), false);
  store.copied = new Set();
  model.set("territory", 5, 5, 7);
  assert.equal(store.holds("k1", 0), true);
  assert.deepEqual([...store.copied], [0]);
  assert.equal(store.holds("k1", 1), false);      // only the touched chunk
  store.flush();
  const held = store.values.get("k1").get(0);
  assert.equal(held.length, CELLS);
  assert.equal(held[1 * ROW + 1], 3);
  assert.equal(held[2 * ROW + 2], 4);
  assert.equal(held[5 * ROW + 5], 7);
  assert.equal(store.base.get(0)[5 * ROW + 5], 0);
  // Going back to the base shows the base; coming back shows the keyframe's copy.
  assert.deepEqual(store.setDate(null), [0]);
  assert.equal(get(model, 5, 5), 0);
  assert.equal(get(model, 1, 1), 3);
  assert.equal(get(model, 2, 2), 4);
  store.setDate(at(10));
  assert.equal(get(model, 5, 5), 7);
  assert.equal(get(model, 1, 1), 3);
});

test("copy-on-write: a second stroke in the same chunk does not copy again", () => {
  const { model, store } = setup({ keyframes: [["k1", 10]] });
  store.finish(at(10));
  model.set("territory", 0, 0, 1);
  store.copied = new Set();
  model.set("territory", 1, 0, 1);
  model.fillRow("territory", 3, 0, 20, 2);
  assert.equal(store.copied.size, 0);
});

test("copy-on-write: fillRow and putChunkValues touch the store too", () => {
  const { model, store } = setup({ keyframes: [["k1", 10]] });
  store.finish(at(10));
  model.fillRow("territory", 0, 60, 70, 2);       // chunks 0 and 1
  assert.equal(store.holds("k1", 0), true);
  assert.equal(store.holds("k1", 1), true);
  model.putChunkValues("territory", 2, null, new Uint16Array(CELLS).fill(5));
  assert.equal(store.holds("k1", 2), true);
});

test("editing the base while a keyframe holds the chunk leaves the keyframe alone", () => {
  const { model, store } = setup({ keyframes: [["k1", 10]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 5 } }));
  store.finish(null);
  assert.equal(get(model, 0, 0), 0);
  model.set("territory", 4, 4, 9);
  store.setDate(at(10));
  assert.equal(get(model, 4, 4), 5);              // k1's own copy
  assert.equal(store.base.get(0)[4 * ROW + 4], 9);
  store.setDate(null);
  assert.equal(get(model, 4, 4), 9);
  assert.equal(store.pending.get(BASE).has(0), true);
  assert.equal(store.pending.has("k1"), false);
});

test("no leak: a later edit at k1 shows at 15 but not at k2's date or after it", () => {
  const { model, store } = setup({ keyframes: [["k1", 10], ["k2", 20]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 1 }, 1: { fill: 1 } }));
  store.putKeyframeRegion("k2", 0, 0, region({ 0: { fill: 2 } }));
  store.finish(at(10));
  model.set("territory", 0, 0, 9);                // chunk 0 at k1
  model.set("territory", 64, 0, 9);               // chunk 1, held only by k1
  store.setDate(at(15));
  assert.equal(get(model, 0, 0), 9);
  assert.equal(get(model, 1, 0), 1);
  assert.equal(get(model, 64, 0), 9);
  store.setDate(at(20));
  assert.equal(get(model, 0, 0), 2);              // k2 has its own chunk 0
  assert.equal(get(model, 64, 0), 9);             // k2 doesn't hold chunk 1: still k1's
  store.setDate(at(25));
  assert.equal(get(model, 0, 0), 2);
  assert.equal(get(model, 1, 0), 2);
  assert.equal(get(model, 64, 0), 9);
  store.setDate(at(5));
  assert.equal(get(model, 0, 0), 0);
  assert.equal(get(model, 64, 0), 0);
});

test("setDate returns the chunks whose cells changed and only those", () => {
  const { store } = setup({ keyframes: [["k1", 10], ["k2", 20]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 1 } }));
  store.putKeyframeRegion("k2", 0, 0, region({ 0: { fill: 2 }, 1: { fill: 3 } }));
  assert.deepEqual(sorted(store.finish(null)), []);
  assert.deepEqual(sorted(store.setDate(at(10))), [0]);
  assert.deepEqual(sorted(store.setDate(at(15))), []);       // still k1 for everything
  assert.deepEqual(sorted(store.setDate(at(20))), [0, 1]);
  assert.deepEqual(sorted(store.setDate(at(25))), []);
  assert.deepEqual(sorted(store.setDate(at(10))), [0, 1]);   // chunk 1 back to the base
  assert.deepEqual(sorted(store.setDate(null)), [0]);
  assert.deepEqual(sorted(store.setDate(at(5))), []);
});

test("uncopy: the keyframe gives the chunk back and the plane shows what it inherits", () => {
  const { model, store } = setup({ keyframes: [["k1", 10], ["k2", 20]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 1 } }));
  store.finish(at(20));
  assert.equal(get(model, 3, 3), 1);
  model.set("territory", 3, 3, 8);                // k2 copies chunk 0 (k1's cells) first
  assert.equal(store.holds("k2", 0), true);
  assert.equal(get(model, 0, 0), 1);
  assert.deepEqual(store.uncopy("k2", [0]), [0]);
  assert.equal(store.holds("k2", 0), false);
  assert.equal(store.values.get("k2").has(0), false);
  assert.equal(get(model, 3, 3), 1);
  assert.equal(get(model, 0, 0), 1);
  assert.equal(model.dirty.political.has(0), false);
  assert.equal(store.pending.get("k2").get(0), null);
  assert.deepEqual(store.uncopy("nope", [0]), []);
});

test("flush and takeSaves: base chunks of no territory are absent", () => {
  const { model, store } = setup();
  store.finish(null);
  model.set("territory", 0, 0, 5);                // chunk 0
  model.set("territory", 64, 0, 5);               // chunk 1, then back to nothing
  model.set("territory", 64, 0, 0);
  model.set("territory", 70, 70, 6);              // chunk 5 = cy 1 * 4 + cx 1
  assert.equal(store.unsaved, 3);
  const { saves } = store.takeSaves();
  assert.equal(saves.length, 1);
  assert.equal(saves[0].source, BASE);
  const items = saves[0].items;
  assert.deepEqual(items.map((i) => [i.cx, i.cy]), [[0, 0], [1, 0], [1, 1]]);
  assert.equal(items[0].values[0], 5);
  assert.equal(items[1].values, null);
  assert.equal(items[2].values[6 * ROW + 6], 6);
  assert.equal(store.unsaved, 0);
  assert.equal(model.dirty.political.size, 0);
  assert.deepEqual(store.takeSaves().saves, []);
});

test("takeSaves: a keyframe's chunk of all zeros is sent as values, a given-back chunk as absent", () => {
  const { model, store } = setup({ keyframes: [["k1", 10], ["k2", 20]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { cells: [[0, 0, 1]] } }));
  store.finish(at(10));
  model.set("territory", 0, 0, 0);                // k1's chunk 0 is now all zeros, and still held
  store.setDate(at(20));
  model.set("territory", 130, 0, 4);              // k2 copies chunk 2, then gives it back
  store.uncopy("k2", [2]);
  model.set("territory", 200, 0, 4);              // k2 keeps chunk 3
  const { saves } = store.takeSaves();
  const k1 = itemOf(saves, "k1"), k2 = itemOf(saves, "k2");
  assert.equal(k1.length, 1);
  assert.ok(k1[0].values instanceof Uint16Array);
  assert.equal(k1[0].values.length, CELLS);
  assert.ok(k1[0].values.every((v) => v === 0));
  const byChunk = new Map(k2.map((i) => [i.cx + i.cy * 4, i.values]));
  assert.equal(byChunk.get(2), null);
  assert.equal(byChunk.get(3)[0 * ROW + 8], 4);   // x 200 is cell 8 of chunk 3
  assert.equal(k2.length, 2);
});

test("putBack: a failed save goes back to pending without overwriting newer changes", () => {
  const { model, store } = setup();
  store.finish(null);
  model.set("territory", 0, 0, 5);
  model.set("territory", 64, 0, 5);
  const taken = store.takeSaves();
  assert.equal(store.pending.size, 0);
  model.set("territory", 1, 0, 6);                // chunk 0 changes again before the failure is known
  store.flush();
  const newer = store.pending.get(BASE).get(0);
  taken.putBack(taken.saves);
  const back = store.pending.get(BASE);
  assert.deepEqual(sorted(back.keys()), [0, 1]);
  assert.equal(back.get(0), newer);
  assert.equal(back.get(1)[0], 5);
  // Putting back into an empty queue restores everything.
  const again = store.takeSaves();
  again.putBack(again.saves);
  assert.deepEqual(sorted(store.pending.get(BASE).keys()), [0, 1]);
});

test("addKeyframe with chunks: held, queued for saving, and the plane follows the date", () => {
  const { model, store } = setup({ base: [[0, 0, 1]] });
  store.finish(at(15));
  assert.equal(get(model, 0, 0), 1);
  const values = new Uint16Array(CELLS).fill(6);
  assert.deepEqual(store.addKeyframe({ id: "k1", date: at(10) }, new Map([[0, values]])), [0]);
  assert.deepEqual(store.ids, ["k1"]);
  assert.equal(get(model, 0, 0), 6);
  assert.equal(get(model, 100, 100), 0);
  assert.equal(store.holds("k1", 0), true);
  assert.equal(store.pending.get("k1").get(0), values);
  assert.equal(store.target, null);               // 15 is between keyframes
  store.setDate(null);
  assert.equal(get(model, 0, 0), 1);              // the base kept as it was
});

test("addKeyframe without chunks, and moved around the date", () => {
  const { model, store } = setup({ keyframes: [["k1", 10]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 6 } }));
  store.finish(at(15));
  assert.deepEqual(store.addKeyframe({ id: "k2", date: at(12) }), []);   // holds nothing: nothing changes
  assert.deepEqual(store.ids, ["k1", "k2"]);
  assert.equal(get(model, 0, 0), 6);
  assert.deepEqual(store.addKeyframe({ id: "k3", date: at(30) }), []);
  assert.deepEqual(store.ids, ["k1", "k2", "k3"]);
  store.setDate(at(12));
  assert.equal(store.target, "k2");
  store.setDate(at(15));
  assert.equal(store.target, null);
  // Adding an id that exists replaces it (its date).
  store.addKeyframe({ id: "k3", date: at(15) });
  assert.deepEqual(store.ids, ["k1", "k2", "k3"]);
  assert.equal(store.target, "k3");
});

test("moveKeyframe: the plane is worked out again at the current date", () => {
  const { model, store } = setup({ keyframes: [["k1", 10]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 6 } }));
  store.finish(at(15));
  assert.equal(get(model, 0, 0), 6);
  assert.deepEqual(store.moveKeyframe("k1", at(20)), [0]);
  assert.equal(get(model, 0, 0), 0);
  assert.equal(store.target, BASE);               // 15 is now before the first keyframe
  assert.deepEqual(store.moveKeyframe("k1", at(12)), [0]);
  assert.equal(get(model, 0, 0), 6);
  assert.deepEqual(store.moveKeyframe("k1", at(11)), []);   // still in force: nothing changes
  assert.deepEqual(store.moveKeyframe("k1", at(15)), []);
  assert.equal(store.target, "k1");
});

test("removeKeyframe: returns what it held, and the plane is worked out again", () => {
  const { model, store } = setup({ keyframes: [["k1", 10], ["k2", 20]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 6 } }));
  store.putKeyframeRegion("k2", 0, 0, region({ 0: { fill: 7 } }));
  store.finish(at(25));
  assert.equal(get(model, 0, 0), 7);
  const out = store.removeKeyframe("k2");
  assert.deepEqual(out.changed, [0]);
  assert.equal(get(model, 0, 0), 6);
  assert.equal(out.removed.keyframe.id, "k2");
  assert.deepEqual([...out.removed.chunks.keys()], [0]);
  assert.equal(out.removed.chunks.get(0)[0], 7);
  assert.deepEqual(store.ids, ["k1"]);
  assert.equal(store.holds("k2", 0), false);
  const last = store.removeKeyframe("k1");
  assert.deepEqual(last.changed, [0]);
  assert.equal(get(model, 0, 0), 0);
  assert.deepEqual(store.ids, []);
  const none = store.removeKeyframe("k9");
  assert.equal(none.removed.keyframe, null);
  assert.equal(none.removed.chunks.size, 0);
  assert.deepEqual(none.changed, []);
});

test("putKeyframeRegion before finish: only into the store, cut to the map", () => {
  const { model, store } = setup({ keyframes: [["k1", 10]] });
  const r = region({
    0: { cells: [[0, 0, 1]] },
    9: { cells: [[64 + 3, 64 + 2, 9]] },          // chunk cx 1, cy 1 = chunk 5
    4: { fill: 2 },                               // cx 4: past the 4 chunks across, cut off
  }, [2]);
  assert.deepEqual(store.putKeyframeRegion("k1", 0, 0, r), []);
  assert.deepEqual(sorted(store.held.get("k1")), [0, 5]);
  assert.equal(store.values.get("k1").get(5)[2 * ROW + 3], 9);
  assert.equal(store.values.get("k1").get(0)[0], 1);
  assert.equal(get(model, 0, 0), 0);              // the plane isn't touched yet
  assert.deepEqual(store.damaged, [{ keyframe: "k1", cx: 2, cy: 0 }]);
  assert.deepEqual(store.putKeyframeRegion("nope", 0, 0, r), []);
  // Finishing keeps the base of every held chunk and shows the date.
  assert.deepEqual(sorted(store.finish(at(10))), [0, 5]);
  assert.equal(get(model, 0, 0), 1);
  assert.equal(get(model, 64 + 3, 64 + 2), 9);
  assert.equal(store.base.get(0)[0], 0);
  assert.equal(store.base.get(5)[2 * ROW + 3], 0);
});

test("putKeyframeRegion: a reload replaces damage and drops chunks that are no longer present", () => {
  const { store } = setup({ keyframes: [["k1", 10]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 1 }, 1: { fill: 1 } }, [3]));
  assert.equal(store.damaged.length, 1);
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 2 } }, []));
  assert.deepEqual(store.damaged, []);
  assert.deepEqual([...store.held.get("k1")], [0]);
  assert.equal(store.values.get("k1").has(1), false);
  assert.equal(store.values.get("k1").get(0)[0], 2);
});

test("putKeyframeRegion after finish: the plane follows, the base is kept", () => {
  const { model, store } = setup({ base: [[0, 0, 4]], keyframes: [["k1", 10], ["k2", 20]] });
  store.finish(at(10));
  assert.equal(get(model, 0, 0), 4);
  // k1 gets chunk 0 (a fill of 5) while it's in force: shows at once; the base of the chunk is kept.
  assert.deepEqual(store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 5 } })), [0]);
  assert.equal(get(model, 0, 0), 5);
  assert.equal(store.base.get(0)[0], 4);
  // k2 isn't in force at 10: its chunk goes in, the plane keeps k1's.
  store.putKeyframeRegion("k2", 0, 0, region({ 0: { fill: 6 } }));
  assert.equal(get(model, 0, 0), 5);
  store.setDate(at(20));
  assert.equal(get(model, 0, 0), 6);
  // k2's chunk disappears (another view removed it): k1's shows again.
  assert.deepEqual(store.putKeyframeRegion("k2", 0, 0, region({})), [0]);
  assert.equal(get(model, 0, 0), 5);
  assert.equal(store.holds("k2", 0), false);
});

test("putKeyframeRegion after finish: a chunk of a keyframe not yet in force leaves the plane as the base", () => {
  const { model, store } = setup({ base: [[0, 0, 4]], keyframes: [["k1", 10]] });
  store.finish(null);
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 5 } }));
  assert.equal(get(model, 0, 0), 4);
  assert.equal(store.base.get(0)[0], 4);
  store.setDate(at(10));
  assert.equal(get(model, 0, 0), 5);
});

test("a base region after finish goes to the store where a keyframe holds the chunk", () => {
  const { model, store } = setup({ keyframes: [["k1", 10]] });
  store.putKeyframeRegion("k1", 0, 0, region({ 0: { fill: 5 } }));
  store.finish(at(10));
  const changed = store.putBaseRegion(0, 0, region({ 0: { fill: 1 }, 1: { fill: 2 } }));
  assert.ok(changed.includes(1));                 // chunk 1: the base shows there
  assert.equal(get(model, 64, 0), 2);
  assert.equal(get(model, 0, 0), 5);              // chunk 0: k1's copy shows
  assert.equal(store.base.get(0)[0], 1);
  store.setDate(null);
  assert.equal(get(model, 0, 0), 1);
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
