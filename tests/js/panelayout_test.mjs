// The pane layout model (panelayout.js), run by tests/test_panelayout_js.py under
// Node. Prints "ok" when every check passes.
import assert from "node:assert/strict";
import {
  MIN_HEIGHT, find, flat, signature, cloneModel, take, placeColumn, placeStack,
  swap, walk, canWalk, stackPlacement, fits, migrateV1,
  normalize,
} from "../../app/static/js/panelayout.js";

// Build a model from [[columnWeight, [[id, weight], ...]], ...].
const build = (cols) => ({
  columns: cols.map(([weight, panes]) => ({ weight, panes: panes.map(([id, w]) => ({ id, weight: w })) })),
});
// The sizes as a plain value, to compare a whole model.
const shape = (model) => model.columns.map((c) => [c.weight, c.panes.map((p) => [p.id, p.weight])]);

// --- find / flat / signature ---
{
  const m = build([[1, [["a", 1], ["b", 2]]], [3, [["c", 1]]], [2, [["d", 1], ["e", 1]]]]);
  const at = find(m, "e");
  assert.equal(at.c, 2);
  assert.equal(at.r, 1);
  assert.equal(at.column, m.columns[2]);
  assert.equal(at.item, m.columns[2].panes[1]);
  assert.equal(find(m, "zz"), null);
  assert.deepEqual(flat(m).map((i) => i.id), ["a", "b", "c", "d", "e"]);
  assert.deepEqual(flat({ columns: [] }), []);
  assert.equal(signature(m), "a,b|c|d,e");
  assert.equal(signature({ columns: [] }), "");
  const sizes = build([[9, [["a", 7], ["b", 7]]], [9, [["c", 7]]], [9, [["d", 7], ["e", 7]]]]);
  assert.equal(signature(sizes), signature(m));   // sizes don't matter
}

// --- cloneModel ---
{
  const m = build([[1, [["a", 1], ["b", 2]]], [3, [["c", 1]]]]);
  const copy = cloneModel(m);
  assert.deepEqual(copy, m);
  assert.notEqual(copy, m);
  assert.notEqual(copy.columns, m.columns);
  assert.notEqual(copy.columns[0], m.columns[0]);
  assert.notEqual(copy.columns[0].panes, m.columns[0].panes);
  assert.notEqual(copy.columns[0].panes[0], m.columns[0].panes[0]);
  copy.columns[0].weight = 99;
  copy.columns[0].panes[0].weight = 99;
  copy.columns[0].panes.pop();
  copy.columns.pop();
  assert.deepEqual(shape(m), [[1, [["a", 1], ["b", 2]]], [3, [["c", 1]]]]);
}

// --- take ---
{
  const m = build([[1, [["a", 1], ["b", 1]]], [2, [["c", 1]]], [3, [["d", 1]]]]);
  const b = m.columns[0].panes[1];
  assert.equal(take(m, "b"), b);
  assert.equal(signature(m), "a|c|d");   // column 1 keeps a
  assert.equal(take(m, "c").id, "c");
  assert.equal(signature(m), "a|d");     // the emptied column went
  assert.deepEqual(m.columns.map((c) => c.weight), [1, 3]);
  assert.equal(take(m, "zz"), null);
  assert.equal(signature(m), "a|d");
}

// --- placeColumn: a new item ---
{
  const mk = () => build([[2, [["a", 1], ["b", 3]]], [4, [["c", 1]]]]);
  let m = mk();
  let n = { id: "n", weight: 5 };
  assert.equal(placeColumn(m, n, "c", "right", { share: true }), true);
  assert.equal(signature(m), "a,b|c|n");
  assert.deepEqual(m.columns.map((c) => c.weight), [2, 2, 2]);
  assert.equal(n.weight, 1);
  assert.equal(m.columns[2].panes[0], n);

  m = mk(); n = { id: "n", weight: 5 };
  assert.equal(placeColumn(m, n, "c", "left", { share: true }), true);
  assert.equal(signature(m), "a,b|n|c");
  assert.deepEqual(m.columns.map((c) => c.weight), [2, 2, 2]);

  m = mk(); n = { id: "n", weight: 5 };
  assert.equal(placeColumn(m, n, "c", "right"), true);
  assert.equal(signature(m), "a,b|c|n");
  assert.deepEqual(m.columns.map((c) => c.weight), [2, 4, 1]);
  assert.equal(n.weight, 1);

  m = mk(); n = { id: "n", weight: 5 };
  assert.equal(placeColumn(m, n, "b", "left"), true);   // beside a stacked target
  assert.equal(signature(m), "n|a,b|c");
  assert.deepEqual(m.columns.map((c) => c.weight), [1, 2, 4]);

  m = mk(); n = { id: "n", weight: 5 };
  assert.equal(placeColumn(m, n, "zz", "left"), false);   // unknown target
  m = mk();
  const before = signature(m);
  assert.equal(placeColumn(m, m.columns[1].panes[0], "zz", "left"), false);   // a placed item, unknown target: left where it was
  assert.equal(signature(m), before);
}

