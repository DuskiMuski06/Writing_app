// Drawing on a canvas (§25, P6): a pen, a highlighter, an eraser and four shapes
// (rectangle, ellipse, line, arrow), each in a colour (none, or one of the six
// tones), a width (thin, medium, thick) and solid or dashed.
//
// A stroke is an item (app/doc_kinds.py, type "stroke"): its tool, its points
// relative to (x, y) (a pen line's, simplified here to at most 1,000; a shape's
// two, where the drag began and ended), its width, tone and dash. The server moves
// the points so the smallest is (0, 0), and keeps w and h as their extent, so a
// stroke's box is (x, y, w, h) like any tile's. It's drawn as a tile (so it's
// selected, moved, copied, locked, ordered and undone like the others) holding an
// SVG; only its line takes the pointer. Strokes off screen aren't drawn.
//
// Draw mode (the Draw button, or D) puts a row of tools under the toolbar; while
// it's on, a drag on the board draws with the chosen tool (Shift keeps a shape
// square, a circle, or a line at 45°), and Escape (or Done) leaves it. The eraser
// takes off whole strokes it touches, in one step of Undo, and nothing else. From
// the keyboard, Enter in draw mode puts the chosen shape in the middle of the view
// (a pen line needs a pointer); it's then moved with Shift and the arrows.
import { api } from "../api.js";
import { announce, h } from "../dom.js";

const SVG = "http://www.w3.org/2000/svg";
const s = (tag, attrs = {}) => {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) el.setAttribute(k, String(v));
  return el;
};

export const isStroke = (item) => item?.type === "stroke";
export const TOOLS = {
  pen: "Pen", highlighter: "Highlighter", eraser: "Eraser",
  rect: "Rectangle", ellipse: "Ellipse", line: "Line", arrow: "Arrow",
};
export const SHAPES = ["rect", "ellipse", "line", "arrow"];
export const WIDTHS = { thin: 2, medium: 4, thick: 8 };
const HIGHLIGHT = 4;            // a highlighter is this many times wider
export const MAX_POINTS = 1000;
const CULL_MARGIN = 200;        // px beyond the visible board still drawn

const A_TOOL = { pen: "a pen line", highlighter: "a highlight", rect: "a rectangle", ellipse: "an ellipse", line: "a line", arrow: "an arrow" };

export const strokeName = (item) => `${TOOLS[item.tool || "pen"] === "Pen" ? "Pen stroke" : TOOLS[item.tool || "pen"]}${item.tone ? `, colour ${item.tone}` : ""}${item.dashed ? ", dashed" : ""}`;

// --- points ---

