// Finding your way on a canvas, and laying it out (§25, P4).
//
// The View menu: Snap to grid and Snap to items (saved with the canvas), Show
// minimap (saved too), Zoom to selection (Shift+2), Fit everything (0) and Find
// on this canvas (Ctrl+F). The Edit menu's Layout section aligns, distributes and
// arranges the selected items (canvaslayout.js), each one step of Undo.
//
// The minimap is a picture (hidden from screen readers: the keyboard has Fit,
// Zoom to selection and Find): every item as a box, the view as a frame; a click
// or drag on it moves the view there.
import { announce, fold, h, icon, iconButton, svg } from "../dom.js";
import { openMenu } from "../menu.js";
import { isConnector } from "./canvasconnectors.js";
import { frameTitle, isFrame } from "./canvasframes.js";
import { ALIGN, align, arrange, bounds, changed, distribute } from "./canvaslayout.js";

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

const SETTINGS = {
  snap_grid: { label: "Snap to grid", on: "Snapping to the grid.", off: "Not snapping to the grid." },
  snap_items: { label: "Snap to items", on: "Snapping to other items' edges and middles.", off: "Not snapping to other items." },
  show_minimap: { label: "Show minimap", on: "Showing the minimap.", off: "Hiding the minimap." },
};

export function viewMenu(view, anchor) {
  const data = view.doc?.data || {};
  openMenu(anchor, [
    ...Object.entries(SETTINGS).map(([key, s]) => ({ label: s.label, checkbox: true, checked: Boolean(data[key]), onSelect: () => toggleSetting(view, key) })),
    { separator: true },
    { label: "Zoom to selection", icon: "search", hint: "Shift+2", disabled: !view.targets().length, onSelect: () => zoomToSelection(view) },
    { label: "Fit everything", icon: "maximize", hint: "0", onSelect: () => view.fit({ announce: true }) },
    { label: "Find on this canvas…", icon: "search", hint: "Ctrl+F", onSelect: () => openFind(view) },
  ], { label: "View" });
}

export async function toggleSetting(view, key) {
  if (view.embed || !view.doc) return;
  const on = !view.doc.data[key];
  view.doc = { ...view.doc, data: { ...view.doc.data, [key]: on } };
  view.render();
  announce(on ? SETTINGS[key].on : SETTINGS[key].off);
  try {
    view.apply(await view.api.patch(view.url, { data: { [key]: on } }));
  } catch (error) {
    view.ctx.notify(`Couldn't save that setting. ${error.message}`);
  }
}

// --- zoom to selection ---

export function zoomToSelection(view) {
  const ids = view.targets().filter((id) => view.itemEls.has(id));
  if (!ids.length) {
    announce("Select something to zoom to.");
    return;
  }
  const box = bounds(ids.map((id) => ({ ...view.boxOf(view.item(id)) })));
  const width = view.surface.clientWidth;
  const height = view.surface.clientHeight;
  const k = Math.max(0.1, Math.min(2, (width - 120) / Math.max(box.w, 1), (height - 120) / Math.max(box.h, 1)));
  view.setView({ x: width / 2 - (box.x + box.w / 2) * k, y: height / 2 - (box.y + box.h / 2) * k, k });
  announce(`Zoomed to ${ids.length === 1 ? view.titleOf(view.item(ids[0])) : view.count(ids.map((id) => view.item(id)))} at ${Math.round(k * 100)}%.`);
}

// --- layout: align, distribute, arrange ---

const movable = (view, ids) => ids.map((id) => view.item(id)).filter((i) => i && !isConnector(i) && view.itemEls.has(i.id));

export function layoutItems(view, ids) {
  const items = movable(view, ids);
  const free = items.filter((i) => !i.locked);
  if (items.length < 2) return [];
  const run = (label, moves) => () => applyLayout(view, free, items, label, moves);
  return [
    { heading: "Layout" },
    ...Object.entries(ALIGN).map(([how, a]) => ({ label: a.label, disabled: free.length < 1, onSelect: run(a.label.toLowerCase(), (boxes) => align(boxes, how)) })),
    { label: "Distribute horizontally", disabled: free.length < 3, onSelect: run("distributing horizontally", (boxes) => distribute(boxes, "x")) },
    { label: "Distribute vertically", disabled: free.length < 3, onSelect: run("distributing vertically", (boxes) => distribute(boxes, "y")) },
    { label: "Arrange in a row", disabled: free.length < 2, onSelect: run("arranging in a row", (boxes) => arrange(boxes, "row")) },
    { label: "Arrange in a column", disabled: free.length < 2, onSelect: run("arranging in a column", (boxes) => arrange(boxes, "column")) },
    { label: "Arrange in a grid", disabled: free.length < 2, onSelect: run("arranging in a grid", (boxes) => arrange(boxes, "grid")) },
  ];
}

