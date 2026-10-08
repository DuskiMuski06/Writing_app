// The flowing engine behind Vellum and Dune, ported from the approved prototype
// (docs/reference/glyph-engine-reference.html). The geometry and parameters are the
// prototype's, unchanged; only the output differs: DOM elements instead of markup
// strings, and a fixed vertical frame per script (below).
//
// Pipeline: letter points -> word path (fused pairs nest) -> the style's transform
// -> Catmull-Rom samples -> a broad-nib pen swept along them (filled quads).
//
// Slot i = shape class (i % 6) with modifier floor(i / 6): 0 plain, 1 dot above,
// 2 tall, 3 double, 4 dot below. Vellum uses letter family A (hand-placed points),
// Dune family C (arcs).
//
// Caching: letters join through one continuous curve, so a letter's shape at a join
// depends on its neighbours. Each slot's letter points are cached per family, and
// each finished word per style (by its units), in a small LRU.
import { svg } from "../dom.js";
import { SLOT_COUNT, unitsKey } from "./tokenize.js";

const CLASSES = [
  [[0, 0], [.22, .85], [.6, 1.05], [.95, .45], [1.15, 0]],
  [[0, 0], [.25, -.55], [.65, -.85], [1.0, -.4], [1.2, 0]],
  [[0, 0], [.3, 1.1], [.55, 2.05], [.35, 2.45], [.1, 2.05], [.55, 1.0], [1.05, 0]],
  [[0, 0], [.35, .55], [.7, .15], [.55, -1.0], [.1, -1.45], [-.15, -.85], [.4, -.2], [1.0, 0]],
  [[0, 0], [.2, .9], [.65, 1.15], [.9, .7], [.6, .35], [.8, .1], [1.1, 0]],
  [[0, 0], [.3, .8], [.6, -.5], [.9, .6], [1.2, 0]],
];

function arcPts(cx, cy, rx, ry, a0, a1, n) {
  const out = [];
  for (let k = 0; k <= n; k += 1) {
    const a = a0 + (a1 - a0) * k / n;
    out.push([cx + rx * Math.cos(a), cy + ry * Math.sin(a)]);
  }
  return out;
}

const PI = Math.PI;
const FAMILY_C = [
  [[0, 0], [.35, 0]].concat(arcPts(.8, .6, .6, .6, -PI / 2, -PI / 2 - 2 * PI, 12), [[1.25, 0], [1.6, 0]]),
  arcPts(.8, 0, .8, .8, PI, 0, 10),
  arcPts(.8, 0, .8, -.8, PI, 0, 10),
  arcPts(.5, 0, .5, .5, PI, 0, 8).concat(arcPts(1.5, 0, .5, -.5, PI, 0, 8).slice(1)),
  [[0, 0]].concat(arcPts(.5, .38, .38, .38, -PI / 2, -PI / 2 - 2 * PI, 10), [[.9, 0]], arcPts(1.3, .38, .38, .38, -PI / 2, -PI / 2 - 2 * PI, 10), [[1.8, 0]]),
  arcPts(.4, 0, .4, .4, PI, 0, 6).concat(arcPts(1.2, 0, .4, .4, PI, 0, 6).slice(1), arcPts(2.0, 0, .4, .4, PI, 0, 6).slice(1)),
];

const letters = new Map();  // "A7" -> {pts, w, dots}

function letter(i, fam) {
  const key = `${fam}${i}`;
  if (letters.has(key)) return letters.get(key);
  const cls = i % 6;
  const mod = Math.floor(i / 6);
  let base = fam === "A"
    ? CLASSES[cls].map((p) => [p[0] * 1.5, p[1]])
    : FAMILY_C[cls].map((p) => [p[0], p[1]]);
  const dots = [];
  if (mod === 2) base = base.map((p) => [p[0], p[1] * 1.45]);
  if (mod === 3) {
    const half = base.map((p) => [p[0] * .62, p[1] * .85]);
    const w1 = half[half.length - 1][0];
    const second = half.slice(1).map((p) => [p[0] + w1, p[1]]);
    base = half.concat(second);
  }
  const w = base[base.length - 1][0];
  let ymax = 0;
  let ymin = 0;
  for (const p of base) {
    ymax = Math.max(ymax, p[1]);
    ymin = Math.min(ymin, p[1]);
  }
  if (mod === 1) dots.push([w * .5, ymax + .5]);
  if (mod === 4) dots.push([w * .5, ymin - .5]);
  const n = base.length;
  const shape = { pts: base.map((p, k) => [p[0], p[1], k / (n - 1)]), w, dots };
  letters.set(key, shape);
  return shape;
}

