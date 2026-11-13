// A map's cells in memory: one value per cell for the whole map, in typed
// arrays padded to whole chunks (a 4096 x 4096 map is 16 MiB of terrain, 16 of
// elevation and, once there's a political layer, 32 of territory). Drawing and
// painting read and write these; nothing here touches the page or the server.
//
// Chunks changed since the last save are remembered per layer (`dirty`), so a
// save sends only those.
import { CELLS, CHUNK, GROUND, POLITICAL, RAW_SIZE, REGION_SIDE } from "./format.js";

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
    this.dirty = { ground: new Set(), political: new Set() };   // chunk numbers: cy * across + cx
    this.damaged = [];                        // { layer, cx, cy }: chunks whose saved bytes can't be trusted
  }

  get bytes() {
    return this.terrain.length + this.elevation.length + (this.territory ? this.territory.byteLength : 0);
  }

  territories() {
    this.territory ??= new Uint16Array(this.stride * this.rows);
    return this.territory;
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

  // The terrain of a square of `size` cells from (x, y), as its own array: what
  // a tile is drawn from. Cells outside the map read as unpainted.
  terrainWindow(x, y, size) {
    const out = new Uint8Array(size * size);
    const width = Math.min(size, this.stride - x), height = Math.min(size, this.rows - y);
    for (let row = 0; row < height; row += 1) {
      const from = (y + row) * this.stride + x;
      out.set(this.terrain.subarray(from, from + width), row * size);
    }
    return out;
  }

  inside(x, y) {
    return x >= 0 && y >= 0 && x < this.width && y < this.height;
  }

  // --- changing cells (what painting is made of) ---

  // Each sets one cell and returns whether it changed.
  setTerrain(x, y, value) {
    return this.set(this.terrain, "ground", x, y, value);
  }

  setElevation(x, y, value) {
    return this.set(this.elevation, "ground", x, y, value);
  }

  setTerritory(x, y, value) {
    return this.set(this.territories(), "political", x, y, value);
  }

  set(plane, layer, x, y, value) {
    if (!this.inside(x, y)) return false;
    const at = y * this.stride + x;
    if (plane[at] === value) return false;
    plane[at] = value;
    this.dirty[layer].add(Math.floor(y / CHUNK) * this.across + Math.floor(x / CHUNK));
    return true;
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
