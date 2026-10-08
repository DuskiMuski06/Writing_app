// Writing a word in its language's script: the one entry point views use.
//
// A language is either a saved document ({id, data: {script, letter_maps, …}}) or
// an entry of the detection index ({id, script, letter_maps, …}). Three paths:
//   built-in script  tokenise by the glyph map, fuse pairs, draw an <svg>
//   "font"           the font map turns the spelling into text the font draws
//   "none"           nothing to draw (Latin letters only): returns null
// Every result is role="img" with the Latin spelling as its name.
import { h, icon } from "../dom.js";
import { fontFamily, loadFont } from "./font.js";
import { getScript } from "./registry.js";
import { fuse, mapToText, tokenize } from "./tokenize.js";
import "./vellum.js";
import "./dune.js";
import "./maya.js";
import "./aztec.js";

export { allScripts, getScript } from "./registry.js";

const settingsOf = (language) => language?.data || language || {};

function label(el, spelling) {
  el.setAttribute("role", "img");
  el.setAttribute("aria-label", spelling);
  return el;
}

/** The units a built-in script draws for a spelling, and the letters it skipped. */
export function glyphUnits(language, spelling) {
  const settings = settingsOf(language);
  const { units, unmapped } = tokenize(spelling, settings.letter_maps?.glyph);
  return { units: fuse(units, settings.fused_pairs), unmapped };
}

/** Letters a built-in script can't draw for this spelling (for the word editor's notice). */
export function unmappedLetters(language, spelling) {
  const script = getScript(settingsOf(language).script);
  return script ? glyphUnits(language, spelling).unmapped : [];
}

function builtinWord(script, language, spelling) {
  const el = script.renderWord(glyphUnits(language, spelling).units);
  el.classList.add("script-word");
  el.dataset.script = script.id;
  el.setAttribute("focusable", "false");
  return label(el, spelling);
}

function fontWord(language, spelling, worldId) {
  const settings = settingsOf(language);
  const el = label(h("span", { class: "script-word script-font" }), spelling);
  const entry = settings.font && worldId ? loadFont(worldId, language.id, settings.font) : null;
  const show = () => {
    const state = entry?.state || "error";
    el.dataset.state = state;
    if (state === "ready") {
      el.style.fontFamily = `"${fontFamily(language.id, settings.font)}"`;
      el.textContent = mapToText(spelling, settings.letter_maps?.font);
    } else if (state === "error") {
      el.style.removeProperty("font-family");
      el.replaceChildren(icon("alert", "icon small"), spelling);
      el.title = "This language's font couldn't be loaded.";
      el.setAttribute("aria-label", `${spelling} (its font couldn't be loaded)`);
    } else {
      el.textContent = spelling;  // the Latin spelling until the font is ready
    }
  };
  show();
  if (entry?.state === "loading") entry.ready.then(show);
  return el;
}

/**
 * The spelling written in the language's script, or null for "Latin letters only".
 * `worldId` is needed for uploaded fonts. Size it with CSS (font-size or height).
 */
export function writeWord(language, spelling, { worldId } = {}) {
  const settings = settingsOf(language);
  if (settings.script === "font") return fontWord(language, spelling, worldId);
  const script = getScript(settings.script);
  return script ? builtinWord(script, language, spelling) : null;
}

/** One glyph slot of a built-in script, for pickers. Decorative: label it in context. */
export function glyphTile(scriptId, slot) {
  const script = getScript(scriptId);
  if (!script) return null;
  const el = script.renderGlyph(slot);
  el.classList.add("script-glyph");
  el.setAttribute("aria-hidden", "true");
  el.setAttribute("focusable", "false");
  return el;
}