// --- placeColumn: an item already in the model ---
{
  // Alone in its column: the column and its weight go along.
  let m = build([[3, [["a", 1]]], [2, [["b", 1]]], [5, [["c", 1]]]]);
  const column = m.columns[0];
  const a = column.panes[0];
  assert.equal(placeColumn(m, a, "c", "right", { share: true }), true);
  assert.equal(signature(m), "b|c|a");
  assert.equal(m.columns[2], column);
  assert.deepEqual(m.columns.map((c) => c.weight), [2, 5, 3]);   // share ignored
  assert.equal(a.weight, 1);

  m = build([[3, [["a", 1]]], [2, [["b", 1]]], [5, [["c", 1]]]]);
  assert.equal(placeColumn(m, m.columns[2].panes[0], "a", "left"), true);
  assert.equal(signature(m), "c|a|b");
  assert.deepEqual(m.columns.map((c) => c.weight), [5, 3, 2]);

  // Stacked with others: leaves its column, which stays, and gets a new column.
  m = build([[3, [["a", 1], ["b", 1]]], [2, [["c", 1]]]]);
  assert.equal(placeColumn(m, m.columns[0].panes[1], "c", "left"), true);
  assert.equal(signature(m), "a|b|c");
  assert.deepEqual(m.columns.map((c) => c.weight), [3, 1, 2]);

  m = build([[3, [["a", 1], ["b", 1]]], [2, [["c", 1]]]]);
  assert.equal(placeColumn(m, m.columns[0].panes[1], "c", "right", { share: true }), true);
  assert.equal(signature(m), "a|c|b");
  assert.deepEqual(m.columns.map((c) => c.weight), [3, 1, 1]);   // c halved, the new column the same

  // Same id: nothing changes.
  m = build([[3, [["a", 2], ["b", 1]]], [2, [["c", 1]]]]);
  const before = shape(m);
  assert.equal(placeColumn(m, m.columns[0].panes[0], "a", "right"), false);
  assert.deepEqual(shape(m), before);

  // Moving an alone item to where it already is.
  m = build([[3, [["a", 1]]], [2, [["b", 1]]], [5, [["c", 1]]]]);
  const sig = signature(m);
  assert.equal(placeColumn(m, m.columns[1].panes[0], "c", "left"), true);
  assert.equal(signature(m), sig);
  m = build([[3, [["a", 1]]], [2, [["b", 1]]], [5, [["c", 1]]]]);
  assert.equal(placeColumn(m, m.columns[1].panes[0], "a", "right"), true);
  assert.equal(signature(m), sig);
  assert.deepEqual(m.columns.map((c) => c.weight), [3, 2, 5]);
}

// --- placeStack ---
{
  const mk = () => build([[1, [["a", 2], ["b", 4]]], [1, [["c", 1]]]]);
  let m = mk();
  let n = { id: "n", weight: 9 };
  assert.equal(placeStack(m, n, "a", "bottom", { share: true }), true);
  assert.equal(signature(m), "a,n,b|c");
  assert.equal(m.columns[0].panes[0].weight, 1);
  assert.equal(n.weight, 1);
  assert.equal(m.columns[0].panes[2].weight, 4);

  m = mk(); n = { id: "n", weight: 9 };
  assert.equal(placeStack(m, n, "a", "top"), true);   // share is the default
  assert.equal(signature(m), "n,a,b|c");
  assert.equal(n.weight, 1);
  assert.equal(m.columns[0].panes[1].weight, 1);

  m = mk(); n = { id: "n", weight: 9 };
  assert.equal(placeStack(m, n, "b", "top", { share: false }), true);
  assert.equal(signature(m), "a,n,b|c");
  assert.equal(n.weight, 3);                          // mean of 2 and 4
  assert.equal(m.columns[0].panes[2].weight, 4);

  m = mk(); n = { id: "n", weight: 9 };
  assert.equal(placeStack(m, n, "b", "bottom", { share: false }), true);
  assert.equal(signature(m), "a,b,n|c");
  assert.equal(n.weight, 3);

  // From another column, which empties and goes.
  m = mk();
  const c = m.columns[1].panes[0];
  assert.equal(placeStack(m, c, "a", "bottom"), true);
  assert.equal(signature(m), "a,c,b");
  assert.equal(m.columns.length, 1);
  assert.equal(c.weight, 1);

  // Same id.
  m = mk();
  const before = shape(m);
  assert.equal(placeStack(m, m.columns[0].panes[0], "a", "top"), false);
  assert.deepEqual(shape(m), before);
  assert.equal(placeStack(mk(), { id: "n", weight: 1 }, "zz", "top"), false);
  {
    const m = mk();
    const before = signature(m);
    assert.equal(placeStack(m, m.columns[0].panes[0], "zz", "top"), false);   // a placed item, unknown target: left where it was
    assert.equal(signature(m), before);
  }
}

