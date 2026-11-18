// Placing things on a map's overlay layers: the tools that do it, the side
// panel (layers, and the chosen item's settings), the ruler with the map's
// scale and travel times, the right-click menu of a linked item, and saving.
// map/editor.js routes the pointer, the keys and undo here for these tools;
// map/view.js gives the panel its place beside the map.
//
// Tools (letter keys while the map has focus, no modifier):
//   P pin       A region (an area)   D path     T label
//   V arrange (select, move, edit a region's or path's points)   K ruler
//
// Every change is one step of the map's undo (map/undo.js holds it): the
// layers it touched, as they were and as they are, and the order of the
// layers. Changed layers are saved whole, a moment after the last change
// (POST /maps/{id}/layers), like stamps and rivers.
import { api } from "../api.js";
import { cardCombobox } from "../cardpicker.js";
import { registerContextMenu } from "../contextmenu.js";
import { docUrl } from "../docactions.js";
import { confirmDialog, formDialog } from "../dialogs.js";
import { announce, h, icon, iconButton, uid } from "../dom.js";
import { getKind } from "../kinds/index.js";
import { openMenu } from "../menu.js";
import {
  ITEM_KINDS, KIND_NAMES, LIMITS, MAX_LAYERS, PIN_SHAPES, fullLayer, insertAt, itemAt, itemId, itemsIn, layerShows,
  lineDistance, lineLength, movedItem, newLayer, nextLayerName, vertexAt,
} from "./overlays.js";
import { drawOverlays, labelExtent } from "./pins.js";
import { BUILTIN_UNITS, describeLength, formatNumber, scaleFor, unitTable } from "./scale.js";
import { ZOOMS } from "./tiles.js";

export const PLACING_TOOLS = [
  { id: "pin", key: "p", label: "Pin", hint: "Click to place a pin on the chosen layer." },
  { id: "region", key: "a", label: "Region", hint: "Click the corners of a region; double-click or Enter closes it, Backspace takes the last corner back, Escape cancels." },
  { id: "path", key: "d", label: "Path", hint: "Click the points of a path; double-click or Enter finishes it, Backspace takes the last point back, Escape cancels." },
  { id: "label", key: "t", label: "Label", hint: "Click where a label goes and type it." },
  { id: "arrange", key: "v", label: "Arrange", hint: "Click to choose a place, Shift and click for more, or drag round several. Drag to move them; Delete removes them. A chosen region's or path's points can be dragged; Alt and click takes one away, double-click on its edge adds one. Double-click a linked place to open it." },
  { id: "ruler", key: "k", label: "Ruler", hint: "Click points to measure; double-click or Enter ends the line, Escape clears it." },
];
const TOOL_KIND = { pin: "pins", region: "regions", path: "paths", label: "labels" };
const DOUBLE = 450;          // ms: a second click this soon on the same spot is a double-click
const NEAR = 8;              // px: how close a click has to be to a place
const KEEPALIVE_LIMIT = 60_000;
const SHAPE_NAMES = { dot: "Dot", square: "Square", triangle: "Triangle", diamond: "Diamond", star: "Star", flag: "Flag", ring: "Ring", cross: "Cross" };
const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const half = (v) => Math.round(v * 2) / 2;              // corners and points sit on half cells
const centreOf = (v) => Math.floor(v) + 0.5;            // pins and labels sit in a cell's middle

export class Placing {
  constructor(editor, saved = {}) {
    this.editor = editor;
    this.layers = [];
    this.active = "";                 // the layer new places go on
    this.selected = new Set();        // item ids (unique within a map's layers)
    this.draft = null;                // { kind, points, at, px }: a region or path being drawn
    this.ruler = null;                // { points, done }
    this.drag = null;
    this.pointer = null;              // where the pointer is, in cells (fractions)
    this.clusters = [];
    this.out = { put: new Set(), remove: new Set(), order: false };
    this.pinIcon = saved.pinIcon || "dot";
    this.pinColour = saved.pinColour || "";
    this.labelSize = saved.labelSize || "medium";
    this.build();
  }

  get view() { return this.editor.view; }
  get renderer() { return this.view.renderer; }
  get ctx() { return this.view.ctx; }
  get library() { return this.editor.library; }
  get unsaved() { return this.out.put.size + this.out.remove.size > 0 || this.out.order; }
  settings() { return { pinIcon: this.pinIcon, pinColour: this.pinColour, labelSize: this.labelSize }; }

  // --- the layers as the map has them ---

  setLayers(raw) {
    this.layers = (raw || []).map(fullLayer);
    if (!this.layers.some((layer) => layer.id === this.active)) this.active = this.layers.at(-1)?.id || "";
    for (const id of [...this.selected]) if (!this.find(id)) this.selected.delete(id);
    this.render();
    this.view.timeline?.placesChanged();   // where characters show follows the pins and regions
  }

  layer(id) { return this.layers.find((layer) => layer.id === id) || null; }

  // Where an item is: { layer, kind, item, index } or null.
  find(id) {
    for (const layer of this.layers) {
      for (const kind of ITEM_KINDS) {
        const index = layer[kind].findIndex((item) => item.id === id);
        if (index >= 0) return { layer, kind, item: layer[kind][index], index };
      }
    }
    return null;
  }

  // Change the layers: `change(layers)` returns the new list, with each layer
  // it changed as a new object (the others the same objects). One undo step.
  commit(change, label = "") {
    const before = this.layers;
    this.layers = change(before);
    this.finish(before, label);
  }

  // Record the step from `before` to the layers as they are now.
  finish(before, label = "") {
    const was = new Map(before.map((layer) => [layer.id, layer]));
    const now = new Map(this.layers.map((layer) => [layer.id, layer]));
    const pairsBefore = [], pairsAfter = [];
    for (const [id, layer] of now) {
      if (was.get(id) !== layer) {
        pairsBefore.push([id, was.get(id) || null]);
        pairsAfter.push([id, layer]);
      }
    }
    for (const [id, layer] of was) {
      if (!now.has(id)) {
        pairsBefore.push([id, layer]);
        pairsAfter.push([id, null]);
      }
    }
    const orderBefore = before.map((layer) => layer.id), orderAfter = this.layers.map((layer) => layer.id);
    const reordered = orderBefore.join() !== orderAfter.join();
    if (!pairsAfter.length && !reordered) return;
    const items = (pairs) => pairs.reduce((sum, [, layer]) => sum + (layer ? ITEM_KINDS.reduce((n, k) => n + layer[k].length, 0) : 0), 0);
    this.editor.push({ kind: "layers", label, before: pairsBefore, after: pairsAfter, orderBefore, orderAfter, bytes: (items(pairsBefore) + items(pairsAfter)) * 160 + 200 });
    this.noteChanged(pairsAfter, reordered);
  }

