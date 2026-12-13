// Frames, colours and sizes on a canvas (§25, P3).
//
// A frame is an item (app/doc_kinds.py: title, w, h, folded, tone) drawn as a
// tinted, named area. What lies in it (an item whose middle is inside it, or a
// frame wholly inside it) moves with it; folded, it shrinks to its title bar and
// what's in it isn't shown (it stays on the canvas, and unfolding brings it back).
// New frames go to the back of the drawing order, under what they hold. The
// Frames menu in the toolbar (and Ctrl+K) goes to one.
//
// Colour: cards' tiles, notes, frames and connectors take one of the six tone
// tokens (or none). Size: a card's tile is small, medium or large; notes and
// frames are resized by the grip in their corner or Alt+Shift+arrows.
import { announce, h, icon } from "../dom.js";
import { openMenu } from "../menu.js";
import { isConnector } from "./canvasconnectors.js";

export const isFrame = (item) => item?.type === "frame";
export const TITLE_BAR = 34;       // a folded frame's height
export const FRAME_PAD = 32;       // around what a new frame is drawn around
export const NOTE_W = 220;         // a note's width before it's resized
export const MIN_NOTE = { w: 120, h: 48 };
export const MIN_FRAME = { w: 120, h: 80 };
const RESIZE_STEP = 10;
export const TONES = [1, 2, 3, 4, 5, 6];
export const SIZES = { small: "Small", "": "Medium", large: "Large" };

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// The swatch shown beside a colour's name in a menu.
const swatch = (tone) => h("span", { class: `icon cv-swatch${tone ? "" : " is-none"}`, style: tone ? { "--item-tone": `var(--tone-${tone})` } : {} });

export const frameTitle = (item) => item.title?.trim() || "Untitled frame";

// An item's size on the board: drawn now, or as it was last drawn (hidden in a
// folded frame), or a guess.
export function sizeOf(view, item) {
  const el = view.itemEls.get(item.id);
  if (el && !isConnector(item)) {
    const size = { w: el.offsetWidth, h: el.offsetHeight };
    if (size.w) view.sizes.set(item.id, size);
    if (size.w) return size;
  }
  if (isFrame(item)) return { w: item.w, h: item.folded ? TITLE_BAR : item.h };
  return view.sizes.get(item.id) || (item.card_id ? { w: 170, h: 44 } : { w: item.w || NOTE_W, h: item.h || 60 });
}

// What a frame holds: items whose middle is inside it (unfolded), and frames wholly inside it.
export function contentsOf(view, frame, items = view.doc?.data.items || []) {
  const left = frame.x;
  const top = frame.y;
  const right = frame.x + frame.w;
  const bottom = frame.y + frame.h;
  return items.filter((item) => {
    if (item.id === frame.id || isConnector(item) || item.type === "stroke") return false;
    const size = sizeOf(view, item);
    if (isFrame(item)) {
      return item.x >= left && item.y >= top && item.x + item.w <= right && item.y + item.h <= bottom && item.w * item.h < frame.w * frame.h;
    }
    const cx = item.x + size.w / 2;
    const cy = item.y + size.h / 2;
    return cx >= left && cx <= right && cy >= top && cy <= bottom;
  });
}

// The ids hidden by folded frames.
export function hiddenByFolds(view, items) {
  const hidden = new Set();
  for (const frame of items.filter((i) => isFrame(i) && i.folded)) {
    for (const item of contentsOf(view, frame, items)) hidden.add(item.id);
  }
  return hidden;
}

// The ids that move with `ids`: those, and what the frames among them hold
// (unless locked).
export function withContents(view, ids) {
  const out = new Set(ids);
  const queue = ids.map((id) => view.item(id)).filter(isFrame);
  while (queue.length) {
    const frame = queue.pop();
    for (const item of contentsOf(view, frame)) {
      if (out.has(item.id) || item.locked) continue;
      out.add(item.id);
      if (isFrame(item)) queue.push(item);
    }
  }
  return [...out];
}

