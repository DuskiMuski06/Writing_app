// Phase 5 of the map under Node: overlay layers and their geometry (map/overlays.js) and the
// scale, units and travel times (map/scale.js), run by tests/test_map_overlays_js.py. Prints "ok"
// last when every check passes; a line starting "KNOWN:" before it marks a suspected bug that is
// recorded but doesn't fail. Expected values are worked out by hand from the rules in the code
// comments, not taken from the code.
import assert from "node:assert/strict";
import {
  PIN_SHAPES, ITEM_KINDS, LIMITS, newLayer, fullLayer, layerShows, nextLayerName, bounds, insidePolygon,
  segmentDistance, lineDistance, lineLength, placeOf, movedItem, clusterPins, itemAt, itemsIn, vertexAt, insertAt,
} from "../../app/static/js/map/overlays.js";
import {
  BUILTIN_UNITS, unitTable, cellsToDistance, convert, scaleFor, formatNumber, travelTime, formatTime, describeLength,
} from "../../app/static/js/map/scale.js";

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const known = (what, fn) => {
  try { fn(); } catch { console.log(`KNOWN: ${what}`); }
};
const near = (actual, expected, eps = 1e-9) => assert.ok(Math.abs(actual - expected) <= eps, `${actual} is not near ${expected}`);

const layerWith = (name, lists = {}, extra = {}) => fullLayer({ id: `id-${name}`, name, ...extra, ...lists });
const SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10]];

// ------------------------------------------------------------------ layers

test("constants", () => {
  assert.deepEqual(PIN_SHAPES, ["dot", "square", "triangle", "diamond", "star", "flag", "ring", "cross"]);
  assert.deepEqual(ITEM_KINDS, ["pins", "regions", "paths", "labels"]);
  assert.deepEqual(LIMITS, { pins: 10000, regions: 2000, paths: 2000, labels: 5000 });
});

test("newLayer: defaults, empty lists, own id", () => {
  const a = newLayer("Layer A"), b = newLayer("Layer B");
  assert.equal(a.name, "Layer A");
  assert.equal(a.visible, true);
  assert.equal(a.locked, false);
  assert.equal(a.opacity, 1);
  assert.equal(a.min_zoom, 0);
  assert.equal(a.max_zoom, 0);
  for (const kind of ITEM_KINDS) assert.deepEqual(a[kind], []);
  assert.ok(a.id.startsWith("ly-"));
  assert.notEqual(a.id, b.id);
  assert.notEqual(a.pins, b.pins);
});

test("fullLayer: an old layer gets every list and default", () => {
  const old = { id: "x", name: "Layer A", pins: [{ id: "p", x: 1, y: 2 }] };
  const full = fullLayer(old);
  assert.deepEqual(full.pins, [{ id: "p", x: 1, y: 2 }]);
  for (const kind of ["regions", "paths", "labels"]) assert.deepEqual(full[kind], []);
  assert.equal(full.visible, true);
  assert.equal(full.locked, false);
  assert.equal(full.opacity, 1);
  assert.equal(full.min_zoom, 0);
  assert.equal(full.max_zoom, 0);
  assert.equal(full.name, "Layer A");
  assert.equal(old.regions, undefined);   // the input is untouched
});

test("fullLayer: what the layer has is kept", () => {
  const full = fullLayer({ id: "x", name: "Layer A", visible: false, locked: true, opacity: 0.5, min_zoom: 2, max_zoom: 4, labels: null });
  assert.equal(full.visible, false);
  assert.equal(full.locked, true);
  assert.equal(full.opacity, 0.5);
  assert.equal(full.min_zoom, 2);
  assert.equal(full.max_zoom, 4);
  assert.deepEqual(full.labels, []);
});

test("layerShows: visible and within the zoom limits, both ends included", () => {
  const ranged = layerWith("Layer A", {}, { min_zoom: 3, max_zoom: 5 });
  assert.equal(layerShows(ranged, 2), false);
  assert.equal(layerShows(ranged, 3), true);
  assert.equal(layerShows(ranged, 4), true);
  assert.equal(layerShows(ranged, 5), true);
  assert.equal(layerShows(ranged, 6), false);
});