  // Undo or redo a step.
  apply(step, forward) {
    const pairs = forward ? step.after : step.before;
    const byId = new Map(this.layers.map((layer) => [layer.id, layer]));
    for (const [id, layer] of pairs) {
      if (layer) byId.set(id, layer);
      else byId.delete(id);
    }
    this.layers = (forward ? step.orderAfter : step.orderBefore).map((id) => byId.get(id)).filter(Boolean);
    this.noteChanged(pairs, step.orderBefore.join() !== step.orderAfter.join());
    if (!this.layer(this.active)) this.active = this.layers.at(-1)?.id || "";
    for (const id of [...this.selected]) if (!this.find(id)) this.selected.delete(id);
  }

  noteChanged(pairs, reordered) {
    for (const [id, layer] of pairs) {
      if (layer) {
        this.out.put.add(id);
        this.out.remove.delete(id);
      } else {
        this.out.put.delete(id);
        this.out.remove.add(id);
      }
    }
    if (reordered || pairs.some(([, layer]) => !layer)) this.out.order = true;
    this.view.timeline?.placesChanged();
    this.editor.changed();
    this.editor.saveSoon();
    this.render();
    this.renderer?.requestDraw();
  }

  // A layer replaced by `fn(copy)`'s changes, in a new list.
  withLayer(layers, id, fn) {
    return layers.map((layer) => {
      if (layer.id !== id) return layer;
      const copy = { ...layer, ...Object.fromEntries(ITEM_KINDS.map((k) => [k, [...layer[k]]])) };
      fn(copy);
      return copy;
    });
  }

  updateItem(id, fields, label = "") {
    const where = this.find(id);
    if (!where) return;
    this.commit((layers) => this.withLayer(layers, where.layer.id, (copy) => {
      copy[where.kind][where.index] = { ...where.item, ...fields };
    }), label);
  }

  // The layer new places go on: the chosen one, or a new "Layer 1" when there
  // is none (made with the first place, in the same undo step). A hidden or
  // locked layer won't take any (it says so).
  targetLayer() {
    const layer = this.layer(this.active);
    if (!layer) return this.layers.length >= MAX_LAYERS ? null : newLayer(nextLayerName(this.layers));
    if (layer.locked || !layer.visible) {
      announce(`The layer ${layer.name} is ${layer.locked ? "locked" : "hidden"}. Choose another layer, or ${layer.locked ? "unlock" : "show"} it.`);
      return null;
    }
    return layer;
  }

  addItem(kind, item) {
    const layer = this.targetLayer();
    if (!layer) return null;
    if (layer[kind].length >= LIMITS[kind]) {
      announce(`A layer can hold ${LIMITS[kind].toLocaleString()} ${kind} at most.`);
      return null;
    }
    const fresh = !this.layer(layer.id);
    this.commit((layers) => (fresh ? [...layers, { ...layer, [kind]: [item] }] : this.withLayer(layers, layer.id, (copy) => { copy[kind].push(item); })),
      `new ${KIND_NAMES[kind]}`);
    if (fresh) this.active = layer.id;
    this.selected = new Set([item.id]);
    this.render();
    return item;
  }

  deleteSelected() {
    const ids = new Set(this.selected);
    if (!ids.size) return false;
    this.commit((layers) => layers.map((layer) => {
      if (!ITEM_KINDS.some((k) => layer[k].some((item) => ids.has(item.id)))) return layer;
      return { ...layer, ...Object.fromEntries(ITEM_KINDS.map((k) => [k, layer[k].filter((item) => !ids.has(item.id))])) };
    }), "delete");
    this.selected.clear();
    announce(`Removed ${plural(ids.size, "place")}.`);
    this.render();
    return true;
  }

  // --- pointer ---

  reachCells(px = NEAR) {
    return (px * (window.devicePixelRatio || 1)) / this.renderer.zoom;
  }

  labelBox() {
    const scale = window.devicePixelRatio || 1, zoom = this.renderer.zoom, ctx = this.renderer.ctx;
    return (label) => {
      const { w, h: height } = labelExtent(ctx, label, scale);
      return { w: w / zoom, h: height / zoom };
    };
  }

  hit(x, y, { locked = false } = {}) {
    return itemAt(this.layers, x, y, this.renderer.zoom, { reach: this.reachCells(), labelBox: this.labelBox(), locked });
  }

  clusterAt(event) {
    const [px, py] = this.view.pixelOf(event), r = 14 * (window.devicePixelRatio || 1);
    return this.clusters.find((c) => Math.hypot(c.x - px, c.y - py) <= r) || null;
  }

  cellOf(event) {
    const [px, py] = this.view.pixelOf(event);
    return this.renderer.cellAt(px, py);
  }

  clampCell(x, y) {
    const { width, height } = this.view.model;
    return [Math.max(0, Math.min(width, x)), Math.max(0, Math.min(height, y))];
  }

  // A click on the same spot this soon after the last one.
  isDouble(event) {
    const now = performance.now(), [px, py] = this.view.pixelOf(event), last = this.lastClick;
    this.lastClick = { at: now, px, py };
    return Boolean(last && now - last.at < DOUBLE && Math.hypot(px - last.px, py - last.py) < NEAR * 1.5);
  }

  down(event) {
    const tool = this.editor.tool;
    const { x, y } = this.cellOf(event);
    const double = this.isDouble(event);
    if (tool === "ruler") return this.rulerDown(x, y, double);
    if (tool === "arrange") return this.arrangeDown(event, x, y, double);
    if (tool === "pin") {
      const [px, py] = this.clampCell(centreOf(x), centreOf(y));
      const pin = this.addItem("pins", { id: itemId("pins"), x: px, y: py, name: "", icon: this.pinIcon === "dot" ? "" : this.pinIcon, color: this.pinColour, card_id: "", map_id: "" });
      if (pin) announce("Pin placed. Its settings are in the side panel.");
      return;
    }
    if (tool === "label") return this.labelDown(x, y);
    if (tool === "region" || tool === "path") return this.drawDown(TOOL_KIND[tool], x, y, double);
  }

  move(event) {
    const { x, y } = this.cellOf(event);
    this.pointer = { x, y };
    const drag = this.drag;
    if (drag) {
      if (drag.type === "box") drag.to = { x, y };
      else if (drag.type === "move") {
        const dx = Math.round(x - drag.from.x), dy = Math.round(y - drag.from.y);
        if (dx !== drag.dx || dy !== drag.dy) {
          drag.dx = dx;
          drag.dy = dy;
          this.layers = drag.before.map((layer) => {
            if (!ITEM_KINDS.some((k) => layer[k].some((item) => this.selected.has(item.id)))) return layer;
            return { ...layer, ...Object.fromEntries(ITEM_KINDS.map((k) => [k, layer[k].map((item) => (this.selected.has(item.id) ? movedItem(k, item, dx, dy) : item))])) };
          });
        }
      } else if (drag.type === "vertex") {
        const [vx, vy] = this.clampCell(half(x), half(y));
        this.layers = this.withLayer(drag.before, drag.layerId, (copy) => {
          const item = copy[drag.kind][drag.index];
          const points = item.points.map((p, i) => (i === drag.vertex ? [vx, vy] : p));
          copy[drag.kind][drag.index] = { ...item, points };
        });
      }
    }
    this.renderer?.requestDraw();
  }

