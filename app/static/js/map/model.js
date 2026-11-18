// A map's cells in memory: one value per cell for the whole map, in typed
// arrays padded to whole chunks (a 4096 x 4096 map is 16 MiB of terrain, 16 of
// elevation and, once there's a political layer, 32 of territory). Drawing and
// painting read and write these; nothing here touches the page or the server.
//
// Chunks changed since the last save are remembered per layer (`dirty`), so a
// save sends only those. While a stroke is being recorded (`recorder`,
// map/undo.js), each chunk is handed to it just before its first change.
import { CELLS, CHUNK, GROUND, POLITICAL, RAW_SIZE, REGION_SIDE } from "./format.js";

// Which layer's chunks a plane is saved in.
export const PLANE_LAYERS = { terrain: "ground", elevation: "ground", territory: "political" };

export class MapModel {
  constructor({ width, height, default_elevation: defaultElevation = 0 }) {
    this.width = width;
    this.height = height;
    this.defaultElevation = defaultElevation;
    this.across = Math.ceil(width / CHUNK);   // chunks
    this.down = Math.ceil(height / CHUNK);
    this.stride = this.across * CHUNK;        // cells in a stored row
    this.rows = this.down * CHUNK;
    this.terrain = new Uint8Array(this.stride * this.rows);
    this.elevation = new Uint8Array(this.stride * this.rows).fill(defaultElevation);
    this.territory = null;                    // Uint16Array, made when first needed
    this.river = null;                        // Uint8Array, 1 where a river runs: drawn from overlays.json, never saved
    this.dirty = { ground: new Set(), political: new Set() };   // chunk numbers: cy * across + cx
    this.damaged = [];                        // { layer, cx, cy }: chunks whose saved bytes can't be trusted
    this.recorder = null;                     // { touch(plane, chunk) } while a stroke is recorded
    this.political = null;                    // { touch(chunk) }: the keyframes' store (map/political.js), told before a territory cell changes
  }

  get bytes() {
    return this.terrain.length + this.elevation.length + (this.territory ? this.territory.byteLength : 0) + (this.river ? this.river.length : 0);
  }

  rivers() {
    this.river ??= new Uint8Array(this.stride * this.rows);
    return this.river;
  }

  territories() {
    this.territory ??= new Uint16Array(this.stride * this.rows);
    return this.territory;
  }

  // The array of a plane: "terrain", "elevation", "territory" or "river".
  plane(name) {
    if (name === "territory") return this.territories();
    return name === "river" ? this.rivers() : this[name];
  }

  // A region as the worker inflated it (workers/mapchunks.js): its planes go in
  // at the region's place, cut to the map where the region reaches past it.
  // Returns the cells it covers, { x, y, width, height }.
  putRegion(rx, ry, region) {
    const side = region.side * CHUNK;
    const x0 = rx * side, y0 = ry * side;
    const width = Math.min(side, this.stride - x0), height = Math.min(side, this.rows - y0);
    if (width <= 0 || height <= 0) return null;
    const planes = region.kind === GROUND
      ? [[this.terrain, region.terrain], [this.elevation, region.elevation]]
      : [[this.territories(), region.territory]];
    for (const [target, source] of planes) {
      for (let row = 0; row < height; row += 1) {
        target.set(source.subarray(row * side, row * side + width), (y0 + row) * this.stride + x0);
      }
    }
    const layer = region.kind === GROUND ? "ground" : "political";
    this.damaged = this.damaged.filter((d) => !(d.layer === layer
      && Math.floor(d.cx / region.side) === rx && Math.floor(d.cy / region.side) === ry));
    for (const index of region.corrupt) {
      this.damaged.push({ layer, cx: rx * region.side + index % region.side, cy: ry * region.side + Math.floor(index / region.side) });
    }
    return { x: x0, y: y0, width, height };
  }

  // A plane's values in a rectangle of width x height cells from (x, y), as an
  // array of its own, rows across. The rectangle may reach outside the map
  // (its width and height, not the padding of its last chunks): cells out there
  // read as `outside` (unpainted, for terrain), or with `clamp` as the nearest
  // cell on the map does (elevation: the ground goes on level past the edge).
  window(name, x, y, width, height, outside = 0, clamp = false) {
    const plane = this.plane(name);
    const out = new plane.constructor(width * height);
    if (clamp) return this.clampedWindow(plane, out, x, y, width, height);
    if (outside) out.fill(outside);
    const x0 = Math.max(0, x), x1 = Math.min(this.width, x + width);
    const y0 = Math.max(0, y), y1 = Math.min(this.height, y + height);
    if (x1 <= x0) return out;
    for (let row = y0; row < y1; row += 1) {
      const from = row * this.stride + x0;
      out.set(plane.subarray(from, from + x1 - x0), (row - y) * width + (x0 - x));
    }
    return out;
  }

  clampedWindow(plane, out, x, y, width, height) {
    const x0 = Math.max(0, Math.min(this.width, x)), x1 = Math.max(x0, Math.min(this.width, x + width));
    const last = this.width - 1;
    for (let row = 0; row < height; row += 1) {
      const sy = Math.max(0, Math.min(this.height - 1, y + row));
      const from = sy * this.stride, to = row * width;
      if (x1 > x0) out.set(plane.subarray(from + x0, from + x1), to + (x0 - x));
      if (x0 > x) out.fill(plane[from + Math.min(x0, last)], to, to + Math.min(width, x0 - x));
      if (x + width > x1) out.fill(plane[from + Math.max(0, Math.min(last, x1 - 1))], to + Math.max(0, x1 - x), to + width);
    }
    return out;
  }

  // The terrain of a square of `size` cells from (x, y): what a tile is drawn from.
  terrainWindow(x, y, size) {
    return this.window("terrain", x, y, size, size);
  }