test("layerShows: 0 means no limit, and a hidden layer never shows", () => {
  assert.equal(layerShows(layerWith("Layer A"), 1), true);
  assert.equal(layerShows(layerWith("Layer A"), 99), true);
  const onlyMin = layerWith("Layer A", {}, { min_zoom: 3 });
  assert.equal(layerShows(onlyMin, 99), true);
  assert.equal(layerShows(onlyMin, 2), false);
  const onlyMax = layerWith("Layer A", {}, { max_zoom: 3 });
  assert.equal(layerShows(onlyMax, 1), true);
  assert.equal(layerShows(onlyMax, 4), false);
  assert.equal(layerShows(layerWith("Layer A", {}, { visible: false }), 1), false);
});

test("nextLayerName: first free number from count + 1", () => {
  const named = (...names) => names.map((name) => ({ name }));
  assert.equal(nextLayerName([]), "Layer 1");
  assert.equal(nextLayerName(named("Layer 1")), "Layer 2");
  assert.equal(nextLayerName(named("Layer 2")), "Layer 3");            // count 1: tries 2 (taken), then 3
  assert.equal(nextLayerName(named("Layer 1", "Layer 3")), "Layer 4");  // 3 is taken, so 4
  assert.equal(nextLayerName(named("Layer A", "Layer B")), "Layer 3");  // other names don't count
  assert.equal(nextLayerName(named("Layer 1", "Layer 2", "Layer A")), "Layer 4");
});

// ------------------------------------------------------------------ geometry

test("bounds", () => {
  assert.deepEqual(bounds([[1, 5], [3, 2], [-1, 4]]), { x0: -1, y0: 2, x1: 3, y1: 5 });
  assert.deepEqual(bounds([[2, 3]]), { x0: 2, y0: 3, x1: 2, y1: 3 });
});

test("insidePolygon: a square", () => {
  assert.equal(insidePolygon(5, 5, SQUARE), true);
  assert.equal(insidePolygon(1, 9, SQUARE), true);
  assert.equal(insidePolygon(15, 5, SQUARE), false);
  assert.equal(insidePolygon(-1, 5, SQUARE), false);
  assert.equal(insidePolygon(5, 11, SQUARE), false);
  assert.equal(insidePolygon(5, -3, SQUARE), false);
});

test("insidePolygon: a concave L", () => {
  const L = [[0, 0], [10, 0], [10, 4], [4, 4], [4, 10], [0, 10]];
  assert.equal(insidePolygon(2, 8, L), true);    // the upright
  assert.equal(insidePolygon(8, 2, L), true);    // the foot
  assert.equal(insidePolygon(2, 2, L), true);    // the corner
  assert.equal(insidePolygon(8, 8, L), false);   // the notch
  assert.equal(insidePolygon(6, 6, L), false);
});

test("insidePolygon: a concave U with a notch", () => {
  const U = [[0, 0], [9, 0], [9, 9], [6, 9], [6, 3], [3, 3], [3, 9], [0, 9]];
  assert.equal(insidePolygon(1, 5, U), true);     // left arm
  assert.equal(insidePolygon(7.5, 5, U), true);   // right arm
  assert.equal(insidePolygon(4.5, 1, U), true);   // the base
  assert.equal(insidePolygon(4.5, 6, U), false);  // between the arms
  assert.equal(insidePolygon(4.5, 9.5, U), false);
});

test("insidePolygon: a bow-tie crosses itself (even-odd)", () => {
  const bow = [[0, 0], [10, 10], [10, 0], [0, 10]];   // edges cross at (5, 5)
  assert.equal(insidePolygon(8, 5, bow), true);    // right triangle
  assert.equal(insidePolygon(2, 5, bow), true);    // left triangle
  assert.equal(insidePolygon(5, 2, bow), false);   // open below
  assert.equal(insidePolygon(5, 8, bow), false);   // open above
});

test("insidePolygon: two squares touching at a corner", () => {
  const touching = [[0, 0], [4, 0], [4, 4], [8, 4], [8, 8], [4, 8], [4, 4], [0, 4]];
  assert.equal(insidePolygon(2, 2, touching), true);
  assert.equal(insidePolygon(6, 6, touching), true);
  assert.equal(insidePolygon(6, 2, touching), false);
  assert.equal(insidePolygon(2, 6, touching), false);
});

