// Overlay layers, as plain data and arithmetic: what's in a layer, when it
// shows, the geometry of its pins, regions, paths and labels, and which of them
// is under a point. Nothing here touches the page (map/pins.js draws them,
// map/placing.js edits them), so it runs under Node too.
//
// A layer (overlays.json, app/maps.py OverlayLayer):
//   { id, name, visible, locked, opacity, min_zoom, max_zoom, pins, regions, paths, labels }
//   min_zoom / max_zoom: 0 for no limit, else one of the zoom steps
// Places are in cells (fractions allowed): a pin's and a label's point, a
// region's and a path's points. Later layers are drawn over earlier ones.

export const PIN_SHAPES = ["dot", "square", "triangle", "diamond", "star", "flag", "ring", "cross"];
export const ITEM_KINDS = ["pins", "regions", "paths", "labels"];
export const KIND_NAMES = { pins: "pin", regions: "region", paths: "path", labels: "label" };
export const LIMITS = { pins: 10_000, regions: 2_000, paths: 2_000, labels: 5_000 };
export const MAX_LAYERS = 64;

const newId = (prefix) => `${prefix}-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
export const itemId = (kind) => newId({ pins: "pin", regions: "rg", paths: "pa", labels: "lb" }[kind]);

export function newLayer(name) {
  return { id: newId("ly"), name, visible: true, locked: false, opacity: 1, min_zoom: 0, max_zoom: 0, pins: [], regions: [], paths: [], labels: [] };
}

// A layer as overlays.json may have it from before Phase 5: every list there.
export function fullLayer(layer) {
  return { visible: true, locked: false, opacity: 1, min_zoom: 0, max_zoom: 0, ...layer, ...Object.fromEntries(ITEM_KINDS.map((k) => [k, layer[k] || []])) };
}

// Whether a layer is drawn at a zoom.
export function layerShows(layer, zoom) {
  return layer.visible && (!layer.min_zoom || zoom >= layer.min_zoom) && (!layer.max_zoom || zoom <= layer.max_zoom);
}

// A name for a new layer: "Layer 1", "Layer 2"… the first number not taken.
export function nextLayerName(layers) {
  const taken = new Set(layers.map((layer) => layer.name));
  for (let n = layers.length + 1; ; n += 1) if (!taken.has(`Layer ${n}`)) return `Layer ${n}`;
}

// --- geometry (in cells) ---

export function bounds(points) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of points) {
    if (x < x0) x0 = x;
    if (x > x1) x1 = x;
    if (y < y0) y0 = y;
    if (y > y1) y1 = y;
  }
  return { x0, y0, x1, y1 };
}

// Inside a polygon (even-odd rule): a point on the edge may fall either way.
export function insidePolygon(x, y, points) {
  let inside = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i, i += 1) {
    const [xi, yi] = points[i], [xj, yj] = points[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

export function segmentDistance(px, py, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay;
  const length = dx * dx + dy * dy;
  const t = length ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / length)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

// The nearest distance from a point to a line through points (closed: back to the first).
export function lineDistance(x, y, points, closed = false) {
  let best = Infinity;
  const n = points.length;
  for (let i = 0; i < n - (closed ? 0 : 1); i += 1) {
    const [ax, ay] = points[i], [bx, by] = points[(i + 1) % n];
    best = Math.min(best, segmentDistance(x, y, ax, ay, bx, by));
  }
  return n === 1 ? Math.hypot(x - points[0][0], y - points[0][1]) : best;
}

// A line's length in cells, through its points in order.
export function lineLength(points) {
  let total = 0;
  for (let i = 1; i < points.length; i += 1) total += Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]);
  return total;
}

// The place that stands for an item (a list's "centre on it"): a pin's or a
// label's point, the middle of a region's or a path's box.
export function placeOf(kind, item) {
  if (kind === "pins" || kind === "labels") return { x: item.x, y: item.y };
  const box = bounds(item.points);
  return { x: (box.x0 + box.x1) / 2, y: (box.y0 + box.y1) / 2 };
}

// An item moved by (dx, dy) cells, as a new object.
export function movedItem(kind, item, dx, dy) {
  if (kind === "pins" || kind === "labels") return { ...item, x: item.x + dx, y: item.y + dy };
  return { ...item, points: item.points.map(([x, y]) => [x + dx, y + dy]) };
}

// Kept on the map (whole or fractional cells within 0..width, 0..height).
export function clampPoint([x, y], width, height) {
  return [Math.max(0, Math.min(width, x)), Math.max(0, Math.min(height, y))];
}

// --- pins close together ---

// Pins whose screen places fall in the same square of `size` pixels are drawn
// as one cluster with a count. Squares are counted from the map's corner, so
// clusters don't jump about while panning. Returns
// [{ x, y, pins: [index, …] }] with x, y the members' mean screen place.
//   places: [[x, y], …] screen pixels, in the order the pins are listed
export function clusterPins(places, size, originX = 0, originY = 0) {
  const squares = new Map();
  places.forEach(([x, y], index) => {
    const key = `${Math.floor((x - originX) / size)},${Math.floor((y - originY) / size)}`;
    let square = squares.get(key);
    if (!square) squares.set(key, square = { sx: 0, sy: 0, pins: [] });
    square.sx += x;
    square.sy += y;
    square.pins.push(index);
  });
  return [...squares.values()].map(({ sx, sy, pins }) => ({ x: sx / pins.length, y: sy / pins.length, pins }));
}

// --- what's under a point ---

// The topmost item at a cell place: later layers first, and in a layer labels,
// then pins, then paths, then regions (what's drawn last is on top). Hidden
// layers and those out of their zoom range are skipped; locked ones too unless
// `locked`. `reach` is how near counts, in cells (a few screen pixels);
// `labelBox(label)` gives a label's half-width and half-height in cells (its
// text has a size on screen), by default a rough guess from its length.
// Returns { layer, kind, item } or null.
export function itemAt(layers, x, y, zoom, { reach = 0.5, labelBox = null, locked = false } = {}) {
  const extent = labelBox || ((label) => ({ w: reach * Math.max(1, label.text.length / 2), h: reach }));
  for (let l = layers.length - 1; l >= 0; l -= 1) {
    const layer = layers[l];
    if (!layerShows(layer, zoom) || (layer.locked && !locked)) continue;
    for (let i = layer.labels.length - 1; i >= 0; i -= 1) {
      const item = layer.labels[i];
      const { w, h } = extent(item);
      if (Math.abs(item.x - x) <= w && Math.abs(item.y - y) <= h) return { layer, kind: "labels", item };
    }
    for (let i = layer.pins.length - 1; i >= 0; i -= 1) {
      const item = layer.pins[i];
      if (Math.hypot(item.x - x, item.y - y) <= reach) return { layer, kind: "pins", item };
    }
    for (let i = layer.paths.length - 1; i >= 0; i -= 1) {
      const item = layer.paths[i];
      if (lineDistance(x, y, item.points) <= reach) return { layer, kind: "paths", item };
    }
    for (let i = layer.regions.length - 1; i >= 0; i -= 1) {
      const item = layer.regions[i];
      if (insidePolygon(x, y, item.points) || lineDistance(x, y, item.points, true) <= reach) return { layer, kind: "regions", item };
    }
  }
  return null;
}

// Every item of the unlocked, shown layers inside a box of cells (a pin or a
// label by its point; a region or a path when all of it is inside).
export function itemsIn(layers, box, zoom) {
  const found = [];
  const within = (x, y) => x >= box.x0 && x <= box.x1 && y >= box.y0 && y <= box.y1;
  for (const layer of layers) {
    if (!layerShows(layer, zoom) || layer.locked) continue;
    for (const kind of ITEM_KINDS) {
      for (const item of layer[kind]) {
        const inside = kind === "pins" || kind === "labels" ? within(item.x, item.y) : item.points.every(([px, py]) => within(px, py));
        if (inside) found.push({ layer, kind, item });
      }
    }
  }
  return found;
}

// The vertex of a region or path nearest a place, within `reach` cells, or -1.
export function vertexAt(points, x, y, reach) {
  let best = -1, distance = reach;
  points.forEach(([px, py], index) => {
    const d = Math.hypot(px - x, py - y);
    if (d <= distance) {
      best = index;
      distance = d;
    }
  });
  return best;
}

// Where a new vertex goes when a line is clicked: after the point that starts
// the nearest segment (closed: the last segment runs back to the first point).
export function insertAt(points, x, y, closed = false) {
  let best = 0, distance = Infinity;
  const n = points.length;
  for (let i = 0; i < n - (closed ? 0 : 1); i += 1) {
    const [ax, ay] = points[i], [bx, by] = points[(i + 1) % n];
    const d = segmentDistance(x, y, ax, ay, bx, by);
    if (d < distance) {
      best = i + 1;
      distance = d;
    }
  }
  return best;
}
