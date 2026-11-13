// Draws a map onto one canvas from cached tile pictures.
//
// Tiles (map/tiles.js) are made in workers from the model's cells and kept as
// ImageBitmaps in a cache with a byte budget, least recently drawn out first.
// A frame draws only the tiles in view, enlarged by whole numbers with no
// smoothing. A tile that isn't ready yet is drawn from a coarser one that is;
// the coarsest level is made for the whole map as it loads and never dropped,
// so there is always something to show (and the minimap is drawn from it).
// Changed cells mark their tiles stale: the old picture stays up until the new
// one arrives.
//
// Positions are in the canvas's own pixels (device pixels), so a cell is always
// a whole number of them whatever the screen's scaling.
import { LruCache } from "../lrucache.js";
import { MAX_LEVEL, TILE, ZOOMS, fitZoom, levelOf, stepZoom, tileCells, tileCount, tilePixels, visibleTiles } from "./tiles.js";

const TILE_BYTES = TILE * TILE * 4;
const CACHE_BYTES = 96 * 1024 * 1024;   // about 5,800 tiles; with the cells this keeps a 4096 map near 170 MB
const BATCH = 16;                        // tiles in one worker job
const GRID_FROM = 6;                     // zoom from which cell lines can be drawn
const KEEP_IN_VIEW = 48;                 // px of the map that can't be panned out of view

const keyOf = (level, tx, ty) => (level * 64 + ty) * 64 + tx;   // at most 64 tiles a side

export class MapRenderer {
  // pool: a WorkerPool of workers/mapchunks.js. ready(x, y, size): whether the
  // cells of that square have all been loaded. colours: { paper, edge, grid }.
  constructor(canvas, model, pool, { palette, colours, ready = () => true, onFrame = null }) {
    Object.assign(this, { canvas, model, pool, palette, colours, ready, onFrame });
    this.ctx = canvas.getContext("2d", { alpha: true });
    this.left = 0;
    this.top = 0;
    this.zoom = 1;
    this.grid = false;
    this.cache = new LruCache({ maxBytes: CACHE_BYTES, onEvict: (_key, bitmap) => bitmap.close() });
    this.base = new Map();       // key -> bitmap, the coarsest level: kept
    this.stale = new Set();      // keys whose cells changed since their picture was made
    this.flying = new Set();     // keys being made now
    this.baseWanted = new Set(); // coarsest tiles to make whether in view or not
    this.jobs = 0;
    this.frame = 0;
    this.alive = true;
    this.lastDraw = 0;           // ms the last frame's drawing took
    this.frames = 0;
  }

  // --- the view ---

  get centre() {
    return {
      x: (this.canvas.width / 2 - this.left) / this.zoom,
      y: (this.canvas.height / 2 - this.top) / this.zoom,
    };
  }

  cellAt(px, py) {
    return { x: (px - this.left) / this.zoom, y: (py - this.top) / this.zoom };
  }

  setView(left, top, zoom = this.zoom) {
    const { width, height } = this.canvas;
    const mapWidth = this.model.width * zoom, mapHeight = this.model.height * zoom;
    const keep = Math.min(KEEP_IN_VIEW, mapWidth, mapHeight);
    this.zoom = zoom;
    this.left = Math.round(Math.max(keep - mapWidth, Math.min(width - keep, left)));
    this.top = Math.round(Math.max(keep - mapHeight, Math.min(height - keep, top)));
    this.requestDraw();
  }

  centreOn(x, y, zoom = this.zoom) {
    this.setView(this.canvas.width / 2 - x * zoom, this.canvas.height / 2 - y * zoom, zoom);
  }

  panBy(dx, dy) {
    this.setView(this.left + dx, this.top + dy);
  }

  // Zoom keeping the cell under the canvas pixel (px, py) where it is.
  zoomAt(zoom, px = this.canvas.width / 2, py = this.canvas.height / 2) {
    if (zoom === this.zoom) return;
    const cell = this.cellAt(px, py);
    this.setView(px - cell.x * zoom, py - cell.y * zoom, zoom);
  }

  zoomStep(direction, px, py) {
    this.zoomAt(stepZoom(this.zoom, direction), px, py);
  }

  fit() {
    const zoom = fitZoom(this.model.width, this.model.height, this.canvas.width, this.canvas.height);
    this.centreOn(this.model.width / 2, this.model.height / 2, zoom);
  }

  // The canvas takes the size of its box, in device pixels; the middle stays put.
  resize() {
    const scale = window.devicePixelRatio || 1;
    const width = Math.max(1, Math.round(this.canvas.clientWidth * scale));
    const height = Math.max(1, Math.round(this.canvas.clientHeight * scale));
    if (width === this.canvas.width && height === this.canvas.height) return false;
    const middle = this.centre;
    this.canvas.width = width;
    this.canvas.height = height;
    this.centreOn(middle.x, middle.y);
    return true;
  }

