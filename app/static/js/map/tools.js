// The geometry of the painting tools, as plain arithmetic on cell coordinates:
// which cells a line, a brush tip, a rectangle, an ellipse, a flood fill or a
// scatter of stamps covers. Nothing here touches the page or a map's cells
// (map/editor.js applies them), so it runs in a worker and under Node too.
import { cellHash } from "./terrain.js";

export const MAX_BRUSH = 64;

// The cells of a straight line, both ends included (Bresenham): [[x, y], …].
export function lineCells(x0, y0, x1, y1) {
  const cells = [];
  const dx = Math.abs(x1 - x0), dy = -Math.abs(y1 - y0);
  const sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
  let error = dx + dy, x = x0, y = y0;
  for (;;) {
    cells.push([x, y]);
    if (x === x1 && y === y1) break;
    const twice = 2 * error;
    if (twice >= dy) { error += dy; x += sx; }
    if (twice <= dx) { error += dx; y += sy; }
  }
  return cells;
}

// Whether b is the corner of an L made by a, b and c: a freehand line one cell
// wide leaves these out, so it never thickens where it turns ("pixel perfect").
export function isCorner(a, b, c) {
  return (a[0] === b[0] || a[1] === b[1]) && (c[0] === b[0] || c[1] === b[1]) && a[0] !== c[0] && a[1] !== c[1];
}

// A path of cells with its corners taken out.
export function pixelPerfect(path) {
  const out = [];
  for (let i = 0; i < path.length; i += 1) {
    if (out.length && i + 1 < path.length && isCorner(out[out.length - 1], path[i], path[i + 1])) continue;
    out.push(path[i]);
  }
  return out;
}

// A brush tip of `size` cells across, as rows of cells around the cell under
// the pointer: [{ dy, x0, x1 }] (x0 and x1 included, counted from that cell).
// Round: the cells whose middle is inside a circle a little narrower than
// that width, so a round tip of 3 is a plus, not a square (the usual pixel-art
// shapes: 1, 4, 5, 12, 21… cells for sizes 1 to 5).
const tips = new Map();
export function tipSpans(size, round = false) {
  const key = size * 2 + (round ? 1 : 0);
  if (tips.has(key)) return tips.get(key);
  const lead = Math.floor(size / 2);          // cells before the pointer's
  const spans = [];
  if (!round) {
    for (let j = 0; j < size; j += 1) spans.push({ dy: j - lead, x0: -lead, x1: size - 1 - lead });
  } else {
    const middle = (size - 1) / 2, reach = (size / 2) ** 2 - size / 4;   // quarters: exact in binary
    for (let j = 0; j < size; j += 1) {
      let first = -1, last = -1;
      for (let i = 0; i < size; i += 1) {
        if ((i - middle) ** 2 + (j - middle) ** 2 <= reach) {
          if (first < 0) first = i;
          last = i;
        }
      }
      if (first >= 0) spans.push({ dy: j - lead, x0: first - lead, x1: last - lead });
    }
  }
  tips.set(key, spans);
  return spans;
}

// A rectangle between two corner cells, as rows: [{ y, x0, x1 }]. Not filled:
// its outline, one cell thick.
export function rectSpans(ax, ay, bx, by, filled = false) {
  const x0 = Math.min(ax, bx), x1 = Math.max(ax, bx), y0 = Math.min(ay, by), y1 = Math.max(ay, by);
  const spans = [];
  for (let y = y0; y <= y1; y += 1) {
    if (filled || y === y0 || y === y1 || x1 - x0 < 2) spans.push({ y, x0, x1 });
    else spans.push({ y, x0, x1: x0 }, { y, x0: x1, x1 });
  }
  return spans;
}