test("segmentDistance", () => {
  assert.equal(segmentDistance(5, 3, 0, 0, 10, 0), 3);      // beside it
  assert.equal(segmentDistance(13, 4, 0, 0, 10, 0), 5);     // past the end: to (10, 0)
  assert.equal(segmentDistance(-3, 4, 0, 0, 10, 0), 5);     // before the start
  assert.equal(segmentDistance(3, 4, 0, 0, 0, 0), 5);       // a segment that is a point
  assert.equal(segmentDistance(4, 0, 0, 0, 10, 0), 0);      // on it
});

test("lineDistance: open and closed", () => {
  const corner = [[0, 0], [10, 0], [10, 10]];
  assert.equal(lineDistance(5, 2, corner), 2);
  assert.equal(lineDistance(12, 5, corner), 2);
  assert.equal(lineDistance(0, 10, corner), 10);                 // open: no line back to the start
  near(lineDistance(0, 10, corner, true), 10 / Math.SQRT2);       // closed: the diagonal (10,10)-(0,0)
});

test("lineDistance: one point", () => {
  assert.equal(lineDistance(0, 0, [[3, 4]]), 5);
  assert.equal(lineDistance(0, 0, [[3, 4]], true), 5);
});

test("lineLength", () => {
  assert.equal(lineLength([[0, 0], [3, 4], [3, 10]]), 11);
  assert.equal(lineLength([[2, 2]]), 0);
  assert.equal(lineLength([]), 0);
});

test("placeOf: a point, or the middle of the box", () => {
  assert.deepEqual(placeOf("pins", { x: 2, y: 3 }), { x: 2, y: 3 });
  assert.deepEqual(placeOf("labels", { x: 7.5, y: 1, text: "t" }), { x: 7.5, y: 1 });
  assert.deepEqual(placeOf("regions", { points: [[0, 0], [10, 2], [4, 8]] }), { x: 5, y: 4 });
  assert.deepEqual(placeOf("paths", { points: [[1, 1], [3, 5]] }), { x: 2, y: 3 });
});

test("movedItem: a new object, the old one untouched", () => {
  const pin = { id: "p", x: 2, y: 3, shape: "dot" };
  const moved = movedItem("pins", pin, 1.5, -1);
  assert.deepEqual(moved, { id: "p", x: 3.5, y: 2, shape: "dot" });
  assert.deepEqual(pin, { id: "p", x: 2, y: 3, shape: "dot" });
  assert.notEqual(moved, pin);
  const label = movedItem("labels", { x: 1, y: 1, text: "t" }, 2, 2);
  assert.deepEqual(label, { x: 3, y: 3, text: "t" });
  const region = { id: "r", points: [[0, 0], [4, 0], [4, 4]] };
  const shifted = movedItem("regions", region, 1, 2);
  assert.deepEqual(shifted, { id: "r", points: [[1, 2], [5, 2], [5, 6]] });
  assert.deepEqual(region.points, [[0, 0], [4, 0], [4, 4]]);
  assert.notEqual(shifted.points, region.points);
  assert.notEqual(shifted.points[0], region.points[0]);
  assert.deepEqual(movedItem("paths", { points: [[1, 1]] }, -1, -1), { points: [[0, 0]] });
});

// ------------------------------------------------------------------ clusters

test("clusterPins: squares from the origin, mean place, first-appearance order", () => {
  const places = [[1, 1], [5, 5], [25, 3], [8, 9], [12, 1]];
  const out = clusterPins(places, 10);
  assert.deepEqual(out, [
    { x: 14 / 3, y: 5, pins: [0, 1, 3] },   // square (0,0)
    { x: 25, y: 3, pins: [2] },             // square (2,0)
    { x: 12, y: 1, pins: [4] },             // square (1,0), seen last
  ]);
});

test("clusterPins: the origin shifts the squares, edges belong to the next square", () => {
  assert.equal(clusterPins([[3, 3], [8, 3]], 10).length, 1);
  assert.equal(clusterPins([[3, 3], [8, 3]], 10, 5, 0).length, 2);   // (3-5)/10 is square -1, (8-5)/10 is 0
  assert.equal(clusterPins([[9, 0], [10, 0]], 10).length, 2);        // x = 10 starts square 1
  assert.equal(clusterPins([[-1, 0], [1, 0]], 10).length, 2);        // negative places are square -1
  assert.deepEqual(clusterPins([], 10), []);
});