// Letter space: each unbroken run of letters is one path; a fused pair is two
// paths, the second letter nested over the second half of the first (x offset 0.5
// of its width, scaled 0.9 across and 0.85 up).
function buildFlow(units, fam) {
  const paths = [];
  const dots = [];
  let x = 0;
  let cur = null;
  const ink = () => {
    if (!cur) {
      cur = { pts: [[x, 0, 0]], fused: false };
      paths.push(cur);
    }
    return cur;
  };
  for (const u of units) {
    if (u.t === "gap") {
      cur = null;
      x += 1.0;
    } else if (u.t === "one") {
      const L = letter(u.a, fam);
      const p = ink();
      for (const q of L.pts.slice(1)) p.pts.push([x + q[0], q[1], q[2]]);
      for (const d of L.dots) dots.push({ x: x + d[0], y: d[1], fused: false });
      x += L.w;
    } else {
      cur = null;
      const A = letter(u.a, fam);
      const B = letter(u.b, fam);
      const pa = { pts: [[x, 0, 0]], fused: true };
      for (const q of A.pts.slice(1)) pa.pts.push([x + q[0], q[1], q[2]]);
      paths.push(pa);
      for (const d of A.dots) dots.push({ x: x + d[0], y: d[1], fused: true });
      const x2 = x + A.w * .5;
      const pb = { pts: [[x2, 0, 0]], fused: true };
      for (const q of B.pts.slice(1)) pb.pts.push([x2 + q[0] * .9, q[1] * .85, q[2]]);
      paths.push(pb);
      for (const d of B.dots) dots.push({ x: x2 + d[0] * .9, y: d[1] * .85, fused: true });
      x = x2 + B.w * .9;
      cur = null;
    }
  }
  return { paths, dots, width: x };
}

function sampleCurve(P, K) {
  const out = [];
  if (P.length < 2) return P.slice();
  for (let i = 0; i < P.length - 1; i += 1) {
    const p0 = P[i - 1] || P[i];
    const p1 = P[i];
    const p2 = P[i + 1];
    const p3 = P[i + 2] || P[i + 1];
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    for (let k = 0; k < K; k += 1) {
      const t = k / K;
      const m = 1 - t;
      out.push([
        m * m * m * p1[0] + 3 * m * m * t * c1[0] + 3 * m * t * t * c2[0] + t * t * t * p2[0],
        m * m * m * p1[1] + 3 * m * m * t * c1[1] + 3 * m * t * t * c2[1] + t * t * t * p2[1],
        p1[2] + (p2[2] - p1[2]) * t,
      ]);
    }
  }
  out.push(P[P.length - 1]);
  return out;
}

function quadD(a, b, c, d) {
  const area = (a[0] * b[1] - b[0] * a[1]) + (b[0] * c[1] - c[0] * b[1]) + (c[0] * d[1] - d[0] * c[1]) + (d[0] * a[1] - a[0] * d[1]);
  const f = (q) => `${q[0].toFixed(1)},${q[1].toFixed(1)}`;
  return area >= 0
    ? `M${f(a)}L${f(b)}L${f(c)}L${f(d)}Z`
    : `M${f(a)}L${f(d)}L${f(c)}L${f(b)}Z`;
}

