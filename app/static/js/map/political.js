// The political layer through time (Phase 6): territories painted as numbers
// (1 to 65,535; 0 is none), a base layer, and keyframes at world dates that
// hold only the chunks changed at them.
//
// For a date, each chunk comes from the latest keyframe at or before it that
// holds the chunk, else from the base (`chunkSource`, mirroring app/maps.py's
// chunk_source; tests/fixtures/keyframe_cases.json runs both). Editing a chunk
// at a keyframe that doesn't hold it first copies it as it reads there
// (copy-on-write), so a later edit at an earlier keyframe doesn't reach a
// keyframe that already has its own copy.
//
// The model's territory plane (map/model.js) always shows the chosen date. The
// store keeps everything the plane may have to show instead: each keyframe's
// chunks, and a copy of the base of every chunk some keyframe holds. Moving
// the date copies in only the chunks whose source changes. Painting goes into
// the plane as any painting does; `touch` (called by the model before a
// territory cell changes) does the copy-on-write, and `flush` takes changed
// chunks out of the plane into the store, and into what's waiting to be saved
// for the keyframe (or base) they were painted at.
//
// What can be edited: the base while no keyframe is in force (no date, or one
// before the first keyframe), and a keyframe while the date is exactly its own.
// Between keyframes nothing is: the page offers to add a keyframe there.
//
// The tile layer (TerritoryLayer) draws the plane as a tint with a border,
// over the ground and under the stamps, like the stamps' own layer.
import { LruCache } from "../lrucache.js";
import { CELLS, CHUNK } from "./format.js";
import { MAX_LEVEL, TILE, tileCells } from "./tiles.js";

export const BASE = "base";
export const MAX_KEYFRAMES = 500;

// --- the rules (pure) ---

// Keyframes in the order they apply: by position, then id; those whose date
// can't be placed (position null) after all the others.
export function keyframeOrder(keyframes, position) {
  return keyframes
    .map((keyframe) => ({ keyframe, at: position(keyframe.date) }))
    .sort((a, b) => Number(a.at == null) - Number(b.at == null) || (a.at ?? 0) - (b.at ?? 0)
      || (a.keyframe.id < b.keyframe.id ? -1 : a.keyframe.id > b.keyframe.id ? 1 : 0))
    .map(({ keyframe }) => keyframe);
}

// Where a chunk comes from with the first `upto` of `ordered` (ids) in force.
export function chunkSource(ordered, holds, chunk, upto) {
  for (let i = Math.min(upto, ordered.length) - 1; i >= 0; i -= 1) {
    if (holds(ordered[i], chunk)) return ordered[i];
  }
  return BASE;
}

// How many keyframes are in force at position `at` (null: none, the base).
// `positions` are the ordered keyframes' positions (null where unplaced).
export function inForce(positions, at) {
  if (at == null) return 0;
  let count = 0;
  while (count < positions.length && positions[count] != null && positions[count] <= at + 1e-9) count += 1;
  return count;
}

// A territory's colour as [r, g, b]: its own, or one made from its number (so
// territories painted before a colour is chosen still tell apart).
export function territoryColour(number, hex) {
  if (/^#[0-9a-f]{6}$/i.test(hex || "")) {
    const value = parseInt(hex.slice(1), 16);
    return [value >> 16 & 255, value >> 8 & 255, value & 255];
  }
  const hue = (number * 137.508) % 360, s = 0.55, l = 0.52;
  const k = (n) => (n + hue / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n) => Math.round(255 * (l - a * Math.max(-1, Math.min(k(n) - 3, 9 - k(n), 1))));
  return [f(0), f(8), f(4)];
}

export const FILL_ALPHA = 92;     // of 255: the tint over the ground
export const EDGE_ALPHA = 235;    // a territory's border