export function frameTile(view, item, { selected, current }) {
  const inside = contentsOf(view, item).length;
  const title = frameTitle(item);
  const tile = h("div", {
    role: "button",
    class: `cv-tile cv-frame${item.folded ? " is-folded" : ""}${selected ? " is-selected" : ""}${item.locked ? " is-locked" : ""}${item.tone ? " has-tone" : ""}`,
    tabindex: current ? "0" : "-1",
    dataset: { id: item.id, frame: "1" },
    style: { left: `${item.x}px`, top: `${item.y}px`, width: `${item.w}px`, height: `${item.folded ? TITLE_BAR : item.h}px`,
      ...(item.tone ? { "--item-tone": `var(--tone-${item.tone})` } : {}) },
    "aria-label": `Frame: ${title}, ${plural(inside, "item")} in it${item.folded ? ", folded" : ""}${item.locked ? ", locked" : ""}${selected ? ", selected" : ""}`,
    "aria-pressed": String(selected),
  },
    h("span", { class: "cv-frame-title" },
      icon(item.folded ? "chevron-right" : "chevron-down", "icon small cv-frame-fold"),
      h("span", { class: "cv-frame-name" }, title),
      item.folded && inside ? h("span", { class: "cv-frame-count" }, plural(inside, "item")) : null,
      item.locked ? icon("lock", "icon small cv-tile-flag cv-tile-lock") : null));
  return tile;
}

// --- making a frame ---

// Around the selection (or the focused item), or in the middle of the view.
export async function addFrame(view) {
  if (view.embed || !view.doc || !view.view) return;
  const around = view.targets().map((id) => view.item(id)).filter((i) => i && !isConnector(i));
  let box;
  if (around.length) {
    const boxes = around.map((i) => ({ x: i.x, y: i.y, ...sizeOf(view, i) }));
    const left = Math.min(...boxes.map((b) => b.x)) - FRAME_PAD;
    const top = Math.min(...boxes.map((b) => b.y)) - FRAME_PAD - TITLE_BAR;
    box = { x: left, y: top, w: Math.max(...boxes.map((b) => b.x + b.w)) + FRAME_PAD - left, h: Math.max(...boxes.map((b) => b.y + b.h)) + FRAME_PAD - top };
  } else {
    const middle = view.toBoard(view.surface.clientWidth / 2, view.surface.clientHeight / 2);
    box = { x: middle.x - 200, y: middle.y - 150, w: 400, h: 300 };
  }
  const item = { type: "frame", title: "", x: Math.round(box.x), y: Math.round(box.y), w: Math.round(box.w), h: Math.round(box.h), index: 0 };
  try {
    const result = await view.api.post(`${view.url}/items/insert`, { items: [item] });
    view.apply(result.document);
    const id = result.item_ids[0];
    view.record(`adding a frame${around.length ? ` around ${view.count(around)}` : ""}`, { op: "remove", ids: [id] }, { op: "insert", items: view.snapshot([id]) });
    view.select([id]);
    view.setCurrent(id);
    announce(`Added a frame${around.length ? ` around ${view.count(around)}` : ""}. Type its title; Enter keeps it.`);
    editTitle(view, id);
  } catch (error) {
    view.ctx.notify(`Couldn't add a frame. ${error.message}`);
  }
}

// --- the title, typed in place ---