// --- swap ---
{
  // Across columns.
  let m = build([[1, [["a", 2], ["b", 3]]], [4, [["c", 5]]]]);
  assert.equal(swap(m, "a", "c"), true);
  assert.equal(signature(m), "c,b|a");
  assert.deepEqual(shape(m), [[1, [["c", 2], ["b", 3]]], [4, [["a", 5]]]]);   // weights by position unchanged

  // Within a column.
  m = build([[1, [["a", 2], ["b", 3], ["c", 7]]]]);
  assert.equal(swap(m, "c", "a"), true);
  assert.equal(signature(m), "c,b,a");
  assert.deepEqual(shape(m), [[1, [["c", 2], ["b", 3], ["a", 7]]]]);

  m = build([[1, [["a", 2], ["b", 3]]]]);
  const before = shape(m);
  assert.equal(swap(m, "a", "a"), false);
  assert.deepEqual(shape(m), before);
  assert.equal(swap(m, "a", "zz"), false);
  assert.deepEqual(shape(m), before);
}

// --- walk: up and down ---
{
  const m = build([[1, [["a", 1], ["b", 2], ["c", 3]]]]);
  assert.equal(walk(m, "a", "up"), false);
  assert.equal(walk(m, "c", "down"), false);
  assert.equal(signature(m), "a,b,c");
  assert.equal(walk(m, "b", "up"), true);
  assert.equal(signature(m), "b,a,c");
  assert.deepEqual(shape(m), [[1, [["b", 2], ["a", 1], ["c", 3]]]]);   // weights travel
  assert.equal(walk(m, "b", "down"), true);
  assert.equal(signature(m), "a,b,c");
  assert.equal(walk(m, "zz", "up"), false);
}

// --- walk: left and right ---
{
  // Stacked: leaves to a new column, the old column's weight halved for both.
  let m = build([[4, [["a", 2], ["b", 3]]], [1, [["c", 1]]]]);
  assert.equal(walk(m, "b", "right"), true);
  assert.equal(signature(m), "a|b|c");
  assert.deepEqual(shape(m), [[2, [["a", 2]]], [2, [["b", 1]]], [1, [["c", 1]]]]);

  m = build([[4, [["a", 2], ["b", 3]]], [1, [["c", 1]]]]);
  assert.equal(walk(m, "a", "left"), true);
  assert.equal(signature(m), "a|b|c");
  assert.deepEqual(shape(m), [[2, [["a", 1]]], [2, [["b", 3]]], [1, [["c", 1]]]]);

  // Alone: joins the neighbour at the bottom.
  m = build([[3, [["a", 9]]], [2, [["b", 2], ["c", 4]]]]);
  assert.equal(walk(m, "a", "right"), true);
  assert.equal(signature(m), "b,c,a");
  assert.deepEqual(shape(m), [[5, [["b", 2], ["c", 4], ["a", 3]]]]);   // mean of 2 and 4

  m = build([[3, [["a", 1]]], [2, [["b", 8]]]]);
  assert.equal(walk(m, "b", "left"), true);
  assert.equal(signature(m), "a,b");
  assert.deepEqual(shape(m), [[5, [["a", 1], ["b", 1]]]]);

  // No neighbour on that side.
  m = build([[3, [["a", 1]]], [2, [["b", 1]]]]);
  assert.equal(walk(m, "a", "left"), false);
  assert.equal(walk(m, "b", "right"), false);
  assert.equal(signature(m), "a|b");
  assert.deepEqual(shape(m), [[3, [["a", 1]]], [2, [["b", 1]]]]);

  // [a] [b|c], b walking left.
  m = build([[1, [["a", 1]]], [2, [["b", 1], ["c", 1]]]]);
  assert.equal(signature(m), "a|b,c");
  assert.equal(walk(m, "b", "left"), true);
  assert.equal(signature(m), "a|b|c");
  assert.equal(walk(m, "b", "left"), true);
  assert.equal(signature(m), "a,b|c");
  assert.equal(walk(m, "b", "left"), true);
  assert.equal(signature(m), "b|a|c");
  assert.equal(walk(m, "b", "left"), false);
  assert.equal(signature(m), "b|a|c");
}

