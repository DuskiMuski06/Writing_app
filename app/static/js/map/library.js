// A world's map library in the browser: its terrains and stamps (built-in and
// its own), loaded once per world and shared by every map open in this window,
// and the two dialogs that change it. The server side is routes/maps.py
// (/map-library/…).
//
// "change" is dispatched after anything changes, with detail "terrains" or
// "stamps": open maps restyle or redraw their stamps.
import { ApiError, api, urls } from "../api.js";
import { formDialog } from "../dialogs.js";
import { h, uid } from "../dom.js";
import { spriteFromRows } from "./stamps.js";

const MIN_RAMP = 3, MAX_RAMP = 6;
const DEFAULT_RAMP = ["#5c7a5c", "#6f8f6f", "#84a584"];
const libraries = new Map();   // world id -> MapLibrary

export function libraryFor(worldId) {
  if (!libraries.has(worldId)) libraries.set(worldId, new MapLibrary(worldId));
  return libraries.get(worldId);
}

async function upload(url, method, file, fields = {}) {
  const body = new FormData();
  body.append("file", file);
  for (const [key, value] of Object.entries(fields)) body.append(key, value);
  const response = await fetch(url, { method, body }).catch(() => { throw new ApiError(0, "Can't reach the server."); });
  const answer = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = answer?.detail;
    const words = detail?.errors ? Object.values(detail.errors).join(" ") : (typeof detail === "string" ? detail : response.statusText);
    throw new ApiError(response.status, words);
  }
  return answer;
}

export class MapLibrary extends EventTarget {
  constructor(worldId) {
    super();
    this.worldId = worldId;
    this.url = `${urls.world(worldId)}/map-library`;
    this.terrains = [];
    this.stamps = [];
    this.shore = "#d8c690";
    this.foam = "#e6f2f4";
    this.sea = ["#4b95b3"];
    this.river = "#3f88b4";
    this.depthStep = 12;
    this.look = null;           // how terrain looks by day and by night (app/map_data/looks.json), or null: the plain rules
    this.sprites = new Map();   // stamp id -> a canvas or bitmap
    this.pinIcons = [];         // the world's own: [{ id, name, file, width, height }]
    this.pinSprites = new Map();   // pin icon id -> a bitmap
    this.travel = { builtin_units: [], units: [], modes: [] };
    this.loading = null;
  }

  // Everything, once; later calls share the first answer. Pin icons and travel
  // modes never stop a map opening: without them pins are shapes and the ruler
  // gives distances only.
  load() {
    const optional = (promise) => promise.catch(() => {});
    this.loading ??= Promise.all([this.loadTerrains(), this.loadStamps(), optional(this.loadPinIcons()), optional(this.loadTravel())]).then(() => this, (error) => {
      this.loading = null;   // the next map to open tries again
      throw error;
    });
    return this.loading;
  }

  async loadTerrains() {
    const data = await api.get(`${this.url}/terrains`);
    this.terrains = data.terrains;
    this.shore = data.shore;
    this.foam = data.foam;
    this.sea = data.sea;
    this.river = data.river;
    this.depthStep = data.depth_step;
    this.look = data.look || null;
  }

  async loadStamps() {
    const data = await api.get(`${this.url}/stamps`);
    this.stamps = data.stamps;
    for (const stamp of this.stamps) {
      if (this.sprites.has(stamp.id)) continue;
      if (stamp.builtin) this.sprites.set(stamp.id, spriteFromRows(stamp.rows, stamp.palette));
      else this.loadPicture(stamp.id);
    }
    for (const id of [...this.sprites.keys()]) if (!this.stamps.some((stamp) => stamp.id === id)) this.sprites.delete(id);
  }

  // One of the world's own stamps: its picture arrives after the list does.
  async loadPicture(id) {
    try {
      const response = await fetch(`${this.url}/stamps/${encodeURIComponent(id)}/picture`);
      if (!response.ok) return;
      this.sprites.set(id, await createImageBitmap(await response.blob()));
      this.changed("stamps");
    } catch {
      // It stays a plain mark on the map; the next load tries again.
    }
  }

  // --- pin icons (the world's own; the shapes are built in) and travel ---

