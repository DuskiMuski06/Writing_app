// A language's word column: search, the sorted list, and "New word".
//
// Rows come from GET …/words (light summaries carrying every definition, since
// search matches them). Sorting is alphabetical by Latin spelling with
// Intl.Collator; same-spelled words (homographs) also show their part of speech
// and first definition so they can be told apart. The script beside each spelling
// is drawn only once its row scrolls into view, so long lists stay quick.
//
// The rows are one Tab stop (roving tabindex): arrows, Home and End move, Enter
// opens. Callbacks: onSelect(id), onCreated(summary).
import { api, urls } from "../api.js";
import { announce, fold, h, icon } from "../dom.js";
import { writeWord } from "../scripts/index.js";

const collator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });
const spellingKey = (text) => String(text || "").normalize("NFC").toLowerCase();

export function compareWords(a, b) {
  return collator.compare(a.spelling, b.spelling) || collator.compare(a.gloss || "", b.gloss || "") || (a.id < b.id ? -1 : 1);
}

/** A list row's data from a full word (as the server's summary builds it). */
export function summaryOf(word) {
  const definitions = [];
  for (const sense of word.senses) {
    if (sense.definition) definitions.push(sense.definition);
    for (const sub of sense.subsenses) if (sub.definition) definitions.push(sub.definition);
  }
  return {
    id: word.id, language_id: word.language_id, spelling: word.spelling, part_of_speech: word.part_of_speech,
    gloss: word.senses.find((s) => s.definition)?.definition || definitions[0] || "",
    definitions, revision: word.revision, updated_at: word.updated_at,
  };
}

/** "noun · first definition", for telling same-spelled words apart. */
export function distinguish(word) {
  return [word.part_of_speech, word.gloss].filter(Boolean).join(" · ") || "no definition yet";
}

