// Rivers, as plain arithmetic: which cells a river covers, and the downhill
// tracer that finds a river's course from where it starts. Nothing here touches
// the page (map/editor.js and map/view.js apply it), so it runs in a worker
// and under Node too.
//
// A river is saved as a line through cells (overlays.json: { id, points,
// width }). It is drawn into a plane of its own, one mark per cell, which the
// map's drawing reads like a terrain over the ground (map/terrain.js), so it
// lies under the stamps and is exactly as many cells wide everywhere.
import { lineCells, pixelPerfect, tipSpans } from "./tools.js";

export const MAX_RIVER_WIDTH = 8;
export const TRACE_LIMIT = 4_000_000;   // cells the tracer looks at before it gives up

// The cells of a river's middle line, in order, each once where the segments
// join. One cell wide, a turn never thickens it (map/tools.js pixelPerfect).
export function centreCells(points, width = 1) {
  const path = [];
  for (let i = 0; i < points.length; i += 1) {
    const [x, y] = points[i];
    if (!i) {
      path.push([x, y]);
      continue;
    }
    const [px, py] = points[i - 1];
    const cells = lineCells(px, py, x, y);
    for (let k = 1; k < cells.length; k += 1) path.push(cells[k]);
  }
  return width === 1 ? pixelPerfect(path) : path;
}

// A brush tip for a width: round from 3 on (a plus at 3), square below.
export const riverTip = (width) => tipSpans(width, width >= 3);

// The cells a river can reach: { x0, y0, x1, y1 }, both ends included.
export function riverBox(river) {
  const reach = Math.ceil(river.width / 2);
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of river.points) {
    if (x < x0) x0 = x;
    if (x > x1) x1 = x;
    if (y < y0) y0 = y;
    if (y > y1) y1 = y;
  }
  return { x0: x0 - reach, y0: y0 - reach, x1: x1 + reach, y1: y1 + reach };
}

const meets = (a, b) => a.x0 <= b.x1 && b.x0 <= a.x1 && a.y0 <= b.y1 && b.y0 <= a.y1;

// Mark a river's cells in a plane (rows of `stride`), within `clip` and the map.
export function paintRiver(plane, stride, width, height, river, clip) {
  const x0 = Math.max(0, clip.x0), y0 = Math.max(0, clip.y0);
  const x1 = Math.min(width - 1, clip.x1), y1 = Math.min(height - 1, clip.y1);
  const tip = riverTip(river.width);
  for (const [cx, cy] of centreCells(river.points, river.width)) {
    for (const { dy, x0: from, x1: to } of tip) {
      const y = cy + dy;
      if (y < y0 || y > y1) continue;
      const a = Math.max(x0, cx + from), b = Math.min(x1, cx + to);
      if (a <= b) plane.fill(1, y * stride + a, y * stride + b + 1);
    }
  }
}

// Draw the rivers again over a box of cells: cleared, then every river that
// reaches into it marked. (Rivers may cross: taking one away leaves the others.)
export function rasterizeRivers(plane, stride, width, height, rivers, box) {
  const x0 = Math.max(0, box.x0), y0 = Math.max(0, box.y0);
  const x1 = Math.min(width - 1, box.x1), y1 = Math.min(height - 1, box.y1);
  if (x1 < x0 || y1 < y0) return;
  for (let y = y0; y <= y1; y += 1) plane.fill(0, y * stride + x0, y * stride + x1 + 1);
  const clip = { x0, y0, x1, y1 };
  for (const river of rivers) if (meets(riverBox(river), clip)) paintRiver(plane, stride, width, height, river, clip);
}

// The topmost (last drawn) river covering a cell, or null.
export function riverAt(rivers, x, y) {
  const cell = { x0: x, y0: y, x1: x, y1: y };
  for (let i = rivers.length - 1; i >= 0; i -= 1) {
    const river = rivers[i];
    if (!meets(riverBox(river), cell)) continue;
    const tip = riverTip(river.width);
    for (const [cx, cy] of centreCells(river.points, river.width)) {
      if (tip.some(({ dy, x0, x1 }) => cy + dy === y && x >= cx + x0 && x <= cx + x1)) return river;
    }
  }
  return null;
}

