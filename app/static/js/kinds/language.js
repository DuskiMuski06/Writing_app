// A language: its word column on the left (search, the list, New word, Paste a
// list) and the selected word on the right, with "Detect in writing" at the top.
// Below about 640px of pane width it shows one side at a time.
//
// The tab remembers the open word (`tab.state.word`). Word lists follow other
// panes and windows through the store's "lexicon" event (words added or removed)
// and "word" (a word saved); settings such as the detection toggle follow through
// "document". The word itself is edited by lexicon/word_editor.js.
import { api, urls } from "../api.js";
import { announce, h, icon } from "../dom.js";
import { deleteDoc, docUrl, renameDoc } from "../docactions.js";
import { moveToFolderMenu } from "../folders.js";
import { newLanguage } from "../lexicon/create.js";
import { pasteDialog } from "../lexicon/paste.js";
import { WordEditor } from "../lexicon/word_editor.js";
import { WordList, summaryOf } from "../lexicon/wordlist.js";
import { docKey } from "../store.js";
import { writeWord } from "../scripts/index.js";
import { registerKind } from "./index.js";

const RELOAD_DELAY = 300;  // ms; a burst of changes from elsewhere reloads the list once
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

class LanguageView {
  constructor(container, id, ctx) {
    this.ctx = ctx;
    this.id = id;
    this.doc = null;
    this.wordToken = 0;
    ctx.tab.state ??= {};

    this.message = h("p", { class: "pane-message lx-loading" }, "Loading…");
    this.root = h("div", { class: "lx-view", dataset: { show: "list" } }, this.message);
    container.append(this.root);

    this.onDocument = (event) => {
      const { doc, origin } = event.detail;
      if (doc.id !== this.id || origin === this || !this.doc) return;
      const scriptChanged = JSON.stringify([doc.data.script, doc.data.letter_maps, doc.data.fused_pairs, doc.data.font])
        !== JSON.stringify([this.doc.data.script, this.doc.data.letter_maps, this.doc.data.fused_pairs, this.doc.data.font]);
      this.doc = doc;
      this.renderDetect();
      if (scriptChanged) {
        this.list.redrawScripts(doc);
        if (this.editor?.spelling) this.editor.update("server");  // redraws the headword in place
        else this.showMain();
      }
    };
    this.onLexicon = (event) => {
      if (event.detail.languageId !== this.id || !event.detail.remote) return;
      clearTimeout(this.reloadTimer);
      this.reloadTimer = setTimeout(() => this.reloadWords(), RELOAD_DELAY);
    };
    // A saved word (here or elsewhere) updates its row: spelling, meaning, order.
    this.onWord = (event) => {
      const { word } = event.detail;
      if (word.language_id === this.id && this.list?.get(word.id)) this.list.upsert(summaryOf(word));
    };
    this.onWordRemoved = (event) => {
      if (this.list?.get(event.detail.id)) this.wordDeleted(event.detail.id, { here: false });
    };
    ctx.store.addEventListener("document", this.onDocument);
    ctx.store.addEventListener("lexicon", this.onLexicon);
    ctx.store.addEventListener("word", this.onWord);
    ctx.store.addEventListener("word-removed", this.onWordRemoved);
    this.load();
  }

  get wordsUrl() {
    return urls.words(this.ctx.store.worldId, this.id);
  }

  async load() {
    try {
      const [doc, words] = await Promise.all([api.get(docUrl(this.ctx, this.id)), api.get(this.wordsUrl)]);
      if (this.destroyed) return;
      this.doc = doc;
      this.build();
      this.list.setWords(words);
      const wanted = this.ctx.tab.state.word;
      if (wanted && this.list.get(wanted)) this.list.select(wanted, { focusRow: false });
      else this.showMain();
      if (this.wantFocus) this.focus();
    } catch (error) {
      this.message.textContent = error.status === 404 ? "This language no longer exists." : `Couldn't load this language. ${error.message}`;
    }
  }

  async reloadWords() {
    try {
      const words = await api.get(this.wordsUrl);
      if (this.destroyed) return;
      this.list.setWords(words);
      if (this.list.selected && !this.list.get(this.list.selected)) this.list.select("", { focusRow: false });
      else if (!this.list.selected) this.showMain();
    } catch {
      // The next change will try again; the list on screen stays as it was.
    }
  }

