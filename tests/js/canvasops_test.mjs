// The canvas's undo history and Edit arithmetic (kinds/canvasops.js, §25), run by
// tests/test_canvas_js.py under Node. Prints "ok" when every check passes.
import assert from "node:assert/strict";
import { CanvasHistory, reordered, overlaps, clipItems, placed, extent, clipText, PASTE_STEP } from "../../app/static/js/kinds/canvasops.js";

// --- history ---
{
  const h = new CanvasHistory(3);
  let changes = 0;
  h.addEventListener("change", () => changes++);
  assert.equal(h.canUndo, false);
  const a = h.push({ label: "a", undo: { op: "remove", ids: ["x"] }, redo: { op: "insert", items: [{ id: "x" }] } });
  const b = h.push({ label: "b", undo: { op: "move", moves: [{ id: "x", x: 0, y: 0 }] }, redo: { op: "move", moves: [{ id: "x", x: 5, y: 5 }] } });
  assert.equal(h.peekUndo(), b);
  h.markUndone(a);                 // not the top: nothing happens
  assert.equal(h.peekUndo(), b);
  h.markUndone(b);
  assert.equal(h.peekUndo(), a);
  assert.equal(h.peekRedo(), b);
  h.markRedone(b);
  assert.equal(h.peekUndo(), b);
  h.markUndone(b);
  h.push({ label: "c", undo: { op: "lock", ids: ["x"], locked: false }, redo: { op: "lock", ids: ["x"], locked: true } });
  assert.equal(h.canRedo, false);  // a new step clears what was undone
  h.push({ label: "d", undo: { op: "order", order: ["x", "y"] }, redo: { op: "order", order: ["y", "x"] } });
  h.push({ label: "e", undo: { op: "text", id: "x", text: "" }, redo: { op: "text", id: "x", text: "t" } });
  assert.deepEqual(h.done.map((s) => s.label), ["c", "d", "e"]);  // the limit drops the oldest
  assert.ok(changes >= 8);

  // Remap: every kind of op follows a new id.
  h.remap(new Map([["x", "x2"]]));
  assert.deepEqual(h.done[0].undo.ids, ["x2"]);
  assert.deepEqual(h.done[1].redo.order, ["y", "x2"]);
  assert.equal(h.done[2].undo.id, "x2");
  const m = new CanvasHistory();
  const s = m.push({ label: "m", undo: { op: "move", moves: [{ id: "x", x: 0, y: 0 }] }, redo: { op: "insert", items: [{ id: "x" }] } });
  m.remap(new Map([["x", "z"]]));
  assert.equal(s.undo.moves[0].id, "z");
  assert.equal(s.redo.items[0].id, "z");
  m.drop(s);
  assert.equal(m.has(s), false);
  assert.equal(m.canUndo, false);
}

// --- the drawing order ---
{
  const all = () => true;
  const order = ["a", "b", "c", "d"];
  assert.deepEqual(reordered(order, new Set(["a", "c"]), "front", all), ["b", "d", "a", "c"]);
  assert.deepEqual(reordered(order, new Set(["b", "d"]), "back", all), ["b", "d", "a", "c"]);
  assert.equal(reordered(order, new Set(["d"]), "front", all), null);   // already there
  assert.equal(reordered(order, new Set(["a"]), "back", all), null);
  assert.equal(reordered(order, new Set(), "front", all), null);
  assert.deepEqual(reordered(order, new Set(["a"]), "forward", all), ["b", "a", "c", "d"]);
  assert.deepEqual(reordered(order, new Set(["d"]), "backward", all), ["a", "b", "d", "c"]);
  // Two together keep their order and don't block each other.
  assert.deepEqual(reordered(order, new Set(["a", "b"]), "forward", all), ["c", "a", "b", "d"]);
  assert.deepEqual(reordered(order, new Set(["c", "d"]), "backward", all), ["a", "c", "d", "b"]);
  // Only past an item it overlaps: a touches only d.
  const touching = (x, y) => [x, y].sort().join("") === "ad";
  assert.deepEqual(reordered(order, new Set(["a"]), "forward", touching), ["b", "c", "d", "a"]);
  assert.equal(reordered(order, new Set(["b"]), "forward", touching), null);
  assert.throws(() => reordered(order, new Set(["a"]), "sideways"));
  assert.equal(overlaps({ x: 0, y: 0, w: 10, h: 10 }, { x: 9, y: 9, w: 5, h: 5 }), true);
  assert.equal(overlaps({ x: 0, y: 0, w: 10, h: 10 }, { x: 10, y: 0, w: 5, h: 5 }), false);
}