  // --- tiles ---

  // Cells changed (painted, or loaded again): their tiles at every level are
  // made again. `margin` cells more on each side, for when a tile's edge is
  // drawn from its neighbours' cells too.
  invalidateCells(x, y, width, height, margin = 0) {
    for (let level = 0; level <= MAX_LEVEL; level += 1) {
      const size = tileCells(level);
      const x0 = Math.max(0, Math.floor((x - margin) / size)), y0 = Math.max(0, Math.floor((y - margin) / size));
      const x1 = Math.min(tileCount(this.model.width, level), Math.floor((x + width - 1 + margin) / size) + 1);
      const y1 = Math.min(tileCount(this.model.height, level), Math.floor((y + height - 1 + margin) / size) + 1);
      for (let ty = y0; ty < y1; ty += 1) {
        for (let tx = x0; tx < x1; tx += 1) {
          const key = keyOf(level, tx, ty);
          if (level === MAX_LEVEL) this.baseWanted.add(key);
          if (this.cache.has(key) || this.base.has(key) || this.flying.has(key)) this.stale.add(key);
        }
      }
    }
    this.requestDraw();
  }

  setPalette(palette) {
    this.palette = palette;
    this.invalidateCells(0, 0, this.model.width, this.model.height);
  }

  bitmap(level, key) {
    return level === MAX_LEVEL ? this.base.get(key) : this.cache.get(key);
  }

  has(level, key) {
    return level === MAX_LEVEL ? this.base.has(key) : this.cache.has(key);
  }

  // Send what's missing to the workers: tiles in view first, nearest the middle
  // first, then the coarsest level's.
  pump(wanted) {
    const limit = this.pool.size + 1;
    let queue = wanted;
    while (this.jobs < limit) {
      if (!queue.length) {
        if (queue === this.baseQueue) return;
        queue = this.baseQueue = [...this.baseWanted]
          .filter((key) => !this.flying.has(key))
          .map((key) => ({ level: MAX_LEVEL, tx: key % 64, ty: Math.floor(key / 64) % 64, key }))
          .filter((tile) => this.ready(tile.tx * tileCells(MAX_LEVEL), tile.ty * tileCells(MAX_LEVEL), tileCells(MAX_LEVEL)));
        if (!queue.length) return;
      }
      const level = queue[0].level;
      const batch = [];
      while (queue.length && queue[0].level === level && batch.length < BATCH) batch.push(queue.shift());
      this.send(level, batch);
    }
  }

  send(level, batch) {
    const size = tileCells(level);
    const tiles = batch.map(({ key, tx, ty }) => {
      this.flying.add(key);
      this.stale.delete(key);        // the cells are read now; a later change marks it again
      this.baseWanted.delete(key);
      return { key, cells: this.model.terrainWindow(tx * size, ty * size, size) };
    });
    this.jobs += 1;
    this.pool.run({ op: "tiles", level, palette: this.palette, tiles }, { transfer: tiles.map((tile) => tile.cells.buffer) })
      .then((made) => {
        for (const { key, bitmap } of made) {
          this.flying.delete(key);
          if (!this.alive) bitmap.close();
          else if (level === MAX_LEVEL) {
            this.base.get(key)?.close();
            this.base.set(key, bitmap);
          } else this.cache.set(key, bitmap, TILE_BYTES);
        }
      }, () => {
        for (const { key } of batch) {
          this.flying.delete(key);
          if (level === MAX_LEVEL) this.baseWanted.add(key);
        }
      })
      .finally(() => {
        this.jobs -= 1;
        if (this.alive) this.requestDraw();
      });
  }

  // --- drawing ---