// ------------------------------------------------------------------ what's under a point

test("itemAt: nothing there", () => {
  assert.equal(itemAt([], 5, 5, 1), null);
  assert.equal(itemAt([layerWith("Layer A", { pins: [{ id: "p", x: 50, y: 50 }] })], 5, 5, 1), null);
});

test("itemAt: a pin within reach (inclusive), and the reach option", () => {
  const pin = { id: "p", x: 5, y: 5 };
  const layer = layerWith("Layer A", { pins: [pin] });
  const hit = itemAt([layer], 5.3, 5.3, 1);   // 0.424 away
  assert.equal(hit.item, pin);
  assert.equal(hit.layer, layer);
  assert.equal(hit.kind, "pins");
  assert.equal(itemAt([layer], 5.4, 5.4, 1), null);                  // 0.566 away
  assert.equal(itemAt([layer], 5.4, 5.4, 1, { reach: 1 }).item, pin);
  assert.equal(itemAt([layer], 5.5, 5, 1).item, pin);                // exactly 0.5
});

test("itemAt: a path within reach", () => {
  const path = { id: "a", points: [[0, 0], [10, 0]] };
  const layers = [layerWith("Layer A", { paths: [path] })];
  assert.equal(itemAt(layers, 5, 0.4, 1).item, path);
  assert.equal(itemAt(layers, 5, 0.4, 1).kind, "paths");
  assert.equal(itemAt(layers, 5, 0.6, 1), null);
  assert.equal(itemAt(layers, 12, 0, 1), null);
});

test("itemAt: a region inside, near its edge, and beyond", () => {
  const region = { id: "r", points: SQUARE };
  const layers = [layerWith("Layer A", { regions: [region] })];
  assert.equal(itemAt(layers, 5, 5, 1).kind, "regions");
  assert.equal(itemAt(layers, 10.3, 5, 1).item, region);   // outside but within reach of the edge
  assert.equal(itemAt(layers, 11, 5, 1), null);
});

test("itemAt: a concave region's notch is not a hit", () => {
  const L = { id: "r", points: [[0, 0], [10, 0], [10, 4], [4, 4], [4, 10], [0, 10]] };
  const layers = [layerWith("Layer A", { regions: [L] })];
  assert.equal(itemAt(layers, 8, 8, 1), null);
  assert.equal(itemAt(layers, 2, 8, 1).item, L);
});

test("itemAt: a label's default box follows its text length", () => {
  const label = { id: "l", x: 10, y: 10, text: "abcdefghij" };   // 10 characters: half-width 0.5 * 5 = 2.5
  const layers = [layerWith("Layer A", { labels: [label] })];
  assert.equal(itemAt(layers, 12, 10.4, 1).item, label);
  assert.equal(itemAt(layers, 12.6, 10, 1), null);
  assert.equal(itemAt(layers, 10, 10.6, 1), null);
  const short = { id: "s", x: 10, y: 10, text: "ab" };           // half-width 0.5 * max(1, 1) = 0.5
  const shortLayers = [layerWith("Layer A", { labels: [short] })];
  assert.equal(itemAt(shortLayers, 10.5, 10, 1).item, short);
  assert.equal(itemAt(shortLayers, 10.6, 10, 1), null);
  assert.equal(itemAt(layers, 12.6, 10, 1, { reach: 1 }).item, label);   // reach 1: half-width 5, half-height 1
});

test("itemAt: labelBox gives the label's half-sizes", () => {
  const label = { id: "l", x: 10, y: 10, text: "ab" };
  const layers = [layerWith("Layer A", { labels: [label] })];
  const labelBox = (l) => { assert.equal(l, label); return { w: 4, h: 1 }; };
  assert.equal(itemAt(layers, 13, 10.9, 1, { labelBox }).item, label);
  assert.equal(itemAt(layers, 14.5, 10, 1, { labelBox }), null);
  assert.equal(itemAt(layers, 10, 11.5, 1, { labelBox }), null);
});

