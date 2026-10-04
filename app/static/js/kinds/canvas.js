// Canvases: cards placed freely on an open board, like a corkboard. Each canvas
// is a saved document (app/doc_kinds.py CanvasData) holding its items, one per
// card, at (x, y) in canvas units (px at 100% zoom; an item's x, y is its tile's
// top-left corner). Positions belong to the canvas, never to the card.
//
// Items change through their own endpoints (add, move, remove), each returning
// the whole canvas, which goes through store.setDocument so other panes and
// windows follow. The view (pan and zoom) saves after a pause, like the timeline.
//
// Mouse: drag the background to pan (or the wheel), Ctrl+wheel zooms at the
// pointer. Drag a card to move it; Shift- or Ctrl-click adds to the selection and
// dragging any selected card moves them all; Shift-drag on empty space selects
// with a box. Double-click a card to open it, empty space to add cards there.
// Cards can also be dragged in from the sidebar.
import { api } from "../api.js";
import { createDoc, docMenuItems, docUrl, renameDoc } from "../docactions.js";
import { announce, fold, h, icon, iconButton, toneVar, typeIcon, uid } from "../dom.js";
import { openMenu } from "../menu.js";
import { DRAG_TYPE } from "../sidebar.js";
import { registerKind } from "./index.js";

const MIN_ZOOM = 0.1;
const MAX_ZOOM = 3;
const DRAG_SLOP = 4;          // px a press may move and still count as a click
const VIEW_SAVE_DELAY = 600;  // ms; panning and zooming save once they settle
const TILE_W = 200;           // spacing for cards placed together (grid columns)
const TILE_H = 64;            // ...and rows of cards without a picture
const IMAGE_TILE_H = 240;     // ...and rows holding a card with a picture
const DROP_OFFSET = { x: 60, y: 22 };  // a dropped card lands with the pointer near its icon

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// Positions for new cards in a rough square starting at (x, y). `heights` holds
// each card's row height, so a row with a picture card is tall enough for it.
function gridFrom(x, y, heights) {
  const columns = Math.ceil(Math.sqrt(heights.length));
  const positions = [];
  let top = y;
  for (let row = 0; row * columns < heights.length; row++) {
    const cells = heights.slice(row * columns, (row + 1) * columns);
    cells.forEach((_, column) => positions.push({ x: Math.round(x + column * TILE_W), y: Math.round(top) }));
    top += Math.max(...cells);
  }
  return positions;
}

// --- the "Add cards" picker ---

