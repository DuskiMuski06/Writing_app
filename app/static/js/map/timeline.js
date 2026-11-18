// The timeline on a map (Phase 6): the bar under the toolbar with the date,
// the keyframes of the political layer, and who is where.
//
// - The date: Base (before every keyframe), the slider, the previous and next
//   events (the "Positions from" timeline's dated entries, the followed cards'
//   dated scenes, the keyframes), and "Go to date…". Moving it shows the
//   territories as they were then (map/political.js) and where the followed
//   cards were (map/positions.js). Where it was left is saved with the map.
// - Keyframes: "Add keyframe here" at the date, and the keyframe's menu
//   (change its date, delete it). Each is a step of the map's undo.
// - Characters: one badge per place (a number when several are there), and
//   their routes, each card's on or off. The list says who is where.
//
// Everything about characters is read from the timeline as it is; nothing
// here changes the timeline.
import { api } from "../api.js";
import { formatDate, position, positionToDate } from "../calendar.js";
import { worldDateInput } from "../dateinput.js";
import { confirmDialog, formDialog } from "../dialogs.js";
import { docUrl } from "../docactions.js";
import { announce, h, icon, iconButton } from "../dom.js";
import { openMenu } from "../menu.js";
import { BASE, territoryColour } from "./political.js";
import { eventsOf, followedCards, placeFinder, placesOf, positionsAt, routesFor, stepEvent } from "./positions.js";

const DATE_SAVE = 600;        // ms after the date settles before it's saved with the map
const SNAP = 0.012;           // of the slider's length: a keyframe this near catches it
const BADGE = 10;             // CSS px: a badge's radius
const SETTINGS = "worldbuilder:map-timeline";
const NONE = "none";          // positions_from when the person chose no timeline

const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;
const cssRgb = ([r, g, b], alpha = 1) => `rgba(${r}, ${g}, ${b}, ${alpha})`;

function loadSettings() {
  try {
    return JSON.parse(localStorage.getItem(SETTINGS) || "{}") || {};
  } catch {
    return {};
  }
}

export class MapTimeline {
  constructor(view) {
    this.view = view;
    const saved = loadSettings();
    this.showPeople = saved.people !== false;
    this.showRoutes = saved.routes !== false;
    this.hiddenRoutes = new Set();
    this.timelineDoc = null;     // the "Positions from" timeline, whole
    this.plans = [];
    this.nested = { parents: {}, places: [] };
    this.cards = [];             // followedCards()
    this.events = [];
    this.now = null;             // positionsAt() for the date
    this.routes = [];
    this.loadRun = 0;
    this.build();
    this.onStore = (event) => {
      const id = event.detail?.doc?.id || event.detail?.id;
      if (!this.timelineDoc) return;
      if (id === this.timelineDoc.id || this.plans.some((p) => p.id === id)
          || this.cards.some((c) => c.id === id) || this.timelineDoc.data.overlay_cards?.some((o) => o.card_id === id)) this.loadSources();
    };
    view.ctx.store.addEventListener("document", this.onStore);
    view.ctx.store.addEventListener("card", this.onStore);
  }

  get calendar() {
    return this.view.ctx.store.world?.calendar || { eras: [], months: [] };
  }

  get political() { return this.view.political; }
  get date() { return this.political?.date || null; }

  // --- building ---

