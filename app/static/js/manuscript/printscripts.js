// A printed manuscript's script spans (expression, §18, P4). The page is built in Python
// and the glyphs are drawn in JS, so the page carries the languages it uses (compile.py)
// and this draws them. window.prScriptsReady says when, and whether all of it was drawn:
// printing waits for it. Anything not drawn stays as the Latin letters the page already holds.
import { loadFont } from "../scripts/font.js";
import { scriptWords } from "./scriptwords.js";

async function draw() {
  const { world, languages } = JSON.parse(document.getElementById("pr-languages").textContent);
  const known = new Map(languages.map((language) => [language.id, language]));
  // Fonts first: a word drawn before its font is ready would print as Latin letters.
  const fonts = await Promise.all(languages.filter((language) => language.data.script === "font" && language.data.font)
    .map((language) => loadFont(world, language.id, language.data.font).ready));
  let all = fonts.every(Boolean);
  for (const span of document.querySelectorAll(".pr-script")) {
    const language = known.get(span.dataset.language);
    if (!language || (language.data.script === "none")) continue;
    const letters = span.dataset.letters;
    const nodes = scriptWords(language, letters, world);
    if (nodes.some((node) => node.dataset?.state === "error")) {
      all = false;
      continue;
    }
    span.setAttribute("title", `Written in ${language.title}`);
    span.replaceChildren(...nodes);
  }
  return all;
}

window.prScriptsReady = draw().catch(() => false);
