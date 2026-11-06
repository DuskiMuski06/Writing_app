// Drawing a script span's letters (expression, §18, P4), for Reading mode, the tooltip and
// the printed page. A word at a time, so a long span wraps. Nothing is ever dropped:
// writeWord() skips letters a script can't draw, so a word holding one stays in Latin
// letters, and says which. Digits, punctuation and spaces are the text as typed.
import { h } from "../dom.js";
import { unmappedLetters, writeWord } from "../scripts/index.js";

const RUNS = /[\p{L}\p{M}]+|[^\p{L}\p{M}]+/gu;
const IS_WORD = /^[\p{L}\p{M}]/u;

/** The letters the script can't draw, across the span. */
export function cantDraw(language, letters) {
  const out = new Set();
  for (const [run] of letters.matchAll(RUNS)) {
    if (IS_WORD.test(run)) for (const letter of unmappedLetters(language, run)) out.add(letter);
  }
  return [...out];
}

/** The span's letters as nodes: glyphs, or Latin letters for what can't be drawn. */
export function scriptWords(language, letters, worldId) {
  const nodes = [];
  for (const [run] of letters.matchAll(RUNS)) {
    if (!IS_WORD.test(run)) {
      nodes.push(run);
      continue;
    }
    const missing = unmappedLetters(language, run);
    const drawn = missing.length ? null : writeWord(language, run, { worldId });
    if (drawn) nodes.push(drawn);
    else if (missing.length) nodes.push(h("span", { class: "ms-script-latin", title: `${language.title} can't draw: ${missing.join(", ")}` }, run));
    else nodes.push(run);
  }
  return nodes;
}

/** Every span under this element, drawn; a language that isn't here leaves the letters, and says so. */
export function drawScriptSpans(root, languages, worldId, selector) {
  for (const span of root.querySelectorAll(selector)) {
    const language = languages.get(span.dataset.language);
    if (!language) {
      span.title = "This language isn't in this world.";
      continue;
    }
    if (!language.drawable) continue;
    span.title = `Written in ${language.title}`;
    span.replaceChildren(...scriptWords(language, span.dataset.letters, worldId));
  }
}
