// World styles: the looks in theme.css, chosen per world in World settings.
// The server writes the world's style on <html data-style>; this module switches it
// live (the picker previews before saving) and tells the page it changed.
import { h, uid } from "./dom.js";

// Ids match app/schema_upgrade.py STYLES.
export const STYLES = [
  { id: "classic", name: "Classic" },
  { id: "ember-tide", name: "Ember Tide" },
  { id: "mirage-dusk", name: "Mirage Dusk" },
  { id: "weathered-folio", name: "Weathered Folio" },
  { id: "clearing", name: "Clearing" },
  { id: "firefly-hollow", name: "Firefly Hollow" },
];

export function currentStyle() {
  return document.documentElement.dataset.style || "classic";
}

// Readable tone variants depend on the style, so listeners recompute them.
export function applyStyle(id) {
  if (id === currentStyle()) return;
  document.documentElement.dataset.style = id;
  document.dispatchEvent(new CustomEvent("stylechange", { detail: { style: id } }));
}

/**
 * The Style field for World settings: a radio group of tiles, each drawn in its
 * own style (theme.css applies a style to [data-style-preview]). Native radios
 * give arrow-key movement and the group semantics; `onPick` previews a choice.
 */
export function stylePicker(current, onPick) {
  const legendId = uid("style-");
  const tiles = STYLES.map((style) => {
    const radio = h("input", { type: "radio", name: "style", value: style.id, class: "style-radio" });
    radio.checked = style.id === current;
    radio.addEventListener("change", () => { if (radio.checked) onPick(style.id); });
    return h("label", { class: "style-tile" }, radio,
      h("span", { class: "style-sample", "data-style-preview": style.id, "aria-hidden": "true" },
        h("span", { class: "style-sample-name" }, style.name),
        h("span", { class: "style-swatches" },
          ...[1, 2, 3].map((n) => h("span", { class: "style-swatch", style: { "--swatch": `var(--tone-${n})` } })))),
      h("span", { class: "visually-hidden" }, style.name));
  });
  return h("fieldset", { class: "form-field style-field", "aria-labelledby": legendId },
    h("legend", { id: legendId, class: "style-legend" }, "Style"),
    h("div", { class: "style-tiles" }, tiles));
}
