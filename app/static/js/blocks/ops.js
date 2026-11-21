// What can be done to a card's body (rows of blocks, card schema 3), as pure
// functions over a copy of it: no DOM, so they are tested in Node
// (tests/js/blockops_test.mjs). Every function takes the body and returns a new
// one; the body passed in is never changed. The server cleans the result again
// (app/validation.py clean_body), so these keep to the same rules:
//   a row holds 1-3 blocks; its widths match its blocks, are each at least
//   MIN_WIDTH and sum to 1; an emptied row goes away.

export const MAX_ROW_BLOCKS = 3;
export const MIN_WIDTH = 0.2;
export const SNAPS = [1 / 3, 1 / 2, 2 / 3];
export const SNAP_DISTANCE = 0.025;   // a divider this close to a snap point lands on it
export const KEY_STEP = 0.05;         // one arrow press on a divider
export const FULL_ROW = `A row holds up to ${MAX_ROW_BLOCKS} blocks`;

// Same shape the server generates: 10 lowercase hex characters.
export const newId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 10);

const copy = (value) => structuredClone(value ?? []);

// --- new blocks ---

const EMPTY = {
  text: () => ({ body: "" }),
  note: () => ({ body: "", tone: "" }),
  stats: () => ({ rows: [{ id: newId(), label: "", value: "", max: null }], tone: "" }),
  conversation: () => ({ lines: [{ id: newId(), speaker_card_id: "", speaker_name: "", text: "" }] }),
  media: () => ({ images: [], show_captions: true }),
};

export function newBlock(kind) {
  return { id: newId(), kind, title: "", show_title: true, title_size: 2, collapsed: false, data: (EMPTY[kind] || (() => ({})))() };
}

export const newRow = (blocks, widths = null) => ({ id: newId(), blocks, widths: widths || equal(blocks.length) });

// A copy that shares nothing with the original: new ids for the block and for
// the items inside it (stats rows, conversation lines), so pasting is always a
// copy. An embed keeps pointing at its document; media pictures are the paste's
// business (they must be copied into the target card first).
export function withNewIds(block) {
  const out = structuredClone(block);
  out.id = newId();
  const data = out.data && typeof out.data === "object" ? out.data : null;
  if (data && Array.isArray(data.rows)) data.rows = data.rows.map((row) => ({ ...row, id: newId() }));
  if (data && Array.isArray(data.lines)) data.lines = data.lines.map((line) => ({ ...line, id: newId() }));
  return out;
}

// --- widths ---

export const equal = (n) => Array.from({ length: n }, () => 1 / n);

// Widths for n blocks: the given ones if they fit, else equal; each at least
// MIN_WIDTH, summing to 1.
export function fitWidths(widths, n) {
  if (!Array.isArray(widths) || widths.length !== n || widths.some((w) => !(Number(w) > 0))) return equal(n);
  let out = widths.map(Number);
  const total = out.reduce((a, b) => a + b, 0);
  out = out.map((w) => w / total);
  // Raise any below the minimum, taking it from the others in proportion.
  for (let pass = 0; pass < n; pass += 1) {
    const low = out.map((w) => w < MIN_WIDTH - 1e-9);
    if (!low.some(Boolean)) break;
    const need = out.reduce((sum, w, i) => sum + (low[i] ? MIN_WIDTH - w : 0), 0);
    const spare = out.reduce((sum, w, i) => sum + (low[i] ? 0 : w - MIN_WIDTH), 0);
    out = out.map((w, i) => (low[i] ? MIN_WIDTH : w - (spare > 0 ? (w - MIN_WIDTH) * (need / spare) : 0)));
  }
  return out;
}

// A block joins a row at `index`: it takes an equal share, the others give it up
// in proportion to their widths.
function widthsWith(widths, index) {
  const n = widths.length + 1;
  const share = 1 / n;
  const rest = widths.map((w) => w * (1 - share));
  rest.splice(index, 0, share);
  return fitWidths(rest, n);
}

// A block leaves a row: its width goes to the others in proportion.
function widthsWithout(widths, index) {
  const rest = widths.filter((_, i) => i !== index);
  return fitWidths(rest, rest.length);
}

// The divider after block `index` moved to `at` (0-1 across the row): the two
// blocks it separates share their combined width; each keeps MIN_WIDTH. With
// `snap`, a position near 1/3, 1/2 or 2/3 of the row lands on it.
export function dividerAt(widths, index, at, { snap = true } = {}) {
  const out = [...widths];
  const start = out.slice(0, index).reduce((a, b) => a + b, 0);
  const pair = out[index] + out[index + 1];
  let pos = at;
  if (snap) {
    const near = SNAPS.find((s) => Math.abs(s - pos) <= SNAP_DISTANCE);
    if (near !== undefined) pos = near;
  }
  const left = Math.min(Math.max(pos - start, MIN_WIDTH), pair - MIN_WIDTH);
  out[index] = left;
  out[index + 1] = pair - left;
  return out;
}

// Where the divider after block `index` sits (0-1 across the row).
export const dividerPosition = (widths, index) => widths.slice(0, index + 1).reduce((a, b) => a + b, 0);

// --- finding ---

// { r, b } of a block in the body, or null.
export function locate(body, id) {
  for (let r = 0; r < body.length; r += 1) {
    const b = (body[r].blocks || []).findIndex((block) => block.id === id);
    if (b >= 0) return { r, b };
  }
  return null;
}

export const findBlock = (body, id) => {
  const at = locate(body, id);
  return at ? body[at.r].blocks[at.b] : null;
};

