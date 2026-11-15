// Map painting tools (map/tools.js), undo (map/undo.js) and the model's editing methods
// (map/model.js) under Node, run by tests/test_map_js.py. Prints "ok" last when every
// check passes; a line starting "KNOWN:" before it marks a suspected bug that is
// recorded but doesn't fail. Expected values are worked out by hand, not taken from the code.
import assert from "node:assert/strict";
import {
  lineCells, isCorner, pixelPerfect, tipSpans, rectSpans, ellipseSpans, floodSpans, scatterAt, MAX_BRUSH,
} from "../../app/static/js/map/tools.js";
import { Recorder, changesBytes, applyChanges, UndoStack, UNDO_BYTES } from "../../app/static/js/map/undo.js";
import { MapModel, PLANE_LAYERS } from "../../app/static/js/map/model.js";
import { CELLS } from "../../app/static/js/map/format.js";

let count = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const known = (what, fn) => {
  try { fn(); } catch { console.log(`KNOWN: ${what}`); }
};

const key = (x, y) => `${x},${y}`;
// Every cell of a list of spans ({ y or dy, x0, x1 }), as "x,y" strings; throws on a repeat.
function cellsOf(spans, rowKey = "y") {
  const set = new Set();
  for (const span of spans) {
    for (let x = span.x0; x <= span.x1; x += 1) {
      const k = key(x, span[rowKey]);
      assert.ok(!set.has(k), `cell ${k} appears twice`);
      set.add(k);
    }
  }
  return set;
}
// -0 (from `-lead` with a lead of 0) is the same cell as 0; deepEqual tells them apart.
const plain = (spans) => spans.map((span) => Object.fromEntries(Object.entries(span).map(([k, v]) => [k, v + 0])));
const near4 = (x, y) => [[x - 1, y], [x + 1, y], [x, y - 1], [x, y + 1]];

// ---------------------------------------------------------------- lineCells

test("lineCells: straight and diagonal lines", () => {
  assert.deepEqual(lineCells(0, 0, 3, 0), [[0, 0], [1, 0], [2, 0], [3, 0]]);
  assert.deepEqual(lineCells(3, 0, 0, 0), [[3, 0], [2, 0], [1, 0], [0, 0]]);
  assert.deepEqual(lineCells(2, 1, 2, 4), [[2, 1], [2, 2], [2, 3], [2, 4]]);
  assert.deepEqual(lineCells(2, 4, 2, 1), [[2, 4], [2, 3], [2, 2], [2, 1]]);
  assert.deepEqual(lineCells(0, 0, 3, 3), [[0, 0], [1, 1], [2, 2], [3, 3]]);
  assert.deepEqual(lineCells(3, 0, 0, 3), [[3, 0], [2, 1], [1, 2], [0, 3]]);
  assert.deepEqual(lineCells(3, 3, 0, 0), [[3, 3], [2, 2], [1, 1], [0, 0]]);
  assert.deepEqual(lineCells(0, 3, 3, 0), [[0, 3], [1, 2], [2, 1], [3, 0]]);
  assert.deepEqual(lineCells(4, 4, 4, 4), [[4, 4]]);
});

test("lineCells: a shallow and a steep line", () => {
  // Rise 1 over 4: the step up comes in the middle.
  assert.deepEqual(lineCells(0, 0, 4, 1), [[0, 0], [1, 0], [2, 1], [3, 1], [4, 1]]);
  assert.deepEqual(lineCells(0, 0, 1, 4), [[0, 0], [0, 1], [1, 2], [1, 3], [1, 4]]);
});

test("lineCells: ends, 8-connection and length in every direction", () => {
  for (const [dx, dy] of [[5, 2], [-5, 2], [5, -2], [-5, -2], [2, 5], [-2, 5], [2, -5], [-2, -5], [7, 7], [-7, 7], [0, 6], [6, 0], [1, 9], [9, 1]]) {
    const cells = lineCells(10, 10, 10 + dx, 10 + dy);
    assert.deepEqual(cells[0], [10, 10]);
    assert.deepEqual(cells.at(-1), [10 + dx, 10 + dy]);
    // One cell per step along the longer side, plus the start.
    assert.equal(cells.length, Math.max(Math.abs(dx), Math.abs(dy)) + 1);
    for (let i = 1; i < cells.length; i += 1) {
      assert.ok(Math.abs(cells[i][0] - cells[i - 1][0]) <= 1 && Math.abs(cells[i][1] - cells[i - 1][1]) <= 1);
      assert.ok(cells[i][0] !== cells[i - 1][0] || cells[i][1] !== cells[i - 1][1]);
    }
    assert.equal(lineCells(10 + dx, 10 + dy, 10, 10).length, cells.length);
  }
});