// A tile's territory picture, TILE x TILE RGBA, or null when no cell in it has
// a territory. Each pixel shows the cell at its middle (below 100% a pixel
// covers 2, 4 or 8 cells a side); a pixel next to one of another territory
// (or none) is drawn as the border. `colourOf(number)` gives [r, g, b].
export function territoryPixels(plane, stride, width, height, level, tx, ty, colourOf) {
  const step = 1 << level, half = step >> 1, size = TILE + 2;
  const sample = new Int32Array(size * size);
  let any = false;
  for (let py = 0; py < size; py += 1) {
    const cy = (ty * TILE + py - 1) * step + half;
    for (let px = 0; px < size; px += 1) {
      const cx = (tx * TILE + px - 1) * step + half;
      // Off the map reads as the same territory, so the edge isn't a border.
      const value = cx < 0 || cy < 0 || cx >= width || cy >= height ? -1 : plane[cy * stride + cx];
      sample[py * size + px] = value;
      if (value > 0 && px > 0 && py > 0 && px <= TILE && py <= TILE) any = true;
    }
  }
  if (!any) return null;
  const out = new Uint8ClampedArray(TILE * TILE * 4);
  const colours = new Map();
  for (let py = 1; py <= TILE; py += 1) {
    for (let px = 1; px <= TILE; px += 1) {
      const at = py * size + px, value = sample[at];
      if (value <= 0) continue;
      let colour = colours.get(value);
      if (!colour) colours.set(value, colour = colourOf(value));
      const differs = (n) => n !== -1 && n !== value;
      const edge = differs(sample[at - 1]) || differs(sample[at + 1]) || differs(sample[at - size]) || differs(sample[at + size]);
      const o = ((py - 1) * TILE + px - 1) * 4;
      out[o] = colour[0]; out[o + 1] = colour[1]; out[o + 2] = colour[2];
      out[o + 3] = edge ? EDGE_ALPHA : FILL_ALPHA;
    }
  }
  return out;
}

// --- the store ---

const zeros = () => new Uint16Array(CELLS);

export class PoliticalStore {
  // model: the MapModel whose territory plane shows the date. position(date):
  // calendar.position for the world's calendar.
  constructor(model, position) {
    this.model = model;
    this.position = position;
    this.ordered = [];              // the keyframes, { id, date }, in keyframeOrder
    this.positions = [];
    this.held = new Map();          // keyframe id -> Set of chunk numbers it holds
    this.values = new Map();        // keyframe id -> Map chunk -> Uint16Array (CELLS)
    this.base = new Map();          // chunk -> Uint16Array: the base of chunks some keyframe holds
    this.shown = new Map();         // chunk -> the source the plane shows (missing: the base)
    this.pending = new Map();       // source -> Map chunk -> Uint16Array or null (absent): left the plane unsaved
    this.date = null;               // the chosen date as written; null: the base
    this.at = null;
    this.upto = 0;
    this.ready = false;             // everything loaded: until then nothing political can be edited
    this.copied = null;             // a Set while a step is recorded: chunks copied on write in it
    this.damaged = [];              // { keyframe, cx, cy }
  }

  get ids() { return this.ordered.map((k) => k.id); }

  // --- what's in force, and what may be edited ---

  setKeyframes(keyframes) {
    this.ordered = keyframeOrder(keyframes, this.position);
    this.positions = this.ordered.map((k) => this.position(k.date));
    for (const { id } of this.ordered) {
      if (!this.held.has(id)) this.held.set(id, new Set());
      if (!this.values.has(id)) this.values.set(id, new Map());
    }
    const kept = new Set(this.ids);
    for (const id of [...this.held.keys()]) {
      if (kept.has(id)) continue;
      this.held.delete(id);
      this.values.delete(id);
      this.pending.delete(id);
    }
    this.upto = inForce(this.positions, this.at);
  }

  keyframe(id) {
    return this.ordered.find((k) => k.id === id) || null;
  }