  // --- layout ---

  build() {
    this.list = new WordList({
      ctx: this.ctx,
      language: this.doc,
      onSelect: (wordId) => {
        this.ctx.tab.state = { ...this.ctx.tab.state, word: wordId || undefined };
        this.ctx.workspace.tabChanged(this.ctx.tab.key);
        if (wordId) this.root.dataset.show = "word";
        this.showMain();
      },
      onCreated: () => {
        this.wordsChanged();
        this.editor?.focus("definition");  // a new word goes straight to its meaning
      },
    });
    this.list.pasteButton.addEventListener("click", () => this.paste());

    this.detect = h("button", { type: "button", role: "switch", class: "lx-switch", "aria-checked": "false" },
      h("span", { class: "lx-switch-track", "aria-hidden": "true" }, h("span", { class: "lx-switch-knob" })),
      h("span", {}, "Detect in writing"));
    this.detect.addEventListener("click", () => this.toggleDetect());

    // Narrow panes show one side at a time; this goes back to the list.
    this.backButton = h("button", { type: "button", class: "button ghost small lx-to-list" }, icon("arrow-left", "icon small"), "Words");
    this.backButton.addEventListener("click", () => {
      this.root.dataset.show = "list";
      this.list.focusRow(this.list.selected || this.list.current);
    });

    this.main = h("div", { class: "lx-main-body" });
    this.root.replaceChildren(
      this.list.el,
      h("section", { class: "lx-main", "aria-label": "Word" },
        h("div", { class: "lx-main-head" }, this.backButton, h("span", { class: "rel-spacer" }), this.detect),
        this.main));
    this.renderDetect();
  }

  renderDetect() {
    if (!this.detect) return;
    const on = Boolean(this.doc.data.detect);
    this.detect.setAttribute("aria-checked", String(on));
    this.detect.title = on
      ? `${this.doc.title}'s words are marked wherever you write.`
      : `Mark ${this.doc.title}'s words wherever you write.`;
  }

  async toggleDetect() {
    const next = !this.doc.data.detect;
    this.doc = { ...this.doc, data: { ...this.doc.data, detect: next } };
    this.renderDetect();
    try {
      this.doc = await api.patch(docUrl(this.ctx, this.id), { data: { detect: next } });
      this.ctx.store.setDocument(this.doc, this);
      announce(next ? `Detection on for ${this.doc.title}.` : `Detection off for ${this.doc.title}.`);
    } catch (error) {
      this.doc = { ...this.doc, data: { ...this.doc.data, detect: !next } };
      this.renderDetect();
      this.ctx.notify(`Couldn't change detection. ${error.message}`);
    }
  }

  // --- the right-hand side ---

  showMain() {
    const id = this.list.selected;
    if (id) {
      this.showWord(id);
      return;
    }
    this.closeEditor();
    this.main.dataset.word = "";
    this.root.dataset.show = "list";
    if (!this.list.words.length) {
      const newWord = h("button", { type: "button", class: "button primary" }, icon("plus", "icon small"), "New word");
      newWord.addEventListener("click", () => this.list.startNewWord());
      const paste = h("button", { type: "button", class: "button ghost" }, icon("clipboard", "icon small"), "Paste a list");
      paste.addEventListener("click", () => this.paste());
      const drawn = writeWord(this.doc, this.doc.title, { worldId: this.ctx.store.worldId });
      drawn?.setAttribute("aria-hidden", "true");
      drawn?.removeAttribute("role");
      this.main.replaceChildren(h("div", { class: "lx-empty" },
        drawn ? h("div", { class: "lx-empty-script" }, drawn) : null,
        h("h2", {}, "No words yet"),
        h("p", {}, "Add the first word, or paste a list of them."),
        h("div", { class: "lx-empty-actions" }, newWord, paste)));
    } else {
      this.main.replaceChildren(h("div", { class: "lx-empty" },
        h("p", {}, `${plural(this.list.words.length, "word")} in ${this.doc.title}. Choose one from the list, or add a new one.`)));
    }
  }

