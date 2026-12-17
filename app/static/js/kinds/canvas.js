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
//
// Editing (§25, P1): every change to the items is a step on the canvas's undo
// history (canvasops.js), undone with Ctrl+Z and redone with Ctrl+Y or
// Ctrl+Shift+Z, or the toolbar's Undo and Redo; the removal toast's Undo is the
// same step. Ctrl+C, Ctrl+V and Ctrl+D copy, paste and duplicate, also between
// canvases and windows (canvasclip.js); a card already on the canvas is skipped
// and said. Ctrl+Shift+L locks or unlocks (a locked item isn't moved, edited or
// taken off); Ctrl+] and Ctrl+[ bring forward and send backward past what an item
// overlaps, with Shift to the front and to the back. The Edit menu and the tiles'
// right-click menu hold the same commands. Moving no longer brings items to the
// front: the order is what Arrange made it. Ctrl+X cuts. A change to the canvas's
// items from another window clears the history, as on maps.
//
// Connectors (§25, P2, canvasconnectors.js): lines between items, or from an item
// to a point, with a label, arrows, a shape, a tone and dashes. Connect (or C with
// two selected) makes one; a selected one's ends can be dragged to another item or
// let go. They stay apart from the relation lines; "Make this a relation…" turns
// one between two cards into a real relation.
//
// Frames, colours and sizes (§25, P3, canvasframes.js): named, tinted areas that
// move what's in them and fold to their title bar; Add frame (Ctrl+G) frames the
// selection; the Frames menu goes to one. Cards' tiles, notes, frames and
// connectors take a tone; notes and frames are resized; card tiles have three sizes.
//
// Layout and finding (§25, P4, canvasboard.js, canvaslayout.js): the View menu's
// snapping (grid, items) and minimap, saved with the canvas; Zoom to selection
// (Shift+2); Find on this canvas (Ctrl+F); and Layout in the Edit menu (align,
// distribute, arrange as a row, column or grid).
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
import { CanvasHistory, PASTE_STEP, clipItems, clipText, extent, overlaps, placed, reordered } from "./canvasops.js";
import { copyItems, readClip } from "./canvasclip.js";
import {
  connectSelected, connectorEls, connectorMenuItems, connectorName, drawConnectors, editLabel, follow, isConnector, pressConnect, pressGrip,
} from "./canvasconnectors.js";
import {
  addFrame, contentsOf, drawResizeGrip, editTitle, flushResize, frameTile, frameTitle, framesMenu, goToFrame, hiddenByFolds, isFrame,
  lookItems, pressResize, resizeByKeys, toggleFold, withContents,
} from "./canvasframes.js";
import { Minimap, layoutItems, openFind, viewMenu, zoomToSelection } from "./canvasboard.js";
import { SNAP_DISTANCE, snapPosition } from "./canvaslayout.js";
import { richNodes, sameFormat } from "./canvasrich.js";
import { DrawBar, addShapeByKey, cullStrokes, isStroke, pressDraw, strokeName, strokeTile } from "./canvasdraw.js";
import { addChecklist, checklistTile, checklistTitle, editChecklist, isChecklist, labelChips, labelItems, labelSuffix, tickFromTile } from "./canvaslists.js";