export function editTitle(view, id) {
  const item = view.item(id);
  const tile = view.itemEls.get(id);
  if (!item || !tile) return;
  if (item.locked) {
    announce("This frame is locked. Unlock it to change it.");
    return;
  }
  const bar = tile.querySelector(".cv-frame-title");
  const input = h("input", { type: "text", class: "cv-frame-input", value: item.title || "", maxlength: 200, "aria-label": "Frame title", placeholder: "Untitled frame", autocomplete: "off" });
  bar.replaceChildren(input);
  view.labelEditing = true;
  input.focus();
  input.select();
  let done = false;
  const finish = async (keep) => {
    if (done) return;
    done = true;
    view.labelEditing = false;
    const title = input.value.trim();
    if (keep && title !== (item.title || "")) await view.editItem(id, { title }, title ? `naming the frame “${title}”` : "clearing the frame's title");
    else view.render();
    view.itemEls.get(id)?.focus({ preventScroll: true });
  };
  input.addEventListener("pointerdown", (event) => event.stopPropagation());
  input.addEventListener("keydown", (event) => {
    event.stopPropagation();
    if (event.key === "Enter") {
      event.preventDefault();
      finish(true);
    } else if (event.key === "Escape") {
      event.preventDefault();
      finish(false);
    }
  });
  input.addEventListener("blur", () => finish(true));
}

export function toggleFold(view, id) {
  const item = view.item(id);
  if (!item) return;
  const folded = !item.folded;
  const inside = contentsOf(view, item).length;
  view.editItem(id, { folded }, `${folded ? "folding" : "unfolding"} the frame “${frameTitle(item)}”`, {
    said: folded ? `Folded “${frameTitle(item)}”: ${plural(inside, "item")} hidden.` : `Unfolded “${frameTitle(item)}”: ${plural(inside, "item")} shown.`,
  });
}

// --- the Frames menu: go to one ---

export function framesMenu(view, anchor) {
  const frames = view.items.filter(isFrame).sort((a, b) => frameTitle(a).localeCompare(frameTitle(b)));
  openMenu(anchor, frames.length ? frames.map((f) => ({
    label: frameTitle(f), icon: "canvas", hint: f.folded ? "folded" : "", onSelect: () => goToFrame(view, f.id),
  })) : [{ label: "No frames yet", disabled: true }], { label: "Frames" });
}

// The frame in view (fitted, never past 100%), selected and focused.
export function goToFrame(view, id) {
  const item = view.item(id);
  const el = view.itemEls.get(id);
  if (!item || !el) return;
  const width = view.surface.clientWidth;
  const height = view.surface.clientHeight;
  const h2 = item.folded ? TITLE_BAR : item.h;
  const k = Math.max(0.1, Math.min(1, (width - 96) / item.w, (height - 96) / h2));
  view.setView({ x: width / 2 - (item.x + item.w / 2) * k, y: height / 2 - (item.y + h2 / 2) * k, k });
  view.setCurrent(id);
  view.select([id]);
  el.focus({ preventScroll: true });
  announce(`Frame “${frameTitle(item)}”, ${plural(contentsOf(view, item).length, "item")} in it.`);
}

// --- colour and size, for the menus ---

// Items for a menu: colour (any kind but strokes), and a card tile's size.
export function lookItems(view, ids) {
  const items = ids.map((id) => view.item(id)).filter(Boolean);
  if (!items.length) return [];
  const editable = items.filter((i) => !i.locked);
  const tone = new Set(items.map((i) => i.tone || 0)).size === 1 ? items[0].tone || 0 : -1;
  const out = [
    { heading: "Colour" },
    ...[0, ...TONES].map((t) => ({
      label: t ? `Colour ${t}` : "No colour", icon: swatch(t), checked: tone === t, disabled: !editable.length,
      onSelect: () => view.editMany(editable.map((i) => i.id), () => ({ tone: t }), t ? `colouring ${view.count(editable)} with colour ${t}` : `taking the colour off ${view.count(editable)}`),
    })),
  ];
  const cards = items.filter((i) => i.card_id);
  if (cards.length) {
    const size = new Set(cards.map((i) => i.size || "")).size === 1 ? cards[0].size || "" : null;
    const free = cards.filter((i) => !i.locked);
    out.push({ heading: "Tile size" }, ...Object.entries(SIZES).map(([key, label]) => ({
      label, checked: size === key, disabled: !free.length,
      onSelect: () => view.editMany(free.map((i) => i.id), () => ({ size: key }), `making ${view.count(free)} ${label.toLowerCase()}`),
    })));
  }
  return out;
}