// Locked items stay, and are said; aligning lines up with them too (they're among the boxes).
async function applyLayout(view, free, items, label, layout) {
  const boxes = items.map((i) => ({ id: i.id, ...view.boxOf(i), x: i.x, y: i.y }));
  const lockedIds = new Set(items.filter((i) => i.locked).map((i) => i.id));
  const moves = changed(layout(boxes), boxes).filter((m) => !lockedIds.has(m.id));
  const kept = lockedIds.size ? ` ${plural(lockedIds.size, "locked item")} stayed.` : "";
  if (!moves.length) {
    announce(`Nothing to change: they're already like that.${kept}`);
    return;
  }
  // Frames take what's in them along.
  const extra = [];
  for (const move of moves) {
    const item = view.item(move.id);
    if (!isFrame(item)) continue;
    const dx = move.x - item.x;
    const dy = move.y - item.y;
    for (const id of view.contentsOfFrame(item.id)) {
      if (moves.some((m) => m.id === id) || extra.some((m) => m.id === id)) continue;
      const inner = view.item(id);
      if (!inner.locked) extra.push({ id, x: inner.x + dx, y: inner.y + dy });
    }
  }
  await view.commitMove([...moves, ...extra], { label, said: `${label[0].toUpperCase()}${label.slice(1)}: ${view.count(moves.map((m) => view.item(m.id)))}.${kept}` });
}

// --- the minimap ---

export class Minimap {
  constructor(view) {
    this.view = view;
    this.svg = svg("svg", { class: "cv-minimap-map", "aria-hidden": "true", preserveAspectRatio: "xMidYMid meet" });
    this.el = h("div", { class: "cv-minimap", hidden: true, "aria-hidden": "true" }, this.svg);
    this.el.addEventListener("pointerdown", (event) => this.press(event));
    this.el.addEventListener("wheel", (event) => event.stopPropagation(), { passive: true });
  }

  get shown() {
    return Boolean(this.view.doc?.data.show_minimap) && !this.view.embed;
  }

  update() {
    this.el.hidden = !this.shown;
    if (!this.shown || !this.view.view) return;
    const view = this.view;
    const boxes = [...view.itemEls].filter(([id]) => !isConnector(view.item(id))).map(([id, el]) => ({
      id, x: parseFloat(el.style.left), y: parseFloat(el.style.top), w: el.offsetWidth, h: el.offsetHeight, frame: Boolean(el.dataset.frame),
    }));
    const { x, y, k } = view.view;
    const seen = { x: -x / k, y: -y / k, w: view.surface.clientWidth / k, h: view.surface.clientHeight / k };
    const all = bounds([...boxes, seen]);
    const pad = Math.max(all.w, all.h) * 0.04;
    this.box = { x: all.x - pad, y: all.y - pad, w: all.w + pad * 2, h: all.h + pad * 2 };
    this.svg.setAttribute("viewBox", `${this.box.x} ${this.box.y} ${this.box.w} ${this.box.h}`);
    const stroke = this.box.w / 120;
    this.svg.replaceChildren(
      ...boxes.map((b) => svg("rect", { x: b.x, y: b.y, width: b.w, height: b.h, rx: stroke * 2, class: b.frame ? "cv-minimap-frame" : "cv-minimap-item" })),
      svg("rect", { x: seen.x, y: seen.y, width: seen.w, height: seen.h, class: "cv-minimap-view", "stroke-width": stroke * 1.5 }),
    );
  }

  // A point on the minimap -> that board point in the middle of the view.
  press(event) {
    event.preventDefault();
    event.stopPropagation();
    const go = (e) => {
      const rect = this.svg.getBoundingClientRect();
      const scale = Math.max(this.box.w / rect.width, this.box.h / rect.height);
      const offX = (rect.width * scale - this.box.w) / 2;
      const offY = (rect.height * scale - this.box.h) / 2;
      const bx = this.box.x - offX + (e.clientX - rect.left) * scale;
      const by = this.box.y - offY + (e.clientY - rect.top) * scale;
      const { k } = this.view.view;
      this.view.setView({ x: this.view.surface.clientWidth / 2 - bx * k, y: this.view.surface.clientHeight / 2 - by * k, k });
    };
    go(event);
    const stop = () => {
      window.removeEventListener("pointermove", go);
      window.removeEventListener("pointerup", stop);
    };
    window.addEventListener("pointermove", go);
    window.addEventListener("pointerup", stop);
  }
}

// --- find on this canvas ---

// What an item is found by: a card's title, a note's text, a frame's title, a connector's label.
function textOf(view, item) {
  if (item.card_id) return view.ctx.store.getDoc("card", item.card_id)?.title || "";
  if (isFrame(item)) return item.title || "";
  if (isConnector(item)) return item.label || "";
  if (item.type === "checklist") return [item.title, ...(item.lines || []).map((l) => l.text)].join("\n");
  return item.text || "";
}