  build() {
    this.baseButton = h("button", { type: "button", class: "button ghost small", title: "The territories before the first keyframe" }, "Base");
    this.baseButton.addEventListener("click", () => this.setDate(null, { say: true }));
    this.prevButton = iconButton("arrow-left", "Previous event", { class: "icon-button" });
    this.nextButton = iconButton("arrow-right", "Next event", { class: "icon-button" });
    this.prevButton.addEventListener("click", () => this.step(-1));
    this.nextButton.addEventListener("click", () => this.step(1));
    this.slider = h("input", { type: "range", class: "map-tl-slider", min: "0", max: "1000", step: "1", value: "0", "aria-label": "Date" });
    this.slider.addEventListener("input", () => this.sliderMoved());
    this.slider.addEventListener("change", () => this.sliderMoved(true));
    this.marks = h("div", { class: "map-tl-marks", "aria-hidden": "true" });
    this.track = h("div", { class: "map-tl-track" }, this.marks, this.slider);
    this.dateButton = h("button", { type: "button", class: "button ghost small map-tl-date", title: "Go to a date" }, "Base");
    this.dateButton.addEventListener("click", () => this.goToDate());

    this.editing = h("span", { class: "map-tl-editing", role: "status" });
    this.addButton = h("button", { type: "button", class: "button ghost small" }, icon("plus", "icon small"), "Add keyframe here");
    this.addButton.addEventListener("click", () => this.addKeyframeHere());
    this.keyframeMenu = iconButton("more", "This keyframe", { class: "icon-button", "aria-haspopup": "menu", "aria-expanded": "false" });
    this.keyframeMenu.addEventListener("click", () => this.openKeyframeMenu());

    this.sourceSelect = h("select", { class: "map-select", "aria-label": "Positions from" });
    this.sourceSelect.addEventListener("change", () => this.setSource(this.sourceSelect.value));
    this.peopleButton = this.toggle("Characters", () => { this.showPeople = !this.showPeople; this.remember(); this.render(); });
    this.routesButton = this.toggle("Routes", () => { this.showRoutes = !this.showRoutes; this.remember(); this.render(); });
    this.list = h("ul", { class: "map-tl-list", "aria-label": "Who is where" });
    this.listNote = h("p", { class: "map-tl-note" });

    this.root = h("section", { class: "map-timeline", "aria-label": "Timeline", hidden: true },
      h("div", { class: "map-tl-row" }, this.baseButton, this.prevButton, this.track, this.nextButton, this.dateButton),
      h("div", { class: "map-tl-row map-tl-wrap" },
        h("span", { class: "map-tl-group" }, this.editing, this.addButton, this.keyframeMenu),
        h("span", { class: "rel-spacer" }),
        h("label", { class: "map-tl-group" }, h("span", { class: "map-option-label" }, "Positions from"), this.sourceSelect),
        this.peopleButton, this.routesButton),
      this.listNote, this.list);
  }