// ------------------------------------------------------ isCorner, pixelPerfect

test("isCorner", () => {
  assert.equal(isCorner([0, 0], [1, 0], [1, 1]), true);
  assert.equal(isCorner([0, 0], [0, 1], [1, 1]), true);
  assert.equal(isCorner([2, 2], [1, 2], [1, 1]), true);
  assert.equal(isCorner([0, 0], [1, 0], [2, 0]), false);   // straight
  assert.equal(isCorner([0, 0], [1, 1], [2, 2]), false);   // diagonal
  assert.equal(isCorner([0, 0], [1, 0], [0, 0]), false);   // doubles back
});

test("pixelPerfect", () => {
  assert.deepEqual(pixelPerfect([[0, 0], [1, 0], [1, 1]]), [[0, 0], [1, 1]]);
  assert.deepEqual(pixelPerfect([[0, 0], [1, 0], [2, 0], [3, 0]]), [[0, 0], [1, 0], [2, 0], [3, 0]]);
  assert.deepEqual(pixelPerfect([[0, 0], [1, 1], [2, 2]]), [[0, 0], [1, 1], [2, 2]]);
  // A staircase of L's keeps a diagonal one cell wide.
  assert.deepEqual(pixelPerfect([[0, 0], [1, 0], [1, 1], [2, 1], [2, 2]]), [[0, 0], [1, 1], [2, 2]]);
  assert.deepEqual(pixelPerfect([]), []);
  assert.deepEqual(pixelPerfect([[3, 3]]), [[3, 3]]);
  assert.deepEqual(pixelPerfect([[3, 3], [3, 4]]), [[3, 3], [3, 4]]);
});

// ----------------------------------------------------------------- tipSpans

test("tipSpans: square tips", () => {
  assert.deepEqual(plain(tipSpans(1)), [{ dy: 0, x0: 0, x1: 0 }]);
  assert.deepEqual(plain(tipSpans(2)), [{ dy: -1, x0: -1, x1: 0 }, { dy: 0, x0: -1, x1: 0 }]);
  assert.deepEqual(plain(tipSpans(3)), [-1, 0, 1].map((dy) => ({ dy, x0: -1, x1: 1 })));
  assert.deepEqual(plain(tipSpans(4)), [-2, -1, 0, 1].map((dy) => ({ dy, x0: -2, x1: 1 })));
  for (const size of [1, 2, 3, 4, 64]) assert.equal(cellsOf(tipSpans(size), "dy").size, size * size);
  assert.equal(MAX_BRUSH, 64);
});

test("tipSpans: round tips", () => {
  assert.equal(cellsOf(tipSpans(1, true), "dy").size, 1);
  assert.equal(cellsOf(tipSpans(2, true), "dy").size, 4);
  assert.equal(cellsOf(tipSpans(4, true), "dy").size, 12);
  assert.equal(cellsOf(tipSpans(5, true), "dy").size, 21);
  // Size 4: rows of 2, 4, 4, 2 cells, the pointer's cell being the third column.
  assert.deepEqual(plain(tipSpans(4, true)), [
    { dy: -2, x0: -1, x1: 0 }, { dy: -1, x0: -2, x1: 1 }, { dy: 0, x0: -2, x1: 1 }, { dy: 1, x0: -1, x1: 0 },
  ]);
  for (const size of [1, 2, 3, 4, 5, 6, 7, 8, 11, 16, 33, 64]) {
    const spans = tipSpans(size, true);
    // The tip's middle sits at offset (size - 1) / 2 - floor(size / 2): 0, or -0.5 for even sizes.
    const middle = (size - 1) / 2 - Math.floor(size / 2);
    spans.forEach((span, i) => {
      assert.equal(span.x0 + span.x1, 2 * middle, `size ${size} row ${i} is not left-right symmetric`);
      const mirror = spans[spans.length - 1 - i];
      assert.equal(mirror.x0, span.x0);
      assert.equal(mirror.x1, span.x1);
      assert.equal(span.dy + mirror.dy, 2 * middle);
    });
  }
});

test("tipSpans: a round size 3 is a plus of 5 cells", () => {
  // Found by this test: a circle of radius 1.5 took in the corners (1.41), making a square.
  assert.equal(cellsOf(tipSpans(3, true), "dy").size, 5);
});

test("tipSpans: cached", () => {
  assert.equal(tipSpans(7), tipSpans(7));
  assert.equal(tipSpans(7, true), tipSpans(7, true));
  assert.notEqual(tipSpans(7), tipSpans(7, true));
});

// ---------------------------------------------------------------- rectSpans