  async loadPinIcons() {
    const data = await api.get(`${this.url}/pin-icons`);
    this.pinIcons = data.icons;
    for (const icon of this.pinIcons) {
      if (this.pinSprites.has(icon.id)) continue;
      fetch(`${this.url}/pin-icons/${encodeURIComponent(icon.id)}/picture`)
        .then((response) => (response.ok ? response.blob() : null))
        .then((blob) => blob && createImageBitmap(blob))
        .then((bitmap) => {
          if (!bitmap) return;
          this.pinSprites.set(icon.id, bitmap);
          this.changed("pin-icons");
        })
        .catch(() => {});   // drawn as a dot until it loads
    }
  }

  async addPinIcon(file, name) {
    const icon = await upload(`${this.url}/pin-icons`, "POST", file, { name });
    await this.loadPinIcons();
    this.changed("pin-icons");
    return icon;
  }

  async renamePinIcon(id, name) {
    await api.patch(`${this.url}/pin-icons/${encodeURIComponent(id)}`, { name });
    await this.loadPinIcons();
    this.changed("pin-icons");
  }

  async deletePinIcon(id) {
    await api.delete(`${this.url}/pin-icons/${encodeURIComponent(id)}`);
    this.pinSprites.delete(id);
    await this.loadPinIcons();
    this.changed("pin-icons");
  }

  async loadTravel() {
    this.travel = await api.get(`${this.url}/travel`);
  }

  async saveTravel(travel) {
    this.travel = await api.put(`${this.url}/travel`, travel);
    this.changed("travel");
    return this.travel;
  }

  terrain(id) { return this.terrains.find((terrain) => terrain.id === id) || null; }
  stamp(id) { return this.stamps.find((stamp) => stamp.id === id) || null; }
  sprite(id) { return this.sprites.get(id) || null; }

  changed(what) {
    this.dispatchEvent(new CustomEvent("change", { detail: what }));
  }

  // --- terrains ---

  async saveTerrain(id, fields, pattern) {
    let terrain = id ? await api.patch(`${this.url}/terrains/${encodeURIComponent(id)}`, fields) : await api.post(`${this.url}/terrains`, fields);
    try {
      if (pattern === null) terrain = await api.delete(`${this.url}/terrains/${encodeURIComponent(terrain.id)}/pattern`);
      else if (pattern) terrain = await upload(`${this.url}/terrains/${encodeURIComponent(terrain.id)}/pattern`, "PUT", pattern);
    } finally {
      await this.loadTerrains();
      this.changed("terrains");
    }
    return terrain;
  }

  async deleteTerrain(id) {
    await api.delete(`${this.url}/terrains/${encodeURIComponent(id)}`);
    await this.loadTerrains();
    this.changed("terrains");
  }

  // --- stamps ---

  async addStamp(file, name) {
    const stamp = await upload(`${this.url}/stamps`, "POST", file, { name });
    await this.loadStamps();
    this.changed("stamps");
    return stamp;
  }

  async renameStamp(id, name) {
    await api.patch(`${this.url}/stamps/${encodeURIComponent(id)}`, { name });
    await this.loadStamps();
    this.changed("stamps");
  }

  async deleteStamp(id) {
    await api.delete(`${this.url}/stamps/${encodeURIComponent(id)}`);
    await this.loadStamps();
    this.changed("stamps");
  }
}

// A terrain's ramp as a CSS background: its colours side by side, dark to light.
export function rampBackground(ramp) {
  const share = 100 / ramp.length;
  return `linear-gradient(90deg, ${ramp.map((colour, i) => `${colour} ${i * share}% ${(i + 1) * share}%`).join(", ")})`;
}