  up() {
    const drag = this.drag;
    this.drag = null;
    if (!drag) return;
    if (drag.type === "box") {
      const { from, to } = drag;
      if (Math.abs(to.x - from.x) * this.renderer.zoom < 4 && Math.abs(to.y - from.y) * this.renderer.zoom < 4) {
        this.render();
        return;
      }
      const box = { x0: Math.min(from.x, to.x), y0: Math.min(from.y, to.y), x1: Math.max(from.x, to.x), y1: Math.max(from.y, to.y) };
      for (const { item } of itemsIn(this.layers, box, this.renderer.zoom)) this.selected.add(item.id);
      announce(`${plural(this.selected.size, "place")} chosen.`);
      this.render();
    } else if (drag.type === "move" && (drag.dx || drag.dy)) {
      this.finish(drag.before, "move");
    } else if (drag.type === "vertex") {
      this.finish(drag.before, "move a point");
    }
    this.renderer?.requestDraw();
  }

  // --- arrange ---

  arrangeDown(event, x, y, double) {
    const reach = this.reachCells();
    // A chosen region's or path's own points first.
    const one = this.selected.size === 1 ? this.find([...this.selected][0]) : null;
    if (one && (one.kind === "regions" || one.kind === "paths") && !one.layer.locked) {
      const vertex = vertexAt(one.item.points, x, y, reach);
      if (vertex >= 0) {
        if (event.altKey) {
          const least = one.kind === "regions" ? 3 : 2;
          if (one.item.points.length <= least) return announce(`A ${KIND_NAMES[one.kind]} needs ${least} points at least.`);
          this.updateItem(one.item.id, { points: one.item.points.filter((_, i) => i !== vertex) }, "remove a point");
          return announce("Point taken away.");
        }
        this.drag = { type: "vertex", before: this.layers, layerId: one.layer.id, kind: one.kind, index: one.index, vertex };
        return;
      }
      if (double && lineDistance(x, y, one.item.points, one.kind === "regions") <= reach) {
        const at = insertAt(one.item.points, x, y, one.kind === "regions");
        const points = [...one.item.points];
        points.splice(at, 0, this.clampCell(half(x), half(y)));
        this.updateItem(one.item.id, { points }, "add a point");
        return announce("Point added.");
      }
    }
    const cluster = this.clusterAt(event);
    if (cluster) {
      const [px, py] = this.view.pixelOf(event);
      this.view.zoomStep(1, px, py);
      this.view.zoomStep(1, px, py);
      return announce(`${plural(cluster.pins.length, "pin")} here. Zoomed in.`);
    }
    const hit = this.hit(x, y);
    if (hit && double) return this.openLink(hit.item, { beside: true });
    if (hit) {
      if (event.shiftKey) {
        if (this.selected.has(hit.item.id)) this.selected.delete(hit.item.id);
        else this.selected.add(hit.item.id);
      } else if (!this.selected.has(hit.item.id)) this.selected = new Set([hit.item.id]);
      if (this.selected.has(hit.item.id)) this.drag = { type: "move", before: this.layers, from: { x, y }, dx: 0, dy: 0 };
      this.render();
      return;
    }
    if (!event.shiftKey) this.selected.clear();
    this.drag = { type: "box", from: { x, y }, to: { x, y } };
    this.render();
  }

  // Open what a place links to: its card, else its map.
  openLink(item, { beside = true } = {}) {
    if (item.card_id) return this.ctx.open("card", item.card_id, { beside, focus: true });
    if (item.map_id) return this.ctx.open("map", item.map_id, { beside, focus: true });
    announce("That place isn't linked to a card or a map.");
  }

  // --- regions and paths, point by point ---

  drawDown(kind, x, y, double) {
    const point = this.clampCell(half(x), half(y));
    const draft = this.draft;
    if (draft && draft.kind === kind) {
      if (double) return this.finishDraft({ say: true });
      const last = draft.points[draft.points.length - 1];
      if (last[0] !== point[0] || last[1] !== point[1]) draft.points.push(point);
    } else {
      this.draft = { kind, points: [point] };
      announce(kind === "regions" ? "Region started. Click its corners; double-click or Enter closes it." : "Path started. Click its points; double-click or Enter finishes it.");
    }
    this.renderer.requestDraw();
  }

  finishDraft({ say = false } = {}) {
    const draft = this.draft;
    if (!draft) return;
    this.draft = null;
    const least = draft.kind === "regions" ? 3 : 2;
    if (draft.points.length < least) {
      if (say) announce(`A ${KIND_NAMES[draft.kind]} needs ${least} points at least.`);
      this.renderer?.requestDraw();
      return;
    }
    const item = draft.kind === "regions"
      ? { id: itemId("regions"), points: draft.points, name: "", color: "", card_id: "", map_id: "" }
      : { id: itemId("paths"), points: draft.points, name: "", color: "", width: 2, style: "solid", card_id: "" };
    if (this.addItem(draft.kind, item) && say) announce(`${draft.kind === "regions" ? "Region" : "Path"} of ${draft.points.length} points made. Its settings are in the side panel.`);
  }

  // --- labels ---

  async labelDown(x, y) {
    const [lx, ly] = this.clampCell(centreOf(x), centreOf(y));
    const sizeId = uid("f-");
    const size = h("select", { id: sizeId }, ["small", "medium", "large"].map((s) => h("option", { value: s, selected: s === this.labelSize }, s[0].toUpperCase() + s.slice(1))));
    let made = null;
    await formDialog({
      title: "New label",
      submitLabel: "Place",
      fields: [
        { name: "text", label: "Text", required: true, value: "" },
        { control: h("div", { class: "form-field" }, h("label", { for: sizeId }, "Size"), size) },
      ],
      onSubmit: ({ text }) => {
        const words = String(text || "").trim();
        if (!words) throw new Error("A label needs some text.");
        if (words.length > 200) throw new Error("A label can be 200 characters at most.");
        this.labelSize = size.value;
        this.editor.remember();
        made = { id: itemId("labels"), x: lx, y: ly, text: words, size: size.value, color: "" };
      },
    });
    if (made && this.addItem("labels", made)) announce("Label placed.");
    this.view.canvas.focus({ preventScroll: true });
  }

  // --- the ruler ---

  rulerDown(x, y, double) {
    const point = [x, y];
    if (!this.ruler || this.ruler.done) this.ruler = { points: [point], done: false };
    else if (double) {
      this.ruler.done = true;
      announce(this.rulerWords());
    } else this.ruler.points.push(point);
    this.render();
    this.renderer.requestDraw();
  }

  rulerPoints() {
    if (!this.ruler) return [];
    return this.ruler.done || !this.pointer ? this.ruler.points : [...this.ruler.points, [this.pointer.x, this.pointer.y]];
  }

  rulerWords() {
    const length = describeLength(lineLength(this.rulerPoints()), this.view.doc.data.scale, this.library.travel);
    return [length.text, ...length.times.map((t) => `${t.mode}: ${t.text}`)].join("; ");
  }

