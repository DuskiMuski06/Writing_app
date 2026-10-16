// A language: its word column on the left (search, the list, New word, Paste a
// list) and, on the right, either the selected word or the language's settings,
// with Settings and "Detect in writing" at the top. Below about 640px of pane
// width it shows one side at a time.
//
// The language's own settings (name, script, letter maps, fused pairs, detection)
// are edited through a DocSession (session.js), with the same autosave, conflict
// and draft handling as cards and words; `doc` is its merged value. The tab
// remembers the open word and whether settings are showing (`tab.state`). Word
// lists follow other panes and windows through the store's "lexicon" event (words
// added or removed) and "word" (a word saved). The word itself is edited by
// lexicon/word_editor.js, the settings by lexicon/settings.js.
import { api, urls } from "../api.js";
import { announce, h, icon } from "../dom.js";
import { deleteDoc, renameDoc } from "../docactions.js";
import { moveToFolderMenu } from "../folders.js";
import { exportItem, printItem } from "../export.js";
import { openHistory } from "../history.js";
import { newLanguage } from "../lexicon/create.js";
import { pasteDialog } from "../lexicon/paste.js";
import { LanguageSettings } from "../lexicon/settings.js";
import { WordEditor } from "../lexicon/word_editor.js";
import { WordList, summaryOf } from "../lexicon/wordlist.js";
import { writeWord } from "../scripts/index.js";
import { renderStatus } from "../status.js";
import { docKey } from "../store.js";
import { registerKind } from "./index.js";

const RELOAD_DELAY = 300;  // ms; a burst of changes from elsewhere reloads the list once
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// What a word is drawn with: when any of these change, the scripts are redrawn.
const drawing = (doc) => JSON.stringify([doc.data.script, doc.data.letter_maps, doc.data.fused_pairs, doc.data.font]);