// Turns a smooth centre line into a filled broad-nib stroke: the nib is a short
// straight segment at a fixed angle, swept along the line.
function penShape(S, samples, pen) {
  const n = samples.length;
  const Ln = pen.Lk * S;
  const vx = Ln * Math.cos(pen.ang) / 2;
  const vy = -Ln * Math.sin(pen.ang) / 2;
  const L = [];
  const R = [];
  for (let i = 0; i < n; i += 1) {
    L.push([samples[i][0] - vx, samples[i][1] - vy]);
    R.push([samples[i][0] + vx, samples[i][1] + vy]);
  }
  let d = "";
  for (let i = 0; i < n - 1; i += 1) d += quadD(L[i], R[i], R[i + 1], L[i + 1]);
  return d;
}

const WORD_CACHE_SIZE = 500;

/**
 * A flowing script. `style` is the prototype's {fam, S, tf, pen}: letter family,
 * scale, how letter space maps to the page, and the pen.
 */
export function flowScript(style) {
  const { S, pen } = style;
  const pad = Math.max(10, S * .4) + pen.Lk * S;
  const strokeWidth = Math.max(.6, S * pen.base).toFixed(2);
  const dotRadius = (S / 12).toFixed(1);
  const words = new Map();  // unitsKey -> geometry (LRU)

  function geometry(units) {
    const key = unitsKey(units);
    if (words.has(key)) {
      const hit = words.get(key);
      words.delete(key);
      words.set(key, hit);
      return hit;
    }
    const flow = buildFlow(units, style.fam);
    let minX = 1e9; let maxX = -1e9; let minY = 1e9; let maxY = -1e9;
    const track = (p) => {
      minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]);
      minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]);
    };
    const shapes = flow.paths.map((p) => {
      const P = p.pts.map((q) => {
        const t = style.tf(q[0], q[1], S);
        return [t[0], t[1], q[2]];
      });
      const samples = sampleCurve(P, 8);
      samples.forEach(track);
      return { d: penShape(S, samples, pen), fused: p.fused };
    });
    const dots = flow.dots.map((d) => {
      const q = style.tf(d.x, d.y, S);
      track(q);
      return { x: q[0].toFixed(1), y: q[1].toFixed(1), fused: d.fused };
    });
    if (minX > maxX) { minX = 0; maxX = 10; minY = 0; maxY = 10; }
    const geom = { shapes, dots, minX, maxX, minY, maxY };
    words.set(key, geom);
    if (words.size > WORD_CACHE_SIZE) words.delete(words.keys().next().value);
    return geom;
  }

  // One vertical frame for every word in this script (the tallest reach of any
  // slot, plus the prototype's padding), so words in a list share a scale and a
  // baseline. The prototype fitted each word to its own height instead.
  let band = null;
  function frame() {
    if (!band) {
      let top = 1e9; let bottom = -1e9;
      for (let slot = 0; slot < SLOT_COUNT; slot += 1) {
        const g = geometry([{ t: "one", a: slot }]);
        top = Math.min(top, g.minY);
        bottom = Math.max(bottom, g.maxY);
      }
      band = { y: top - pad, h: bottom - top + pad * 2 };
    }
    return band;
  }

  // `tight` frames the ink alone, as the prototype's alphabet strip does: single
  // glyphs in pickers would be lost in the shared frame.
  function draw(units, tight = false) {
    const g = geometry(units);
    const { y, h } = tight ? { y: g.minY - pad, h: g.maxY - g.minY + pad * 2 } : frame();
    const root = svg("svg", {
      viewBox: `${(g.minX - pad).toFixed(1)} ${y.toFixed(1)} ${(g.maxX - g.minX + pad * 2).toFixed(1)} ${h.toFixed(1)}`,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      fill: "currentColor",
      stroke: "currentColor",
    });
    for (const shape of g.shapes) {
      root.append(svg("path", { d: shape.d, "stroke-width": strokeWidth, ...(shape.fused ? { "data-fused": "" } : {}) }));
    }
    for (const dot of g.dots) {
      root.append(svg("circle", { cx: dot.x, cy: dot.y, r: dotRadius, stroke: "none", ...(dot.fused ? { "data-fused": "" } : {}) }));
    }
    return root;
  }

  return {
    renderWord: (units) => draw(units),
    renderGlyph: (slot) => draw([{ t: "one", a: slot }], true),
  };
}