  // --- keys (returns whether the key was taken) ---

  keydown(event) {
    const key = event.key;
    if (this.draft) {
      if (key === "Escape") { this.draft = null; announce("Cancelled."); this.renderer.requestDraw(); return true; }
      if (key === "Enter") { this.finishDraft({ say: true }); return true; }
      if (key === "Backspace") {
        this.draft.points.pop();
        if (!this.draft.points.length) this.draft = null;
        this.renderer.requestDraw();
        return true;
      }
    }
    if (this.ruler && this.editor.tool === "ruler") {
      if (key === "Escape") { this.ruler = null; this.render(); this.renderer.requestDraw(); return true; }
      if (key === "Enter" && !this.ruler.done) { this.ruler.done = true; announce(this.rulerWords()); this.render(); return true; }
      if (key === "Backspace" && !this.ruler.done) { this.ruler.points.pop(); if (!this.ruler.points.length) this.ruler = null; this.render(); this.renderer.requestDraw(); return true; }
    }
    if (this.selected.size && (key === "Delete" || key === "Backspace")) return this.deleteSelected();
    if (this.selected.size && key === "Escape") {
      this.selected.clear();
      this.render();
      this.renderer.requestDraw();
      return true;
    }
    return false;
  }

  // A tool other than these was chosen: what's half-drawn becomes a place (or goes).
  leaveTool() {
    this.finishDraft();
    this.drag = null;
    this.selected.clear();
  }

  // Another view edits now: nothing half-done stays.
  forget() {
    this.draft = null;
    this.drag = null;
  }

  // --- drawing ---

  draw(ctx) {
    const r = this.renderer, scale = window.devicePixelRatio || 1, colours = this.colours();
    this.clusters = drawOverlays(ctx, this.layers, { left: r.left, top: r.top, zoom: r.zoom, scale, width: r.canvas.width, height: r.canvas.height }, {
      colours, icons: this.library.pinSprites, selected: this.selected,
      editing: this.selected.size === 1 && this.editor.tool === "arrange" ? this.find([...this.selected][0]) : null,
    });
    const sx = (x) => r.left + x * r.zoom, sy = (y) => r.top + y * r.zoom;
    ctx.save();
    const line = (points, closed, colour, dash = []) => {
      if (points.length < 1) return;
      ctx.beginPath();
      points.forEach(([x, y], i) => ctx[i ? "lineTo" : "moveTo"](sx(x), sy(y)));
      if (closed) ctx.closePath();
      ctx.setLineDash(dash.map((d) => d * scale));
      ctx.lineWidth = 2 * scale;
      ctx.strokeStyle = colours.paper;
      ctx.stroke();
      ctx.lineWidth = Math.max(1, scale);
      ctx.strokeStyle = colour;
      ctx.stroke();
      ctx.setLineDash([]);
    };
    if (this.draft && this.view.editing) {
      const points = this.pointer ? [...this.draft.points, this.clampCell(half(this.pointer.x), half(this.pointer.y))] : this.draft.points;
      line(points, this.draft.kind === "regions", colours.accent, [6, 4]);
    }
    if (this.ruler && this.editor.tool === "ruler") {
      const points = this.rulerPoints();
      line(points, false, colours.accent);
      const end = points[points.length - 1];
      if (end) {
        const words = describeLength(lineLength(points), this.view.doc.data.scale, this.library.travel).text;
        ctx.font = `600 ${Math.round(12 * scale)}px system-ui, sans-serif`;
        ctx.textAlign = "left";
        ctx.textBaseline = "bottom";
        ctx.lineWidth = 3 * scale;
        ctx.strokeStyle = colours.paper;
        ctx.strokeText(words, sx(end[0]) + 8 * scale, sy(end[1]) - 6 * scale);
        ctx.fillStyle = colours.ink;
        ctx.fillText(words, sx(end[0]) + 8 * scale, sy(end[1]) - 6 * scale);
      }
    }
    if (this.drag?.type === "box") {
      const { from, to } = this.drag;
      ctx.setLineDash([4 * scale, 3 * scale]);
      ctx.lineWidth = Math.max(1, scale);
      ctx.strokeStyle = colours.accent;
      ctx.strokeRect(sx(Math.min(from.x, to.x)), sy(Math.min(from.y, to.y)), Math.abs(to.x - from.x) * r.zoom, Math.abs(to.y - from.y) * r.zoom);
    }
    ctx.restore();
  }

  colours() {
    const t = this.view.tokens;
    return { accent: t.frame, onAccent: t.onAccent || "#ffffff", paper: t.paper, ink: t.ink || "#222222" };
  }

  // --- the right-click menu of a linked place ---

  bindMenu(canvas) {
    registerContextMenu(canvas, () => {
      const at = this.pointer;
      const hit = at && this.renderer ? this.hit(at.x, at.y, { locked: true }) : null;
      if (!hit || (!hit.item.card_id && !hit.item.map_id)) return null;
      const { item } = hit;
      const name = item.name || item.text || KIND_NAMES[hit.kind];
      return {
        target: canvas, focus: canvas,
        open: (options) => {
          const items = [];
          if (item.card_id) {
            items.push({ label: "Open card beside", icon: "columns", onSelect: () => this.ctx.open("card", item.card_id, { beside: true, focus: true }) },
              { label: "Open card here", icon: "file", onSelect: () => this.ctx.open("card", item.card_id, { focus: true }) });
            const more = this.ctx.store.getDoc("card", item.card_id) ? getKind("card")?.menuItems?.(item.card_id, { ...this.ctx, anchor: canvas }) || [] : [];
            if (more.length) items.push({ separator: true }, ...more);
          }
          if (item.map_id) {
            if (items.length) items.push({ separator: true });
            items.push({ label: "Open map beside", icon: "columns", onSelect: () => this.ctx.open("map", item.map_id, { beside: true, focus: true }) },
              { label: "Open map here", icon: "file", onSelect: () => this.ctx.open("map", item.map_id, { focus: true }) });
          }
          openMenu(canvas, items, { ...options, label: `Actions for ${name}` });
        },
      };
    });
  }

  // --- saving ---

  body() {
    const put = [...this.out.put].map((id) => this.layer(id)).filter(Boolean);
    return { put, remove: [...this.out.remove], order: this.layers.map((layer) => layer.id) };
  }

  async save() {
    if (!this.unsaved) return;
    const sent = { put: new Set(this.out.put), remove: new Set(this.out.remove), order: this.out.order };
    const body = this.body();
    this.out = { put: new Set(), remove: new Set(), order: false };
    try {
      const answer = await api.post(`${this.view.url}/layers`, body);
      if (this.view.overlays) this.view.overlays.revision = answer.revision;
      this.view.session?.saved("layers", []);
      this.ctx.store.emit("map-overlays", { map: this.view.id });
    } catch (error) {
      for (const id of sent.put) if (!this.out.remove.has(id)) this.out.put.add(id);
      for (const id of sent.remove) if (!this.out.put.has(id)) this.out.remove.add(id);
      this.out.order ||= sent.order;
      throw error;
    }
  }

