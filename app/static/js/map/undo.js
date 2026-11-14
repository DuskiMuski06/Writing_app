// Undo for a map: one step for each stroke or edit, holding only what it
// changed, in a stack with a byte budget.
//
// A stroke's cell changes are found by difference: the model hands each chunk
// to the Recorder just before its first change, and at the end the chunk as it
// was is compared with the chunk as it is. Each changed chunk is then kept
// either as a list (cell number, old value, new value) or, when most of it
// changed, as the two whole chunks, whichever is smaller.
//
// The stack lasts while the map is open. It has nothing to do with the app's
// one-step Undo (Alt+Z, undo.js at the top level) or with a text field's own.
import { CELLS } from "./format.js";

export const UNDO_BYTES = 32 * 1024 * 1024;   // the stack's budget; the newest step is kept whatever its size

export class Recorder {
  constructor(model) {
    this.model = model;
    this.before = new Map();   // "plane:chunk" -> { plane, chunk, values }
  }

  // Called by the model just before a chunk of a plane is first written.
  touch(plane, chunk) {
    const key = `${plane}:${chunk}`;
    if (!this.before.has(key)) this.before.set(key, { plane, chunk, values: this.model.chunkValues(plane, chunk) });
  }

  // What a cell held before the stroke (the stroke itself may have changed it).
  valueBefore(plane, x, y) {
    const { model } = this;
    if (!model.inside(x, y)) return 0;
    const kept = this.before.get(`${plane}:${Math.floor(y / 64) * model.across + Math.floor(x / 64)}`);
    return kept ? kept.values[(y & 63) * 64 + (x & 63)] : model.get(plane, x, y);
  }

  // The stroke's changes: [{ plane, chunk, index, old, now }], where `index` is
  // the changed cells' numbers within the chunk (null: `old` and `now` are the
  // whole chunk). Chunks that ended as they began are left out.
  finish() {
    const changes = [];
    for (const { plane, chunk, values: old } of this.before.values()) {
      const now = this.model.chunkValues(plane, chunk);
      let count = 0;
      for (let i = 0; i < CELLS; i += 1) if (old[i] !== now[i]) count += 1;
      if (!count) continue;
      const each = old.BYTES_PER_ELEMENT;
      if (count * (2 + 2 * each) >= 2 * CELLS * each) {
        changes.push({ plane, chunk, index: null, old, now, count });
        continue;
      }
      const index = new Uint16Array(count), was = new old.constructor(count), is = new old.constructor(count);
      for (let i = 0, at = 0; i < CELLS; i += 1) {
        if (old[i] === now[i]) continue;
        index[at] = i; was[at] = old[i]; is[at] = now[i];
        at += 1;
      }
      changes.push({ plane, chunk, index, old: was, now: is, count });
    }
    return changes;
  }
}

export function changesBytes(changes) {
  let bytes = 0;
  for (const change of changes) bytes += (change.index ? change.index.byteLength : 0) + change.old.byteLength + change.now.byteLength + 64;
  return bytes;
}

// Put a step's cells back (`forward` false) or on again (true). Returns the
// chunks touched, as [{ x, y }] (each chunk's first cell).
export function applyChanges(model, changes, forward) {
  return changes.map(({ plane, chunk, index, old, now }) => {
    model.putChunkValues(plane, chunk, index, forward ? now : old);
    return model.chunkPlace(chunk);
  });
}

export class UndoStack {
  constructor({ maxBytes = UNDO_BYTES } = {}) {
    this.maxBytes = maxBytes;
    this.done = [];     // steps, oldest first: { label, bytes, … }
    this.undone = [];   // steps undone, the next to redo last
    this.bytes = 0;
  }

  get canUndo() { return this.done.length > 0; }
  get canRedo() { return this.undone.length > 0; }

  // A new step. Whatever had been undone can't be redone any more; the oldest
  // steps go once the budget is passed, but never the step just added.
  push(step) {
    this.undone = [];
    this.done.push(step);
    this.bytes = this.done.reduce((sum, each) => sum + each.bytes, 0);
    while (this.bytes > this.maxBytes && this.done.length > 1) this.bytes -= this.done.shift().bytes;
  }

  undo() {
    const step = this.done.pop();
    if (step) this.undone.push(step);
    return step || null;
  }

  redo() {
    const step = this.undone.pop();
    if (step) this.done.push(step);
    return step || null;
  }

  clear() {
    this.done = [];
    this.undone = [];
    this.bytes = 0;
  }
}
