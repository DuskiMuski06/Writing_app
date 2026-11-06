// Find and replace in a chapter (manuscript, M2), on Ctrl+F inside the editor.
// Matches are display-only highlights (the CSS Highlight API: "ms-find", and
// "ms-find-current" for the one in focus), so the text and the browser's undo
// stay as they are. Replacing one match is one undoable edit. Replace all asks
// first with the count, keeps the chapter in its version history, then changes
// everything in one undoable edit, and offers Undo.
import { h, icon, iconButton, uid } from "../dom.js";
import { bulkEdit } from "./bulk.js";
import { layoutRanges } from "./format.js";
import { insertText, rangeFor, readText, select } from "./text.js";

const escapeRegExp = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const supported = typeof Highlight === "function" && Boolean(globalThis.CSS?.highlights);

export class FindBar {
  // view: { editor, session, ctx, say(text) }
  constructor(view) {
    this.view = view;
    this.matches = [];   // [from, to] character offsets
    this.current = -1;
    const findId = uid("ms-find-");
    const replaceId = uid("ms-replace-");
    const caseId = uid("ms-case-");
    this.find = h("input", { id: findId, type: "search", class: "ms-find-input", autocomplete: "off", spellcheck: "false" });
    this.replace = h("input", { id: replaceId, type: "text", class: "ms-find-input", autocomplete: "off", spellcheck: "false" });
    this.matchCase = h("input", { id: caseId, type: "checkbox" });
    this.count = h("span", { class: "ms-find-count", "aria-live": "polite" });
    const prev = iconButton("arrow-up", "Previous match (Shift+Enter)");
    const next = iconButton("arrow-down", "Next match (Enter)");
    const one = h("button", { type: "button", class: "button ghost small" }, "Replace");
    const all = h("button", { type: "button", class: "button ghost small" }, "Replace all…");
    const close = iconButton("x", "Close find (Escape)");
    this.el = h("div", { class: "ms-find", role: "search", "aria-label": "Find in this chapter", hidden: true },
      h("label", { for: findId, class: "ms-find-label" }, "Find"), this.find, this.count, prev, next,
      h("label", { for: replaceId, class: "ms-find-label" }, "Replace with"), this.replace, one, all,
      h("span", { class: "ms-find-case" }, this.matchCase, h("label", { for: caseId }, "Match case")), close);

    this.find.addEventListener("input", () => this.search({ keep: false }));
    this.matchCase.addEventListener("change", () => this.search({ keep: false }));
    prev.addEventListener("click", () => this.step(-1));
    next.addEventListener("click", () => this.step(1));
    one.addEventListener("click", () => this.replaceOne());
    all.addEventListener("click", () => this.replaceAll());
    close.addEventListener("click", () => this.close());
    this.el.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        this.close();
      } else if (event.key === "Enter" && event.target === this.find) {
        event.preventDefault();
        this.step(event.shiftKey ? -1 : 1);
      } else if (event.key === "Enter" && event.target === this.replace) {
        event.preventDefault();
        this.replaceOne();
      }
    });
    // The text changed (typing, a save from elsewhere): the matches follow.
    this.onInput = () => { if (!this.el.hidden) this.search({ keep: true }); };
    view.editor.addEventListener("input", this.onInput);
  }

  get open() {
    return !this.el.hidden;
  }

  show() {
    const selected = getSelection()?.toString() || "";
    this.el.hidden = false;
    if (selected && !selected.includes("\n")) this.find.value = selected;
    this.find.focus();
    this.find.select();
    this.search({ keep: false });
  }

  close() {
    this.el.hidden = true;
    this.clear();
    this.view.editor.focus();
    const match = this.matches[this.current];
    if (match) select(this.view.editor, match[0], match[1]);
  }

  clear() {
    if (!supported) return;
    CSS.highlights.delete("ms-find");
    CSS.highlights.delete("ms-find-current");
  }

  search({ keep }) {
    const needle = this.find.value;
    this.matches = [];
    if (needle) {
      const text = readText(this.view.editor);
      const pattern = new RegExp(escapeRegExp(needle), this.matchCase.checked ? "gu" : "giu");
      // A marker's words aren't the writer's: Replace all must never turn {right} into something
      // else. A search that itself holds { or ::: is asking for them.
      const skip = /[{]|:::/.test(needle) ? [] : layoutRanges(text);
      let next = 0;
      for (const m of text.matchAll(pattern)) {
        const end = m.index + m[0].length;
        while (next < skip.length && skip[next][1] <= m.index) next += 1;
        if (next >= skip.length || end <= skip[next][0]) this.matches.push([m.index, end]);
      }
    }
    if (!keep || this.current >= this.matches.length) this.current = this.matches.length ? 0 : -1;
    this.paint();
  }

  paint() {
    const total = this.matches.length;
    this.count.textContent = !this.find.value ? "" : total ? `${this.current + 1} of ${total}` : "No matches";
    if (!supported) return;
    const editor = this.view.editor;
    const all = new Highlight();
    const current = new Highlight();
    // Highlight only what's near the screen in very long chapters: registering
    // thousands of ranges slows every repaint (as for the marks, marks.js).
    this.matches.slice(0, 2000).forEach(([from, to], i) => (i === this.current ? current : all).add(rangeFor(editor, from, to)));
    CSS.highlights.set("ms-find", all);
    CSS.highlights.set("ms-find-current", current);
    const match = this.matches[this.current];
    if (match) rangeFor(editor, match[0], match[0]).startContainer.parentElement?.scrollIntoView({ block: "center" });
  }

  step(by) {
    if (!this.matches.length) return;
    this.current = (this.current + by + this.matches.length) % this.matches.length;
    this.paint();
  }

  replaceOne() {
    const match = this.matches[this.current];
    if (!match) return;
    const editor = this.view.editor;
    editor.focus({ preventScroll: true });
    select(editor, match[0], match[1]);
    insertText(this.replace.value);  // one undoable edit; the input event saves it
    this.search({ keep: true });
    this.find.focus();
  }

  async replaceAll() {
    const total = this.matches.length;
    if (!total) return;
    const needle = this.find.value;
    const replacement = this.replace.value;
    const pattern = new RegExp(escapeRegExp(needle), this.matchCase.checked ? "gu" : "giu");
    const changed = await bulkEdit(this.view, {
      title: "Replace all?",
      message: `Replace ${total === 1 ? "the 1 match" : `all ${total.toLocaleString()} matches`} of “${needle}” with “${replacement}” in this chapter?`,
      confirmLabel: "Replace all",
      note: `Before replacing “${needle}” with “${replacement}”`,
      transform: (text) => {
        const skip = /[{]|:::/.test(needle) ? [] : layoutRanges(text);
        return text.replace(pattern, (found, at) => (skip.some(([from, to]) => at < to && from < at + found.length) ? found : replacement));
      },
      done: `Replaced ${total.toLocaleString()} ${total === 1 ? "match" : "matches"}.`,
    });
    if (changed) this.search({ keep: false });
  }

  destroy() {
    this.clear();
    this.view.editor.removeEventListener("input", this.onInput);
  }
}

export const findIcon = () => icon("search", "icon small");