test("rectSpans: filled", () => {
  assert.deepEqual(rectSpans(1, 1, 3, 2, true), [{ y: 1, x0: 1, x1: 3 }, { y: 2, x0: 1, x1: 3 }]);
  // Corners in any order.
  for (const [ax, ay, bx, by] of [[3, 2, 1, 1], [1, 2, 3, 1], [3, 1, 1, 2]]) {
    assert.deepEqual(rectSpans(ax, ay, bx, by, true), rectSpans(1, 1, 3, 2, true));
    assert.deepEqual(rectSpans(ax, ay, bx, by, false), rectSpans(1, 1, 3, 2, false));
  }
});

test("rectSpans: outline", () => {
  assert.deepEqual(rectSpans(0, 0, 3, 3), [
    { y: 0, x0: 0, x1: 3 },
    { y: 1, x0: 0, x1: 0 }, { y: 1, x0: 3, x1: 3 },
    { y: 2, x0: 0, x1: 0 }, { y: 2, x0: 3, x1: 3 },
    { y: 3, x0: 0, x1: 3 },
  ]);
  for (let w = 2; w <= 7; w += 1) {
    for (let h = 2; h <= 7; h += 1) {
      const set = cellsOf(rectSpans(5, 5, 5 + w - 1, 5 + h - 1));
      assert.equal(set.size, 2 * (w + h) - 4, `${w} x ${h}`);
      // Every cell is on the border of the box.
      for (const k of set) {
        const [x, y] = k.split(",").map(Number);
        assert.ok(x === 5 || x === 4 + w || y === 5 || y === 4 + h);
      }
    }
  }
});

test("rectSpans: one cell wide or high", () => {
  assert.equal(cellsOf(rectSpans(2, 0, 2, 3)).size, 4);
  assert.equal(cellsOf(rectSpans(0, 4, 5, 4)).size, 6);
  assert.equal(cellsOf(rectSpans(7, 7, 7, 7)).size, 1);
  assert.deepEqual(rectSpans(2, 0, 2, 1), [{ y: 0, x0: 2, x1: 2 }, { y: 1, x0: 2, x1: 2 }]);
  assert.equal(cellsOf(rectSpans(0, 0, 1, 5)).size, 12);   // 2 wide: every cell is on the border
});

// ------------------------------------------------------------- ellipseSpans

function checkEllipse(ax, ay, bx, by) {
  const x0 = Math.min(ax, bx), x1 = Math.max(ax, bx), y0 = Math.min(ay, by), y1 = Math.max(ay, by);
  const label = `${x1 - x0 + 1} x ${y1 - y0 + 1} at ${x0},${y0}`;
  const filled = cellsOf(ellipseSpans(ax, ay, bx, by, true));
  const outline = cellsOf(ellipseSpans(ax, ay, bx, by, false));
  const has = (set, x, y) => set.has(key(x, y));
  let left = false, right = false, top = false, bottom = false;
  for (const k of filled) {
    const [x, y] = k.split(",").map(Number);
    assert.ok(x >= x0 && x <= x1 && y >= y0 && y <= y1, `${label}: ${k} outside the box`);
    assert.ok(has(filled, x0 + x1 - x, y), `${label}: ${k} has no left-right mirror`);
    assert.ok(has(filled, x, y0 + y1 - y), `${label}: ${k} has no top-bottom mirror`);
    left ||= x === x0; right ||= x === x1; top ||= y === y0; bottom ||= y === y1;
  }
  const missed = [["left", left], ["right", right], ["top", top], ["bottom", bottom]].filter(([, hit]) => !hit).map(([side]) => side);
  for (const k of outline) assert.ok(filled.has(k), `${label}: outline cell ${k} not filled`);
  for (const k of filled) {
    const [x, y] = k.split(",").map(Number);
    const exposed = near4(x, y).some(([nx, ny]) => !has(filled, nx, ny));
    assert.equal(outline.has(k), exposed, `${label}: ${k} ${exposed ? "is" : "is not"} on the edge but ${outline.has(k) ? "is" : "is not"} outlined`);
  }
  return missed;   // the sides of the box the filled shape doesn't reach
}

test("ellipseSpans: filled and outline rules on several boxes", () => {
  for (const [w, h] of [[5, 5], [8, 5], [16, 9], [3, 12], [2, 2], [2, 7], [10, 10], [31, 17]]) {
    assert.deepEqual(checkEllipse(0, 0, w - 1, h - 1), [], `${w} x ${h}`);
    assert.deepEqual(checkEllipse(10 + w - 1, 20 + h - 1, 10, 20), [], `${w} x ${h}`);   // corners the other way round
  }
});