test("itemAt: within a layer labels, then pins, then paths, then regions", () => {
  const label = { id: "l", x: 5, y: 5, text: "t" };
  const pin = { id: "p", x: 5, y: 5 };
  const path = { id: "a", points: [[0, 5], [10, 5]] };
  const region = { id: "r", points: SQUARE };
  const at = (lists) => itemAt([layerWith("Layer A", lists)], 5, 5, 1);
  assert.equal(at({ labels: [label], pins: [pin], paths: [path], regions: [region] }).item, label);
  assert.equal(at({ pins: [pin], paths: [path], regions: [region] }).item, pin);
  assert.equal(at({ paths: [path], regions: [region] }).item, path);
  assert.equal(at({ regions: [region] }).item, region);
});

test("itemAt: within a kind the later item is on top", () => {
  const first = { id: "p1", x: 5, y: 5 }, second = { id: "p2", x: 5, y: 5 };
  assert.equal(itemAt([layerWith("Layer A", { pins: [first, second] })], 5, 5, 1).item, second);
});

test("itemAt: later layers first, even over a higher kind below", () => {
  const lowLabel = { id: "l", x: 5, y: 5, text: "t" };
  const highRegion = { id: "r", points: SQUARE };
  const low = layerWith("Layer A", { labels: [lowLabel] });
  const high = layerWith("Layer B", { regions: [highRegion] });
  const hit = itemAt([low, high], 5, 5, 1);
  assert.equal(hit.item, highRegion);
  assert.equal(hit.layer, high);
  assert.equal(itemAt([high, low], 5, 5, 1).item, lowLabel);
});

test("itemAt: hidden and out-of-zoom layers are skipped", () => {
  const below = { id: "below", x: 5, y: 5 }, above = { id: "above", x: 5, y: 5 };
  const base = layerWith("Layer A", { pins: [below] });
  const hidden = layerWith("Layer B", { pins: [above] }, { visible: false });
  assert.equal(itemAt([base, hidden], 5, 5, 1).item, below);
  const ranged = layerWith("Layer B", { pins: [above] }, { min_zoom: 3, max_zoom: 4 });
  assert.equal(itemAt([base, ranged], 5, 5, 2).item, below);
  assert.equal(itemAt([base, ranged], 5, 5, 3).item, above);
  assert.equal(itemAt([base, ranged], 5, 5, 4).item, above);
  assert.equal(itemAt([base, ranged], 5, 5, 5).item, below);
});

test("itemAt: a locked layer is skipped unless locked: true", () => {
  const below = { id: "below", x: 5, y: 5 }, above = { id: "above", x: 5, y: 5 };
  const base = layerWith("Layer A", { pins: [below] });
  const lockedLayer = layerWith("Layer B", { pins: [above] }, { locked: true });
  assert.equal(itemAt([base, lockedLayer], 5, 5, 1).item, below);
  assert.equal(itemAt([lockedLayer], 5, 5, 1), null);
  assert.equal(itemAt([base, lockedLayer], 5, 5, 1, { locked: true }).item, above);
  assert.equal(itemAt([lockedLayer], 5, 5, 1, { locked: true }).layer, lockedLayer);
});

// ------------------------------------------------------------------ itemsIn

test("itemsIn: pins and labels by point, edges included", () => {
  const layer = layerWith("Layer A", {
    pins: [{ id: "in", x: 5, y: 5 }, { id: "out", x: 11, y: 5 }, { id: "edge", x: 10, y: 10 }],
    labels: [{ id: "lin", x: 0, y: 0, text: "t" }, { id: "lout", x: 5, y: -1, text: "t" }],
  });
  const found = itemsIn([layer], { x0: 0, y0: 0, x1: 10, y1: 10 }, 1);
  assert.deepEqual(found.map((f) => f.item.id), ["in", "edge", "lin"]);
  assert.deepEqual(found.map((f) => f.kind), ["pins", "pins", "labels"]);
  assert.ok(found.every((f) => f.layer === layer));
});

test("itemsIn: regions and paths only when wholly inside", () => {
  const layer = layerWith("Layer A", {
    regions: [{ id: "whole", points: [[1, 1], [9, 1], [9, 9]] }, { id: "partial", points: [[1, 1], [12, 1], [9, 9]] }],
    paths: [{ id: "pwhole", points: [[2, 2], [8, 8]] }, { id: "ppartial", points: [[2, 2], [8, 20]] }],
  });
  const found = itemsIn([layer], { x0: 0, y0: 0, x1: 10, y1: 10 }, 1);
  assert.deepEqual(found.map((f) => f.item.id), ["whole", "pwhole"]);
});