// Resolves with the chosen card ids (in list order), or [] if dismissed.
function pickCards(ctx, { exclude }) {
  return new Promise((resolve) => {
    const id = uid("cvp-");
    const { store } = ctx;
    const cards = [...store.documents.values()].filter((d) => d.kind === "card" && !exclude.has(d.id))
      .sort((a, b) => a.title.localeCompare(b.title));
    const chosen = new Set();

    const dialog = h("dialog", { class: "dialog cv-picker", "aria-labelledby": `${id}-title` });
    const close = iconButton("x", "Close", { class: "icon-button dialog-close" });
    close.addEventListener("click", () => dialog.close(""));
    const search = h("input", { type: "search", class: "cv-picker-search", placeholder: "Search cards", "aria-label": "Search cards",
      "aria-controls": `${id}-list`, autocomplete: "off" });
    const list = h("ul", { class: "cv-picker-list", id: `${id}-list`, "aria-label": "Cards" });
    const status = h("p", { class: "cv-picker-status", "aria-live": "polite" });
    const add = h("button", { type: "submit", class: "button primary", disabled: true }, "Add cards");
    const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
    cancel.addEventListener("click", () => dialog.close(""));

    const rows = cards.map((doc) => {
      const type = store.cardType(doc.type);
      const box = h("input", { type: "checkbox", value: doc.id });
      box.addEventListener("change", () => {
        if (box.checked) chosen.add(doc.id);
        else chosen.delete(doc.id);
        update();
      });
      const row = h("li", { dataset: { text: fold(`${doc.title} ${type?.name || ""}`) } },
        h("label", { class: "cv-picker-row", style: { "--tone": toneVar(type) } }, box,
          h("span", { class: "cv-picker-icon" }, typeIcon(type, "icon small")),
          h("span", { class: "cv-picker-title" }, doc.title),
          h("span", { class: "cv-picker-type" }, type?.name || "")));
      return row;
    });
    list.append(...rows);

    const update = () => {
      add.disabled = chosen.size === 0;
      add.textContent = chosen.size ? `Add ${plural(chosen.size, "card")}` : "Add cards";
      const shown = rows.filter((r) => !r.hidden).length;
      status.textContent = !cards.length ? "Every card is already on this canvas."
        : shown ? `${plural(shown, "card")}${chosen.size ? ` · ${chosen.size} chosen` : ""}` : "No cards match.";
    };
    search.addEventListener("input", () => {
      const needle = fold(search.value.trim());
      for (const row of rows) row.hidden = Boolean(needle) && !row.dataset.text.includes(needle);
      update();
    });
    // Enter in the search box ticks the only match, so a known card is two keys away.
    search.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      const visible = rows.filter((r) => !r.hidden);
      if (visible.length === 1 && !chosen.size) {
        event.preventDefault();
        const box = visible[0].querySelector("input");
        box.checked = true;
        box.dispatchEvent(new Event("change"));
      }
    });

    const form = h("form", { class: "dialog-body" }, search, list, status,
      h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, add));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (chosen.size) dialog.close("ok");
    });
    dialog.append(h("div", { class: "dialog-head" }, h("h2", { id: `${id}-title` }, "Add cards to the canvas"), close), form);
    dialog.addEventListener("close", () => {
      resolve(dialog.returnValue === "ok" ? cards.filter((d) => chosen.has(d.id)).map((d) => d.id) : []);
      setTimeout(() => dialog.remove(), 0);
    });
    document.body.append(dialog);
    update();
    dialog.showModal();
    search.focus();
  });
}

// --- the view ---

class CanvasView {
  constructor(container, id, ctx) {
    this.ctx = ctx;
    this.id = id;
    this.uid = uid("cv-");
    this.alive = true;
    this.doc = null;
    this.view = null;
    this.selected = new Set();   // item ids
    this.current = "";           // the item that takes Tab (roving tabindex)
    this.itemEls = new Map();
    this.pendingView = null;

    this.build(container);

    const view = this;
    this.flusher = { flush: () => view.flushView(), get pending() { return Boolean(view.pendingView); } };
    ctx.store.flushers.add(this.flusher);

    this.onDocument = (event) => {
      if (event.detail.doc.id !== this.id) return;
      this.doc = event.detail.doc;
      this.redraw();
    };
    // Renamed or retyped cards, or a new picture, redraw; a deleted card was taken
    // off the canvas on the server, so fetch it again.
    this.onCards = () => this.redraw();
    this.onDocuments = () => {
      this.redraw();
      clearTimeout(this.reloadTimer);
      this.reloadTimer = setTimeout(() => this.reload(), 400);
    };
    ctx.store.addEventListener("document", this.onDocument);
    ctx.store.addEventListener("card", this.onCards);
    ctx.store.addEventListener("world", this.onCards);
    ctx.store.addEventListener("documents", this.onDocuments);
    this.resizeObserver = new ResizeObserver(() => {
      if (this.doc && !this.view) this.firstView();
    });
    this.resizeObserver.observe(this.surface);
    this.load();
  }

  get url() {
    return docUrl(this.ctx, this.id);
  }

  // --- building ---