test("ellipseSpans: every small box", () => {
  const short = [];
  for (let w = 1; w <= 14; w += 1) {
    for (let h = 1; h <= 14; h += 1) {
      const missed = checkEllipse(3, 4, 3 + w - 1, 4 + h - 1);
      if (missed.length) short.push(`${w}x${h}:${missed.join("+")}`);
    }
  }
  // Found by this test: boxes 2 high and 8 or more wide missed their sides.
  assert.deepEqual(short, [], `doesn't touch every side of its box: ${short.join(" ")}`);
});

test("ellipseSpans: a box one cell wide or high is all filled", () => {
  for (const [w, h] of [[1, 1], [1, 6], [6, 1], [1, 2], [2, 1]]) {
    for (const filled of [true, false]) {
      assert.equal(cellsOf(ellipseSpans(0, 0, w - 1, h - 1, filled)).size, w * h, `${w} x ${h} filled=${filled}`);
    }
  }
});

// ---------------------------------------------------------------- floodSpans

function plane(rows, stride = rows[0].length) {
  const out = new Uint8Array(stride * rows.length);
  rows.forEach((row, y) => [...row].forEach((c, x) => { out[y * stride + x] = Number(c); }));
  return out;
}
function spanCells(result, stride) {
  const seen = new Set();
  for (let i = 0; i < result.spans.length; i += 3) {
    for (let x = result.spans[i + 1]; x <= result.spans[i + 2]; x += 1) {
      const k = key(x, result.spans[i]);
      assert.ok(!seen.has(k), `cell ${k} in two spans`);
      seen.add(k);
    }
  }
  assert.equal(seen.size, result.cells);
  return seen;
}

test("floodSpans: a bounded region", () => {
  const p = plane(["11111", "10001", "10201", "10001", "11111"]);
  const r = floodSpans(p, 5, 5, 5, 1, 1);
  assert.equal(r.cells, 8);   // the ring of 0s around the single 2
  const cells = spanCells(r, 5);
  for (const [x, y] of [[1, 1], [2, 1], [3, 1], [1, 2], [3, 2], [1, 3], [2, 3], [3, 3]]) assert.ok(cells.has(key(x, y)));
  assert.ok(!cells.has(key(2, 2)));
  // The filled cells are marked in the plane, the rest left alone.
  assert.equal(p[1 * 5 + 1], 255);
  assert.equal(p[2 * 5 + 2], 2);
  assert.equal(p[0], 1);
});

test("floodSpans: a diagonal gap does not leak", () => {
  const p = plane(["01", "10"]);
  const r = floodSpans(p, 2, 2, 2, 0, 0);
  assert.equal(r.cells, 1);
  assert.deepEqual([...r.spans], [0, 0, 0]);
  const q = plane(["0110", "1001", "1001", "0110"]);   // a ring of 1s with 0s inside and 0s at the corners
  assert.equal(floodSpans(q, 4, 4, 4, 1, 1).cells, 4);
  assert.equal(floodSpans(q, 4, 4, 4, 0, 0).cells, 1);
});

test("floodSpans: stops at the width and height, not the stride", () => {
  const stride = 8, width = 5, height = 3;
  const p = new Uint8Array(stride * 4);   // one spare row too
  const r = floodSpans(p, stride, width, height, 0, 0);
  assert.equal(r.cells, 15);
  for (let y = 0; y < 4; y += 1) {
    for (let x = 0; x < stride; x += 1) assert.equal(p[y * stride + x], y < height && x < width ? 255 : 0, `${x},${y}`);
  }
  spanCells(r, stride);
});

test("floodSpans: outside the map, nothing", () => {
  const p = new Uint8Array(16);
  for (const [x, y] of [[-1, 0], [0, -1], [4, 0], [0, 4], [9, 9]]) {
    const r = floodSpans(p, 4, 4, 4, x, y);
    assert.equal(r.cells, 0);
    assert.equal(r.spans.length, 0);
  }
  assert.ok(p.every((v) => v === 0));
});

test("floodSpans: target 255", () => {
  const p = new Uint8Array(6 * 4).fill(255);
  p[7] = 3;
  const r = floodSpans(p, 6, 6, 4, 0, 0);
  assert.equal(r.cells, 23);
  assert.equal(spanCells(r, 6).size, 23);
  assert.equal(p[7], 3);
  assert.equal(p[0], 254);   // marked with something that isn't the target
});

test("floodSpans: a snake of 1 cell width and a large open plane", () => {
  const rows = ["000000", "111110", "000000", "011111", "000000"];
  const p = plane(rows);
  const r = floodSpans(p, 6, 6, 5, 0, 0);
  assert.equal(r.cells, 20);   // rows 0, 2 and 4 whole (18), plus (5,1) and (0,3)
  const started = performance.now();
  const big = new Uint8Array(1000 * 1000);
  const result = floodSpans(big, 1000, 1000, 1000, 500, 500);
  const took = performance.now() - started;
  assert.equal(result.cells, 1_000_000);
  assert.equal(spanCells({ spans: result.spans, cells: result.cells }, 1000).size, 1_000_000);
  console.log(`note: flood fill of 1,000,000 cells took ${Math.round(took)} ms`);
});

