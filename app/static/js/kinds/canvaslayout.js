// Layout on a canvas (§25, P4): snapping, aligning, distributing and arranging,
// as plain functions of boxes ({id, x, y, w, h} in canvas units) so they're
// tested apart from the page (tests/js/canvaslayout_test.mjs).

export const GRID = 24;          // canvas units between the board's grid lines
export const SNAP_DISTANCE = 6;  // screen px within which an edge snaps to another
export const ARRANGE_GAP = 24;   // canvas units between items arranged in a row, column or grid

// The new top-left for `box` moved to (x, y): onto the grid, and/or lined up with
// the edges or middles of `others` that come within `reach` canvas units.
// Returns { x, y, guides: [{ axis: "x" | "y", at }] } (the lines it snapped to).
export function snapPosition(box, x, y, others, { grid = false, items = false, reach = SNAP_DISTANCE } = {}) {
  let nx = x;
  let ny = y;
  const guides = [];
  if (grid) {
    nx = Math.round(x / GRID) * GRID;
    ny = Math.round(y / GRID) * GRID;
  }
  if (items && others.length) {
    const best = (mine, theirs) => {
      let found = null;
      for (const [offset, at] of mine) {
        for (const line of theirs) {
          const gap = line - at;
          if (Math.abs(gap) <= reach && (!found || Math.abs(gap) < Math.abs(found.gap))) found = { gap, line, offset };
        }
      }
      return found;
    };
    const xs = others.flatMap((o) => [o.x, o.x + o.w / 2, o.x + o.w]);
    const ys = others.flatMap((o) => [o.y, o.y + o.h / 2, o.y + o.h]);
    const fx = best([[0, x], [box.w / 2, x + box.w / 2], [box.w, x + box.w]], xs);
    const fy = best([[0, y], [box.h / 2, y + box.h / 2], [box.h, y + box.h]], ys);
    if (fx) {
      nx = fx.line - fx.offset;
      guides.push({ axis: "x", at: fx.line });
    }
    if (fy) {
      ny = fy.line - fy.offset;
      guides.push({ axis: "y", at: fy.line });
    }
  }
  return { x: Math.round(nx), y: Math.round(ny), guides };
}

export const ALIGN = {
  left: { label: "Align left edges", key: (b) => b.x, to: (v) => ({ x: v }), pick: Math.min },
  centre: { label: "Align centres", key: (b) => b.x + b.w / 2, to: (v, b) => ({ x: v - b.w / 2 }), mid: true },
  right: { label: "Align right edges", key: (b) => b.x + b.w, to: (v, b) => ({ x: v - b.w }), pick: Math.max },
  top: { label: "Align tops", key: (b) => b.y, to: (v) => ({ y: v }), pick: Math.min },
  middle: { label: "Align middles", key: (b) => b.y + b.h / 2, to: (v, b) => ({ y: v - b.h / 2 }), mid: true },
  bottom: { label: "Align bottoms", key: (b) => b.y + b.h, to: (v, b) => ({ y: v - b.h }), pick: Math.max },
};

const rounded = (moves) => moves.map((m) => ({ id: m.id, x: Math.round(m.x), y: Math.round(m.y) }));

// Line the boxes up: to the outermost edge, or the middle of them all for centres.
export function align(boxes, how) {
  const rule = ALIGN[how];
  const values = boxes.map(rule.key);
  const target = rule.mid ? (Math.min(...boxes.map((b) => (how === "centre" ? b.x : b.y))) + Math.max(...boxes.map((b) => (how === "centre" ? b.x + b.w : b.y + b.h)))) / 2
    : rule.pick(...values);
  return rounded(boxes.map((b) => ({ id: b.id, x: b.x, y: b.y, ...rule.to(target, b) })));
}

// Even gaps between them, the first and last staying where they are.
export function distribute(boxes, axis) {
  const pos = axis === "x" ? "x" : "y";
  const size = axis === "x" ? "w" : "h";
  const sorted = [...boxes].sort((a, b) => a[pos] - b[pos]);
  const first = sorted[0];
  const last = sorted.at(-1);
  const span = last[pos] + last[size] - first[pos];
  const total = sorted.reduce((sum, b) => sum + b[size], 0);
  const gap = (span - total) / (sorted.length - 1);
  let at = first[pos];
  return rounded(sorted.map((b) => {
    const move = { id: b.id, x: b.x, y: b.y, [pos]: at };
    at += b[size] + gap;
    return move;
  }));
}

// In a row, a column or a grid (near square), in reading order (top to bottom,
// then left to right), from where the first of them is.
export function arrange(boxes, how, gap = ARRANGE_GAP) {
  const sorted = [...boxes].sort((a, b) => a.y - b.y || a.x - b.x);
  const left = Math.min(...boxes.map((b) => b.x));
  const top = Math.min(...boxes.map((b) => b.y));
  if (how === "row") {
    let x = left;
    return rounded(sorted.map((b) => { const m = { id: b.id, x, y: top }; x += b.w + gap; return m; }));
  }
  if (how === "column") {
    let y = top;
    return rounded(sorted.map((b) => { const m = { id: b.id, x: left, y }; y += b.h + gap; return m; }));
  }
  const columns = Math.ceil(Math.sqrt(sorted.length));
  const cellW = Math.max(...sorted.map((b) => b.w)) + gap;
  const moves = [];
  let y = top;
  for (let row = 0; row * columns < sorted.length; row++) {
    const cells = sorted.slice(row * columns, (row + 1) * columns);
    cells.forEach((b, column) => moves.push({ id: b.id, x: left + column * cellW, y }));
    y += Math.max(...cells.map((b) => b.h)) + gap;
  }
  return rounded(moves);
}

// The box around them all.
export function bounds(boxes) {
  const x = Math.min(...boxes.map((b) => b.x));
  const y = Math.min(...boxes.map((b) => b.y));
  return { x, y, w: Math.max(...boxes.map((b) => b.x + b.w)) - x, h: Math.max(...boxes.map((b) => b.y + b.h)) - y };
}

// Only the moves that change something.
export const changed = (moves, boxes) => {
  const at = new Map(boxes.map((b) => [b.id, b]));
  return moves.filter((m) => at.get(m.id).x !== m.x || at.get(m.id).y !== m.y);
};
