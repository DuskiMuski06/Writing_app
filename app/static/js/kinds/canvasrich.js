// Formatting in canvas notes (§25, P5): bold, italics, headings and bullets.
//
// The note's `text` stays plain, as before, so search, mentions and the export read
// its words; its formatting is kept beside it (app/doc_kinds.NoteFormat): spans of
// bold and italics by character offsets (code points, as Python counts), and a kind
// for each line ("" plain, "h" heading, "b" bullet). A note written before P5 has
// none and shows as it always did.
//
// The editor is a contenteditable holding a <div> per line and <strong>/<em> for
// the spans, read back into that model after each change. The commands work on the
// model and redraw it, so the result is the same in every browser: Bold, Italic,
// Heading and Bullets, in a row of buttons above the text (each showing whether it's
// on) and on keys: Ctrl+B, Ctrl+I as on the chapter page (§18), Ctrl+Alt+1 and
// Ctrl+Shift+8. Enter starts a new line (a bullet carries on; Enter on an empty
// bullet ends the list); pasting pastes plain text.
import { announce, h } from "../dom.js";

export const KINDS = { h: "heading", b: "bullet" };
const NAMES = { bold: "Bold", italic: "Italic", heading: "Heading", bullet: "Bullets" };
const KEYS = { bold: "Control+B", italic: "Control+I", heading: "Control+Alt+1", bullet: "Control+Shift+8" };
const FACES = { bold: "B", italic: "I", heading: "H", bullet: "•" };

const chars = (text) => Array.from(String(text ?? ""));
const lineCount = (text) => String(text ?? "").split("\n").length;

// --- the model ---

export const emptyFormat = () => ({ bold: [], italic: [], lines: [] });

export function normalFormat(format, length, count) {
  const spans = (list) => {
    const out = [];
    const clamped = [...(list || [])].map(([a, b]) => [Math.max(0, Math.min(a, length)), Math.max(0, Math.min(b, length))]);
    for (const [a, b] of clamped.sort((p, q) => p[0] - q[0] || p[1] - q[1])) {
      if (a >= b) continue;
      const last = out[out.length - 1];
      if (last && a <= last[1]) last[1] = Math.max(last[1], b);
      else out.push([a, b]);
    }
    return out;
  };
  const lines = (format?.lines || []).slice(0, count).map((k) => (k === "h" || k === "b" ? k : ""));
  while (lines.length && !lines[lines.length - 1]) lines.pop();
  return { bold: spans(format?.bold), italic: spans(format?.italic), lines };
}

const normal = (text, format) => ({ text, format: normalFormat(format, chars(text).length, lineCount(text)) });

// What the server keeps: null when nothing is formatted.
export function storedFormat(model) {
  const f = normalFormat(model.format, chars(model.text).length, lineCount(model.text));
  if (!f.bold.length && !f.italic.length && !f.lines.length) return null;
  const out = {};
  if (f.bold.length) out.bold = f.bold;
  if (f.italic.length) out.italic = f.italic;
  if (f.lines.length) out.lines = f.lines;
  return out;
}

export const sameFormat = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

const covers = (spans, at) => spans.some(([a, b]) => a <= at && at < b);

// The lines of a model, each with its kind and its runs of letters ({text, b, i}).
export function lineRuns(text, format) {
  const all = chars(text);
  const f = normalFormat(format, all.length, lineCount(text));
  const out = [];
  let start = 0;
  String(text ?? "").split("\n").forEach((line, index) => {
    const length = chars(line).length;
    const runs = [];
    for (let k = 0; k < length; k += 1) {
      const at = start + k;
      const b = covers(f.bold, at);
      const i = covers(f.italic, at);
      const last = runs[runs.length - 1];
      if (last && last.b === b && last.i === i) last.text += all[at];
      else runs.push({ text: all[at], b, i });
    }
    out.push({ kind: f.lines[index] || "", runs });
    start += length + 1;
  });
  return out;
}

