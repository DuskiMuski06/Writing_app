// app/static/js/blocks/ops.js under Node: the body operations' own checks
// (node:assert), then every body they made, printed as JSON for
// tests/test_block_ops.py to pass through the server's clean_body.
import assert from "node:assert/strict";
import * as ops from "../../app/static/js/blocks/ops.js";

const bodies = [];
const keep = (body) => { bodies.push(body); return body; };
const ids = (body) => body.map((row) => row.blocks.map((b) => b.id));
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);
const sums = (body) => body.forEach((row) => near(row.widths.reduce((x, y) => x + y, 0), 1));

const block = (id, kind = "text") => ({ ...ops.newBlock(kind), id });
const start = () => [
  { id: "r1", blocks: [block("a")], widths: [1] },
  { id: "r2", blocks: [block("b"), block("c")], widths: [0.7, 0.3] },
  { id: "r3", blocks: [block("d")], widths: [1] },
];

// --- new blocks: empty content, nothing written by the app ---
for (const kind of ["text", "note", "stats", "conversation", "media"]) {
  const b = ops.newBlock(kind);
  assert.equal(b.kind, kind);
  assert.equal(b.title, "");
  assert.match(b.id, /^[0-9a-f]{10}$/);
  // Every string in it, other than ids, is empty.
  const strings = [];
  const walk = (value, key) => {
    if (typeof value === "string" && key !== "id") strings.push(value);
    else if (value && typeof value === "object") for (const [k, v] of Object.entries(value)) walk(v, k);
  };
  walk(b.data, "");
  assert.ok(strings.every((s) => s === ""), `${kind} has words in it: ${JSON.stringify(b.data)}`);
}

// --- inserting ---
const original = start();
const frozen = JSON.stringify(original);
let body = keep(ops.insertBlock(original, block("x"), "a", "above"));
assert.deepEqual(ids(body), [["x"], ["a"], ["b", "c"], ["d"]]);
assert.equal(JSON.stringify(original), frozen, "the body passed in is never changed");
body = keep(ops.insertBlock(start(), block("x"), "c", "below"));
assert.deepEqual(ids(body), [["a"], ["b", "c"], ["x"], ["d"]]);
body = keep(ops.insertBlock(start(), block("x"), "a", "right"));
assert.deepEqual(ids(body), [["a", "x"], ["b", "c"], ["d"]]);
sums(body);
body = keep(ops.insertBlock(start(), block("x"), "c", "left"));
assert.deepEqual(ids(body), [["a"], ["b", "x", "c"], ["d"]]);
sums(body);
// The newcomer takes a third; the others give it up in proportion (0.7 : 0.3).
near(body[1].widths[1], 1 / 3);
near(body[1].widths[0] / body[1].widths[2], 0.7 / 0.3);
assert.equal(ops.insertBlock(body, block("y"), "b", "right"), null, "a full row takes no more");
assert.equal(ops.rowHasRoom(body, "b"), false);
assert.equal(ops.rowHasRoom(body, "b", "c"), true, "a block of the row itself can move within it");
body = keep(ops.insertBlock(start(), block("x")));
assert.deepEqual(ids(body).at(-1), ["x"]);
body = keep(ops.insertBlock(start(), block("x"), "gone", "left"));
assert.deepEqual(ids(body).at(-1), ["x"], "a target no longer there: at the end");

// --- removing, and putting back ---
let taken = ops.removeBlock(start(), "c");
keep(taken.body);
assert.deepEqual(ids(taken.body), [["a"], ["b"], ["d"]]);
assert.deepEqual(taken.body[1].widths, [1]);
body = keep(ops.putBack(taken.body, taken.removed));
assert.deepEqual(ids(body), ids(start()));
assert.deepEqual(body[1].widths, [0.7, 0.3], "its old widths, when nothing else changed in the row");
taken = ops.removeBlock(start(), "a");
assert.deepEqual(ids(taken.body), [["b", "c"], ["d"]]);
body = keep(ops.putBack(taken.body, taken.removed));
assert.deepEqual(ids(body), ids(start()));
assert.equal(body[0].id, "r1", "a whole row comes back as it was");
// Its row was filled up meanwhile: it comes back in a row of its own, where it was.
taken = ops.removeBlock(start(), "c");
let filled = ops.insertBlock(taken.body, block("y"), "b", "right");
filled = ops.insertBlock(filled, block("z"), "y", "right");
body = keep(ops.putBack(filled, taken.removed));
assert.deepEqual(ids(body), [["a"], ["c"], ["b", "y", "z"], ["d"]]);
assert.equal(new Set(body.map((r) => r.id)).size, body.length, "row ids stay unique");
assert.deepEqual(ids(ops.putBack(body, taken.removed)), ids(body), "putting back twice does nothing more");
assert.equal(ops.removeBlock(start(), "gone"), null);

