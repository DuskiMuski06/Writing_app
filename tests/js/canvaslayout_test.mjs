// §25 P4: snapping, aligning, distributing and arranging (kinds/canvaslayout.js).
import assert from "node:assert/strict";
import { align, arrange, bounds, changed, distribute, GRID, snapPosition } from "../../app/static/js/kinds/canvaslayout.js";

const box = (id, x, y, w = 100, h = 40) => ({ id, x, y, w, h });

// --- snapping ---
{
  const me = box("m", 0, 0);
  assert.deepEqual(snapPosition(me, 37, 13, [], { grid: true }), { x: 48, y: 24, guides: [] });
  assert.deepEqual(snapPosition(me, 37, 13, []), { x: 37, y: 13, guides: [] });  // nothing on: as it is
  const other = box("o", 200, 300, 80, 60);
  // My left edge 4 away from its left edge: snaps there; y too far: stays.
  assert.deepEqual(snapPosition(me, 196, 100, [other], { items: true }), { x: 200, y: 100, guides: [{ axis: "x", at: 200 }] });
  // My middle onto its middle (y: 330 - 20 = 310).
  assert.deepEqual(snapPosition(me, 500, 312, [other], { items: true }), { x: 500, y: 310, guides: [{ axis: "y", at: 330 }] });
  // My right edge onto its right edge (280 - 100).
  assert.equal(snapPosition(me, 183, 0, [other], { items: true }).x, 180);
  // Items win over the grid when both are on.
  assert.equal(snapPosition(me, 197, 0, [other], { grid: true, items: true }).x, 200);
  assert.equal(GRID, 24);
}

// --- aligning ---
{
  const a = box("a", 10, 0, 100, 40);
  const b = box("b", 50, 100, 60, 20);
  assert.deepEqual(align([a, b], "left"), [{ id: "a", x: 10, y: 0 }, { id: "b", x: 10, y: 100 }]);
  assert.deepEqual(align([a, b], "right"), [{ id: "a", x: 10, y: 0 }, { id: "b", x: 50, y: 100 }]);
  assert.deepEqual(align([a, b], "top"), [{ id: "a", x: 10, y: 0 }, { id: "b", x: 50, y: 0 }]);
  assert.deepEqual(align([a, b], "bottom"), [{ id: "a", x: 10, y: 80 }, { id: "b", x: 50, y: 100 }]);
  assert.deepEqual(align([a, b], "centre"), [{ id: "a", x: 10, y: 0 }, { id: "b", x: 30, y: 100 }]);  // middle of 10..110 is 60
  assert.deepEqual(align([a, b], "middle"), [{ id: "a", x: 10, y: 40 }, { id: "b", x: 50, y: 50 }]);  // middle of 0..120 is 60
  assert.deepEqual(changed(align([a, b], "left"), [a, b]), [{ id: "b", x: 10, y: 100 }]);
}

// --- distributing ---
{
  const boxes = [box("a", 0, 0, 100), box("c", 500, 0, 100), box("b", 120, 0, 100)];
  // Span 0..600, 300 of boxes: two gaps of 150.
  assert.deepEqual(distribute(boxes, "x"), [{ id: "a", x: 0, y: 0 }, { id: "b", x: 250, y: 0 }, { id: "c", x: 500, y: 0 }]);
  const tall = [box("a", 0, 0, 10, 10), box("b", 0, 15, 10, 10), box("c", 0, 100, 10, 10)];
  assert.deepEqual(distribute(tall, "y").map((m) => m.y), [0, 50, 100]);
}

// --- arranging ---
{
  const boxes = [box("b", 300, 50, 80, 30), box("a", 100, 40, 100, 40), box("c", 0, 200, 50, 50)];
  // Reading order a, b, c; from the top-left of them all (0, 40).
  assert.deepEqual(arrange(boxes, "row"), [{ id: "a", x: 0, y: 40 }, { id: "b", x: 124, y: 40 }, { id: "c", x: 228, y: 40 }]);
  assert.deepEqual(arrange(boxes, "column"), [{ id: "a", x: 0, y: 40 }, { id: "b", x: 0, y: 104 }, { id: "c", x: 0, y: 158 }]);
  // A grid of 2 columns, cells as wide as the widest (100 + 24).
  assert.deepEqual(arrange(boxes, "grid"), [{ id: "a", x: 0, y: 40 }, { id: "b", x: 124, y: 40 }, { id: "c", x: 0, y: 104 }]);
  assert.deepEqual(bounds(boxes), { x: 0, y: 40, w: 380, h: 210 });
}

console.log("ok");