// Change the letters between from and to (code points) to `insert`, moving the
// spans and line kinds with it.
export function spliceModel(model, from, to, insert) {
  const all = chars(model.text);
  const added = chars(insert);
  const delta = added.length - (to - from);
  const at = (p) => (p <= from ? p : p >= to ? p + delta : from + added.length);
  const move = (spans) => spans.map(([a, b]) => [at(a), at(b)]);
  const text = [...all.slice(0, from), ...added, ...all.slice(to)].join("");
  const [firstLine, lastLine] = linesOf(model.text, from, to);
  const lines = [...(model.format?.lines || [])];
  while (lines.length <= lastLine) lines.push("");
  const keep = lines[firstLine] || "";
  lines.splice(firstLine, lastLine - firstLine + 1, keep, ...Array(insert.split("\n").length - 1).fill(keep === "b" ? "b" : ""));
  return normal(text, { bold: move(model.format?.bold || []), italic: move(model.format?.italic || []), lines });
}

const lettersIn = (model, from, to) => {
  const letters = chars(model.text);
  const out = [];
  for (let k = from; k < to; k += 1) if (letters[k] !== "\n") out.push(k);
  return out;
};

// Bold or italic on from..to: on when any of it lacks it, else off.
export function toggleSpan(model, key, from, to) {
  const spans = normalFormat(model.format, chars(model.text).length, lineCount(model.text))[key];
  const wanted = lettersIn(model, from, to);
  if (!wanted.length) return { model, on: covers(spans, from) };
  const on = !wanted.every((k) => covers(spans, k));
  const next = on ? [...spans, [from, to]] : spans.flatMap(([a, b]) => [[a, Math.min(b, from)], [Math.max(a, to), b]]);
  return { model: normal(model.text, { ...model.format, [key]: next }), on };
}

// The lines from..to touch, as [first, last].
export function linesOf(text, from, to) {
  const letters = chars(text);
  const count = (end) => letters.slice(0, end).filter((c) => c === "\n").length;
  return [count(from), count(to)];
}

// Heading or bullets on the lines from..to touch: on unless all of them have it.
export function toggleLines(model, kind, from, to) {
  const [first, last] = linesOf(model.text, from, to);
  const lines = [...(model.format?.lines || [])];
  while (lines.length <= last) lines.push("");
  let all = true;
  for (let i = first; i <= last; i += 1) if (lines[i] !== kind) all = false;
  for (let i = first; i <= last; i += 1) lines[i] = all ? "" : kind;
  return { model: normal(model.text, { ...model.format, lines }), on: !all };
}

export function isOnAt(model, command, from, to) {
  const f = normalFormat(model.format, chars(model.text).length, lineCount(model.text));
  if (command === "bold" || command === "italic") {
    const wanted = lettersIn(model, from, to);
    if (!wanted.length) return from > 0 && covers(f[command], from - 1);
    return wanted.every((k) => covers(f[command], k));
  }
  const [first, last] = linesOf(model.text, from, to);
  const kind = command === "heading" ? "h" : "b";
  for (let i = first; i <= last; i += 1) if ((f.lines[i] || "") !== kind) return false;
  return true;
}

// --- drawing ---

function runNodes(runs) {
  return runs.map((run) => {
    let node = document.createTextNode(run.text);
    if (run.i) node = h("em", {}, node);
    if (run.b) node = h("strong", {}, node);
    return node;
  });
}

const lineEl = ({ kind, runs }, editing) => h("div", {
  class: `cv-line${kind ? ` is-${KINDS[kind]}` : ""}`, ...(editing ? { dataset: { kind } } : {}),
}, ...(runs.length ? runNodes(runs) : [h("br")]));

// The note as the tile shows it.
export const richNodes = (text, format) => lineRuns(text, format).map((line) => lineEl(line, false));

function drawField(field, model) {
  field.replaceChildren(...lineRuns(model.text, model.format).map((line) => lineEl(line, true)));
  field.classList.toggle("is-empty", !model.text);
}

