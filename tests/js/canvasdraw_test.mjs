// Drawing's arithmetic (kinds/canvasdraw.js, §25 P6), run by tests/test_canvas_js.py
// under Node. Prints "ok" when every check passes.
import assert from "node:assert/strict";
import { simplify, reduce, smoothPath, constrain, MAX_POINTS } from "../../app/static/js/kinds/canvasdraw.js";

// Points on a straight line simplify to its two ends; a corner is kept.
{
  const line = Array.from({ length: 50 }, (_, i) => [i, i * 2]);
  assert.deepEqual(simplify(line, 0.5), [[0, 0], [49, 98]]);
  const corner = [[0, 0], [5, 0], [10, 0], [10, 5], [10, 10]];
  assert.deepEqual(simplify(corner, 0.5), [[0, 0], [10, 0], [10, 10]]);
}

// Saved points are whole, without repeats, and never more than the limit.
{
  assert.deepEqual(reduce([[0.4, 0.4], [0.2, 0.1], [3.6, 0]]), [[0, 0], [4, 0]]);
  const wiggle = Array.from({ length: 5000 }, (_, i) => [i, (i % 2) * 40]);
  const out = reduce(wiggle);
  assert.equal(out.length, MAX_POINTS);  // too many corners: sampled, not flattened
  assert.deepEqual(out[0], [0, 0]);
  assert.deepEqual(out[out.length - 1], [4999, 40]);
  assert.deepEqual(reduce([]), [[0, 0]]);
}

// A smooth path: a dot, a segment, and curves through midpoints.
{
  assert.match(smoothPath([[3, 4]]), /^M3 4l/);
  assert.equal(smoothPath([[0, 0], [10, 0]]), "M0 0L10 0");
  assert.equal(smoothPath([[0, 0], [10, 0], [10, 10]]), "M0 0Q10 0 10 5L10 10");
}

// Shift keeps a rectangle square and a line at 45 degrees.
{
  assert.deepEqual(constrain("rect", [0, 0], [30, -10]), [30, -30]);
  assert.deepEqual(constrain("line", [0, 0], [100, 8]), [100, 0]);
  const [x, y] = constrain("arrow", [0, 0], [50, 45]);
  assert.equal(x, y);
}
console.log("ok");