function distanceToSegment(p, a, b) {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const length = dx * dx + dy * dy;
  let t = length ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length : 0;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

// Ramer–Douglas–Peucker: the points that matter, within `epsilon`.
export function simplify(points, epsilon) {
  if (points.length < 3) return points.slice();
  const keep = new Uint8Array(points.length);
  keep[0] = 1;
  keep[points.length - 1] = 1;
  const stack = [[0, points.length - 1]];
  while (stack.length) {
    const [first, last] = stack.pop();
    let index = -1;
    let far = 0;
    for (let i = first + 1; i < last; i += 1) {
      const d = distanceToSegment(points[i], points[first], points[last]);
      if (d > far) {
        far = d;
        index = i;
      }
    }
    if (index > 0 && far > epsilon) {
      keep[index] = 1;
      stack.push([first, index], [index, last]);
    }
  }
  return points.filter((_, i) => keep[i]);
}

// A pen line as it's saved: whole units, repeats dropped, simplified until it has
// at most `max` points.
export function reduce(points, { epsilon = 0.75, max = MAX_POINTS } = {}) {
  let out = [];
  for (const [x, y] of points) {
    const p = [Math.round(x), Math.round(y)];
    const last = out[out.length - 1];
    if (!last || last[0] !== p[0] || last[1] !== p[1]) out.push(p);
  }
  let e = epsilon;
  let simple = simplify(out, e);
  while (simple.length > max && e < 8) {  // a little looser; past that the shape would go
    e *= 1.5;
    simple = simplify(out, e);
  }
  if (simple.length > max) {  // still too many corners: every so many, the ends kept
    const step = (simple.length - 1) / (max - 1);
    simple = Array.from({ length: max }, (_, i) => simple[Math.round(i * step)]);
  }
  out = simple;
  return out.length ? out : [[0, 0]];
}

// A smooth path through the points: quadratic curves through their midpoints.
export function smoothPath(points) {
  if (!points.length) return "";
  if (points.length === 1) return `M${points[0][0]} ${points[0][1]}l0.01 0`;  // a dot
  if (points.length === 2) return `M${points[0][0]} ${points[0][1]}L${points[1][0]} ${points[1][1]}`;
  let d = `M${points[0][0]} ${points[0][1]}`;
  for (let i = 1; i < points.length - 1; i += 1) {
    const [x, y] = points[i];
    const [nx, ny] = points[i + 1];
    d += `Q${x} ${y} ${(x + nx) / 2} ${(y + ny) / 2}`;
  }
  const last = points[points.length - 1];
  return `${d}L${last[0]} ${last[1]}`;
}

// Where a shape's drag ends, kept square (or at 45°) with Shift.
export function constrain(tool, start, end) {
  const dx = end[0] - start[0];
  const dy = end[1] - start[1];
  if (tool === "rect" || tool === "ellipse") {
    const size = Math.max(Math.abs(dx), Math.abs(dy));
    return [start[0] + Math.sign(dx || 1) * size, start[1] + Math.sign(dy || 1) * size];
  }
  const angle = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * (Math.PI / 4);
  const length = Math.hypot(dx, dy);
  return [start[0] + Math.round(Math.cos(angle) * length), start[1] + Math.round(Math.sin(angle) * length)];
}

// The SVG of a stroke's line, in its own units (relative to its x, y).
export function strokeShape(item, { hit = false } = {}) {
  const tool = item.tool || "pen";
  const width = item.width || 3;
  const points = item.points || [];
  const common = { fill: "none", "stroke-width": hit ? Math.max(width, 12) : width, "stroke-linecap": "round", "stroke-linejoin": "round" };
  if (!hit && item.dashed) common["stroke-dasharray"] = `${width * 2.5} ${width * 2}`;
  const g = s("g", { class: hit ? "cv-stroke-hit" : "cv-stroke-line" });
  if (tool === "pen" || tool === "highlighter") {
    g.append(s("path", { d: smoothPath(points), ...common }));
    return g;
  }
  const [[x0, y0], [x1, y1]] = points.length === 2 ? points : [[0, 0], [0, 0]];
  if (tool === "rect") {
    g.append(s("rect", { x: Math.min(x0, x1), y: Math.min(y0, y1), width: Math.abs(x1 - x0), height: Math.abs(y1 - y0), rx: 2, ...common }));
  } else if (tool === "ellipse") {
    g.append(s("ellipse", { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, rx: Math.abs(x1 - x0) / 2, ry: Math.abs(y1 - y0) / 2, ...common }));
  } else {
    g.append(s("path", { d: `M${x0} ${y0}L${x1} ${y1}`, ...common }));
    if (tool === "arrow") {
      const angle = Math.atan2(y1 - y0, x1 - x0);
      const size = 6 + width * 2.5;
      const a = [x1 - size * Math.cos(angle - 0.45), y1 - size * Math.sin(angle - 0.45)];
      const b = [x1 - size * Math.cos(angle + 0.45), y1 - size * Math.sin(angle + 0.45)];
      g.append(s("path", { d: `M${a[0]} ${a[1]}L${x1} ${y1}L${b[0]} ${b[1]}`, ...common, "stroke-dasharray": null }));
    }
  }
  return g;
}

// A stroke on the board: a tile of its box (its line can reach a little past it).
export function strokeTile(view, item, { selected, current }) {
  const svg = s("svg", { class: "cv-stroke-svg", "aria-hidden": "true", focusable: "false" });
  svg.append(strokeShape(item, { hit: true }), strokeShape(item));
  return h("div", {
    role: "button",
    class: `cv-tile cv-stroke is-${item.tool || "pen"}${selected ? " is-selected" : ""}${item.locked ? " is-locked" : ""}`,
    tabindex: current ? "0" : "-1",
    dataset: { id: item.id, stroke: item.tool || "pen" },
    style: { left: `${item.x}px`, top: `${item.y}px`, width: `${Math.max(item.w || 0, 1)}px`, height: `${Math.max(item.h || 0, 1)}px`,
      "--item-tone": item.tone ? `var(--tone-${item.tone})` : (item.tool === "highlighter" ? "var(--select)" : "var(--text)") },
    "aria-label": `${strokeName(item)}${item.locked ? ", locked" : ""}${selected ? ", selected" : ""}`,
    "aria-pressed": String(selected),
  }, svg);
}

// Only the strokes near the visible board are drawn.
export function cullStrokes(view) {
  if (!view.view || !view.surface.clientWidth) return;
  const { x, y, k } = view.view;
  const left = (-x - CULL_MARGIN) / k;
  const top = (-y - CULL_MARGIN) / k;
  const right = (view.surface.clientWidth - x + CULL_MARGIN) / k;
  const bottom = (view.surface.clientHeight - y + CULL_MARGIN) / k;
  for (const item of view.items) {
    if (!isStroke(item)) continue;
    const el = view.itemEls.get(item.id);
    if (!el) continue;
    const pad = (item.width || 3) * HIGHLIGHT;
    const off = item.x + (item.w || 0) + pad < left || item.x - pad > right || item.y + (item.h || 0) + pad < top || item.y - pad > bottom;
    if (el.classList.contains("is-culled") !== off && document.activeElement !== el) el.classList.toggle("is-culled", off);
  }
}

// --- draw mode ---

const settings = { tool: "pen", tone: 0, width: "medium", dashed: false };  // kept while the page is open

function widthOf(tool, name) {
  return Math.min(40, WIDTHS[name] * (tool === "highlighter" ? HIGHLIGHT : 1));
}

export class DrawBar {
  constructor(view) {
    this.view = view;
    const radio = (group, value, label, extra = {}) => {
      const button = h("button", { type: "button", role: "radio", class: `cv-draw-option is-${value}`, "aria-checked": "false", dataset: { group, value }, ...extra }, label);
      button.addEventListener("click", () => this.choose(group, value));
      return button;
    };
    this.toolButtons = Object.entries(TOOLS).map(([value, label]) => radio("tool", value, label));
    this.toneButtons = [0, 1, 2, 3, 4, 5, 6].map((t) => radio("tone", t, h("span", { class: "cv-swatch", style: { "--item-tone": t ? `var(--tone-${t})` : "var(--text)" } }),
      { "aria-label": t ? `Colour ${t}` : "No colour", title: t ? `Colour ${t}` : "No colour" }));
    this.widthButtons = Object.keys(WIDTHS).map((value) => radio("width", value, value[0].toUpperCase() + value.slice(1)));
    this.dash = h("button", { type: "button", class: "cv-draw-option cv-draw-dash", "aria-pressed": "false" }, "Dashed");
    this.dash.addEventListener("click", () => this.choose("dashed", !settings.dashed));
    const done = h("button", { type: "button", class: "button ghost small" }, "Done");
    done.addEventListener("click", () => view.toggleDraw(false));
    const group = (label, buttons) => {
      const el = h("div", { class: "cv-draw-group", role: "radiogroup", "aria-label": label }, ...buttons);
      el.addEventListener("keydown", (event) => this.arrow(event, buttons));
      return el;
    };
    this.el = h("div", { class: "cv-draw", role: "toolbar", "aria-label": "Drawing", "aria-keyshortcuts": "D" },
      group("Tool", this.toolButtons), group("Colour", this.toneButtons), group("Width", this.widthButtons), this.dash,
      h("span", { class: "cv-draw-hint" }, "Drag on the board to draw. Enter adds the shape in the middle."), done);
    this.sync();
    this.el.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        view.toggleDraw(false);
        view.focusBoard();
      } else if (event.key === "Enter" && event.target.dataset?.group === "tool" && SHAPES.includes(event.target.dataset.value)) {
        event.preventDefault();  // a shape tool: chosen, and one added in the middle
        this.choose("tool", event.target.dataset.value);
        addShapeByKey(view);
      }
    });
  }

  // Arrow keys move along a group, choosing as they go.
  arrow(event, buttons) {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    event.stopPropagation();
    const at = buttons.indexOf(document.activeElement);
    const next = buttons[(at + step + buttons.length) % buttons.length];
    next.click();
    next.focus();
  }

  choose(group, value) {
    settings[group] = group === "tone" ? Number(value) : value;
    this.sync();
    if (group === "tool") announce(`${TOOLS[value]}.${value === "eraser" ? " Drag across strokes to take them off." : ""}`);
    else if (group === "tone") announce(Number(value) ? `Colour ${value}.` : "No colour.");
    else if (group === "width") announce(`${value[0].toUpperCase()}${value.slice(1)} lines.`);
    else announce(value ? "Dashed lines." : "Solid lines.");
  }

  sync() {
    const set = (buttons, value) => buttons.forEach((b) => {
      const on = String(b.dataset.value) === String(value);
      b.setAttribute("aria-checked", String(on));
      b.tabIndex = on ? 0 : -1;
      b.classList.toggle("is-on", on);
    });
    set(this.toolButtons, settings.tool);
    set(this.toneButtons, settings.tone);
    set(this.widthButtons, settings.width);
    this.dash.setAttribute("aria-pressed", String(settings.dashed));
    this.dash.classList.toggle("is-on", settings.dashed);
    this.view.surface?.classList.toggle("is-erasing", settings.tool === "eraser");
  }

  focus() {
    this.toolButtons.find((b) => b.getAttribute("aria-checked") === "true")?.focus();
  }
}

