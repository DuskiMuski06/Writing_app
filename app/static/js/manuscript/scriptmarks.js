// A script span's own mark in Writing mode (expression, §18, P4): a source of the shared
// mark engine, which only ever reads the letters directly inside a .ms-script (marks.js
// skips). It paints nothing (the span's look is its style, by shape); it gives the tooltip
// on hover or Ctrl+.: the language's name, a glyph preview, and letters it can't draw.
import { h } from "../dom.js";
import { engine, MarkSource } from "../marks.js";
import { languagesOf } from "./scriptlanguages.js";
import { cantDraw, scriptWords } from "./scriptwords.js";

class ScriptMarks extends MarkSource {
  constructor() {
    super("ms-script", "script");
    this.pattern = /[\s\S]+/g;
    this.longest = 1_000_000;  // a span's letters are read whole
  }

  start(store) {
    this.store = store;
  }

  editorState({ scripts = false } = {}) {
    return { scripts };
  }

  patternFor(editor) {
    return editor.scripts ? this.pattern : null;
  }

  mark(node, match) {
    const range = new Range();
    range.setStart(node, match.index);
    range.setEnd(node, match.index + match[0].length);
    if (this.store) languagesOf(this.store).all();  // ready for the tooltip
    return { range, language: node.parentElement.dataset.language, letters: match[0] };
  }

  language(mark) {
    return this.store ? languagesOf(this.store).known.get(mark.language) : null;
  }

  render(mark) {
    const language = this.language(mark);
    if (!language) return [h("div", { class: "ms-script-tip" }, h("p", {}, "This language isn't in this world, so these letters stay as they are."))];
    if (!language.drawable) return [h("div", { class: "ms-script-tip" }, h("p", {}, `${language.title} has no script now, so these letters stay as they are.`))];
    const missing = cantDraw(language, mark.letters);
    return [h("div", { class: "ms-script-tip" },
      h("p", {}, h("strong", {}, language.title)),
      h("p", { "aria-hidden": "true" }, scriptWords(language, mark.letters, this.store.worldId)),
      missing.length ? h("p", {}, `Can't draw: ${missing.join(", ")}. Those words stay in Latin letters.`) : null)];
  }

  spoken(mark) {
    const language = this.language(mark);
    if (!language) return "This language isn't in this world.";
    const missing = cantDraw(language, mark.letters);
    return `Written in ${language.title}: ${mark.letters}.${missing.length ? ` Can't draw: ${missing.join(", ")}.` : ""}`;
  }
}

export const scriptMarks = new ScriptMarks();
engine.add(scriptMarks);