// --- copying ---
{
  const clip = clipItems([
    { id: "1", card_id: "c1", x: 100, y: 50, locked: true },
    { id: "2", card_id: "", text: "note words", x: 40, y: 200 },
  ]);
  assert.deepEqual(clip.origin, { x: 40, y: 50 });
  assert.deepEqual(clip.items, [{ ref: "1", card_id: "c1", dx: 60, dy: 0 }, { ref: "2", text: "note words", dx: 0, dy: 150 }]);  // never locked
  assert.deepEqual(placed(clip, { x: 40 + PASTE_STEP, y: 50 + PASTE_STEP }), [
    { ref: "1", card_id: "c1", x: 124, y: 74 }, { ref: "2", text: "note words", x: 64, y: 224 }]);
  assert.deepEqual(extent(clip, (i) => (i.card_id ? { w: 200, h: 60 } : { w: 220, h: 100 })), { w: 260, h: 250 });
  assert.equal(clipText(clip, (id) => (id === "c1" ? "Card title" : "")), "Card title\n\nnote words");
  assert.deepEqual(clipItems([]).items, []);
}

// --- copying connectors (P2) ---
{
  const a = { id: "a", card_id: "", text: "one", x: 0, y: 0 };
  const b = { id: "b", card_id: "", text: "two", x: 100, y: 0 };
  const ab = { id: "ab", type: "connector", from_id: "a", to_id: "b", label: "x", tone: 2 };
  const toC = { id: "ac", type: "connector", from_id: "a", to_id: "c" };       // c isn't copied: left out
  const free = { id: "f", type: "connector", from_id: "a", to_x: -20, to_y: 40 }; // a free end: relative
  const clip = clipItems([a, b, ab, toC, free]);
  assert.deepEqual(clip.origin, { x: -20, y: 0 });
  assert.deepEqual(clip.items.map((i) => i.ref), ["a", "b", "ab", "f"]);
  assert.deepEqual(clip.items[2], { ref: "ab", type: "connector", label: "x", tone: 2, from_id: "a", to_id: "b" });
  const out = placed(clip, { x: 0, y: 100 });
  assert.deepEqual(out[3], { ref: "f", type: "connector", from_id: "a", to_x: 0, to_y: 140 });
  assert.deepEqual(out[0], { ref: "a", text: "one", x: 20, y: 100 });
  assert.equal(clipText(clip, () => ""), "one\n\ntwo");
  assert.deepEqual(extent(clip, () => ({ w: 10, h: 10 })), { w: 130, h: 10 });
}

// --- remap reaches batches, edits and connectors' ends ---
{
  const h = new CanvasHistory();
  const step = h.push({ label: "b", undo: { op: "batch", ops: [{ op: "remove", ids: ["x"] }, { op: "edit", id: "c", fields: { to_id: "x" } }] },
    redo: { op: "insert", items: [{ id: "c", type: "connector", from_id: "x", to_id: "y" }] } });
  h.remap(new Map([["x", "x2"]]));
  assert.deepEqual(step.undo.ops[0].ids, ["x2"]);
  assert.equal(step.undo.ops[1].fields.to_id, "x2");
  assert.equal(step.redo.items[0].from_id, "x2");
}

console.log("ok");