  build(container) {
    this.addButton = h("button", { type: "button", class: "button primary small" }, icon("plus", "icon small"), "Add cards…");
    this.addButton.addEventListener("click", () => this.addCards());

    const zoomOut = iconButton("minus", "Zoom out", { class: "icon-button" });
    const zoomIn = iconButton("plus", "Zoom in", { class: "icon-button" });
    const fit = iconButton("maximize", "Fit to view", { class: "icon-button" });
    zoomOut.addEventListener("click", () => this.zoomBy(1 / 1.25));
    zoomIn.addEventListener("click", () => this.zoomBy(1.25));
    fit.addEventListener("click", () => this.fit({ announce: true }));
    this.zoomButton = h("button", { type: "button", class: "rel-zoom-label cv-zoom-button", "aria-haspopup": "menu", "aria-expanded": "false" }, "100%");
    this.zoomButton.addEventListener("click", () => openMenu(this.zoomButton, [50, 100, 200].map((percent) => ({
      label: `${percent}%`, onSelect: () => this.zoomTo(percent / 100),
    })), { label: "Zoom" }));
    this.zoomTools = h("div", { class: "rel-zoom", role: "group", "aria-label": "Zoom" }, zoomOut, this.zoomButton, zoomIn, fit);

    this.summary = h("p", { class: "rel-summary" });
    this.layer = h("div", { class: "cv-items" });
    this.stage = h("div", { class: "rel-stage" }, this.layer);
    this.band = h("div", { class: "cv-band", hidden: true, "aria-hidden": "true" });
    this.empty = h("div", { class: "cv-empty", hidden: true },
      h("p", {}, "This canvas is empty."),
      h("p", {}, "Drag cards here from the sidebar, use ", h("strong", {}, "Add cards…"), ", or double-click anywhere."));
    const helpId = `${this.uid}-help`;
    this.surface = h("div", { class: "rel-canvas cv-surface", role: "group", "aria-label": "Canvas", "aria-describedby": helpId },
      this.stage, this.band, this.empty,
      h("p", { class: "visually-hidden", id: helpId },
        "Enter opens the focused card, Space selects it, Delete takes the selected cards off the canvas. Plus and minus zoom, 0 fits everything in view."));
    this.message = h("p", { class: "pane-message" }, "Loading…");

    this.root = h("div", { class: "cv-view" },
      h("div", { class: "rel-toolbar" }, this.addButton, h("span", { class: "rel-spacer" }), this.zoomTools),
      this.summary, this.message, this.surface);
    container.append(this.root);
    this.bind();
  }

  // --- data ---

  async load() {
    try {
      this.doc = await api.get(this.url);
    } catch (error) {
      this.message.textContent = `Couldn't open this canvas. ${error.message}`;
      return;
    }
    if (!this.alive) return;
    this.message.hidden = true;
    this.render();
    this.firstView();
    if (this.focusWhenReady) this.focus();
  }

  async reload() {
    try {
      const doc = await api.get(this.url);
      if (this.alive && doc.revision !== this.doc?.revision) this.apply(doc);
    } catch {
      // The canvas was deleted (its tab closes) or the server is away; nothing to do.
    }
  }

  apply(doc) {
    this.ctx.store.setDocument(doc, this);
  }

  get items() {
    return (this.doc?.data.items || []).filter((item) => this.ctx.store.getDoc("card", item.card_id));
  }

  item(id) {
    return this.doc?.data.items.find((i) => i.id === id) || null;
  }

  titleOf(item) {
    return this.ctx.store.getDoc("card", item.card_id)?.title || "Missing card";
  }

  // --- rendering ---

  // Render now, or once the drag in progress ends (don't yank cards from under the pointer).
  redraw() {
    if (this.dragging) this.renderAfterDrag = true;
    else this.render();
  }