test("itemsIn: layer by layer, kinds in order; locked, hidden and out-of-zoom layers skipped", () => {
  const box = { x0: 0, y0: 0, x1: 10, y1: 10 };
  const mixed = (name, extra = {}) => layerWith(name, {
    labels: [{ id: `${name}-l`, x: 1, y: 1, text: "t" }],
    paths: [{ id: `${name}-a`, points: [[1, 1], [2, 2]] }],
    pins: [{ id: `${name}-p`, x: 1, y: 1 }],
    regions: [{ id: `${name}-r`, points: [[1, 1], [2, 1], [2, 2]] }],
  }, extra);
  const found = itemsIn([
    mixed("A"),
    mixed("B", { locked: true }),
    mixed("C", { visible: false }),
    mixed("D", { min_zoom: 5 }),
    mixed("E"),
  ], box, 1);
  assert.deepEqual(found.map((f) => f.item.id), ["A-p", "A-r", "A-a", "A-l", "E-p", "E-r", "E-a", "E-l"]);
  assert.deepEqual(itemsIn([], box, 1), []);
});

// ------------------------------------------------------------------ vertices

test("vertexAt: the nearest vertex within reach, or -1", () => {
  const points = [[0, 0], [10, 0], [10, 10]];
  assert.equal(vertexAt(points, 9.8, 0.1, 1), 1);
  assert.equal(vertexAt(points, 5, 5, 1), -1);
  assert.equal(vertexAt(points, 10, 9.2, 1), 2);
  assert.equal(vertexAt([[0, 0], [1, 0]], 0.7, 0, 2), 1);   // both in reach: the nearer
  assert.equal(vertexAt([[0, 0]], 1, 0, 1), 0);             // reach is inclusive
  assert.equal(vertexAt([], 0, 0, 5), -1);
});

test("insertAt: after the start of the nearest segment, open and closed", () => {
  const points = [[0, 0], [10, 0], [10, 10]];
  assert.equal(insertAt(points, 5, 1), 1);
  assert.equal(insertAt(points, 11, 6), 2);
  // (3, 6): open, the nearest segment is the first (6 away); closed, the way back along the diagonal is 2.1 away
  assert.equal(insertAt(points, 3, 6), 1);
  assert.equal(insertAt(points, 3, 6, true), 3);
});

// ------------------------------------------------------------------ units and scale

test("BUILTIN_UNITS and unitTable", () => {
  assert.deepEqual(BUILTIN_UNITS.map((u) => u.id), ["km", "mi", "m", "ft"]);
  const table = unitTable();
  assert.equal(table.km.km, 1);
  assert.equal(table.mi.km, 1.609344);
  assert.equal(table.m.km, 0.001);
  assert.equal(table.ft.km, 0.0003048);
  assert.equal(Object.keys(table).length, 4);
});

test("unitTable: a world's own units are added by id", () => {
  const table = unitTable({ units: [{ id: "unit-a", name: "Unit A", km: 2 }, { id: "unit-b", name: "Unit B", km: 0.5 }] });
  assert.equal(table["unit-a"].km, 2);
  assert.equal(table["unit-b"].name, "Unit B");
  assert.equal(Object.keys(table).length, 6);
  assert.equal(table.km.km, 1);
  const again = unitTable({ units: [{ id: "km", name: "Unit A", km: 3 }] });   // the same id replaces
  assert.equal(again.km.km, 3);
  assert.equal(Object.keys(again).length, 4);
  assert.equal(unitTable({}).mi.km, 1.609344);
});

test("cellsToDistance", () => {
  const scale = { cells: 5, distance: 25, unit: "km" };
  assert.equal(cellsToDistance(10, scale), 50);
  assert.equal(cellsToDistance(2.5, scale), 12.5);
  assert.equal(cellsToDistance(0, scale), 0);
  assert.equal(cellsToDistance(10, null), null);
  assert.equal(cellsToDistance(10, undefined), null);
  assert.equal(cellsToDistance(10, { cells: 0, distance: 25, unit: "km" }), null);
  assert.equal(cellsToDistance(10, { cells: 5, distance: 0, unit: "km" }), null);
  assert.equal(cellsToDistance(10, { cells: 5, distance: -3, unit: "km" }), null);
  assert.equal(cellsToDistance(10, { cells: "x", distance: 3, unit: "km" }), null);
});

