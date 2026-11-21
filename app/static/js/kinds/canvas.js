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
//
// Keyboard: the cards are one Tab stop; arrows move to the nearest card in that
// direction, Shift+arrows move the card (or the selection) by 10, Ctrl+Shift+
// arrows by 1. Enter opens, Space selects, Delete takes off the canvas.
//
// Relation lines (a toggle, saved with the canvas) join cards on it that are
// related (GET /relations), drawn as in the relations view. Lines are pictures
// only; each card's relations on this canvas are also in its description.
//
// Notes (P2, canvasnotes.js): items with no card and their own text, moved, stacked
// and selected like cards. Add note or N starts one; Enter or a double-click edits
// one. An item naming a card that isn't in the world is still not drawn.
import { api, readsWith, urls } from "../api.js";
import { createDoc, docMenuItems, docUrl, renameDoc } from "../docactions.js";
import { announce, fold, h, icon, iconButton, toneStyle, typeIcon, uid } from "../dom.js";
import { openMenu } from "../menu.js";
import { DRAG_TYPE } from "../sidebar.js";
import { registerKind } from "./index.js";
import { boxExit, svg } from "./relations.js";
import { isNote, NoteEditor, noteTitle } from "./canvasnotes.js";
import { watch as markText } from "../detect.js";
import { offerUndo } from "../undo.js";