  render() {
    if (!this.doc) return;
    const items = this.items;
    const ids = new Set(items.map((i) => i.id));
    this.selected = new Set([...this.selected].filter((id) => ids.has(id)));
    if (!ids.has(this.current)) this.current = items[0]?.id || "";
    const hadFocus = this.layer.contains(document.activeElement) ? document.activeElement.dataset.id : "";

    const { store } = this.ctx;
    this.itemEls = new Map();
    this.layer.replaceChildren(...items.map((item) => {
      const doc = store.getDoc("card", item.card_id);
      const type = store.cardType(doc.type);
      const selected = this.selected.has(item.id);
      const tile = h("button", {
        type: "button",
        class: `cv-tile${doc.thumb ? " has-image" : ""}${selected ? " is-selected" : ""}${doc.visible === false ? " is-hidden-card" : ""}`,
        tabindex: item.id === this.current ? "0" : "-1",
        dataset: { id: item.id },
        style: { "--tone": toneVar(type), left: `${item.x}px`, top: `${item.y}px` },
        "aria-label": `${doc.title}, ${type?.name || "card"}${selected ? ", selected" : ""}`,
        "aria-pressed": String(selected),
      },
        // The card's picture (its hero image), when it has one; the tile's label names it.
        doc.thumb ? h("img", { class: "cv-tile-image", src: doc.thumb, alt: "", draggable: "false", loading: "lazy", decoding: "async" }) : null,
        h("span", { class: "cv-tile-head" },
          h("span", { class: "cv-tile-icon" }, typeIcon(type, "icon small")),
          h("span", { class: "cv-tile-title" }, doc.title),
          doc.visible === false ? icon("eye-off", "icon small cv-tile-flag") : null),
        h("span", { class: "cv-tile-type" }, type?.name || "Card"));
      this.itemEls.set(item.id, tile);
      return tile;
    }));
    if (hadFocus) this.itemEls.get(hadFocus)?.focus({ preventScroll: true });

    this.empty.hidden = items.length > 0;
    this.renderSummary();
  }

  renderSummary() {
    const count = this.items.length;
    const parts = [plural(count, "card")];
    if (this.selected.size) {
      const remove = h("button", { type: "button", class: "link-button" }, "Remove from canvas");
      remove.addEventListener("click", () => this.remove([...this.selected]));
      const clear = h("button", { type: "button", class: "link-button" }, "Clear selection");
      clear.addEventListener("click", () => this.select([]));
      this.summary.replaceChildren(parts.join(""), ` · ${this.selected.size} selected · `, remove, " · ", clear);
    } else {
      this.summary.replaceChildren(parts.join(""));
    }
  }

  // Update the selection without redrawing everything.
  select(ids, { announceIt = false } = {}) {
    this.selected = new Set(ids);
    for (const [id, el] of this.itemEls) {
      const on = this.selected.has(id);
      el.classList.toggle("is-selected", on);
      el.setAttribute("aria-pressed", String(on));
      const label = el.getAttribute("aria-label").replace(/, selected$/, "");
      el.setAttribute("aria-label", on ? `${label}, selected` : label);
    }
    this.renderSummary();
    if (announceIt) announce(this.selected.size ? `${this.selected.size} selected.` : "Selection cleared.");
  }

  // --- pan and zoom ---

  applyView() {
    if (!this.view) return;
    const { x, y, k } = this.view;
    this.stage.style.transform = `translate(${x}px, ${y}px) scale(${k})`;
    this.surface.style.setProperty("--grid", `${24 * k}px`);
    this.surface.style.backgroundPosition = `${x}px ${y}px`;
    this.zoomButton.textContent = `${Math.round(k * 100)}%`;
    this.zoomButton.setAttribute("aria-label", `Zoom ${Math.round(k * 100)}%, choose a zoom`);
  }