test("convert: between units, null for an unknown one", () => {
  const units = unitTable({ units: [{ id: "unit-a", name: "Unit A", km: 2 }] });
  near(convert(1, "mi", "km", units), 1.609344);
  near(convert(1000, "m", "km", units), 1);
  near(convert(1, "km", "m", units), 1000);
  near(convert(1, "ft", "m", units), 0.3048);
  near(convert(3, "unit-a", "km", units), 6);
  near(convert(1, "km", "unit-a", units), 0.5);
  assert.equal(convert(5, "km", "km", units), 5);
  assert.equal(convert(1, "nope", "km", units), null);
  assert.equal(convert(1, "km", "nope", units), null);
});

test("scaleFor: cells rounded to 3 places, null for non-positive", () => {
  assert.deepEqual(scaleFor(10.12345, 25, "km"), { cells: 10.123, distance: 25, unit: "km" });
  assert.deepEqual(scaleFor(4, 2.5, "mi"), { cells: 4, distance: 2.5, unit: "mi" });
  assert.equal(scaleFor(0, 5, "km"), null);
  assert.equal(scaleFor(-2, 5, "km"), null);
  assert.equal(scaleFor(5, 0, "km"), null);
  assert.equal(scaleFor(5, -1, "km"), null);
  assert.equal(scaleFor(NaN, 5, "km"), null);
});

test("formatNumber: 0 places from 100, 1 from 10, else 2; no trailing zeros", () => {
  assert.equal(formatNumber(150.4), "150");
  assert.equal(formatNumber(100), "100");
  assert.equal(formatNumber(12.46), "12.5");
  assert.equal(formatNumber(10), "10");
  assert.equal(formatNumber(3), "3");
  assert.equal(formatNumber(2.504), "2.5");
  assert.equal(formatNumber(2.5), "2.5");
  assert.equal(formatNumber(0.25), "0.25");
  assert.equal(formatNumber(1.999), "2");
  assert.equal(formatNumber(0), "0");
  assert.equal(formatNumber(-12.46), "-12.5");
  assert.equal(formatNumber(NaN), "");
  assert.equal(formatNumber(Infinity), "");
});

// ------------------------------------------------------------------ travel

test("travelTime: with unit conversion", () => {
  const units = unitTable({ units: [{ id: "unit-a", name: "Unit A", km: 2 }] });
  const a = travelTime(90, "km", { name: "Mode A", unit: "km", distance: 30, per: "day" }, units);
  assert.deepEqual(a, { amount: 3, per: "day" });
  // 10 miles = 16.09344 km, at 20 km a day
  const b = travelTime(10, "mi", { name: "Mode B", unit: "km", distance: 20, per: "day" }, units);
  near(b.amount, 0.804672);
  assert.equal(b.per, "day");
  // 10 of Unit A = 20 km, at 4 km an hour
  assert.deepEqual(travelTime(10, "unit-a", { name: "Mode C", unit: "km", distance: 4, per: "hour" }, units), { amount: 5, per: "hour" });
  // the per defaults to a day
  assert.equal(travelTime(8, "km", { name: "Mode D", unit: "km", distance: 4 }, units).per, "day");
});

test("travelTime: null when the units can't be compared or the mode has no distance", () => {
  const units = unitTable();
  assert.equal(travelTime(10, "nope", { name: "Mode A", unit: "km", distance: 5, per: "day" }, units), null);
  assert.equal(travelTime(10, "km", { name: "Mode A", unit: "nope", distance: 5, per: "day" }, units), null);
  assert.equal(travelTime(10, "km", { name: "Mode A", unit: "km", distance: 0, per: "day" }, units), null);
  assert.equal(travelTime(10, "km", { name: "Mode A", unit: "km", distance: -5, per: "day" }, units), null);
});

