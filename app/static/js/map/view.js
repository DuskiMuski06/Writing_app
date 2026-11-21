// A map in a pane: loads its cells, draws them (renderer.js), and lets the
// view be moved about. Painting is map/editor.js.
//
// Mouse: the middle button drags the view, and so does the main button with the
// Move tool, with Space held, or where the map can only be looked at; the wheel
// zooms at the pointer through the zoom steps; two fingers on a touchpad pan and
// a pinch zooms. Keyboard, with the map focused: arrows pan, plus and minus
// zoom, 0 fits the whole map. The minimap in the corner shows where the view is
// and moves it.
//
// The relief row (map/relief.js) sets the sea level, the light, the hillshade
// and contour lines, which are the map's own settings; the height-map view and
// the water animation only change what this pane shows.
//
// The timeline bar (map/timeline.js) chooses a date: the territories show as
// they were then (map/political.js keeps the keyframes), and so do the
// followed cards of the map's "Positions from" timeline.
//
// Only one open view of a map edits it (session.js); the others say so, offer
// to take over, and load what the editor saves.
import { ApiError, api, readsWith, urls } from "../api.js";
import { formatDate, position } from "../calendar.js";
import { dialogShell } from "../dialogs.js";
import { docUrl } from "../docactions.js";
import { announce, h, icon, iconButton, uid } from "../dom.js";
import { openMenu } from "../menu.js";
import { WorkerPool } from "../workerpool.js";
import { CHUNK, REGION_SIDE, buildChunkPack, packChunk } from "./format.js";
import { MapEditor } from "./editor.js";
import { exportDialog } from "./export.js";
import { libraryFor } from "./library.js";
import { LAYER_KINDS, MapModel } from "./model.js";
import { RELIEF_FIELDS, ReliefBar, WaterAnimation, reliefOf } from "./relief.js";
import { MapRenderer } from "./renderer.js";
import { rasterizeRivers, riverBox } from "./rivers.js";
import { BASE, PoliticalStore, TerritoryLayer, territoryColour } from "./political.js";
import { MapSession } from "./session.js";
import { StampLayer } from "./stamps.js";
import { compileStyle, nightColour, nightPixels } from "./terrain.js";
import { ZOOMS } from "./tiles.js";
import { MapTimeline } from "./timeline.js";

const SAVE_DELAY = 600;        // ms before where the view was left is saved, as for other views
const RELIEF_DELAY = 400;      // ms after the last change to the relief before it is saved
const PAN_KEY = 64;            // px an arrow key pans (Shift: four times)
const MINI = 160;              // px, the minimap's longer side
const WHEEL_NOTCH = 100;       // wheel distance for one zoom step
const TOUCHPAD_HOLD = 300;     // ms a scroll gesture keeps being read as a touchpad's
const REGION_CELLS = REGION_SIDE * CHUNK;

let chunkPool = null;
const chunkWorkers = () => (chunkPool ??= new WorkerPool(new URL("../workers/mapchunks.js", import.meta.url), { name: "map-chunks" }));

const percent = (zoom) => `${zoom * 100}%`;
const plural = (count, word) => `${count.toLocaleString()} ${word}${count === 1 ? "" : "s"}`;

export class MapView {
  // `embed` (spec 13): { view: { x, y, k } | null, onView(view) }, a map shown in a
  // card's block: only looked at (it never edits, see session.js watchOnly), and
  // where it was left is the block's, not the map's.
  constructor(container, id, ctx, { embed = null } = {}) {
    Object.assign(this, { id, ctx, embed });
    // An embed's own reads stop when it's taken down; the world's map library is shared, so it isn't.
    this.api = embed?.signal ? readsWith(embed.signal) : api;
    this.uid = uid("map-");
    this.alive = true;
    this.doc = null;
    this.model = null;
    this.renderer = null;
    this.session = null;
    this.overlays = null;
    this.loaded = false;
    this.pendingRegions = new Set();   // ground regions still to load, "rx.ry"
    this.reloads = new Set();          // loads of what another view saved, still on their way
    this.pendingView = false;
    this.relief = null;                // the map's relief settings as this view has them (map/relief.js)
    this.pendingRelief = null;         // what's changed in them and not saved yet
    this.heightView = false;
    this.politicalOn = false;          // territories drawn in this pane
    this.political = null;             // the keyframes' store (map/political.js)
    this.rivers = [];
    this.styleVersion = 0;
    this.styleTime = "day";            // the time of day the stamps' pictures were last drawn for
    this.nightSprites = new WeakMap(); // a stamp's picture -> the same by night
    this.lastMoved = 0;
    this.timing = { start: performance.now(), firstFrame: 0, loaded: 0 };
    this.build(container);

    const view = this;
    this.flusher = {
      flush: async () => {
        view.editor.commitFloating();   // cells being moved are put down where they are
        view.editor.finishRiver();
        await view.save();
        await view.flushRelief();
        await view.flushView();
      },
      get pending() { return view.pendingView || Boolean(view.pendingRelief) || view.editor.unsaved; },
    };
    ctx.store.flushers.add(this.flusher);
    // Resized somewhere (here or in another window): everything is loaded again.
    this.onDocument = (event) => {
      const { doc, origin } = event.detail;
      if (doc.id !== this.id || !this.doc) return;
      const resized = doc.data.width !== this.doc.data.width || doc.data.height !== this.doc.data.height;
      const before = this.doc.data;
      if (origin !== this) this.doc = doc;
      this.label();
      if (resized) return this.load();
      if (origin !== this && JSON.stringify(before.keyframes || []) !== JSON.stringify(doc.data.keyframes || [])) return this.load();
      if (JSON.stringify(before.territories || []) !== JSON.stringify(doc.data.territories || [])) this.territoriesChanged();
      // The relief changed in another view: drawn as it is there (unless this
      // view has changes of its own on their way).
      if (origin !== this && this.relief && !this.pendingRelief) {
        const relief = reliefOf(doc.data);
        if (RELIEF_FIELDS.some((key) => relief[key] !== this.relief[key])) {
          this.relief = relief;
          this.reliefBar.show(relief, this.editing);
          this.showTime();
          this.restyle();
        }
      }
    };
    ctx.store.addEventListener("document", this.onDocument);
    this.resizeObserver = new ResizeObserver(() => this.resized());
    this.resizeObserver.observe(this.surface);
    this.load();
  }