class LanguageView {
  constructor(container, id, ctx) {
    this.ctx = ctx;
    this.id = id;
    this.session = null;
    ctx.tab.state ??= {};

    this.message = h("p", { class: "pane-message lx-loading" }, "Loading…");
    this.root = h("div", { class: "lx-view", dataset: { show: "list" } }, this.message);
    container.append(this.root);

    // The settings changed (an edit here, a save, an upload, another window).
    this.onDocChange = (event) => {
      if (!this.list) return;
      this.renderDetect();
      const now = drawing(this.doc);
      if (now !== this.drawn) {
        this.drawn = now;
        this.list.redrawScripts(this.doc);
        if (this.editor?.spelling) this.editor.update("server");  // redraws the headword in place
        else if (!this.settings) this.showMain();
      }
      this.settings?.update(event.detail.origin);
    };
    this.onDocStatus = () => {
      const session = this.session;
      if (this.settings) renderStatus(this.ctx.pane?.status, session);
      else if (session.status === "error" || session.status === "conflict") {
        // Seen from the word side (e.g. the detection switch): say so, and offer the settings.
        if (this.reported === session.status) return;
        this.reported = session.status;
        this.ctx.notify(`${this.doc.title}'s settings weren't saved: ${session.error}`, {
          action: "Open settings", run: () => this.showSettings(),
        });
      } else {
        this.reported = "";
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
    ctx.store.addEventListener("lexicon", this.onLexicon);
    ctx.store.addEventListener("word", this.onWord);
    ctx.store.addEventListener("word-removed", this.onWordRemoved);
    this.load();
  }

  get doc() {
    return this.session?.value || null;
  }

  get wordsUrl() {
    return urls.words(this.ctx.store.worldId, this.id);
  }

  async load() {
    try {
      const [session, words] = await Promise.all([this.ctx.store.openDocSession(this.id), api.get(this.wordsUrl)]);
      if (this.destroyed) return;
      this.session = session;
      this.drawn = drawing(this.doc);
      session.addEventListener("change", this.onDocChange);
      session.addEventListener("status", this.onDocStatus);
      this.build();
      this.list.setWords(words);
      const wanted = this.ctx.tab.state.word;
      if (this.ctx.tab.state.mode === "settings") this.showSettings({ focus: false });
      else if (wanted && this.list.get(wanted)) this.list.select(wanted, { focusRow: false });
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
      else if (!this.list.selected && !this.settings) this.showMain();
    } catch {
      // The next change will try again; the list on screen stays as it was.
    }
  }

  setState(change) {
    this.ctx.tab.state = { ...this.ctx.tab.state, ...change };
    this.ctx.workspace.tabChanged(this.ctx.tab.key);
  }

  // --- layout ---

  build() {
    this.list = new WordList({
      ctx: this.ctx,
      language: this.doc,
      onSelect: (wordId) => {
        this.setState({ word: wordId || undefined, mode: undefined });
        this.closeSettings();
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

    this.settingsButton = h("button", { type: "button", class: "button ghost small lx-settings-toggle", "aria-pressed": "false" },
      icon("settings", "icon small"), "Settings");
    this.settingsButton.addEventListener("click", () => (this.settings ? this.closeSettings({ show: true }) : this.showSettings()));

    // Narrow panes show one side at a time; this goes back to the list.
    this.backButton = h("button", { type: "button", class: "button ghost small lx-to-list" }, icon("arrow-left", "icon small"), "Words");
    this.backButton.addEventListener("click", () => {
      this.closeSettings();
      this.root.dataset.show = "list";
      this.list.focusRow(this.list.selected || this.list.current);
    });

    this.main = h("div", { class: "lx-main-body" });
    this.mainSection = h("section", { class: "lx-main", "aria-label": "Word" },
      h("div", { class: "lx-main-head" }, this.backButton, h("span", { class: "rel-spacer" }), this.settingsButton, this.detect),
      this.main);
    this.root.replaceChildren(this.list.el, this.mainSection);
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

  toggleDetect() {
    const next = !this.doc.data.detect;
    this.session.edit("data", { detect: next }, this, { immediate: true });
    announce(next ? `Detection on for ${this.doc.title}.` : `Detection off for ${this.doc.title}.`);
  }

  // --- the right-hand side: a word, or the settings ---

  showMain() {
    if (this.settings) return;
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

  showSettings({ focus = true } = {}) {
    if (this.settings) return;
    this.closeEditor();
    this.settings = new LanguageSettings(this);
    this.main.dataset.word = "";
    this.main.replaceChildren(this.settings.root);
    this.main.scrollTop = 0;
    this.mainSection.setAttribute("aria-label", "Settings");
    this.settingsButton.setAttribute("aria-pressed", "true");
    this.root.dataset.show = "word";
    this.setState({ mode: "settings" });
    renderStatus(this.ctx.pane?.status, this.session);
    if (focus) this.settings.focus();
  }

  closeSettings({ show = false } = {}) {
    if (!this.settings) return;
    this.settings.destroy();
    this.settings = null;
    this.ctx.pane?.status?.replaceChildren();
    this.mainSection.setAttribute("aria-label", "Word");
    this.settingsButton.setAttribute("aria-pressed", "false");
    this.setState({ mode: undefined });
    if (show) {
      this.showMain();
      this.settingsButton.focus();
    }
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

  // The word came back from the trash: the list is fetched again and it's chosen.
  async wordRestored(wordId) {
    // Still loading: the tab's state already names the word, and load() opens it.
    if (!this.list) return;
    await this.reloadWords();
    this.wordsChanged();
    this.openWord(this.id, wordId);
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
    if (this.settings) this.settings.focus();
    else if (this.list.words.length) this.list.focusRow(this.list.selected || this.list.current);
    else this.list.search.focus();
  }

  destroy() {
    this.destroyed = true;
    clearTimeout(this.reloadTimer);
    this.ctx.store.removeEventListener("lexicon", this.onLexicon);
    this.ctx.store.removeEventListener("word", this.onWord);
    this.ctx.store.removeEventListener("word-removed", this.onWordRemoved);
    if (this.session) {
      this.session.removeEventListener("change", this.onDocChange);
      this.session.removeEventListener("status", this.onDocStatus);
      this.session.flush();
    }
    this.settings?.destroy();
    this.closeEditor();
    this.list?.destroy();
    this.root.remove();
  }
}

/** Open a language on one of its words, from anywhere (a link, later a tooltip). */
export function showWordIn(ctx, languageId, wordId, { beside = false } = {}) {
  const tab = ctx.workspace.tab(docKey("language", languageId));
  if (tab) tab.state = { ...(tab.state || {}), word: wordId, mode: undefined };
  const pane = ctx.open("language", languageId, { beside, focus: true, state: { word: wordId } });
  pane?.view?.openWord?.(languageId, wordId);
}

export const deleteMessage = (count) =>
  `Its ${plural(count, "word")}, font and icon go with it, and links to its words from other languages are removed. Together they go to the trash, where you can restore them for 60 days.`;

function menuItems(id, ctx) {
  const count = ctx.store.getDoc("language", id)?.word_count ?? 0;
  return [
    { label: "Rename…", icon: "file", hint: "F2", onSelect: () => renameDoc(ctx, "language", id, "language") },
    { label: "Move to folder…", icon: "folder", onSelect: () => moveToFolderMenu("language", id, ctx) },
    { label: "Version history…", icon: "restore",
      onSelect: () => openHistory(ctx, { kind: "document", id, title: ctx.store.getDoc("language", id)?.title }) },
    { label: "Export as Markdown", icon: "download", onSelect: () => exportItem(ctx, "language", id, ctx.store.getDoc("language", id)?.title || "language") },
    { label: "Print the dictionary…", icon: "file", onSelect: () => printItem(ctx, "language", id, ctx.store.getDoc("language", id)?.title || "language") },
    { separator: true },
    { label: "Delete language…", icon: "trash", danger: true, onSelect: () => deleteDoc(ctx, "language", id, {
      noun: "language", message: deleteMessage(count),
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