// One undo history per canvas in this window, shared by its panes (canvasops.js).
const histories = new Map();
const historyFor = (key) => {
  if (!histories.has(key)) histories.set(key, new CanvasHistory());
  return histories.get(key);
};
// How many times each copy has been pasted on each canvas, so pastes step along.
const pastes = new Map();
const CHUNK = 200;  // the server's limit for one move or removal (canvases.MAX_BATCH)
const chunks = (list) => Array.from({ length: Math.ceil(list.length / CHUNK) }, (_, i) => list.slice(i * CHUNK, (i + 1) * CHUNK));
const ARRANGE = {
  front: { label: "Bring to front", keys: "Ctrl+Shift+]", aria: "Control+Shift+]", done: "Brought to the front", none: "already at the front" },
  forward: { label: "Bring forward", keys: "Ctrl+]", aria: "Control+]", done: "Brought forward", none: "not under anything it overlaps" },
  backward: { label: "Send backward", keys: "Ctrl+[", aria: "Control+[", done: "Sent backward", none: "not over anything it overlaps" },
  back: { label: "Send to back", keys: "Ctrl+Shift+[", aria: "Control+Shift+[", done: "Sent to the back", none: "already at the back" },
};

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
    this.connEls = new Map();    // connector id -> { line, handle }
    this.connecting = false;     // Connect mode: a press on an item draws a connector
    this.drawing = false;        // Draw mode (P6): a drag on the board draws
    this.sizes = new Map();      // item id -> its size when last drawn (for what a folded frame hides)
    this.hidden = new Set();     // ids hidden in folded frames
    this.resizing = null;        // a note or frame being resized by keys, not yet saved
    this.pendingView = null;
    this.relations = null;       // GET /relations, loaded while lines are shown
    this.hover = "";             // card id under the pointer, for lighting its lines
    this.nudged = new Map();     // item id -> { x, y } moved by keyboard, not yet saved
    this.editor = null;          // the note being written (canvasnotes.js)
    this.noteMarks = [];         // stops the card-name marks on the notes drawn now
    // Read-only in an embed: no history. One per canvas otherwise (canvasops.js).
    this.history = embed ? new CanvasHistory(0) : historyFor(`${ctx.store.worldId}:${id}`);
    this.stepping = null;        // the last undo or redo queued: they go one at a time

    this.build(container);
    this.onHistory = () => this.showUndo();
    this.history.addEventListener("change", this.onHistory);
    this.showUndo();

    const view = this;
    this.flusher = {
      flush: async () => {
        await view.flushNudge();
        await flushResize(view);
        await view.flushView();
        await view.editor?.save();
      },
      get pending() { return Boolean(view.pendingView) || view.nudged.size > 0 || Boolean(view.resizing) || Boolean(view.editor?.pending); },
    };
    ctx.store.flushers.add(this.flusher);

    this.onDocument = (event) => {
      if (event.detail.doc.id !== this.id) return;
      // Changed in another window (or brought back from its history): this
      // window's steps may no longer fit, so the list starts again, as on maps.
      const local = event.detail.origin instanceof CanvasView;
      if (!local && this.doc && JSON.stringify(event.detail.doc.data.items) !== JSON.stringify(this.doc.data.items)) this.history.clear();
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
    this.checklistButton = h("button", { type: "button", class: "button ghost small", "aria-keyshortcuts": "L" }, icon("check", "icon small"), "Add checklist");
    this.checklistButton.addEventListener("click", () => this.addChecklist());
    this.linesButton = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "true" },
      icon("tree", "icon small"), "Relation lines");
    this.linesButton.addEventListener("click", () => this.toggleRelations());
    this.connectButton = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "false", "aria-keyshortcuts": "C" },
      icon("connector", "icon small"), "Connect");
    this.connectButton.addEventListener("click", () => this.toggleConnect());
    this.drawButton = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "false", "aria-keyshortcuts": "D" },
      icon("pen", "icon small"), "Draw");
    this.drawButton.addEventListener("click", () => this.toggleDraw());
    this.drawSlot = h("div", { class: "cv-draw-slot" });
    this.frameButton = h("button", { type: "button", class: "button ghost small", "aria-keyshortcuts": "Control+G" }, icon("columns", "icon small"), "Add frame");
    this.frameButton.addEventListener("click", () => addFrame(this));
    this.framesButton = h("button", { type: "button", class: "button ghost small", "aria-haspopup": "menu", "aria-expanded": "false", hidden: true },
      "Frames", icon("chevron-down", "icon small"));
    this.framesButton.addEventListener("click", () => framesMenu(this, this.framesButton));
    this.viewButton = h("button", { type: "button", class: "button ghost small", "aria-haspopup": "menu", "aria-expanded": "false" },
      "View", icon("chevron-down", "icon small"));
    this.viewButton.addEventListener("click", () => viewMenu(this, this.viewButton));
    this.findSlot = h("div", { class: "cv-find-slot" });
    this.minimap = new Minimap(this);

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

    // Undo and Redo as text buttons, as on maps; the Edit menu holds the rest.
    this.undoButton = h("button", { type: "button", class: "button ghost small", "aria-keyshortcuts": "Control+Z" }, "Undo");
    this.redoButton = h("button", { type: "button", class: "button ghost small", "aria-keyshortcuts": "Control+Y Control+Shift+Z" }, "Redo");
    this.undoButton.addEventListener("click", () => this.undo());
    this.redoButton.addEventListener("click", () => this.redo());
    this.editButton = h("button", { type: "button", class: "button ghost small", "aria-haspopup": "menu", "aria-expanded": "false" },
      "Edit", icon("chevron-down", "icon small"));
    this.editButton.addEventListener("click", () => openMenu(this.editButton, this.editItems(this.targets()), { label: "Edit" }));
    this.editTools = h("div", { class: "cv-edit-tools", role: "group", "aria-label": "Editing" }, this.undoButton, this.redoButton, this.editButton);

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
    this.surface = h("div", { class: "rel-canvas cv-surface", role: "group", "aria-label": "Canvas", "aria-describedby": helpId, ...(this.embed ? {} : { tabindex: "-1" }) },
      this.stage, this.band, this.empty, this.minimap.el, this.descriptions,
      h("p", { class: "visually-hidden", id: helpId },
        "Arrow keys move between cards and notes. Shift and an arrow moves one, Control and Shift moves it a little. "
        + "Enter opens a card or edits a note, Space selects it, Delete takes the selected ones off the canvas. N adds a note. Plus and minus zoom, 0 fits everything in view. "
        + "Control and Z undoes, Control and Y redoes. Control and C, V and D copy, paste and duplicate. Control, Shift and L locks or unlocks. "
        + "Control and the right or left square bracket bring forward or send backward, with Shift to the front or the back. Control and X cuts. "
        + "C joins the two selected items with a connector. On a connector, Enter edits its label and F goes to its other end; on an item, F goes to its connectors. "
        + "Control and G puts a frame around the selected items; Enter on a frame edits its title. Alt, Shift and an arrow resizes a note or a frame. "
        + "Control and F finds on this canvas; Shift and 2 zooms to the selection. L adds a checklist; Enter on a checklist edits it. D starts drawing: in the drawing tools, Enter on a shape adds it in the middle; Escape stops."));
    this.message = h("p", { class: "pane-message" }, "Loading…");

    this.root = h("div", { class: `cv-view${this.embed ? " is-embed" : ""}` },
      h("div", { class: "rel-toolbar" }, this.addButton, this.noteButton, this.embed ? null : this.checklistButton, this.embed ? null : this.frameButton, this.embed ? null : this.connectButton, this.embed ? null : this.drawButton,
        this.linesButton, this.framesButton, this.embed ? null : this.viewButton, this.embed ? null : this.editTools,
        h("span", { class: "rel-spacer" }), this.zoomTools),
      this.findSlot, this.drawSlot, this.summary, this.message, this.surface);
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
      if (!this.alive || doc.revision === this.doc?.revision) return;
      if (JSON.stringify(doc.data.items) !== JSON.stringify(this.doc?.data.items)) this.history.clear();  // changed elsewhere
      this.apply(doc);
    } catch {
      // The canvas was deleted (its tab closes) or the server is away; nothing to do.
    }
  }

  apply(doc) {
    this.ctx.store.setDocument(doc, this);
  }

  get items() {
    return (this.doc?.data.items || []).filter((item) => !item.card_id || this.ctx.store.getDoc("card", item.card_id));
  }

  item(id) {
    return this.doc?.data.items.find((i) => i.id === id) || null;
  }

  titleOf(item) {
    if (isFrame(item)) return `the frame “${frameTitle(item)}”`;
    if (isConnector(item)) return `the connector${item.label ? ` “${item.label}”` : ""}`;
    if (isNote(item)) return `the note ${noteTitle(item.text) ? `“${noteTitle(item.text)}”` : "with no text"}`;
    if (isChecklist(item)) return `the checklist “${checklistTitle(item)}”`;
    if (isStroke(item)) return `the ${strokeName(item).split(",")[0].toLowerCase()}`;
    return this.ctx.store.getDoc("card", item.card_id)?.title || "Missing card";
  }

  // "2 cards", or "2 items" once notes are among them.
  count(items) {
    return plural(items.length, items.some((i) => !i.card_id) ? "item" : "card");
  }

  // --- rendering ---

  // Render now, or once the drag in progress ends (don't yank cards from under the pointer).
  redraw() {
    if (this.dragging || this.nudged.size || this.editor) this.renderAfterDrag = true;
    else this.render();
  }

  // Of the items staying, the one last drawn nearest to one that's gone ("" if it
  // wasn't drawn): where the arrows and Tab go on from.
  nearestTo(goneId, staying) {
    const gone = this.itemEls.get(goneId);
    if (!gone) return "";
    const at = this.centreOf(gone);
    let best = "";
    let least = Infinity;
    for (const [id, el] of this.itemEls) {
      if (!staying.has(id) || el.classList.contains("cv-conn-handle")) continue;
      const to = this.centreOf(el);
      const far = Math.hypot(to.x - at.x, to.y - at.y);
      if (far < least) [best, least] = [id, far];
    }
    return best;
  }

  render() {
    if (!this.doc) return;
    // What's in a folded frame isn't drawn (sizes are read from the last drawing).
    for (const [id, el] of this.itemEls) if (el.offsetWidth && !el.classList.contains("cv-conn-handle")) this.sizes.set(id, { w: el.offsetWidth, h: el.offsetHeight });
    this.hidden = hiddenByFolds(this, this.doc.data.items);
    const items = this.items.filter((i) => !this.hidden.has(i.id));
    const ids = new Set(items.map((i) => i.id));
    this.selected = new Set([...this.selected].filter((id) => ids.has(id)));
    if (!ids.has(this.current)) this.current = this.nearestTo(this.current, ids) || items[0]?.id || "";
    const hadFocus = this.layer.contains(document.activeElement) ? document.activeElement.dataset.id : "";

    const { store } = this.ctx;
    this.itemEls = new Map();
    this.connEls = new Map();
    this.grips = [];
    for (const stop of this.noteMarks) stop();
    this.noteMarks = [];
    this.layer.replaceChildren(...items.flatMap((item) => {
      if (isConnector(item)) {
        const [line, handle] = connectorEls(this, item, { selected: this.selected.has(item.id), current: item.id === this.current });
        this.itemEls.set(item.id, handle);
        this.connEls.set(item.id, { line, handle });
        return [line, handle];
      }
      if (isFrame(item)) {
        const tile = frameTile(this, item, { selected: this.selected.has(item.id), current: item.id === this.current });
        this.itemEls.set(item.id, tile);
        return tile;
      }
      if (isNote(item)) return this.noteTile(item);
      if (isStroke(item)) {
        const tile = strokeTile(this, item, { selected: this.selected.has(item.id), current: item.id === this.current });
        this.itemEls.set(item.id, tile);
        return tile;
      }
      if (isChecklist(item)) {
        const tile = checklistTile(this, item, { selected: this.selected.has(item.id), current: item.id === this.current });
        this.itemEls.set(item.id, tile);
        return tile;
      }
      const doc = store.getDoc("card", item.card_id);
      const type = store.cardType(doc.type);
      const selected = this.selected.has(item.id);
      const tile = h("button", {
        type: "button",
        class: `cv-tile${doc.thumb ? " has-image" : ""}${selected ? " is-selected" : ""}${doc.visible === false ? " is-hidden-card" : ""}${item.locked ? " is-locked" : ""}${item.size ? ` is-${item.size}` : ""}${item.tone ? " has-tone" : ""}`,
        tabindex: item.id === this.current ? "0" : "-1",
        dataset: { id: item.id, card: item.card_id },
        style: { ...toneStyle(type), left: `${item.x}px`, top: `${item.y}px`, ...(item.tone ? { "--item-tone": `var(--tone-${item.tone})` } : {}) },
        "aria-describedby": `${this.uid}-rel-${item.id}`,
        "aria-label": `${doc.title}, ${type?.name || "card"}${labelSuffix(this, item)}${item.locked ? ", locked" : ""}${selected ? ", selected" : ""}`,
        "aria-pressed": String(selected),
      },
        // The card's picture (its hero image), when it has one; the tile's label names it.
        doc.thumb ? h("img", { class: "cv-tile-image", src: doc.thumb, alt: "", draggable: "false", loading: "lazy", decoding: "async" }) : null,
        h("span", { class: "cv-tile-head" },
          h("span", { class: "cv-tile-icon" }, typeIcon(type, "icon small")),
          h("span", { class: "cv-tile-title" }, doc.title),
          doc.visible === false ? icon("eye-off", "icon small cv-tile-flag") : null,
          item.locked ? icon("lock", "icon small cv-tile-flag cv-tile-lock") : null),
        h("span", { class: "cv-tile-type" }, type?.name || "Card"),
        labelChips(this, item));
      this.itemEls.set(item.id, tile);
      return tile;
    }));
    if (hadFocus) this.itemEls.get(hadFocus)?.focus({ preventScroll: true });
    // Once they're in the page: the engine forgets what isn't connected.
    this.noteMarks = [...this.layer.querySelectorAll(".cv-note:not(.is-blank) .cv-note-text")].map((text) => markText(text, {}));

    this.empty.hidden = this.items.length > 0;
    this.framesButton.hidden = !this.items.some(isFrame);
    this.renderSummary();
    this.connectButton.setAttribute("aria-pressed", String(this.connecting));
    this.connectButton.classList.toggle("is-on", this.connecting);
    const on = this.doc.data.show_relations;
    this.linesButton.setAttribute("aria-pressed", String(on));
    this.linesButton.classList.toggle("is-on", on);
    if (on && !this.relations) this.loadRelations();
    this.drawEdges();
    drawResizeGrip(this);
    cullStrokes(this);
    this.minimap.update();
    this.finder?.refresh();
  }

  // A note on the board. Not a <button>: its text is marked, and a name in it opens
  // its card, as in other writing. Keys are handled on the surface, as for cards.
  noteTile(item) {
    const selected = this.selected.has(item.id);
    const title = noteTitle(item.text);
    const text = item.format && item.text.trim() ? h("span", { class: "cv-note-text is-rich" }, ...richNodes(item.text, item.format))
      : h("span", { class: "cv-note-text" }, item.text.trim() ? item.text : "Empty note");
    const lock = item.locked ? icon("lock", "icon small cv-tile-flag cv-tile-lock") : null;
    const tile = h("div", {
      role: "button",
      class: `cv-tile cv-note${item.text.trim() ? "" : " is-blank"}${selected ? " is-selected" : ""}${item.locked ? " is-locked" : ""}${item.tone ? " has-tone" : ""}${item.w || item.h ? " is-sized" : ""}`,
      tabindex: item.id === this.current ? "0" : "-1",
      dataset: { id: item.id },
      style: { left: `${item.x}px`, top: `${item.y}px`, ...(item.w ? { width: `${item.w}px` } : {}), ...(item.h ? { height: `${item.h}px` } : {}),
        ...(item.tone ? { "--item-tone": `var(--tone-${item.tone})` } : {}) },
      "aria-describedby": `${this.uid}-rel-${item.id}`,
      "aria-label": `${title ? `Note: ${title}` : "Empty note"}${labelSuffix(this, item)}${item.locked ? ", locked" : ""}${selected ? ", selected" : ""}`,
      "aria-pressed": String(selected),
    }, text, lock, labelChips(this, item));
    this.itemEls.set(item.id, tile);
    return tile;
  }

  renderSummary() {
    const notes = this.items.filter(isNote).length;
    const connectors = this.items.filter(isConnector).length;
    const frames = this.items.filter(isFrame).length;
    const lists = this.items.filter(isChecklist).length;
    const strokes = this.items.filter(isStroke).length;
    const count = this.items.length - notes - connectors - frames - lists - strokes;
    const parts = [plural(count, "card")];
    if (notes) parts.push(`, ${plural(notes, "note")}`);
    if (lists) parts.push(`, ${plural(lists, "checklist")}`);
    if (strokes) parts.push(`, ${plural(strokes, "drawing")}`);
    if (frames) parts.push(`, ${plural(frames, "frame")}`);
    if (connectors) parts.push(`, ${plural(connectors, "connector")}`);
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
    drawConnectors(this);  // a selected connector shows its ends' grips
    drawResizeGrip(this);  // ...and a selected note or frame its corner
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
    drawConnectors(this);  // connectors follow their items, as the lines do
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
    this.minimap?.update();
    if (!this.culling) this.culling = requestAnimationFrame(() => { this.culling = 0; cullStrokes(this); });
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
    const boxes = this.items.filter((item) => !isConnector(item)).map((item) => this.boxOf(item));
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
    if (isConnector(item)) {
      // Its handle, which sits centred on the line's middle.
      const w = el?.offsetWidth || 16;
      const hgt = el?.offsetHeight || 16;
      return { x: parseFloat(el?.style.left || 0) - w / 2, y: parseFloat(el?.style.top || 0) - hgt / 2, w, h: hgt };
    }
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

    // The middle button, held, pans from anywhere: over items, in draw and Connect
    // mode, while a note is written. Caught on the way down, before anything on the
    // board sees it; the browser's autoscroll (and paste) on that button is off.
    surface.addEventListener("pointerdown", (event) => {
      if (event.button !== 1 || !this.view) return;
      event.stopPropagation();
      this.pressPan(event);
    }, true);
    surface.addEventListener("mousedown", (event) => { if (event.button === 1) event.preventDefault(); }, true);
    surface.addEventListener("auxclick", (event) => { if (event.button === 1) event.preventDefault(); }, true);
    surface.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || !this.view) return;
      this.suppressClick = false;  // a drag's click that never came doesn't eat this one
      if (event.target.closest(".cv-note-editor, .cv-conn-input")) return;  // its text, not the board
      if (this.drawing && !this.embed && !event.target.closest(".cv-checklist-editor, .cv-frame-input, .cv-minimap")) {
        pressDraw(this, event);
        this.suppressClick = true;
        return;
      }
      const corner = this.embed ? null : event.target.closest(".cv-resize");
      if (corner) {
        event.preventDefault();
        event.stopPropagation();
        pressResize(this, event, corner);
        return;
      }
      if (event.target.closest(".cv-frame-input, .cv-checklist-editor")) return;
      const box = this.embed ? null : event.target.closest(".cv-check-box");
      if (box && !this.connecting) {  // a line's box on a checklist: ticked, not dragged
        event.preventDefault();
        this.suppressClick = true;
        tickFromTile(this, box.closest(".cv-tile").dataset.id, Number(box.dataset.line));
        return;
      }
      const grip = this.embed ? null : event.target.closest(".cv-conn-end");
      if (grip) {
        event.preventDefault();
        pressGrip(this, event, grip);
        return;
      }
      const tile = this.embed ? null : event.target.closest(".cv-tile");
      if (tile && this.connecting && !tile.classList.contains("cv-conn-handle")) {
        event.preventDefault();
        pressConnect(this, event, tile);
        return;
      }
      // A connector's handle selects it (a click); it isn't dragged: it follows its ends.
      if (tile?.classList.contains("cv-conn-handle")) return;
      // A locked item is part of the board: pressing it pans, and a click selects it.
      if (tile && !this.item(tile.dataset.id)?.locked) this.pressTile(event, tile);
      else if (event.shiftKey && !this.embed) this.pressBand(event);
      else this.pressBackground(event);
    });

    this.layer.addEventListener("click", (event) => {
      const tile = event.target.closest(".cv-tile, .cv-conn[data-id]");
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
      if (tile?.dataset.frame && !this.embed && !event.target.closest(".cv-frame-title")) {
        const { sx, sy } = this.pointIn(event);
        this.addCards(this.toBoard(sx, sy));
      } else if (tile) this.openItem(tile.dataset.id);
      else if (!this.embed && event.target.closest(".cv-conn[data-id]")) editLabel(this, event.target.closest(".cv-conn").dataset.id);
    });
    surface.addEventListener("dblclick", (event) => {
      if (this.embed || this.connecting || event.target.closest(".cv-tile, .cv-note-editor, .cv-conn[data-id]")) return;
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

    this.root.addEventListener("keydown", (event) => {
      if (event.target.closest?.(".cv-note-editor, input, textarea, [contenteditable='true']")) return;  // the text's own Ctrl+Z
      if (this.editKey(event)) {
        event.preventDefault();
        event.stopPropagation();
      }
    });

    surface.addEventListener("keydown", (event) => {
      const resizeKeys = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] };
      const on = event.target.closest?.(".cv-tile")?.dataset.id;
      if (event.altKey && event.shiftKey && !event.ctrlKey && resizeKeys[event.key] && on && !this.embed && !event.target.closest(".cv-note-editor, input")) {
        event.preventDefault();
        resizeByKeys(this, on, ...resizeKeys[event.key]);
        return;
      }
      if (event.altKey) return;
      if (event.target.closest?.(".cv-note-editor, .cv-conn-input")) return;  // typing, not the board's keys
      const id = event.target.closest?.(".cv-tile")?.dataset.id;
      const arrows = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] };
      // Read-only: no moving, removing or adding; Enter opens a card, not a note.
      if (this.embed && (event.key === "Delete" || event.key === "Backspace" || /^[nN]$/.test(event.key)
        || (event.shiftKey && arrows[event.key]) || (event.key === "Enter" && !event.target.closest?.(".cv-tile")?.dataset.card))) return;
      if (!id && arrows[event.key] && event.target === surface && !event.shiftKey && !event.ctrlKey && !event.metaKey && this.itemEls.has(this.current)) {
        event.preventDefault();  // from the board itself (after a removal): back to the items
        this.itemEls.get(this.current).focus();
      } else if (id && arrows[event.key]) {
        if ((event.ctrlKey || event.metaKey) && !event.shiftKey) return;
        event.preventDefault();
        if (event.shiftKey) this.nudge(id, ...arrows[event.key], event.ctrlKey || event.metaKey ? 1 : NUDGE);
        else this.step(id, ...arrows[event.key]);
      } else if (event.key === "Enter" && this.drawing) {
        event.preventDefault();
        addShapeByKey(this);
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
      } else if (event.key === "Escape" && this.drawing) {
        event.preventDefault();
        event.stopPropagation();
        this.toggleDraw(false);
      } else if ((event.key === "d" || event.key === "D") && !event.ctrlKey && !event.metaKey && !event.shiftKey && !this.embed) {
        event.preventDefault();
        this.toggleDraw();
      } else if (event.key === "Escape" && this.connecting) {
        event.preventDefault();
        event.stopPropagation();
        this.toggleConnect(false);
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
      } else if (event.code === "Digit2" && event.shiftKey && !event.ctrlKey && !event.metaKey) {
        event.preventDefault();
        zoomToSelection(this);
      } else if (event.key === "0") {
        event.preventDefault();
        this.fit({ announce: true });
      } else if ((event.key === "n" || event.key === "N") && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        this.addNote();
      } else if ((event.key === "l" || event.key === "L") && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && !this.embed) {
        event.preventDefault();
        this.addChecklist();
      } else if ((event.key === "c" || event.key === "C") && !event.ctrlKey && !event.metaKey && !this.embed) {
        event.preventDefault();
        connectSelected(this);
      } else if ((event.key === "f" || event.key === "F") && id && !event.ctrlKey && !event.metaKey) {
        event.preventDefault();
        follow(this, id);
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
    let going = new Set();
    let snap = { x: 0, y: 0 };
    const move = (moveEvent) => {
      const dx = moveEvent.clientX - startX;
      const dy = moveEvent.clientY - startY;
      if (!moving && Math.hypot(dx, dy) < DRAG_SLOP) return;
      if (!moving) {
        if (!this.selected.has(id)) this.select(additive ? [...this.selected, id] : [id]);
        // Keep the drawing order, so the moved cards keep their stacking.
        // A frame takes what's in it (hidden ones too, when it's folded).
        going = new Set(withContents(this, [...this.selected]));
        moving = this.doc.data.items.filter((item) => going.has(item.id) && !item.locked && !isConnector(item))
          .map((item) => ({ item, el: this.itemEls.get(item.id) }));
        const focused = document.activeElement;
        for (const { el, item } of moving) if (el && !isFrame(item)) this.layer.append(el);  // on top while dragging (frames stay under)
        if (focused?.isConnected && this.layer.contains(focused) && document.activeElement !== focused) focused.focus({ preventScroll: true });  // moving it in the page dropped its focus
        this.dragging = true;
        this.surface.classList.add("is-dragging-node");
      }
      // Snapping (P4): the pressed item (or the first moving) lands on the grid or
      // lines up with another; the rest keep their places around it.
      const lead = moving.find((m) => m.item.id === id) || moving[0];
      snap = { x: 0, y: 0 };
      this.guides?.forEach((g) => g.remove());
      this.guides = [];
      const { snap_grid: grid, snap_items: toItems } = this.doc.data;
      if (lead && (grid || toItems)) {
        const box = this.boxOf(lead.item);
        const others = toItems ? this.items.filter((i) => !going.has(i.id) && !isConnector(i) && this.itemEls.has(i.id)).map((i) => this.boxOf(i)) : [];
        const rawX = lead.item.x + dx / k;
        const rawY = lead.item.y + dy / k;
        const at = snapPosition(box, rawX, rawY, others, { grid, items: toItems, reach: SNAP_DISTANCE / k });
        snap = { x: at.x - rawX, y: at.y - rawY };
        for (const guide of at.guides) {
          const line = h("div", { class: `cv-guide is-${guide.axis}`, "aria-hidden": "true", style: guide.axis === "x" ? { left: `${guide.at}px` } : { top: `${guide.at}px` } });
          this.layer.append(line);
          this.guides.push(line);
        }
      }
      for (const { item, el } of moving) {
        if (!el) continue;
        el.style.left = `${item.x + dx / k + snap.x}px`;
        el.style.top = `${item.y + dy / k + snap.y}px`;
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
      this.guides?.forEach((g) => g.remove());
      this.guides = [];
      const dx = (upEvent.clientX - startX) / k + snap.x;
      const dy = (upEvent.clientY - startY) / k + snap.y;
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

  // The middle button held: the view follows the pointer, whatever is under it.
  pressPan(event) {
    let { clientX, clientY } = event;
    let moved = false;
    const move = (moveEvent) => {
      const dx = moveEvent.clientX - clientX;
      const dy = moveEvent.clientY - clientY;
      if (!dx && !dy) return;
      ({ clientX, clientY } = moveEvent);
      moved = true;
      // From where the view is now, so the wheel can zoom on the way.
      this.setView({ ...this.view, x: this.view.x + dx, y: this.view.y + dy }, { persist: false });
    };
    const end = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      this.surface.classList.remove("is-panning");
      if (moved) this.saveView();
    };
    this.surface.classList.add("is-panning");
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
    if (el.classList.contains("cv-conn-handle")) return { x: parseFloat(el.style.left), y: parseFloat(el.style.top) };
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
    const ids = withContents(this, this.selected.has(id) ? [...this.selected] : [id]).filter((itemId) => !this.item(itemId)?.locked && !isConnector(this.item(itemId)));
    if (!ids.length) {
      announce(isConnector(this.item(id)) ? "A connector moves with its ends: move them, or drag an end." : `${this.titleOf(this.item(id))} is locked.`);
      return;
    }
    for (const itemId of ids) {
      const el = this.itemEls.get(itemId);
      const item = this.item(itemId);
      const from = this.nudged.get(itemId) || (el ? { x: parseFloat(el.style.left), y: parseFloat(el.style.top) } : { x: item.x, y: item.y });
      const x = Math.round(from.x + dx * amount);
      const y = Math.round(from.y + dy * amount);
      if (el) {
        el.style.left = `${x}px`;
        el.style.top = `${y}px`;
      }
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
    if (!Number.isFinite(box.x) || !Number.isFinite(box.y)) return;  // not drawn (a connector whose end isn't shown)
    if (isConnector(item)) Object.assign(box, { x: box.x - box.w / 2, y: box.y - box.h / 2 });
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

  async commitMove(moves, { label = "", said = "" } = {}) {
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    // Where they were, for Undo; moving keeps the drawing order (§25).
    const before = moves.map((m) => this.item(m.id)).filter(Boolean).map(({ id, x, y }) => ({ id, x, y }));
    try {
      for (const part of chunks(moves)) this.apply((await api.post(`${this.url}/items/move`, { moves: part, front: false })).document);
      const item = moves.length === 1 ? this.item(moves[0].id) : null;
      const what = item ? this.titleOf(item) : this.count(moves.map((m) => this.item(m.id) || {}));
      this.record(label || `moving ${what}`, { op: "move", moves: before }, { op: "move", moves: moves.map((m) => ({ ...m })) });
      announce(said || `Moved ${what}.`);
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
      if (result.item_ids.length) {
        this.record(`adding ${result.item_ids.length === 1 ? this.titleOf(this.item(result.item_ids[0]) || {}) : plural(result.item_ids.length, "card")}`,
          { op: "remove", ids: [...result.item_ids] }, { op: "insert", items: this.snapshot(result.item_ids) });
      }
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

  async remove(ids, { verb = "Took", doing = "taking" } = {}) {
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    const locked = ids.filter((id) => this.item(id)?.locked);
    ids = ids.filter((id) => !locked.includes(id));
    if (!ids.length) {
      announce(locked.length === 1 ? `${this.titleOf(this.item(locked[0]))} is locked. Unlock it to take it off.` : "They're locked. Unlock them to take them off.");
      return;
    }
    const hadFocus = this.root.contains(document.activeElement);
    // With their places in the drawing order, for Undo; everything, as the
    // connectors joined to them go too.
    const back = this.snapshot((this.doc?.data.items || []).map((i) => i.id));
    try {
      const removed = [];
      for (const part of chunks(ids)) {
        const result = await api.post(`${this.url}/items/remove`, { ids: part });
        this.apply(result.document);
        removed.push(...result.removed);
      }
      if (!removed.length) return;
      // The board keeps the focus, and the view stays put: no other item is picked.
      // The arrows (or Tab) go on from the item nearest to what went (render).
      if (hadFocus) this.focusBoard();
      const gone = new Set(removed.map((i) => i.id));
      const notes = removed.filter(isNote);
      const kept = locked.length ? ` ${plural(locked.length, "locked item")} stayed.` : "";
      const label = `${doing} ${removed.length === 1 ? this.titleOf(removed[0]) : this.count(removed)}${doing === "taking" ? " off" : ""}`;
      const step = this.record(label, { op: "insert", items: back.filter((i) => gone.has(i.id)) }, { op: "remove", ids: [...gone] });
      const undo = () => this.undoStep(step);
      if (notes.length) {
        // The note's words live only on the canvas, so Alt+Z brings them back too.
        const what = removed.length > 1 ? this.count(removed) : this.titleOf(notes[0]);
        offerUndo(this.ctx.notify, `${verb} ${what} off the canvas.${kept}`, undo);
        return;
      }
      const what = removed.length === 1 ? (removed[0].card_id ? `“${this.titleOf(removed[0])}”` : this.titleOf(removed[0])) : this.count(removed);
      this.ctx.notify(`${verb} ${what} off the canvas.${kept}`, { action: "Undo", run: undo });
    } catch (error) {
      this.ctx.notify(`Couldn't take ${ids.length === 1 ? "the card" : "the cards"} off the canvas. ${error.message}`);
    }
  }

  // --- undo and redo (§25) ---

  // Whole items as the canvas holds them now, each with its place in the drawing
  // order, for /items/insert to bring back.
  snapshot(ids) {
    const all = this.doc?.data.items || [];
    const wanted = new Set(ids);
    return all.flatMap((item, index) => (wanted.has(item.id) ? [{ ...item, index }] : []));
  }

  record(label, undo, redo) {
    if (this.embed) return null;
    return this.history.push({ label, undo, redo });
  }

  showUndo() {
    if (!this.undoButton) return;
    const { canUndo, canRedo } = this.history;
    this.undoButton.disabled = !canUndo;
    this.redoButton.disabled = !canRedo;
    this.undoButton.title = canUndo ? `Undo ${this.history.peekUndo().label} (Ctrl+Z)` : "Nothing to undo";
    this.redoButton.title = canRedo ? `Redo ${this.history.peekRedo().label} (Ctrl+Y)` : "Nothing to redo";
  }

  // Send one op; returns the ids it touched (new ones for an insert), and points
  // the history at any id the server had to change.
  async runOp(op) {
    const post = (path, body) => api.post(`${this.url}/items/${path}`, body);
    if (op.op === "remove") {
      for (const part of chunks(op.ids)) this.apply((await post("remove", { ids: part })).document);
      return [];
    }
    if (op.op === "move") {
      for (const part of chunks(op.moves)) this.apply((await post("move", { moves: part, front: false })).document);
      return op.moves.map((m) => m.id);
    }
    if (op.op === "lock") {
      this.apply((await post("lock", { ids: op.ids, locked: op.locked })).document);
      return op.ids;
    }
    if (op.op === "order") {
      this.apply((await post("order", { order: op.order })).document);
      return [];
    }
    if (op.op === "text") {
      this.apply((await api.patch(`${this.url}/notes/${encodeURIComponent(op.id)}`, { text: op.text, ...("format" in op ? { format: op.format } : {}) })).document);
      return [op.id];
    }
    if (op.op === "insert") {
      // A card's or a note's type is implied; other kinds name theirs.
      const result = await post("insert", { items: op.items.map(({ type, ...item }) => (type && type !== "card" && type !== "note" ? { type, ...item } : item)) });
      this.apply(result.document);
      // The ids come back in the order sent, leaving out cards that couldn't go.
      const left = new Set([...result.skipped, ...result.missing]);
      const sent = op.items.filter((i) => !(i.card_id && left.has(i.card_id)));
      const ids = new Map();
      sent.forEach((item, n) => { if (result.item_ids[n] && result.item_ids[n] !== item.id) ids.set(item.id, result.item_ids[n]); });
      this.history.remap(ids);
      if (result.missing.length) announce(`${plural(result.missing.length, "card")} ${result.missing.length === 1 ? "isn't" : "aren't"} in the world any more.`);
      return result.item_ids;
    }
    if (op.op === "edit") {
      this.apply((await api.patch(`${this.url}/items/${encodeURIComponent(op.id)}`, { fields: op.fields })).document);
      return [op.id];
    }
    if (op.op === "link") {
      const url = `${urls.card(this.ctx.store.worldId, op.card)}/links`;
      const body = { target_card_id: op.target, relation: op.relation };
      this.ctx.store.setCard(await (op.add ? api.post(url, body) : api.delete(url, body)), "server");
      this.scheduleRelations();
      return [];
    }
    if (op.op === "batch") {
      const touched = [];
      for (const inner of op.ops) touched.push(...await this.runOp(inner));
      return touched;
    }
    throw new Error(`Unknown step: ${op.op}`);
  }

  async undo() { return this.walkHistory("undo"); }
  async redo() { return this.walkHistory("redo"); }

  // Undo and Redo go one at a time, in the order pressed: a quick Ctrl+Z Ctrl+Z
  // undoes two steps, each sent once the one before it has arrived.
  walkHistory(way) {
    if (this.embed) return Promise.resolve();
    const run = async () => {
      if (this.editor && !await this.editor.finish({ focus: false })) return;
      await this.flushNudge();
      const step = way === "undo" ? this.history.peekUndo() : this.history.peekRedo();
      if (!step) {
        announce(way === "undo" ? "Nothing to undo." : "Nothing to redo.");
        return;
      }
      await this.runStep(step, way);
    };
    const queued = (this.stepping || Promise.resolve()).then(run, run);
    this.stepping = queued;
    queued.finally(() => { if (this.stepping === queued) this.stepping = null; });
    return queued;
  }

  async runStep(step, way) {
    const hadFocus = this.root.contains(document.activeElement);
    try {
      const touched = await this.runOp(way === "undo" ? step.undo : step.redo);
      // The focused item went (a redone removal): focus stays on the board.
      if (hadFocus && !this.root.contains(document.activeElement)) this.focusBoard();
      if (way === "undo") this.history.markUndone(step);
      else this.history.markRedone(step);
      const shown = touched.filter((id) => this.itemEls.has(id));
      if (shown.length) {
        this.select(shown);
        this.setCurrent(shown.at(-1));
        if (this.root.contains(document.activeElement)) this.itemEls.get(shown.at(-1))?.focus({ preventScroll: true });
      }
      announce(`${way === "undo" ? "Undone" : "Redone"}: ${step.label}.${way === "undo" && step.undoSaid ? ` ${step.undoSaid}` : ""}`);
    } catch (error) {
      // It would fail the same way again: it leaves the list rather than block it.
      this.history.drop(step);
      this.ctx.notify(`Couldn't ${way} ${step.label}. ${error.message}`);
    }
  }

  // A step undone from somewhere else (a toast's Undo): in turn if it's the latest,
  // otherwise on its own, leaving the list.
  async undoStep(step) {
    if (!step || !this.history.done.includes(step)) return;
    if (this.history.peekUndo() === step) return this.undo();
    try {
      await this.runOp(step.undo);
      announce(`Undone: ${step.label}.${step.undoSaid ? ` ${step.undoSaid}` : ""}`);
    } catch (error) {
      this.ctx.notify(`Couldn't undo ${step.label}. ${error.message}`);
    }
    this.history.drop(step);
  }

  // --- copy, paste, duplicate, lock, arrange (§25) ---

  // What a command acts on: the selection, or the focused item.
  targets() {
    if (this.selected.size) return this.items.filter((i) => this.selected.has(i.id)).map((i) => i.id);
    const focused = this.layer.contains(document.activeElement) ? document.activeElement.closest(".cv-tile")?.dataset.id : "";
    return focused && this.item(focused) ? [focused] : [];
  }

  // The Edit menu; with `forItems`, what a tile's right-click menu adds to its own
  // items: only what acts on them (no Undo, Redo or Paste), and Duplicate only
  // when a note is among them (a card is only ever once on a canvas).
  editItems(ids, { forItems = false } = {}) {
    const items = ids.map((id) => this.item(id)).filter(Boolean);
    const none = !items.length;
    const allLocked = !none && items.every((i) => i.locked);
    const general = forItems ? [] : [
      { label: "Undo", hint: "Ctrl+Z", disabled: !this.history.canUndo, onSelect: () => this.undo() },
      { label: "Redo", hint: "Ctrl+Y", disabled: !this.history.canRedo, onSelect: () => this.redo() },
      { separator: true },
    ];
    return [
      ...general,
      { label: "Cut", icon: "scissors", hint: "Ctrl+X", disabled: none || allLocked, onSelect: () => this.cut(ids) },
      { label: "Copy", icon: "copy", hint: "Ctrl+C", disabled: none, onSelect: () => this.copy(ids) },
      ...(forItems ? [] : [{ label: "Paste", icon: "clipboard", hint: "Ctrl+V", onSelect: () => this.paste() }]),
      ...(forItems && !items.some((i) => isNote(i) || isChecklist(i) || isStroke(i)) ? [] : [{ label: "Duplicate", icon: "copy", hint: "Ctrl+D", disabled: none, onSelect: () => this.duplicate(ids) }]),
      { label: allLocked ? "Unlock" : "Lock", icon: allLocked ? "unlock" : "lock", hint: "Ctrl+Shift+L", disabled: none, onSelect: () => this.toggleLock(ids) },
      ...(items.filter((i) => !isConnector(i)).length === 2 && items.length === 2
        ? [{ label: "Connect them", icon: "connector", hint: "C", onSelect: () => connectSelected(this) }] : []),
      ...(forItems ? [] : [{ label: none ? "Add frame" : "Frame them", icon: "columns", hint: "Ctrl+G", onSelect: () => addFrame(this) }]),
      { separator: true },
      ...Object.entries(ARRANGE).map(([how, a]) => ({ label: a.label, hint: a.keys, disabled: none, onSelect: () => this.arrange(ids, how) })),
      ...(layoutItems(this, ids).length ? [{ separator: true }, ...layoutItems(this, ids)] : []),
      ...(none ? [] : [{ separator: true }, ...lookItems(this, ids), ...labelItems(this, ids)]),
    ];
  }

  async copy(ids = this.targets(), { quiet = false } = {}) {
    const items = this.items.filter((i) => ids.includes(i.id));
    if (!items.length) return null;
    const clip = { world: this.ctx.store.worldId, canvas: this.id, at: Date.now(), ...clipItems(items) };
    await copyItems(clip, clipText(clip, (cardId) => this.ctx.store.getDoc("card", cardId)?.title || ""));
    if (!quiet) announce(`Copied ${items.length === 1 ? this.titleOf(items[0]) : this.count(items)}.`);
    return clip;
  }

  // Ctrl+X: copied quietly, then taken off as one step (locked items stay, said).
  async cut(ids = this.targets()) {
    if (this.embed) return;
    const free = ids.filter((id) => !this.item(id)?.locked);
    if (!free.length) {
      announce(ids.length === 1 ? `${this.titleOf(this.item(ids[0]) || {})} is locked. Unlock it to cut it.` : "They're locked. Unlock them to cut them.");
      return;
    }
    if (!await this.copy(free, { quiet: true })) return;
    const what = free.length === 1 ? this.titleOf(this.item(free[0])) : this.count(free.map((id) => this.item(id) || {}));
    await this.remove(ids, { verb: "Cut", doing: "cutting" });
    announce(`Cut ${what}.${free.length < ids.length ? ` ${plural(ids.length - free.length, "locked item")} stayed.` : ""}`);
  }

  // A change to an item's own fields, as one step (canvasconnectors.js).
  async editItem(id, fields, label, { said = null } = {}) {
    if (this.embed) return false;
    try {
      const result = await api.patch(`${this.url}/items/${encodeURIComponent(id)}`, { fields });
      this.apply(result.document);
      this.record(label, { op: "edit", id, fields: result.before }, { op: "edit", id, fields: { ...fields } });
      const item = this.item(id);
      if (said !== "") announce(said ?? `${label[0].toUpperCase()}${label.slice(1)}: done.${item && isConnector(item) ? ` ${connectorName(this, item)}.` : ""}`);
      return true;
    } catch (error) {
      this.ctx.notify(`Couldn't change it. ${error.message}`);
      this.render();
      return false;
    }
  }

  // The same change to several items, as one step (colour, tile size).
  async editMany(ids, fieldsFor, label) {
    if (this.embed || !ids.length) return;
    const undo = [];
    const redo = [];
    try {
      for (const id of ids) {
        const fields = fieldsFor(this.item(id));
        const result = await api.patch(`${this.url}/items/${encodeURIComponent(id)}`, { fields });
        this.apply(result.document);
        undo.unshift({ op: "edit", id, fields: result.before });
        redo.push({ op: "edit", id, fields });
      }
      announce(`${label[0].toUpperCase()}${label.slice(1)}: done.`);
    } catch (error) {
      this.ctx.notify(`Couldn't change ${ids.length === 1 ? "it" : "them"}. ${error.message}`);
    }
    if (redo.length) this.record(label, { op: "batch", ops: undo }, { op: "batch", ops: redo });
  }

  // Draw mode (P6): the drawing tools under the toolbar; a drag on the board draws.
  toggleDraw(on = !this.drawing) {
    if (this.embed) return;
    if (on && this.connecting) this.toggleConnect(false);
    this.drawing = on;
    this.surface.classList.toggle("is-drawing", on);
    this.drawButton.setAttribute("aria-pressed", String(on));
    this.drawButton.classList.toggle("is-on", on);
    if (on) {
      this.drawBar ||= new DrawBar(this);
      this.drawBar.sync();
      this.drawSlot.replaceChildren(this.drawBar.el);
    } else {
      this.drawSlot.replaceChildren();
      this.surface.classList.remove("is-erasing");
    }
    announce(on ? "Drawing. Drag on the board to draw; Escape stops." : "Stopped drawing.");
    if (on && this.root.contains(document.activeElement)) this.drawBar.focus();  // from the keyboard: on to the tools
  }

  // Connect mode: a press on an item draws a connector from it (Escape leaves).
  toggleConnect(on = !this.connecting) {
    if (this.embed) return;
    if (on && this.drawing) this.toggleDraw(false);
    this.connecting = on;
    this.surface.classList.toggle("is-connecting", on);
    this.connectButton.setAttribute("aria-pressed", String(on));
    this.connectButton.classList.toggle("is-on", on);
    announce(on ? "Connect: drag from an item to another, or to empty space. Escape stops." : "Stopped connecting.");
  }

  async paste() {
    if (this.embed || !this.doc || !this.view) return;
    const clip = await readClip();
    if (!clip) {
      announce("Nothing to paste. Copy cards or notes on a canvas first.");
      return;
    }
    let at;
    const here = clip.canvas === this.id && clip.world === this.ctx.store.worldId;
    if (here) {
      // Beside what was copied, a step further along each time.
      const key = `${clip.at}:${this.id}`;
      const n = (pastes.get(key) || 0) + 1;
      pastes.set(key, n);
      at = { x: clip.origin.x + PASTE_STEP * n, y: clip.origin.y + PASTE_STEP * n };
    } else {
      // In the middle of the view.
      const size = extent(clip, (i) => (i.card_id ? { w: TILE_W - 30, h: TILE_H - 20 } : i.w ? { w: i.w, h: i.h || 2 * NOTE_OFFSET.y } : { w: 2 * NOTE_OFFSET.x, h: 2 * NOTE_OFFSET.y }));
      const middle = this.toBoard(this.surface.clientWidth / 2, this.surface.clientHeight / 2);
      at = { x: middle.x - size.w / 2, y: middle.y - size.h / 2 };
    }
    await this.putCopies(clip, at, { verb: "Pasted", otherWorld: clip.world !== this.ctx.store.worldId });
  }

  async duplicate(ids = this.targets()) {
    if (this.embed || !this.doc) return;
    const items = this.items.filter((i) => ids.includes(i.id));
    if (!items.length) return;
    const clip = clipItems(items);
    await this.putCopies(clip, { x: clip.origin.x + PASTE_STEP, y: clip.origin.y + PASTE_STEP }, { verb: "Duplicated" });
  }

  // Put copies on the canvas as one step; cards already here are skipped and said.
  async putCopies(clip, at, { verb, otherWorld = false }) {
    let items = placed(clip, at).map(({ ref, ...item }) => (ref ? { ...item, id: ref } : item));
    const cardsFromElsewhere = otherWorld ? items.filter((i) => i.card_id).length : 0;
    if (otherWorld) items = items.filter((i) => !i.card_id);  // a card belongs to its own world
    const here = new Map((this.doc.data.items || []).filter((i) => i.card_id).map((i) => [i.card_id, i]));
    const already = items.filter((i) => i.card_id && here.has(i.card_id));
    items = items.filter((i) => !(i.card_id && here.has(i.card_id)));
    // A copied connector goes with both its ends: copies sent along, or (for a
    // card already here) the item that's on this canvas now.
    const sent = new Set(items.map((i) => i.id));
    const already2 = new Map(already.map((i) => [i.id, here.get(i.card_id).id]));
    items = items.flatMap((i) => {
      if (i.type !== "connector") return [i];
      const out = { ...i };
      for (const end of ["from_id", "to_id"]) {
        if (!out[end] || sent.has(out[end])) continue;
        if (already2.has(out[end])) out[end] = already2.get(out[end]);
        else return [];
      }
      return out.from_id && out.from_id === out.to_id ? [] : [out];
    });
    const notes = [];
    if (already.length) {
      const name = this.ctx.store.getDoc("card", already[0].card_id)?.title || "That card";
      notes.push(already.length === 1 ? `${name} is already on this canvas.` : `${plural(already.length, "card")} are already on this canvas.`);
    }
    if (cardsFromElsewhere) notes.push(`${plural(cardsFromElsewhere, "card")} from another world ${cardsFromElsewhere === 1 ? "wasn't" : "weren't"} pasted.`);
    if (!items.length) {
      const existing = already.map((i) => here.get(i.card_id).id).filter((id) => this.itemEls.has(id));
      if (existing.length) {
        this.select(existing);
        this.reveal(existing[0]);
      }
      announce(notes.join(" ") || "Nothing to paste.");
      if (notes.length) this.ctx.notify(notes.join(" "));
      return;
    }
    try {
      const result = await api.post(`${this.url}/items/insert`, { items });
      this.apply(result.document);
      const ids = result.item_ids;
      if (!ids.length) {
        announce("Nothing could be pasted.");
        return;
      }
      const what = ids.length === 1 ? this.titleOf(this.item(ids[0]) || {}) : this.count(ids.map((id) => this.item(id) || {}));
      this.record(`${verb === "Pasted" ? "pasting" : "duplicating"} ${what}`, { op: "remove", ids: [...ids] }, { op: "insert", items: this.snapshot(ids) });
      const shown = ids.filter((id) => this.itemEls.has(id));
      this.select(shown);
      if (shown.length) {
        this.setCurrent(shown.at(-1));
        if (this.root.contains(document.activeElement)) this.itemEls.get(shown.at(-1)).focus({ preventScroll: true });
        this.reveal(shown.at(-1));
      }
      if (result.skipped.length) notes.push(`${plural(result.skipped.length, "card")} ${result.skipped.length === 1 ? "was" : "were"} already on this canvas.`);
      if (result.missing.length) notes.push(`${plural(result.missing.length, "card")} ${result.missing.length === 1 ? "isn't" : "aren't"} in this world.`);
      announce(`${verb} ${what}.${notes.length ? ` ${notes.join(" ")}` : ""}`);
      if (notes.length) this.ctx.notify(`${verb} ${what}. ${notes.join(" ")}`);
    } catch (error) {
      this.ctx.notify(`Couldn't ${verb === "Pasted" ? "paste" : "duplicate"}. ${error.message}`);
    }
  }

  // Lock what isn't locked yet; when everything is locked, unlock it.
  async toggleLock(ids = this.targets()) {
    if (this.embed) return;
    const items = ids.map((id) => this.item(id)).filter(Boolean);
    if (!items.length) return;
    const locked = !items.every((i) => i.locked);
    const changing = items.filter((i) => Boolean(i.locked) !== locked).map((i) => i.id);
    try {
      const result = await api.post(`${this.url}/items/lock`, { ids: changing, locked });
      this.apply(result.document);
      const what = changing.length === 1 ? this.titleOf(this.item(changing[0]) || {}) : this.count(changing.map((id) => this.item(id) || {}));
      if (result.changed.length) {
        this.record(`${locked ? "locking" : "unlocking"} ${what}`, { op: "lock", ids: [...result.changed], locked: !locked }, { op: "lock", ids: [...result.changed], locked });
      }
      announce(`${locked ? "Locked" : "Unlocked"} ${what}.`);
    } catch (error) {
      this.ctx.notify(`Couldn't ${locked ? "lock" : "unlock"} it. ${error.message}`);
    }
  }

  // Bring to front, forward, backward, to back (canvasops.reordered).
  async arrange(ids = this.targets(), how) {
    if (this.embed || !ids.length) return;
    const order = this.items.map((i) => i.id);
    const boxes = new Map(this.items.map((i) => [i.id, this.boxOf(i)]));
    const next = reordered(order, new Set(ids), how, (a, b) => overlaps(boxes.get(a), boxes.get(b)));
    const what = ids.length === 1 ? this.titleOf(this.item(ids[0]) || {}) : this.count(ids.map((id) => this.item(id) || {}));
    if (!next) {
      // Already at an end says so; otherwise there's simply nothing it overlaps that way.
      const ends = { forward: "front", backward: "back" };
      const atEnd = ends[how] && reordered(order, new Set(ids), ends[how]) === null;
      announce(`${what[0].toUpperCase()}${what.slice(1)} ${ids.length === 1 ? "is" : "are"} ${atEnd ? ARRANGE[ends[how]].none : ARRANGE[how].none}.`);
      return;
    }
    try {
      this.apply((await api.post(`${this.url}/items/order`, { order: next })).document);
      this.record(`${ARRANGE[how].label.toLowerCase()}`, { op: "order", order }, { op: "order", order: next });
      announce(`${ARRANGE[how].done}: ${what}.`);
    } catch (error) {
      this.ctx.notify(`Couldn't change the order. ${error.message}`);
    }
  }

  // The Edit shortcuts, anywhere in the canvas but its text. True when handled.
  editKey(event) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || this.embed) return false;
    const key = event.key.toLowerCase();
    if (key === "z" && !event.shiftKey) this.undo();
    else if (key === "y" || (key === "z" && event.shiftKey)) this.redo();
    else if (key === "x" && !event.shiftKey) {
      if (!this.targets().length) return false;
      this.cut();
    } else if (key === "c" && !event.shiftKey) {
      if (!this.targets().length) return false;
      this.copy();
    } else if (key === "v" && !event.shiftKey) this.paste();
    else if (key === "d" && !event.shiftKey) this.duplicate();
    else if (key === "l" && event.shiftKey) this.toggleLock();
    else if (key === "g" && !event.shiftKey) addFrame(this);
    else if (key === "f" && !event.shiftKey) openFind(this);
    else if (event.code === "BracketRight") this.arrange(this.targets(), event.shiftKey ? "front" : "forward");
    else if (event.code === "BracketLeft") this.arrange(this.targets(), event.shiftKey ? "back" : "backward");
    else return false;
    return true;
  }

  openItem(id, { focus = false } = {}) {
    const item = this.item(id);
    if (!item) return;
    if (isFrame(item)) editTitle(this, id);
    else if (isConnector(item)) editLabel(this, id);
    else if (isNote(item)) this.editNote(item);
    else if (isChecklist(item)) {
      if (!this.embed) editChecklist(this, id);
    } else this.ctx.open("card", item.card_id, { beside: true, focus });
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

  async addChecklist() {
    if (this.embed) return;
    if (this.editor && !await this.editor.finish({ focus: false })) return;
    await addChecklist(this);
  }

  async editNote(item) {
    if (this.embed) return;  // shown in a card's block: looked at, never edited
    if (item.locked) {
      announce("This note is locked. Unlock it to edit it.");
      return;
    }
    if (this.editor && !await this.editor.finish({ focus: true })) return;
    const tile = this.itemEls.get(item.id);
    const editor = new NoteEditor(this, { id: item.id, x: item.x, y: item.y, text: item.text, format: item.format || null });
    if (item.w) editor.el.style.width = `${item.w}px`;
    if (item.h) editor.el.style.minHeight = `${item.h}px`;
    if (item.tone) {
      editor.el.classList.add("has-tone");
      editor.el.style.setProperty("--item-tone", `var(--tone-${item.tone})`);
    }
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

  // A note's editing as one step of the history: a new note's adding, or the change
  // of an existing note's text from when it was opened to when it was finished.
  recordNote(editor) {
    if (!editor.id || !this.item(editor.id)) return null;
    const created = editor.openedAs !== editor.id;  // new, or put back after a removal elsewhere
    const title = noteTitle(editor.saved);
    if (created) {
      return this.record(`adding the note${title ? ` “${title}”` : ""}`, { op: "remove", ids: [editor.id] }, { op: "insert", items: this.snapshot([editor.id]) });
    }
    const textSame = editor.saved === editor.started;
    if (textSame && sameFormat(editor.savedFormat, editor.startedFormat)) return null;
    const label = !textSame || !editor.saved.trim() ? (editor.saved.trim() ? `editing the note${title ? ` “${title}”` : ""}` : "clearing the note's text")
      : `formatting the note${title ? ` “${title}”` : ""}`;
    const step = this.record(label, { op: "text", id: editor.id, text: editor.started, format: editor.startedFormat },
      { op: "text", id: editor.id, text: editor.saved, format: editor.savedFormat });
    if (step && !editor.saved.trim()) step.undoSaid = "The note's text is back.";  // as P2 said it
    return step;
  }

  // Focus on the board itself, when what had it is gone: the canvas's keys still
  // work, no item is picked and the view doesn't move. The long help isn't read out
  // again each time (it would talk over what just happened).
  focusBoard() {
    const help = this.surface.getAttribute("aria-describedby");
    if (help && document.activeElement !== this.surface) {
      this.surface.removeAttribute("aria-describedby");
      this.surface.addEventListener("blur", () => this.surface.setAttribute("aria-describedby", help), { once: true });
    }
    this.surface.focus({ preventScroll: true });
  }

  connectorMenu(id) {
    return connectorMenuItems(this, id);
  }

  // What a frame holds, with frames in it and theirs (canvasframes.withContents).
  contentsOfFrame(id) {
    return withContents(this, [id]).filter((other) => other !== id);
  }

  frameMenu(id) {
    const item = this.item(id);
    return [
      { label: "Rename", icon: "pen", hint: "Enter", disabled: Boolean(item?.locked), onSelect: () => editTitle(this, id) },
      { label: item?.folded ? "Unfold" : "Fold", icon: item?.folded ? "chevron-down" : "chevron-right", disabled: Boolean(item?.locked), onSelect: () => toggleFold(this, id) },
    ];
  }

  // --- pane hooks ---

  // `target.item`: go to that item (a note found by Ctrl+K or under a card's
  // "Mentioned in"): on screen, selected and focused.
  focus(target) {
    if (!this.doc) {
      this.focusWhenReady = target || true;
      return;
    }
    if (target?.item && this.hidden.has(target.item)) {
      const frame = this.items.find((f) => isFrame(f) && f.folded && contentsOf(this, f).some((i) => i.id === target.item));
      if (frame) {
        goToFrame(this, frame.id);
        announce(`It's in the folded frame “${frameTitle(frame)}”. Unfold it to see it.`);
        return;
      }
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
    this.history.removeEventListener("change", this.onHistory);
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