// ---------------------------------------------------------------- scatterAt

test("scatterAt", () => {
  for (let gx = -3; gx < 4; gx += 1) {
    for (let gy = -3; gy < 4; gy += 1) {
      assert.deepEqual(scatterAt(gx, gy, 8, 0.5, 11), scatterAt(gx, gy, 8, 0.5, 11));
      assert.equal(scatterAt(gx, gy, 8, 0, 11), null);
      assert.notEqual(scatterAt(gx, gy, 8, 1, 11), null);
    }
  }
  let stamped = 0, differ = 0;
  for (const spacing of [1, 5, 8, 16]) {
    for (let gx = 0; gx < 100; gx += 1) {
      for (let gy = 0; gy < 100; gy += 1) {
        const at = scatterAt(gx, gy, spacing, 0.5, 3);
        if (!at) continue;
        assert.ok(at.x >= gx * spacing && at.x < (gx + 1) * spacing, `x ${at.x} out of square ${gx}`);
        assert.ok(at.y >= gy * spacing && at.y < (gy + 1) * spacing, `y ${at.y} out of square ${gy}`);
        assert.equal(typeof at.flip, "boolean");
        if (spacing === 8) stamped += 1;
      }
    }
  }
  assert.ok(stamped >= 4000 && stamped <= 6000, `${stamped} of 10000 squares stamped`);
  for (let gx = 0; gx < 100; gx += 1) {
    for (let gy = 0; gy < 100; gy += 1) {
      if (JSON.stringify(scatterAt(gx, gy, 8, 0.5, 3)) !== JSON.stringify(scatterAt(gx, gy, 8, 0.5, 4))) differ += 1;
    }
  }
  assert.ok(differ > 1000, `another seed changed only ${differ} squares`);
});

// ------------------------------------------------- Recorder, MapModel, undo

function strokeModel() {
  const m = new MapModel({ width: 200, height: 130 });
  const recorder = new Recorder(m);
  m.recorder = recorder;
  return { m, recorder };
}

test("Recorder: sparse changes, and only chunks that changed", () => {
  const { m, recorder } = strokeModel();
  m.set("terrain", 5, 5, 3);
  m.set("terrain", 5, 5, 4);   // changed twice
  m.set("terrain", 10, 10, 2);
  m.set("terrain", 70, 5, 1);   // chunk 1
  m.set("terrain", 130, 20, 9);   // chunk 2, set and set back
  m.set("terrain", 130, 20, 0);
  const changes = recorder.finish();
  assert.equal(changes.length, 2);
  const first = changes.find((c) => c.chunk === 0);
  assert.equal(first.plane, "terrain");
  assert.deepEqual([...first.index], [5 * 64 + 5, 10 * 64 + 10]);
  assert.deepEqual([...first.old], [0, 0]);
  assert.deepEqual([...first.now], [4, 2]);
  const second = changes.find((c) => c.chunk === 1);
  assert.deepEqual([...second.index], [5 * 64 + 6]);
  assert.deepEqual([...second.now], [1]);
  assert.equal(changes.some((c) => c.chunk === 2), false);
  // The cell's value before: the first one, however often it changed since.
  assert.equal(recorder.valueBefore("terrain", 5, 5), 0);
  assert.equal(recorder.valueBefore("terrain", 130, 20), 0);
  assert.equal(recorder.valueBefore("terrain", 6, 6), 0);   // in a recorded chunk, untouched
  assert.equal(recorder.valueBefore("terrain", 199, 129), 0);   // in no recorded chunk
  assert.equal(recorder.valueBefore("terrain", -1, 0), 0);
  assert.equal(recorder.valueBefore("terrain", 200, 0), 0);
});

test("Recorder: a cell that was set before the stroke keeps that value in valueBefore", () => {
  const m = new MapModel({ width: 200, height: 130 });
  m.set("terrain", 3, 3, 7);
  const recorder = new Recorder(m);
  m.recorder = recorder;
  m.set("terrain", 3, 3, 8);
  m.set("terrain", 3, 3, 9);
  assert.equal(recorder.valueBefore("terrain", 3, 3), 7);
  const [change] = recorder.finish();
  assert.deepEqual([...change.old], [7]);
  assert.deepEqual([...change.now], [9]);
});

