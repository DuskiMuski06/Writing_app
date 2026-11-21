// A map's relief in its pane: the row of settings that change how the ground
// is drawn (sea level, the light's direction, hillshade bands, contour lines;
// the time of day is one of the map's settings too, switched from the toolbar),
// and the water's sparkle animation. The settings are the map's own (its
// manifest, saved by map/view.js); the animation is each person's choice,
// kept in this browser.
import { announce, h } from "../dom.js";
import { cellHash } from "./terrain.js";
import { LIGHT_NAMES } from "./shading.js";

export const RELIEF_FIELDS = ["sea_level", "light", "shade_bands", "contour_every", "time_of_day"];
const CONTOURS = [0, 4, 8, 12, 16, 24, 32, 48, 64];
const PREFERENCES = "worldbuilder:map-view";
const TICK = 250;          // ms between the water's steps
const STILL = 300;         // ms the view must have been still before the water moves again
const MAX_SPOTS = 20_000;

// The relief settings of a map's manifest, with their defaults.
export function reliefOf(data) {
  return {
    sea_level: data.sea_level ?? 0,
    light: data.light || "nw",
    shade_bands: data.shade_bands ?? 3,
    contour_every: data.contour_every ?? 0,
    time_of_day: data.time_of_day === "night" ? "night" : "day",
  };
}

function loadPreferences() {
  try {
    return JSON.parse(localStorage.getItem(PREFERENCES) || "{}") || {};
  } catch {
    return {};
  }
}

const capital = (text) => text[0].toUpperCase() + text.slice(1);

export class ReliefBar {
  // view: the MapView (its setRelief takes a change). onAnimate(on): the
  // water animation switched.
  constructor(view, { onAnimate }) {
    this.view = view;
    const field = (label, control) => h("label", { class: "map-option map-relief-field" }, h("span", { class: "map-option-label" }, label), control);

    this.seaRange = h("input", { type: "range", class: "map-range", min: 0, max: 255, step: 1, value: "0", "aria-label": "Sea level, 0 to 255" });
    this.seaNumber = h("input", { type: "number", class: "map-number", min: 0, max: 255, step: 1, value: "0", "aria-label": "Sea level, as a number" });
    this.seaRange.addEventListener("input", () => this.setSea(Number(this.seaRange.value)));
    this.seaNumber.addEventListener("change", () => this.setSea(Number(this.seaNumber.value)));

    this.lightSelect = h("select", { class: "map-select", "aria-label": "Light from" },
      Object.entries(LIGHT_NAMES).map(([id, name]) => h("option", { value: id }, capital(name))));
    this.lightSelect.addEventListener("change", () => view.setRelief({ light: this.lightSelect.value }));

    this.bandsSelect = h("select", { class: "map-select", "aria-label": "Hillshade" },
      h("option", { value: "0" }, "Off"), [2, 3, 4, 5].map((n) => h("option", { value: String(n) }, `${n} bands`)));
    this.bandsSelect.addEventListener("change", () => view.setRelief({ shade_bands: Number(this.bandsSelect.value) }));

    this.contourSelect = h("select", { class: "map-select", "aria-label": "Contour lines" });
    this.contourSelect.addEventListener("change", () => view.setRelief({ contour_every: Number(this.contourSelect.value) }));

    this.animate = Boolean(loadPreferences().animateWater);
    this.animateButton = h("button", { type: "button", class: "button ghost small cv-toggle", "aria-pressed": "false",
      title: "Water sparkles a little. Only in this browser; it stops while the view moves." }, "Animate water");
    this.animateButton.addEventListener("click", () => {
      this.animate = !this.animate;
      try {
        localStorage.setItem(PREFERENCES, JSON.stringify({ ...loadPreferences(), animateWater: this.animate }));
      } catch {
        // Only a convenience.
      }
      this.showAnimate();
      onAnimate(this.animate);
      announce(this.animate ? "Water animation on." : "Water animation off.");
    });

    this.settings = [this.seaRange, this.seaNumber, this.lightSelect, this.bandsSelect, this.contourSelect];
    this.root = h("div", { class: "rel-toolbar map-relief", role: "group", "aria-label": "Relief", hidden: true },
      field("Sea level", h("span", { class: "map-sea" }, this.seaRange, this.seaNumber)),
      field("Light from", this.lightSelect),
      field("Hillshade", this.bandsSelect),
      field("Contours", this.contourSelect),
      h("span", { class: "rel-spacer" }), this.animateButton);
    this.showAnimate();
  }

  setSea(value) {
    const level = Math.max(0, Math.min(255, Math.round(value) || 0));
    this.seaRange.value = String(level);
    this.seaNumber.value = String(level);
    this.view.setRelief({ sea_level: level });
  }