// --- reading the editor back, with where its selection is ---

const BOLD = /^(STRONG|B)$/;
const ITALIC = /^(EM|I)$/;
const LINE = /^(DIV|P|LI|H[1-6])$/;

// The model, and the code-point offsets of the given DOM points ([node, offset]).
export function readField(field, points = []) {
  const out = [];
  const bold = [];
  const italic = [];
  const kinds = [];
  const found = points.map(() => null);
  let lineOpen = false;
  const mark = (node, index) => points.forEach((p, n) => { if (found[n] === null && p && p[0] === node && p[1] === index) found[n] = out.length; });
  const newLine = (kind) => {
    if (kinds.length) out.push("\n");
    kinds.push(kind);
    lineOpen = true;
  };
  const visit = (node, b, i, lineDiv) => {
    if (node.nodeType === Node.TEXT_NODE) {
      if (!lineOpen) newLine("");
      let unit = 0;
      for (const ch of node.data) {
        mark(node, unit);
        if (ch === "\n") newLine("");
        else if (ch !== "​") {
          if (b) bold.push(out.length);
          if (i) italic.push(out.length);
          out.push(ch);
        }
        unit += ch.length;
      }
      mark(node, node.data.length);
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (node.nodeName === "BR") {
      const lastInLine = lineDiv && !node.nextSibling && node.parentNode === lineDiv;
      if (!lineOpen) newLine("");
      else if (!lastInLine) newLine("");
      return;
    }
    const isLine = LINE.test(node.nodeName);
    if (isLine) {
      const given = node.dataset?.kind;
      newLine(given === "h" || given === "b" ? given : /^H[1-6]$/.test(node.nodeName) ? "h" : node.nodeName === "LI" ? "b" : "");
      lineDiv = node;
    }
    const nb = b || BOLD.test(node.nodeName);
    const ni = i || ITALIC.test(node.nodeName);
    node.childNodes.forEach((child, index) => {
      mark(node, index);
      if (child.nodeType === Node.ELEMENT_NODE && LINE.test(child.nodeName)) lineOpen = false;
      visit(child, nb, ni, lineDiv);
    });
    mark(node, node.childNodes.length);
    if (isLine) lineOpen = false;
  };
  field.childNodes.forEach((child, index) => {
    mark(field, index);
    if (child.nodeType === Node.ELEMENT_NODE && LINE.test(child.nodeName)) lineOpen = false;
    visit(child, false, false, null);
  });
  mark(field, field.childNodes.length);
  if (!kinds.length) kinds.push("");
  const toSpans = (list) => {
    const spans = [];
    for (const k of list) {
      const last = spans[spans.length - 1];
      if (last && last[1] === k) last[1] = k + 1;
      else spans.push([k, k + 1]);
    }
    return spans;
  };
  return { model: normal(out.join(""), { bold: toSpans(bold), italic: toSpans(italic), lines: kinds }), offsets: found };
}

// The DOM point at a code-point offset, in a field drawn by drawField.
function pointAt(field, offset) {
  let left = offset;
  const lines = [...field.children];
  for (const line of lines) {
    const walker = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    let lastText = null;
    while (node) {
      let unit = 0;
      for (const ch of node.data) {
        if (left === 0) return [node, unit];
        left -= 1;
        unit += ch.length;
      }
      lastText = node;
      node = walker.nextNode();
    }
    if (left === 0) return lastText ? [lastText, lastText.data.length] : [line, 0];
    left -= 1;  // the line break
  }
  const last = lines[lines.length - 1];
  return last ? [last, last.childNodes.length] : [field, 0];
}

export function selectRange(field, from, to = from) {
  const range = document.createRange();
  range.setStart(...pointAt(field, from));
  range.setEnd(...pointAt(field, to));
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}

// --- the editor ---

const commandFor = (event) => {
  if (!(event.ctrlKey || event.metaKey)) return "";
  const key = event.key.toLowerCase();
  if (!event.altKey && !event.shiftKey && key === "b") return "bold";
  if (!event.altKey && !event.shiftKey && key === "i") return "italic";
  if (event.altKey && !event.shiftKey && event.code === "Digit1") return "heading";
  if (event.shiftKey && !event.altKey && event.code === "Digit8") return "bullet";
  return "";
};

/**
 * A formatted note editor: { el (the field), bar (the buttons), model(), set(model),
 * focusEnd(), stop() }. onChange is called after each change; onKeyDown first for
 * every key (it may preventDefault).
 */
export function richField({ label, placeholder = "", onChange, onKeyDown } = {}) {
  const field = h("div", {
    class: "cv-note-field is-rich editable", contenteditable: "true", role: "textbox", "aria-multiline": "true", "aria-label": label,
    "data-placeholder": placeholder, spellcheck: "true",
  });
  let model = normal("", null);
  const undo = [];
  const redo = [];
  let lastPush = 0;

  const selection = () => {
    const sel = window.getSelection();
    if (!sel?.rangeCount || !field.contains(sel.anchorNode)) {
      const end = chars(model.text).length;
      return { from: end, to: end };
    }
    const { model: read, offsets } = readField(field, [[sel.anchorNode, sel.anchorOffset], [sel.focusNode, sel.focusOffset]]);
    model = read;
    const [a, b] = offsets.map((o) => (o === null ? chars(read.text).length : o));
    return { from: Math.min(a, b), to: Math.max(a, b) };
  };
  const copy = () => ({ text: model.text, format: structuredClone(model.format) });

  const remember = (force = false) => {
    const now = Date.now();
    if (!force && now - lastPush < 800 && undo.length) return;
    lastPush = now;
    const { from, to } = selection();
    undo.push({ model: copy(), from, to });
    if (undo.length > 200) undo.shift();
    redo.length = 0;
  };

  let update = () => {};
  const show = (next, from, to = from) => {
    model = next;
    drawField(field, model);
    if (document.activeElement === field) selectRange(field, from, to);
    onChange?.();
    update();
  };

  // Anything but lines of letters, <strong>, <em> and a last <br> is redrawn from the model.
  const tidy = () => {
    const odd = !field.childNodes.length || [...field.childNodes].some((line) => line.nodeType !== Node.ELEMENT_NODE || line.nodeName !== "DIV"
      || !line.classList.contains("cv-line")
      || line.querySelector("div, p, span, b, i, font, h1, h2, h3, h4, h5, h6, li, ul, ol, a, img")
      || [...line.querySelectorAll("br")].some((br) => br.nextSibling || br.parentNode !== line)
      || (line.dataset.kind || "") !== (line.classList.contains("is-heading") ? "h" : line.classList.contains("is-bullet") ? "b" : ""));
    if (!odd) {
      model = readField(field).model;
      field.classList.toggle("is-empty", !model.text);
      return;
    }
    const { from, to } = selection();
    show(model, from, to);
  };

  const command = (name) => {
    const { from, to } = selection();
    let result;
    if (name === "bold" || name === "italic") {
      let a = from;
      let b = to;
      if (a === b) {  // the word at the caret
        const letters = chars(model.text);
        const word = /[\p{L}\p{N}'’_-]/u;
        while (a > 0 && word.test(letters[a - 1])) a -= 1;
        while (b < letters.length && word.test(letters[b])) b += 1;
        if (a === b) {
          announce("Select some text, or put the caret in a word, first.");
          return;
        }
      }
      remember(true);
      result = toggleSpan(model, name, a, b);
    } else {
      remember(true);
      result = toggleLines(model, name === "heading" ? "h" : "b", from, to);
    }
    show(result.model, from, to);
    announce(`${NAMES[name]} ${result.on ? "on" : "off"}.`);
  };

  field.addEventListener("keydown", (event) => {
    onKeyDown?.(event);
    if (event.defaultPrevented) return;
    const name = commandFor(event);
    if (name) {
      event.preventDefault();
      command(name);
      return;
    }
    const key = event.key.toLowerCase();
    if ((event.ctrlKey || event.metaKey) && !event.altKey && key === "u") {
      event.preventDefault();  // no underline in notes
      return;
    }
    if ((event.ctrlKey || event.metaKey) && !event.altKey && (key === "z" || key === "y")) {
      event.preventDefault();
      const back = key === "z" && !event.shiftKey;
      const step = (back ? undo : redo).pop();
      if (!step) return;
      const { from, to } = selection();
      (back ? redo : undo).push({ model: copy(), from, to });
      lastPush = 0;
      show(step.model, step.from, step.to);
      return;
    }
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      const { from, to } = selection();
      remember(true);
      const [line] = linesOf(model.text, from, from);
      const kind = model.format.lines[line] || "";
      if (kind === "b" && !model.text.split("\n")[line].trim() && from === to) {  // an empty bullet ends the list
        show(toggleLines(model, "b", from, from).model, from);
        announce("Bullets off.");
        return;
      }
      let next = spliceModel(model, from, to, "\n");
      if (kind === "h") {
        const lines = [...next.format.lines];
        lines[line + 1] = "";
        next = normal(next.text, { ...next.format, lines });
      }
      show(next, from + 1);
    }
  });
  field.addEventListener("beforeinput", (event) => {
    if (/^format/.test(event.inputType || "")) {
      event.preventDefault();  // the browser's own formatting: ours instead
      return;
    }
    if (event.inputType === "insertText" || event.inputType?.startsWith("delete")) remember();
  });
  field.addEventListener("input", (event) => {
    if (event.isComposing) return;
    tidy();
    onChange?.();
    update();
  });
  field.addEventListener("compositionend", () => {
    tidy();
    onChange?.();
  });
  field.addEventListener("paste", (event) => {
    event.preventDefault();
    const pasted = (event.clipboardData?.getData("text/plain") || "").replace(/\r\n?/g, "\n");
    if (!pasted) return;
    const { from, to } = selection();
    remember(true);
    show(spliceModel(model, from, to, pasted), from + chars(pasted).length);
  });
  field.addEventListener("drop", (event) => event.preventDefault());

  const buttons = Object.keys(NAMES).map((name) => {
    const button = h("button", {
      type: "button", class: `cv-format-button is-${name}`, "aria-label": NAMES[name], title: `${NAMES[name]} (${KEYS[name].replace(/Control/g, "Ctrl")})`,
      "aria-keyshortcuts": KEYS[name], "aria-pressed": "false", tabindex: "-1", dataset: { command: name },
    }, FACES[name]);
    button.addEventListener("pointerdown", (event) => event.preventDefault());  // the text keeps its selection
    button.addEventListener("click", () => {
      if (document.activeElement !== field) field.focus();
      command(name);
    });
    return button;
  });
  const bar = h("div", { class: "cv-format", role: "toolbar", "aria-label": "Note formatting" }, ...buttons);
  update = () => {
    const sel = window.getSelection();
    if (!sel?.rangeCount || !field.contains(sel.anchorNode)) return;
    const { from, to } = selection();
    for (const button of buttons) button.setAttribute("aria-pressed", String(isOnAt(model, button.dataset.command, from, to)));
  };
  const onSelection = () => update();
  document.addEventListener("selectionchange", onSelection);

  return {
    el: field,
    bar,
    model: () => {
      if (field.isConnected && field.childNodes.length) model = readField(field).model;
      return model;
    },
    set(next) {
      model = normal(String(next.text ?? ""), next.format);
      drawField(field, model);
    },
    focusEnd() {
      field.focus();
      selectRange(field, chars(model.text).length);
    },
    stop: () => document.removeEventListener("selectionchange", onSelection),
  };
}