  showWord(wordId) {
    if (this.editor?.wordId === wordId && this.editor.root.isConnected) return;
    this.closeEditor();
    this.main.dataset.word = wordId;
    this.editor = new WordEditor(this, wordId);
    this.main.replaceChildren(this.editor.root);
  }

  closeEditor() {
    this.editor?.destroy();
    this.editor = null;
  }

  // A link was followed: a word in this language is chosen here; another
  // language's word opens in that language's tab (beside, with Ctrl).
  openWord(languageId, wordId, { beside = false } = {}) {
    if (languageId === this.id && !beside) {
      // Still loading: the tab's state already names the word, and load() opens it.
      if (!this.list) return;
      if (!this.list.get(wordId)) return;
      if (!this.list.visible().some((w) => w.id === wordId)) this.list.clearSearch();
      this.list.select(wordId);
      return;
    }
    showWordIn(this.ctx, languageId, wordId, { beside });
  }

  // The word was deleted (here, or in another window or pane).
  wordDeleted(wordId, { here = true } = {}) {
    const index = this.list.visible().findIndex((w) => w.id === wordId);
    this.list.remove(wordId);
    if (this.list.selected === wordId || !this.list.selected) {
      const next = this.list.visible()[Math.min(Math.max(index, 0), this.list.visible().length - 1)];
      if (next && here) this.list.select(next.id);
      else this.list.select("", { focusRow: false });
    }
    if (here) {
      this.wordsChanged();
      if (!this.list.words.length) this.list.newButton.focus();
    }
  }

  // --- word list changes made here ---

  wordsChanged() {
    this.ctx.store.lexiconChanged(this.id);
    this.ctx.store.refreshDocuments().catch(() => {});  // the sidebar's word count
  }

  async paste() {
    const result = await pasteDialog(this.ctx, this.doc);
    if (!result?.created.length) return;
    await this.reloadWords();
    this.wordsChanged();
    const skipped = result.counts.duplicate + result.counts.invalid;
    const message = `Imported ${plural(result.created.length, "word")}${skipped ? `; ${skipped} skipped` : ""}.`;
    this.ctx.notify(message, { icon: "check" });
    announce(message);
  }

  focus() {
    if (!this.list) {
      this.wantFocus = true;
      return;
    }
    if (this.list.words.length) this.list.focusRow(this.list.selected || this.list.current);
    else this.list.search.focus();
  }

  destroy() {
    this.destroyed = true;
    clearTimeout(this.reloadTimer);
    this.ctx.store.removeEventListener("document", this.onDocument);
    this.ctx.store.removeEventListener("lexicon", this.onLexicon);
    this.ctx.store.removeEventListener("word", this.onWord);
    this.ctx.store.removeEventListener("word-removed", this.onWordRemoved);
    this.closeEditor();
    this.list?.destroy();
    this.root.remove();
  }
}

/** Open a language on one of its words, from anywhere (a link, later a tooltip). */
export function showWordIn(ctx, languageId, wordId, { beside = false } = {}) {
  const tab = ctx.workspace.tab(docKey("language", languageId));
  if (tab) tab.state = { ...(tab.state || {}), word: wordId };
  const pane = ctx.open("language", languageId, { beside, focus: true, state: { word: wordId } });
  pane?.view?.openWord?.(languageId, wordId);
}

function menuItems(id, ctx) {
  const count = ctx.store.getDoc("language", id)?.word_count ?? 0;
  return [
    { label: "Rename…", icon: "file", hint: "F2", onSelect: () => renameDoc(ctx, "language", id, "language") },
    { label: "Move to folder…", icon: "folder", onSelect: () => moveToFolderMenu("language", id, ctx) },
    { separator: true },
    { label: "Delete language…", icon: "trash", danger: true, onSelect: () => deleteDoc(ctx, "language", id, {
      noun: "language",
      message: `Its ${plural(count, "word")}, font and icon go with it, and links to its words from other languages are removed. This can't be undone.`,
    }) },
  ];
}

registerKind("language", {
  label: "Languages",
  singular: "Language",
  icon: "language",
  fullBleed: true,
  mount: (container, id, ctx) => new LanguageView(container, id, ctx),
  create: (ctx) => newLanguage(ctx),
  menuItems,
  rename: (ctx, id) => renameDoc(ctx, "language", id, "language"),
  docIcon: () => icon("language", "icon small"),
});
