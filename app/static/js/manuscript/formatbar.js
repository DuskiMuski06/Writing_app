// The formatting row (expression, §18), Write mode only, under the page's toolbar.
// Every button and shortcut only adds or removes marker text (text.js): one action,
// one Ctrl+Z, the caret or selection on the same letters. A button shows what the caret
// or selection already has. While a composition is open (a dead key, an IME) nothing
// here acts: the text isn't settled yet.
import { h, icon } from "../dom.js";
import { isFormatted, layoutState, MAX_INDENT, mayHaveMarker } from "./format.js";
import { changeLayout, readText, selectionInLine, selectionLine, selectionOffsets, toggleFormat } from "./text.js";

const STYLE = [
  { kind: "b", label: "Bold", letter: "B", key: "b", shortcut: "Ctrl+B", aria: "Control+B" },
  { kind: "i", label: "Italic", letter: "I", key: "i", shortcut: "Ctrl+I", aria: "Control+I" },
  { kind: "u", label: "Underline", letter: "U", key: "u", shortcut: "Ctrl+U", aria: "Control+U" },
];
const ALIGN = [
  { align: "left", label: "Align left", icon: "align-left", said: "Aligned left." },
  { align: "center", label: "Centre", icon: "align-center", key: "e", shortcut: "Ctrl+E", aria: "Control+E", said: "Centred." },
  { align: "right", label: "Align right", icon: "align-right", said: "Aligned right." },
  { align: "justify", label: "Justify", icon: "align-justify", said: "Justified." },
];
const INDENT = [
  { first: true, label: "First-line indent", icon: "indent-first" },
  { indent: 1, label: "Increase indent", icon: "indent-more", key: "m", shortcut: "Ctrl+M", aria: "Control+M" },
  { indent: -1, label: "Decrease indent", icon: "indent-less", key: "m", shift: true, shortcut: "Ctrl+Shift+M", aria: "Control+Shift+M" },
];
const ALL = [...STYLE, ...ALIGN, ...INDENT];

export class FormatBar {
  // view: { editor, session, say(text), mode }
  constructor(view) {
    this.view = view;
    const make = (action) => {
      const hint = action.shortcut ? `${action.label} (${action.shortcut})` : action.label;
      const toggles = !action.indent;
      const button = h("button", {
        type: "button", class: `ms-format-button${action.kind ? ` ms-format-${action.kind}` : ""}`, "aria-label": action.label, title: hint, tabindex: "-1",
        ...(toggles ? { "aria-pressed": "false" } : {}), ...(action.aria ? { "aria-keyshortcuts": action.aria } : {}),
      }, action.icon ? icon(action.icon, "icon small") : action.letter);
      // Pressing a button mustn't take the selection from the text.
      button.addEventListener("mousedown", (event) => event.preventDefault());
      button.addEventListener("click", () => this.act(action));
      action.button = button;
      return button;
    };
    const group = (label, actions) => h("div", { class: "ms-format-group", role: "group", "aria-label": label }, actions.map(make));
    this.groups = [group("Text style", STYLE), group("Alignment", ALIGN), group("Indent", INDENT)];
    this.buttons = ALL.map((action) => action.button);
    this.buttons[0].tabIndex = 0;
    this.el = h("div", { class: "ms-format", role: "toolbar", "aria-label": "Formatting", "aria-orientation": "horizontal" }, this.groups);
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
    if (!selectionOffsets(editor)) return false;
    const before = this.states();
    if (action.kind) {
      toggleFormat(editor, action.kind);
      this.view.say(`${action.label} ${before?.[action.kind] ? "off" : "on"}.`);
    } else if (action.align) {
      const changed = changeLayout(editor, { align: action.align });
      const undone = before?.align === action.align;
      this.view.say(changed ? (undone ? ALIGN[0].said : action.said) : action.said);
    } else if (action.first) {
      changeLayout(editor, { first: true });
      this.view.say(`First-line indent ${before?.first ? "off" : "on"}.`);
    } else {
      const changed = changeLayout(editor, { indent: action.indent });
      const after = this.states()?.indent ?? 0;
      this.view.say(changed ? (after ? `Indent level ${after}.` : "No indent.") : (action.indent > 0 ? `The most indent there is: level ${MAX_INDENT}.` : "No indent to take away."));
    }
    this.refresh();
    return true;
  }

  // The shortcuts, in the text. Returns whether the key was taken.
  onEditorKey(event) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.isComposing) return false;
    const key = event.key.toLowerCase();
    const action = ALL.find((item) => item.key === key && Boolean(item.shift) === event.shiftKey);
    if (!action) return false;
    event.preventDefault();  // the browser's own: formatting, page source, the address bar, mute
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

  // What the caret or selection has. This runs as the caret moves and as text is typed,
  // so a plain line costs a look at its text, and its block already says its layout.
  states() {
    const { editor } = this.view;
    const line = selectionLine(editor);
    if (line && !line.hasAttribute("data-fence")) {
      const inLine = mayHaveMarker(line.textContent) ? selectionInLine(editor) : null;
      const out = Object.fromEntries(STYLE.map((action) => [action.kind, inLine ? isFormatted(inLine.text, inLine.from, inLine.to, action.kind) : false]));
      const { dataset } = line;
      return { ...out, align: dataset.align || "left", first: "first" in dataset, indent: Number(dataset.indent || 0) };
    }
    const at = selectionOffsets(editor);
    if (!at) return null;
    const text = readText(editor);
    const out = Object.fromEntries(STYLE.map((action) => [action.kind, isFormatted(text, at.from, at.to, action.kind)]));
    return { ...out, ...layoutState(text, at.from, at.to) };
  }

  refresh() {
    if (this.view.mode === "read" || !this.view.editor.isConnected) return;
    const states = this.states();
    if (!states) return;  // the selection is elsewhere: the buttons keep what they last said
    // Only what changed: an attribute set to the value it has still costs the browser style work.
    const set = (action, name, on) => {
      if (action.button.getAttribute(name) !== String(on)) action.button.setAttribute(name, String(on));
    };
    const press = (action, on) => set(action, "aria-pressed", on);
    for (const action of STYLE) press(action, states[action.kind]);
    for (const action of ALIGN) press(action, states.align === action.align);
    press(INDENT[0], states.first);
    set(INDENT[1], "aria-disabled", states.indent >= MAX_INDENT);
    set(INDENT[2], "aria-disabled", states.indent <= 0);
  }

  setHidden(hidden) {
    this.el.hidden = hidden;
  }

  destroy() {
    document.removeEventListener("selectionchange", this.onSelection);
    if (this.frame) cancelAnimationFrame(this.frame);
  }
}