  sendLeaving(url) {
    if (!this.unsaved) return;
    const body = JSON.stringify(this.body());
    if (body.length <= KEEPALIVE_LIMIT) fetch(`${url}/layers`, { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true }).catch(() => {});
  }

  // --- the side panel ---

  build() {
    this.layerList = h("ul", { class: "map-layers", "aria-label": "Layers" });
    this.addLayerButton = h("button", { type: "button", class: "button ghost small" }, icon("plus", "icon small"), "New layer");
    this.addLayerButton.addEventListener("click", () => this.addLayer());
    this.details = h("div", { class: "map-details" });
    this.rulerBox = h("div", { class: "map-ruler", hidden: true });
    this.panel = h("aside", { class: "map-side", "aria-label": "Layers and places", hidden: true },
      h("div", { class: "map-side-head" }, h("h3", {}, "Layers"), this.addLayerButton),
      this.layerList, this.rulerBox, this.details);
  }

  render() {
    if (!this.panel || this.panel.hidden) return;
    this.renderLayers();
    this.renderRuler();
    this.renderDetails();
  }

  renderLayers() {
    const editing = this.view.editing;
    this.addLayerButton.disabled = !editing || this.layers.length >= MAX_LAYERS;
    const focused = document.activeElement?.closest?.(".map-layer")?.dataset.layer;
    const which = document.activeElement?.dataset?.role;
    this.layerList.replaceChildren(...[...this.layers].reverse().map((layer) => {
      const count = ITEM_KINDS.reduce((n, k) => n + layer[k].length, 0);
      const eye = iconButton(layer.visible ? "eye" : "eye-off", `${layer.visible ? "Hide" : "Show"} ${layer.name}`, { class: "icon-button", "aria-pressed": String(!layer.visible), disabled: !editing, dataset: { role: "eye" } });
      eye.addEventListener("click", () => this.updateLayer(layer.id, { visible: !layer.visible }, layer.visible ? "hide layer" : "show layer"));
      const lock = iconButton(layer.locked ? "lock" : "unlock", `${layer.locked ? "Unlock" : "Lock"} ${layer.name}`, { class: "icon-button", "aria-pressed": String(layer.locked), disabled: !editing, dataset: { role: "lock" } });
      lock.addEventListener("click", () => this.updateLayer(layer.id, { locked: !layer.locked }, layer.locked ? "unlock layer" : "lock layer"));
      const name = h("button", { type: "button", class: "map-layer-name", "aria-pressed": String(layer.id === this.active), dataset: { role: "name" },
        title: "New places go on the chosen layer" }, layer.name, h("span", { class: "map-layer-count" }, ` ${count.toLocaleString()}`));
      name.addEventListener("click", () => {
        this.active = layer.id;
        this.renderLayers();
        announce(`New places go on ${layer.name}.`);
      });
      const more = iconButton("more", `Actions for ${layer.name}`, { class: "icon-button", "aria-haspopup": "menu", disabled: !editing, dataset: { role: "more" } });
      more.addEventListener("click", () => this.layerMenu(layer, more));
      const range = layer.min_zoom || layer.max_zoom ? h("span", { class: "map-layer-range" }, zoomRange(layer)) : null;
      return h("li", { class: `map-layer${layer.id === this.active ? " is-active" : ""}${layer.visible ? "" : " is-hidden"}`, dataset: { layer: layer.id } },
        eye, name, range, lock, more);
    }));
    if (!this.layers.length) this.layerList.append(h("li", { class: "map-layer-empty" }, "No layers yet. Placing a pin, region, path or label makes one."));
    if (focused) this.layerList.querySelector(`[data-layer="${CSS.escape(focused)}"] [data-role="${which}"]`)?.focus();
  }

  updateLayer(id, fields, label) {
    this.commit((layers) => layers.map((layer) => (layer.id === id ? { ...layer, ...fields } : layer)), label);
  }

  addLayer() {
    const layer = newLayer(nextLayerName(this.layers));
    this.commit((layers) => [...layers, layer], "new layer");
    this.active = layer.id;
    this.renderLayers();
    announce(`Added ${layer.name}. New places go on it.`);
  }

  layerMenu(layer, anchor) {
    const at = this.layers.findIndex((l) => l.id === layer.id);
    openMenu(anchor, [
      { label: "Rename…", icon: "pen", onSelect: () => this.renameLayer(layer) },
      { label: "Opacity and zoom range…", icon: "settings", onSelect: () => this.layerSettings(layer) },
      { label: "Move up", icon: "arrow-up", disabled: at === this.layers.length - 1, onSelect: () => this.moveLayer(layer.id, 1) },
      { label: "Move down", icon: "arrow-down", disabled: at === 0, onSelect: () => this.moveLayer(layer.id, -1) },
      { separator: true },
      { label: "Delete layer…", icon: "trash", danger: true, onSelect: () => this.deleteLayer(layer) },
    ], { label: `Actions for ${layer.name}` });
  }

  async renameLayer(layer) {
    await formDialog({
      title: "Rename layer", submitLabel: "Rename",
      fields: [{ name: "name", label: "Name", required: true, value: layer.name }],
      onSubmit: ({ name }) => {
        const clean = String(name || "").split(/\s+/).filter(Boolean).join(" ");
        if (!clean || clean.length > 120) throw new Error("A layer needs a name of up to 120 characters.");
        this.updateLayer(layer.id, { name: clean }, "rename layer");
      },
    });
  }

  async layerSettings(layer) {
    const ids = { opacity: uid("f-"), min: uid("f-"), max: uid("f-") };
    const opacity = h("input", { id: ids.opacity, type: "range", min: 0, max: 100, step: 5, value: String(Math.round(layer.opacity * 100)), class: "map-range" });
    const shown = h("output", { for: ids.opacity }, `${Math.round(layer.opacity * 100)}%`);
    opacity.addEventListener("input", () => { shown.textContent = `${opacity.value}%`; });
    const zoomSelect = (id, value, none) => h("select", { id, class: "map-select" },
      h("option", { value: "0" }, none), ZOOMS.map((z) => h("option", { value: String(z), selected: z === value }, `${z * 100}%`)));
    const min = zoomSelect(ids.min, layer.min_zoom, "No limit"), max = zoomSelect(ids.max, layer.max_zoom, "No limit");
    await formDialog({
      title: `${layer.name}: opacity and zoom range`, submitLabel: "Save",
      fields: [
        { control: h("div", { class: "form-field" }, h("label", { for: ids.opacity }, "Opacity"), h("div", { class: "map-sea" }, opacity, shown)) },
        { control: h("div", { class: "form-field" }, h("label", { for: ids.min }, "Shown from zoom"), min) },
        { control: h("div", { class: "form-field" }, h("label", { for: ids.max }, "Shown up to zoom"), max,
          h("p", { class: "form-hint" }, "Outside this range the layer isn't drawn; it is still there.")) },
      ],
      onSubmit: () => {
        const lo = Number(min.value), hi = Number(max.value);
        if (lo && hi && lo > hi) throw new Error("The smallest zoom must be at or below the largest.");
        this.updateLayer(layer.id, { opacity: Number(opacity.value) / 100, min_zoom: lo, max_zoom: hi }, "layer settings");
      },
    });
  }