  get url() {
    return `${urls.world(this.ctx.store.worldId)}/maps/${encodeURIComponent(this.id)}`;
  }

  // --- building ---

  build(container) {
    this.gridButton = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "false" }, "Cell grid");
    this.gridButton.addEventListener("click", () => this.setGrid(!this.renderer?.grid));
    this.heightButton = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "false",
      title: "Show each cell's height as a grey, dark low and light high. Only in this pane." }, "Height map");
    this.heightButton.addEventListener("click", () => this.setHeightView(!this.heightView));
    this.reliefButton = h("button", { type: "button", class: "button ghost small", "aria-expanded": "false" }, "Relief");
    this.timeButton = h("button", { type: "button", class: "button ghost small cv-toggle map-time", "aria-pressed": "false",
      title: "Day or night: the same map by moonlight. Saved with the map." }, icon("sun", "icon small"), h("span", {}, "Day"));
    this.timeButton.addEventListener("click", () => this.setTime(this.relief?.time_of_day === "night" ? "day" : "night"));
    this.politicalButton = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "false",
      title: "Show the territories painted on the political layer, as they are at the timeline's date. Only in this pane." }, "Territories");
    this.politicalButton.addEventListener("click", () => this.setPolitical(!this.politicalOn, { say: true }));
    this.timelineButton = h("button", { type: "button", class: "button ghost small", "aria-expanded": "false" }, "Timeline");
    this.exportButton = h("button", { type: "button", class: "button ghost small", "aria-haspopup": "dialog",
      title: "Save the map as a PNG picture, at 1, 2 or 4 pixels a cell" }, icon("download", "icon small"), "Export picture…");
    this.exportButton.addEventListener("click", () => this.exportPicture());
    this.sideButton = h("button", { type: "button", class: "button ghost small", "aria-expanded": "false" }, "Layers");
    this.sideButton.addEventListener("click", () => this.showSide(this.editor.placing.panel.hidden));
    this.parentButton = h("button", { type: "button", class: "button ghost small", hidden: true }, icon("arrow-up", "icon small"), h("span", {}, ""));
    this.parentButton.addEventListener("click", () => {
      const parent = this.doc?.data.parent_map_id;
      if (parent) this.ctx.open("map", parent, { focus: true });
    });
    this.reliefButton.addEventListener("click", () => this.showRelief(this.reliefBar.root.hidden));
    this.water = new WaterAnimation(this);
    this.reliefBar = new ReliefBar(this, { onAnimate: (on) => this.water.set(on) });
    this.water.set(this.reliefBar.animate);   // as this browser last had it (it waits for the map to load)
    const zoomOut = iconButton("minus", "Zoom out", { class: "icon-button" });
    const zoomIn = iconButton("plus", "Zoom in", { class: "icon-button" });
    const fit = iconButton("maximize", "Fit the whole map", { class: "icon-button" });
    zoomOut.addEventListener("click", () => this.zoomStep(-1));
    zoomIn.addEventListener("click", () => this.zoomStep(1));
    fit.addEventListener("click", () => this.fit({ announce: true }));
    this.zoomButton = h("button", { type: "button", class: "rel-zoom-label cv-zoom-button", "aria-haspopup": "menu", "aria-expanded": "false" }, "100%");
    this.zoomButton.addEventListener("click", () => openMenu(this.zoomButton, ZOOMS.map((zoom) => ({
      label: percent(zoom), onSelect: () => this.zoomTo(zoom),
    })), { label: "Zoom" }));
    this.zoomTools = h("div", { class: "rel-zoom", role: "group", "aria-label": "Zoom" }, zoomOut, this.zoomButton, zoomIn, fit);

    this.summary = h("p", { class: "rel-summary" });
    this.takeButton = h("button", { type: "button", class: "button ghost small" }, "Take over editing");
    this.takeButton.addEventListener("click", () => this.takeOver());
    this.notice = h("div", { class: "map-notice", role: "status", hidden: true },
      icon("eye", "icon small"), h("span", {}, "This map is being edited in another pane or window. Here it can only be looked at."), this.takeButton);

    const helpId = `${this.uid}-help`;
    this.canvas = h("canvas", { class: "map-canvas", tabindex: "0", role: "application", "aria-describedby": helpId });
    this.mini = h("canvas", { class: "map-mini", "aria-hidden": "true", hidden: true });
    this.probe = h("span", { hidden: true });   // resolves the drawing's colours from the theme
    this.surface = h("div", { class: "map-surface" }, this.canvas, this.mini, this.probe,
      h("p", { class: "visually-hidden", id: helpId },
        "Arrow keys move the view, with Shift further. Plus and minus zoom, 0 fits the whole map; the wheel zooms where the pointer is. "
        + "Tools: H move, B brush, E eraser, G fill, L line, R rectangle, O ellipse, I eyedropper, M select, S stamp, U height, W river, "
        + "P pin, A region, D path, T label, V arrange, K ruler. The Layers button opens the side panel: layers, the chosen place, the ruler. "
        + "The painting tools paint terrain or territory; the Timeline button opens the date, the keyframes and who is where. "
        + "Square brackets, or comma and full stop, change the brush size, or a river's width. Control and Z undoes, Control and Y redoes. "
        + "The middle button, or Space held, drags the view with any tool."));
    this.message = h("p", { class: "pane-message" }, "Loading…");
    this.editor = new MapEditor(this);
    this.timeline = new MapTimeline(this);
    this.timelineButton.addEventListener("click", () => this.showTimeline(this.timeline.root.hidden));
    this.root = h("div", { class: `map-view${this.embed ? " is-embed" : ""}` },
      h("div", { class: "rel-toolbar" }, this.parentButton, this.gridButton, this.heightButton, this.timeButton, this.reliefButton, this.politicalButton,
        this.timelineButton, this.sideButton, this.exportButton, h("span", { class: "rel-spacer" }), this.zoomTools),
      this.reliefBar.root, this.timeline.root, this.editor.root, this.summary, this.notice, this.message,
      h("div", { class: "map-body" }, this.surface, this.editor.placing.panel));
    container.append(this.root);
    this.bind();
  }

  label() {
    const title = this.doc?.title || "Map";
    this.canvas.setAttribute("aria-label", `Map: ${title}`);
    // The map this one sits inside (nested maps): a way up to it.
    const parent = this.doc?.data.parent_map_id ? this.ctx.store.getDoc("map", this.doc.data.parent_map_id) : null;
    this.parentButton.hidden = !parent;
    if (parent) {
      this.parentButton.lastChild.textContent = parent.title;
      this.parentButton.title = `Open the map this one is part of: ${parent.title}`;
      this.parentButton.setAttribute("aria-label", `Up to ${parent.title}`);
    }
  }

  // The side panel: layers, the chosen place, the ruler.
  showSide(open) {
    const panel = this.editor.placing.panel;
    if (panel.hidden === !open) return;
    panel.hidden = !open;
    this.sideButton.setAttribute("aria-expanded", String(open));
    this.sideButton.classList.toggle("is-on", open);
    if (open) this.editor.placing.render();
  }

  colours() {
    const read = (name) => {
      this.probe.style.color = `var(${name})`;
      return getComputedStyle(this.probe).color;
    };
    // The sheet hides what's behind the pane. In the glass styles a surface is
    // nearly clear, so the sheet is that surface laid over the page's own colour.
    return {
      paper: over(read("--surface"), read("--bg")), edge: read("--hairline-strong"), grid: read("--edge-dim"), frame: read("--accent"),
      unknown: read("--text-disabled"), ink: read("--text"), onAccent: read("--on-accent"),
    };
  }

  // How the map's terrains look (map/terrain.js): the world's library through
  // the map's table, with its seed and relief. A number the table doesn't
  // explain, or a terrain gone from the library, is drawn flat in a plain
  // theme colour.
  compileStyle({ heightView = this.heightView } = {}) {
    const library = this.library, data = this.doc.data;
    const relief = this.relief || reliefOf(data);
    return compileStyle({
      table: data.terrains, terrains: library.terrains, seed: data.seed,
      shore: library.shore, foam: library.foam, unknown: toHex(this.tokens.unknown),
      sea: library.sea, river: library.river, depthStep: library.depthStep,
      seaLevel: relief.sea_level, light: relief.light, bands: relief.shade_bands, contour: relief.contour_every,
      heightView, width: data.width, height: data.height,
      look: library.look, time: relief.time_of_day,
    });
  }

  // Night: the map has it and the library has a look to draw it with.
  get night() {
    return Boolean(this.library?.look) && this.relief?.time_of_day === "night";
  }

  // Day or night (the map's own setting, like the relief). A view that only
  // looks at the map may switch it for itself; only the editing view saves it.
  setTime(time) {
    if (!this.relief || this.relief.time_of_day === time) return;
    if (this.editing) this.setRelief({ time_of_day: time });
    else {
      this.relief = { ...this.relief, time_of_day: time };
      this.restyle();
    }
    this.showTime();
    announce(time === "night" ? "Night." : "Day.");
  }

  showTime() {
    const night = this.relief?.time_of_day === "night";
    this.timeButton.setAttribute("aria-pressed", String(night));
    this.timeButton.classList.toggle("is-on", night);
    this.timeButton.querySelector("use")?.setAttribute("href", night ? "#i-moon" : "#i-sun");
    this.timeButton.lastChild.textContent = night ? "Night" : "Day";
    this.timeButton.hidden = !this.library?.look;
  }

  // A stamp's picture as it shows now: by night, darkened like the ground.
  stampPicture(id) {
    const picture = this.library.sprite(id);
    if (!picture || !this.night) return picture;
    let dark = this.nightSprites.get(picture);
    if (!dark) {
      dark = new OffscreenCanvas(picture.width, picture.height);
      const ctx = dark.getContext("2d");
      ctx.drawImage(picture, 0, 0);
      const image = ctx.getImageData(0, 0, dark.width, dark.height);
      nightPixels(image.data, this.library.look?.derive_night);
      ctx.putImageData(image, 0, 0);
      this.nightSprites.set(picture, dark);
    }
    return dark;
  }

  // The water's sparkle (map/relief.js), in the foam's colour of the time of day.
  get foamColour() {
    const library = this.library;
    if (!this.night) return library.foam;
    return library.look.times?.night?.foam || nightColour(library.foam, library.look.derive_night);
  }

  // Everything drawn again with the style as it is now.
  restyle() {
    if (!this.renderer) return;
    this.styleVersion += 1;
    this.renderer.setStyle(this.compileStyle());
    const time = this.night ? "night" : "day";
    if (time !== this.styleTime) {
      this.styleTime = time;
      this.stamps?.refresh();   // their pictures change with the time of day
    }
  }

  // --- a picture of the map (map/export.js) ---

  async exportPicture() {
    if (!this.loaded) return announce("The map is still loading.");
    await this.editor.saveItems?.().catch(() => {});
    const calendar = this.ctx.store.world?.calendar || { eras: [], months: [] };
    await exportDialog(this, { h, dialogShell, announce, formatDate: (date) => formatDate(calendar, date) });
  }

  // --- the timeline and the territories ---

  showTimeline(open) {
    this.timeline.root.hidden = !open;
    this.timelineButton.setAttribute("aria-expanded", String(open));
    this.timelineButton.classList.toggle("is-on", open);
    this.timeline.remember();
    if (open) this.timeline.render();
    this.renderer?.requestDraw();
  }

  setPolitical(on, { say = false } = {}) {
    this.politicalOn = on;
    this.politicalButton.setAttribute("aria-pressed", String(on));
    this.politicalButton.classList.toggle("is-on", on);
    if (this.renderer) {
      this.renderer.political = on && !this.heightView ? this.territories : null;
      this.renderer.requestDraw();
    }
    if (say) announce(on ? "Territories shown." : "Territories hidden.");
  }

  territoryRgb(number) {
    return territoryColour(number, (this.doc?.data.territories || []).find((t) => t.id === number)?.color);
  }

  // The territory table changed (a colour, a card): drawn again.
  territoriesChanged() {
    this.territories?.clear();
    this.editor.fillTerritories();
    this.renderer?.requestDraw();
  }

  // Chunks of the territory plane put in whole: by the date or a keyframe
  // (their tiles follow the source each shows), or with new cells (`edited`:
  // a region loaded, a copy given back), whose tiles are drawn again.
  territoryChunks(chunks, { edited = false } = {}) {
    if (!chunks?.length || !this.territories) return;
    if (edited) this.territories.forgetChunks(chunks);
    this.renderer?.requestDraw();
  }

  applyDate(date) {
    if (!this.political?.ready) return;
    this.territoryChunks(this.political.setDate(date));
    this.editor.placing?.render?.();
  }

  // A keyframe was added, moved or taken away on the server: the map's
  // manifest, then the store (`change` returns the chunks whose cells changed).
  keyframesChanged(doc, change) {
    this.doc = doc;
    this.ctx.store.setDocument(doc, this);
    this.territoryChunks(change() || []);
    this.timeline.recompute();
  }

  // --- relief ---

  showRelief(open) {
    this.reliefBar.root.hidden = !open;
    this.reliefButton.setAttribute("aria-expanded", String(open));
    this.reliefButton.classList.toggle("is-on", open);
  }

  // A change to the relief settings: drawn at once (in the next frame), saved
  // into the map's manifest a moment after the last one.
  setRelief(change) {
    if (!this.editing || !this.relief) return;
    this.relief = { ...this.relief, ...change };
    this.pendingRelief = { ...(this.pendingRelief || {}), ...change };
    if (!this.restyleFrame) {
      this.restyleFrame = requestAnimationFrame(() => {
        this.restyleFrame = 0;
        this.restyle();
      });
    }
    clearTimeout(this.reliefTimer);
    this.reliefTimer = setTimeout(() => this.flushRelief(), RELIEF_DELAY);
  }

  async flushRelief() {
    clearTimeout(this.reliefTimer);
    const data = this.pendingRelief;
    if (!data || !this.doc) return;
    this.pendingRelief = null;
    try {
      const doc = await api.patch(docUrl(this.ctx, this.id), { data });
      this.doc = doc;
      this.ctx.store.setDocument(doc, this);
    } catch (error) {
      this.pendingRelief = { ...data, ...(this.pendingRelief || {}) };
      this.ctx.notify(`Couldn't save the map's relief. ${error.message}`, { action: "Retry", run: () => this.flushRelief() });
    }
  }

  setHeightView(on) {
    this.heightView = on;
    this.heightButton.setAttribute("aria-pressed", String(on));
    this.heightButton.classList.toggle("is-on", on);
    if (this.renderer) {
      this.renderer.stamps = on ? null : this.stamps;
      this.renderer.political = on || !this.politicalOn ? null : this.territories;
    }
    this.restyle();
    announce(on ? "Height map: dark is low, light is high." : "Height map off.");
  }

  // --- rivers (their cells are drawn from overlays.json into the model's river plane) ---

  setRivers(rivers) {
    this.rivers = rivers;
    const m = this.model;
    if (!rivers.length && !m.river) return;
    rasterizeRivers(m.rivers(), m.stride, m.width, m.height, rivers, { x0: 0, y0: 0, x1: m.width - 1, y1: m.height - 1 });
    this.renderer.invalidateCells(0, 0, m.width, m.height);
  }

  // Rivers drawn and taken away (by id): each one's cells are drawn again.
  changeRivers(added, removed) {
    const ids = new Set([...added, ...removed].map((river) => river.id));
    this.rivers = [...this.rivers.filter((river) => !ids.has(river.id)), ...added];
    const m = this.model;
    for (const river of [...removed, ...added]) {
      const box = riverBox(river);
      rasterizeRivers(m.rivers(), m.stride, m.width, m.height, this.rivers, box);
      this.renderer.touchCells(box.x0, box.y0, box.x1 - box.x0 + 1, box.y1 - box.y0 + 1);
    }
  }

  // --- loading ---

  async load() {
    const run = this.run = (this.run || 0) + 1;
    const current = () => this.alive && this.run === run;
    this.loaded = false;
    this.timing = { start: performance.now(), firstFrame: 0, loaded: 0 };
    let payload;
    this.library = libraryFor(this.ctx.store.worldId);
    try {
      [payload] = await Promise.all([this.api.get(this.url), this.library.load()]);
    } catch (error) {
      this.message.hidden = false;
      this.message.textContent = `Couldn't open this map. ${error.message}`;
      return;
    }
    if (!current()) return;
    this.message.hidden = true;
    this.doc = payload.document;
    this.terrains = payload.terrains;
    this.label();
    const data = this.doc.data;
    this.relief = reliefOf(data);
    this.pendingRelief = null;
    this.rivers = [];
    this.reliefBar.show(this.relief, this.editing);
    this.showTime();
    this.styleTime = this.night ? "night" : "day";
    this.renderer?.destroy();
    this.model = new MapModel(data);
    const calendar = this.ctx.store.world?.calendar || { eras: [], months: [] };
    this.political = new PoliticalStore(this.model, (date) => position(calendar, date));
    this.political.setKeyframes(data.keyframes || []);
    this.model.political = this.political;
    this.territories = new TerritoryLayer(this.model, (number) => this.territoryRgb(number), this.political);
    this.tokens = this.colours();
    this.editor.fillLists();
    this.editor.fillTerritories();
    if (this.firstLoad !== false) {
      // On by default where there's something to see; after that, as this pane had it.
      this.firstLoad = false;
      this.setPolitical((data.territories || []).length > 0);
      this.showTimeline(this.timeline.openByDefault || (data.keyframes || []).length > 0);
    }
    this.stamps = new StampLayer({
      sizes: (id) => this.library.stamp(id),
      picture: (id) => this.stampPicture(id),
      colour: this.tokens.frame,
    });
    this.renderer = new MapRenderer(this.canvas, this.model, chunkWorkers(), {
      style: this.compileStyle(),
      colours: this.tokens,
      ready: (x, y, size) => this.cellsReady(x, y, size),
      onFrame: () => this.afterFrame(),
      stamps: this.heightView ? null : this.stamps,
      political: this.heightView || !this.politicalOn ? null : this.territories,
      overlay: (ctx) => {
        this.water.draw(ctx);
        this.editor.placing.draw(ctx);
        this.timeline.draw(ctx);
        this.editor.drawOverlay(ctx);
      },
    });
    this.renderer.resize();
    this.renderer.grid = data.grid;
    this.showGrid();
    const start = this.embed ? (this.embed.view && { x: this.embed.view.x, y: this.embed.view.y, zoom: this.embed.view.k }) : data.view;
    if (start) this.renderer.centreOn(start.x, start.y, start.zoom);
    else this.renderer.fit();
    this.startSession();

    const ground = payload.regions.ground, political = payload.regions.political;
    const keyframed = Object.entries(payload.regions.keyframes || {}).flatMap(([id, regions]) => regions.map(([rx, ry]) => [id, rx, ry]));
    this.pendingRegions = new Set(ground.map(([rx, ry]) => `${rx}.${ry}`));
    this.total = ground.length + political.length + keyframed.length;
    this.done = 0;
    this.summarise();
    this.renderer.invalidateCells(0, 0, this.model.width, this.model.height);
    // Nearest the middle of the view first, so what's looked at shows first.
    const middle = this.renderer.centre;
    const near = ([rx, ry]) => ((rx + 0.5) * REGION_CELLS - middle.x) ** 2 + ((ry + 0.5) * REGION_CELLS - middle.y) ** 2;
    const jobs = [
      ...[...ground].sort((a, b) => near(a) - near(b)).map(([rx, ry]) => this.loadRegion("ground", rx, ry, current)),
      ...[...political].sort((a, b) => near(a) - near(b)).map(([rx, ry]) => this.loadRegion("political", rx, ry, current)),
      ...keyframed.map(([id, rx, ry]) => this.loadRegion("political", rx, ry, current, id)),
      this.api.get(`${this.url}/overlays`).then((overlays) => {
        if (!current()) return;
        this.overlays = overlays;
        this.stamps.set(overlays.stamps);
        this.setRivers(overlays.rivers || []);
        this.editor.placing.setLayers(overlays.layers);
      }),
    ];
    const results = await Promise.allSettled(jobs);
    if (!current()) return;
    // Every political region is in: keep the base the keyframes may cover, then
    // show the date the timeline was left at.
    this.political.finish(data.date || null);
    this.territories.clear();
    this.timeline.loadSources();
    this.loaded = true;
    this.summarise();
    this.renderer.requestDraw();   // one more frame, so "loaded" is noted even if the overlays came last
    const failed = results.filter((result) => result.status === "rejected");
    if (failed.length) {
      this.ctx.notify(`Couldn't load part of this map. ${failed[0].reason?.message || ""}`, { action: "Retry", run: () => this.load() });
    }
    if (this.model.damaged.length || this.political.damaged.length) this.reportDamage();
    if (this.focusWhenReady) this.focus(this.focusWhenReady);
  }

  // A region file into the model: ground and the political base straight into
  // the cells while the map loads; a keyframe's (and, once loaded, the base's)
  // through the keyframes' store, which knows what the date shows.
  async loadRegion(layer, rx, ry, current = () => this.alive, keyframe = BASE) {
    try {
      const query = keyframe !== BASE ? `?keyframe=${encodeURIComponent(keyframe)}` : "";
      const response = await fetch(`${this.url}/regions/${layer}/${rx}/${ry}${query}`, { signal: this.embed?.signal });
      if (!response.ok) throw new ApiError(response.status, response.status === 404 ? "A part of the map is missing." : response.statusText);
      const buffer = await response.arrayBuffer();
      if (!current()) return;
      const region = await chunkWorkers().run({ op: "region", buffer, defaultElevation: this.model.defaultElevation }, { transfer: [buffer] });
      if (!current()) return;
      if (layer === "political" && (keyframe !== BASE || this.political.ready)) {
        const changed = keyframe !== BASE ? this.political.putKeyframeRegion(keyframe, rx, ry, region) : this.political.putBaseRegion(rx, ry, region);
        this.territoryChunks(changed, { edited: true });
        return;
      }
      const cells = this.model.putRegion(rx, ry, region);
      if (layer === "ground") this.pendingRegions.delete(`${rx}.${ry}`);
      if (cells && layer === "ground") this.renderer.invalidateCells(cells.x, cells.y, cells.width, cells.height);
    } finally {
      if (current()) {
        if (layer === "ground") this.pendingRegions.delete(`${rx}.${ry}`);
        this.done += 1;
        this.summarise();
        this.renderer.requestDraw();
      }
    }
  }

  // Whether the cells of a square are all there to draw from.
  cellsReady(x, y, size) {
    if (!this.pendingRegions.size) return true;
    for (let ry = Math.floor(y / REGION_CELLS); ry <= Math.floor((y + size - 1) / REGION_CELLS); ry += 1) {
      for (let rx = Math.floor(x / REGION_CELLS); rx <= Math.floor((x + size - 1) / REGION_CELLS); rx += 1) {
        if (this.pendingRegions.has(`${rx}.${ry}`)) return false;
      }
    }
    return true;
  }

  summarise() {
    if (!this.model) return;
    const size = `${this.model.width.toLocaleString()} × ${this.model.height.toLocaleString()} cells`;
    this.summary.textContent = this.loaded || !this.total ? size : `${size}. Loading: ${this.done} of ${this.total} parts…`;
  }

  reportDamage() {
    // A keyframe's damaged chunk is left out of it, so the one before shows there.
    const damaged = [...this.model.damaged, ...(this.political?.damaged || []).map((d) => ({ ...d, layer: "political (a keyframe)" }))];
    const where = damaged.slice(0, 6).map(({ layer, cx, cy }) => `${layer} ${cx},${cy}`).join("; ");
    const more = damaged.length > 6 ? "; and more" : "";
    this.ctx.notify(`${plural(damaged.length, "part")} of this map's saved picture ${damaged.length === 1 ? "is" : "are"} damaged and `
      + `${damaged.length === 1 ? "shows" : "show"} as unpainted (${where}${more}). The files are left as they are.`);
  }

  afterFrame() {
    if (!this.timing.firstFrame && (this.renderer.base.size || !this.total)) this.timing.firstFrame = performance.now() - this.timing.start;
    if (!this.timing.loaded && this.loaded && !this.renderer.pending) this.timing.loaded = performance.now() - this.timing.start;
    this.showZoom();
    this.drawMini();
  }

  // --- the view: zoom, pan, where it was left ---

  zoomStep(direction, px, py) {
    this.renderer?.zoomStep(direction, px, py);
    this.viewChanged();
  }

  zoomTo(zoom) {
    this.renderer?.zoomAt(zoom);
    this.viewChanged();
    announce(`Zoom ${percent(zoom)}.`);
  }

  fit({ announce: say = false } = {}) {
    if (!this.renderer) return;
    this.renderer.fit();
    this.viewChanged();
    if (say) announce(`The whole map, at ${percent(this.renderer.zoom)}.`);
  }

  panBy(dx, dy) {
    this.renderer?.panBy(dx, dy);
    this.viewChanged();
  }

  setGrid(on) {
    if (!this.renderer) return;
    this.renderer.grid = on;
    this.showGrid();
    this.renderer.requestDraw();
    this.viewChanged();
    announce(on ? "Cell grid on. It shows from 600%." : "Cell grid off.");
  }

  showGrid() {
    this.gridButton.setAttribute("aria-pressed", String(this.renderer.grid));
    this.gridButton.classList.toggle("is-on", this.renderer.grid);
  }

  showZoom() {
    const label = percent(this.renderer.zoom);
    if (this.zoomButton.textContent !== label) this.zoomButton.textContent = label;
  }

  viewChanged() {
    this.lastMoved = performance.now();
    if (this.renderer) this.showZoom();
    this.pendingView = true;
    clearTimeout(this.viewTimer);
    this.viewTimer = setTimeout(() => this.flushView(), SAVE_DELAY);
  }

  // Where the view is goes into the map's settings; last write wins, as it is
  // only where one pane happened to be looking.
  async flushView() {
    clearTimeout(this.viewTimer);
    if (!this.pendingView || !this.renderer || !this.doc) return;
    this.pendingView = false;
    const { x, y } = this.renderer.centre;
    if (this.embed) {
      this.embed.onView({ x: Math.round(x * 100) / 100, y: Math.round(y * 100) / 100, k: this.renderer.zoom });
      return;
    }
    const data = { view: { x: Math.round(x * 100) / 100, y: Math.round(y * 100) / 100, zoom: this.renderer.zoom }, grid: this.renderer.grid };
    try {
      const doc = await api.patch(docUrl(this.ctx, this.id), { data });
      this.doc = doc;
      this.ctx.store.setDocument(doc, this);
    } catch {
      // Not worth a message: the map itself is unaffected.
    }
  }

  resized() {
    if (this.renderer?.resize()) this.renderer.requestDraw();
  }

  // Where a pointer event is, in the canvas's own pixels.
  pixelOf(event) {
    const box = this.canvas.getBoundingClientRect(), scale = window.devicePixelRatio || 1;
    return [(event.clientX - box.left) * scale, (event.clientY - box.top) * scale];
  }

  // --- the minimap ---

  drawMini() {
    const { renderer, model, mini } = this;
    const scale = window.devicePixelRatio || 1;
    const whole = model.width * renderer.zoom <= this.canvas.width && model.height * renderer.zoom <= this.canvas.height
      && renderer.left >= 0 && renderer.top >= 0
      && renderer.left + model.width * renderer.zoom <= this.canvas.width && renderer.top + model.height * renderer.zoom <= this.canvas.height;
    mini.hidden = whole;   // nothing to find while the whole map is in view
    if (whole) return;
    const per = MINI / Math.max(model.width, model.height);   // CSS px a cell
    const width = Math.max(1, Math.round(model.width * per)), height = Math.max(1, Math.round(model.height * per));
    if (mini.width !== Math.round(width * scale) || mini.height !== Math.round(height * scale)) {
      mini.width = Math.round(width * scale);
      mini.height = Math.round(height * scale);
      mini.style.width = `${width}px`;
      mini.style.height = `${height}px`;
    }
    const ctx = mini.getContext("2d");
    const cell = per * scale;   // canvas px a cell
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = this.tokens.paper;
    ctx.fillRect(0, 0, mini.width, mini.height);
    renderer.drawOverview(ctx, cell);
    const from = renderer.cellAt(0, 0), to = renderer.cellAt(this.canvas.width, this.canvas.height);
    const x0 = Math.max(0, from.x) * cell, y0 = Math.max(0, from.y) * cell;
    const x1 = Math.min(model.width, to.x) * cell, y1 = Math.min(model.height, to.y) * cell;
    ctx.strokeStyle = this.tokens.frame;
    ctx.lineWidth = Math.max(2, Math.round(1.5 * scale));
    ctx.strokeRect(x0 + 1, y0 + 1, Math.max(2, x1 - x0 - 2), Math.max(2, y1 - y0 - 2));
  }

  miniTo(event) {
    const box = this.mini.getBoundingClientRect();
    const per = MINI / Math.max(this.model.width, this.model.height);
    this.renderer.centreOn((event.clientX - box.left) / per, (event.clientY - box.top) / per);
    this.viewChanged();
  }

  // --- input ---

  bind() {
    const { canvas } = this;
    const scale = () => window.devicePixelRatio || 1;
    const at = (event) => this.pixelOf(event);

    canvas.addEventListener("pointerdown", (event) => {
      if (!this.renderer || (event.button !== 0 && event.button !== 1)) return;
      event.preventDefault();   // the middle button would start the browser's own scrolling
      canvas.focus({ preventScroll: true });
      canvas.setPointerCapture(event.pointerId);
      if (event.button === 0 && this.editor.wants(event)) {
        this.painting = event.pointerId;
        this.editor.down(event);
        return;
      }
      this.drag = { id: event.pointerId, x: event.clientX, y: event.clientY, left: this.renderer.left, top: this.renderer.top, zoom: this.renderer.zoom };
      this.surface.classList.add("is-panning");
    });
    canvas.addEventListener("pointermove", (event) => {
      if (this.painting === event.pointerId || (!this.drag && this.renderer && this.loaded)) {
        this.editor.move(event);
        return;
      }
      if (!this.drag || event.pointerId !== this.drag.id) return;
      const { drag, renderer } = this;
      if (renderer.zoom !== drag.zoom) {
        // Zoomed during the drag (the wheel): carry on from where the view is now.
        Object.assign(drag, { x: event.clientX, y: event.clientY, left: renderer.left, top: renderer.top, zoom: renderer.zoom });
      }
      // From where the drag began, not from the last move: the view is placed on
      // whole pixels, and rounding each move would let the map slip from the pointer.
      renderer.setView(drag.left + (event.clientX - drag.x) * scale(), drag.top + (event.clientY - drag.y) * scale());
      this.viewChanged();
    });
    const end = (event) => {
      if (this.painting === event.pointerId) {
        this.painting = null;
        this.editor.up(event);
        return;
      }
      if (!this.drag || event.pointerId !== this.drag.id) return;
      this.drag = null;
      this.surface.classList.remove("is-panning");
    };
    canvas.addEventListener("pointerup", end);
    canvas.addEventListener("pointercancel", end);
    canvas.addEventListener("pointerleave", () => { if (this.painting == null) this.editor.leave(); });
    canvas.addEventListener("auxclick", (event) => event.preventDefault());
    this.editor.placing.bindMenu(canvas);

    // A mouse wheel moves in whole notches and only up or down; anything else
    // is a touchpad, whose two fingers pan. Ctrl (a pinch) always zooms.
    this.wheel = { sum: 0, touchpad: 0 };
    canvas.addEventListener("wheel", (event) => {
      if (!this.renderer) return;
      event.preventDefault();
      const [px, py] = at(event);
      const notched = event.deltaMode !== 0
        || (event.deltaX === 0 && Number.isInteger(event.wheelDeltaY) && event.wheelDeltaY !== 0 && event.wheelDeltaY % 120 === 0);
      const now = performance.now();
      const touchpad = !notched || now - this.wheel.touchpad < TOUCHPAD_HOLD;
      if (!notched) this.wheel.touchpad = now;
      if (!event.ctrlKey && !event.metaKey && touchpad) {
        this.panBy(-event.deltaX * scale(), -event.deltaY * scale());
        return;
      }
      const notch = event.deltaMode === 0 ? WHEEL_NOTCH : 1;
      this.wheel.sum += event.ctrlKey && touchpad ? event.deltaY * 4 : event.deltaY;   // a pinch reports small distances
      while (Math.abs(this.wheel.sum) >= notch) {
        const direction = this.wheel.sum < 0 ? 1 : -1;
        this.wheel.sum += direction * notch;
        this.zoomStep(direction, px, py);
      }
    }, { passive: false });

    canvas.addEventListener("keydown", (event) => {
      if (!this.renderer) return;
      if (event.key === " ") this.spaceHeld = true;
      if (this.editor.keydown(event)) {
        event.preventDefault();
        return;
      }
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const step = PAN_KEY * (event.shiftKey ? 4 : 1) * scale();
      const arrows = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] };
      if (arrows[event.key]) this.panBy(...arrows[event.key]);
      else if (event.key === "+" || event.key === "=") this.zoomStep(1);
      else if (event.key === "-" || event.key === "_") this.zoomStep(-1);
      else if (event.key === "0") this.fit({ announce: true });
      else if (event.key === " ") { /* held for panning; never scrolls the page */ }
      else return;
      event.preventDefault();
    });
    canvas.addEventListener("keyup", (event) => {
      if (event.key === " ") this.spaceHeld = false;
      this.editor.keyup(event);
    });
    canvas.addEventListener("blur", () => { this.spaceHeld = false; });

    this.mini.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      this.mini.setPointerCapture(event.pointerId);
      this.miniDrag = event.pointerId;
      this.miniTo(event);
    });
    this.mini.addEventListener("pointermove", (event) => {
      if (this.miniDrag === event.pointerId) this.miniTo(event);
    });
    const miniEnd = () => { this.miniDrag = null; };
    this.mini.addEventListener("pointerup", miniEnd);
    this.mini.addEventListener("pointercancel", miniEnd);
  }

  // --- editing: who may, and saving ---

  get editing() {
    return Boolean(this.session?.editing);
  }

  startSession() {
    if (this.session) return;
    this.session = new MapSession(this.ctx.store.worldId, this.id, { beforeRelease: () => this.save(), watchOnly: Boolean(this.embed) });
    this.session.addEventListener("state", () => this.showState());
    this.session.addEventListener("saved", (event) => this.reloadRegions(event.detail));
    this.session.start();
    // Until an editor answers (a quarter of a second), nothing says "view only".
    this.stateTimer = setTimeout(() => this.showState(), 400);
  }

  showState() {
    if (!this.alive) return;
    const waiting = this.session.asked;
    if (!this.editing && !waiting) this.editor.forget();   // another view edits: steps here would undo over its work
    this.notice.hidden = this.editing || waiting || Boolean(this.embed);
    this.root.classList.toggle("is-view-only", !this.editing && !waiting);
    if (this.relief) this.reliefBar.show(this.relief, this.editing);
    this.editor.placing.render();
  }

  async takeOver() {
    this.takeButton.disabled = true;
    try {
      await this.session.takeOver();
      await Promise.allSettled([...this.reloads]);   // what the other view saved last is in before anything is painted
      announce("You are editing this map here now.");
      this.canvas.focus({ preventScroll: true });
    } finally {
      this.takeButton.disabled = false;
      this.showState();
    }
  }

  // The editor saved these region files: load them again.
  async reloadRegions({ layer, regions, keyframe = BASE }) {
    if ((layer === "stamps" || layer === "rivers" || layer === "layers") && this.model) {
      const run = this.run;
      const overlays = await this.api.get(`${this.url}/overlays`).catch(() => null);
      if (overlays && this.alive && this.run === run) {
        this.overlays = overlays;
        this.stamps.set(overlays.stamps);
        this.setRivers(overlays.rivers || []);
        this.editor.placing.setLayers(overlays.layers);
        this.renderer.requestDraw();
      }
      return;
    }
    if (!this.model || !Array.isArray(regions) || !(layer in LAYER_KINDS)) return;
    const run = this.run;
    const load = Promise.allSettled(regions.map(([rx, ry]) => this.loadRegion(layer, rx, ry, () => this.alive && this.run === run, keyframe)));
    this.reloads.add(load);
    await load;
    this.reloads.delete(load);
  }

  // Change cells: [{ x, y, terrain?, elevation?, territory? }]. Only the editing
  // view may. Returns how many cells changed. (Painting tools build on this.)
  paint(changes) {
    // Not while cells another view saved are still loading: they'd land on top.
    if (!this.editing || !this.model || this.reloads.size) return 0;
    let count = 0, x0 = Infinity, y0 = Infinity, x1 = -1, y1 = -1;
    for (const { x, y, terrain, elevation, territory } of changes) {
      let changed = false;
      if (terrain !== undefined) changed = this.model.setTerrain(x, y, terrain) || changed;
      if (elevation !== undefined) changed = this.model.setElevation(x, y, elevation) || changed;
      if (territory !== undefined) changed = this.model.setTerritory(x, y, territory) || changed;
      if (!changed) continue;
      count += 1;
      x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
    }
    if (count) {
      this.renderer.touchCells(x0, y0, x1 - x0 + 1, y1 - y0 + 1);
      this.editor.changed();
    }
    return count;
  }

  // Send the changed chunks. One save runs at a time; a chunk changed again
  // while it was on its way goes with the next. Resolves true when nothing is
  // left unsaved.
  save(options = {}) {
    this.saving = (this.saving || Promise.resolve()).then(() => this.saveNow(options));
    return this.saving;
  }

  async saveNow({ overwriteDamaged = false } = {}) {
    if (!this.model) return true;
    if (!this.editor.unsaved) return true;
    this.editor.setStatus("saving");
    const done = await this.saveCells({ overwriteDamaged });
    if (done) {
      try {
        await this.editor.saveItems();
      } catch (error) {
        this.editor.setStatus("error", `Couldn't save the stamps or rivers. ${error.message}`);
        return false;
      }
    }
    if (done) this.editor.setStatus(this.editor.unsaved ? "dirty" : "saved");
    if (this.editor.unsaved) this.editor.saveSoon();   // changed again while it was saving
    return done && !this.editor.unsaved;
  }

  async saveCells({ overwriteDamaged = false } = {}) {
    if (this.model.dirty.ground.size) {
      const { chunks, putBack } = this.model.takeDirty("ground");
      const items = () => Promise.all(chunks.map(async ({ cx, cy }) => {
        const raw = this.model.chunkRaw("ground", cx, cy);
        return { cx, cy, payload: raw ? await packChunk(raw) : null };
      }));
      if (!await this.sendChunks("ground", BASE, items, putBack, overwriteDamaged)) return false;
    }
    // Territory: each keyframe's (and the base's) chunks to it. In the base an
    // absent chunk is one of no territory; in a keyframe, one it inherits.
    if (this.political && this.political.unsaved) {
      const { saves, putBack } = this.political.takeSaves();
      for (let i = 0; i < saves.length; i += 1) {
        const { source, items: wanted } = saves[i];
        const items = () => Promise.all(wanted.map(async ({ cx, cy, values }) => ({
          cx, cy, payload: values ? await packChunk(new Uint8Array(values.buffer, values.byteOffset, values.byteLength)) : null,
        })));
        if (!await this.sendChunks("political", source, items, () => putBack(saves.slice(i)), overwriteDamaged)) return false;
      }
    }
    return true;
  }

  async sendChunks(layer, keyframe, items, putBack, overwriteDamaged) {
    try {
      const query = new URLSearchParams();
      if (overwriteDamaged) query.set("overwrite_damaged", "1");
      if (keyframe !== BASE) query.set("keyframe", keyframe);
      const response = await fetch(`${this.url}/chunks${query.toString() ? `?${query}` : ""}`, {
        method: "PUT", headers: { "Content-Type": "application/octet-stream" }, body: buildChunkPack(LAYER_KINDS[layer], await items()),
      }).catch(() => { throw new ApiError(0, "Can't reach the server."); });
      const answer = await response.json().catch(() => null);
      if (!response.ok) throw new ApiError(response.status, answer?.detail ?? response.statusText);
      this.session?.saved(layer, answer.regions, keyframe);
    } catch (error) {
      putBack();
      this.editor.setStatus("error", error.status === 409 && error.detail?.damaged ? "Not saved: part of the map is damaged." : `Couldn't save. ${error.message}`);
      if (error.status === 409 && error.detail?.damaged) {
        // Never written over without a yes: saving would finish the damage.
        this.ctx.notify("Part of this map's saved picture is damaged, so your changes weren't saved. Saving anyway leaves the damaged parts unpainted.",
          { action: "Save anyway", run: () => this.save({ overwriteDamaged: true }) });
      } else {
        this.ctx.notify(`Couldn't save the map. ${error.message}`, { action: "Retry", run: () => this.save() });
      }
      return false;
    }
    return true;
  }

  // --- pane hooks ---

  // `target`: { x, y, item, layer } to go to a place (a card's "On maps", Ctrl+K):
  // centred, at 200% at least, chosen in the side panel.
  focus(target) {
    if (!this.renderer || (target?.item && !this.loaded)) {
      this.focusWhenReady = target || true;
      return;
    }
    if (target && typeof target === "object" && Number.isFinite(target.x)) {
      this.renderer.centreOn(target.x, target.y, Math.max(this.renderer.zoom, 2));
      this.viewChanged();
      const placing = this.editor.placing;
      if (target.item && placing.find(target.item)) {
        placing.selected = new Set([target.item]);
        this.showSide(true);
        placing.render();
      }
    }
    this.canvas.focus({ preventScroll: true });
  }

  destroy() {
    this.alive = false;
    clearTimeout(this.stateTimer);
    cancelAnimationFrame(this.restyleFrame);
    this.water.destroy();
    this.editor.destroy();
    this.timeline.destroy();
    const flushed = this.flusher.flush();
    flushed.catch(() => {}).finally(() => {
      this.ctx.store.flushers.delete(this.flusher);
      this.session?.close();   // only once what was unsaved has gone out
      this.renderer?.destroy();
    });
    this.resizeObserver.disconnect();
    this.ctx.store.removeEventListener("document", this.onDocument);
    this.root.remove();
  }
}

// A colour as the browser reports it ("rgb(r, g, b)", "rgba(…)" or
// "color(srgb r g b / a)") as [r, g, b, a], the first three 0 to 255.
function channels(colour) {
  const parts = (colour.match(/[\d.]+(?:e-?\d+)?/g) || []).map(Number);
  if (parts.length < 3) return [128, 128, 128, 1];
  // color(srgb r g b) reports fractions; rgb() reports 0 to 255.
  const scale = colour.startsWith("color(") ? 255 : 1;
  return [parts[0] * scale, parts[1] * scale, parts[2] * scale, parts.length > 3 ? parts[3] : 1];
}

const hex = (rgb) => `#${rgb.map((part) => Math.max(0, Math.min(255, Math.round(part))).toString(16).padStart(2, "0")).join("")}`;

function toHex(colour) {
  return hex(channels(colour).slice(0, 3));
}

// One colour laid over another that is opaque, as "#rrggbb".
function over(top, under) {
  const [r, g, b, a] = channels(top), below = channels(under);
  return hex([r, g, b].map((part, i) => part * a + below[i] * (1 - a)));
}