  requestDraw() {
    if (this.frame || !this.alive) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      this.draw();
    });
  }

  draw() {
    const started = performance.now();
    const { ctx, canvas, model, zoom, left, top } = this;
    const viewWidth = canvas.width, viewHeight = canvas.height;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, viewWidth, viewHeight);
    ctx.imageSmoothingEnabled = false;
    const mapWidth = Math.round(model.width * zoom), mapHeight = Math.round(model.height * zoom);
    ctx.fillStyle = this.colours.paper;
    ctx.fillRect(left, top, mapWidth, mapHeight);

    // Tiles are padded to whole chunks: nothing is drawn past the map's own edge.
    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top, mapWidth, mapHeight);
    ctx.clip();
    const { level, x0, y0, x1, y1 } = visibleTiles({ left, top, zoom, viewWidth, viewHeight, width: model.width, height: model.height });
    const size = tilePixels(zoom), cells = tileCells(level);
    const wanted = [];
    const midX = (viewWidth / 2 - left) / size, midY = (viewHeight / 2 - top) / size;
    for (let ty = y0; ty < y1; ty += 1) {
      for (let tx = x0; tx < x1; tx += 1) {
        const key = keyOf(level, tx, ty);
        const bitmap = this.bitmap(level, key);
        if (bitmap) ctx.drawImage(bitmap, left + tx * size, top + ty * size, size, size);
        else this.drawCoarser(level, tx, ty, left + tx * size, top + ty * size, size);
        if ((!bitmap || this.stale.has(key)) && !this.flying.has(key) && this.ready(tx * cells, ty * cells, cells)) {
          wanted.push({ level, tx, ty, key, far: (tx + 0.5 - midX) ** 2 + (ty + 0.5 - midY) ** 2 });
        }
      }
    }
    ctx.restore();
    if (this.grid && zoom >= GRID_FROM) this.drawGrid(mapWidth, mapHeight);
    ctx.strokeStyle = this.colours.edge;
    ctx.lineWidth = 1;
    ctx.strokeRect(left - 0.5, top - 0.5, mapWidth + 1, mapHeight + 1);

    wanted.sort((a, b) => a.far - b.far);
    this.baseQueue = null;
    this.pump(wanted);
    this.lastDraw = performance.now() - started;
    this.frames += 1;
    this.onFrame?.();
  }

  // The part of a coarser tile that covers this one, enlarged, until its own is made.
  drawCoarser(level, tx, ty, x, y, size) {
    for (let up = level + 1; up <= MAX_LEVEL; up += 1) {
      const span = 1 << (up - level);
      const bitmap = up === MAX_LEVEL
        ? this.base.get(keyOf(up, Math.floor(tx / span), Math.floor(ty / span)))
        : this.cache.peek(keyOf(up, Math.floor(tx / span), Math.floor(ty / span)));
      if (bitmap) {
        const part = TILE / span;
        this.ctx.drawImage(bitmap, (tx % span) * part, (ty % span) * part, part, part, x, y, size, size);
        return;
      }
    }
  }

  drawGrid(mapWidth, mapHeight) {
    const { ctx, canvas, zoom, left, top } = this;
    const x0 = Math.max(0, Math.floor(-left / zoom)), x1 = Math.min(this.model.width, Math.ceil((canvas.width - left) / zoom));
    const y0 = Math.max(0, Math.floor(-top / zoom)), y1 = Math.min(this.model.height, Math.ceil((canvas.height - top) / zoom));
    const fromX = Math.max(0, left), toX = Math.min(canvas.width, left + mapWidth);
    const fromY = Math.max(0, top), toY = Math.min(canvas.height, top + mapHeight);
    ctx.fillStyle = this.colours.grid;
    for (let x = x0 + 1; x < x1; x += 1) ctx.fillRect(left + x * zoom, fromY, 1, toY - fromY);
    for (let y = y0 + 1; y < y1; y += 1) ctx.fillRect(fromX, top + y * zoom, toX - fromX, 1);
  }

  // The whole map, from the coarsest tiles, into another canvas's context
  // (the minimap) at `scale` pixels a cell.
  drawOverview(ctx, scale) {
    const cells = tileCells(MAX_LEVEL), size = cells * scale;
    ctx.imageSmoothingEnabled = false;
    for (const [key, bitmap] of this.base) {
      const tx = key % 64, ty = Math.floor(key / 64) % 64;
      ctx.drawImage(bitmap, tx * size, ty * size, size, size);
    }
  }

  // Tiles in view that are still missing or out of date (0 = the picture is whole).
  get pending() {
    const { level, x0, y0, x1, y1 } = visibleTiles({
      left: this.left, top: this.top, zoom: this.zoom, viewWidth: this.canvas.width, viewHeight: this.canvas.height,
      width: this.model.width, height: this.model.height,
    });
    let count = 0;
    for (let ty = y0; ty < y1; ty += 1) {
      for (let tx = x0; tx < x1; tx += 1) {
        const key = keyOf(level, tx, ty);
        if (!this.has(level, key) || this.stale.has(key) || this.flying.has(key)) count += 1;
      }
    }
    return count;
  }

  get cacheBytes() {
    return this.cache.bytes + this.base.size * TILE_BYTES;
  }

  destroy() {
    this.alive = false;
    cancelAnimationFrame(this.frame);
    this.cache.clear();
    for (const bitmap of this.base.values()) bitmap.close();
    this.base.clear();
  }
}

export { ZOOMS, levelOf };