  moveLayer(id, direction) {
    const at = this.layers.findIndex((l) => l.id === id), to = at + direction;
    if (at < 0 || to < 0 || to >= this.layers.length) return;
    this.commit((layers) => {
      const next = [...layers];
      [next[at], next[to]] = [next[to], next[at]];
      return next;
    }, "move layer");
    announce(`${this.layer(id).name} moved ${direction > 0 ? "up" : "down"}.`);
  }

  async deleteLayer(layer) {
    const count = ITEM_KINDS.reduce((n, k) => n + layer[k].length, 0);
    const sure = await confirmDialog({
      title: "Delete layer?",
      message: `“${layer.name}” and the ${plural(count, "place")} on it are removed. Ctrl+Z on the map brings them back.`,
      confirmLabel: "Delete layer",
    });
    if (!sure) return;
    this.commit((layers) => layers.filter((l) => l.id !== layer.id), "delete layer");
    announce(`Deleted ${layer.name}.`);
  }

  // The ruler's words, and the scale and travel buttons.
  renderRuler() {
    const show = this.editor.tool === "ruler";
    this.rulerBox.hidden = !show;
    if (!show) return;
    const scale = this.view.doc?.data.scale;
    const points = this.ruler?.points || [];
    const length = points.length >= 2 ? describeLength(lineLength(points), scale, this.library.travel) : null;
    const setScale = h("button", { type: "button", class: "button ghost small", disabled: !length || !this.view.editing }, "Set the map's scale from this line…");
    setScale.addEventListener("click", () => this.scaleDialog(lineLength(points)));
    const clearScale = h("button", { type: "button", class: "button ghost small", disabled: !scale || !this.view.editing }, "Clear the scale");
    clearScale.addEventListener("click", () => this.saveScale(null));
    const travel = h("button", { type: "button", class: "button ghost small" }, "Travel modes…");
    travel.addEventListener("click", () => this.travelDialog());
    this.rulerBox.replaceChildren(
      h("h3", {}, "Ruler"),
      h("p", { class: "map-ruler-length", role: "status" }, length ? length.text : "Click two points or more on the map."),
      length?.times.length ? h("ul", { class: "map-ruler-times" }, length.times.map((t) => h("li", {}, `${t.mode}: ${t.text}`))) : null,
      h("p", { class: "form-hint" }, scale ? `Scale: ${formatNumber(scale.cells)} cells = ${formatNumber(scale.distance)} ${scale.unit}.` : "This map has no scale yet: lengths are in cells."),
      h("div", { class: "map-side-buttons" }, setScale, clearScale, travel));
  }

  async scaleDialog(cells) {
    const units = unitTable(this.library.travel);
    const ids = { distance: uid("f-"), unit: uid("f-") };
    const distance = h("input", { id: ids.distance, type: "number", min: "0", step: "any", required: true, class: "map-number" });
    const current = this.view.doc.data.scale?.unit || "km";
    const unit = h("select", { id: ids.unit, class: "map-select" }, Object.values(units).map((u) => h("option", { value: u.id, selected: u.id === current }, `${u.name} (${u.id})`)));
    await formDialog({
      title: "Set the map's scale", submitLabel: "Set scale",
      fields: [
        { control: h("p", {}, `The line you measured is ${formatNumber(cells)} cells long. How far is that?`) },
        { control: h("div", { class: "form-field" }, h("label", { for: ids.distance }, "Distance"), distance) },
        { control: h("div", { class: "form-field" }, h("label", { for: ids.unit }, "Unit"), unit) },
      ],
      onSubmit: async () => {
        const scale = scaleFor(cells, Number(distance.value), unit.value);
        if (!scale) throw new Error("The distance must be a number above 0.");
        await this.saveScale(scale);
      },
    });
  }

  async saveScale(scale) {
    const doc = await api.patch(docUrl(this.ctx, this.view.id), { data: { scale } });
    this.view.doc = doc;
    this.ctx.store.setDocument(doc, this.view);
    this.render();
    this.renderer.requestDraw();
    announce(scale ? `Scale set: ${formatNumber(scale.cells)} cells are ${formatNumber(scale.distance)} ${scale.unit}.` : "The map's scale is cleared.");
  }

  // The world's travel modes and units, edited as rows.
  async travelDialog() {
    const travel = this.library.travel || { units: [], modes: [] };
    const units = (travel.units || []).map((u) => ({ ...u }));
    const modes = (travel.modes || []).map((m) => ({ ...m }));
    const unitRows = h("div", { class: "map-travel-rows" }), modeRows = h("div", { class: "map-travel-rows" });
    const unitChoices = () => [...BUILTIN_UNITS, ...units.filter((u) => u.id)];
    const drawUnits = () => unitRows.replaceChildren(...units.map((unit, index) => {
      const name = h("input", { type: "text", value: unit.name || "", "aria-label": `Unit ${index + 1}: name`, class: "map-text" });
      name.addEventListener("input", () => {
        unit.name = name.value;
        if (!unit.fixed) unit.id = slug(name.value, units, index);
      });
      name.addEventListener("change", drawModes);
      const km = h("input", { type: "number", min: "0", step: "any", value: unit.km ?? "", "aria-label": `Unit ${index + 1}: kilometres in one`, class: "map-number" });
      km.addEventListener("input", () => { unit.km = Number(km.value); });
      const remove = iconButton("x", `Remove unit ${index + 1}`, { class: "icon-button" });
      remove.addEventListener("click", () => { units.splice(index, 1); drawUnits(); drawModes(); });
      return h("div", { class: "map-travel-row" }, name, h("span", { class: "map-option-label" }, "= km"), km, remove);
    }));
    const drawModes = () => modeRows.replaceChildren(...modes.map((mode, index) => {
      const name = h("input", { type: "text", value: mode.name || "", "aria-label": `Travel mode ${index + 1}: name`, class: "map-text" });
      name.addEventListener("input", () => { mode.name = name.value; });
      const distance = h("input", { type: "number", min: "0", step: "any", value: mode.distance ?? "", "aria-label": `Travel mode ${index + 1}: distance`, class: "map-number" });
      distance.addEventListener("input", () => { mode.distance = Number(distance.value); });
      const unit = h("select", { class: "map-select", "aria-label": `Travel mode ${index + 1}: unit` },
        unitChoices().map((u) => h("option", { value: u.id, selected: u.id === mode.unit }, u.id)));
      mode.unit ||= unit.value;
      unit.addEventListener("change", () => { mode.unit = unit.value; });
      const per = h("select", { class: "map-select", "aria-label": `Travel mode ${index + 1}: per` },
        h("option", { value: "day", selected: mode.per !== "hour" }, "a day"), h("option", { value: "hour", selected: mode.per === "hour" }, "an hour"));
      per.addEventListener("change", () => { mode.per = per.value; });
      const remove = iconButton("x", `Remove travel mode ${index + 1}`, { class: "icon-button" });
      remove.addEventListener("click", () => { modes.splice(index, 1); drawModes(); });
      return h("div", { class: "map-travel-row" }, name, distance, unit, per, remove);
    }));
    units.forEach((u) => { u.fixed = true; });
    drawUnits();
    drawModes();
    const addUnit = h("button", { type: "button", class: "button ghost small" }, "Add a unit");
    addUnit.addEventListener("click", () => { units.push({ id: "", name: "", km: 1 }); drawUnits(); unitRows.lastElementChild?.querySelector("input")?.focus(); });
    const addMode = h("button", { type: "button", class: "button ghost small" }, "Add a travel mode");
    addMode.addEventListener("click", () => { modes.push({ name: "", distance: 1, unit: "km", per: "day" }); drawModes(); modeRows.lastElementChild?.querySelector("input")?.focus(); });
    await formDialog({
      title: "Travel modes", submitLabel: "Save",
      fields: [
        { control: h("p", { class: "form-hint" }, "The ruler gives how long each mode takes over its line. They belong to this world: every map uses them.") },
        { control: h("fieldset", { class: "map-travel" }, h("legend", {}, "Travel modes: a distance a day or an hour"), modeRows, addMode) },
        { control: h("fieldset", { class: "map-travel" }, h("legend", {}, "Units of your own, besides km, mi, m and ft"), unitRows, addUnit) },
      ],
      onSubmit: async () => {
        const body = {
          units: units.map(({ id, name, km }) => ({ id, name: String(name || "").trim(), km })),
          modes: modes.map((mode, index) => ({ id: mode.id || `mode-${index + 1}-${Date.now().toString(36)}`, name: String(mode.name || "").trim(), distance: mode.distance, unit: mode.unit, per: mode.per || "day" })),
        };
        try {
          await this.library.saveTravel(body);
        } catch (error) {
          throw new Error(error.detail?.errors ? Object.values(error.detail.errors).join(" ") : error.message);
        }
      },
    });
    this.render();
    this.renderer.requestDraw();
  }

