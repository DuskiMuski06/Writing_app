// The pane layout's model (workspace-drag P2): columns side by side, each a stack
// of panes top to bottom, one level deep. Pure functions over
//
//   { columns: [{ weight, panes: [item] }] }
//
// where an item is anything with an `id` and a `weight` (a pane: its share of its
// column's height) and a column's `weight` is its share of the row's width. The
// workspace changes its own model with these; a drop first works out its effect on
// a copy (cloneModel) to know whether it would change anything (signature).
// Tested under Node: tests/js/panelayout_test.mjs.

export const MIN_HEIGHT = 160;   // px: a pane is never made shorter than this

const mean = (items) => (items.length ? items.reduce((sum, item) => sum + item.weight, 0) / items.length : 1);

export function find(model, id) {
  for (let c = 0; c < model.columns.length; c += 1) {
    const column = model.columns[c];
    const r = column.panes.findIndex((item) => item.id === id);
    if (r >= 0) return { c, r, column, item: column.panes[r] };
  }
  return null;
}

// Every item in reading order: column by column, top to bottom.
export function flat(model) {
  return model.columns.flatMap((column) => column.panes);
}

// The arrangement without the sizes: equal when a change would move nothing.
export function signature(model) {
  return model.columns.map((column) => column.panes.map((item) => item.id).join(",")).join("|");
}

export function cloneModel(model) {
  return { columns: model.columns.map((column) => ({ weight: column.weight, panes: column.panes.map((item) => ({ id: item.id, weight: item.weight })) })) };
}

// Take an item out. A column left empty goes; the others share out its width
// (fr weights do that by themselves), and in a column the others its height.
export function take(model, id) {
  const at = find(model, id);
  if (!at) return null;
  at.column.panes.splice(at.r, 1);
  if (!at.column.panes.length) model.columns.splice(at.c, 1);
  return at.item;
}

// Put `item` in a new column beside the target's column ("left" or "right"). An
// item alone in its column takes its column, and so its width, along; otherwise
// the new column takes half the target column's width (`share`) or a weight of 1.
export function placeColumn(model, item, targetId, side, { share = false } = {}) {
  if (item.id === targetId || !find(model, targetId)) return false;   // checked first: nothing is taken out
  const was = find(model, item.id);
  let column = null;
  if (was && was.column.panes.length === 1) {
    column = was.column;
    model.columns.splice(was.c, 1);
  } else if (was) {
    take(model, item.id);
  }
  const at = find(model, targetId);
  if (!at) return false;
  if (!column) {
    item.weight = 1;
    column = { weight: 1, panes: [item] };
    if (share) {
      at.column.weight /= 2;
      column.weight = at.column.weight;
    }
  }
  model.columns.splice(at.c + (side === "right" ? 1 : 0), 0, column);
  return true;
}

// Put `item` above ("top") or below ("bottom") the target in the target's column,
// taking half the target's height (`share`) or an even share.
export function placeStack(model, item, targetId, side, { share = true } = {}) {
  if (item.id === targetId || !find(model, targetId)) return false;   // checked first: nothing is taken out
  if (find(model, item.id)) take(model, item.id);
  const at = find(model, targetId);
  if (!at) return false;
  if (share) {
    at.item.weight /= 2;
    item.weight = at.item.weight;
  } else {
    item.weight = mean(at.column.panes);
  }
  at.column.panes.splice(at.r + (side === "bottom" ? 1 : 0), 0, item);
  return true;
}

// Two items trade places and sizes: each takes the other's place and its size,
// so the sizes of the places stay as they were.
export function swap(model, aId, bId) {
  const a = find(model, aId);
  const b = find(model, bId);
  if (!a || !b || a.item === b.item) return false;
  a.column.panes[a.r] = b.item;
  b.column.panes[b.r] = a.item;
  [a.item.weight, b.item.weight] = [b.item.weight, a.item.weight];
  return true;
}

// One step of Move pane left / right / up / down; false at an end.
// Left or right: an item sharing its column leaves it for a new column on that
// side (the two halve the old width); an item alone in its column joins the next
// column on that side, at the bottom (that column takes its width). One key pair
// so reaches every place. Up or down: it trades places with its neighbour in the
// column, each keeping its height.
export function walk(model, id, dir) {
  const at = find(model, id);
  if (!at) return false;
  const { c, r, column, item } = at;
  if (dir === "up" || dir === "down") {
    const to = r + (dir === "up" ? -1 : 1);
    if (to < 0 || to >= column.panes.length) return false;
    [column.panes[r], column.panes[to]] = [column.panes[to], column.panes[r]];
    return true;
  }
  const step = dir === "left" ? -1 : 1;
  if (column.panes.length > 1) {
    column.panes.splice(r, 1);
    column.weight /= 2;
    item.weight = 1;
    model.columns.splice(c + (step > 0 ? 1 : 0), 0, { weight: column.weight, panes: [item] });
    return true;
  }
  const next = model.columns[c + step];
  if (!next) return false;
  model.columns.splice(c, 1);
  next.weight += column.weight;
  item.weight = mean(next.panes);
  next.panes.push(item);
  return true;
}

// Scale the weights so they average 1: the columns', and each column's panes'.
// The ratios stay; what matters is that a single column never has a weight
// below 1 (CSS grid gives fr tracks adding up to less than 1 only that share of
// the row) and that halving after halving never drifts towards 0.
export function normalize(model) {
  const even = (items) => {
    const total = items.reduce((sum, item) => sum + item.weight, 0);
    if (!(total > 0)) {
      for (const item of items) item.weight = 1;
      return;
    }
    for (const item of items) item.weight = (item.weight * items.length) / total;
  };
  even(model.columns);
  for (const column of model.columns) even(column.panes);
  return model;
}

export function canWalk(model, id, dir) {
  return walk(cloneModel(model), id, dir);
}

// Where each pane of a column goes, as CSS for `top` and `height` (percentages of
// the column's height, less the gutters between them, `gutter` px each).
export function stackPlacement(weights, gutter) {
  const n = weights.length;
  const total = weights.reduce((sum, w) => sum + w, 0) || 1;
  const free = `(100% - ${(n - 1) * gutter}px)`;
  let before = 0;
  return weights.map((w, i) => {
    const start = before / total;
    before += w;
    return {
      top: `calc(${free} * ${+start.toFixed(6)} + ${i * gutter}px)`,
      height: `calc(${free} * ${+(w / total).toFixed(6)})`,
    };
  });
}

// Whether a column `height` px tall has room for `count` panes.
export function fits(count, height, gutter) {
  return count * MIN_HEIGHT + (count - 1) * gutter <= height;
}

// A layout saved before stacked splits (v: 1: one row of panes) as v: 2: one
// column per pane, in the same order and with the same widths.
export function migrateV1(state) {
  const { panes, active, maximized, ...rest } = state || {};
  const index = (value) => (Number.isInteger(value) && value >= 0 ? [value, 0] : null);
  return {
    ...rest,
    v: 2,
    columns: (Array.isArray(panes) ? panes : []).map((pane) => ({ weight: pane?.weight, panes: [{ key: pane?.key, weight: 1 }] })),
    active: index(active),
    maximized: index(maximized),
  };
}