// A drag in draw mode: a line, a shape, or the eraser.
export function pressDraw(view, event) {
  event.preventDefault();
  const { tool } = settings;
  if (tool === "eraser") return pressErase(view, event);
  const at = (e) => {
    const { sx, sy } = view.pointIn(e);
    const p = view.toBoard(sx, sy);
    return [p.x, p.y];
  };
  const start = at(event);
  const points = [start];
  const width = widthOf(tool, settings.width);
  const draft = { tool, tone: settings.tone, width, dashed: settings.dashed, points: [[0, 0], [0, 0]] };
  const preview = s("svg", { class: `cv-stroke-svg cv-draw-preview is-${tool}`, "aria-hidden": "true" });
  const holder = h("div", { class: "cv-tile cv-stroke cv-draw-live", style: { left: "0px", top: "0px", width: "1px", height: "1px",
    "--item-tone": settings.tone ? `var(--tone-${settings.tone})` : (tool === "highlighter" ? "var(--select)" : "var(--text)") } }, preview);
  holder.classList.add(`is-${tool}`);
  view.layer.append(holder);
  let end = start;
  const redraw = (shift) => {
    preview.replaceChildren();
    if (tool === "pen" || tool === "highlighter") draft.points = points;
    else draft.points = [start, shift ? constrain(tool, start, end) : end];
    preview.append(strokeShape(draft));
  };
  redraw(false);
  view.surface.setPointerCapture?.(event.pointerId);
  const move = (e) => {
    for (const ev of e.getCoalescedEvents?.() || [e]) {
      const p = at(ev);
      if (tool === "pen" || tool === "highlighter") {
        const last = points[points.length - 1];
        if (Math.hypot(p[0] - last[0], p[1] - last[1]) * (view.view?.k || 1) >= 1.5) points.push(p);
      } else end = p;
    }
    redraw(e.shiftKey);
  };
  const up = async (e) => {
    view.surface.removeEventListener("pointermove", move);
    view.surface.removeEventListener("pointerup", up);
    view.surface.removeEventListener("pointercancel", up);
    holder.remove();
    if (e.type === "pointercancel") return;
    let saved;
    if (tool === "pen" || tool === "highlighter") {
      const k = view.view?.k || 1;
      saved = reduce(points, { epsilon: 0.6 / k });
    } else {
      const last = e.shiftKey ? constrain(tool, start, end) : end;
      if (Math.hypot(last[0] - start[0], last[1] - start[1]) * (view.view?.k || 1) < 4) {
        announce(`Drag to draw ${tool === "ellipse" ? "an" : "a"} ${TOOLS[tool].toLowerCase()}.`);
        return;
      }
      saved = [start, last].map(([x, y]) => [Math.round(x), Math.round(y)]);
    }
    await addStroke(view, { tool, points: saved, width, tone: settings.tone, dashed: settings.dashed });
  };
  view.surface.addEventListener("pointermove", move);
  view.surface.addEventListener("pointerup", up);
  view.surface.addEventListener("pointercancel", up);
  return undefined;
}

