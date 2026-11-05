// The formatting row (expression, §18), Write mode only, under the page's toolbar.
// Every button and shortcut only adds or removes marker text (text.js toggleFormat):
// one action, one Ctrl+Z, the caret or selection on the same letters. A button shows
// whether the caret or selection already has its formatting. While a composition is
// open (a dead key, an IME) nothing here acts: the text isn't settled yet.
import { h } from "../dom.js";
import { isFormatted } from "./format.js";
import { readText, selectionInLine, selectionOffsets, toggleFormat } from "./text.js";

const ACTIONS = [
  { kind: "b", label: "Bold", letter: "B", key: "b", shortcut: "Ctrl+B", aria: "Control+B" },
  { kind: "i", label: "Italic", letter: "I", key: "i", shortcut: "Ctrl+I", aria: "Control+I" },
  { kind: "u", label: "Underline", letter: "U", key: "u", shortcut: "Ctrl+U", aria: "Control+U" },
];

export class FormatBar {
  // view: { editor, session, say(text), mode }
  constructor(view) {
    this.view = view;
    this.buttons = ACTIONS.map((action, i) => {
      const button = h("button", {
        type: "button", class: `ms-format-button ms-format-${action.kind}`, "aria-pressed": "false", "aria-label": action.label,
        "aria-keyshortcuts": action.aria, title: `${action.label} (${action.shortcut})`, tabindex: i === 0 ? "0" : "-1",
      }, action.letter);
      // Pressing a button mustn't take the selection from the text.
      button.addEventListener("mousedown", (event) => event.preventDefault());
      button.addEventListener("click", () => this.act(action));
      return button;
    });
    this.el = h("div", { class: "ms-format", role: "toolbar", "aria-label": "Formatting", "aria-orientation": "horizontal" },
      h("div", { class: "ms-format-group", role: "group", "aria-label": "Text style" }, this.buttons));
    this.el.addEventListener("keydown", (event) => this.onKey(event));
    this.onSelection = () => {
      if (this.frame) return;
      this.frame = requestAnimationFrame(() => {
        this.frame = 0;
        this.refresh();
      });
    };
    document.addEventListener("selectionchange", this.onSelection);
  }

  get composing() {
    return Boolean(this.view.session.composing);
  }

  act(action) {
    const { editor } = this.view;
    if (this.composing || this.view.mode === "read" || editor.contentEditable !== "true") return false;
    editor.focus({ preventScroll: true });
    const wasOn = this.isOn(action.kind);
    if (!selectionOffsets(editor)) return false;
    toggleFormat(editor, action.kind);
    this.refresh();
    this.view.say(`${action.label} ${wasOn ? "off" : "on"}.`);
    return true;
  }

  // Ctrl+B, Ctrl+I and Ctrl+U, in the text. Returns whether the key was taken.
  onEditorKey(event) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.isComposing) return false;
    const action = ACTIONS.find((item) => item.key === event.key.toLowerCase());
    if (!action) return false;
    event.preventDefault();  // the browser's own formatting, and Ctrl+U's page source
    this.act(action);
    return true;
  }

  onKey(event) {
    const at = this.buttons.indexOf(document.activeElement);
    if (at < 0) return;
    const last = this.buttons.length - 1;
    const to = { ArrowRight: at === last ? 0 : at + 1, ArrowLeft: at === 0 ? last : at - 1, Home: 0, End: last }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    for (const button of this.buttons) button.tabIndex = -1;
    this.buttons[to].tabIndex = 0;
    this.buttons[to].focus();
  }

  // Whether each style is on at the selection, reading only its line when it's in one:
  // this runs as the caret moves and as text is typed.
  states() {
    const { editor } = this.view;
    const inLine = selectionInLine(editor);
    const at = inLine || selectionOffsets(editor);
    if (!at) return null;
    const text = inLine ? inLine.text : readText(editor);
    return Object.fromEntries(ACTIONS.map((action) => [action.kind, isFormatted(text, at.from, at.to, action.kind)]));
  }

  isOn(kind) {
    return Boolean(this.states()?.[kind]);
  }

  refresh() {
    if (this.view.mode === "read" || !this.view.editor.isConnected) return;
    const states = this.states();
    if (!states) return;  // the selection is elsewhere: the buttons keep what they last said
    ACTIONS.forEach((action, i) => {
      const on = String(states[action.kind]);
      if (this.buttons[i].getAttribute("aria-pressed") !== on) this.buttons[i].setAttribute("aria-pressed", on);
    });
  }

  setHidden(hidden) {
    this.el.hidden = hidden;
  }

  destroy() {
    document.removeEventListener("selectionchange", this.onSelection);
    if (this.frame) cancelAnimationFrame(this.frame);
  }
}
