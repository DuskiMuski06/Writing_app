// The free-standing engine behind the Maya- and Aztec-inspired scripts, ported from
// the approved prototype (docs/reference/glyph-engine-reference.html) with its
// geometry unchanged.
//
// Slot i = motif (i % 6) with accent floor(i / 6). Each sign is drawn in a 100x100
// box. A fused pair overlaps two signs in one box (the first at 0.64 scale, the
// second at 0.76). Every sign gets a small tilt and vertical offset worked out from
// its slot and its position in the word, so the same word always draws the same.
//
// The prototype drew each sign as its own 76 px <svg> in a flex row (6 px apart, a
// 22 px spacer for a word space) and tilted it with a CSS transform. Here a word is
// one <svg>: each sign is a nested 100x100 <svg> (which clips exactly as the
// separate ones did) inside a <g> carrying the same transform, with the prototype's
// pixel distances converted at its 76 px sign size.
import { svg } from "../dom.js";

const SIGN_PX = 76;
const UNIT = 100 / SIGN_PX;      // viewBox units per prototype pixel
const SIGN_GAP = 6 * UNIT;       // the flex gap between items
const WORD_GAP = 22 * UNIT;      // the spacer for a word space
const MARGIN = 10;               // room for tilted corners and offsets

export function spiral(cx, cy, turns, rmax) {
  const pts = [];
  const n = Math.round(turns * 28);
  for (let k = 0; k <= n; k += 1) {
    const t = k / n;
    const a = t * turns * 2 * Math.PI;
    const r = rmax * t;
    pts.push(`${(cx + r * Math.cos(a)).toFixed(1)},${(cy + r * Math.sin(a)).toFixed(1)}`);
  }
  return `M${pts.join(" L")}`;
}

// Element specs: [tag, attributes].
export const dot = (x, y, r) => ["circle", { cx: x, cy: y, r, fill: "currentColor", stroke: "none" }];
export const bar = (x, y, w, h) => ["rect", { x, y, width: w, height: h, rx: h / 2, fill: "currentColor", stroke: "none" }];

export function dotsAbove(n) {
  const out = [];
  for (let k = 0; k < n; k += 1) out.push(dot(50 + (k - (n - 1) / 2) * 15, 12, 5));
  return out;
}

// A stable number in [-0.5, 0.5) for a slot and a position.
function jitter(i, k) {
  const v = Math.sin((i + 1) * 12.9898 + k * 78.233) * 43758.5453;
  return v - Math.floor(v) - .5;
}

/**
 * A free-standing script. `style` is {sw, motifs: [6 spec lists], accents(a) -> specs}.
 */
export function signScript(style) {
  const templates = new Map();  // slot -> <g> holding that sign's elements, cloned per use

  function sign(slot) {
    if (!templates.has(slot)) {
      const g = svg("g");
      const specs = [...style.motifs[slot % 6], ...style.accents(Math.floor(slot / 6))];
      for (const [tag, attrs] of specs) g.append(svg(tag, attrs));
      templates.set(slot, g);
    }
    return templates.get(slot).cloneNode(true);
  }

  function box(unit) {
    const inner = svg("svg", {
      width: 100, height: 100, viewBox: "0 0 100 100",
      fill: "none", stroke: "currentColor", "stroke-width": style.sw,
      "stroke-linecap": "round", "stroke-linejoin": "round",
      // Part of the word's picture: the outer <svg> carries the name.
      "aria-hidden": "true",
    });
    if (unit.t === "lig") {
      const first = svg("g", { transform: "translate(-4,14) scale(.64)", "data-fused": "" });
      const second = svg("g", { transform: "translate(24,8) scale(.76)", "data-fused": "" });
      first.append(sign(unit.a));
      second.append(sign(unit.b));
      inner.append(first, second);
    } else {
      inner.append(sign(unit.a));
    }
    return inner;
  }

  function renderWord(units) {
    const root = svg("svg");
    let x = 0;
    let index = 0;
    units.forEach((unit, i) => {
      if (i > 0) x += SIGN_GAP;
      if (unit.t === "gap") {
        x += WORD_GAP;
        return;
      }
      // As in the prototype: degrees and pixels rounded to one decimal.
      const rotate = +(jitter(unit.a, index) * 9).toFixed(1);
      const lift = +(jitter(unit.a, index + 7) * 7).toFixed(1) * UNIT;
      index += 1;
      const g = svg("g", { transform: `translate(${x.toFixed(2)} 0) rotate(${rotate} 50 50) translate(0 ${lift.toFixed(2)})` });
      g.append(box(unit));
      root.append(g);
      x += 100;
    });
    root.setAttribute("viewBox", `${-MARGIN} ${-MARGIN} ${(Math.max(x, 0) + MARGIN * 2).toFixed(2)} ${100 + MARGIN * 2}`);
    return root;
  }

  function renderGlyph(slot) {
    // A lone sign for pickers: untilted, like the prototype's alphabet strip.
    const root = svg("svg", { viewBox: "0 0 100 100" });
    root.append(box({ t: "one", a: slot }));
    return root;
  }

  return { renderWord, renderGlyph };
}