  inside(x, y) {
    return x >= 0 && y >= 0 && x < this.width && y < this.height;
  }

  get(name, x, y) {
    return this.inside(x, y) ? this.plane(name)[y * this.stride + x] : 0;
  }

  // --- changing cells (what painting is made of) ---

  // Each sets one cell and returns whether it changed.
  setTerrain(x, y, value) {
    return this.set("terrain", x, y, value);
  }

  setElevation(x, y, value) {
    return this.set("elevation", x, y, value);
  }

  setTerritory(x, y, value) {
    return this.set("territory", x, y, value);
  }

  set(name, x, y, value) {
    if (!this.inside(x, y)) return false;
    const plane = this.plane(name);
    const at = y * this.stride + x;
    if (plane[at] === value) return false;
    const chunk = Math.floor(y / CHUNK) * this.across + Math.floor(x / CHUNK);
    this.recorder?.touch(name, chunk);
    if (name === "territory") this.political?.touch(chunk);
    plane[at] = value;
    this.dirty[PLANE_LAYERS[name]].add(chunk);
    return true;
  }

  // Cells x0 to x1 (both included) of row y take one value. Returns how many
  // were inside the map (changed or not).
  fillRow(name, y, x0, x1, value) {
    if (y < 0 || y >= this.height) return 0;
    const from = Math.max(0, x0), to = Math.min(this.width - 1, x1);
    if (to < from) return 0;
    const plane = this.plane(name), layer = PLANE_LAYERS[name];
    const cy = Math.floor(y / CHUNK);
    for (let cx = Math.floor(from / CHUNK); cx <= Math.floor(to / CHUNK); cx += 1) {
      const chunk = cy * this.across + cx;
      this.recorder?.touch(name, chunk);
      if (name === "territory") this.political?.touch(chunk);
      this.dirty[layer].add(chunk);
    }
    plane.fill(value, y * this.stride + from, y * this.stride + to + 1);
    return to - from + 1;
  }

  // --- chunks, whole: what undo keeps and puts back ---

  chunkPlace(chunk) {
    return { x: (chunk % this.across) * CHUNK, y: Math.floor(chunk / this.across) * CHUNK };
  }

  // A copy of one chunk's values of a plane (CELLS of them).
  chunkValues(name, chunk) {
    const plane = this.plane(name);
    const out = new plane.constructor(CELLS);
    const { x, y } = this.chunkPlace(chunk);
    for (let row = 0; row < CHUNK; row += 1) {
      const from = (y + row) * this.stride + x;
      out.set(plane.subarray(from, from + CHUNK), row * CHUNK);
    }
    return out;
  }

  // Put values back into a chunk: all of them (`index` null), or those at the
  // cell numbers in `index`. Not recorded: this is undo and redo themselves.
  putChunkValues(name, chunk, index, values) {
    if (name === "territory") this.political?.touch(chunk);
    const plane = this.plane(name);
    const { x, y } = this.chunkPlace(chunk);
    if (index) {
      for (let i = 0; i < index.length; i += 1) {
        const cell = index[i];
        plane[(y + (cell >> 6)) * this.stride + x + (cell & 63)] = values[i];
      }
    } else {
      for (let row = 0; row < CHUNK; row += 1) plane.set(values.subarray(row * CHUNK, (row + 1) * CHUNK), (y + row) * this.stride + x);
    }
    this.dirty[PLANE_LAYERS[name]].add(chunk);
  }

  // --- saving ---

  // A chunk's raw bytes as they are stored (format.js), or null when it reads
  // as an absent chunk would (nothing painted, the default elevation).
  chunkRaw(layer, cx, cy) {
    const raw = new Uint8Array(RAW_SIZE);
    const x0 = cx * CHUNK, y0 = cy * CHUNK;
    let plain = true;
    if (layer === "ground") {
      for (let row = 0; row < CHUNK; row += 1) {
        const from = (y0 + row) * this.stride + x0;
        raw.set(this.terrain.subarray(from, from + CHUNK), row * CHUNK);
        raw.set(this.elevation.subarray(from, from + CHUNK), CELLS + row * CHUNK);
      }
      for (let i = 0; i < CELLS && plain; i += 1) plain = raw[i] === 0 && raw[CELLS + i] === this.defaultElevation;
    } else {
      const values = new Uint16Array(raw.buffer);
      const territory = this.territories();
      for (let row = 0; row < CHUNK; row += 1) {
        const from = (y0 + row) * this.stride + x0;
        values.set(territory.subarray(from, from + CHUNK), row * CHUNK);
      }
      for (let i = 0; i < CELLS && plain; i += 1) plain = values[i] === 0;
    }
    return plain ? null : raw;
  }

  // The chunks to save for a layer, as [{ cx, cy }], and what to call once
  // they're stored: only chunks not changed again meanwhile stop being dirty.
  takeDirty(layer) {
    const taken = [...this.dirty[layer]];
    this.dirty[layer] = new Set();
    return {
      chunks: taken.map((n) => ({ cx: n % this.across, cy: Math.floor(n / this.across) })),
      putBack: () => { for (const n of taken) this.dirty[layer].add(n); },
    };
  }

  get unsaved() {
    return this.dirty.ground.size + this.dirty.political.size;
  }
}

export const LAYER_KINDS = { ground: GROUND, political: POLITICAL };

// The region files a set of chunks is in, as [[rx, ry]].
export function regionsOf(chunks) {
  const seen = new Map();
  for (const { cx, cy } of chunks) {
    const rx = Math.floor(cx / REGION_SIDE), ry = Math.floor(cy / REGION_SIDE);
    seen.set(`${rx}.${ry}`, [rx, ry]);
  }
  return [...seen.values()];
}