test("Recorder: whole-chunk form when most of a chunk changed", () => {
  const { m, recorder } = strokeModel();
  for (let y = 0; y < 60; y += 1) m.fillRow("terrain", y, 0, 63, 5);   // 3840 of 4096 cells
  m.set("terrain", 100, 100, 2);   // one cell in another chunk: sparse
  const changes = recorder.finish();
  const whole = changes.find((c) => c.chunk === 0);
  assert.equal(whole.index, null);
  assert.equal(whole.old.length, CELLS);
  assert.equal(whole.now.length, CELLS);
  assert.equal(whole.old[0], 0);
  assert.equal(whole.now[0], 5);
  assert.equal(whole.now[60 * 64], 0);   // the rows not painted
  const sparse = changes.find((c) => c.chunk !== 0);
  assert.equal(sparse.index.length, 1);
  assert.equal(sparse.old.length, 1);
  assert.equal(sparse.now.length, 1);
  assert.ok(changesBytes(changes) > 2 * CELLS);
  assert.equal(changesBytes([]), 0);
  // Just under the point where the list stops being smaller: 2047 cells is a list, 2048 the whole chunk.
  for (const [cells, expectWhole] of [[2047, false], [2048, true]]) {
    const t = strokeModel();
    for (let i = 0; i < cells; i += 1) t.m.set("terrain", i & 63, i >> 6, 1);
    const [change] = t.recorder.finish();
    assert.equal(change.index === null, expectWhole, `${cells} cells`);
  }
});

test("Recorder: rows across chunks, clipped to the map's width", () => {
  const { m, recorder } = strokeModel();
  assert.equal(m.fillRow("terrain", 10, -20, 500, 6), 200);
  assert.equal(m.fillRow("terrain", 11, 190, 199, 6), 10);
  assert.equal(m.fillRow("terrain", 12, 300, 400, 6), 0);   // beyond the width, inside the stride
  assert.equal(m.fillRow("terrain", 12, 5, 4, 6), 0);
  assert.equal(m.fillRow("terrain", -1, 0, 10, 6), 0);
  assert.equal(m.fillRow("terrain", 130, 0, 10, 6), 0);   // the padded rows below the map
  // The padded columns (200 to 255) stay empty.
  for (let x = 200; x < m.stride; x += 1) assert.equal(m.terrain[10 * m.stride + x], 0);
  assert.equal(m.terrain[10 * m.stride + 199], 6);
  assert.equal(m.terrain[10 * m.stride + 0], 6);
  assert.equal(m.terrain[12 * m.stride + 300 - 256], 0);
  const changes = recorder.finish();
  assert.deepEqual(changes.map((c) => c.chunk).sort(), [0, 1, 2, 3]);
  assert.deepEqual([...m.dirty.ground].sort(), [0, 1, 2, 3]);
  assert.equal(changes.find((c) => c.chunk === 3).index.length, 8 + 8);   // x 192..199 in rows 10 and 11
});

test("applyChanges: undo and redo restore every cell exactly", () => {
  const { m, recorder } = strokeModel();
  m.set("terrain", 1, 1, 4);
  m.set("terrain", 199, 129, 5);
  for (let y = 0; y < 64; y += 1) m.fillRow("terrain", y, 0, 63, 3);   // chunk 0 whole
  m.recorder = null;
  const before = m.terrain.slice();
  m.recorder = recorder;
  const touchedBefore = recorder.before;
  assert.ok(touchedBefore.size > 0);
  m.fillRow("terrain", 70, 60, 140, 8);
  m.set("terrain", 2, 2, 1);
  m.set("terrain", 1, 1, 6);
  m.recorder = null;
  const after = m.terrain.slice();
  const changes = recorder.finish();
  // The recorder began when its first change was made: this stroke's `before` holds the state at that time.
  m.dirty.ground = new Set();
  const places = applyChanges(m, changes, false);
  assert.ok(places.every((p) => p.x % 64 === 0 && p.y % 64 === 0));
  assert.equal(places.length, changes.length);
  assert.ok(m.dirty.ground.size === changes.length);
  assert.notDeepEqual(m.terrain, after);
  m.dirty.ground = new Set();
  applyChanges(m, changes, true);
  assert.deepEqual(m.terrain, after);
  assert.ok(m.dirty.ground.size === changes.length);
  assert.notDeepEqual(before, after);
});

test("applyChanges: back to the exact start of a stroke", () => {
  const m = new MapModel({ width: 200, height: 130 });
  for (let i = 0; i < 300; i += 1) m.set("terrain", (i * 7) % 200, (i * 13) % 130, (i % 5) + 1);
  const start = m.terrain.slice();
  const recorder = new Recorder(m);
  m.recorder = recorder;
  for (let y = 0; y < 130; y += 3) m.fillRow("terrain", y, 10, 190, 9);
  for (let i = 0; i < 200; i += 1) m.set("terrain", (i * 11) % 200, (i * 5) % 130, 2);
  m.set("terrain", 50, 50, 1);
  m.set("terrain", 50, 50, 0);
  m.recorder = null;
  const end = m.terrain.slice();
  const changes = recorder.finish();
  assert.notDeepEqual(start, end);
  applyChanges(m, changes, false);
  assert.deepEqual(m.terrain, start);
  applyChanges(m, changes, true);
  assert.deepEqual(m.terrain, end);
  applyChanges(m, changes, false);
  assert.deepEqual(m.terrain, start);
});