// A path of cells as the fewest points that draw it again: its ends and every
// cell where it turns. Between two of them it runs straight in one of eight
// directions, which a line between them (lineCells) gives back exactly.
export function simplifyPath(cells) {
  if (cells.length <= 2) return cells.map(([x, y]) => [x, y]);
  const points = [[cells[0][0], cells[0][1]]];
  for (let i = 1; i < cells.length - 1; i += 1) {
    const [ax, ay] = cells[i - 1], [bx, by] = cells[i], [cx, cy] = cells[i + 1];
    if (bx - ax !== cx - bx || by - ay !== cy - by) points.push([bx, by]);
  }
  const last = cells[cells.length - 1];
  points.push([last[0], last[1]]);
  return points;
}

// Neighbours in the order the tracer tries them: straight first, then the
// diagonals, so a course over flat ground prefers straight steps.
const STEPS = [[0, -1], [1, 0], [0, 1], [-1, 0], [1, -1], [1, 1], [-1, 1], [-1, -1]];

// The course water takes from a cell, downhill until it reaches water (a water
// terrain, the sea, a river) or the map's edge. A priority flood from the
// start: the lowest cell found so far is always taken next, so the course
// runs down the steepest way it can see, fills any hollow it runs into until
// the water spills over the hollow's lowest rim, and crosses flat ground by the
// shortest way. Cells of equal height are taken in the order they were found,
// each cell's neighbours in STEPS order, so the same map gives the same course.
//
//   map: { terrain, elevation, river (or null), stride, width, height,
//          water: 256 flags (style.water), keep: 256 flags, seaLevel }
// Returns { path: [[x, y], …] from the start to the water (both included),
// reason: "" } or { path: null, reason: "water" (the start is water already)
// | "far" (no water within TRACE_LIMIT cells) }.
export function traceDownhill(map, x, y, limit = TRACE_LIMIT) {
  const { terrain, elevation, river, stride, width, height, water, keep, seaLevel } = map;
  const outlet = (at, cx, cy) => cx === 0 || cy === 0 || cx === width - 1 || cy === height - 1
    || water[terrain[at]] === 1 || (elevation[at] < seaLevel && !keep[terrain[at]]) || (river && river[at] === 1);
  const start = y * stride + x;
  if (x < 0 || y < 0 || x >= width || y >= height || outlet(start, x, y)) return { path: null, reason: "water" };
  // came[cell]: 0 not found yet, else 1 + the step that reached it.
  const came = new Uint8Array(terrain.length);
  // One queue a height: an array of cells and how far it has been read.
  const queues = Array.from({ length: 256 }, () => ({ cells: [], head: 0 }));
  let lowest = 255, found = 1;
  const push = (cell) => {
    const z = elevation[cell];
    queues[z].cells.push(cell);
    if (z < lowest) lowest = z;
  };
  came[start] = 9;   // the start: nothing came before it
  push(start);
  for (;;) {
    while (lowest < 256 && queues[lowest].head >= queues[lowest].cells.length) {
      queues[lowest].cells = [];
      queues[lowest].head = 0;
      lowest += 1;
    }
    if (lowest >= 256) return { path: null, reason: "far" };   // shut in on every side (can't happen: the edge is an outlet)
    const cell = queues[lowest].cells[queues[lowest].head++];
    const cx = cell % stride, cy = (cell - cx) / stride;
    if (cell !== start && outlet(cell, cx, cy)) return { path: course(came, stride, cell), reason: "" };
    for (let d = 0; d < 8; d += 1) {
      const nx = cx + STEPS[d][0], ny = cy + STEPS[d][1];
      if (nx < 0 || ny < 0 || nx >= width || ny >= height) continue;
      const next = ny * stride + nx;
      if (came[next]) continue;
      came[next] = d + 1;
      found += 1;
      if (found > limit) return { path: null, reason: "far" };
      push(next);
    }
  }
}

// Back from where the course ended to its start, then turned round.
function course(came, stride, end) {
  const path = [];
  let cell = end;
  for (;;) {
    const x = cell % stride, y = (cell - x) / stride;
    path.push([x, y]);
    const d = came[cell];
    if (d === 9) break;
    cell = (y - STEPS[d - 1][1]) * stride + (x - STEPS[d - 1][0]);
  }
  return path.reverse();
}
