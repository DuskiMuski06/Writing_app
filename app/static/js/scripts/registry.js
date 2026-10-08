// Every built-in script registers here, so adding one is a self-contained module
// (plus its id in app/lexicon.py BUILTIN_SCRIPTS, which the server checks):
//
//   registerScript("vellum", {
//     label: "Vellum",
//     note: "broad nib · left to right",
//     renderWord(units) {},   // -> <svg> for tokenised, fused units
//     renderGlyph(slot) {},   // -> <svg> for one glyph slot (pickers, letter maps)
//   });
//
// Both return SVG built with createElementNS, inked in currentColor, with a viewBox
// and no fixed size: CSS decides how big they are.

const scripts = new Map();

export function registerScript(id, definition) {
  scripts.set(id, { id, ...definition });
}

export function getScript(id) {
  return scripts.get(id) || null;
}

export function allScripts() {
  return [...scripts.values()];
}
