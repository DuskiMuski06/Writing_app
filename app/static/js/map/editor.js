// Painting a map: the tools, their toolbar, what the pointer and keys do with
// them, undo, and autosaving. The view (map/view.js) owns the cells, the
// drawing and moving about; this owns changing things.
//
// Tools (letter keys while the map has focus, no modifier):
//   H move the view   B brush        E eraser      G fill       L line
//   R rectangle       O ellipse      I eyedropper  M select     S stamp
//   U height          W river
//   P pin   A region   D path   T label   V arrange   K ruler (map/placing.js)
// The painting tools (brush to eyedropper) paint either terrain or territory
// (the political layer, map/political.js): territory changes only where the
// timeline bar's date allows it (the base, or exactly at a keyframe).
//
// [ and ] (also , and .) make the brush smaller and larger (with the river
// tool, the river narrower and wider). Ctrl+Z undoes,
// Ctrl+Y and Ctrl+Shift+Z redo, only while the map has focus: a text field
// keeps its own Ctrl+Z, and Alt+Z stays the app's one Undo (undo.js).
//
// A stroke changes cells in memory at once and the drawing follows in the next
// frame (renderer.touchCells). Changed chunks are saved 1.5 s after the last
// change, when the window loses focus, when the map is closed, and as the page
// goes (a request that outlives it, if what's unsaved is small enough).
import { api } from "../api.js";
import { cardCombobox } from "../cardpicker.js";
import { confirmDialog, formDialog } from "../dialogs.js";
import { announce, h, iconButton } from "../dom.js";
import { openMenu } from "../menu.js";
import { renderStatus } from "../status.js";
import { WorkerPool } from "../workerpool.js";
import { buildChunkPack, packChunk } from "./format.js";
import { libraryFor, rampBackground, stampDialog, terrainDialog } from "./library.js";
import { HEIGHT_MODES, heightValue, meanAround } from "./elevation.js";
import { LAYER_KINDS } from "./model.js";
import { PLACING_TOOLS, Placing } from "./placing.js";
import { MAX_RIVER_WIDTH, centreCells, riverAt, riverTip, simplifyPath } from "./rivers.js";
import { territoryColour } from "./political.js";
import { renderRect } from "./terrain.js";
import { MAX_BRUSH, ellipseSpans, isCorner, lineCells, rectSpans, scatterAt, tipSpans } from "./tools.js";
import { Recorder, UNDO_BYTES, UndoStack, applyChanges, changesBytes } from "./undo.js";

export const TOOLS = [
  { id: "move", key: "h", label: "Move" , hint: "Drag to move the view." },
  { id: "brush", key: "b", label: "Brush", hint: "Drag to paint. Shift and click draws a straight line from the last point." },
  { id: "eraser", key: "e", label: "Eraser", hint: "Drag to make cells unpainted." },
  { id: "fill", key: "g", label: "Fill", hint: "Click to fill the area of one terrain joined to that cell." },
  { id: "line", key: "l", label: "Line", hint: "Drag from one end to the other." },
  { id: "rect", key: "r", label: "Rectangle", hint: "Drag from corner to corner; Shift keeps it square." },
  { id: "ellipse", key: "o", label: "Ellipse", hint: "Drag across it; Shift keeps it round." },
  { id: "picker", key: "i", label: "Eyedropper", hint: "Click a cell to paint with its terrain." },
  { id: "select", key: "m", label: "Select", hint: "Drag to select. Drag the selection to move it; Ctrl+C, Ctrl+X, Ctrl+V; Delete; Enter places, Escape cancels." },
  { id: "stamp", key: "s", label: "Stamp", hint: "Click to place the stamp; Alt and click takes one away." },
  { id: "height", key: "u", label: "Height", hint: "Drag to raise, lower, flatten or smooth the ground, or set its height; a stroke changes each cell once. Alt and click takes a cell's height." },
  { id: "river", key: "w", label: "River", hint: "Click to add points; double-click or Enter finishes, Backspace takes the last point back, Escape cancels. Alt and click takes a river away. With Trace downhill on, one click finds the way down to the water." },
];
TOOLS.push(...PLACING_TOOLS);
const PLACES = new Set(PLACING_TOOLS.map((tool) => tool.id));
const STROKES = new Set(["brush", "eraser", "height"]);   // tools that paint as the pointer moves
const DOUBLE_CLICK = 500;        // ms: a second click on the last point finishes a river
const BY_KEY = new Map(TOOLS.map((tool) => [tool.key, tool.id]));
const PAINTS = new Set(["brush", "eraser", "line", "rect", "ellipse", "fill"]);
const ON_PLANE = new Set([...PAINTS, "picker"]);   // the tools Terrain / Territory switches between
const SAVE_IDLE = 1500;          // ms after the last change
const KEEPALIVE_LIMIT = 60_000;  // bytes: browsers cap a request that outlives the page at 64 KB
const SETTINGS = "worldbuilder:map-tools";
const CLIPBOARD = "worldbuilder:map-clipboard";
const CLIPBOARD_STORED = 512 * 512;   // cells: larger selections are copied within this window only

let clipboard = null;            // shared by every map open in this window
let fillPool = null;
const fillWorkers = () => (fillPool ??= new WorkerPool(new URL("../workers/mapfill.js", import.meta.url), { name: "map-fill", size: 1 }));

// A short whole number from a string (for scatter ids, which must repeat).
function stringHash(text) {
  let hash = 2166136261;
  for (let i = 0; i < text.length; i += 1) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
  return hash >>> 0;
}