  // The keyframe the chosen date is exactly at, or null.
  get current() {
    if (!this.upto) return null;
    const i = this.upto - 1;
    return this.positions[i] != null && Math.abs(this.positions[i] - this.at) < 1e-9 ? this.ordered[i] : null;
  }

  // What painting territory changes now: BASE, a keyframe's id, or null
  // (between keyframes, or not loaded yet).
  get target() {
    if (!this.ready) return null;
    if (!this.upto) return BASE;
    return this.current?.id ?? null;
  }

  holds(id, chunk) {
    return this.held.get(id)?.has(chunk) || false;
  }

  sourceOf(chunk, upto = this.upto) {
    return chunkSource(this.ids, (id, c) => this.holds(id, c), chunk, upto);
  }

  // Every chunk a keyframe holds.
  union() {
    const all = new Set();
    for (const set of this.held.values()) for (const chunk of set) all.add(chunk);
    return all;
  }

  valuesOf(source, chunk) {
    return (source === BASE ? this.base.get(chunk) : this.values.get(source)?.get(chunk)) || null;
  }

  // --- loading ---

  // A keyframe's region file as the worker read it (workers/mapchunks.js).
  // Before `finish`, chunks only go into the store; after, the plane follows.
  putKeyframeRegion(id, rx, ry, region) {
    const side = region.side, across = side * CHUNK;
    const held = this.held.get(id), values = this.values.get(id);
    if (!held) return [];
    const touched = [];
    for (let index = 0; index < side * side; index += 1) {
      const cx = rx * side + index % side, cy = ry * side + Math.floor(index / side);
      if (cx >= this.model.across || cy >= this.model.down) continue;
      const chunk = cy * this.model.across + cx;
      const had = held.has(chunk);
      if (!region.present[index]) {
        if (had) { held.delete(chunk); values.delete(chunk); touched.push(chunk); }
        continue;
      }
      if (this.ready && !had && !this.union().has(chunk)) this.base.set(chunk, this.planeChunk(chunk));
      const out = zeros(), x0 = (index % side) * CHUNK, y0 = Math.floor(index / side) * CHUNK;
      for (let row = 0; row < CHUNK; row += 1) out.set(region.territory.subarray((y0 + row) * across + x0, (y0 + row) * across + x0 + CHUNK), row * CHUNK);
      held.add(chunk);
      values.set(chunk, out);
      touched.push(chunk);
    }
    this.damaged = this.damaged.filter((d) => !(d.keyframe === id && Math.floor(d.cx / side) === rx && Math.floor(d.cy / side) === ry));
    for (const index of region.corrupt) this.damaged.push({ keyframe: id, cx: rx * side + index % side, cy: ry * side + Math.floor(index / side) });
    return this.ready ? this.show(touched) : [];
  }

  // A base region file, after `finish` (a reload of what another view saved):
  // into the store where a keyframe holds the chunk, into the plane where the
  // base is what shows. Returns the chunks whose cells changed on the page.
  putBaseRegion(rx, ry, region) {
    const side = region.side, across = side * CHUNK, union = this.union(), changed = [];
    for (let index = 0; index < side * side; index += 1) {
      const cx = rx * side + index % side, cy = ry * side + Math.floor(index / side);
      if (cx >= this.model.across || cy >= this.model.down) continue;
      const chunk = cy * this.model.across + cx;
      const out = zeros(), x0 = (index % side) * CHUNK, y0 = Math.floor(index / side) * CHUNK;
      for (let row = 0; row < CHUNK; row += 1) out.set(region.territory.subarray((y0 + row) * across + x0, (y0 + row) * across + x0 + CHUNK), row * CHUNK);
      if (union.has(chunk)) this.base.set(chunk, out);
      if ((this.shown.get(chunk) || BASE) === BASE) {
        this.putPlaneChunk(chunk, out);
        changed.push(chunk);
      }
    }
    return changed;
  }