// --- moving ---
body = keep(ops.moveBlock(start(), "a", "c", "right"));
assert.deepEqual(ids(body), [["b", "c", "a"], ["d"]]);
sums(body);
body = keep(ops.moveBlock(start(), "b", "d", "below"));
assert.deepEqual(ids(body), [["a"], ["c"], ["d"], ["b"]]);
assert.deepEqual(body[1].widths, [1]);
body = keep(ops.moveBlock(start(), "c", "b", "left"));
assert.deepEqual(ids(body), [["a"], ["c", "b"], ["d"]], "within its own row");
assert.equal(ops.moveBlock(start(), "a", "a", "below"), null);
const full = ops.insertBlock(start(), block("y"), "c", "right");
assert.equal(ops.moveBlock(full, "a", "b", "left"), null, "not into a full row");

// --- one step: by keyboard and the menu ---
body = keep(ops.moveStep(start(), "d", "up"));
assert.deepEqual(ids(body), [["a"], ["d"], ["b", "c"]], "alone in its row: rows swap");
body = keep(ops.moveStep(start(), "b", "up"));
assert.deepEqual(ids(body), [["a"], ["b"], ["c"], ["d"]], "sharing a row: a row of its own above");
body = keep(ops.moveStep(start(), "b", "down"));
assert.deepEqual(ids(body), [["a"], ["c"], ["b"], ["d"]]);
body = keep(ops.moveStep(start(), "b", "right"));
assert.deepEqual(ids(body), [["a"], ["c", "b"], ["d"]]);
assert.deepEqual(body[1].widths, [0.3, 0.7], "widths go with their blocks");
assert.equal(ops.moveStep(start(), "a", "up"), null);
assert.equal(ops.moveStep(start(), "d", "down"), null);
assert.equal(ops.moveStep(start(), "b", "left"), null);
assert.equal(ops.canStep(start(), "a", "up"), false);
assert.equal(ops.canStep(start(), "a", "down"), true);
assert.equal(ops.canStep(start(), "b", "up"), true);
assert.equal(ops.canStep(start(), "c", "right"), false);

// --- widths ---
near(ops.fitWidths([0.05, 0.95], 2)[0], ops.MIN_WIDTH);
assert.deepEqual(ops.fitWidths([1], 2), [0.5, 0.5], "widths that don't match the blocks: equal");
assert.deepEqual(ops.fitWidths([2, 2], 2), [0.5, 0.5], "scaled to sum to 1");
const three = ops.fitWidths([0.01, 0.01, 0.98], 3);
three.forEach((w) => assert.ok(w >= ops.MIN_WIDTH - 1e-9));
near(three.reduce((a, b) => a + b, 0), 1);
let w = ops.dividerAt([0.5, 0.5], 0, 0.34);
near(w[0], 1 / 3);
w = ops.dividerAt([0.5, 0.5], 0, 0.62);
near(w[0], 0.62);
w = ops.dividerAt([0.5, 0.5], 0, 0.62, { snap: false });
near(w[0], 0.62);
w = ops.dividerAt([0.5, 0.5], 0, 0.05);
near(w[0], ops.MIN_WIDTH);
w = ops.dividerAt([0.5, 0.5], 0, 0.99);
near(w[1], ops.MIN_WIDTH);
w = ops.dividerAt([1 / 3, 1 / 3, 1 / 3], 1, 0.9);
near(w[0], 1 / 3);
near(w[2], ops.MIN_WIDTH);
near(ops.dividerPosition([0.25, 0.25, 0.5], 1), 0.5);
body = keep(ops.setWidths(start(), "r2", [0.4, 0.6]));
assert.deepEqual(body[1].widths, [0.4, 0.6]);
assert.equal(ops.setWidths(start(), "gone", [1]), null);

// --- copies for pasting ---
const stats = { ...ops.newBlock("stats"), data: { rows: [{ id: "s1", label: "", value: "", max: 3 }], tone: "tone-2" } };
const copy = ops.withNewIds(stats);
assert.notEqual(copy.id, stats.id);
assert.notEqual(copy.data.rows[0].id, "s1");
assert.equal(copy.data.rows[0].max, 3);
assert.equal(stats.data.rows[0].id, "s1", "the original is untouched");
const embed = { id: "e1", kind: "embed", title: "", data: { doc_kind: "canvas", doc_id: "cv1", view: null } };
assert.equal(ops.withNewIds(embed).data.doc_id, "cv1", "an embed keeps pointing at its document");
const odd = { id: "u1", kind: "later-kind", title: "", data: { whatever: [1, 2] }, extra: true };
const oddCopy = ops.withNewIds(odd);
assert.deepEqual({ ...oddCopy, id: "u1" }, odd, "a kind this version doesn't know is copied whole");

// --- updating one block ---
body = keep(ops.updateBlock(start(), "c", (b) => { b.title = "plok"; }));
assert.equal(ops.findBlock(body, "c").title, "plok");
assert.equal(ops.updateBlock(start(), "gone", () => {}), null);

console.log(JSON.stringify({ ok: true, bodies }));
