// "Detect in writing": a language's words marked wherever the user writes, with a
// tooltip giving their meaning. A display layer only: it never changes the text
// or anything saved.
//
// One of the sources of the shared mark engine (marks.js), which watches the
// editors, keeps typing fast in long text and shows tooltips; card names
// (mentionmarks.js) are the other. This file holds what is the dictionary's own:
//
//   index    GET /api/worlds/{w}/lexicon: the languages with detection on and
//            their words (spelling, pronunciation, part of speech, two glosses).
//   pattern  one regular expression, longest spelling first, matching whole
//            words with Unicode boundaries, ignoring case.
//   editors  views call watch(el, {skip}) on the text they want marked. `skip()`
//            names a spelling never marked there (a word's own entry).
//
// The index is fetched again (debounced) whenever words, languages or their
// switches change, here or in another window (the store's events already carry
// news from sync.js). The tooltip shows on hover, or with TOOLTIP_SHORTCUT when the
// caret is inside a marked word; Escape closes it.
import { api, urls } from "./api.js";
import { h } from "./dom.js";
import { engine, keyOf, MarkSource, TOOLTIP_SHORTCUT, wordPattern } from "./marks.js";
import { writeWord } from "./scripts/index.js";

export { TOOLTIP_SHORTCUT };
const REBUILD_DELAY = 400;  // ms; a burst of word saves fetches the index once
const MAX_GLOSSES = 2;

class Dictionary extends MarkSource {
  constructor() {
    super("lexicon", "word");
    this.entries = new Map();   // spelling key -> [{ word, language }]
  }

  // --- the index ---

  start(store) {
    this.store = store;
    const soon = () => {
      clearTimeout(this.rebuildTimer);
      this.rebuildTimer = setTimeout(() => this.load(), REBUILD_DELAY);
    };
    store.addEventListener("word", soon);
    store.addEventListener("word-removed", soon);
    store.addEventListener("lexicon", soon);
    store.addEventListener("documents-refreshed", soon);
    store.addEventListener("document", (event) => { if (event.detail.doc?.kind === "language") soon(); });
    this.load();
  }

  async load() {
    if (!engine.supported || !this.store?.worldId) return;
    let index;
    try {
      index = await api.get(`${urls.world(this.store.worldId)}/lexicon`);
    } catch {
      return;  // keep the marks there are; the next change tries again
    }
    const languages = new Map(index.languages.map((language) => [language.id, language]));
    this.entries = new Map();
    for (const word of index.words) {
      const language = languages.get(word.language_id);
      const key = keyOf(word.spelling);
      if (!language || !key) continue;
      if (!this.entries.has(key)) this.entries.set(key, []);
      this.entries.get(key).push({ word, language });
    }
    // A tooltip lists same-spelled words by language name, the same every time.
    for (const list of this.entries.values()) list.sort((a, b) => a.language.title.localeCompare(b.language.title));
    const spellings = [...this.entries.keys()];
    this.longest = Math.max(0, ...spellings.map((s) => s.length));
    this.pattern = wordPattern(spellings);
    engine.rescan(this);
  }

  // --- marks ---

  editorState({ skip = null } = {}) {
    return { skip };
  }

  scanContext(editor) {
    return editor.skip ? keyOf(editor.skip()) : "";
  }

  mark(node, match, skipped) {
    const key = keyOf(match[0]);
    const entries = this.entries.get(key) || [];
    if (!entries.length || key === skipped) return null;
    const range = new Range();
    range.setStart(node, match.index);
    range.setEnd(node, match.index + match[0].length);
    return { range, entries };
  }

  // --- the tooltip ---

  render(mark) {
    return mark.entries.map((entry) => wordEntry(entry, this.store.worldId));
  }

  spoken(mark) {
    return mark.entries.map(spokenEntry).join(". Also ");
  }
}

// One word in a tooltip: drawn in its script, spelling, pronunciation, part of
// speech, the first glosses and its language. Card-name previews use it too, for
// a dictionary word a card name hides.
export function wordEntry({ word, language }, worldId) {
  const drawn = writeWord(language, word.spelling, { worldId });
  drawn?.setAttribute("aria-hidden", "true");
  drawn?.removeAttribute("role");
  return h("div", { class: "lx-tip-entry" },
    drawn ? h("div", { class: "lx-tip-script" }, drawn) : null,
    h("div", { class: "lx-tip-head" },
      h("strong", { class: "lx-tip-spelling" }, word.spelling),
      word.pronunciation ? h("span", { class: "lx-tip-pron" }, `| ${word.pronunciation} |`) : null,
      word.part_of_speech ? h("span", { class: "lx-tip-pos" }, word.part_of_speech) : null),
    word.glosses.length
      ? h("ol", { class: "lx-tip-glosses" }, word.glosses.slice(0, MAX_GLOSSES).map((g) => h("li", {}, g)))
      : h("p", { class: "lx-tip-none" }, "No definition yet."),
    h("p", { class: "lx-tip-language" }, language.title));
}

export function spokenEntry({ word, language }) {
  return [
    `${word.spelling}, ${language.title}`,
    word.part_of_speech,
    word.glosses.slice(0, MAX_GLOSSES).join("; ") || "no definition yet",
  ].filter(Boolean).join(": ");
}

export const detector = new Dictionary();
engine.add(detector);

/** Mark detected words (and card names) in an editable element; returns a function that stops.
 *  Options: skip() (a spelling not to mark there), card (the card whose own names aren't marked there),
 *  shortField (card names only, and a plain click edits instead of opening). */
export function watch(el, options) {
  return engine.watch(el, options);
}

/** Start marking: `ctx` (the workspace's) lets card names open their cards. */
export function startDetection(store, ctx) {
  engine.start(store, ctx);
}