const newId = (prefix) => `${prefix}-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
// Brush sizes the keys step through: one cell at a time while small.
const SIZES = [1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 16, 20, 24, 28, 32, 40, 48, 56, 64];
const nextSize = (size, direction) => direction > 0
  ? SIZES.find((step) => step > size) ?? MAX_BRUSH
  : [...SIZES].reverse().find((step) => step < size) ?? 1;
const cssOf = (word) => `rgb(${word & 255}, ${(word >>> 8) & 255}, ${(word >>> 16) & 255})`;

function toBase64(bytes) {
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}
const fromBase64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

function loadSettings() {
  try {
    return JSON.parse(localStorage.getItem(SETTINGS) || "{}") || {};
  } catch {
    return {};
  }
}

export class MapEditor {
  constructor(view) {
    this.view = view;
    const saved = loadSettings();
    this.tool = TOOLS.some((tool) => tool.id === saved.tool) ? saved.tool : "brush";
    this.size = Math.max(1, Math.min(MAX_BRUSH, Number(saved.size) || 1));
    this.round = Boolean(saved.round);
    this.perfect = saved.perfect !== false;
    this.filled = saved.filled !== false;
    this.terrainId = saved.terrain || "grassland";
    this.paint = saved.paint === "territory" ? "territory" : "terrain";   // what the painting tools paint
    this.territoryId = Math.max(0, Math.round(Number(saved.territory)) || 0);
    this.stampId = saved.stamp || "tree-conifer";
    this.scatter = Boolean(saved.scatter);
    this.density = Math.max(1, Math.min(100, Number(saved.density) || 40));
    this.spacing = Math.max(2, Math.min(64, Number(saved.spacing) || 6));
    this.flip = saved.flip !== false;
    this.heightMode = HEIGHT_MODES.some((mode) => mode.id === saved.heightMode) ? saved.heightMode : "raise";
    this.strength = Math.max(1, Math.min(100, Math.round(Number(saved.strength)) || 8));
    this.heightTarget = Math.max(0, Math.min(255, Math.round(Number(saved.heightTarget ?? 128))));
    this.riverWidth = Math.max(1, Math.min(MAX_RIVER_WIDTH, Math.round(Number(saved.riverWidth)) || 1));
    this.trace = Boolean(saved.trace);
    this.riverDraft = null;      // { points, at }: a river being drawn, point by point
    this.placing = new Placing(this, saved);
    this.undo = new UndoStack({ maxBytes: UNDO_BYTES });
    this.stroke = null;          // the pointer's work in progress
    this.selection = null;       // { x, y, w, h } in cells
    this.floating = null;        // cells lifted or pasted, not yet placed
    this.hover = null;           // the cell under the pointer
    // Stamps and rivers placed and taken away, not yet saved.
    this.out = { stamps: { add: new Map(), remove: new Set() }, rivers: { add: new Map(), remove: new Set() } };
    this.stampsOut = this.out.stamps;
    this.status = "saved";
    this.version = 0;            // counts changes, so a prepared save can tell it's still current
    this.prepared = null;
    this.library = libraryFor(view.ctx.store.worldId);
    this.onLibrary = (event) => this.libraryChanged(event.detail);
    this.library.addEventListener("change", this.onLibrary);
    this.onBlur = () => { if (this.unsaved) this.saveSoon(0); };
    window.addEventListener("blur", this.onBlur);
    this.onPageHide = () => this.sendLeaving();
    window.addEventListener("pagehide", this.onPageHide);
    this.build();
  }

  get model() { return this.view.model; }
  get renderer() { return this.view.renderer; }
  get table() { return this.view.doc?.data.terrains || []; }
  get unsaved() {
    return Boolean(this.model?.unsaved) || Boolean(this.view.political?.unsaved) || Object.values(this.out).some(({ add, remove }) => add.size + remove.size > 0) || Boolean(this.placing?.unsaved);
  }

  // --- the toolbar ---

  build() {
    this.toolButtons = new Map();
    const group = h("div", { class: "rel-modes map-tool-group", role: "group", "aria-label": "Tools" });
    for (const tool of TOOLS) {
      const button = h("button", {
        type: "button", class: "rel-mode", "aria-pressed": "false", title: `${tool.label} (${tool.key.toUpperCase()}). ${tool.hint}`,
        "aria-keyshortcuts": tool.key.toUpperCase(),
      }, tool.label);
      button.addEventListener("click", () => this.setTool(tool.id));
      this.toolButtons.set(tool.id, button);
      group.append(button);
    }

    // The terrain to paint with.
    this.terrainSelect = h("select", { class: "map-select", "aria-label": "Terrain" });
    this.terrainSelect.addEventListener("change", () => this.setTerrain(this.terrainSelect.value));
    this.swatch = h("span", { class: "map-swatch", "aria-hidden": "true" });
    this.terrainMenu = iconButton("more", "Terrains", { class: "icon-button", "aria-haspopup": "menu", "aria-expanded": "false" });
    this.terrainMenu.addEventListener("click", () => this.openTerrainMenu());
    this.terrainTools = h("div", { class: "map-option" }, this.swatch, this.terrainSelect, this.terrainMenu);

    // Terrain or territory: what the painting tools paint.
    this.paintButtons = ["terrain", "territory"].map((id) => {
      const button = h("button", { type: "button", class: "rel-mode", "aria-pressed": "false" }, id === "terrain" ? "Terrain" : "Territory");
      button.addEventListener("click", () => this.setPaint(id));
      button.dataset.paint = id;
      return button;
    });
    this.paintGroup = h("div", { class: "rel-modes map-paint-group", role: "group", "aria-label": "Paint" }, ...this.paintButtons);
    this.territorySelect = h("select", { class: "map-select", "aria-label": "Territory" });
    this.territorySelect.addEventListener("change", () => this.setTerritory(Number(this.territorySelect.value)));
    this.territorySwatch = h("span", { class: "map-swatch", "aria-hidden": "true" });
    this.territoryMenu = iconButton("more", "Territories", { class: "icon-button", "aria-haspopup": "menu", "aria-expanded": "false" });
    this.territoryMenu.addEventListener("click", () => this.openTerritoryMenu());
    this.territoryTools = h("div", { class: "map-option" }, this.territorySwatch, this.territorySelect, this.territoryMenu);

    // The brush.
    this.sizeInput = h("input", { type: "number", class: "map-number", min: 1, max: MAX_BRUSH, step: 1, value: String(this.size), "aria-label": "Brush size, in cells" });
    this.sizeInput.addEventListener("change", () => this.setSize(Number(this.sizeInput.value)));
    this.roundButton = this.toggle("Round tip", () => { this.round = !this.round; this.showOptions(); this.remember(); });
    this.perfectButton = this.toggle("Pixel-perfect", () => { this.perfect = !this.perfect; this.showOptions(); this.remember(); },
      "A line one cell wide stays one cell wide where it turns.");
    this.brushTools = h("div", { class: "map-option" }, h("span", { class: "map-option-label", "aria-hidden": "true" }, "Size"), this.sizeInput, this.roundButton, this.perfectButton);
    this.filledButton = this.toggle("Filled", () => { this.filled = !this.filled; this.showOptions(); this.remember(); });

    // Stamps.
    this.stampSelect = h("select", { class: "map-select", "aria-label": "Stamp" });
    this.stampSelect.addEventListener("change", () => { this.stampId = this.stampSelect.value; this.remember(); this.renderer?.requestDraw(); });
    this.stampMenu = iconButton("more", "Stamps", { class: "icon-button", "aria-haspopup": "menu", "aria-expanded": "false" });
    this.stampMenu.addEventListener("click", () => this.openStampMenu());
    this.scatterButton = this.toggle("Scatter", () => { this.scatter = !this.scatter; this.showOptions(); this.remember(); },
      "Drag to scatter the stamp over an area as big as the brush.");
    this.densityInput = h("input", { type: "number", class: "map-number", min: 1, max: 100, step: 1, value: String(this.density), "aria-label": "Scatter density, in percent" });
    this.densityInput.addEventListener("change", () => { this.density = Math.max(1, Math.min(100, Math.round(Number(this.densityInput.value)) || 40)); this.showOptions(); this.remember(); });
    this.spacingInput = h("input", { type: "number", class: "map-number", min: 2, max: 64, step: 1, value: String(this.spacing), "aria-label": "Scatter spacing, in cells" });
    this.spacingInput.addEventListener("change", () => { this.spacing = Math.max(2, Math.min(64, Math.round(Number(this.spacingInput.value)) || 6)); this.showOptions(); this.remember(); });
    this.flipButton = this.toggle("Random flip", () => { this.flip = !this.flip; this.showOptions(); this.remember(); });
    this.scatterTools = h("div", { class: "map-option" },
      h("span", { class: "map-option-label", "aria-hidden": "true" }, "Density %"), this.densityInput,
      h("span", { class: "map-option-label", "aria-hidden": "true" }, "Spacing"), this.spacingInput, this.flipButton);
    this.stampTools = h("div", { class: "map-option" }, this.stampSelect, this.stampMenu, this.scatterButton);

    // Height.
    this.modeSelect = h("select", { class: "map-select", "aria-label": "What the height brush does" },
      HEIGHT_MODES.map((mode) => h("option", { value: mode.id }, mode.label)));
    this.modeSelect.addEventListener("change", () => { this.heightMode = this.modeSelect.value; this.showOptions(); this.remember(); });
    this.strengthInput = h("input", { type: "number", class: "map-number", min: 1, max: 100, step: 1, value: String(this.strength),
      "aria-label": "Strength: levels for raise and lower, percent for flatten and smooth" });
    this.strengthInput.addEventListener("change", () => { this.strength = Math.max(1, Math.min(100, Math.round(Number(this.strengthInput.value)) || 8)); this.showOptions(); this.remember(); });
    this.targetInput = h("input", { type: "number", class: "map-number", min: 0, max: 255, step: 1, value: String(this.heightTarget), "aria-label": "Height to set, 0 to 255" });
    this.targetInput.addEventListener("change", () => this.setTarget(Number(this.targetInput.value)));
    this.strengthLabel = h("span", { class: "map-option-label", "aria-hidden": "true" }, "Strength");
    this.heightTools = h("div", { class: "map-option" }, this.modeSelect, this.strengthLabel, this.strengthInput, this.targetInput);

    // Rivers.
    this.riverInput = h("input", { type: "number", class: "map-number", min: 1, max: MAX_RIVER_WIDTH, step: 1, value: String(this.riverWidth), "aria-label": `River width, 1 to ${MAX_RIVER_WIDTH} cells` });
    this.riverInput.addEventListener("change", () => this.setRiverWidth(Number(this.riverInput.value)));
    this.traceButton = this.toggle("Trace downhill", () => { this.trace = !this.trace; this.dropDraft(); this.showOptions(); this.remember(); },
      "One click finds the way water runs down from that cell to the sea, a lake, a river or the map's edge.");
    this.riverTools = h("div", { class: "map-option" }, h("span", { class: "map-option-label", "aria-hidden": "true" }, "Width"), this.riverInput, this.traceButton);

    // The selection.
    const action = (label, run) => {
      const button = h("button", { type: "button", class: "button ghost small" }, label);
      button.addEventListener("click", () => { run(); this.view.canvas.focus({ preventScroll: true }); });
      return button;
    };
    this.selectTools = h("div", { class: "map-option" },
      action("Copy", () => this.copy()), action("Cut", () => this.cut()), action("Paste", () => this.paste()),
      action("Delete", () => this.eraseSelection()));

    this.undoButton = h("button", { type: "button", class: "button ghost small", "aria-keyshortcuts": "Control+Z" }, "Undo");
    this.redoButton = h("button", { type: "button", class: "button ghost small", "aria-keyshortcuts": "Control+Y" }, "Redo");
    this.undoButton.addEventListener("click", () => this.stepBack());
    this.redoButton.addEventListener("click", () => this.stepForward());

    this.root = h("div", { class: "rel-toolbar map-tools", role: "toolbar", "aria-label": "Painting" },
      group, this.paintGroup, this.terrainTools, this.territoryTools, this.brushTools, this.filledButton, this.stampTools, this.scatterTools, this.heightTools, this.riverTools, this.selectTools,
      h("span", { class: "rel-spacer" }), this.undoButton, this.redoButton);
    this.showTool();
    this.showOptions();
    this.showUndo();
  }

  toggle(label, run, title = "") {
    const button = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "false", title: title || null }, label);
    button.addEventListener("click", run);
    return button;
  }

  remember() {
    try {
      localStorage.setItem(SETTINGS, JSON.stringify({
        tool: this.tool, size: this.size, round: this.round, perfect: this.perfect, filled: this.filled, terrain: this.terrainId,
        paint: this.paint, territory: this.territoryId,
        stamp: this.stampId, scatter: this.scatter, density: this.density, spacing: this.spacing, flip: this.flip,
        heightMode: this.heightMode, strength: this.strength, heightTarget: this.heightTarget, riverWidth: this.riverWidth, trace: this.trace,
        ...this.placing?.settings(),
      }));
    } catch {
      // Only a convenience: the next map starts with the defaults.
    }
  }

  showTool() {
    for (const [id, button] of this.toolButtons) {
      button.classList.toggle("is-on", id === this.tool);
      button.setAttribute("aria-pressed", String(id === this.tool));
    }
    const tool = this.tool;
    const onPlane = ON_PLANE.has(tool), territory = this.paint === "territory";
    this.paintGroup.hidden = !onPlane;
    for (const button of this.paintButtons) {
      const on = button.dataset.paint === this.paint;
      button.classList.toggle("is-on", on);
      button.setAttribute("aria-pressed", String(on));
    }
    this.terrainTools.hidden = territory || (!(PAINTS.has(tool) && tool !== "eraser") && tool !== "picker");
    this.territoryTools.hidden = !territory || (!(PAINTS.has(tool) && tool !== "eraser") && tool !== "picker");
    this.brushTools.hidden = !["brush", "eraser", "line", "rect", "ellipse", "height"].includes(tool) && !(tool === "stamp" && this.scatter);
    this.perfectButton.hidden = !["brush", "eraser"].includes(tool);
    this.filledButton.hidden = !["rect", "ellipse"].includes(tool);
    this.stampTools.hidden = tool !== "stamp";
    this.scatterTools.hidden = !(tool === "stamp" && this.scatter);
    this.selectTools.hidden = tool !== "select";
    this.heightTools.hidden = tool !== "height";
    this.riverTools.hidden = tool !== "river";
    this.view.surface.dataset.tool = tool;
    if (PLACES.has(tool) && this.view.editor) this.view.showSide(true);   // not while the editor is being built
    this.placing?.render();
  }

  showOptions() {
    const press = (button, on) => {
      button.setAttribute("aria-pressed", String(on));
      button.classList.toggle("is-on", on);
    };
    press(this.roundButton, this.round);
    press(this.perfectButton, this.perfect);
    press(this.filledButton, this.filled);
    press(this.scatterButton, this.scatter);
    press(this.flipButton, this.flip);
    press(this.traceButton, this.trace);
    this.perfectButton.disabled = this.size !== 1;
    this.modeSelect.value = this.heightMode;
    this.strengthInput.value = String(this.strength);
    this.targetInput.value = String(this.heightTarget);
    const setting = this.heightMode === "set";
    this.targetInput.hidden = !setting;
    this.strengthInput.hidden = setting;
    this.strengthLabel.textContent = setting ? "Height" : this.heightMode === "raise" || this.heightMode === "lower" ? "Levels" : "Strength %";
    this.riverInput.value = String(this.riverWidth);
    this.sizeInput.value = String(this.size);
    this.densityInput.value = String(this.density);
    this.spacingInput.value = String(this.spacing);
    this.showTool();
    this.renderer?.requestDraw();
  }

  showUndo() {
    this.undoButton.disabled = !this.undo.canUndo;
    this.redoButton.disabled = !this.undo.canRedo;
  }

  // The library's terrains and stamps in their two lists.
  fillLists() {
    const terrains = this.library.terrains;
    const option = (item) => h("option", { value: item.id }, item.name);
    const groups = (items, builtinLabel) => {
      const builtin = items.filter((item) => item.builtin), own = items.filter((item) => !item.builtin);
      return [h("optgroup", { label: builtinLabel }, builtin.map(option)), own.length ? h("optgroup", { label: "This world's" }, own.map(option)) : null];
    };
    this.terrainSelect.replaceChildren(...groups(terrains, "Built-in").filter(Boolean));
    if (!this.library.terrain(this.terrainId)) this.terrainId = terrains[0]?.id || "";
    this.terrainSelect.value = this.terrainId;
    this.showSwatch();
    const stamps = this.library.stamps;
    const byGroup = new Map();
    for (const stamp of stamps.filter((s) => s.builtin)) {
      if (!byGroup.has(stamp.group)) byGroup.set(stamp.group, []);
      byGroup.get(stamp.group).push(stamp);
    }
    const own = stamps.filter((s) => !s.builtin);
    this.stampSelect.replaceChildren(...[...byGroup].map(([label, items]) => h("optgroup", { label }, items.map(option))),
      ...(own.length ? [h("optgroup", { label: "This world's" }, own.map(option))] : []));
    if (!this.library.stamp(this.stampId)) this.stampId = stamps[0]?.id || "";
    this.stampSelect.value = this.stampId;
  }

  showSwatch() {
    const terrain = this.library.terrain(this.terrainId);
    this.swatch.style.background = terrain ? rampBackground(terrain.ramp) : "none";
  }

  // --- territories ---

  get territories() { return this.view.doc?.data.territories || []; }

  territoryName(number) {
    const territory = this.territories.find((t) => t.id === number);
    const card = territory?.card_id ? this.view.ctx.store.getDoc("card", territory.card_id) : null;
    return card ? card.title : `Territory ${number}`;
  }

  territoryRgb(number) {
    return territoryColour(number, this.territories.find((t) => t.id === number)?.color);
  }

  fillTerritories() {
    const list = this.territories;
    if (!list.some((t) => t.id === this.territoryId)) this.territoryId = list[0]?.id || 0;
    this.territorySelect.replaceChildren(...(list.length
      ? list.map((t) => h("option", { value: String(t.id) }, this.territoryName(t.id)))
      : [h("option", { value: "0" }, "No territories yet")]));
    this.territorySelect.value = String(this.territoryId);
    this.territorySelect.disabled = !list.length;
    const [r, g, b] = this.territoryRgb(this.territoryId || 1);
    this.territorySwatch.style.background = this.territoryId ? `rgb(${r}, ${g}, ${b})` : "none";
  }

  setPaint(id) {
    if (this.paint === id) return;
    this.paint = id;
    this.showTool();
    this.remember();
    if (id === "territory") this.view.setPolitical(true);
    announce(id === "territory" ? `Painting territory. ${this.view.timeline.editingText()}` : "Painting terrain.");
  }

  setTerritory(number) {
    if (!this.territories.some((t) => t.id === number)) return;
    this.territoryId = number;
    this.fillTerritories();
    this.remember();
  }

  openTerritoryMenu() {
    const has = this.territories.some((t) => t.id === this.territoryId);
    const name = has ? this.territoryName(this.territoryId) : "";
    openMenu(this.territoryMenu, [
      { label: "New territory", icon: "plus", disabled: !this.view.editing, onSelect: () => this.putTerritory({}) },
      { label: has ? `Edit “${name}”…` : "Edit territory…", icon: "pen", disabled: !has || !this.view.editing, onSelect: () => this.editTerritory() },
    ], { label: "Territories" });
  }

  // Add a territory (no id) or change one; the map's table is the server's.
  async putTerritory(change) {
    try {
      const answer = await api.post(`${this.view.url}/territories`, change);
      this.view.doc = answer.document;
      this.view.ctx.store.setDocument(answer.document, this.view);
      this.territoryId = answer.id;
      this.fillTerritories();
      this.remember();
      this.view.territoriesChanged();
      if (change.id == null) announce(`Added ${this.territoryName(answer.id)}. Painting with it.`);
    } catch (error) {
      this.view.ctx.notify(`Couldn't change the territories. ${error.message}`);
    }
  }

  // A territory's card and colour, in one dialog.
  async editTerritory() {
    const number = this.territoryId;
    const territory = this.territories.find((t) => t.id === number);
    if (!territory) return;
    const store = this.view.ctx.store;
    const [r, g, b] = this.territoryRgb(number);
    const colour = h("input", { type: "color", name: "color", class: "map-colour",
      value: territory.color || `#${[r, g, b].map((v) => v.toString(16).padStart(2, "0")).join("")}` });
    const cardId = h("input", { type: "hidden", name: "card_id", value: territory.card_id || "" });
    const linked = h("p", { class: "form-hint" });
    const unlink = h("button", { type: "button", class: "button ghost small" }, "Unlink");
    const showLinked = () => {
      const doc = cardId.value ? store.getDoc("card", cardId.value) : null;
      linked.textContent = doc ? `Linked to ${doc.title}.` : cardId.value ? "Linked to a card that's gone." : "Not linked to a card.";
      unlink.hidden = !cardId.value;
    };
    unlink.addEventListener("click", () => { cardId.value = ""; showLinked(); });
    const combo = cardCombobox(this.view.ctx, { label: "Link to a card", onPick: (doc) => { cardId.value = doc.id; showLinked(); } });
    showLinked();
    await formDialog({
      title: `Territory ${number}`, submitLabel: "Save",
      fields: [
        { control: h("div", { class: "form-field" }, h("span", { class: "form-label" }, "Card"), linked, h("div", { class: "map-link-row" }, combo.el, unlink), cardId) },
        { control: h("div", { class: "form-field" }, h("label", {}, "Colour ", colour)) },
      ],
      onSubmit: ({ color, card_id: card }) => this.putTerritory({ id: number, color, card_id: card }),
    });
  }

  // Whether territory can be painted now; says why not when it can't.
  politicalAllowed() {
    const political = this.view.political;
    if (!political?.ready) {
      announce("The map's territories are still loading.");
      return false;
    }
    if (!political.target) {
      this.view.ctx.notify("Territories change only at a keyframe. Move the timeline onto one, or add a keyframe at this date.",
        { action: "Add keyframe here", run: () => this.view.timeline.addKeyframeHere() });
      return false;
    }
    if (!this.territories.length && this.tool !== "eraser" && this.tool !== "picker") {
      this.view.ctx.notify("This map has no territories yet.", { action: "New territory", run: () => this.putTerritory({}) });
      return false;
    }
    return true;
  }

  // --- choosing ---

  setTool(id) {
    if (this.tool === id) return;
    this.commitFloating();
    this.finishRiver();
    if (PLACES.has(this.tool)) this.placing.leaveTool();
    if (id !== "picker") this.beforePicker = null;
    this.tool = id;
    this.showTool();
    this.remember();
    this.renderer?.requestDraw();
    const tool = TOOLS.find((t) => t.id === id);
    announce(`${tool.label}. ${tool.hint}`);
  }

  setSize(size) {
    this.size = Math.max(1, Math.min(MAX_BRUSH, Math.round(size) || 1));
    this.showOptions();
    this.remember();
  }

  setTarget(value) {
    this.heightTarget = Math.max(0, Math.min(255, Math.round(value) || 0));
    this.showOptions();
    this.remember();
  }

  setRiverWidth(width) {
    this.riverWidth = Math.max(1, Math.min(MAX_RIVER_WIDTH, Math.round(width) || 1));
    this.showOptions();
    this.remember();
  }

  setTerrain(id) {
    if (!this.library.terrain(id)) return;
    this.terrainId = id;
    this.terrainSelect.value = id;
    this.showSwatch();
    this.remember();
  }

  // The number cells of a terrain hold on this map. A terrain the map hasn't used
  // yet joins its table first (the server's; the table only ever grows).
  // The value the painting tools put in cells now, and in which plane.
  get plane() {
    return this.paint === "territory" ? "territory" : "terrain";
  }

  paintValue() {
    return this.paint === "territory" ? Promise.resolve(this.territoryId) : this.valueOf(this.terrainId);
  }

  async valueOf(terrainId) {
    const at = this.table.indexOf(terrainId);
    if (at >= 0) return at + 1;
    const doc = await api.post(`${this.view.url}/terrains`, { terrain: terrainId });
    this.view.doc = doc;
    this.view.ctx.store.setDocument(doc, this.view);
    // An entry added at the end: nothing drawn so far changes, so no tile is made again.
    this.renderer.style = this.view.compileStyle();
    return this.table.indexOf(terrainId) + 1;
  }

  // --- library menus ---

  openTerrainMenu() {
    const terrain = this.library.terrain(this.terrainId);
    const own = terrain && !terrain.builtin;
    openMenu(this.terrainMenu, [
      { label: "New terrain…", icon: "plus", onSelect: () => this.newTerrain() },
      { label: own ? `Edit “${terrain.name}”…` : "Edit terrain… (built-in terrains can't be changed)", icon: "pen", disabled: !own, onSelect: () => this.editTerrain(terrain) },
      { label: own ? `Delete “${terrain.name}”…` : "Delete terrain…", icon: "trash", danger: true, disabled: !own, onSelect: () => this.deleteTerrain(terrain) },
    ], { label: "Terrains" });
  }

  async newTerrain() {
    const terrain = await terrainDialog(this.library);
    if (terrain) this.setTerrain(terrain.id);
  }

  async editTerrain(terrain) {
    await terrainDialog(this.library, terrain);
  }

  async deleteTerrain(terrain) {
    const sure = await confirmDialog({ title: "Delete terrain?", message: `“${terrain.name}” is removed from this world's terrains. A terrain a map uses can't be deleted.`, confirmLabel: "Delete terrain" });
    if (!sure) return;
    try {
      await this.library.deleteTerrain(terrain.id);
      announce(`Deleted the terrain ${terrain.name}.`);
    } catch (error) {
      this.view.ctx.notify(`Couldn't delete the terrain. ${error.message}`);
    }
  }

  openStampMenu() {
    const stamp = this.library.stamp(this.stampId);
    const own = stamp && !stamp.builtin;
    openMenu(this.stampMenu, [
      { label: "Upload a stamp…", icon: "upload", onSelect: () => this.uploadStamp() },
      { label: own ? `Rename “${stamp.name}”…` : "Rename stamp… (built-in stamps can't be changed)", icon: "pen", disabled: !own, onSelect: () => this.renameStamp(stamp) },
      { label: own ? `Delete “${stamp.name}”…` : "Delete stamp…", icon: "trash", danger: true, disabled: !own, onSelect: () => this.deleteStamp(stamp) },
    ], { label: "Stamps" });
  }

  async uploadStamp() {
    const stamp = await stampDialog(this.library);
    if (stamp) {
      this.stampId = stamp.id;
      this.stampSelect.value = stamp.id;
      this.remember();
    }
  }

  async renameStamp(stamp) {
    await formDialog({
      title: "Rename stamp", submitLabel: "Rename",
      fields: [{ name: "name", label: "Name", required: true, value: stamp.name }],
      onSubmit: ({ name }) => this.library.renameStamp(stamp.id, name),
    });
  }

  async deleteStamp(stamp) {
    const sure = await confirmDialog({ title: "Delete stamp?", message: `“${stamp.name}” is removed from this world's stamps. A stamp placed on a map can't be deleted.`, confirmLabel: "Delete stamp" });
    if (!sure) return;
    try {
      await this.library.deleteStamp(stamp.id);
    } catch (error) {
      this.view.ctx.notify(`Couldn't delete the stamp. ${error.message}`);
    }
  }

  libraryChanged(what) {
    this.fillLists();
    if (!this.renderer) return;
    if (what === "terrains") this.renderer.setStyle(this.view.compileStyle());   // colours may have changed: everything is drawn again
    else if (what === "stamps") this.view.stamps?.refresh();
    else this.placing.render();   // pin icons, travel modes
    this.renderer.requestDraw();
  }

  // --- the pointer ---

  // Whether a press of the main button is the tool's (not a pan).
  wants(event) {
    if (!this.view.editing || this.tool === "move" || this.view.spaceHeld || !this.view.loaded) return false;
    return true;
  }

  cellOf(event) {
    const [px, py] = this.view.pixelOf(event);
    const cell = this.renderer.cellAt(px, py);
    return { x: Math.floor(cell.x), y: Math.floor(cell.y) };
  }

  down(event) {
    const cell = this.cellOf(event);
    const tool = this.tool;
    this.hover = cell;
    if (ON_PLANE.has(tool) && this.paint === "territory" && tool !== "picker" && !this.politicalAllowed()) return;
    if (tool === "picker") return this.pick(cell);
    if (tool === "fill") return this.fill(cell);
    if (tool === "select") return this.selectDown(cell, event);
    if (tool === "stamp") return this.stampDown(cell, event);
    if (tool === "river") return this.riverDown(cell, event);
    if (PLACES.has(tool)) return this.placing.down(event);
    if (tool === "height" && event.altKey) return this.pickHeight(cell);
    if (STROKES.has(tool) && this.view.reloads.size) return;
    const stroke = this.stroke = { tool, from: cell, to: cell, path: [], box: null, waiting: null };
    if (STROKES.has(tool)) {
      const from = event.shiftKey && this.lastPoint ? this.lastPoint : cell;
      if (tool === "height") {
        stroke.done = new Set();   // cells this stroke has changed: each only once
        stroke.target = this.model.get("elevation", from.x, from.y);
      }
      // To where the pointer is by then: a terrain's first use waits for a request.
      this.begin(tool === "brush" ? this.paintValue() : Promise.resolve(0), () => this.paintTo(from, stroke.to));
    }
    this.renderer.requestDraw();
  }

  move(event) {
    this.placing.move(event);
    const events = event.getCoalescedEvents?.() || [event];
    const stroke = this.stroke;
    for (const each of events.length ? events : [event]) {
      const cell = this.cellOf(each);
      this.hover = cell;
      if (!stroke) continue;
      if (STROKES.has(stroke.tool)) {
        if (cell.x !== stroke.to.x || cell.y !== stroke.to.y) this.paintTo(stroke.to, cell);
      } else if (stroke.tool === "select") this.selectMove(cell);
      else if (stroke.tool === "stamp") this.stampMove(cell, each);
      stroke.to = cell;
    }
    if (stroke) {
      this.flushTouched();
      clearTimeout(this.saveTimer);   // still painting: the idle wait starts when the stroke ends
    }
    this.renderer.requestDraw();
  }

  up() {
    if (PLACES.has(this.tool)) this.placing.up();
    const stroke = this.stroke;
    if (!stroke) return;
    if (stroke.tool === "line" || stroke.tool === "rect" || stroke.tool === "ellipse") {
      this.begin(this.paintValue(), () => this.shapeCells(stroke).forEach(([x, y, x1]) => {
        if (x1 === undefined) this.tip(x, y);
        else this.row(y, x, x1);
      }), { finish: true });
      this.stroke = null;
      return;
    }
    if (stroke.tool === "select") return this.selectUp();
    if (stroke.tool === "stamp") return this.stampUp();
    if (stroke.waiting) stroke.waiting.then(() => this.endStroke(stroke));
    else this.endStroke(stroke);
    this.stroke = null;
  }

  leave() {
    this.hover = null;
    this.renderer?.requestDraw();
  }

  // Start recording a change once the value to paint with is known (adding a
  // terrain to the map's table takes a request the first time).
  begin(valuePromise, run, { finish = false } = {}) {
    const stroke = this.stroke || { tool: this.tool, path: [], box: null };
    stroke.plane = stroke.tool === "height" ? "elevation" : this.plane;
    const start = (value) => {
      if (!this.model || !this.view.editing) return;
      stroke.value = value;
      this.model.recorder ??= new Recorder(this.model);
      this.recordCopies(stroke.plane);
      this.active = stroke;
      run();
      this.flushTouched();
      if (finish) this.endStroke(stroke);
    };
    stroke.waiting = valuePromise.then(start, (error) => {
      this.view.ctx.notify(`Couldn't use that terrain. ${error.message}`);
      this.model.recorder = null;
    });
  }

  // Cells in a box changed: the drawing catches up in the next frame.
  touch(x0, y0, x1, y1) {
    const box = this.touched;
    this.touched = box ? { x0: Math.min(box.x0, x0), y0: Math.min(box.y0, y0), x1: Math.max(box.x1, x1), y1: Math.max(box.y1, y1) } : { x0, y0, x1, y1 };
  }

  flushTouched() {
    const box = this.touched;
    if (!box) return;
    this.touched = null;
    this.renderer.touchCells(box.x0, box.y0, box.x1 - box.x0 + 1, box.y1 - box.y0 + 1);
    this.changed();
  }

  value() {
    return this.active?.value ?? 0;
  }

  row(y, x0, x1) {
    if (this.model.fillRow(this.active?.plane || "terrain", y, x0, x1, this.value())) this.touch(x0, y, x1, y);
  }

  // A change to territory is filed under where it was made (the base or a
  // keyframe), with the chunks the keyframe copied for it, so undo can go
  // back there and give them back.
  recordCopies(plane) {
    const political = this.view.political;
    if (plane === "territory" && political && !political.copied) {
      political.copied = new Set();
      this.politicalStep = { target: political.target };
    }
  }

  finishCopies(step) {
    const political = this.view.political;
    if (!this.politicalStep || !political) return step;
    step.political = { ...this.politicalStep, copied: political.copied || new Set() };
    political.copied = null;
    this.politicalStep = null;
    return step;
  }

  // The brush's tip with its middle on a cell.
  tip(x, y) {
    for (const span of tipSpans(this.size, this.round)) this.row(y + span.dy, x + span.x0, x + span.x1);
  }

  // The height brush's tip on a cell: each cell under it that this stroke
  // hasn't changed yet (map/elevation.js).
  heightTip(x, y) {
    const { model } = this, stroke = this.active, recorder = model.recorder;
    const read = (cx, cy) => recorder.valueBefore("elevation", cx, cy);
    const options = { strength: this.strength, value: this.heightTarget, target: stroke.target };
    for (const span of tipSpans(this.size, this.round)) {
      const cy = y + span.dy;
      if (cy < 0 || cy >= model.height) continue;
      for (let cx = Math.max(0, x + span.x0); cx <= Math.min(model.width - 1, x + span.x1); cx += 1) {
        const at = cy * model.stride + cx;
        if (stroke.done.has(at)) continue;
        stroke.done.add(at);
        const before = read(cx, cy);
        const mean = this.heightMode === "smooth" ? meanAround(read, cx, cy, model.width, model.height) : before;
        if (model.set("elevation", cx, cy, heightValue(this.heightMode, before, { ...options, mean }))) this.touch(cx, cy, cx, cy);
      }
    }
  }

  pickHeight({ x, y }) {
    if (!this.model.inside(x, y)) return;
    this.setTarget(this.model.get("elevation", x, y));
    announce(`Height ${this.heightTarget}. "Set to" paints this height.`);
  }

  // A brush stroke from one cell to the next.
  paintTo(from, to) {
    const stroke = this.active;
    if (!stroke) return;
    const cells = lineCells(from.x, from.y, to.x, to.y);
    const height = stroke.tool === "height";
    for (const [x, y] of cells) {
      const last = stroke.path[stroke.path.length - 1];
      if (last && last[0] === x && last[1] === y) continue;
      if (height) {
        this.heightTip(x, y);
        stroke.path.push([x, y]);
        if (stroke.path.length > 3) stroke.path.shift();
        continue;
      }
      if (this.size === 1 && this.perfect && stroke.path.length >= 2 && isCorner(stroke.path[stroke.path.length - 2], last, [x, y])) {
        // The corner of an L: put back what it held before the stroke.
        const [cx, cy] = stroke.path.pop();
        this.model.set(stroke.plane, cx, cy, this.model.recorder.valueBefore(stroke.plane, cx, cy));
        this.touch(cx, cy, cx, cy);
      }
      this.tip(x, y);
      stroke.path.push([x, y]);
      if (stroke.path.length > 3) stroke.path.shift();
    }
    this.lastPoint = to;
  }

  // The cells a line, rectangle or ellipse covers: [x, y] where the tip goes,
  // or [x0, y, x1] for a row of a filled shape.
  shapeCells({ tool, from, to }) {
    let { x: bx, y: by } = to;
    if (tool !== "line" && this.shiftHeld) {
      const side = Math.max(Math.abs(bx - from.x), Math.abs(by - from.y));
      bx = from.x + Math.sign(bx - from.x || 1) * side;
      by = from.y + Math.sign(by - from.y || 1) * side;
    }
    if (tool === "line") return lineCells(from.x, from.y, bx, by);
    const spans = (tool === "rect" ? rectSpans : ellipseSpans)(from.x, from.y, bx, by, this.filled);
    if (this.filled || this.size === 1) return spans.map(({ y, x0, x1 }) => [x0, y, x1]);
    return spans.flatMap(({ y, x0, x1 }) => Array.from({ length: x1 - x0 + 1 }, (_, i) => [x0 + i, y]));
  }

  endStroke(stroke) {
    const recorder = this.model?.recorder;
    if (!recorder || this.active !== stroke) return;
    this.model.recorder = null;
    this.active = null;
    const changes = recorder.finish();
    const step = this.finishCopies({ kind: "cells", changes, bytes: changesBytes(changes) });
    if (changes.length || step.political?.copied.size) this.push(step);
    this.saveSoon();
  }

  // --- fill, eyedropper ---

  async fill({ x, y }) {
    if (!this.model.inside(x, y) || this.filling) return;
    this.filling = true;
    this.view.surface.classList.add("is-busy");
    try {
      const value = await this.paintValue();
      const name = this.plane;
      if (this.model.get(name, x, y) === value) return;
      const { model } = this;
      const plane = model.plane(name).slice();
      const { spans } = await fillWorkers().run({ plane, stride: model.stride, width: model.width, height: model.height, x, y }, { transfer: [plane.buffer] });
      if (!this.view.editing || model !== this.model) return;
      if (name === "territory" && !this.view.political?.target) return;   // the date moved while it filled
      model.recorder = new Recorder(model);
      this.recordCopies(name);
      let x0 = Infinity, y0 = Infinity, x1 = -1, y1 = -1;
      for (let i = 0; i < spans.length; i += 3) {
        model.fillRow(name, spans[i], spans[i + 1], spans[i + 2], value);
        y0 = Math.min(y0, spans[i]); y1 = Math.max(y1, spans[i]);
        x0 = Math.min(x0, spans[i + 1]); x1 = Math.max(x1, spans[i + 2]);
      }
      const changes = model.recorder.finish();
      model.recorder = null;
      const step = this.finishCopies({ kind: "cells", changes, bytes: changesBytes(changes) });
      if (!changes.length) return;
      this.renderer.touchCells(x0, y0, x1 - x0 + 1, y1 - y0 + 1);
      this.push(step);
      this.changed();
      this.saveSoon();
      this.lastFill = spans.length / 3;
    } catch (error) {
      this.view.ctx.notify(`Couldn't fill. ${error.message}`);
    } finally {
      this.filling = false;
      this.view.surface.classList.remove("is-busy");
    }
  }

  pick({ x, y }) {
    if (this.paint === "territory") return this.pickTerritory({ x, y });
    const value = this.model.get("terrain", x, y);
    const id = value ? this.table[value - 1] : "";
    const back = this.beforePicker || "brush";
    if (!value) {
      announce("That cell is unpainted. The eraser is chosen.");
      this.setTool("eraser");
      return;
    }
    const terrain = this.library.terrain(id);
    if (!terrain) {
      announce("That cell's terrain isn't in this world's library any more.");
      return;
    }
    this.setTerrain(id);
    this.setTool(back === "eraser" || back === "picker" ? "brush" : back);
    announce(`Painting with ${terrain.name}.`);
  }

  pickTerritory({ x, y }) {
    const value = this.model.get("territory", x, y);
    const back = this.beforePicker || "brush";
    if (!value) {
      announce("That cell has no territory. The eraser is chosen.");
      this.setTool("eraser");
      return;
    }
    if (!this.territories.some((t) => t.id === value)) {
      announce(`That cell holds territory ${value}, which isn't in this map's table.`);
      return;
    }
    this.setTerritory(value);
    this.setTool(back === "eraser" || back === "picker" ? "brush" : back);
    announce(`Painting with ${this.territoryName(value)}.`);
  }

  // --- selection ---

  inside(rect, { x, y }) {
    return rect && x >= rect.x && y >= rect.y && x < rect.x + rect.w && y < rect.y + rect.h;
  }

  selectDown(cell) {
    this.stroke = { tool: "select", from: cell, to: cell };
    if (this.floating && this.inside(this.floating, cell)) {
      this.stroke.drag = { dx: cell.x - this.floating.x, dy: cell.y - this.floating.y };
    } else if (!this.floating && this.inside(this.selection, cell)) {
      this.lift();
      this.stroke.drag = { dx: cell.x - this.floating.x, dy: cell.y - this.floating.y };
    } else {
      this.commitFloating();
      this.selection = null;
    }
  }

  selectMove(cell) {
    const { stroke } = this;
    if (stroke.drag) {
      this.floating.x = cell.x - stroke.drag.dx;
      this.floating.y = cell.y - stroke.drag.dy;
    } else {
      const x = Math.min(stroke.from.x, cell.x), y = Math.min(stroke.from.y, cell.y);
      this.selection = this.clip({ x, y, w: Math.abs(cell.x - stroke.from.x) + 1, h: Math.abs(cell.y - stroke.from.y) + 1 });
    }
  }

  selectUp() {
    const { stroke } = this;
    this.stroke = null;
    if (stroke.drag) return;
    if (stroke.from.x === stroke.to.x && stroke.from.y === stroke.to.y) this.selection = null;
    if (this.selection) announce(`Selected ${this.selection.w} by ${this.selection.h} cells.`);
    this.renderer.requestDraw();
  }

  clip(rect) {
    const x0 = Math.max(0, rect.x), y0 = Math.max(0, rect.y);
    const x1 = Math.min(this.model.width, rect.x + rect.w), y1 = Math.min(this.model.height, rect.y + rect.h);
    return x1 > x0 && y1 > y0 ? { x: x0, y: y0, w: x1 - x0, h: y1 - y0 } : null;
  }

  // The selected cells, as planes of their own.
  grab(rect) {
    return {
      x: rect.x, y: rect.y, w: rect.w, h: rect.h,
      terrain: this.model.window("terrain", rect.x, rect.y, rect.w, rect.h),
      elevation: this.model.window("elevation", rect.x, rect.y, rect.w, rect.h, this.model.defaultElevation),
    };
  }

  // Pick the selection up to move it: its place becomes unpainted.
  lift() {
    const rect = this.selection;
    this.model.recorder = new Recorder(this.model);
    this.floating = { ...this.grab(rect), lifted: true };
    for (let y = rect.y; y < rect.y + rect.h; y += 1) {
      this.model.fillRow("terrain", y, rect.x, rect.x + rect.w - 1, 0);
      this.model.fillRow("elevation", y, rect.x, rect.x + rect.w - 1, this.model.defaultElevation);
    }
    this.renderer.touchCells(rect.x, rect.y, rect.w, rect.h);
    this.preview(this.floating);
  }

  // A picture of floating cells, drawn by the map's own rules, for the preview.
  preview(floating) {
    const { w, h: height } = floating;
    const m = this.renderer.style.margin || 1, stride = w + 2 * m;   // the cells round it read as unpainted
    const cells = new Uint8Array(stride * (height + 2 * m));
    const elevation = new Uint8Array(stride * (height + 2 * m));
    for (let row = -m; row < height + m; row += 1) {
      const from = Math.max(0, Math.min(height - 1, row)) * w, to = (row + m) * stride;
      if (row >= 0 && row < height) cells.set(floating.terrain.subarray(from, from + w), to + m);
      elevation.set(floating.elevation.subarray(from, from + w), to + m);   // the edge goes on level outside
      elevation.fill(floating.elevation[from], to, to + m);
      elevation.fill(floating.elevation[from + w - 1], to + m + w, to + stride);
    }
    const pixels = renderRect(cells, w, height, floating.x, floating.y, 0, this.renderer.style, { elevation });
    const canvas = new OffscreenCanvas(w, height);
    canvas.getContext("2d").putImageData(new ImageData(new Uint8ClampedArray(pixels.buffer), w, height), 0, 0);
    floating.image = canvas;
  }

  // Put floating cells down where they are now: one step of undo with the lift.
  commitFloating() {
    const floating = this.floating;
    if (!floating || !this.model) return;
    this.floating = null;
    this.model.recorder ??= new Recorder(this.model);
    const { model } = this;
    for (let row = 0; row < floating.h; row += 1) {
      for (let col = 0; col < floating.w; col += 1) {
        const x = floating.x + col, y = floating.y + row, at = row * floating.w + col;
        model.set("terrain", x, y, floating.terrain[at]);
        model.set("elevation", x, y, floating.elevation[at]);
      }
    }
    const changes = model.recorder.finish();
    model.recorder = null;
    this.selection = this.clip(floating);
    this.renderer.touchCells(floating.x, floating.y, floating.w, floating.h);
    if (changes.length) {
      this.push({ kind: "cells", changes, bytes: changesBytes(changes) });
      this.changed();
      this.saveSoon();
    }
    this.renderer.requestDraw();
  }

  cancelFloating() {
    const floating = this.floating;
    if (!floating) return false;
    this.floating = null;
    if (floating.lifted && this.model.recorder) {
      const changes = this.model.recorder.finish();
      this.model.recorder = null;
      applyChanges(this.model, changes, false);
      this.renderer.touchCells(floating.x, floating.y, floating.w, floating.h);
    }
    this.renderer.requestDraw();
    return true;
  }

  copy() {
    const rect = this.floating || this.selection;
    if (!rect) return announce("Nothing is selected.");
    const cells = this.floating || this.grab(rect);
    clipboard = { w: cells.w, h: cells.h, terrain: cells.terrain.slice(), elevation: cells.elevation.slice(), ids: [null, ...this.table], at: Date.now() };
    if (cells.w * cells.h <= CLIPBOARD_STORED) {
      try {
        localStorage.setItem(CLIPBOARD, JSON.stringify({ ...clipboard, terrain: toBase64(clipboard.terrain), elevation: toBase64(clipboard.elevation) }));
      } catch {
        // Too big for this browser's storage: it can still be pasted in this window.
      }
    }
    announce(`Copied ${cells.w} by ${cells.h} cells.`);
  }

  cut() {
    if (!this.floating && !this.selection) return announce("Nothing is selected.");
    this.copy();
    if (this.floating) {
      this.floating = null;
      if (this.model.recorder) this.commitFloating();   // the lifted place stays unpainted
    } else this.eraseSelection();
  }

  // The newest of what was copied here and in another window.
  clipboardNow() {
    let stored = null;
    try {
      const raw = JSON.parse(localStorage.getItem(CLIPBOARD) || "null");
      if (raw) stored = { ...raw, terrain: fromBase64(raw.terrain), elevation: fromBase64(raw.elevation) };
    } catch {
      stored = null;
    }
    return !clipboard || (stored && stored.at > clipboard.at) ? stored : clipboard;
  }

  // Paste as floating cells, at the selection's corner or the top left of the view.
  async paste() {
    const copied = this.clipboardNow();
    if (!copied) return announce("Nothing has been copied.");
    this.commitFloating();
    // The copy's terrain numbers belong to the map it came from: each becomes
    // this map's number for the same terrain.
    const values = new Uint8Array(256);
    let unknown = 0;
    for (const value of new Set(copied.terrain)) {
      if (!value) continue;
      const id = copied.ids[value];
      if (id && this.library.terrain(id)) values[value] = await this.valueOf(id);
      else unknown += 1;
    }
    const terrain = copied.terrain.map((value) => values[value]);
    const at = this.selection || (() => {
      const cell = this.renderer.cellAt(0, 0);
      return { x: Math.max(0, Math.ceil(cell.x)), y: Math.max(0, Math.ceil(cell.y)) };
    })();
    this.floating = { x: at.x, y: at.y, w: copied.w, h: copied.h, terrain, elevation: copied.elevation, lifted: false };
    this.preview(this.floating);
    this.setTool("select");
    this.renderer.requestDraw();
    announce(`Pasted ${copied.w} by ${copied.h} cells. Drag to place them; Enter puts them down, Escape cancels.`
      + (unknown ? " Some of their terrains aren't in this world, so those cells stay unpainted." : ""));
  }

  eraseSelection() {
    if (this.floating) return this.cancelFloating();
    const rect = this.selection;
    if (!rect) return announce("Nothing is selected.");
    this.model.recorder = new Recorder(this.model);
    for (let y = rect.y; y < rect.y + rect.h; y += 1) this.model.fillRow("terrain", y, rect.x, rect.x + rect.w - 1, 0);
    const changes = this.model.recorder.finish();
    this.model.recorder = null;
    this.renderer.touchCells(rect.x, rect.y, rect.w, rect.h);
    if (changes.length) {
      this.push({ kind: "cells", changes, bytes: changesBytes(changes) });
      this.changed();
      this.saveSoon();
    }
  }

  // --- stamps ---

  get stampSize() {
    const stamp = this.library.stamp(this.stampId);
    return stamp ? { width: stamp.width, height: stamp.height } : null;
  }

  // A stamp stands on the cell: centred across it, its foot on it.
  stampAt(cell, size) {
    return { x: cell.x - Math.floor(size.width / 2), y: cell.y - size.height + 1 };
  }

  stampDown(cell, event) {
    if (!this.stampSize && !event.altKey) return;
    this.stroke = { tool: "stamp", from: cell, to: cell, erase: event.altKey, added: [], removed: [] };
    this.stampMove(cell, event);
  }

  stampMove(cell) {
    const { stroke } = this;
    const layer = this.view.stamps;
    if (!stroke || !layer) return;
    if (stroke.erase) {
      const found = this.scatter ? layer.inRect(...this.tipBox(cell)) : layer.at(cell.x, cell.y).slice(0, 1);
      const gone = layer.remove(found.map((instance) => instance.id));
      stroke.removed.push(...gone);
      for (const instance of gone) this.stampOut(instance, false);
      return;
    }
    const size = this.stampSize;
    if (!this.scatter) {
      if (stroke.placed) return;
      stroke.placed = true;
      const flip = this.flip && Math.random() < 0.5;
      this.placeStamps(stroke, [{ id: newId("st"), stamp: this.stampId, ...this.stampAt(cell, size), flip }]);
      return;
    }
    // Scatter: one place per square of `spacing` cells under the brush, the
    // same every time, so going over an area again adds nothing.
    const [x0, y0, w, h] = this.tipBox(cell);
    const spacing = this.spacing, density = this.density / 100;
    const seed = (this.view.doc.data.seed ^ stringHash(this.stampId)) >>> 0;
    const key = stringHash(`${this.stampId}:${spacing}`).toString(36);
    const fresh = [];
    for (let gy = Math.floor(y0 / spacing); gy <= Math.floor((y0 + h - 1) / spacing); gy += 1) {
      for (let gx = Math.floor(x0 / spacing); gx <= Math.floor((x0 + w - 1) / spacing); gx += 1) {
        const spot = scatterAt(gx, gy, spacing, density, seed);
        if (!spot || !this.inTip(cell, spot) || !this.model.inside(spot.x, spot.y)) continue;
        const id = `sc-${key}-${gx}-${gy}`;
        if (layer.byId.has(id)) continue;
        fresh.push({ id, stamp: this.stampId, ...this.stampAt(spot, size), flip: this.flip && spot.flip });
      }
    }
    this.placeStamps(stroke, fresh);
  }

  placeStamps(stroke, instances) {
    if (!instances.length) return;
    this.view.stamps.add(instances);
    stroke.added.push(...instances);
    for (const instance of instances) this.stampOut(instance, true);
  }

  // The brush's box around a cell: [x, y, width, height].
  tipBox(cell) {
    const lead = Math.floor(this.size / 2);
    return [cell.x - lead, cell.y - lead, this.size, this.size];
  }

  inTip(cell, spot) {
    const dy = spot.y - cell.y, dx = spot.x - cell.x;
    return tipSpans(this.size, this.round).some((span) => span.dy === dy && dx >= span.x0 && dx <= span.x1);
  }

  stampUp() {
    const { stroke } = this;
    this.stroke = null;
    if (stroke.added.length || stroke.removed.length) {
      this.push({ kind: "stamps", added: stroke.added, removed: stroke.removed, bytes: (stroke.added.length + stroke.removed.length) * 120 });
      this.changed();
      this.saveSoon();
    }
  }

  // --- rivers ---

  riverDown(cell, event) {
    if (event.altKey) return this.removeRiverAt(cell);
    if (this.trace) return this.traceFrom(cell);
    const now = performance.now(), draft = this.riverDraft;
    if (!draft) {
      this.riverDraft = { points: [[cell.x, cell.y]], at: now };
      announce("River started. Click to add points; double-click or Enter finishes.");
    } else {
      const [lx, ly] = draft.points[draft.points.length - 1];
      if (lx === cell.x && ly === cell.y) {
        if (now - draft.at < DOUBLE_CLICK) this.finishRiver({ say: true });
        return;
      }
      draft.points.push([cell.x, cell.y]);
      draft.at = now;
    }
    this.renderer.requestDraw();
  }

  dropDraft() {
    if (!this.riverDraft) return false;
    this.riverDraft = null;
    this.renderer?.requestDraw();
    return true;
  }

  // The river being drawn becomes a river (two points at least).
  finishRiver({ say = false } = {}) {
    const draft = this.riverDraft;
    if (!draft) return;
    this.riverDraft = null;
    if (draft.points.length < 2) {
      if (say) announce("A river needs two points at least.");
      this.renderer?.requestDraw();
      return;
    }
    this.addRiver(draft.points);
    if (say) announce(`River drawn through ${draft.points.length} points.`);
  }

  addRiver(points) {
    const river = { id: newId("rv"), points, width: this.riverWidth };
    this.changeRivers([river], []);
    this.push({ kind: "rivers", added: [river], removed: [], bytes: points.length * 16 + 120 });
    return river;
  }

  removeRiverAt({ x, y }) {
    const river = riverAt(this.view.rivers, x, y);
    if (!river) return announce("There's no river on that cell.");
    this.changeRivers([], [river]);
    this.push({ kind: "rivers", added: [], removed: [river], bytes: river.points.length * 16 + 120 });
    announce("River taken away.");
  }

  changeRivers(added, removed) {
    this.view.changeRivers(added, removed);
    for (const river of removed) this.noteOut("rivers", river, false);
    for (const river of added) this.noteOut("rivers", river, true);
    this.changed();
    this.saveSoon();
  }

  // Find the way down to the water from a cell, in a worker, and draw it as a river.
  async traceFrom({ x, y }) {
    if (!this.model.inside(x, y) || this.tracing) return;
    this.tracing = true;
    this.view.surface.classList.add("is-busy");
    try {
      const { model } = this, style = this.renderer.style;
      const map = {
        terrain: model.terrain.slice(), elevation: model.elevation.slice(), river: model.river ? model.river.slice() : null,
        stride: model.stride, width: model.width, height: model.height,
        water: style.water.slice(0, 256), keep: style.keep.slice(), seaLevel: style.seaLevel,
      };
      const transfer = [map.terrain.buffer, map.elevation.buffer, ...(map.river ? [map.river.buffer] : [])];
      const { path, reason } = await fillWorkers().run({ op: "trace", map, x, y }, { transfer });
      if (!this.view.editing || model !== this.model) return;
      if (!path) {
        announce(reason === "water" ? "That cell is water or on the map's edge already." : "No water was found within reach of that cell.");
        return;
      }
      const points = simplifyPath(path);
      if (points.length > 20_000) return announce("That river would turn too often to keep. Try a shorter stretch.");
      this.addRiver(points);
      announce(`A river ${path.length.toLocaleString()} cells long, down to the water.`);
    } catch (error) {
      this.view.ctx.notify(`Couldn't trace a river. ${error.message}`);
    } finally {
      this.tracing = false;
      this.view.surface.classList.remove("is-busy");
    }
  }

  // Note a stamp to be saved: placed (true) or taken away (false).
  stampOut(instance, placed) {
    this.noteOut("stamps", instance, placed);
  }

  // Note a stamp or river to be saved.
  noteOut(field, item, placed) {
    const { add, remove } = this.out[field];
    if (placed) {
      remove.delete(item.id);
      add.set(item.id, item);
    } else {
      add.delete(item.id);
      remove.add(item.id);
    }
  }

  // --- undo ---

  push(step) {
    this.undo.push(step);
    this.showUndo();
  }

  stepBack() {
    this.commitFloating();
    const step = this.undo.undo();
    if (!step) return announce("Nothing to undo.");
    this.apply(step, false);
    announce(step.kind === "stamps" ? "Undone: stamps." : step.kind === "rivers" ? "Undone: river." : step.label ? `Undone: ${step.label}.` : "Undone.");
  }

  stepForward() {
    const step = this.undo.redo();
    if (!step) return announce("Nothing to redo.");
    this.apply(step, true);
    announce("Redone.");
  }

  apply(step, forward) {
    if (step.kind === "keyframe") {
      this.view.timeline.applyKeyframeStep(step, forward);
    } else if (step.kind === "cells") {
      const political = step.political ? this.view.political : null;
      if (political && political.target !== step.political.target) {
        // Made at another date: the timeline goes back there first.
        if (!this.view.timeline.goToTarget(step.political.target)) {
          announce("That change was made at a keyframe that's gone.");
          return;
        }
      }
      const places = applyChanges(this.model, step.changes, forward);
      if (political && !forward && step.political.copied.size) {
        this.view.territoryChunks(political.uncopy(step.political.target, step.political.copied), { edited: true });
      }
      const xs = places.map((p) => p.x), ys = places.map((p) => p.y);
      if (places.length) this.renderer.touchCells(Math.min(...xs), Math.min(...ys), Math.max(...xs) + 64 - Math.min(...xs), Math.max(...ys) + 64 - Math.min(...ys));
    } else if (step.kind === "layers") {
      this.placing.apply(step, forward);
    } else if (step.kind === "rivers") {
      const on = forward ? step.added : step.removed, off = forward ? step.removed : step.added;
      this.view.changeRivers(on, off);
      for (const river of off) this.noteOut("rivers", river, false);
      for (const river of on) this.noteOut("rivers", river, true);
    } else {
      const layer = this.view.stamps;
      const on = forward ? step.added : step.removed, off = forward ? step.removed : step.added;
      layer.remove(off.map((instance) => instance.id));
      layer.add(on);
      for (const instance of off) this.stampOut(instance, false);
      for (const instance of on) this.stampOut(instance, true);
    }
    this.showUndo();
    this.changed();
    this.saveSoon();
    this.renderer.requestDraw();
  }

  // Another view edits now: steps here would undo over its work.
  forget() {
    this.cancelFloating();
    this.riverDraft = null;
    this.placing.forget();
    this.stroke = null;
    this.active = null;
    if (this.model) this.model.recorder = null;
    this.undo.clear();
    this.showUndo();
  }

  // --- keys ---

  // Returns whether the key was the editor's.
  keydown(event) {
    const key = event.key;
    const altGraph = event.getModifierState?.("AltGraph");
    if (key === "Shift") this.shiftHeld = true;
    if (!this.view.editing) return false;
    // [ and ] need AltGr on some keyboards (it reports Ctrl and Alt): , and . don't.
    if ("[],.".includes(key) && key.length === 1 && (altGraph || (!event.ctrlKey && !event.metaKey && !event.altKey))) {
      const direction = key === "]" || key === "." ? 1 : -1;
      if (this.tool === "river") {
        this.setRiverWidth(this.riverWidth + direction);
        announce(`River ${this.riverWidth} ${this.riverWidth === 1 ? "cell" : "cells"} wide.`);
        return true;
      }
      this.setSize(nextSize(this.size, direction));
      announce(`Brush ${this.size} cells.`);
      return true;
    }
    if ((event.ctrlKey || event.metaKey) && !event.altKey) {
      const lower = key.toLowerCase();
      if (lower === "z" && !event.shiftKey) this.stepBack();
      else if (lower === "y" || (lower === "z" && event.shiftKey)) this.stepForward();
      else if (lower === "c" && (this.selection || this.floating)) this.copy();
      else if (lower === "x" && (this.selection || this.floating)) this.cut();
      else if (lower === "v") this.paste();
      else return false;
      return true;
    }
    if (event.ctrlKey || event.metaKey || event.altKey) return false;
    if (this.riverDraft) {
      if (key === "Escape") {
        this.dropDraft();
        announce("River cancelled.");
        return true;
      }
      if (key === "Enter") {
        this.finishRiver({ say: true });
        return true;
      }
      if (key === "Backspace") {
        this.riverDraft.points.pop();
        if (!this.riverDraft.points.length) this.riverDraft = null;
        this.renderer.requestDraw();
        return true;
      }
    }
    if (this.placing.keydown(event)) return true;
    if (key === "Escape" && (this.floating || this.selection || this.stroke)) {
      if (!this.cancelFloating()) this.selection = null;
      if (this.stroke && !STROKES.has(this.stroke.tool)) this.stroke = null;
      this.renderer.requestDraw();
      return true;
    }
    if (key === "Enter" && this.floating) {
      this.commitFloating();
      return true;
    }
    if ((key === "Delete" || key === "Backspace") && (this.selection || this.floating)) {
      this.eraseSelection();
      return true;
    }
    if (!event.shiftKey && BY_KEY.has(key.toLowerCase())) {
      const tool = BY_KEY.get(key.toLowerCase());
      if (tool === "picker" && this.tool !== "picker") this.beforePicker = this.tool;
      this.setTool(tool);
      return true;
    }
    return false;
  }

  keyup(event) {
    if (event.key === "Shift") this.shiftHeld = false;
  }

  // --- drawing what's in hand (in canvas pixels, over the map) ---

  drawOverlay(ctx) {
    const r = this.renderer, z = r.zoom, { left, top } = r;
    if (!r || !this.view.editing) return;
    const colours = this.view.tokens;
    const at = (x, y) => [left + x * z, top + y * z];
    ctx.save();
    const stroke = this.stroke;
    if (stroke && (stroke.tool === "line" || stroke.tool === "rect" || stroke.tool === "ellipse")) {
      if (this.paint === "territory") {
        const [cr, cg, cb] = this.territoryRgb(this.territoryId || 1);
        ctx.fillStyle = `rgb(${cr}, ${cg}, ${cb})`;
      } else {
        const value = this.table.indexOf(this.terrainId) + 1;
        ctx.fillStyle = value ? cssOf(r.style.flat[value]) : colours.frame;
      }
      ctx.globalAlpha = 0.85;
      const tip = tipSpans(this.size, this.round);
      for (const [x, y, x1] of this.shapeCells(stroke)) {
        if (x1 !== undefined) {
          const [px, py] = at(x, y);
          ctx.fillRect(px, py, (x1 - x + 1) * z, z);
        } else {
          for (const span of tip) {
            const [px, py] = at(x + span.x0, y + span.dy);
            ctx.fillRect(px, py, (span.x1 - span.x0 + 1) * z, z);
          }
        }
      }
    }
    ctx.globalAlpha = 1;
    if (this.floating) {
      const f = this.floating;
      const [px, py] = at(f.x, f.y);
      ctx.imageSmoothingEnabled = false;
      ctx.globalAlpha = 0.9;
      ctx.drawImage(f.image, px, py, f.w * z, f.h * z);
      ctx.globalAlpha = 1;
      this.frame(ctx, px, py, f.w * z, f.h * z, colours);
    } else if (this.selection && this.tool === "select") {
      const s = this.selection;
      const [px, py] = at(s.x, s.y);
      this.frame(ctx, px, py, s.w * z, s.h * z, colours);
    }
    const hover = this.hover;
    if (this.tool === "river" && (this.riverDraft || hover)) {
      // The river being drawn, and on to the pointer, in the river colour.
      const points = [...(this.riverDraft?.points || []), ...(hover ? [[hover.x, hover.y]] : [])];
      ctx.fillStyle = cssOf(r.style.river);
      ctx.globalAlpha = 0.85;
      const width = this.riverWidth, tip = riverTip(width);
      for (const [x, y] of centreCells(this.trace ? points.slice(-1) : points, width)) {
        for (const span of tip) {
          const [px, py] = at(x + span.x0, y + span.dy);
          ctx.fillRect(px, py, (span.x1 - span.x0 + 1) * z, z);
        }
      }
      ctx.globalAlpha = 1;
    } else if (hover && !stroke && this.tool === "stamp" && !this.scatter) {
      const size = this.stampSize, sprite = this.library.sprite(this.stampId);
      if (size && sprite) {
        const place = this.stampAt(hover, size);
        const [px, py] = at(place.x, place.y);
        ctx.imageSmoothingEnabled = false;
        ctx.globalAlpha = 0.6;
        ctx.drawImage(sprite, px, py, size.width * z, size.height * z);
      }
    } else if (hover && ["brush", "eraser", "line", "rect", "ellipse", "height"].includes(this.tool) || (hover && this.tool === "stamp" && this.scatter)) {
      // The brush's outline, cell by cell, under the pointer.
      ctx.globalAlpha = 0.35;
      ctx.fillStyle = colours.frame;
      for (const span of tipSpans(this.size, this.round)) {
        const [px, py] = at(hover.x + span.x0, hover.y + span.dy);
        ctx.fillRect(px, py, (span.x1 - span.x0 + 1) * z, z);
      }
    }
    ctx.restore();
  }

  // A selection's frame: dashes of the accent over dashes of the paper, so it
  // shows on any terrain.
  frame(ctx, x, y, w, h, colours) {
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = colours.paper;
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
    ctx.lineDashOffset = 4;
    ctx.strokeStyle = colours.frame;
    ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
    ctx.setLineDash([]);
    ctx.lineDashOffset = 0;
  }

  // --- saving ---

  changed() {
    this.version += 1;
    this.prepared = null;
    this.setStatus(this.unsaved ? "dirty" : "saved");
  }

  setStatus(status, error = "") {
    this.status = status;
    this.error = error;
    renderStatus(this.view.ctx.pane?.status, { status, error, retry: () => this.saveSoon(0) });
  }

  // Save after the map has been left alone for a moment (0: at once).
  saveSoon(delay = SAVE_IDLE) {
    clearTimeout(this.saveTimer);
    if (!this.unsaved) return;
    this.saveTimer = setTimeout(() => {
      if (this.stroke || this.floating || this.filling) return this.saveSoon();   // not half-way through something
      this.view.save();
    }, delay);
    if (delay) this.prepare();
  }

  // Before the page can go: what a save would send, compressed now, so it can be
  // sent as the page goes without waiting for anything.
  async prepare() {
    const version = this.version;
    const model = this.model;
    if (!model || !model.dirty.ground.size || model.dirty.ground.size > 16) return;
    const items = await Promise.all([...model.dirty.ground].map(async (n) => {
      const cx = n % model.across, cy = Math.floor(n / model.across);
      const raw = model.chunkRaw("ground", cx, cy);
      return { cx, cy, payload: raw ? await packChunk(raw) : null };
    }));
    if (version !== this.version) return;
    const body = buildChunkPack(LAYER_KINDS.ground, items);
    if (body.length <= KEEPALIVE_LIMIT) this.prepared = { version, body };
  }

  sendLeaving() {
    if (!this.view.editing) return;
    const url = this.view.url;
    if (this.prepared && this.prepared.version === this.version) {
      fetch(`${url}/chunks`, { method: "PUT", headers: { "Content-Type": "application/octet-stream" }, body: this.prepared.body, keepalive: true }).catch(() => {});
    }
    this.placing.sendLeaving(url);
    for (const field of Object.keys(this.out)) {
      const body = this.itemsBody(field);
      if (body && body.length <= KEEPALIVE_LIMIT) {
        fetch(`${url}/${field}`, { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true }).catch(() => {});
      }
    }
  }

  itemsBody(field) {
    const { add, remove } = this.out[field];
    if (!add.size && !remove.size) return "";
    return JSON.stringify({ add: [...add.values()], remove: [...remove] });
  }

  // Send the stamp and river changes; what changes meanwhile goes with the next save.
  async saveItems() {
    for (const field of Object.keys(this.out)) {
      const { add, remove } = this.out[field];
      if (!add.size && !remove.size) continue;
      const sent = { add: new Map(add), remove: new Set(remove) };
      const answer = await api.post(`${this.view.url}/${field}`, { add: [...sent.add.values()], remove: [...sent.remove] });
      for (const [id, item] of sent.add) if (add.get(id) === item) add.delete(id);
      for (const id of sent.remove) if (!add.has(id)) remove.delete(id);
      if (this.view.overlays) this.view.overlays.revision = answer.revision;
      this.view.session?.saved(field, []);
    }
    await this.placing.save();
  }

  destroy() {
    clearTimeout(this.saveTimer);
    this.library.removeEventListener("change", this.onLibrary);
    window.removeEventListener("blur", this.onBlur);
    window.removeEventListener("pagehide", this.onPageHide);
    if (this.view.ctx.pane?.status) this.view.ctx.pane.status.replaceChildren();
  }
}