// Points in board units -> an item at their top-left, saved as one step.
export async function addStroke(view, { tool, points, width, tone, dashed }) {
  const mx = Math.min(...points.map((p) => p[0]));
  const my = Math.min(...points.map((p) => p[1]));
  const item = { type: "stroke", tool, x: mx, y: my, points: points.map(([x, y]) => [x - mx, y - my]), width,
    ...(tone ? { tone } : {}), ...(dashed ? { dashed: true } : {}) };
  try {
    const result = await api.post(`${view.url}/items/insert`, { items: [item] });
    view.apply(result.document);
    const id = result.item_ids[0];
    const what = A_TOOL[tool];
    view.record(`drawing ${what}`, { op: "remove", ids: [id] }, { op: "insert", items: view.snapshot([id]) });
    view.setCurrent(id);
    announce(`Drew ${what}${tone ? ` in colour ${tone}` : ""}${dashed ? ", dashed" : ""}.`);
    return id;
  } catch (error) {
    view.ctx.notify(`Couldn't draw that. ${error.detail?.errors ? Object.values(error.detail.errors)[0] : error.message}`);
    return null;
  }
}

// The eraser: every stroke the drag touches is marked, and taken off on release.
function pressErase(view, event) {
  const hit = new Set();
  const touch = (e) => {
    for (const el of document.elementsFromPoint(e.clientX, e.clientY)) {
      const tile = el.closest?.(".cv-stroke[data-id]");
      if (tile && view.layer.contains(tile) && !view.item(tile.dataset.id)?.locked && !hit.has(tile.dataset.id)) {
        hit.add(tile.dataset.id);
        tile.classList.add("is-erasing");
      }
    }
  };
  touch(event);
  view.surface.setPointerCapture?.(event.pointerId);
  const move = (e) => {
    for (const ev of e.getCoalescedEvents?.() || [e]) touch(ev);
  };
  const up = () => {
    view.surface.removeEventListener("pointermove", move);
    view.surface.removeEventListener("pointerup", up);
    view.surface.removeEventListener("pointercancel", up);
    if (hit.size) view.remove([...hit], { verb: "Erased", doing: "erasing" });
    else announce("Nothing to erase there.");
  };
  view.surface.addEventListener("pointermove", move);
  view.surface.addEventListener("pointerup", up);
  view.surface.addEventListener("pointercancel", up);
}

// Enter in draw mode: the chosen shape, 160 by 100 (a line 160 long), in the middle.
export async function addShapeByKey(view) {
  const { tool } = settings;
  if (!SHAPES.includes(tool)) {
    announce(tool === "eraser" ? "The eraser needs a pointer. Select strokes and press Delete instead." : "A pen line needs a pointer. Choose a shape to add one with Enter.");
    return;
  }
  const middle = view.toBoard(view.surface.clientWidth / 2, view.surface.clientHeight / 2);
  const x = Math.round(middle.x - 80);
  const y = Math.round(middle.y - 50);
  const points = tool === "line" || tool === "arrow" ? [[x, y + 50], [x + 160, y + 50]] : [[x, y], [x + 160, y + 100]];
  const id = await addStroke(view, { tool, points, width: widthOf(tool, settings.width), tone: settings.tone, dashed: settings.dashed });
  if (id) {
    view.select([id]);
    view.itemEls.get(id)?.focus({ preventScroll: true });
  }
}