  // Everything is loaded: the plane holds the base. Keep the base of every
  // chunk a keyframe holds, then show the chosen date.
  finish(date) {
    for (const chunk of this.union()) this.base.set(chunk, this.planeChunk(chunk));
    this.shown = new Map();
    this.ready = true;
    return this.setDate(date);
  }

  // --- the date ---

  // Show `date` (null: the base). Returns the chunks whose cells changed.
  setDate(date) {
    this.flush();
    this.date = date || null;
    this.at = date ? this.position(date) : null;
    if (date && this.at == null) { this.date = null; }
    this.upto = inForce(this.positions, this.at);
    return this.show([], true);
  }

  // Put into the plane what chunks should show now: those in `force` always
  // (their values changed), and with `all` every chunk a keyframe holds or the
  // plane shows one for, where its source changed. Returns the chunks written.
  show(force = [], all = false) {
    const forced = new Set(force), check = new Set(forced);
    if (all) {
      for (const chunk of this.union()) check.add(chunk);
      for (const chunk of this.shown.keys()) check.add(chunk);
    }
    const changed = [];
    for (const chunk of check) {
      const source = this.sourceOf(chunk);
      if (!forced.has(chunk) && (this.shown.get(chunk) || BASE) === source) continue;
      const values = this.valuesOf(source, chunk) || zeros();
      this.putPlaneChunk(chunk, values);
      if (source === BASE) this.shown.delete(chunk);
      else this.shown.set(chunk, source);
      changed.push(chunk);
    }
    return changed;
  }

  // --- editing ---

  // Called by the model before a territory cell of `chunk` changes.
  touch(chunk) {
    const target = this.target;
    if (!target || target === BASE || this.holds(target, chunk)) return;
    // Copy-on-write: the keyframe takes the chunk as it reads here.
    if (!this.union().has(chunk)) this.base.set(chunk, this.planeChunk(chunk));
    this.held.get(target).add(chunk);
    this.values.get(target).set(chunk, this.planeChunk(chunk));
    this.shown.set(chunk, target);
    this.copied?.add(chunk);
  }

  // Undo of a step that copied chunks into a keyframe: the keyframe gives them
  // back, so they're inherited again (and saved as absent). Returns the chunks
  // whose cells changed on the page.
  uncopy(id, chunks) {
    const held = this.held.get(id);
    if (!held) return [];
    for (const chunk of chunks) {
      held.delete(chunk);
      this.values.get(id).delete(chunk);
      this.waiting(id).set(chunk, null);
      this.model.dirty.political.delete(chunk);
    }
    return this.show([...chunks]);
  }

  waiting(source) {
    if (!this.pending.has(source)) this.pending.set(source, new Map());
    return this.pending.get(source);
  }

  // Changed chunks leave the plane for the store and the save queue of where
  // they were painted. Called before the date changes and before a save.
  flush() {
    const dirty = this.model.dirty.political;
    if (!dirty.size) return;
    const source = this.ready ? this.target : BASE;
    if (!source) {
      // Painting is refused between keyframes, so this isn't expected: the
      // changes stay in the plane rather than be filed under the wrong date.
      console.warn("Territory changed between keyframes; not filed.");
      return;
    }
    const union = this.union();
    for (const chunk of dirty) {
      const values = this.planeChunk(chunk);
      if (source === BASE) {
        if (union.has(chunk)) this.base.set(chunk, values);
        this.waiting(BASE).set(chunk, values);
      } else if (this.holds(source, chunk)) {
        this.values.get(source).set(chunk, values);
        this.waiting(source).set(chunk, values);
      } else {
        this.waiting(source).set(chunk, null);
      }
    }
    this.model.dirty.political = new Set();
  }

  get unsaved() {
    let count = this.model.dirty.political.size;
    for (const map of this.pending.values()) count += map.size;
    return count;
  }