  // The chosen place's settings, or what several chosen places share.
  renderDetails() {
    const key = `${[...this.selected].join(",")}|${this.view.editing}|${this.editor.tool}`;
    const inside = this.details.contains(document.activeElement);
    if (inside && key === this.detailsKey) return;   // don't pull a field out from under the keyboard
    this.detailsKey = key;
    const editing = this.view.editing;
    if (!this.selected.size) {
      const tool = PLACING_TOOLS.find((t) => t.id === this.editor.tool);
      this.details.replaceChildren(tool && tool.id !== "ruler" ? h("p", { class: "form-hint" }, tool.hint) : "");
      return;
    }
    if (this.selected.size > 1) {
      const remove = h("button", { type: "button", class: "button ghost small danger", disabled: !editing }, `Remove ${plural(this.selected.size, "place")}`);
      remove.addEventListener("click", () => this.deleteSelected());
      this.details.replaceChildren(h("h3", {}, `${plural(this.selected.size, "place")} chosen`), h("p", { class: "form-hint" }, "Drag one of them to move them all."), remove);
      return;
    }
    const where = this.find([...this.selected][0]);
    if (!where) return this.details.replaceChildren();
    const { kind, item } = where;
    const locked = where.layer.locked || !editing;
    const set = (fields, label) => this.updateItem(item.id, fields, label);
    const rows = [];
    const field = (label, control) => {
      const id = uid("f-");
      control.id = id;
      control.disabled = locked;
      return h("div", { class: "form-field" }, h("label", { for: id }, label), control);
    };
    const text = (label, value, max, onChange) => {
      const input = h("input", { type: "text", value: value || "", maxlength: max, class: "map-text" });
      input.addEventListener("change", () => onChange(input.value.trim()));
      return field(label, input);
    };
    const colour = (value, fallback) => {
      const input = h("input", { type: "color", value: value || toHex(fallback), class: "map-colour" });
      input.addEventListener("change", () => set({ color: input.value }, "colour"));
      const reset = h("button", { type: "button", class: "button ghost small", disabled: locked || !value }, "Default");
      reset.addEventListener("click", () => set({ color: "" }, "colour"));
      return h("div", { class: "map-colour-row" }, field("Colour", input), reset);
    };
    const kindWord = { pins: "Pin", regions: "Region", paths: "Path", labels: "Label" }[kind];
    rows.push(h("h3", {}, `${kindWord} on ${where.layer.name}`));
    if (kind === "labels") {
      rows.push(text("Text", item.text, 200, (value) => value && set({ text: value }, "label text")));
      const size = h("select", { class: "map-select" }, ["small", "medium", "large"].map((s) => h("option", { value: s, selected: s === item.size }, s[0].toUpperCase() + s.slice(1))));
      size.addEventListener("change", () => set({ size: size.value }, "label size"));
      rows.push(field("Size", size), colour(item.color, this.colours().ink));
    } else {
      rows.push(text("Name", item.name, 120, (value) => set({ name: value }, "name")));
      if (kind === "pins") rows.push(this.iconField(item, field, set, locked));
      rows.push(colour(item.color, kind === "paths" ? this.colours().ink : this.colours().accent));
      if (kind === "paths") {
        const width = h("input", { type: "number", min: 1, max: 8, step: 1, value: String(item.width || 2), class: "map-number" });
        width.addEventListener("change", () => set({ width: Math.max(1, Math.min(8, Math.round(Number(width.value)) || 2)) }, "path width"));
        const style = h("select", { class: "map-select" }, ["solid", "dashed", "dotted"].map((s) => h("option", { value: s, selected: s === item.style }, s[0].toUpperCase() + s.slice(1))));
        style.addEventListener("change", () => set({ style: style.value }, "path style"));
        const length = describeLength(lineLength(item.points), this.view.doc.data.scale, this.library.travel);
        rows.push(field("Width, in pixels", width), field("Line", style),
          h("p", { class: "map-ruler-length" }, `Length: ${length.text}`),
          length.times.length ? h("ul", { class: "map-ruler-times" }, length.times.map((t) => h("li", {}, `${t.mode}: ${t.text}`))) : null);
      }
      rows.push(this.cardLink(item, set, locked));
      if (kind !== "paths") rows.push(this.mapLink(item, field, set));
    }
    const remove = h("button", { type: "button", class: "button ghost small danger", disabled: locked }, `Remove this ${KIND_NAMES[kind]}`);
    remove.addEventListener("click", () => this.deleteSelected());
    if (where.layer.locked) rows.push(h("p", { class: "form-hint" }, "Its layer is locked."));
    rows.push(remove);
    this.details.replaceChildren(...rows.filter(Boolean));
  }