  setView(view, { persist = true } = {}) {
    this.view = { x: view.x, y: view.y, k: Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, view.k)) };
    this.applyView();
    if (persist) this.saveView();
  }

  // The saved view, or fitted to the cards (once the surface has a size).
  firstView() {
    if (this.view || !this.surface.clientWidth) return;
    const saved = this.doc.data.view;
    if (saved) this.setView(saved, { persist: false });
    else this.fit({ persist: false });
  }

  zoomBy(factor, cx = this.surface.clientWidth / 2, cy = this.surface.clientHeight / 2) {
    this.zoomTo((this.view?.k || 1) * factor, cx, cy);
  }

  // Zoom keeping the board point under (cx, cy) (surface px) where it is.
  zoomTo(k, cx = this.surface.clientWidth / 2, cy = this.surface.clientHeight / 2) {
    const view = this.view || { x: 0, y: 0, k: 1 };
    const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, k));
    const ratio = next / view.k;
    this.setView({ x: cx - (cx - view.x) * ratio, y: cy - (cy - view.y) * ratio, k: next });
  }

  // Everything in view, never larger than 100%; an empty canvas centres its origin.
  fit({ persist = true, announce: say = false } = {}) {
    const width = this.surface.clientWidth;
    const height = this.surface.clientHeight;
    if (!width || !height) return;
    const boxes = this.items.map((item) => this.boxOf(item));
    if (!boxes.length) {
      this.setView({ x: width / 2 - TILE_W / 2, y: height / 3, k: 1 }, { persist });
      return;
    }
    const minX = Math.min(...boxes.map((b) => b.x));
    const minY = Math.min(...boxes.map((b) => b.y));
    const maxX = Math.max(...boxes.map((b) => b.x + b.w));
    const maxY = Math.max(...boxes.map((b) => b.y + b.h));
    const pad = 48;
    const k = Math.min(1, (width - pad * 2) / Math.max(maxX - minX, 1), (height - pad * 2) / Math.max(maxY - minY, 1));
    const zoom = Math.max(MIN_ZOOM, k);
    this.setView({ x: width / 2 - ((minX + maxX) / 2) * zoom, y: height / 2 - ((minY + maxY) / 2) * zoom, k: zoom }, { persist });
    if (say) announce(`Showing all ${plural(boxes.length, "card")} at ${Math.round(zoom * 100)}%.`);
  }

  // An item's tile on the board, in canvas units.
  boxOf(item) {
    const el = this.itemEls.get(item.id);
    return { x: item.x, y: item.y, w: el?.offsetWidth || TILE_W - 30, h: el?.offsetHeight || TILE_H - 20 };
  }

  // Surface px -> board units.
  toBoard(sx, sy) {
    const { x, y, k } = this.view || { x: 0, y: 0, k: 1 };
    return { x: (sx - x) / k, y: (sy - y) / k };
  }

  pointIn(event) {
    const rect = this.surface.getBoundingClientRect();
    return { sx: event.clientX - rect.left, sy: event.clientY - rect.top };
  }

  saveView() {
    this.pendingView = { x: Math.round(this.view.x * 100) / 100, y: Math.round(this.view.y * 100) / 100, k: this.view.k };
    clearTimeout(this.viewTimer);
    this.viewTimer = setTimeout(() => this.flushView(), VIEW_SAVE_DELAY);
  }

  async flushView() {
    clearTimeout(this.viewTimer);
    if (!this.pendingView) return;
    const view = this.pendingView;
    this.pendingView = null;
    try {
      this.apply(await api.patch(this.url, { data: { view } }));
    } catch {
      // Only the zoom is lost; the next pan or zoom tries again.
    }
  }

  // --- pointer, keyboard and drops ---

  bind() {
    const surface = this.surface;
    surface.addEventListener("wheel", (event) => {
      event.preventDefault();
      if (!this.view) return;
      const { sx, sy } = this.pointIn(event);
      if (event.ctrlKey || event.metaKey) this.zoomBy(Math.exp(-event.deltaY * 0.0025), sx, sy);
      else this.setView({ ...this.view, x: this.view.x - event.deltaX, y: this.view.y - event.deltaY });
    }, { passive: false });

    surface.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || !this.view) return;
      const tile = event.target.closest(".cv-tile");
      if (tile) this.pressTile(event, tile);
      else if (event.shiftKey) this.pressBand(event);
      else this.pressBackground(event);
    });

    this.layer.addEventListener("click", (event) => {
      const tile = event.target.closest(".cv-tile");
      if (!tile) return;
      if (this.suppressClick) {
        this.suppressClick = false;
        return;
      }
      const id = tile.dataset.id;
      if (event.shiftKey || event.ctrlKey || event.metaKey) {
        const next = new Set(this.selected);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        this.select([...next]);
      } else if (event.detail !== 0) {  // keyboard "clicks" (Enter, Space) are handled on keydown
        this.select([id]);
      }
    });
    this.layer.addEventListener("dblclick", (event) => {
      const tile = event.target.closest(".cv-tile");
      if (tile) this.openItem(tile.dataset.id);
    });
    surface.addEventListener("dblclick", (event) => {
      if (event.target.closest(".cv-tile")) return;
      const { sx, sy } = this.pointIn(event);
      this.addCards(this.toBoard(sx, sy));
    });

    this.layer.addEventListener("focusin", (event) => {
      const id = event.target.closest(".cv-tile")?.dataset.id;
      if (!id) return;
      this.setCurrent(id);
      if (event.target.matches(":focus-visible")) this.reveal(id);
    });

    surface.addEventListener("keydown", (event) => {
      if (event.altKey) return;
      const id = event.target.closest?.(".cv-tile")?.dataset.id;
      if (id && event.key === "Enter") {
        event.preventDefault();
        this.openItem(id, { focus: true });
      } else if (id && event.key === " ") {
        event.preventDefault();
        const next = new Set(this.selected);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        this.select([...next], { announceIt: true });
      } else if (event.key === "Delete" || event.key === "Backspace") {
        const ids = this.selected.size ? [...this.selected] : id ? [id] : [];
        if (!ids.length) return;
        event.preventDefault();
        this.remove(ids);
      } else if (event.key === "Escape" && this.selected.size) {
        event.preventDefault();
        event.stopPropagation();
        this.select([], { announceIt: true });
      } else if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        this.zoomBy(1.25);
      } else if (event.key === "-") {
        event.preventDefault();
        this.zoomBy(1 / 1.25);
      } else if (event.key === "0") {
        event.preventDefault();
        this.fit({ announce: true });
      }
    });

    // Cards dragged in from the sidebar.
    const fromSidebar = (event) => event.dataTransfer?.types.includes(DRAG_TYPE);
    surface.addEventListener("dragover", (event) => {
      if (!fromSidebar(event)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
      surface.classList.add("is-drop-target");
    });
    surface.addEventListener("dragleave", (event) => {
      if (!surface.contains(event.relatedTarget)) surface.classList.remove("is-drop-target");
    });
    surface.addEventListener("drop", (event) => {
      surface.classList.remove("is-drop-target");
      const dragged = event.dataTransfer.getData(DRAG_TYPE);
      if (!dragged) return;
      event.preventDefault();
      const split = dragged.indexOf(":");
      const [kind, cardId] = [dragged.slice(0, split), dragged.slice(split + 1)];
      if (kind !== "card") {
        this.ctx.notify("Only cards can go on a canvas.");
        return;
      }
      const { sx, sy } = this.pointIn(event);
      const at = this.toBoard(sx, sy);
      this.place([cardId], [{ x: Math.round(at.x - DROP_OFFSET.x / this.view.k), y: Math.round(at.y - DROP_OFFSET.y / this.view.k) }]);
    });
  }

  // Press on a card: select it (unless it's already in the selection), then a
  // drag moves every selected card together.
  pressTile(event, tile) {
    const id = tile.dataset.id;
    const additive = event.shiftKey || event.ctrlKey || event.metaKey;
    this.suppressClick = false;
    const startX = event.clientX;
    const startY = event.clientY;
    const k = this.view.k;
    let moving = null;
    const move = (moveEvent) => {
      const dx = moveEvent.clientX - startX;
      const dy = moveEvent.clientY - startY;
      if (!moving && Math.hypot(dx, dy) < DRAG_SLOP) return;
      if (!moving) {
        if (!this.selected.has(id)) this.select(additive ? [...this.selected, id] : [id]);
        // Keep the drawing order, so the moved cards keep their stacking.
        moving = this.items.filter((item) => this.selected.has(item.id)).map((item) => ({ item, el: this.itemEls.get(item.id) }));
        for (const { el } of moving) this.layer.append(el);  // on top while dragging
        this.dragging = true;
        this.surface.classList.add("is-dragging-node");
      }
      for (const { item, el } of moving) {
        el.style.left = `${item.x + dx / k}px`;
        el.style.top = `${item.y + dy / k}px`;
      }
    };
    const end = (upEvent) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      if (!moving) return;
      this.surface.classList.remove("is-dragging-node");
      this.dragging = false;
      this.suppressClick = true;  // the click that ends a drag isn't a click on the card
      const dx = (upEvent.clientX - startX) / k;
      const dy = (upEvent.clientY - startY) / k;
      this.commitMove(moving.map(({ item }) => ({ id: item.id, x: Math.round(item.x + dx), y: Math.round(item.y + dy) })));
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  }

  pressBackground(event) {
    const startX = event.clientX;
    const startY = event.clientY;
    const origin = { ...this.view };
    let panning = false;
    const move = (moveEvent) => {
      const dx = moveEvent.clientX - startX;
      const dy = moveEvent.clientY - startY;
      if (!panning && Math.hypot(dx, dy) < DRAG_SLOP) return;
      if (!panning) {
        panning = true;
        this.surface.classList.add("is-panning");
      }
      this.setView({ ...origin, x: origin.x + dx, y: origin.y + dy }, { persist: false });
    };
    const end = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      this.surface.classList.remove("is-panning");
      if (panning) this.saveView();
      else if (this.selected.size) this.select([]);  // a plain click on the board clears the selection
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  }

  // Shift-drag on the board: a box that adds the cards it touches to the selection.
  pressBand(event) {
    const start = this.pointIn(event);
    const before = new Set(this.selected);
    const move = (moveEvent) => {
      const now = this.pointIn(moveEvent);
      const left = Math.min(start.sx, now.sx);
      const top = Math.min(start.sy, now.sy);
      const width = Math.abs(now.sx - start.sx);
      const height = Math.abs(now.sy - start.sy);
      Object.assign(this.band.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` });
      this.band.hidden = false;
      const a = this.toBoard(left, top);
      const b = this.toBoard(left + width, top + height);
      const hits = this.items.filter((item) => {
        const box = this.boxOf(item);
        return box.x < b.x && box.x + box.w > a.x && box.y < b.y && box.y + box.h > a.y;
      }).map((item) => item.id);
      this.select([...before, ...hits]);
    };
    const end = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      this.band.hidden = true;
      if (this.selected.size !== before.size) announce(`${this.selected.size} selected.`);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  }

  setCurrent(id) {
    if (this.current === id) return;
    this.itemEls.get(this.current)?.setAttribute("tabindex", "-1");
    this.current = id;
    this.itemEls.get(id)?.setAttribute("tabindex", "0");
  }

  // Keep a keyboard-focused card on screen.
  reveal(id) {
    const item = this.item(id);
    if (!item || !this.view) return;
    const box = this.boxOf(item);
    const { x, y, k } = this.view;
    const left = box.x * k + x;
    const top = box.y * k + y;
    const width = this.surface.clientWidth;
    const height = this.surface.clientHeight;
    const margin = 40;
    if (left > margin && left + box.w * k < width - margin && top > margin && top + box.h * k < height - margin) return;
    this.setView({ x: x + (width / 2 - (left + (box.w * k) / 2)), y: y + (height / 2 - (top + (box.h * k) / 2)), k });
  }

  // --- actions ---

  async commitMove(moves) {
    try {
      this.apply((await api.post(`${this.url}/items/move`, { moves })).document);
      const item = moves.length === 1 ? this.item(moves[0].id) : null;
      announce(item ? `Moved ${this.titleOf(item)}.` : `Moved ${plural(moves.length, "card")}.`);
    } catch (error) {
      this.ctx.notify(`Couldn't move ${moves.length === 1 ? "the card" : "the cards"}. ${error.message}`);
      this.render();  // back where they were
    }
    if (this.renderAfterDrag) {
      this.renderAfterDrag = false;
      this.render();
    }
  }

  // Put cards on the canvas at `positions` (board units), then select them.
  async place(cardIds, positions) {
    const already = cardIds.filter((cardId) => this.doc.data.items.some((i) => i.card_id === cardId));
    const cards = cardIds.map((card_id, i) => ({ card_id, ...positions[i] })).filter((c) => !already.includes(c.card_id));
    if (!cards.length) {
      const existing = this.doc.data.items.find((i) => i.card_id === already[0]);
      if (existing) {
        this.select([existing.id]);
        this.reveal(existing.id);
        announce(`${this.titleOf(existing)} is already on this canvas.`);
      }
      return;
    }
    try {
      const result = await api.post(`${this.url}/items`, { cards });
      this.apply(result.document);
      this.select(result.item_ids);
      if (result.item_ids.length) this.setCurrent(result.item_ids.at(-1));
      const first = this.item(result.item_ids[0]);
      announce(result.item_ids.length === 1 && first ? `Added ${this.titleOf(first)}.` : `Added ${plural(result.item_ids.length, "card")}.`);
    } catch (error) {
      this.ctx.notify(`Couldn't add ${cards.length === 1 ? "the card" : "the cards"}. ${error.message}`);
    }
  }

  // The picker, then place the chosen cards in a grid at `at` (board units) or in
  // the middle of the view.
  async addCards(at = null) {
    if (!this.doc || !this.view) return;
    const ids = await pickCards(this.ctx, { exclude: new Set(this.doc.data.items.map((i) => i.card_id)) });
    if (!ids.length) return;
    const heights = ids.map((id) => (this.ctx.store.getDoc("card", id)?.thumb ? IMAGE_TILE_H : TILE_H));
    let origin = at;
    if (!origin) {
      const columns = Math.ceil(Math.sqrt(ids.length));
      const middle = this.toBoard(this.surface.clientWidth / 2, this.surface.clientHeight / 2);
      const grid = gridFrom(0, 0, heights);
      const height = Math.max(...grid.map((g, i) => g.y + heights[i]));
      origin = { x: middle.x - (columns * TILE_W) / 2 + 20, y: middle.y - height / 2 };
    }
    await this.place(ids, gridFrom(origin.x, origin.y, heights));
    this.itemEls.get(this.current)?.focus({ preventScroll: true });
  }

  async remove(ids) {
    const order = this.items.map((i) => i.id);
    const next = order.find((id, i) => !ids.includes(id) && i > order.indexOf(ids[0])) || order.find((id) => !ids.includes(id));
    const hadFocus = this.root.contains(document.activeElement);
    try {
      const result = await api.post(`${this.url}/items/remove`, { ids });
      this.apply(result.document);
      const { removed } = result;
      if (hadFocus) (next && this.itemEls.get(next) || this.addButton).focus();
      const what = removed.length === 1 ? `“${this.titleOf(removed[0])}”` : plural(removed.length, "card");
      this.ctx.notify(`Took ${what} off the canvas.`, {
        action: "Undo",
        run: async () => {
          const back = await api.post(`${this.url}/items`, { cards: removed.map(({ card_id, x, y }) => ({ card_id, x, y })) });
          this.apply(back.document);
          this.select(back.item_ids);
        },
      });
    } catch (error) {
      this.ctx.notify(`Couldn't take ${ids.length === 1 ? "the card" : "the cards"} off the canvas. ${error.message}`);
    }
  }

  openItem(id, { focus = false } = {}) {
    const item = this.item(id);
    if (item) this.ctx.open("card", item.card_id, { beside: true, focus });
  }

  // --- pane hooks ---

  focus() {
    if (!this.doc) {
      this.focusWhenReady = true;
      return;
    }
    (this.itemEls.get(this.current) || this.addButton).focus();
  }

  destroy() {
    this.alive = false;
    clearTimeout(this.reloadTimer);
    this.flushView().finally(() => this.ctx.store.flushers.delete(this.flusher));
    this.resizeObserver.disconnect();
    const { store } = this.ctx;
    store.removeEventListener("document", this.onDocument);
    store.removeEventListener("card", this.onCards);
    store.removeEventListener("world", this.onCards);
    store.removeEventListener("documents", this.onDocuments);
    this.root.remove();
  }
}

registerKind("canvas", {
  label: "Canvases",
  singular: "Canvas",
  icon: "canvas",
  fullBleed: true,
  mount: (container, id, ctx) => new CanvasView(container, id, ctx),
  create: (ctx) => createDoc(ctx, "canvas", {
    dialogTitle: "New canvas", suggested: `${ctx.store.world?.name || "World"} canvas`, placeholder: "Politics of the North",
  }),
  menuItems: (id, ctx) => docMenuItems("canvas", id, ctx, {
    noun: "canvas", deleteMessage: "Only the board goes; the cards on it stay.",
  }),
  rename: (ctx, id) => renameDoc(ctx, "canvas", id, "canvas"),
  docIcon: () => icon("canvas", "icon small"),
});
