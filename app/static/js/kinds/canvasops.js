// The canvas's undo history and the arithmetic behind its Edit commands (§25),
// kept apart from the page so they run under Node (tests/js/canvasops_test.mjs).
//
// History: one list of steps per canvas, shared by every pane of it in this
// window (two panes of one canvas undo the same steps), kept while the window is
// open. A step is data, not a closure: { label, undo: op, redo: op }, where an op
// is one request the canvas view knows how to send:
//   { op: "remove", ids }                        take items off
//   { op: "insert", items }                      put whole items back (ids, places)
//   { op: "move", moves: [{ id, x, y }] }        positions, keeping the drawing order
//   { op: "text", id, text }                     a note's text
//   { op: "lock", ids, locked }
//   { op: "order", order: [ids] }                the drawing order (canvases.reorder)
// Being data, a step can be pointed at new ids when the server had to give an item
// a different one on the way back (remap).

export const HISTORY_LIMIT = 100;  // steps kept per canvas; the oldest go first

export class CanvasHistory extends EventTarget {
  constructor(limit = HISTORY_LIMIT) {
    super();
    this.limit = limit;
    this.done = [];
    this.undone = [];
  }

  get canUndo() { return this.done.length > 0; }
  get canRedo() { return this.undone.length > 0; }
  peekUndo() { return this.done.at(-1) || null; }
  peekRedo() { return this.undone.at(-1) || null; }

  changed() { this.dispatchEvent(new Event("change")); }

  // A new step: what was undone can't be redone any more.
  push(step) {
    this.done.push(step);
    if (this.done.length > this.limit) this.done.shift();
    this.undone = [];
    this.changed();
    return step;
  }

  // After `step`'s undo (or redo) has reached the server.
  markUndone(step) {
    if (this.done.at(-1) !== step) return;
    this.undone.push(this.done.pop());
    this.changed();
  }

  markRedone(step) {
    if (this.undone.at(-1) !== step) return;
    this.done.push(this.undone.pop());
    this.changed();
  }

  // Off the list altogether (undone from its toast out of turn, or it failed).
  drop(step) {
    this.done = this.done.filter((s) => s !== step);
    this.undone = this.undone.filter((s) => s !== step);
    this.changed();
  }

  has(step) { return this.done.includes(step) || this.undone.includes(step); }

  // Every step now names `ids.get(old)` where it named `old`.
  remap(ids) {
    if (!ids.size) return;
    const swap = (id) => ids.get(id) || id;
    const op = (o) => {
      if (o.ids) o.ids = o.ids.map(swap);
      if (o.order) o.order = o.order.map(swap);
      if (o.id) o.id = swap(o.id);
      for (const m of o.moves || []) m.id = swap(m.id);
      for (const item of o.items || []) item.id = swap(item.id);
    };
    for (const step of [...this.done, ...this.undone]) {
      op(step.undo);
      op(step.redo);
    }
  }

  clear() {
    this.done = [];
    this.undone = [];
    this.changed();
  }
}

// --- the drawing order ---

export const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/**
 * The drawing order after an Arrange command, or null when nothing would change.
 * `order` is item ids bottom to top, `selected` a Set of those to move, `how` one
 * of front, back, forward, backward; `touching(a, b)` says whether two items
 * overlap. Forward and backward step past the next item each one overlaps (a step
 * past an item it doesn't touch would change nothing you can see); the selection
 * keeps its own order throughout.
 */
export function reordered(order, selected, how, touching = () => true) {
  const mine = order.filter((id) => selected.has(id));
  if (!mine.length) return null;
  const others = order.filter((id) => !selected.has(id));
  let next;
  if (how === "front") next = [...others, ...mine];
  else if (how === "back") next = [...mine, ...others];
  else if (how === "forward" || how === "backward") {
    next = [...order];
    const up = how === "forward";
    // The topmost moves first going up (and the lowest going down), so the
    // selection never blocks itself.
    for (const id of up ? [...mine].reverse() : mine) {
      const from = next.indexOf(id);
      let to = -1;
      if (up) {
        for (let j = from + 1; j < next.length; j++) if (!selected.has(next[j]) && touching(id, next[j])) { to = j; break; }
      } else {
        for (let j = from - 1; j >= 0; j--) if (!selected.has(next[j]) && touching(id, next[j])) { to = j; break; }
      }
      if (to < 0) continue;
      next.splice(from, 1);
      next.splice(to, 0, id);  // past it: after it going up (indices shifted), before it going down
    }
  } else {
    throw new Error(`Unknown arrange: ${how}`);
  }
  return next.every((id, i) => id === order[i]) ? null : next;
}

// --- copying ---

export const PASTE_STEP = 24;  // canvas units between a copy and what it copies

/**
 * What a copy holds: each item relative to the group's top-left corner, in
 * drawing order, with only what a copy needs (cards by id, notes by text; a copy
 * is never locked).
 */
export function clipItems(items) {
  if (!items.length) return { origin: { x: 0, y: 0 }, items: [] };
  const origin = { x: Math.min(...items.map((i) => i.x)), y: Math.min(...items.map((i) => i.y)) };
  return {
    origin,
    items: items.map((i) => (i.card_id
      ? { card_id: i.card_id, dx: i.x - origin.x, dy: i.y - origin.y }
      : { text: i.text || "", dx: i.x - origin.x, dy: i.y - origin.y })),
  };
}

// The items to send to /items/insert, with the group's top-left at `at`.
export function placed(clip, at) {
  return clip.items.map(({ dx, dy, ...rest }) => ({ ...rest, x: Math.round(at.x + dx), y: Math.round(at.y + dy) }));
}

// The group's size, from the copied items' offsets and their sizes (`size(item)`).
export function extent(clip, size = () => ({ w: 0, h: 0 })) {
  let w = 0;
  let h = 0;
  for (const item of clip.items) {
    const s = size(item);
    w = Math.max(w, item.dx + s.w);
    h = Math.max(h, item.dy + s.h);
  }
  return { w, h };
}

// The copied items as plain text, for pasting into writing: top to bottom, then
// left to right, a card by its title, a note by its text.
export function clipText(clip, titleOf) {
  return [...clip.items].sort((a, b) => a.dy - b.dy || a.dx - b.dx)
    .map((i) => (i.card_id ? titleOf(i.card_id) : i.text)).filter((t) => t && t.trim()).join("\n\n");
}