// Whether a block could go left or right of `id` (its row has room, or the
// block moving is already in that row).
export function rowHasRoom(body, id, moving = null) {
  const at = locate(body, id);
  if (!at) return false;
  const row = body[at.r];
  return row.blocks.length < MAX_ROW_BLOCKS || Boolean(moving && row.blocks.some((b) => b.id === moving));
}

// --- changing ---

// Put `block` beside or around the block `target`: "above" / "below" make a row
// of its own; "left" / "right" join the target's row (null when it's full);
// "end" (or a target no longer there) adds a row at the end.
export function insertBlock(body, block, target = null, where = "end") {
  const out = copy(body);
  const at = target ? locate(out, target) : null;
  if (!at || where === "end") {
    out.push(newRow([block]));
    return out;
  }
  if (where === "above" || where === "below") {
    out.splice(where === "above" ? at.r : at.r + 1, 0, newRow([block]));
    return out;
  }
  const row = out[at.r];
  if (row.blocks.length >= MAX_ROW_BLOCKS) return null;
  const index = where === "left" ? at.b : at.b + 1;
  row.widths = widthsWith(fitWidths(row.widths, row.blocks.length), index);
  row.blocks.splice(index, 0, block);
  return out;
}

// Take a block out: { body, removed } where `removed` says where it was
// ({ block, rowId, rowIndex, index, alone, widths }), for putBack(). Null when
// it isn't there.
export function removeBlock(body, id) {
  const out = copy(body);
  const at = locate(out, id);
  if (!at) return null;
  const row = out[at.r];
  const [block] = row.blocks.splice(at.b, 1);
  const removed = { block, rowId: row.id, rowIndex: at.r, index: at.b, alone: !row.blocks.length, widths: [...(row.widths || [])] };
  if (!row.blocks.length) out.splice(at.r, 1);
  else row.widths = widthsWithout(fitWidths(removed.widths, removed.widths.length || row.blocks.length + 1), at.b);
  return { body: out, removed };
}

// Undo a removeBlock: back into its row if that row is still there with room
// (and its old widths when nothing else changed in it), else its own row where
// that row was.
export function putBack(body, removed) {
  const out = copy(body);
  if (locate(out, removed.block.id)) return out;  // already back
  const r = out.findIndex((row) => row.id === removed.rowId);
  if (!removed.alone && r >= 0 && out[r].blocks.length < MAX_ROW_BLOCKS) {
    const row = out[r];
    const index = Math.min(removed.index, row.blocks.length);
    const unchanged = row.blocks.length === removed.widths.length - 1;
    row.widths = unchanged ? fitWidths(removed.widths, row.blocks.length + 1) : widthsWith(fitWidths(row.widths, row.blocks.length), index);
    row.blocks.splice(index, 0, removed.block);
    return out;
  }
  const row = removed.alone ? { id: removed.rowId, blocks: [removed.block], widths: [1] } : newRow([removed.block]);
  if (out.some((other) => other.id === row.id)) row.id = newId();
  out.splice(Math.min(removed.rowIndex, out.length), 0, row);
  return out;
}

// Move a block next to another (`where` as for insertBlock). Null when it can't
// go there (the target's row is full, or it's the block itself).
export function moveBlock(body, id, target, where) {
  if (id === target) return null;
  const taken = removeBlock(body, id);
  if (!taken) return null;
  if (where === "left" || where === "right") {
    const at = locate(taken.body, target);
    if (!at || taken.body[at.r].blocks.length >= MAX_ROW_BLOCKS) return null;
  }
  return insertBlock(taken.body, taken.removed.block, target, where);
}

// One step by keyboard or the menu. Up / down: a block alone in its row swaps
// rows with the neighbour; a block sharing its row leaves it for a row of its
// own just above or below. Left / right: past its neighbour in the row. Null at
// an end.
export function moveStep(body, id, direction) {
  const at = locate(body, id);
  if (!at) return null;
  const row = body[at.r];
  if (direction === "left" || direction === "right") {
    const to = at.b + (direction === "left" ? -1 : 1);
    if (to < 0 || to >= row.blocks.length) return null;
    const out = copy(body);
    const blocks = out[at.r].blocks;
    [blocks[at.b], blocks[to]] = [blocks[to], blocks[at.b]];
    const widths = fitWidths(out[at.r].widths, blocks.length);
    [widths[at.b], widths[to]] = [widths[to], widths[at.b]];
    out[at.r].widths = widths;
    return out;
  }
  const up = direction === "up";
  if (row.blocks.length > 1) {
    const taken = removeBlock(body, id);
    const out = taken.body;
    out.splice(up ? at.r : at.r + 1, 0, newRow([taken.removed.block]));
    return out;
  }
  const to = at.r + (up ? -1 : 1);
  if (to < 0 || to >= body.length) return null;
  const out = copy(body);
  [out[at.r], out[to]] = [out[to], out[at.r]];
  return out;
}

// Whether moveStep would do anything (for disabling menu items).
export function canStep(body, id, direction) {
  const at = locate(body, id);
  if (!at) return false;
  const row = body[at.r];
  if (direction === "left") return at.b > 0;
  if (direction === "right") return at.b < row.blocks.length - 1;
  if (row.blocks.length > 1) return true;
  return direction === "up" ? at.r > 0 : at.r < body.length - 1;
}

// Change one block in place: `change(block)` edits the copy it's given.
export function updateBlock(body, id, change) {
  const out = copy(body);
  const at = locate(out, id);
  if (!at) return null;
  change(out[at.r].blocks[at.b]);
  return out;
}

export function setWidths(body, rowId, widths) {
  const out = copy(body);
  const row = out.find((r) => r.id === rowId);
  if (!row) return null;
  row.widths = fitWidths(widths, row.blocks.length);
  return out;
}