  // The settings drawn again although focus is in them (a change that alters
  // their shape: a card linked or unlinked), then focus put on `selector`.
  redrawDetails(selector) {
    this.detailsKey = "";
    this.renderDetails();
    this.details.querySelector(selector)?.focus();
  }

  iconField(item, field, set, locked) {
    const select = h("select", { class: "map-select" },
      h("optgroup", { label: "Shapes" }, PIN_SHAPES.map((s) => h("option", { value: s, selected: (item.icon || "dot") === s }, SHAPE_NAMES[s]))),
      this.library.pinIcons.length ? h("optgroup", { label: "This world's" }, this.library.pinIcons.map((i) => h("option", { value: i.id, selected: item.icon === i.id }, i.name))) : null);
    select.addEventListener("change", () => {
      this.pinIcon = select.value;
      this.editor.remember();
      set({ icon: select.value === "dot" ? "" : select.value }, "pin icon");
    });
    const menu = iconButton("more", "Pin icons", { class: "icon-button", "aria-haspopup": "menu", disabled: locked });
    menu.addEventListener("click", () => {
      const own = this.library.pinIcons.find((i) => i.id === item.icon);
      openMenu(menu, [
        { label: "Upload an icon…", icon: "upload", onSelect: () => this.uploadIcon(item) },
        { label: own ? `Rename “${own.name}”…` : "Rename icon… (the shapes can't be changed)", icon: "pen", disabled: !own, onSelect: () => this.renameIcon(own) },
        { label: own ? `Delete “${own.name}”…` : "Delete icon…", icon: "trash", danger: true, disabled: !own, onSelect: () => this.deleteIcon(own) },
      ], { label: "Pin icons" });
    });
    return h("div", { class: "map-colour-row" }, field("Shape or icon", select), menu);
  }

  async uploadIcon(item) {
    const fileId = uid("f-");
    const file = h("input", { id: fileId, type: "file", accept: "image/png", required: true });
    let saved = null;
    await formDialog({
      title: "Upload a pin icon", submitLabel: "Upload",
      fields: [
        { control: h("div", { class: "form-field" }, h("label", { for: fileId }, "Picture: a PNG of up to 32 × 32 pixels"), file,
          h("p", { class: "form-hint" }, "It keeps its own colours; the pin's colour is for the shapes.")) },
        { name: "name", label: "Name", required: true, value: "" },
      ],
      onSubmit: async ({ name }) => {
        if (!file.files[0]) throw new Error("Choose a picture first.");
        try {
          saved = await this.library.addPinIcon(file.files[0], name);
        } catch (error) {
          throw new Error(error.detail?.errors ? Object.values(error.detail.errors).join(" ") : error.message);
        }
      },
    });
    if (saved && item) this.updateItem(item.id, { icon: saved.id }, "pin icon");
  }

  async renameIcon(own) {
    await formDialog({
      title: "Rename pin icon", submitLabel: "Rename",
      fields: [{ name: "name", label: "Name", required: true, value: own.name }],
      onSubmit: ({ name }) => this.library.renamePinIcon(own.id, name),
    });
    this.detailsKey = "";
    this.render();
  }

  async deleteIcon(own) {
    const sure = await confirmDialog({ title: "Delete pin icon?", message: `“${own.name}” is removed from this world's pin icons. An icon a pin uses can't be deleted.`, confirmLabel: "Delete icon" });
    if (!sure) return;
    try {
      await this.library.deletePinIcon(own.id);
    } catch (error) {
      this.ctx.notify(`Couldn't delete the icon. ${error.message}`);
    }
  }

  // The card a place stands for: its name with Open and Unlink, or a box to choose one.
  cardLink(item, set, locked) {
    const box = h("div", { class: "form-field map-link" }, h("span", { class: "form-label" }, "Card"));
    if (item.card_id) {
      const title = this.ctx.store.getDoc("card", item.card_id)?.title || "Missing card";
      const open = h("button", { type: "button", class: "ref", dataset: { doc: `card:${item.card_id}`, opens: "beside" } }, icon("card", "icon small"), title);
      open.addEventListener("click", (event) => this.ctx.open("card", item.card_id, { beside: !(event.ctrlKey || event.metaKey), focus: true }));
      const unlink = h("button", { type: "button", class: "button ghost small", disabled: locked }, "Unlink");
      unlink.addEventListener("click", () => {
        set({ card_id: "" }, "unlink card");
        this.redrawDetails(".map-link .cp-combo input");
        announce("Unlinked.");
      });
      box.append(h("div", { class: "map-link-row" }, open, unlink));
    } else if (!locked) {
      const combo = cardCombobox(this.ctx, {
        label: "Link to a card",
        onPick: (doc) => {
          set({ card_id: doc.id }, "link card");
          this.redrawDetails(".map-link .ref");
          announce(`Linked to ${doc.title}.`);
        },
      });
      box.append(combo.el);
    } else box.append(h("p", { class: "form-hint" }, "Not linked."));
    return box;
  }

  mapLink(item, field, set) {
    const maps = [...this.ctx.store.documents.values()].filter((d) => d.kind === "map" && d.id !== this.view.id)
      .sort((a, b) => a.title.localeCompare(b.title));
    const select = h("select", { class: "map-select" }, h("option", { value: "" }, "None"),
      maps.map((m) => h("option", { value: m.id, selected: m.id === item.map_id }, m.title)));
    select.addEventListener("change", () => {
      set({ map_id: select.value }, select.value ? "link map" : "unlink map");
      this.redrawDetails(".map-map-link select");
    });
    const open = h("button", { type: "button", class: "button ghost small", disabled: !item.map_id }, "Open map");
    open.addEventListener("click", () => this.ctx.open("map", item.map_id, { beside: true, focus: true }));
    return h("div", { class: "map-colour-row map-map-link" }, field("Map it opens", select), open);
  }
}

function zoomRange(layer) {
  const from = layer.min_zoom ? `${layer.min_zoom * 100}%` : "", to = layer.max_zoom ? `${layer.max_zoom * 100}%` : "";
  return from && to ? `${from}–${to}` : from ? `from ${from}` : `to ${to}`;
}

// A unit's id from its name: lower case, letters and digits, unique.
function slug(name, units, index) {
  const base = String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 16) || "unit";
  let id = base, n = 2;
  const taken = new Set([...BUILTIN_UNITS.map((u) => u.id), ...units.filter((_, i) => i !== index).map((u) => u.id)]);
  while (taken.has(id)) id = `${base}-${n++}`;
  return id;
}

// A CSS colour ("rgb(…)") as "#rrggbb", for a colour input.
function toHex(colour) {
  const parts = String(colour).match(/[\d.]+/g)?.map(Number) || [];
  if (String(colour).startsWith("#")) return colour.slice(0, 7);
  if (parts.length < 3) return "#808080";
  const scale = String(colour).startsWith("color(") ? 255 : 1;
  return `#${parts.slice(0, 3).map((p) => Math.max(0, Math.min(255, Math.round(p * scale))).toString(16).padStart(2, "0")).join("")}`;
}
