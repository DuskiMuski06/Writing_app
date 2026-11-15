// Maps: documents of kind "map", painted as pixel art on a square grid
// (app/maps.py). The pane itself is map/view.js; this is how a map is created,
// named, resized and deleted.
import { api, urls } from "../api.js";
import { deleteDoc, renameDoc } from "../docactions.js";
import { confirmDialog, formDialog } from "../dialogs.js";
import { announce, h, icon, uid } from "../dom.js";
import { moveToFolderMenu } from "../folders.js";
import { MapView } from "../map/view.js";
import { registerKind } from "./index.js";

const MIN_SIDE = 64, MAX_SIDE = 4096, DEFAULT_SIDE = 512;
const ANCHORS = [
  ["nw", "Top left"], ["n", "Top"], ["ne", "Top right"],
  ["w", "Left"], ["c", "Middle"], ["e", "Right"],
  ["sw", "Bottom left"], ["s", "Bottom"], ["se", "Bottom right"],
];

const mapsUrl = (ctx) => `${urls.world(ctx.store.worldId)}/maps`;

function side(value, what) {
  const number = Number(String(value).trim());
  if (!Number.isInteger(number) || number < MIN_SIDE || number > MAX_SIDE) {
    throw new Error(`The ${what} must be a whole number from ${MIN_SIDE} to ${MAX_SIDE} cells.`);
  }
  return number;
}

// Width and height, side by side, as part of a form.
function sizeFields(width, height) {
  const widthId = uid("f-"), heightId = uid("f-");
  const input = (id, name, value) => h("input", { id, name, type: "number", min: MIN_SIDE, max: MAX_SIDE, step: 1, required: true, value: String(value), autocomplete: "off" });
  return h("div", { class: "map-size-fields" },
    h("div", { class: "form-field" }, h("label", { for: widthId }, "Width (cells)"), input(widthId, "width", width)),
    h("div", { class: "form-field" }, h("label", { for: heightId }, "Height (cells)"), input(heightId, "height", height)));
}

async function createMap(ctx) {
  let doc = null;
  await formDialog({
    title: "New map",
    submitLabel: "Create",
    fields: [
      { name: "title", label: "Name", required: true, value: `${ctx.store.world?.name || "World"} map` },
      { control: sizeFields(DEFAULT_SIDE, DEFAULT_SIDE) },
      { control: h("p", { class: "form-hint" }, `From ${MIN_SIDE} to ${MAX_SIDE} cells each way. The size can be changed later.`) },
    ],
    onSubmit: async ({ title, width, height }) => {
      doc = await api.post(mapsUrl(ctx), { title, width: side(width, "width"), height: side(height, "height") });
    },
  });
  if (!doc) return null;
  await ctx.store.refreshDocuments();
  ctx.open("map", doc.id, { focus: true });
  return doc;
}

const lostText = (lost) => [
  lost.cells && `${lost.cells.toLocaleString()} painted ${lost.cells === 1 ? "cell" : "cells"}`,
  lost.territory && `${lost.territory.toLocaleString()} ${lost.territory === 1 ? "cell" : "cells"} of territory`,
  lost.pins && `${lost.pins.toLocaleString()} ${lost.pins === 1 ? "pin" : "pins"}`,
  lost.stamps && `${lost.stamps.toLocaleString()} ${lost.stamps === 1 ? "stamp" : "stamps"}`,
  lost.rivers && `${lost.rivers.toLocaleString()} ${lost.rivers === 1 ? "river" : "rivers"}`,
  lost.regions && `${lost.regions.toLocaleString()} ${lost.regions === 1 ? "region" : "regions"}`,
  lost.paths && `${lost.paths.toLocaleString()} ${lost.paths === 1 ? "path" : "paths"}`,
  lost.labels && `${lost.labels.toLocaleString()} ${lost.labels === 1 ? "label" : "labels"}`,
].filter(Boolean).join(", ");

