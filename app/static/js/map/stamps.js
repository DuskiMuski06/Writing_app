// Stamps on a map: small pictures placed on the cells (peaks, trees, towns…),
// one picture pixel a cell. The instances are the map's (overlays.json:
// { id, stamp, x, y, flip }, x and y the top-left cell); the pictures are the
// world's library (map/library.js).
//
// They are drawn as a layer of tiles of their own over the ground's, the same
// tiles the renderer uses (map/tiles.js), kept in a cache with a byte budget.
// A tile is drawn on the page's thread the first time it's in view: a few
// drawImage calls each, with a share of time per frame so a view full of
// stamps never holds a frame up. A uniform grid finds a tile's stamps.
import { LruCache } from "../lrucache.js";
import { SpatialGrid } from "../spatialgrid.js";
import { MAX_LEVEL, TILE, tileCells } from "./tiles.js";

const CACHE_BYTES = 24 * 1024 * 1024;
const TILE_BYTES = TILE * TILE * 4;
const FRAME_MS = 4;          // time a frame may spend drawing stamp tiles
const MISSING = 5;           // cells a side: what a stamp whose picture is gone takes up
const EMPTY = Symbol("empty");

const keyOf = (level, tx, ty) => (level * 64 + ty) * 64 + tx;

// A built-in stamp's picture from its data: rows of letters, one a pixel.
export function spriteFromRows(rows, palette) {
  const width = rows[0].length, height = rows.length;
  const canvas = new OffscreenCanvas(width, height);
  const image = new ImageData(width, height);
  const colours = new Map(Object.entries(palette).map(([letter, hex]) => {
    const value = parseInt(hex.slice(1), 16);
    return [letter, [value >> 16 & 255, value >> 8 & 255, value & 255]];
  }));
  rows.forEach((row, y) => {
    for (let x = 0; x < width; x += 1) {
      const colour = colours.get(row[x]);
      if (colour) image.data.set([...colour, 255], (y * width + x) * 4);
    }
  });
  canvas.getContext("2d").putImageData(image, 0, 0);
  return canvas;
}

export class StampLayer {
  // sizes: (stamp id) -> { width, height } or null; picture: (stamp id) -> a
  // canvas or bitmap, or null while it isn't loaded (or is gone).
  constructor({ sizes, picture, colour = "#808080" }) {
    Object.assign(this, { sizes, picture, colour });
    this.byId = new Map();
    this.grid = new SpatialGrid(TILE);
    this.cache = new LruCache({ maxBytes: CACHE_BYTES });
    this.waiting = false;
    this.frameStart = 0;
  }

  get bytes() { return this.cache.bytes; }
  get count() { return this.byId.size; }

  sizeOf(instance) {
    return this.sizes(instance.stamp) || { width: MISSING, height: MISSING };
  }

  set(instances) {
    this.byId = new Map();
    this.grid.clear();
    this.cache.clear();
    for (const instance of instances) this.insert(instance);
  }

  insert(instance) {
    const { width, height } = this.sizeOf(instance);
    this.byId.set(instance.id, instance);
    this.grid.insert(instance.id, instance.x, instance.y, width, height);
  }

  add(instances) {
    for (const instance of instances) {
      if (this.byId.has(instance.id)) this.remove([instance.id]);
      this.insert(instance);
      this.forget(instance);
    }
  }

  // Returns the instances taken away.
  remove(ids) {
    const gone = [];
    for (const id of ids) {
      const instance = this.byId.get(id);
      if (!instance) continue;
      this.byId.delete(id);
      this.grid.remove(id);
      this.forget(instance);
      gone.push(instance);
    }
    return gone;
  }

  // The tiles an instance shows in are drawn again.
  forget(instance) {
    const { width, height } = this.sizeOf(instance);
    for (let level = 0; level <= MAX_LEVEL; level += 1) {
      const size = tileCells(level);
      for (let ty = Math.max(0, Math.floor(instance.y / size)); ty <= Math.floor((instance.y + height - 1) / size); ty += 1) {
        for (let tx = Math.max(0, Math.floor(instance.x / size)); tx <= Math.floor((instance.x + width - 1) / size); tx += 1) {
          this.cache.delete(keyOf(level, tx, ty));
        }
      }
    }
  }

  // Pictures arrived or changed: everything is drawn again (the index too,
  // since a picture's size places it).
  refresh() {
    this.set([...this.byId.values()]);
  }

  // The stamps whose box holds a cell, the one drawn last (on top) first.
  at(x, y) {
    // The cell's middle: the grid counts a box that only touches as a hit.
    return this.inOrder(this.grid.queryRect(x + 0.5, y + 0.5, 0, 0)).reverse();
  }

  inRect(x, y, width, height) {
    return this.inOrder(this.grid.queryRect(x, y, width, height));
  }

  // Drawing order: the stamp whose foot is further down the map is drawn later,
  // so it stands in front; then left to right; then by id, so it never flickers.
  inOrder(ids) {
    return ids.map((id) => this.byId.get(id)).filter(Boolean).sort((a, b) => {
      const footA = a.y + this.sizeOf(a).height, footB = b.y + this.sizeOf(b).height;
      return footA - footB || a.x - b.x || (a.id < b.id ? -1 : 1);
    });
  }

  startFrame() {
    this.frameStart = performance.now();
    this.waiting = false;
  }

  // A tile's stamps as a canvas of TILE x TILE pixels; null when it has none,
  // or when this frame has spent its share of time (`waiting` is then set).
  tile(level, tx, ty) {
    const key = keyOf(level, tx, ty);
    const kept = this.cache.get(key);
    if (kept !== undefined) return kept === EMPTY ? null : kept;
    if (!this.byId.size) return null;
    if (performance.now() - this.frameStart > FRAME_MS) {
      this.waiting = true;
      return null;
    }
    const cells = tileCells(level), step = 1 << level;
    const x0 = tx * cells, y0 = ty * cells;
    const found = this.inRect(x0, y0, cells, cells);
    if (!found.length) {
      this.cache.set(key, EMPTY, 0);
      return null;
    }
    const canvas = new OffscreenCanvas(TILE, TILE);
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    for (const instance of found) {
      const { width, height } = this.sizeOf(instance);
      const picture = this.picture(instance.stamp);
      const dx = (instance.x - x0) / step, dy = (instance.y - y0) / step, dw = width / step, dh = height / step;
      if (!picture) {
        // Its picture isn't here (still loading, or deleted from the library): a plain mark.
        ctx.strokeStyle = this.colour;
        ctx.lineWidth = Math.max(1 / step, 0.5);
        ctx.strokeRect(dx + 0.5 / step, dy + 0.5 / step, Math.max(dw - 1 / step, 0.5), Math.max(dh - 1 / step, 0.5));
      } else if (instance.flip) {
        ctx.save();
        ctx.translate(dx + dw, dy);
        ctx.scale(-1, 1);
        ctx.drawImage(picture, 0, 0, dw, dh);
        ctx.restore();
      } else ctx.drawImage(picture, dx, dy, dw, dh);
    }
    this.cache.set(key, canvas, TILE_BYTES);
    return canvas;
  }
}