test("formatTime: days", () => {
  assert.equal(formatTime({ amount: 1, per: "day" }), "1 day");
  assert.equal(formatTime({ amount: 2.5, per: "day" }), "2.5 days");
  assert.equal(formatTime({ amount: 3, per: "day" }), "3 days");
  assert.equal(formatTime({ amount: 0.4, per: "day" }), "0.4 days");
  assert.equal(formatTime({ amount: 12.46, per: "day" }), "12.5 days");
});

test("formatTime: hours, minutes, and under a minute", () => {
  assert.equal(formatTime({ amount: 1, per: "hour" }), "1 hour");
  assert.equal(formatTime({ amount: 3, per: "hour" }), "3 hours");
  assert.equal(formatTime({ amount: 2.5, per: "hour" }), "2.5 hours");
  assert.equal(formatTime({ amount: 0.5, per: "hour" }), "30 minutes");
  assert.equal(formatTime({ amount: 0.25, per: "hour" }), "15 minutes");
  assert.equal(formatTime({ amount: 0.01, per: "hour" }), "less than a minute");
  assert.equal(formatTime({ amount: 0, per: "hour" }), "less than a minute");
});

// These three read badly once ("1 minutes", "60 minutes", "1 days"); fixed in Phase 5.
test("formatTime: singular and rounding at the edges", () => {
  assert.equal(formatTime({ amount: 1 / 60, per: "hour" }), "1 minute");
  assert.equal(formatTime({ amount: 0.995, per: "hour" }), "1 hour");
  assert.equal(formatTime({ amount: 0.999, per: "day" }), "1 day");
});

test("describeLength: no scale", () => {
  assert.deepEqual(describeLength(36, null), { text: "36 cells", distance: null, times: [] });
  assert.deepEqual(describeLength(1, undefined), { text: "1 cell", distance: null, times: [] });
  assert.equal(describeLength(2.5, null).text, "2.5 cells");
  assert.equal(describeLength(0, null).text, "0 cells");
  // modes mean nothing without a scale
  const travel = { modes: [{ name: "Mode A", unit: "km", distance: 30, per: "day" }] };
  assert.deepEqual(describeLength(36, null, travel).times, []);
});

test("describeLength: with a scale", () => {
  const scale = { cells: 12, distance: 30, unit: "km" };   // 36 cells = 90 km
  const out = describeLength(36, scale);
  assert.equal(out.text, "36 cells · 90 km");
  assert.equal(out.distance, 90);
  assert.deepEqual(out.times, []);
  assert.equal(describeLength(1, { cells: 1, distance: 10, unit: "mi" }).text, "1 cell · 10 mi");
  assert.equal(describeLength(2.5, { cells: 1, distance: 10, unit: "mi" }).text, "2.5 cells · 25 mi");
});

test("describeLength: a time for each comparable mode, in order", () => {
  const scale = { cells: 12, distance: 30, unit: "km" };   // 36 cells = 90 km
  const travel = {
    units: [{ id: "unit-a", name: "Unit A", km: 2 }],
    modes: [
      { name: "Mode A", unit: "km", distance: 30, per: "day" },       // 3 days
      { name: "Mode B", unit: "nope", distance: 5, per: "day" },      // can't compare: left out
      { name: "Mode C", unit: "unit-a", distance: 15, per: "hour" },  // 45 of Unit A = 3 hours
      { name: "Mode D", unit: "km", distance: 0, per: "day" },        // no distance: left out
      { name: "Mode E", unit: "km", distance: 180, per: "hour" },     // 0.5 hour = 30 minutes
    ],
  };
  const out = describeLength(36, scale, travel);
  assert.deepEqual(out.times, [
    { mode: "Mode A", text: "3 days" },
    { mode: "Mode C", text: "3 hours" },
    { mode: "Mode E", text: "30 minutes" },
  ]);
  assert.equal(out.text, "36 cells · 90 km");
});

test("describeLength: a scale in miles against a mode in kilometres", () => {
  const scale = { cells: 1, distance: 10, unit: "mi" };   // one cell is 10 miles
  const travel = { modes: [{ name: "Mode A", unit: "km", distance: 20, per: "day" }] };
  // 1 cell = 10 mi = 16.09344 km = 0.804672 days -> "0.8 days"
  assert.deepEqual(describeLength(1, scale, travel).times, [{ mode: "Mode A", text: "0.8 days" }]);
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
