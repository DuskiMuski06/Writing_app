// A uniform grid over axis-aligned rectangles: "what is near here?" without
// scanning everything. Used for hit-testing and for finding what to draw in view.

export class SpatialGrid {
  constructor(cellSize = 256) {
    this.cellSize = cellSize > 0 ? cellSize : 256;
    this._items = new Map();   // id -> { x, y, w, h, seq, cells }
    this._cells = new Map();   // "cx,cy" -> { cx, cy, ids: Set }
    this._seq = 0;             // first-insert order, kept across re-inserts
  }

  get size() { return this._items.size; }
  // Occupied cells; empty ones are deleted so moving items can't grow the map forever.
  get cellCount() { return this._cells.size; }

  has(id) { return this._items.has(id); }

  rectOf(id) {
    const it = this._items.get(id);
    return it && { x: it.x, y: it.y, w: it.w, h: it.h };
  }

  insert(id, x, y, w = 0, h = 0) {
    const old = this._items.get(id);
    let seq;
    if (old) { this._unlink(id, old); seq = old.seq; } else seq = this._seq++;
    const it = { x, y, w, h, seq, cells: [] };
    const s = this.cellSize;
    const x1 = Math.floor((x + w) / s), y1 = Math.floor((y + h) / s);
    for (let cy = Math.floor(y / s); cy <= y1; cy++) {
      for (let cx = Math.floor(x / s); cx <= x1; cx++) {
        const key = cx + "," + cy;
        let cell = this._cells.get(key);
        if (!cell) this._cells.set(key, cell = { cx, cy, ids: new Set() });
        cell.ids.add(id);
        it.cells.push(key);
      }
    }
    this._items.set(id, it);   // Map.set on an existing key keeps its place
  }

  remove(id) {
    const it = this._items.get(id);
    if (!it) return false;
    this._unlink(id, it);
    this._items.delete(id);
    return true;
  }

  clear() {
    this._items.clear();
    this._cells.clear();
    this._seq = 0;
  }

  queryPoint(x, y) { return this.queryRect(x, y, 0, 0); }

  // Ids whose rects touch the query rect, in insertion order. The ordering costs a
  // sort of the hits (O(k log k), k = results), which is small for a viewport-sized
  // query; callers that draw in this order get the same picture every time.
  queryRect(x, y, w, h) {
    const s = this.cellSize;
    const cx0 = Math.floor(x / s), cx1 = Math.floor((x + w) / s);
    const cy0 = Math.floor(y / s), cy1 = Math.floor((y + h) / s);
    const seen = new Set();
    const hits = [];
    const visit = (cell) => {
      for (const id of cell.ids) {
        if (seen.has(id)) continue;
        seen.add(id);
        const it = this._items.get(id);
        if (it.x <= x + w && it.x + it.w >= x && it.y <= y + h && it.y + it.h >= y) hits.push({ id, seq: it.seq });
      }
    };
    // A query far bigger than the content: walk what exists, not every empty cell.
    if ((cx1 - cx0 + 1) * (cy1 - cy0 + 1) > this._cells.size) {
      for (const cell of this._cells.values()) {
        if (cell.cx >= cx0 && cell.cx <= cx1 && cell.cy >= cy0 && cell.cy <= cy1) visit(cell);
      }
    } else {
      for (let cy = cy0; cy <= cy1; cy++) {
        for (let cx = cx0; cx <= cx1; cx++) {
          const cell = this._cells.get(cx + "," + cy);
          if (cell) visit(cell);
        }
      }
    }
    hits.sort((a, b) => a.seq - b.seq);
    return hits.map((it) => it.id);
  }

  _unlink(id, it) {
    for (const key of it.cells) {
      const cell = this._cells.get(key);
      cell.ids.delete(id);
      if (!cell.ids.size) this._cells.delete(key);
    }
  }
}