export function openFind(view) {
  if (!view.doc) return;
  if (view.finder) {
    view.finder.input.focus();
    view.finder.input.select();
    return;
  }
  view.finder = new FindBar(view);
}

class FindBar {
  constructor(view) {
    this.view = view;
    this.matches = [];
    this.at = -1;
    this.input = h("input", { type: "search", class: "cv-find-input", placeholder: "Find on this canvas", "aria-label": "Find on this canvas", autocomplete: "off" });
    this.status = h("span", { class: "cv-find-status", "aria-live": "polite" });
    const prev = iconButton("arrow-up", "Previous match (Shift+Enter)", { class: "icon-button" });
    const next = iconButton("arrow-down", "Next match (Enter)", { class: "icon-button" });
    const close = iconButton("x", "Close find (Escape)", { class: "icon-button" });
    prev.addEventListener("click", () => this.go(-1));
    next.addEventListener("click", () => this.go(1));
    close.addEventListener("click", () => this.close());
    this.el = h("div", { class: "cv-find", role: "search", "aria-label": "Find on this canvas" }, icon("search", "icon small"), this.input, this.status, prev, next, close);
    view.findSlot.replaceChildren(this.el);
    this.input.addEventListener("input", () => this.search());
    this.input.addEventListener("keydown", (event) => {
      event.stopPropagation();
      if (event.key === "Enter") {
        event.preventDefault();
        this.go(event.shiftKey ? -1 : 1);
      } else if (event.key === "Escape") {
        event.preventDefault();
        this.close({ focusMatch: true });
      }
    });
    this.input.focus();
  }

  search() {
    const needle = fold(this.input.value.trim());
    this.clearMarks();
    const view = this.view;
    if (!needle) {
      this.matches = [];
      this.at = -1;
      this.status.textContent = "";
      return;
    }
    const all = view.items.filter((i) => fold(textOf(view, i)).includes(needle)).sort((a, b) => a.y - b.y || a.x - b.x);
    this.matches = all.filter((i) => view.itemEls.has(i.id));
    const hiddenCount = all.length - this.matches.length;
    this.hiddenNote = hiddenCount ? ` ${plural(hiddenCount, "more")} in folded frames.` : "";
    for (const item of this.matches) view.itemEls.get(item.id)?.classList.add("is-found");
    this.at = -1;
    if (!this.matches.length) {
      this.status.textContent = `No matches.${this.hiddenNote}`;
      return;
    }
    this.go(1, { quiet: true });
  }

  go(step, { quiet = false } = {}) {
    if (!this.matches.length) return;
    const view = this.view;
    view.itemEls.get(this.matches[this.at]?.id)?.classList.remove("is-found-current");
    this.at = (this.at + step + this.matches.length) % this.matches.length;
    const item = this.matches[this.at];
    const el = view.itemEls.get(item.id);
    el?.classList.add("is-found-current");
    view.setCurrent(item.id);
    view.reveal(item.id);
    const what = isFrame(item) ? `frame “${frameTitle(item)}”` : view.titleOf(item);
    this.status.textContent = `${this.at + 1} of ${this.matches.length}`;
    announce(`${this.at + 1} of ${this.matches.length}: ${what}.${quiet ? this.hiddenNote : ""}`);
  }

  clearMarks() {
    for (const el of this.view.itemEls.values()) el.classList.remove("is-found", "is-found-current");
  }

  // After a redraw: mark the matches again, keeping the current one (the view stays put).
  refresh() {
    const needle = fold(this.input.value.trim());
    if (!needle) return;
    const view = this.view;
    const keep = this.matches[this.at]?.id;
    this.matches = view.items.filter((i) => view.itemEls.has(i.id) && fold(textOf(view, i)).includes(needle)).sort((a, b) => a.y - b.y || a.x - b.x);
    for (const item of this.matches) view.itemEls.get(item.id).classList.add("is-found");
    this.at = Math.max(0, this.matches.findIndex((m) => m.id === keep));
    if (this.matches.length) {
      view.itemEls.get(this.matches[this.at].id).classList.add("is-found-current");
      this.status.textContent = `${this.at + 1} of ${this.matches.length}`;
    } else {
      this.at = -1;
      this.status.textContent = "No matches.";
    }
  }

  close({ focusMatch = false } = {}) {
    const current = this.matches[this.at]?.id;
    this.clearMarks();
    this.el.remove();
    this.view.finder = null;
    if (focusMatch && current && this.view.itemEls.has(current)) {
      this.view.select([current]);
      this.view.itemEls.get(current).focus();
    } else {
      this.view.focusBoard();
    }
  }
}