  showAnimate() {
    this.animateButton.setAttribute("aria-pressed", String(this.animate));
    this.animateButton.classList.toggle("is-on", this.animate);
  }

  // The settings as the map has them; only the editing view may change them.
  show(relief, editing) {
    this.seaRange.value = String(relief.sea_level);
    this.seaNumber.value = String(relief.sea_level);
    this.lightSelect.value = relief.light;
    this.bandsSelect.value = String(relief.shade_bands);
    const steps = CONTOURS.includes(relief.contour_every) ? CONTOURS : [...CONTOURS, relief.contour_every].sort((a, b) => a - b);
    this.contourSelect.replaceChildren(...steps.map((n) => h("option", { value: String(n) }, n ? `Every ${n} levels` : "Off")));
    this.contourSelect.value = String(relief.contour_every);
    for (const control of this.settings) control.disabled = !editing;
  }
}

// Sparkles on the water in view: a few cells, fixed by a hash of their place,
// light up in turn. Found again only once the view has been still a moment, and
// not drawn at all while it moves, so panning and zooming cost nothing.
export class WaterAnimation {
  constructor(view) {
    this.view = view;
    this.timer = null;
    this.phase = 0;
    this.spots = null;       // [x, y, phase, …] in cells
    this.key = "";
  }

  set(on) {
    if (on && !this.timer) this.timer = setInterval(() => this.tick(), TICK);
    if (!on && this.timer) {
      clearInterval(this.timer);
      this.timer = null;
      this.spots = null;
      this.view.renderer?.requestDraw();
    }
  }

  // What the spots were found for: where the view is, how the ground is drawn, the cells.
  currentKey() {
    const { renderer: r, editor } = this.view;
    return `${r.left},${r.top},${r.zoom},${r.canvas.width},${r.canvas.height},${this.view.styleVersion},${editor.version}`;
  }

  tick() {
    const { view } = this, r = view.renderer;
    if (!r || !view.loaded || document.hidden || view.heightView) return;
    if (view.drag || view.painting != null || performance.now() - view.lastMoved < STILL) return;
    const key = this.currentKey();
    if (key !== this.key) {
      this.spots = this.find();
      this.key = key;
    }
    if (!this.spots.length) return;
    this.phase = (this.phase + 1) % 4;
    r.requestDraw();
  }

  // Water cells in view, about one in 32 of the cells a screen pixel shows,
  // spread by a hash so they don't line up.
  find() {
    const { renderer: r, model } = this.view, style = r.style;
    const per = Math.max(1, Math.ceil(1 / r.zoom));   // cells a screen pixel shows (whole halves below 100%)
    const lattice = per * 4;
    const from = r.cellAt(0, 0), to = r.cellAt(r.canvas.width, r.canvas.height);
    const gx0 = Math.max(0, Math.floor(from.x / lattice)), gy0 = Math.max(0, Math.floor(from.y / lattice));
    const gx1 = Math.ceil(Math.min(model.width, to.x) / lattice), gy1 = Math.ceil(Math.min(model.height, to.y) / lattice);
    const spots = [];
    const sea = style.seaLevel, river = model.river;
    for (let gy = gy0; gy < gy1; gy += 1) {
      for (let gx = gx0; gx < gx1; gx += 1) {
        const hash = cellHash(gx, gy, 0x51a7);
        if (hash & 1) continue;
        const x = gx * lattice + ((hash >>> 1) % lattice), y = gy * lattice + ((hash >>> 9) % lattice);
        if (x >= model.width || y >= model.height) continue;
        const at = y * model.stride + x, terrain = model.terrain[at];
        const wet = style.water[terrain] || (model.elevation[at] < sea && !style.keep[terrain]) || (river && river[at]);
        if (!wet) continue;
        spots.push(x - (x % per), y - (y % per), (hash >>> 17) & 3);
        if (spots.length >= MAX_SPOTS * 3) return spots;
      }
    }
    return spots;
  }

  draw(ctx) {
    if (!this.timer || !this.spots?.length || this.key !== this.currentKey()) return;
    const r = this.view.renderer, z = r.zoom;
    const size = Math.max(1, z);
    ctx.save();
    ctx.fillStyle = this.view.foamColour;
    ctx.globalAlpha = 0.85;
    for (let i = 0; i < this.spots.length; i += 3) {
      if (this.spots[i + 2] !== this.phase) continue;
      ctx.fillRect(Math.floor(r.left + this.spots[i] * z), Math.floor(r.top + this.spots[i + 1] * z), size, size);
    }
    ctx.restore();
  }

  destroy() {
    this.set(false);
  }
}