// Make a terrain of the world's own, or change one (`terrain`). Resolves with
// the saved terrain, or null if dismissed.
export async function terrainDialog(library, terrain = null) {
  const ramp = [...(terrain?.ramp || DEFAULT_RAMP)];
  const rampRow = h("div", { class: "map-ramp", role: "group", "aria-label": "Colours, dark to light" });
  const addColour = h("button", { type: "button", class: "button ghost small" }, "Add a colour");
  const removeColour = h("button", { type: "button", class: "button ghost small" }, "Remove the last");
  const drawRamp = () => {
    rampRow.replaceChildren(...ramp.map((colour, index) => {
      const input = h("input", { type: "color", value: colour, "aria-label": `Colour ${index + 1} of ${ramp.length}` });
      input.addEventListener("input", () => { ramp[index] = input.value; });
      return input;
    }));
    addColour.disabled = ramp.length >= MAX_RAMP;
    removeColour.disabled = ramp.length <= MIN_RAMP;
  };
  addColour.addEventListener("click", () => { ramp.push(ramp[ramp.length - 1]); drawRamp(); });
  removeColour.addEventListener("click", () => { ramp.pop(); drawRamp(); });
  drawRamp();

  const priorityId = uid("f-"), outlineId = uid("f-"), patternId = uid("f-");
  const priority = h("input", { id: priorityId, name: "priority", type: "number", min: 0, max: 1000, step: 1, required: true, value: String(terrain?.priority ?? 30) });
  const water = h("input", { type: "checkbox", name: "is_water", checked: Boolean(terrain?.is_water) });
  const dry = h("input", { type: "checkbox", name: "keep_above_water", checked: Boolean(terrain?.keep_above_water) });
  const outlined = h("input", { type: "checkbox", checked: Boolean(terrain?.outline) });
  const outline = h("input", { id: outlineId, type: "color", value: terrain?.outline || "#2e2a27", "aria-label": "Outline colour" });
  const file = h("input", { id: patternId, type: "file", accept: "image/png" });
  const dropPattern = h("input", { type: "checkbox" });
  let saved = null;
  const values = await formDialog({
    title: terrain ? "Edit terrain" : "New terrain",
    submitLabel: terrain ? "Save" : "Create",
    fields: [
      { name: "name", label: "Name", required: true, value: terrain?.name || "" },
      { control: h("div", { class: "form-field" }, h("span", { class: "form-label" }, "Colours, dark to light (3 to 6)"), rampRow,
        h("div", { class: "map-ramp-buttons" }, addColour, removeColour)) },
      { control: h("div", { class: "form-field" }, h("label", { for: priorityId }, "Blend priority (0 to 1000)"), priority,
        h("p", { class: "form-hint" }, "Where two terrains meet, the one with the higher number spreads a little into the other.")) },
      { control: h("label", { class: "form-check" }, water, h("span", {}, "This is water (it gets a shoreline against land)")) },
      { control: h("label", { class: "form-check" }, dry, h("span", {}, "Stays dry below the sea level (for land only)")) },
      { control: h("div", { class: "form-field map-outline-field" },
        h("label", { class: "form-check" }, outlined, h("span", {}, "Draw an outline where it meets lower terrain")), outline) },
      { control: h("div", { class: "form-field" }, h("label", { for: patternId }, "Pattern (optional): a PNG of up to 32 × 32 pixels, repeated"), file,
        terrain?.pattern ? h("label", { class: "form-check" }, dropPattern, h("span", {}, "Remove the pattern it has now")) : null,
        h("p", { class: "form-hint" }, "With a pattern, the colours above are still used at its edges.")) },
    ],
    onSubmit: async ({ name }) => {
      const fields = {
        name, ramp, priority: Number(priority.value), is_water: water.checked, keep_above_water: dry.checked && !water.checked,
        outline: outlined.checked ? outline.value : "",
      };
      const pattern = file.files[0] || (dropPattern.checked ? null : undefined);
      try {
        saved = await library.saveTerrain(terrain?.id || "", fields, pattern);
      } catch (error) {
        // The terrain itself may have been made before its pattern was refused.
        throw new Error(error.detail?.errors ? Object.values(error.detail.errors).join(" ") : error.message);
      }
    },
  });
  return values ? saved : null;
}

// Upload a stamp: a PNG of up to 128 x 128 pixels. Resolves with it, or null.
export async function stampDialog(library) {
  const fileId = uid("f-");
  const file = h("input", { id: fileId, type: "file", accept: "image/png", required: true });
  let saved = null;
  const values = await formDialog({
    title: "Upload a stamp",
    submitLabel: "Upload",
    fields: [
      { control: h("div", { class: "form-field" }, h("label", { for: fileId }, "Picture: a PNG of up to 128 × 128 pixels"), file,
        h("p", { class: "form-hint" }, "One pixel of the picture covers one cell of a map. Clear pixels stay clear.")) },
      { name: "name", label: "Name", required: true, value: "" },
    ],
    onSubmit: async ({ name }) => {
      if (!file.files[0]) throw new Error("Choose a picture first.");
      try {
        saved = await library.addStamp(file.files[0], name);
      } catch (error) {
        throw new Error(error.detail?.errors ? Object.values(error.detail.errors).join(" ") : error.message);
      }
    },
  });
  return values ? saved : null;
}
