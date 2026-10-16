// Pieces the board and the outline both draw for a scene: its chips (status,
// point of view, place), the marks of the cards present, and its dates. All
// decorative inside a control whose aria-label reads the scene out (model.js).
import { h, icon, toneStyle } from "../dom.js";
import { cardMark } from "../cardpicker.js";
import { isKnownStatus, PRESENT_SHOWN, whenText } from "./model.js";

function cardChip(store, id, className, prefix) {
  const doc = store.getDoc("card", id);
  return h("span", { class: `pl-chip ${className}${doc ? "" : " is-unknown"}`, style: toneStyle(store.cardType(doc?.type)) },
    prefix, doc ? cardMark(store, doc) : icon("alert", "icon small"), h("span", { class: "pl-chip-text" }, doc?.title || "Unknown card"));
}

// Status (a pill), POV ("POV" then the card) and place (a pin, then the card).
export function sceneChips(store, data, scene) {
  const chips = [];
  if (scene.status) {
    const known = isKnownStatus(data, scene.status);
    chips.push(h("span", { class: `pl-chip pl-status${known ? "" : " is-other"}`, title: known ? null : "Not in this plan's statuses" },
      scene.status, known ? null : h("span", { class: "pl-other" }, " · other")));
  }
  if (scene.pov) chips.push(cardChip(store, scene.pov, "pl-pov", h("span", { class: "pl-chip-label" }, "POV")));
  if (scene.place) chips.push(cardChip(store, scene.place, "pl-place", icon("map-pin", "icon small pl-pin")));
  return chips;
}

// Up to four cards present as small marks, then "+n".
export function presentMarks(store, scene) {
  if (!scene.cards.length) return null;
  const marks = scene.cards.slice(0, PRESENT_SHOWN).map((id) => {
    const doc = store.getDoc("card", id);
    return h("span", { class: `pl-present-mark${doc ? "" : " is-unknown"}`, title: doc?.title || "Unknown card",
      style: toneStyle(store.cardType(doc?.type)) }, doc ? cardMark(store, doc) : icon("alert", "icon small"));
  });
  if (scene.cards.length > PRESENT_SHOWN) marks.push(h("span", { class: "pl-more" }, `+${scene.cards.length - PRESENT_SHOWN}`));
  return h("span", { class: "pl-present" }, marks);
}

export function sceneWhen(calendar, scene) {
  const text = whenText(calendar, scene);
  return text ? h("span", { class: "pl-when" }, text) : null;
}

// What a scene's look depends on, to skip redrawing scenes that haven't changed.
export function sceneSignature(store, data, entry) {
  const { scene, c, s } = entry;
  const look = (id) => {
    const doc = store.getDoc("card", id);
    return doc ? [doc.title, doc.type, doc.thumb || ""] : null;
  };
  return JSON.stringify([scene, c, s, isKnownStatus(data, scene.status), look(scene.pov), look(scene.place),
    scene.cards.slice(0, PRESENT_SHOWN + 1).map(look), scene.cards.length]);
}

// --- role marks: where a card appears (the card's "Appears in" strip, the Matrix) ---

export const ROLE_ORDER = ["pov", "present", "place"];
export const ROLE_WORDS = { pov: "POV", present: "present", place: "setting" };

// The strongest role shapes the mark: POV (filled), present (outlined), setting
// (hatched); none is "absent" (a hairline box). Shapes, never colours.
export function strongestRole(roles) {
  return ROLE_ORDER.find((role) => roles?.includes(role)) || "absent";
}

export function rolesText(roles) {
  const words = ROLE_ORDER.filter((role) => roles.includes(role)).map((role) => ROLE_WORDS[role]);
  return words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

// A small key to the marks, for sighted readers (the cells say it in words).
export function roleLegend({ gap = false, written = false } = {}) {
  const item = (role, text) => h("span", { class: "ap-legend-item" }, h("span", { class: `ap-mark is-${role}`, "aria-hidden": "true" }), text);
  return h("p", { class: "ap-legend", "aria-hidden": "true" },
    item("pov", "POV"), item("present", "present"), item("place", "setting"), item("absent", "absent"),
    gap ? item("absent is-gap", "gap") : null,
    // The Matrix's written (M5): a bar under the shape, in the chapter's text.
    written ? h("span", { class: "ap-legend-item" }, h("span", { class: "ap-written", "aria-hidden": "true" }), "written in the text") : null);
}