const MIN_ZOOM = 0.1;
const MAX_ZOOM = 3;
const DRAG_SLOP = 4;          // px a press may move and still count as a click
const VIEW_SAVE_DELAY = 600;  // ms; panning and zooming save once they settle
const TILE_W = 200;           // spacing for cards placed together (grid columns)
const TILE_H = 64;            // ...and rows of cards without a picture
const IMAGE_TILE_H = 240;     // ...and rows holding a card with a picture
const DROP_OFFSET = { x: 60, y: 22 };  // a dropped card lands with the pointer near its icon
const NUDGE = 10;             // canvas units a Shift+arrow moves a card (Ctrl+Shift: 1)
const NUDGE_SAVE_DELAY = 500; // ms; a run of nudges saves as one move
const FAN = 32;               // px between relation lines that join the same two cards
const NOTE_OFFSET = { x: 110, y: 40 };  // a new note lands with its middle near the middle of the view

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
        h("label", { class: "cv-picker-row", style: toneStyle(type) }, box,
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

export class CanvasView {
  // `embed` (spec 13): { view: { x, y, k } | null, onView(view) }: a canvas shown in
  // a card's block, read-only (a press pans, a card opens); where it was left is
  // the block's, not the canvas's.
  constructor(container, id, ctx, { embed = null } = {}) {
    this.ctx = ctx;
    this.embed = embed;
    this.api = embed?.signal ? readsWith(embed.signal) : api;  // an embed's reads stop when it's taken down
    this.id = id;
    this.uid = uid("cv-");
    this.alive = true;
    this.doc = null;
    this.view = null;
    this.selected = new Set();   // item ids
    this.current = "";           // the item that takes Tab (roving tabindex)
    this.itemEls = new Map();
    this.pendingView = null;
    this.relations = null;       // GET /relations, loaded while lines are shown
    this.hover = "";             // card id under the pointer, for lighting its lines
    this.nudged = new Map();     // item id -> { x, y } moved by keyboard, not yet saved
    this.editor = null;          // the note being written (canvasnotes.js)
    this.noteMarks = [];         // stops the card-name marks on the notes drawn now

    this.build(container);

    const view = this;
    this.flusher = {
      flush: async () => {
        await view.flushNudge();
        await view.flushView();
        await view.editor?.save();
      },
      get pending() { return Boolean(view.pendingView) || view.nudged.size > 0 || Boolean(view.editor?.pending); },
    };
    ctx.store.flushers.add(this.flusher);

    this.onDocument = (event) => {
      if (event.detail.doc.id !== this.id) return;
      this.doc = event.detail.doc;
      this.redraw();
    };
    // Renamed or retyped cards, or a new picture, redraw; a deleted card was taken
    // off the canvas on the server, so fetch it again.
    this.onCards = () => {
      this.redraw();
      this.scheduleRelations();
    };
    this.onDocuments = () => {
      this.redraw();
      this.scheduleRelations();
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
    this.noteButton = h("button", { type: "button", class: "button ghost small", "aria-keyshortcuts": "N" }, icon("pen", "icon small"), "Add note");
    this.noteButton.addEventListener("click", () => this.addNote());
    this.linesButton = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "true" },
      icon("tree", "icon small"), "Relation lines");
    this.linesButton.addEventListener("click", () => this.toggleRelations());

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
    this.edgeLayer = svg("svg", { class: "rel-edges", "aria-hidden": "true" });
    this.labelLayer = h("div", { class: "rel-labels", "aria-hidden": "true" });
    this.stage = h("div", { class: "rel-stage" }, this.edgeLayer, this.labelLayer, this.layer);
    this.descriptions = h("div", { class: "visually-hidden" });  // each card's relations, for screen readers
    this.band = h("div", { class: "cv-band", hidden: true, "aria-hidden": "true" });
    this.empty = h("div", { class: "cv-empty", hidden: true },
      h("p", {}, "This canvas is empty."),
      h("p", {}, "Drag cards here from the sidebar, use ", h("strong", {}, "Add cards…"), " or ", h("strong", {}, "Add note"), ", or double-click anywhere."));
    const helpId = `${this.uid}-help`;
    this.surface = h("div", { class: "rel-canvas cv-surface", role: "group", "aria-label": "Canvas", "aria-describedby": helpId },
      this.stage, this.band, this.empty, this.descriptions,
      h("p", { class: "visually-hidden", id: helpId },
        "Arrow keys move between cards and notes. Shift and an arrow moves one, Control and Shift moves it a little. "
        + "Enter opens a card or edits a note, Space selects it, Delete takes the selected ones off the canvas. N adds a note. Plus and minus zoom, 0 fits everything in view."));
    this.message = h("p", { class: "pane-message" }, "Loading…");

    this.root = h("div", { class: `cv-view${this.embed ? " is-embed" : ""}` },
      h("div", { class: "rel-toolbar" }, this.addButton, this.noteButton, this.linesButton, h("span", { class: "rel-spacer" }), this.zoomTools),
      this.summary, this.message, this.surface);
    container.append(this.root);
    this.bind();
  }

  // --- data ---

  async load() {
    try {
      this.doc = await this.api.get(this.url);
    } catch (error) {
      this.message.textContent = `Couldn't open this canvas. ${error.message}`;
      return;
    }
    if (!this.alive) return;
    this.message.hidden = true;
    this.render();
    this.firstView();
    if (this.focusWhenReady) this.focus(this.focusWhenReady === true ? undefined : this.focusWhenReady);
  }

  async reload() {
    try {
      const doc = await this.api.get(this.url);
      if (this.alive && doc.revision !== this.doc?.revision) this.apply(doc);
    } catch {
      // The canvas was deleted (its tab closes) or the server is away; nothing to do.
    }
  }

  apply(doc) {
    this.ctx.store.setDocument(doc, this);
  }

  get items() {
    return (this.doc?.data.items || []).filter((item) => isNote(item) || this.ctx.store.getDoc("card", item.card_id));
  }

  item(id) {
    return this.doc?.data.items.find((i) => i.id === id) || null;
  }

  titleOf(item) {
    if (isNote(item)) return `the note ${noteTitle(item.text) ? `“${noteTitle(item.text)}”` : "with no text"}`;
    return this.ctx.store.getDoc("card", item.card_id)?.title || "Missing card";
  }

  // "2 cards", or "2 items" once notes are among them.
  count(items) {
    return plural(items.length, items.some(isNote) ? "item" : "card");
  }

  // --- rendering ---

  // Render now, or once the drag in progress ends (don't yank cards from under the pointer).
  redraw() {
    if (this.dragging || this.nudged.size || this.editor) this.renderAfterDrag = true;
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
    for (const stop of this.noteMarks) stop();
    this.noteMarks = [];
    this.layer.replaceChildren(...items.map((item) => {
      if (isNote(item)) return this.noteTile(item);
      const doc = store.getDoc("card", item.card_id);
      const type = store.cardType(doc.type);
      const selected = this.selected.has(item.id);
      const tile = h("button", {
        type: "button",
        class: `cv-tile${doc.thumb ? " has-image" : ""}${selected ? " is-selected" : ""}${doc.visible === false ? " is-hidden-card" : ""}`,
        tabindex: item.id === this.current ? "0" : "-1",
        dataset: { id: item.id, card: item.card_id },
        style: { ...toneStyle(type), left: `${item.x}px`, top: `${item.y}px` },
        "aria-describedby": `${this.uid}-rel-${item.id}`,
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
    // Once they're in the page: the engine forgets what isn't connected.
    this.noteMarks = [...this.layer.querySelectorAll(".cv-note:not(.is-blank) .cv-note-text")].map((text) => markText(text, {}));

    this.empty.hidden = items.length > 0;
    this.renderSummary();
    const on = this.doc.data.show_relations;
    this.linesButton.setAttribute("aria-pressed", String(on));
    this.linesButton.classList.toggle("is-on", on);
    if (on && !this.relations) this.loadRelations();
    this.drawEdges();
  }

  // A note on the board. Not a <button>: its text is marked, and a name in it opens
  // its card, as in other writing. Keys are handled on the surface, as for cards.
  noteTile(item) {
    const selected = this.selected.has(item.id);
    const title = noteTitle(item.text);
    const text = h("span", { class: "cv-note-text" }, item.text.trim() ? item.text : "Empty note");
    const tile = h("div", {
      role: "button",
      class: `cv-tile cv-note${item.text.trim() ? "" : " is-blank"}${selected ? " is-selected" : ""}`,
      tabindex: item.id === this.current ? "0" : "-1",
      dataset: { id: item.id },
      style: { left: `${item.x}px`, top: `${item.y}px` },
      "aria-describedby": `${this.uid}-rel-${item.id}`,
      "aria-label": `${title ? `Note: ${title}` : "Empty note"}${selected ? ", selected" : ""}`,
      "aria-pressed": String(selected),
    }, text);
    this.itemEls.set(item.id, tile);
    return tile;
  }

  renderSummary() {
    const notes = this.items.filter(isNote).length;
    const count = this.items.length - notes;
    const parts = [plural(count, "card")];
    if (notes) parts.push(`, ${plural(notes, "note")}`);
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
    this.applyLit();
    if (announceIt) announce(this.selected.size ? `${this.selected.size} selected.` : "Selection cleared.");
  }

  // --- relation lines ---

  async loadRelations() {
    clearTimeout(this.relationsTimer);
    try {
      this.relations = await this.api.get(`${urls.world(this.ctx.store.worldId)}/relations`);
    } catch {
      return;  // lines are extra; the cards still show
    }
    if (this.alive) this.drawEdges();
  }

  scheduleRelations() {
    if (!this.doc?.data.show_relations) {
      this.relations = null;  // fetched afresh when the lines come back
      return;
    }
    clearTimeout(this.relationsTimer);
    this.relationsTimer = setTimeout(() => this.loadRelations(), 400);
  }

  async toggleRelations() {
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    const on = !this.doc.data.show_relations;
    this.doc = { ...this.doc, data: { ...this.doc.data, show_relations: on } };
    this.render();
    announce(on ? "Showing relation lines." : "Hiding relation lines.");
    try {
      this.apply(await api.patch(this.url, { data: { show_relations: on } }));
    } catch (error) {
      this.ctx.notify(`Couldn't save the relation lines setting. ${error.message}`);
    }
  }

  typeOf(edge) {
    const type = (this.relations?.relation_types || []).find((t) => t.id === edge.type);
    return type || { id: edge.type, label: edge.type.replace(/-/g, " "), symmetric: false };
  }

  // Lines between related cards on the canvas, read from where the tiles are now
  // (so they follow a drag). One-way relations get an arrowhead, card-link
  // properties are dashed; labels show for lit cards only.
  drawEdges() {
    this.edgeEls = [];
    const byCard = new Map([...this.itemEls.values()].map((el) => [el.dataset.card, el]));
    const show = this.doc?.data.show_relations && this.relations;
    const edges = show ? this.relations.edges.filter((e) => byCard.has(e.source) && byCard.has(e.target)) : [];
    const geometry = (el) => {
      const x = parseFloat(el.style.left);
      const y = parseFloat(el.style.top);
      return { centre: { x: x + el.offsetWidth / 2, y: y + el.offsetHeight / 2 }, half: { w: el.offsetWidth / 2 + 4, h: el.offsetHeight / 2 + 4 } };
    };
    const pairKey = (e) => [e.source, e.target].sort().join("|");
    const pairs = new Map();
    for (const edge of edges) pairs.set(pairKey(edge), [...(pairs.get(pairKey(edge)) || []), edge]);
    const paths = [];
    const labels = [];
    for (const edge of edges) {
      const a = geometry(byCard.get(edge.source));
      const b = geometry(byCard.get(edge.target));
      const dx = b.centre.x - a.centre.x;
      const dy = b.centre.y - a.centre.y;
      if (!dx && !dy) continue;
      const start = boxExit(a.centre, a.half, dx, dy);
      const end = boxExit(b.centre, b.half, -dx, -dy);
      let c1 = { x: start.x + (end.x - start.x) / 3, y: start.y + (end.y - start.y) / 3 };
      let c2 = { x: start.x + ((end.x - start.x) * 2) / 3, y: start.y + ((end.y - start.y) * 2) / 3 };
      const siblings = pairs.get(pairKey(edge));
      if (siblings.length > 1) {
        // Several relations between the same two cards fan out instead of overlapping.
        const offset = (siblings.indexOf(edge) - (siblings.length - 1) / 2) * FAN * (4 / 3);
        const flip = [edge.source, edge.target].sort()[0] === edge.source ? 1 : -1;
        const length = Math.hypot(end.x - start.x, end.y - start.y) || 1;
        const nx = (-(end.y - start.y) / length) * offset * flip;
        const ny = ((end.x - start.x) / length) * offset * flip;
        c1 = { x: c1.x + nx, y: c1.y + ny };
        c2 = { x: c2.x + nx, y: c2.y + ny };
      }
      const type = this.typeOf(edge);
      const group = svg("g", { class: `rel-edge${edge.origin === "field" ? " is-field" : ""}` });
      group.append(svg("path", { d: `M${start.x},${start.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${end.x},${end.y}`, class: "rel-line" }));
      if (!type.symmetric) {
        const angle = Math.atan2(end.y - c2.y, end.x - c2.x);
        const p1 = { x: end.x - 8 * Math.cos(angle - 0.45), y: end.y - 8 * Math.sin(angle - 0.45) };
        const p2 = { x: end.x - 8 * Math.cos(angle + 0.45), y: end.y - 8 * Math.sin(angle + 0.45) };
        group.append(svg("path", { d: `M${end.x},${end.y} L${p1.x},${p1.y} L${p2.x},${p2.y} Z`, class: "rel-arrow" }));
      }
      // The label sits on the curve's middle.
      const mid = { x: (start.x + 3 * c1.x + 3 * c2.x + end.x) / 8, y: (start.y + 3 * c1.y + 3 * c2.y + end.y) / 8 };
      const label = h("span", { class: `rel-edge-label${edge.origin === "field" ? " is-field" : ""}`, style: { left: `${mid.x}px`, top: `${mid.y}px` } }, type.label);
      paths.push(group);
      labels.push(label);
      this.edgeEls.push({ edge, group, label });
    }
    this.edgeLayer.replaceChildren(...paths);
    this.labelLayer.replaceChildren(...labels);
    this.describe(edges);
    this.applyLit();
  }

  // Each card's relations on this canvas as sentences ("Varn located in Kalud
  // Reach."), which its tile points to with aria-describedby.
  describe(edges) {
    const title = (cardId) => this.ctx.store.getDoc("card", cardId)?.title || "a missing card";
    this.descriptions.replaceChildren(...[...this.itemEls].map(([itemId, el]) => {
      const card = el.dataset.card;
      // A note's whole text: the board shows its start, and its name only the first line.
      if (!card) return h("span", { id: `${this.uid}-rel-${itemId}` }, this.item(itemId)?.text || "");
      const mine = edges.filter((e) => e.source === card || e.target === card);
      const text = mine.length
        ? `Related here: ${mine.map((e) => `${title(e.source)} ${this.typeOf(e).label} ${title(e.target)}`).join(". ")}.`
        : "";
      return h("span", { id: `${this.uid}-rel-${itemId}` }, text);
    }));
  }

  // The selected cards, the one under the pointer and the focused one light
  // their lines and show their labels.
  applyLit() {
    const lit = new Set([...this.selected].map((id) => this.itemEls.get(id)?.dataset.card).filter(Boolean));
    if (this.hover) lit.add(this.hover);
    const focused = this.layer.contains(document.activeElement) ? document.activeElement.dataset.card : "";
    if (focused) lit.add(focused);
    let any = false;
    for (const { edge, group, label } of this.edgeEls || []) {
      const on = lit.has(edge.source) || lit.has(edge.target);
      group.classList.toggle("is-lit", on);
      label.classList.toggle("is-lit", on);
      any ||= on;
    }
    this.stage.classList.toggle("has-lit", any);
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
    const saved = this.embed ? this.embed.view : this.doc.data.view;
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
    if (this.embed) {
      this.embed.onView({ x: Math.round(this.view.x * 100) / 100, y: Math.round(this.view.y * 100) / 100, k: this.view.k });
      return;
    }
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
      if (event.target.closest(".cv-note-editor")) return;  // its text, not the board
      const tile = this.embed ? null : event.target.closest(".cv-tile");
      if (tile) this.pressTile(event, tile);
      else if (event.shiftKey && !this.embed) this.pressBand(event);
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
      if (tile && this.embed) { if (tile.dataset.card) this.ctx.open("card", tile.dataset.card, { beside: true }); return; }
      if (tile) this.openItem(tile.dataset.id);
    });
    surface.addEventListener("dblclick", (event) => {
      if (this.embed || event.target.closest(".cv-tile, .cv-note-editor")) return;
      const { sx, sy } = this.pointIn(event);
      this.addCards(this.toBoard(sx, sy));
    });

    this.layer.addEventListener("focusin", (event) => {
      const id = event.target.closest(".cv-tile")?.dataset.id;
      if (!id) return;
      this.setCurrent(id);
      if (event.target.matches(":focus-visible")) this.reveal(id);
      this.applyLit();
    });
    this.layer.addEventListener("focusout", () => setTimeout(() => this.applyLit(), 0));
    this.layer.addEventListener("pointerover", (event) => {
      const card = event.target.closest(".cv-tile")?.dataset.card || "";
      if (card === this.hover) return;
      this.hover = card;
      this.applyLit();
    });
    this.layer.addEventListener("pointerleave", () => {
      this.hover = "";
      this.applyLit();
    });

    surface.addEventListener("keydown", (event) => {
      if (event.altKey) return;
      if (event.target.closest?.(".cv-note-editor")) return;  // typing, not the board's keys
      const id = event.target.closest?.(".cv-tile")?.dataset.id;
      const arrows = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] };
      // Read-only: no moving, removing or adding; Enter opens a card, not a note.
      if (this.embed && (event.key === "Delete" || event.key === "Backspace" || /^[nN]$/.test(event.key)
        || (event.shiftKey && arrows[event.key]) || (event.key === "Enter" && !event.target.closest?.(".cv-tile")?.dataset.card))) return;
      if (id && arrows[event.key]) {
        if ((event.ctrlKey || event.metaKey) && !event.shiftKey) return;
        event.preventDefault();
        if (event.shiftKey) this.nudge(id, ...arrows[event.key], event.ctrlKey || event.metaKey ? 1 : NUDGE);
        else this.step(id, ...arrows[event.key]);
      } else if (id && event.key === "Enter") {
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
      } else if ((event.key === "n" || event.key === "N") && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        this.addNote();
      }
    });

    // Cards dragged in from the sidebar.
    const fromSidebar = (event) => event.dataTransfer?.types.includes(DRAG_TYPE);
    surface.addEventListener("dragover", (event) => {
      if (this.embed || !fromSidebar(event)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
      surface.classList.add("is-drop-target");
    });
    surface.addEventListener("dragleave", (event) => {
      if (!surface.contains(event.relatedTarget)) surface.classList.remove("is-drop-target");
    });
    surface.addEventListener("drop", (event) => {
      if (this.embed) return;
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
      this.drawEdges();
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

  // A tile's centre on the board, from where it's drawn now.
  centreOf(el) {
    return { x: parseFloat(el.style.left) + el.offsetWidth / 2, y: parseFloat(el.style.top) + el.offsetHeight / 2 };
  }

  // Arrow keys: to the card that lies most nearly in that direction (ahead counts,
  // sideways counts double). Only cards within about 63° of the direction count,
  // so Left never lands on a card that is mostly below; the four wedges overlap,
  // so every card is still reachable from somewhere.
  step(fromId, dx, dy) {
    const from = this.centreOf(this.itemEls.get(fromId));
    let best = null;
    let bestScore = Infinity;
    for (const [id, el] of this.itemEls) {
      if (id === fromId) continue;
      const at = this.centreOf(el);
      const along = (at.x - from.x) * dx + (at.y - from.y) * dy;
      const across = Math.abs((at.x - from.x) * dy - (at.y - from.y) * dx);
      if (along <= 1 || across > along * 2) continue;
      const score = along + across * 2;
      if (score < bestScore) [best, bestScore] = [id, score];
    }
    if (best) this.itemEls.get(best).focus();
    else announce(`No card ${{ "1,0": "to the right", "-1,0": "to the left", "0,1": "below", "0,-1": "above" }[`${dx},${dy}`]}.`);
  }

  // Shift+arrows: move the focused card (or, when it's selected, the selection)
  // at once on screen; the run of moves saves together after a pause.
  nudge(id, dx, dy, amount) {
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    const ids = this.selected.has(id) ? [...this.selected] : [id];
    for (const itemId of ids) {
      const el = this.itemEls.get(itemId);
      if (!el) continue;
      const x = Math.round(parseFloat(el.style.left) + dx * amount);
      const y = Math.round(parseFloat(el.style.top) + dy * amount);
      el.style.left = `${x}px`;
      el.style.top = `${y}px`;
      this.nudged.set(itemId, { x, y });
    }
    this.drawEdges();
    this.reveal(id);
    clearTimeout(this.nudgeTimer);
    this.nudgeTimer = setTimeout(() => this.flushNudge(), NUDGE_SAVE_DELAY);
  }

  async flushNudge() {
    clearTimeout(this.nudgeTimer);
    if (!this.nudged.size) return;
    // Keep the drawing order, so the moved cards keep their stacking.
    const order = (this.doc?.data.items || []).map((i) => i.id);
    const moves = [...this.nudged].map(([id, at]) => ({ id, ...at })).sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
    this.nudged.clear();
    await this.commitMove(moves);
  }

  // Keep a keyboard-focused card on screen.
  reveal(id) {
    const item = this.item(id);
    const el = this.itemEls.get(id);
    if (!item || !el || !this.view) return;
    const box = { ...this.boxOf(item), x: parseFloat(el.style.left), y: parseFloat(el.style.top) };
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
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    try {
      this.apply((await api.post(`${this.url}/items/move`, { moves })).document);
      const item = moves.length === 1 ? this.item(moves[0].id) : null;
      announce(item ? `Moved ${this.titleOf(item)}.` : `Moved ${this.count(moves.map((m) => this.item(m.id) || {}))}.`);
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
    if (this.embed) return;  // shown in a card's block: looked at, never edited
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
    if (this.embed) return;  // shown in a card's block: looked at, never edited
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
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    const order = this.items.map((i) => i.id);
    const next = order.find((id, i) => !ids.includes(id) && i > order.indexOf(ids[0])) || order.find((id) => !ids.includes(id));
    const hadFocus = this.root.contains(document.activeElement);
    try {
      const result = await api.post(`${this.url}/items/remove`, { ids });
      this.apply(result.document);
      const { removed } = result;
      if (hadFocus) (next && this.itemEls.get(next) || this.addButton).focus();
      const notes = removed.filter(isNote);
      const cards = removed.filter((item) => !isNote(item));
      const undo = async () => {
        const back = [];
        if (cards.length) {
          const answer = await api.post(`${this.url}/items`, { cards: cards.map(({ card_id, x, y }) => ({ card_id, x, y })) });
          this.apply(answer.document);
          back.push(...answer.item_ids);
        }
        if (notes.length) {
          const answer = await api.post(`${this.url}/notes`, { notes: notes.map(({ id, text, x, y }) => ({ id, text, x, y })) });
          this.apply(answer.document);
          back.push(...answer.item_ids);
        }
        this.select(back);
        if (back.length) this.setCurrent(back.at(-1));
        announce(back.length === 1 ? "Put back on the canvas." : `${back.length} put back on the canvas.`);
      };
      if (notes.length) {
        // The note's words live only on the canvas, so Alt+Z brings them back too.
        const what = removed.length > 1 ? this.count(removed) : this.titleOf(notes[0]);
        offerUndo(this.ctx.notify, `Took ${what} off the canvas.`, undo);
        return;
      }
      const what = removed.length === 1 ? `“${this.titleOf(removed[0])}”` : plural(removed.length, "card");
      this.ctx.notify(`Took ${what} off the canvas.`, { action: "Undo", run: undo });
    } catch (error) {
      this.ctx.notify(`Couldn't take ${ids.length === 1 ? "the card" : "the cards"} off the canvas. ${error.message}`);
    }
  }

  openItem(id, { focus = false } = {}) {
    const item = this.item(id);
    if (!item) return;
    if (isNote(item)) this.editNote(item);
    else this.ctx.open("card", item.card_id, { beside: true, focus });
  }

  // --- notes ---

  // Starts one in the middle of the view. Nothing is saved until something's written.
  async addNote() {
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    if (!this.doc || !this.view) return;
    if (this.editor && !await this.editor.finish({ focus: true })) return;
    const middle = this.toBoard(this.surface.clientWidth / 2, this.surface.clientHeight / 2);
    this.openEditor(new NoteEditor(this, { x: Math.round(middle.x - NOTE_OFFSET.x), y: Math.round(middle.y - NOTE_OFFSET.y) }));
    announce("New note. Type its text; Escape finishes.");
  }

  async editNote(item) {
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    if (this.editor && !await this.editor.finish({ focus: true })) return;
    const tile = this.itemEls.get(item.id);
    const editor = new NoteEditor(this, { id: item.id, x: item.x, y: item.y, text: item.text });
    tile?.replaceWith(editor.el);
    this.itemEls.delete(item.id);
    this.openEditor(editor);
  }

  openEditor(editor) {
    this.editor = editor;
    this.empty.hidden = true;
    if (!editor.el.isConnected) this.layer.append(editor.el);
    editor.start();
  }

  // Back to a tile: what the canvas holds now is drawn again.
  closeEditor(editor, { focusId = "" }) {
    editor.stop();
    this.editor = null;
    if (editor.id) this.setCurrent(editor.id);
    this.renderAfterDrag = false;
    this.render();
    if (focusId) this.itemEls.get(focusId)?.focus({ preventScroll: true });
  }

  // After a note left empty: the next item, or the button when there's none.
  focusBoard() {
    (this.itemEls.get(this.current) || this.noteButton).focus();
  }

  // --- pane hooks ---

  // `target.item`: go to that item (a note found by Ctrl+K or under a card's
  // "Mentioned in"): on screen, selected and focused.
  focus(target) {
    if (!this.doc) {
      this.focusWhenReady = target || true;
      return;
    }
    if (target?.item && this.itemEls.has(target.item)) {
      this.setCurrent(target.item);
      this.select([target.item]);
      this.reveal(target.item);
      this.itemEls.get(target.item).focus({ preventScroll: true });
      return;
    }
    (this.itemEls.get(this.current) || this.addButton).focus();
  }

  destroy() {
    this.alive = false;
    clearTimeout(this.reloadTimer);
    clearTimeout(this.relationsTimer);
    for (const stop of this.noteMarks) stop();
    const flushed = this.flusher.flush();
    this.editor?.stop();
    flushed.finally(() => this.ctx.store.flushers.delete(this.flusher));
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