// --- canWalk ---
{
  const m = build([[1, [["a", 1]]], [2, [["b", 1], ["c", 1]]]]);
  const before = shape(m);
  for (const [id, dir] of [["a", "left"], ["a", "right"], ["b", "left"], ["c", "right"], ["b", "up"], ["b", "down"], ["c", "down"], ["zz", "left"]]) {
    assert.equal(canWalk(m, id, dir), walk(cloneModel(m), id, dir), `${id} ${dir}`);
    assert.deepEqual(shape(m), before);
  }
  assert.equal(canWalk(m, "a", "left"), false);
  assert.equal(canWalk(m, "a", "right"), true);
}

// --- stackPlacement ---
{
  const two = stackPlacement([1, 1], 7);
  assert.equal(two.length, 2);
  assert.deepEqual(two[0], { top: "calc((100% - 7px) * 0 + 0px)", height: "calc((100% - 7px) * 0.5)" });
  assert.deepEqual(two[1], { top: "calc((100% - 7px) * 0.5 + 7px)", height: "calc((100% - 7px) * 0.5)" });

  const three = stackPlacement([2, 1, 1], 7);
  assert.deepEqual(three, [
    { top: "calc((100% - 14px) * 0 + 0px)", height: "calc((100% - 14px) * 0.5)" },
    { top: "calc((100% - 14px) * 0.5 + 7px)", height: "calc((100% - 14px) * 0.25)" },
    { top: "calc((100% - 14px) * 0.75 + 14px)", height: "calc((100% - 14px) * 0.25)" },
  ]);

  const one = stackPlacement([3], 7);
  assert.deepEqual(one, [{ top: "calc((100% - 0px) * 0 + 0px)", height: "calc((100% - 0px) * 1)" }]);
}

// --- fits ---
{
  assert.equal(MIN_HEIGHT, 160);
  assert.equal(fits(2, 327, 7), true);
  assert.equal(fits(2, 326, 7), false);
  assert.equal(fits(1, 160, 7), true);
  assert.equal(fits(1, 159, 7), false);
}

// --- migrateV1 ---
{
  const state = {
    v: 1, tabs: [{ key: "t" }], recent: ["r"],
    panes: [{ key: "card:x", weight: 0.7 }, { key: "card:y", weight: 1.3 }],
    active: 1, maximized: -1, sidebar: { s: 1 }, prefs: { p: 1 },
  };
  const out = migrateV1(state);
  assert.deepEqual(out, {
    v: 2, tabs: [{ key: "t" }], recent: ["r"], sidebar: { s: 1 }, prefs: { p: 1 },
    columns: [{ weight: 0.7, panes: [{ key: "card:x", weight: 1 }] }, { weight: 1.3, panes: [{ key: "card:y", weight: 1 }] }],
    active: [1, 0], maximized: null,
  });
  assert.equal("panes" in out, false);
  assert.equal(out.sidebar, state.sidebar);
  assert.equal(out.prefs, state.prefs);

  assert.deepEqual(migrateV1({ v: 1 }).columns, []);
  assert.deepEqual(migrateV1({ v: 1, panes: "junk" }).columns, []);
  assert.deepEqual(migrateV1({ v: 1, panes: null }).columns, []);
  assert.deepEqual(migrateV1({ v: 1, panes: [], maximized: 0 }).maximized, [0, 0]);
  assert.deepEqual(migrateV1({ v: 1, panes: [], active: 0 }).active, [0, 0]);
  assert.equal(migrateV1({ v: 1 }).active, null);
}

// --- normalize: weights average 1 (a lone column with a small weight wouldn't fill the row) ---
{
  const m = { columns: [{ weight: 0.25, panes: [{ id: "a", weight: 0.125 }, { id: "b", weight: 0.375 }] }] };
  normalize(m);
  assert.equal(m.columns[0].weight, 1);
  assert.deepEqual(m.columns[0].panes.map((p) => p.weight), [0.5, 1.5]);
  const n = { columns: [{ weight: 0.5, panes: [{ id: "a", weight: 1 }] }, { weight: 0.25, panes: [{ id: "b", weight: 0 }] }] };
  normalize(n);
  assert.deepEqual(n.columns.map((c) => +c.weight.toFixed(6)), [1.333333, 0.666667]);
  assert.equal(n.columns[1].panes[0].weight, 1);   // a total of 0 starts again at 1
}

console.log("ok");