// An ellipse inside the rectangle between two corner cells, as rows. A cell is
// in it when its middle is; the outline is the cells of the filled ellipse
// with a cell outside it above, below, left or right.
export function ellipseSpans(ax, ay, bx, by, filled = false) {
  const x0 = Math.min(ax, bx), x1 = Math.max(ax, bx), y0 = Math.min(ay, by), y1 = Math.max(ay, by);
  const a = (x1 - x0 + 1) / 2, b = (y1 - y0 + 1) / 2, cx = x0 + a, cy = y0 + b;
  const rows = [];
  for (let y = y0; y <= y1; y += 1) {
    // The one or two rows through the middle reach the box's sides, so the shape
    // always touches all four (a flat ellipse sampled at its rows' middles wouldn't).
    const t = Math.abs(y + 0.5 - cy) <= 0.5 ? 1 : 1 - ((y + 0.5 - cy) / b) ** 2;
    const half = a * Math.sqrt(Math.max(0, t));
    // Never empty: the box's own height says this row is part of the shape.
    const left = Math.min(Math.ceil(cx - half - 0.5), Math.floor(cx - 0.5));
    const right = Math.max(Math.floor(cx + half - 0.5), Math.ceil(cx - 0.5));
    rows.push({ y, x0: Math.max(x0, left), x1: Math.min(x1, right) });
  }
  if (filled) return rows;
  const spans = [];
  rows.forEach((row, i) => {
    const above = rows[i - 1], below = rows[i + 1];
    const from = above && below ? Math.max(row.x0 + 1, above.x0, below.x0) : Infinity;
    const to = above && below ? Math.min(row.x1 - 1, above.x1, below.x1) : -Infinity;
    if (from > to) spans.push(row);
    else spans.push({ y: row.y, x0: row.x0, x1: from - 1 }, { y: row.y, x0: to + 1, x1: row.x1 });
  });
  return spans;
}

// Flood fill from (x, y): every cell joined to it (above, below, left, right)
// that holds the same value. Returns the rows it covers as an Int32Array of
// [y, x0, x1, y, x0, x1, …] (x1 included) and how many cells that is.
//   plane: one value per cell, rows of `stride`; it is written on (the filled
//     cells are marked), so pass a copy
export function floodSpans(plane, stride, width, height, x, y) {
  if (x < 0 || y < 0 || x >= width || y >= height) return { spans: new Int32Array(0), cells: 0 };
  const target = plane[y * stride + x];
  const mark = target === 255 ? 254 : 255;   // any other value: the filled cells stop matching
  let spans = new Int32Array(3 * 1024), used = 0, cells = 0;
  const stack = [x, y];
  while (stack.length) {
    const sy = stack.pop(), sx = stack.pop();
    const row = sy * stride;
    if (plane[row + sx] !== target) continue;
    let left = sx, right = sx;
    while (left > 0 && plane[row + left - 1] === target) left -= 1;
    while (right < width - 1 && plane[row + right + 1] === target) right += 1;
    plane.fill(mark, row + left, row + right + 1);
    if (used + 3 > spans.length) {
      const grown = new Int32Array(spans.length * 2);
      grown.set(spans);
      spans = grown;
    }
    spans[used] = sy; spans[used + 1] = left; spans[used + 2] = right;
    used += 3;
    cells += right - left + 1;
    // One seed for each run of matching cells in the rows above and below.
    for (const ny of [sy - 1, sy + 1]) {
      if (ny < 0 || ny >= height) continue;
      const other = ny * stride;
      let inRun = false;
      for (let i = left; i <= right; i += 1) {
        const match = plane[other + i] === target;
        if (match && !inRun) stack.push(i, ny);
        inRun = match;
      }
    }
  }
  return { spans: spans.slice(0, used), cells };
}

// Where a scatter brush puts a stamp in one square of `spacing` cells (gx, gy
// count squares): a place inside the square and whether it's flipped, both from
// a hash of the square and the seed, or null when this square stays empty
// (`density` is the share of squares that get one, 0 to 1). The same square
// always gives the same answer, so going over an area twice adds nothing.
export function scatterAt(gx, gy, spacing, density, seed) {
  const h = cellHash(gx, gy, seed);
  if ((h & 0xffff) / 0x10000 >= density) return null;
  const jitter = cellHash(gx, gy, seed ^ 0x5bd1e995);
  return {
    x: gx * spacing + (jitter & 0xff) % spacing,
    y: gy * spacing + (jitter >>> 8 & 0xff) % spacing,
    flip: Boolean(jitter >>> 16 & 1),
  };
}