// Ask for the new size and which part of the picture stays put, then resize.
// Cutting off anything painted or placed is asked about first, and the server
// then keeps the map as it was in the trash.
async function resizeMap(ctx, id) {
  let current;
  try {
    current = (await api.get(`${mapsUrl(ctx)}/${encodeURIComponent(id)}`)).document;
  } catch (error) {
    ctx.notify(`Couldn't open the map. ${error.message}`);
    return;
  }
  const name = uid("anchor-");
  const anchors = h("fieldset", { class: "map-anchor" }, h("legend", {}, "Keep in place"),
    h("div", { class: "map-anchor-grid" }, ANCHORS.map(([value, label]) => h("label", { title: label },
      h("input", { type: "radio", name: "anchor", value, checked: value === "nw", "aria-label": label, "data-group": name }), h("span", { "aria-hidden": "true" })))));
  let request = null;
  const values = await formDialog({
    title: "Resize map",
    submitLabel: "Resize",
    fields: [
      { control: sizeFields(current.data.width, current.data.height) },
      { control: anchors },
      { control: h("p", { class: "form-hint" }, "The map grows or is cut on the other sides. Cutting anything off is asked about first, and the map as it was is kept in the trash.") },
    ],
    onSubmit: async ({ width, height, anchor }) => {
      request = { width: side(width, "width"), height: side(height, "height"), anchor: anchor || "nw" };
    },
  });
  if (!values || !request) return;
  const url = `${mapsUrl(ctx)}/${encodeURIComponent(id)}/resize`;
  await ctx.store.flushAll().catch(() => {});   // what's painted goes out before the cells move
  try {
    let doc, cut = false;
    try {
      doc = await api.post(url, request);
    } catch (error) {
      if (error.status !== 409 || !error.detail?.lost) throw error;
      const sure = await confirmDialog({
        title: "Cut off part of the map?",
        message: `That size cuts off ${lostText(error.detail.lost)}. A resize can't be undone, so the map as it is now goes to the trash first, where it's kept for ${error.detail.keep_days || 60} days.`,
        confirmLabel: "Resize and cut off",
      });
      if (!sure) return;
      doc = await api.post(url, { ...request, confirm: true });
      cut = true;
    }
    ctx.store.setDocument(doc);
    announce(`Resized to ${doc.data.width} by ${doc.data.height} cells.${cut ? " The map as it was is in the trash." : ""}`);
  } catch (error) {
    ctx.notify(`Couldn't resize the map. ${error.message}`);
  }
}

// Choose the map this one sits inside (or none). The server refuses a loop.
async function setParentMap(ctx, id) {
  const current = ctx.store.getDoc("map", id);
  let parentId = current?.data?.parent_map_id || "";
  try {
    const full = (await api.get(`${mapsUrl(ctx)}/${encodeURIComponent(id)}`)).document;
    parentId = full.data?.parent_map_id || "";
  } catch {
    // The summary's value (if any) will do.
  }
  const others = [...ctx.store.documents.values()].filter((doc) => doc.kind === "map" && doc.id !== id)
    .sort((a, b) => a.title.localeCompare(b.title));
  const selectId = uid("f-");
  const select = h("select", { id: selectId, name: "parent_map_id" },
    h("option", { value: "" }, "None"),
    ...others.map((doc) => h("option", { value: doc.id }, doc.title)));
  select.value = others.some((doc) => doc.id === parentId) ? parentId : "";
  let doc = null;
  const values = await formDialog({
    title: "Parent map",
    submitLabel: "Save",
    fields: [
      { control: h("div", { class: "form-field" }, h("label", { for: selectId }, "Sits inside"), select) },
      { control: h("p", { class: "form-hint" }, "The map this one is a part of, such as a town map inside a region map.") },
    ],
    onSubmit: async ({ parent_map_id }) => {
      doc = await api.post(`${mapsUrl(ctx)}/${encodeURIComponent(id)}/parent`, { parent_map_id: parent_map_id || "" });
    },
  });
  if (!values || !doc) return;
  ctx.store.setDocument(doc);
  const parent = others.find((d) => d.id === doc.data?.parent_map_id);
  announce(parent ? `Parent map set to ${parent.title}.` : "Parent map cleared.");
}

// A map has no "Duplicate" and no version history: its picture is in files of
// its own that neither would carry.
const menuItems = (id, ctx) => [
  { label: "Rename…", icon: "file", hint: "F2", onSelect: () => renameDoc(ctx, "map", id, "map") },
  { label: "Move to folder…", icon: "folder", onSelect: () => moveToFolderMenu("map", id, ctx) },
  { label: "Resize map…", icon: "maximize", onSelect: () => resizeMap(ctx, id) },
  { label: "Parent map…", icon: "tree", onSelect: () => setParentMap(ctx, id) },
  { separator: true },
  { label: "Delete map…", icon: "trash", danger: true, onSelect: () => deleteDoc(ctx, "map", id, {
    noun: "map", message: "Everything painted and placed on it goes with it.",
  }) },
];

registerKind("map", {
  label: "Maps",
  singular: "Map",
  icon: "map",
  fullBleed: true,
  mount: (container, id, ctx) => new MapView(container, id, ctx),
  create: (ctx) => createMap(ctx),
  menuItems,
  rename: (ctx, id) => renameDoc(ctx, "map", id, "map"),
  docIcon: () => icon("map", "icon small"),
});