// --- resizing a note or a frame ---

const resizable = (item) => item && !item.locked && (isFrame(item) && !item.folded || (!item.card_id && !item.type) || item.type === "note");

// The grip in the corner of the one selected note or frame.
export function drawResizeGrip(view) {
  view.resizeGrip?.remove();
  view.resizeGrip = null;
  if (view.selected.size !== 1 || view.embed) return;
  const [id] = view.selected;
  const item = view.item(id);
  const el = view.itemEls.get(id);
  if (!resizable(item) || !el) return;
  const grip = h("div", { class: "cv-resize", "aria-hidden": "true", dataset: { id } });
  el.append(grip);
  view.resizeGrip = grip;
}

const sizeNow = (view, item) => {
  const el = view.itemEls.get(item.id);
  return { w: el?.offsetWidth || item.w || NOTE_W, h: el?.offsetHeight || item.h || 60 };
};

const minFor = (item) => (isFrame(item) ? MIN_FRAME : MIN_NOTE);

function applySize(view, item, size) {
  const el = view.itemEls.get(item.id);
  if (!el) return;
  el.style.width = `${size.w}px`;
  el.style.height = `${size.h}px`;
  el.classList.add("is-sized");
  view.drawEdges();
}

export function pressResize(view, event, grip) {
  const item = view.item(grip.dataset.id);
  if (!item) return;
  const start = sizeNow(view, item);
  const k = view.view.k;
  const min = minFor(item);
  let size = null;
  const move = (moveEvent) => {
    size = {
      w: Math.max(min.w, Math.round(start.w + (moveEvent.clientX - event.clientX) / k)),
      h: Math.max(min.h, Math.round(start.h + (moveEvent.clientY - event.clientY) / k)),
    };
    view.dragging = true;
    applySize(view, item, size);
  };
  const end = async () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", end);
    window.removeEventListener("pointercancel", end);
    view.dragging = false;
    view.suppressClick = true;
    if (!size) return;
    await view.editItem(item.id, { w: size.w, h: size.h }, `resizing ${view.titleOf(item)}`, { said: `${size.w} by ${size.h}.` });
    if (view.renderAfterDrag) {
      view.renderAfterDrag = false;
      view.render();
    }
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", end);
  window.addEventListener("pointercancel", end);
}

// Alt+Shift+arrows: wider, narrower, taller, shorter by 10; a run saves as one step.
export function resizeByKeys(view, id, dx, dy) {
  const item = view.item(id);
  if (!item) return;
  if (!resizable(item)) {
    announce(item.locked ? `${view.titleOf(item)} is locked.` : item.card_id ? "A card's tile has three sizes: Small, Medium and Large, in its menu." : "Only notes and frames are resized this way.");
    return;
  }
  const min = minFor(item);
  const now = view.resizing?.id === id ? view.resizing.size : sizeNow(view, item);
  const size = { w: Math.max(min.w, now.w + dx * RESIZE_STEP), h: Math.max(min.h, now.h + dy * RESIZE_STEP) };
  view.resizing = { id, size };
  applySize(view, item, size);
  announce(`${size.w} by ${size.h}.`);
  clearTimeout(view.resizeTimer);
  view.resizeTimer = setTimeout(() => flushResize(view), 500);
}

export async function flushResize(view) {
  clearTimeout(view.resizeTimer);
  const pending = view.resizing;
  view.resizing = null;
  if (!pending) return;
  const item = view.item(pending.id);
  if (item) await view.editItem(pending.id, { w: pending.size.w, h: pending.size.h }, `resizing ${view.titleOf(item)}`, { said: "" });
}