  // What to save: [{ source, items: [{ cx, cy, values or null }] }], and a
  // function that puts them back if the save fails. Absent: in the base a chunk
  // of no territory; in a keyframe one it gave back.
  takeSaves() {
    this.flush();
    const out = [];
    for (const [source, map] of this.pending) {
      if (!map.size) continue;
      const items = [...map].map(([chunk, values]) => ({
        cx: chunk % this.model.across, cy: Math.floor(chunk / this.model.across),
        values: values && (source !== BASE || values.some((v) => v !== 0)) ? values : null,
      }));
      out.push({ source, items, chunks: map });
    }
    this.pending = new Map();
    return {
      saves: out,
      putBack: (failed) => {
        for (const save of failed) {
          const map = this.waiting(save.source);
          for (const [chunk, values] of save.chunks) if (!map.has(chunk)) map.set(chunk, values);
        }
      },
    };
  }

  // --- keyframes added, moved and taken away (the date stays) ---

  // Returns the chunks whose cells changed on the page.
  addKeyframe(keyframe, chunks = null) {
    this.flush();
    const list = [...this.ordered.filter((k) => k.id !== keyframe.id), keyframe];
    const union = this.union();
    this.setKeyframes(list);
    if (chunks) {
      for (const [chunk, values] of chunks) {
        if (!union.has(chunk)) this.base.set(chunk, this.planeChunk(chunk));
        this.held.get(keyframe.id).add(chunk);
        this.values.get(keyframe.id).set(chunk, values);
        this.waiting(keyframe.id).set(chunk, values);
        union.add(chunk);
      }
    }
    return this.show([], true);
  }

  moveKeyframe(id, date) {
    this.flush();
    this.setKeyframes(this.ordered.map((k) => (k.id === id ? { ...k, date } : k)));
    return this.show([], true);
  }

  // Returns { changed, removed: { keyframe, chunks: Map } } (for undo).
  removeKeyframe(id) {
    this.flush();
    const keyframe = this.keyframe(id);
    const chunks = new Map(this.values.get(id) || []);
    this.setKeyframes(this.ordered.filter((k) => k.id !== id));
    const changed = this.show([], true);
    return { changed, removed: { keyframe, chunks } };
  }

  // --- the plane ---

  planeChunk(chunk) {
    return this.model.chunkValues("territory", chunk);
  }

  putPlaneChunk(chunk, values) {
    const plane = this.model.territories(), { x, y } = this.model.chunkPlace(chunk);
    for (let row = 0; row < CHUNK; row += 1) plane.set(values.subarray(row * CHUNK, (row + 1) * CHUNK), (y + row) * this.model.stride + x);
  }

  get bytes() {
    let count = this.base.size;
    for (const map of this.values.values()) count += map.size;
    return count * CELLS * 2;
  }
}

// --- the tile layer ---
//
// A tile's picture is kept under what it shows: for each chunk under it (and
// one cell round it, for the borders), the source the plane shows there (the
// base or a keyframe) and how many times its cells were changed. Moving the
// date back and forth finds the pictures already drawn; painting changes the
// count, so the tile is drawn again. Until a new picture is drawn (a share of
// time per frame), the one drawn last for that tile stays up.

const CACHE_BYTES = 24 * 1024 * 1024;
const TILE_BYTES = TILE * TILE * 4;
const FRAME_MS = 4;          // time a frame may spend drawing territory tiles
const EMPTY = Symbol("empty");
const keyOf = (level, tx, ty) => (level * 64 + ty) * 64 + tx;

export class TerritoryLayer {
  // model: the MapModel. colourOf(number): [r, g, b]. store: the PoliticalStore
  // (what source each chunk shows), or null.
  constructor(model, colourOf, store = null) {
    this.model = model;
    this.colourOf = colourOf;
    this.store = store;
    this.cache = new LruCache({ maxBytes: CACHE_BYTES });
    this.edits = new Map();      // chunk -> how many times its cells changed
    this.sources = new Map();    // source id -> a small number
    this.last = new Map();       // tile key -> the cache key drawn last
    this.generation = 0;         // the colours changed
    this.waiting = false;
    this.frameStart = 0;
  }