test("elevation and territory planes", () => {
  const m = new MapModel({ width: 200, height: 130, default_elevation: 100 });
  assert.equal(m.get("elevation", 3, 3), 100);
  assert.equal(m.territory, null);
  const startElevation = m.elevation.slice();
  const recorder = new Recorder(m);
  m.recorder = recorder;
  assert.equal(m.set("elevation", 3, 3, 100), false);   // same value: no change, no record
  assert.equal(m.set("elevation", 3, 3, 120), true);
  assert.equal(m.set("territory", 4, 4, 300), true);
  assert.equal(m.set("territory", 5, 4, 7), true);
  assert.equal(m.fillRow("territory", 6, 0, 199, 1000), 200);
  m.recorder = null;
  assert.ok(m.territory instanceof Uint16Array);
  assert.equal(m.get("territory", 4, 4), 300);
  assert.equal(m.get("territory", 100, 6), 1000);
  const changes = recorder.finish();
  const elevation = changes.find((c) => c.plane === "elevation");
  assert.deepEqual([...elevation.old], [100]);
  assert.deepEqual([...elevation.now], [120]);
  const territory = changes.filter((c) => c.plane === "territory");
  assert.equal(territory.length, 4);   // chunks 0 to 3 across the row 6
  assert.ok(territory.every((c) => c.old instanceof Uint16Array && c.now instanceof Uint16Array));
  const first = territory.find((c) => c.chunk === 0);
  assert.equal(first.index[0], 4 * 64 + 4);   // sparse: cell numbers in order, so (4, 4) is first
  assert.equal(first.now[0], 300);
  assert.equal(territory.find((c) => c.chunk === 0).index.length, 64 + 2);
  const after = m.territory.slice();
  m.dirty = { ground: new Set(), political: new Set() };
  applyChanges(m, changes, false);
  assert.deepEqual(m.elevation, startElevation);
  assert.ok(m.territory.every((v) => v === 0));
  assert.deepEqual([...m.dirty.ground], [0]);
  assert.deepEqual([...m.dirty.political].sort(), [0, 1, 2, 3]);
  applyChanges(m, changes, true);
  assert.deepEqual(m.territory, after);
  assert.equal(m.get("territory", 4, 4), 300);
  assert.deepEqual(PLANE_LAYERS, { terrain: "ground", elevation: "ground", territory: "political" });
});

test("a chunk is dirty only in its own layer", () => {
  const m = new MapModel({ width: 200, height: 130 });
  m.set("terrain", 70, 70, 1);
  m.set("territory", 140, 5, 9);
  assert.deepEqual([...m.dirty.ground], [1 * 4 + 1]);
  assert.deepEqual([...m.dirty.political], [2]);
  assert.equal(m.set("terrain", 200, 0, 1), false);   // outside the map: the padding stays empty
  assert.equal(m.set("terrain", -1, 0, 1), false);
  assert.equal(m.terrain[200], 0);
});

// ----------------------------------------------------------------- UndoStack

test("UndoStack: order", () => {
  const stack = new UndoStack();
  assert.equal(stack.canUndo, false);
  assert.equal(stack.undo(), null);
  assert.equal(stack.redo(), null);
  const [a, b, c] = ["a", "b", "c"].map((label) => ({ label, bytes: 10 }));
  stack.push(a); stack.push(b); stack.push(c);
  assert.equal(stack.bytes, 30);
  assert.equal(stack.undo(), c);
  assert.equal(stack.undo(), b);
  assert.equal(stack.canRedo, true);
  assert.equal(stack.redo(), b);
  assert.equal(stack.undo(), b);
  assert.equal(stack.undo(), a);
  assert.equal(stack.canUndo, false);
  assert.equal(stack.redo(), a);
  assert.equal(stack.redo(), b);
  assert.equal(stack.redo(), c);
  assert.equal(stack.redo(), null);
  assert.equal(UNDO_BYTES, 32 * 1024 * 1024);
});

test("UndoStack: a push after an undo drops the redo steps", () => {
  const stack = new UndoStack();
  const [a, b, c, d] = ["a", "b", "c", "d"].map((label) => ({ label, bytes: 10 }));
  stack.push(a); stack.push(b); stack.push(c);
  stack.undo(); stack.undo();
  stack.push(d);
  assert.equal(stack.canRedo, false);
  assert.equal(stack.redo(), null);
  assert.deepEqual(stack.done, [a, d]);
});