export class WordList {
  constructor({ ctx, language, onSelect, onCreated }) {
    this.ctx = ctx;
    this.language = language;   // the language document (script and maps for drawing)
    this.onSelect = onSelect;
    this.onCreated = onCreated;
    this.words = [];
    this.selected = "";
    this.current = "";          // the row that takes Tab
    this.query = "";
    this.rows = new Map();      // id -> button

    this.search = h("input", { type: "search", placeholder: "Search…", "aria-label": "Search words and meanings",
      autocomplete: "off", spellcheck: "false" });
    this.search.addEventListener("input", () => {
      this.query = this.search.value;
      this.render();
      clearTimeout(this.announceTimer);
      this.announceTimer = setTimeout(() => this.announceCount(), 500);
    });
    this.search.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        this.focusRow(this.current || this.visible()[0]?.id);
      } else if (event.key === "Escape" && this.search.value) {
        event.preventDefault();
        this.search.value = "";
        this.query = "";
        this.render();
      }
    });

    this.list = h("ul", { class: "lx-list", role: "list", "aria-label": "Words" });
    this.list.addEventListener("keydown", (event) => this.onKey(event));
    this.empty = h("p", { class: "lx-list-empty" });
    this.scroller = h("div", { class: "lx-list-scroll" }, this.list, this.empty);

    this.observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        this.observer.unobserve(entry.target);
        this.drawScript(entry.target);
      }
    }, { root: this.scroller, rootMargin: "200px 0px" });

    this.buildNewWord();
    this.newButton = h("button", { type: "button", class: "lx-link" }, icon("plus", "icon small"), "New word");
    this.newButton.addEventListener("click", () => this.startNewWord());
    this.pasteButton = h("button", { type: "button", class: "lx-link" }, icon("clipboard", "icon small"), "Paste a list");

    this.el = h("div", { class: "lx-words" },
      h("label", { class: "search lx-search" }, icon("search", "icon small"), this.search),
      this.newWord,
      this.scroller,
      h("div", { class: "lx-words-foot" }, this.newButton, this.pasteButton));
  }

  // --- data ---

  setWords(words) {
    this.words = [...words].sort(compareWords);
    this.render();
  }

  get(id) {
    return this.words.find((w) => w.id === id) || null;
  }

  // One word saved: its row changes (and may move) without touching the others.
  upsert(summary) {
    const old = this.get(summary.id);
    if (old && old.revision > summary.revision) return;
    this.words = [...this.words.filter((w) => w.id !== summary.id), summary].sort(compareWords);
    this.render();
  }

  remove(id) {
    this.words = this.words.filter((w) => w.id !== id);
    this.render();
  }

  clearSearch() {
    this.search.value = "";
    this.query = "";
    this.render();
  }

  // Spellings shared by more than one word in this language.
  homographs() {
    const counts = new Map();
    for (const word of this.words) counts.set(spellingKey(word.spelling), (counts.get(spellingKey(word.spelling)) || 0) + 1);
    return counts;
  }

  visible() {
    const needle = fold(this.query.trim());
    if (!needle) return this.words;
    return this.words.filter((w) => fold(w.spelling).includes(needle) || w.definitions.some((d) => fold(d).includes(needle)));
  }

  // --- drawing ---

  render() {
    const hadFocus = this.list.contains(document.activeElement) ? document.activeElement.dataset.id : "";
    const shown = this.visible();
    const counts = this.homographs();
    if (!shown.some((w) => w.id === this.current)) this.current = shown.some((w) => w.id === this.selected) ? this.selected : shown[0]?.id || "";

    const keep = new Map();
    const items = shown.map((word) => {
      const row = this.row(word, counts.get(spellingKey(word.spelling)) > 1);
      keep.set(word.id, row);
      return row.parentElement;
    });
    for (const [id, row] of this.rows) if (!keep.has(id)) this.observer.unobserve(row);
    this.rows = keep;
    this.list.replaceChildren(...items);

    this.empty.hidden = shown.length > 0;
    this.empty.textContent = this.words.length
      ? `No words match “${this.query.trim()}”.`
      : "No words yet.";
    if (hadFocus && this.rows.has(hadFocus)) this.rows.get(hadFocus).focus();
  }

  row(word, homograph) {
    let row = this.rows.get(word.id);
    const signature = `${word.spelling}\u0000${homograph ? distinguish(word) : ""}`;
    if (!row || row.dataset.signature !== signature) {
      if (row) this.observer.unobserve(row);
      const text = h("span", { class: "lx-row-text" }, h("span", { class: "lx-row-spelling" }, word.spelling),
        homograph ? h("span", { class: "lx-row-hint" }, distinguish(word)) : null);
      row = h("button", { type: "button", class: "lx-row", dataset: { id: word.id, signature } },
        text, h("span", { class: "lx-row-script", "aria-hidden": "true" }));
      row.addEventListener("click", () => this.select(word.id, { focusRow: false }));
      h("li", {}, row);
      this.observer.observe(row);
    }
    row.tabIndex = word.id === this.current ? 0 : -1;
    row.setAttribute("aria-current", word.id === this.selected ? "true" : "false");
    return row;
  }

  drawScript(row) {
    const word = this.get(row.dataset.id);
    const slot = row.querySelector(".lx-row-script");
    if (!word || !slot) return;
    // Decorative here: the row's text already names the word.
    const drawn = writeWord(this.language, word.spelling, { worldId: this.ctx.store.worldId });
    if (drawn) {
      drawn.removeAttribute("role");
      drawn.removeAttribute("aria-label");
    }
    slot.replaceChildren(drawn || "");
  }

  // The language's script or maps changed: draw every row's script again.
  redrawScripts(language) {
    this.language = language;
    for (const row of this.rows.values()) {
      row.querySelector(".lx-row-script").replaceChildren();
      this.observer.unobserve(row);
      this.observer.observe(row);
    }
  }

  announceCount() {
    const shown = this.visible().length;
    announce(this.query.trim() ? `${shown} ${shown === 1 ? "word matches" : "words match"}.` : `${shown} ${shown === 1 ? "word" : "words"}.`);
  }

  // --- selection and keys ---

  select(id, { focusRow = true, notify = true } = {}) {
    this.selected = id;
    if (id) this.current = id;
    this.render();
    if (focusRow && id) this.focusRow(id);
    if (notify) this.onSelect(id);
  }

  focusRow(id) {
    const row = id && this.rows.get(id);
    if (!row) return;
    this.current = id;
    for (const other of this.rows.values()) other.tabIndex = other === row ? 0 : -1;
    row.focus();
    row.scrollIntoView({ block: "nearest" });
  }

  onKey(event) {
    const ids = [...this.rows.keys()];
    const index = ids.indexOf(document.activeElement?.dataset.id);
    if (index < 0) return;
    const to = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: ids.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    if (to < 0) {
      this.search.focus();
      return;
    }
    this.focusRow(ids[Math.min(to, ids.length - 1)]);
  }

  // --- new word ---

  buildNewWord() {
    this.newInput = h("input", { type: "text", class: "lx-new-input", "aria-label": "Spelling of the new word",
      placeholder: "Spelling of the new word", autocomplete: "off", spellcheck: "false" });
    this.newNotice = h("p", { class: "lx-new-notice", "aria-live": "polite" });
    this.newWord = h("div", { class: "lx-new", hidden: true }, this.newInput, this.newNotice);

    this.newInput.addEventListener("input", () => this.checkSpelling());
    this.newInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.createWord();
      } else if (event.key === "Escape") {
        event.preventDefault();
        this.stopNewWord();
      }
    });
    this.newInput.addEventListener("blur", () => {
      // Leaving an empty field closes it; anything typed stays until Enter or Escape.
      setTimeout(() => {
        if (!this.newWord.contains(document.activeElement) && !this.newInput.value.trim() && !this.creating) this.stopNewWord({ refocus: false });
      }, 0);
    });
  }

  startNewWord() {
    this.newWord.hidden = false;
    this.newNotice.replaceChildren();
    this.newInput.focus();
    this.newInput.select();
  }

  stopNewWord({ refocus = true } = {}) {
    this.newWord.hidden = true;
    this.newInput.value = "";
    this.newNotice.replaceChildren();
    if (refocus) this.newButton.focus();
  }

  // Homographs are allowed: an existing spelling is pointed out, not refused.
  checkSpelling() {
    const key = spellingKey(this.newInput.value.trim());
    const same = key ? this.words.filter((w) => spellingKey(w.spelling) === key) : [];
    if (!same.length) {
      this.newNotice.replaceChildren();
      return;
    }
    const open = h("button", { type: "button", class: "lx-link" }, "Open it");
    open.addEventListener("click", () => {
      const id = same[0].id;
      this.stopNewWord({ refocus: false });
      this.select(id);
    });
    this.newNotice.replaceChildren(
      `“${same[0].spelling}” already exists${same.length > 1 ? ` (${same.length} times)` : ` (${distinguish(same[0])})`}. `,
      open, ". Press Enter to add another anyway.");
  }

  async createWord() {
    const spelling = this.newInput.value.trim();
    if (!spelling || this.creating) {
      if (!spelling) this.newNotice.replaceChildren(icon("alert", "icon small"), " Type the word's spelling first.");
      return;
    }
    this.creating = true;
    try {
      const { word } = await api.post(urls.words(this.ctx.store.worldId, this.language.id), { spelling });
      const summary = { id: word.id, language_id: word.language_id, spelling: word.spelling, part_of_speech: "",
        gloss: "", definitions: [], revision: word.revision, updated_at: word.updated_at };
      this.words = [...this.words, summary].sort(compareWords);
      this.stopNewWord({ refocus: false });
      if (this.query && !fold(word.spelling).includes(fold(this.query.trim()))) {
        this.search.value = "";
        this.query = "";
      }
      this.select(word.id);
      announce(`Added ${word.spelling}.`);
      this.onCreated(summary);
    } catch (error) {
      this.newNotice.replaceChildren(icon("alert", "icon small"), ` ${error.message}`);
    } finally {
      this.creating = false;
    }
  }

  destroy() {
    clearTimeout(this.announceTimer);
    this.observer.disconnect();
  }
}