  toggle(label, run) {
    const button = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "false" }, label);
    button.addEventListener("click", run);
    return button;
  }

  remember() {
    try {
      localStorage.setItem(SETTINGS, JSON.stringify({ people: this.showPeople, routes: this.showRoutes, open: !this.root.hidden }));
    } catch {
      // Only a convenience.
    }
  }

  get openByDefault() {
    const saved = loadSettings();
    return saved.open === true;
  }

  // --- what it reads ---

  // The timeline positions come from: the map's choice ("none": none chosen on
  // purpose), or while nothing has been chosen, the world's only one.
  sourceId() {
    const chosen = this.view.doc?.data.positions_from || "";
    const store = this.view.ctx.store;
    if (chosen === NONE) return "";
    if (chosen) return store.getDoc("timeline", chosen) ? chosen : "";
    const timelines = [...store.documents.values()].filter((d) => d.kind === "timeline");
    return timelines.length === 1 ? timelines[0].id : "";
  }

  async loadSources() {
    const run = ++this.loadRun;
    const store = this.view.ctx.store, world = encodeURIComponent(store.worldId);
    const id = this.sourceId();
    try {
      const [timeline, nested] = await Promise.all([
        id ? api.get(`/api/worlds/${world}/documents/${encodeURIComponent(id)}`) : null,
        api.get(`${this.view.url}/nested`),
      ]);
      const plans = await Promise.all((timeline?.data.scene_plans || []).filter((p) => store.getDoc("plan", p))
        .map((p) => api.get(`/api/worlds/${world}/documents/${encodeURIComponent(p)}`).catch(() => null)));
      await Promise.all((timeline?.data.overlay_cards || []).map((o) => store.loadCard(o.card_id).catch(() => null)));
      if (run !== this.loadRun || !this.view.alive) return;
      this.timelineDoc = timeline;
      this.plans = plans.filter(Boolean).map((p) => ({ id: p.id, title: p.title, data: p.data }));
      this.nested = nested;
    } catch (error) {
      if (run === this.loadRun) this.listNote.textContent = `Couldn't read who is where. ${error.message}`;
      return;
    }
    this.recompute();
  }

  // The followed cards and the events, from what's loaded; then the date's positions.
  recompute() {
    const store = this.view.ctx.store, calendar = this.calendar;
    const cardOf = (id) => {
      const card = store.cachedCard(id), summary = store.getDoc("card", id);
      return card && summary ? { id, title: summary.title, fields: card.fields } : null;
    };
    this.cards = this.timelineDoc ? followedCards(calendar, this.timelineDoc.data, this.plans, cardOf) : [];
    this.events = eventsOf(calendar, this.timelineDoc?.data, this.cards, this.political?.ordered || []);
    this.placesChanged();
  }

  // This map's pins and regions changed (or were loaded): where places are.
  placesChanged() {
    this.finder = placeFinder(this.view.id, placesOf(this.view.editor.placing.layers || []), this.nested);
    this.routes = routesFor(this.cards, this.finder);
    this.positionsNow();
    this.render();
  }

  positionsNow() {
    this.now = this.date && this.finder ? positionsAt(this.calendar, this.cards, this.date, this.finder) : null;
  }

  // --- the date ---

  // Show `date` (null: the base) everywhere: territories, positions, the bar.
  setDate(date, { say = false, save = true } = {}) {
    this.view.applyDate(date);
    this.positionsNow();
    this.render();
    if (say) announce(this.readout());
    if (save) {
      clearTimeout(this.saveTimer);
      this.saveTimer = setTimeout(() => this.saveDate(), DATE_SAVE);
    }
  }

  async saveDate() {
    clearTimeout(this.saveTimer);
    const date = this.date;
    if (!this.view.doc || JSON.stringify(this.view.doc.data.date ?? null) === JSON.stringify(date)) return;
    try {
      const doc = await api.patch(docUrl(this.view.ctx, this.view.id), { data: { date } });
      this.view.doc = doc;
      this.view.ctx.store.setDocument(doc, this.view);
    } catch {
      // Only where the bar was left.
    }
  }

  // The slider's range: every event and keyframe, and the date, with room round them.
  range() {
    const points = [...this.events.map((e) => e.at), ...(this.political?.positions || []).filter((p) => p != null)];
    const at = this.political?.at;
    if (at != null) points.push(at);
    if (!points.length) return null;
    let min = Math.min(...points), max = Math.max(...points);
    if (max - min < 1) { min -= 1; max += 1; }
    const pad = (max - min) * 0.04;
    return { min: Math.max(0, min - pad), max: max + pad };
  }

  get resolution() {
    return this.calendar.months?.length ? "day" : "year";
  }

  sliderMoved(final = false) {
    const range = this.range();
    if (!range) return;
    let at = range.min + (Number(this.slider.value) / 1000) * (range.max - range.min);
    // Close to a keyframe: on it, since only there can territories change.
    const near = (this.political?.positions || []).filter((p) => p != null)
      .find((p) => Math.abs(p - at) <= SNAP * (range.max - range.min));
    if (near != null) at = near;
    const date = near != null ? this.political.ordered[this.political.positions.indexOf(near)].date : positionToDate(this.calendar, at, this.resolution);
    if (!this.pendingFrame) {
      this.pendingFrame = requestAnimationFrame(() => {
        this.pendingFrame = 0;
        this.setDate(this.pendingDate, { say: this.pendingFinal });
      });
    }
    this.pendingDate = date;
    this.pendingFinal = final;
  }

  step(direction) {
    const event = stepEvent(this.events, this.political?.at ?? null, direction);
    if (!event) return announce(direction > 0 ? "No later event." : "No earlier event.");
    this.setDate(event.date);
    announce(`${event.kind === "keyframe" ? "Keyframe" : event.label}. ${this.readout()}`);
  }

  async goToDate() {
    const input = worldDateInput(this.calendar, "Date");
    input.set(this.date);
    await formDialog({
      title: "Go to date", submitLabel: "Go",
      fields: [{ control: h("div", { class: "form-field" }, h("span", { class: "form-label" }, "Date"), input.el) }],
      onSubmit: () => {
        const date = input.value();
        if (input.badInput() || (date && position(this.calendar, date) == null)) throw new Error("That date isn't in this world's calendar.");
        this.setDate(date, { say: true });
      },
    });
  }

  // Go to where a step of the map's undo was made. Returns false if it's gone.
  goToTarget(target) {
    if (target === BASE) {
      this.setDate(null);
      return true;
    }
    const keyframe = this.political?.keyframe(target);
    if (!keyframe || keyframe && this.political.positions[this.political.ids.indexOf(target)] == null) return false;
    this.setDate(keyframe.date);
    return true;
  }

  // --- keyframes ---

  editingText() {
    const political = this.political;
    if (!political?.ready) return "Territories are loading.";
    const target = political.target;
    if (target === BASE) return political.ordered.length ? "Editing the base, before the first keyframe." : "Editing the territories.";
    if (target) return `Editing the keyframe at ${formatDate(this.calendar, political.keyframe(target).date)}.`;
    return "Not on a keyframe: territories can't be painted at this date.";
  }

  async addKeyframeHere() {
    const date = this.date;
    if (!this.view.editing) return;
    if (!date) {
      this.view.ctx.notify("Choose a date first: a keyframe goes at the date the timeline is on.");
      return;
    }
    try {
      const doc = await api.post(`${this.view.url}/keyframes`, { date });
      const before = new Set(this.political.ids);
      const keyframe = doc.data.keyframes.find((k) => !before.has(k.id));
      this.view.keyframesChanged(doc, () => this.political.addKeyframe(keyframe));
      this.view.editor.push({ kind: "keyframe", op: "add", keyframe, bytes: 64 });
      announce(`Keyframe added at ${formatDate(this.calendar, keyframe.date)}. Territories painted now change from this date.`);
    } catch (error) {
      this.view.ctx.notify(`Couldn't add a keyframe. ${error.message}`);
    }
  }

  openKeyframeMenu() {
    const keyframe = this.political?.current;
    openMenu(this.keyframeMenu, [
      { label: "Change this keyframe's date…", icon: "pen", disabled: !keyframe || !this.view.editing, onSelect: () => this.moveKeyframe(keyframe) },
      { label: "Delete this keyframe…", icon: "trash", danger: true, disabled: !keyframe || !this.view.editing, onSelect: () => this.deleteKeyframe(keyframe) },
    ], { label: "Keyframe" });
  }

  async moveKeyframe(keyframe) {
    const input = worldDateInput(this.calendar, "Date");
    input.set(keyframe.date);
    await formDialog({
      title: "Keyframe's date", submitLabel: "Change date",
      fields: [{ control: h("div", { class: "form-field" }, h("span", { class: "form-label" }, "Date"), input.el) }],
      onSubmit: async () => {
        const date = input.value();
        if (!date || input.badInput()) throw new Error("A keyframe needs a date.");
        await this.serverMove(keyframe.id, date);
        this.view.editor.push({ kind: "keyframe", op: "move", id: keyframe.id, from: keyframe.date, to: date, bytes: 64 });
        this.setDate(date, { say: true });
      },
    });
  }

  async serverMove(id, date) {
    const doc = await api.patch(`${this.view.url}/keyframes/${encodeURIComponent(id)}`, { date });
    this.view.keyframesChanged(doc, () => this.political.moveKeyframe(id, date));
  }

  async deleteKeyframe(keyframe) {
    await this.view.save();   // what's painted at it is stored first, so undo brings back all of it
    const count = this.political.held.get(keyframe.id)?.size || 0;
    const sure = await confirmDialog({
      title: "Delete keyframe?",
      message: `The keyframe at ${formatDate(this.calendar, keyframe.date)} goes, with the territory changed at it `
        + `(${plural(count, "part")} of the map). From that date the map shows what the keyframe before it shows. Undo (Ctrl+Z on the map) brings it back while this map is open.`,
      confirmLabel: "Delete keyframe",
    });
    if (!sure) return;
    try {
      const removed = await this.serverDelete(keyframe.id);
      this.view.editor.push({ kind: "keyframe", op: "delete", keyframe: removed.keyframe, chunks: removed.chunks, bytes: removed.chunks.size * 8192 + 64 });
      announce(`Keyframe deleted. ${this.readout()}`);
    } catch (error) {
      this.view.ctx.notify(`Couldn't delete the keyframe. ${error.message}`);
    }
  }

  async serverDelete(id) {
    const doc = await api.delete(`${this.view.url}/keyframes/${encodeURIComponent(id)}`);
    let removed = null;
    this.view.keyframesChanged(doc, () => {
      const result = this.political.removeKeyframe(id);
      removed = result.removed;
      return result.changed;
    });
    return removed;
  }

  async serverRestore(keyframe, chunks) {
    const doc = await api.post(`${this.view.url}/keyframes`, { id: keyframe.id, date: keyframe.date });
    this.view.keyframesChanged(doc, () => this.political.addKeyframe(keyframe, chunks));
    this.view.editor.saveSoon(0);
  }

  // Undo and redo of a keyframe step (map/editor.js).
  applyKeyframeStep(step, forward) {
    const run = async () => {
      if (step.op === "add") {
        if (forward) await this.serverRestore(step.keyframe, null);
        else await this.serverDelete(step.keyframe.id);
      } else if (step.op === "delete") {
        if (forward) await this.serverDelete(step.keyframe.id);
        else await this.serverRestore(step.keyframe, step.chunks);
      } else if (step.op === "move") {
        await this.serverMove(step.id, forward ? step.to : step.from);
        this.setDate(forward ? step.to : step.from);
      }
    };
    run().catch((error) => this.view.ctx.notify(`Couldn't undo that. ${error.message}`));
  }

  // --- where positions come from ---

  async setSource(id) {
    if (!this.view.editing) return;
    try {
      const doc = await api.patch(docUrl(this.view.ctx, this.view.id), { data: { positions_from: id } });
      this.view.doc = doc;
      this.view.ctx.store.setDocument(doc, this.view);
      await this.loadSources();
    } catch (error) {
      this.view.ctx.notify(`Couldn't change where positions come from. ${error.message}`);
    }
  }

  // --- showing it ---

  readout() {
    const date = this.date;
    const when = date ? formatDate(this.calendar, date) : "Base";
    return `${when}. ${this.editingText()}`;
  }

  render() {
    const political = this.political, calendar = this.calendar;
    const date = this.date;
    this.dateButton.textContent = date ? formatDate(calendar, date) : "Base";
    this.baseButton.classList.toggle("is-on", !date);
    this.baseButton.setAttribute("aria-pressed", String(!date));
    const range = this.range();
    this.slider.disabled = !range;
    if (range) {
      const at = political?.at ?? range.min;
      this.slider.value = String(Math.round(((at - range.min) / (range.max - range.min)) * 1000));
      this.slider.setAttribute("aria-valuetext", date ? formatDate(calendar, date) : "Base");
      const marks = [
        ...(political?.ordered || []).map((k, i) => ({ at: political.positions[i], kind: "keyframe", title: `Keyframe, ${formatDate(calendar, k.date)}` })),
        ...this.events.filter((e) => e.kind !== "keyframe").map((e) => ({ at: e.at, kind: e.kind, title: e.label })),
      ].filter((m) => m.at != null);
      this.marks.replaceChildren(...marks.map((m) => h("span", {
        class: `map-tl-mark is-${m.kind}`, title: m.title, style: { left: `${(((m.at - range.min) / (range.max - range.min)) * 100).toFixed(2)}%` },
      })));
    } else this.marks.replaceChildren();
    this.prevButton.disabled = !stepEvent(this.events, political?.at ?? null, -1);
    this.nextButton.disabled = !stepEvent(this.events, political?.at ?? null, 1);

    this.editing.textContent = this.editingText();
    const between = political?.ready && !political.target;
    this.addButton.hidden = !this.view.editing || !date || Boolean(political?.current);
    this.addButton.classList.toggle("is-on", Boolean(between));
    this.keyframeMenu.hidden = !political?.current;

    // Positions from: the world's timelines.
    const store = this.view.ctx.store;
    const timelines = [...store.documents.values()].filter((d) => d.kind === "timeline").sort((a, b) => a.title.localeCompare(b.title));
    const source = this.sourceId();
    this.sourceSelect.replaceChildren(h("option", { value: NONE }, timelines.length ? "None" : "No timelines"),
      ...timelines.map((t) => h("option", { value: t.id }, t.title)));
    this.sourceSelect.value = source || NONE;
    this.sourceSelect.disabled = !this.view.editing || !timelines.length;
    for (const [button, on] of [[this.peopleButton, this.showPeople], [this.routesButton, this.showRoutes]]) {
      button.classList.toggle("is-on", on);
      button.setAttribute("aria-pressed", String(on));
    }
    this.renderList();
    this.view.renderer?.requestDraw();
  }

  stateText(row) {
    const titleOf = (id) => this.view.ctx.store.getDoc("card", id)?.title || "a deleted card";
    const mapTitle = (id) => this.view.ctx.store.getDoc("map", id)?.title || "another map";
    const where = row.where;
    switch (row.state) {
      case "here": {
        const place = titleOf(row.placeId);
        const via = where.via ? ` (on ${mapTitle(where.on)})` : "";
        return `in ${place}${via}${row.assumed ? ", assumed" : ""}${row.twoPlaces ? "; also in another place" : ""}`;
      }
      case "elsewhere": return `in ${titleOf(row.placeId)}, which isn't on this map`;
      case "no-way": return `in ${titleOf(row.placeId)}, on ${mapTitle(where.on)}; no pin here opens it`;
      case "unborn": return "not yet born";
      case "dead": return "dead by then";
      default: return "place unknown";
    }
  }

  renderList() {
    const source = this.sourceId();
    if (!source) {
      this.listNote.textContent = "Choose a timeline under Positions from to show where its followed cards are.";
      this.list.replaceChildren();
      return;
    }
    if (!this.cards.length) {
      this.listNote.textContent = this.timelineDoc ? "That timeline follows no cards. Choose them in its Overlays menu." : "";
      this.list.replaceChildren();
      return;
    }
    this.listNote.textContent = this.date ? "" : "Choose a date to see where the followed cards are.";
    const rows = this.now?.rows || this.cards.map((card) => ({ card, state: "", where: null }));
    this.list.replaceChildren(...rows.map((row, index) => {
      const colour = this.cardColour(index);
      const route = this.routes.find((r) => r.card.id === row.card.id);
      const name = h("button", { type: "button", class: "map-tl-card", disabled: row.state !== "here" },
        h("span", { class: "map-tl-dot", style: { background: cssRgb(colour) }, "aria-hidden": "true" }), row.card.title);
      name.addEventListener("click", () => {
        if (row.where && row.state === "here") {
          this.view.renderer.centreOn(row.where.x, row.where.y);
          this.view.viewChanged();
        }
      });
      const box = h("input", { type: "checkbox", checked: Boolean(route) && !this.hiddenRoutes.has(row.card.id), disabled: !route,
        "aria-label": `Route of ${row.card.title}` });
      box.addEventListener("change", () => {
        if (box.checked) this.hiddenRoutes.delete(row.card.id);
        else this.hiddenRoutes.add(row.card.id);
        this.view.renderer?.requestDraw();
      });
      return h("li", { class: "map-tl-item" }, name,
        h("span", { class: "map-tl-state" }, row.state ? this.stateText(row) : ""),
        h("label", { class: "map-tl-route", title: route ? "Show this card's route" : "No route: fewer than two places on this map" }, box, "Route"));
    }));
  }

  cardColour(index) {
    return territoryColour(index * 3 + 2, "");
  }

  // Routes and badges, over the map (canvas pixels).
  draw(ctx) {
    if (this.root.hidden || !this.finder) return;
    const r = this.view.renderer, z = r.zoom, scale = window.devicePixelRatio || 1;
    const at = (x, y) => [r.left + x * z, r.top + y * z];
    const index = new Map(this.cards.map((c, i) => [c.id, i]));
    ctx.save();
    if (this.showRoutes) {
      const pos = this.political?.at;
      for (const route of this.routes) {
        if (this.hiddenRoutes.has(route.card.id)) continue;
        const colour = this.cardColour(index.get(route.card.id) ?? 0);
        ctx.lineWidth = 2 * scale;
        for (let i = 1; i < route.stops.length; i += 1) {
          const a = route.stops[i - 1], b = route.stops[i];
          // Travelled by the date: solid; still ahead: dashed.
          ctx.setLineDash(pos != null && b.from <= pos ? [] : [6 * scale, 5 * scale]);
          ctx.strokeStyle = cssRgb(colour, 0.9);
          ctx.beginPath();
          ctx.moveTo(...at(a.x, a.y));
          ctx.lineTo(...at(b.x, b.y));
          ctx.stroke();
        }
        ctx.setLineDash([]);
        ctx.fillStyle = cssRgb(colour);
        for (const stop of route.stops) {
          const [px, py] = at(stop.x, stop.y);
          ctx.beginPath();
          ctx.arc(px, py, 3 * scale, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }
    if (this.showPeople && this.now) {
      const tokens = this.view.tokens;
      ctx.font = `600 ${Math.round(11 * scale)}px system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      for (const group of this.now.groups) {
        const [px, py] = at(group.x, group.y);
        const radius = BADGE * scale, dx = radius * 0.9, dy = -radius * 1.6;   // beside the pin, not over it
        const many = group.rows.length > 1;
        const colour = many ? null : this.cardColour(index.get(group.rows[0].card.id) ?? 0);
        ctx.beginPath();
        ctx.arc(px + dx, py + dy, radius, 0, Math.PI * 2);
        ctx.fillStyle = many ? tokens.ink : cssRgb(colour);
        ctx.fill();
        ctx.lineWidth = 2 * scale;
        ctx.strokeStyle = tokens.paper;
        ctx.stroke();
        ctx.fillStyle = many ? tokens.paper : "#ffffff";
        const text = many ? String(group.rows.length) : (group.rows[0].card.title.trim()[0] || "?").toUpperCase();
        ctx.fillText(text, px + dx, py + dy + 0.5 * scale);
      }
    }
    ctx.restore();
  }

  destroy() {
    clearTimeout(this.saveTimer);
    cancelAnimationFrame(this.pendingFrame);
    this.view.ctx.store.removeEventListener("document", this.onStore);
    this.view.ctx.store.removeEventListener("card", this.onStore);
  }
}