test("UndoStack: the byte budget", () => {
  const stack = new UndoStack({ maxBytes: 100 });
  const step = (label, bytes) => ({ label, bytes });
  const [a, b, c] = [step("a", 40), step("b", 40), step("c", 40)];
  stack.push(a); stack.push(b);
  assert.equal(stack.bytes, 80);
  stack.push(c);   // 120 > 100: the oldest goes
  assert.deepEqual(stack.done, [b, c]);
  assert.equal(stack.bytes, 80);
  const huge = step("huge", 500);   // alone over the budget: kept, and it takes the rest with it
  stack.push(huge);
  assert.deepEqual(stack.done, [huge]);
  assert.equal(stack.bytes, 500);
  assert.equal(stack.undo(), huge);
  assert.equal(stack.canUndo, false);
  stack.push(a);
  assert.deepEqual(stack.done, [a]);
  assert.equal(stack.bytes, 40);
});

test("UndoStack: clear", () => {
  const stack = new UndoStack();
  stack.push({ label: "a", bytes: 5 }); stack.push({ label: "b", bytes: 5 });
  stack.undo();
  stack.clear();
  assert.equal(stack.canUndo, false);
  assert.equal(stack.canRedo, false);
  assert.equal(stack.bytes, 0);
  assert.equal(stack.undo(), null);
});

// ------------------------------------------------------------ MapModel.window

test("MapModel.window and get", () => {
  const m = new MapModel({ width: 200, height: 130 });
  m.set("terrain", 0, 0, 1);
  m.set("terrain", 199, 129, 2);
  m.set("terrain", 3, 4, 7);
  // Reaching past the left and top edges: those cells read `outside`.
  const w = m.window("terrain", -2, -3, 8, 8, 9);
  for (let j = 0; j < 8; j += 1) {
    for (let i = 0; i < 8; i += 1) {
      const x = i - 2, y = j - 3;
      const want = x < 0 || y < 0 ? 9 : (x === 0 && y === 0 ? 1 : x === 3 && y === 4 ? 7 : 0);
      assert.equal(w[j * 8 + i], want, `${x},${y}`);
    }
  }
  assert.equal(m.window("terrain", -5, -5, 3, 3, 9).every((v) => v === 9), true);   // wholly outside
  assert.equal(m.window("terrain", 0, 0, 4, 5)[4 * 4 + 3], 7);   // outside defaults to 0
  assert.ok(m.window("terrain", 0, 0, 2, 2) instanceof Uint8Array);
  assert.ok(m.window("territory", 0, 0, 2, 2) instanceof Uint16Array);
  // Far past the padded stride and rows, on every side.
  const far = m.window("terrain", 190, 120, 200, 200, 4);
  assert.equal(far[9 * 200 + 9], 2);   // cell 199,129
  assert.equal(far[199 * 200 + 199], 4);   // cell 389,319
  assert.equal(far[0], 0);
  assert.equal(m.window("terrain", 600, 600, 3, 3, 4).every((v) => v === 4), true);
  // The same window on every side of the map at once.
  const all = m.window("terrain", -300, -300, 900, 900, 4);
  assert.equal(all[300 * 900 + 300], 1);
  assert.equal(all[(300 + 129) * 900 + 300 + 199], 2);
  assert.equal(all[0], 4);
  assert.equal(all[899 * 900 + 899], 4);
  assert.equal(all[300 * 900 + 299], 4);
  // get outside the map is 0, including the padding past the width.
  assert.equal(m.get("terrain", -1, 0), 0);
  assert.equal(m.get("terrain", 0, -1), 0);
  assert.equal(m.get("terrain", 200, 0), 0);
  assert.equal(m.get("terrain", 0, 130), 0);
  assert.equal(m.get("terrain", 3, 4), 7);
  assert.equal(m.get("territory", 3, 4), 0);
});

test("MapModel.window: the map's edge is its width, not the padded stride", () => {
  const m = new MapModel({ width: 200, height: 130 });
  // Columns 200 to 255 and rows 130 to 191 are storage padding, not map.
  const w = m.window("terrain", 195, 125, 10, 10, 9);
  const wrong = [];
  for (let j = 0; j < 10; j += 1) {
    for (let i = 0; i < 10; i += 1) {
      const x = 195 + i, y = 125 + j;
      if ((x >= 200 || y >= 130) && w[j * 10 + i] !== 9) wrong.push(key(x, y));
    }
  }
  // Found by this test: the padding read as map.
  assert.deepEqual(wrong, [], `read as map: ${wrong.length} cells, first ${wrong[0]}`);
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