  get bytes() { return this.cache.bytes; }

  // Cells changed (painting, undo): their chunks' pictures are drawn again.
  forget(x, y, width, height) {
    const m = this.model;
    const cx0 = Math.max(0, Math.floor(x / CHUNK)), cx1 = Math.min(m.across - 1, Math.floor((x + width - 1) / CHUNK));
    const cy0 = Math.max(0, Math.floor(y / CHUNK)), cy1 = Math.min(m.down - 1, Math.floor((y + height - 1) / CHUNK));
    for (let cy = cy0; cy <= cy1; cy += 1) {
      for (let cx = cx0; cx <= cx1; cx += 1) {
        const chunk = cy * m.across + cx;
        this.edits.set(chunk, (this.edits.get(chunk) || 0) + 1);
      }
    }
  }

  // Chunks whose cells were put in whole (a region loaded, a copy given back).
  forgetChunks(chunks) {
    for (const chunk of chunks) this.edits.set(chunk, (this.edits.get(chunk) || 0) + 1);
  }

  // Everything drawn again (the colours changed, or the map was loaded).
  clear() {
    this.cache.clear();
    this.last.clear();
    this.generation += 1;
  }

  sourceNumber(id) {
    if (!this.sources.has(id)) this.sources.set(id, this.sources.size + 1);
    return this.sources.get(id);
  }

  // What a tile shows, as a number: its chunks' sources and edit counts.
  signature(level, tx, ty) {
    const m = this.model, size = tileCells(level), step = 1 << level;
    const cx0 = Math.max(0, Math.floor((tx * size - step) / CHUNK)), cx1 = Math.min(m.across - 1, Math.floor(((tx + 1) * size + step - 1) / CHUNK));
    const cy0 = Math.max(0, Math.floor((ty * size - step) / CHUNK)), cy1 = Math.min(m.down - 1, Math.floor(((ty + 1) * size + step - 1) / CHUNK));
    const shown = this.store?.shown;
    let hash = Math.imul(this.generation + 1, 2654435761) >>> 0;
    for (let cy = cy0; cy <= cy1; cy += 1) {
      for (let cx = cx0; cx <= cx1; cx += 1) {
        const chunk = cy * m.across + cx;
        const source = shown?.get(chunk);
        const part = (source ? this.sourceNumber(source) : 0) * 65_537 + (this.edits.get(chunk) || 0);
        hash = Math.imul(hash ^ part ^ (chunk << 7), 2246822519) >>> 0;
        hash = (hash ^ (hash >>> 15)) >>> 0;
      }
    }
    return hash;
  }

  startFrame() {
    this.frameStart = performance.now();
    this.waiting = false;
  }

  tile(level, tx, ty) {
    if (!this.model.territory) return null;
    const key = keyOf(level, tx, ty);
    const id = `${key}:${this.signature(level, tx, ty)}`;
    const kept = this.cache.get(id);
    if (kept !== undefined) {
      this.last.set(key, id);
      return kept === EMPTY ? null : kept;
    }
    if (performance.now() - this.frameStart > FRAME_MS) {
      this.waiting = true;
      const before = this.last.has(key) ? this.cache.peek(this.last.get(key)) : undefined;
      return before && before !== EMPTY ? before : null;
    }
    const m = this.model;
    const pixels = territoryPixels(m.territory, m.stride, m.width, m.height, level, tx, ty, this.colourOf);
    this.last.set(key, id);
    if (!pixels) {
      this.cache.set(id, EMPTY, 0);
      return null;
    }
    const canvas = new OffscreenCanvas(TILE, TILE);
    canvas.getContext("2d").putImageData(new ImageData(pixels, TILE, TILE), 0, 0);
    this.cache.set(id, canvas, TILE_BYTES);
    return canvas;
  }
}
