// The chapter editor's text (manuscript, M2): one block (<div>) per line inside a
// contenteditable="true" root. Measured in M0: a block per line keeps typing in a
// 30,000-word chapter at 14 ms a key, where one long block costs 30+ ms.
//
// Only text ever goes in: formatting commands are refused, pastes and drops go in
// as escaped blocks through execCommand (so a paste is exact and one Ctrl+Z
// undoes it), and the text is read back by walking blocks. Nothing here changes
// what was typed; nothing outside these helpers touches the blocks while the
// chapter is being edited, so the browser's own undo stack stays whole.
//
// Formatting (expression, §18): a line's markers are text; only how they're shown
// is spans, worked out from the text (format.js). Spans set directly by script would
// break Ctrl+Z (tested: it does nothing, or corrupts the text), so while editing they
// change only through execCommand, as a step that changes no text, and only when a
// line's markers changed. Undo skips those steps (historyStep). Never during a
// composition: dead keys and IMEs own the text node until they finish.

import { countWords as count, mayHaveMarker, parseInline, toggleText } from "./format.js";

const NL = "\n";

export const escapeHtml = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

const CLASSES = { b: "ms-b", i: "ms-i", u: "ms-u" };
const MARKER_CLASS = "ms-mk";

// What a line's elements should be: strings (a link is its own text) and marked runs.
function shown(nodes) {
  const out = [];
  for (const node of nodes) {
    const piece = typeof node === "string" ? node : node.k === "link" ? node.raw : { ...node, kids: shown(node.kids) };
    if (typeof piece === "string" && typeof out[out.length - 1] === "string") out[out.length - 1] += piece;
    else out.push(piece);
  }
  return out;
}

function fill(parent, nodes) {
  for (const node of nodes) {
    if (typeof node === "string") {
      parent.append(node);
    } else {
      const span = document.createElement("span");
      span.className = CLASSES[node.k];
      const marker = (text) => {
        const el = document.createElement("span");
        el.className = MARKER_CLASS;
        el.textContent = text;
        return el;
      };
      span.append(marker(node.open));
      fill(span, node.kids);
      span.append(marker(node.close));
      parent.append(span);
    }
  }
}

function block(line) {
  const div = document.createElement("div");
  if (!line) div.append(document.createElement("br"));
  else if (mayHaveMarker(line)) fill(div, shown(parseInline(line)));
  else div.textContent = line;
  return div;
}

// The same, as markup for execCommand, every piece of text escaped.
function markup(nodes) {
  return nodes.map((node) => (typeof node === "string" ? escapeHtml(node)
    : `<span class="${CLASSES[node.k]}"><span class="${MARKER_CLASS}">${escapeHtml(node.open)}</span>${markup(node.kids)}<span class="${MARKER_CLASS}">${escapeHtml(node.close)}</span></span>`)).join("");
}

function lineMarkup(line) {
  if (!line) return "<br>";
  return mayHaveMarker(line) ? markup(shown(parseInline(line))) : escapeHtml(line);
}

/** Replace everything (opening a chapter): not undoable, so only before editing starts. */
export function setLines(root, text) {
  const lines = String(text ?? "").split(NL);
  root.replaceChildren(...lines.map(block));
}

/** The text, a line per block. Anything the browser added (a stray <span>, text
 *  outside a block) is read through, never lost. */
export function readText(root) {
  const lines = [];
  let line = null;
  const walk = (node, top) => {
    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) {
        line = (line ?? "") + child.data;
      } else if (child.nodeName === "BR") {
        // A <br> ends a line inside a block, except the one that only gives an
        // empty block its height.
        if (child.nextSibling || !top) {
          lines.push(line ?? "");
          line = null;
        } else if (line === null) {
          line = "";
        }
      } else if (child.nodeType === Node.ELEMENT_NODE) {
        if (/^(DIV|P|LI|H[1-6]|BLOCKQUOTE)$/.test(child.nodeName)) {
          if (line !== null) { lines.push(line); line = null; }
          const count = lines.length;
          walk(child, true);
          // An empty block is an empty line; one holding only blocks adds none of its own.
          if (line !== null || lines.length === count) lines.push(line ?? "");
          line = null;
        } else {
          walk(child, false);  // an inline element: its text is the line's
        }
      }
    }
  };
  walk(root, false);
  if (line !== null) lines.push(line);
  return lines.join(NL);
}

/** Lines of the root as blocks, for mapping text offsets to DOM positions. The
 *  innermost ones: inserting over whole lines makes the browser put the new blocks
 *  inside a block of their own, each still a line (readText reads them that way). */
export function blocks(root) {
  const out = [];
  const walk = (parent) => {
    for (const child of parent.children) {
      if (child.nodeName === "BR" || child.nodeName === "SPAN") continue;
      if (child.querySelector("div")) walk(child);
      else out.push(child);
    }
  };
  walk(root);
  return out;
}

const blocksMarkup = (lines) => lines.map((l) => `<div>${lineMarkup(l)}</div>`).join("");

/**
 * Insert text at the selection, as the user's own edit (undoable): exact, or not at
 * all (false). Where several lines meet existing ones the browser's result depends on
 * what's there (a paste starting or ending in a blank line gains another), so the
 * result is checked. If it's wrong, that step is taken back and the whole text goes in
 * with the insert already made, which comes out exact: still one Ctrl+Z.
 */
export function insertText(text) {
  const lines = String(text ?? "").replace(/\r\n?/g, NL).split(NL);
  // Remembered for syncLines: the caret may be put elsewhere before it runs.
  const anchor = getSelection()?.anchorNode;
  const root = (anchor?.nodeType === Node.ELEMENT_NODE ? anchor : anchor?.parentElement)?.closest?.(".ms-text");
  const line = root ? lineOf(root, getSelection().getRangeAt(0).startContainer) : null;
  insertedAt = line ? { root, index: blocks(root).indexOf(line), count: lines.length } : null;
  if (lines.length === 1) return document.execCommand("insertText", false, lines[0]);
  const at = root ? selectionOffsets(root) : null;
  if (!at) return document.execCommand("insertHTML", false, blocksMarkup(lines));
  const before = readText(root);
  const inserted = lines.join(NL);
  const expected = before.slice(0, at.from) + inserted + before.slice(at.to);
  document.execCommand("insertHTML", false, blocksMarkup(lines));
  if (readText(root) === expected) return true;
  document.execCommand("undo");
  const everything = document.createRange();
  everything.selectNodeContents(root);
  getSelection().removeAllRanges();
  getSelection().addRange(everything);
  document.execCommand("insertHTML", false, blocksMarkup(expected.split(NL)));
  if (readText(root) === expected) {
    select(root, at.from + inserted.length);
    return true;
  }
  if (readText(root) !== before) document.execCommand("undo");
  console.error("A paste couldn't go in exactly, so nothing was changed.");
  return false;
}

// --- keeping spans true to the text ---

// Whether these siblings (up to `stop`) already are these nodes. The browser may split
// text nodes and leaves a <br> to hold a line open; neither matters.
function sameChildren(first, stop, nodes) {
  let child = first;
  const skip = () => { while (child !== stop && child?.nodeName === "BR") child = child.nextSibling; };
  for (const node of nodes) {
    skip();
    if (typeof node === "string") {
      let text = "";
      while (child !== stop && child?.nodeType === Node.TEXT_NODE) {
        text += child.data;
        child = child.nextSibling;
      }
      if (text !== node) return false;
    } else {
      if (child === stop || child?.nodeName !== "SPAN" || child.className !== CLASSES[node.k] || child.attributes.length !== 1) return false;
      const open = child.firstChild;
      const close = child.lastChild;
      if (!open || open === close || open.className !== MARKER_CLASS || close.className !== MARKER_CLASS
          || open.textContent !== node.open || close.textContent !== node.close) return false;
      if (!sameChildren(open.nextSibling, close, node.kids)) return false;
      child = child.nextSibling;
    }
  }
  skip();
  while (child !== stop && child?.nodeType === Node.TEXT_NODE && !child.data) child = child.nextSibling;
  return child === stop;
}

function lineIsTrue(element) {
  const text = element.textContent;
  if (!mayHaveMarker(text)) {
    for (const child of element.children) if (child.nodeName !== "BR") return false;
    return true;
  }
  return sameChildren(element.firstChild, null, shown(parseInline(text)));
}

// The line a node is in: its nearest block, or a child of the root for anything loose.
const lineOf = (root, node) => {
  const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
  const block = element?.closest("div");
  if (block && block !== root && root.contains(block)) return block;
  let at = node;
  while (at && at.parentNode !== root) at = at.parentNode;
  return at;
};

let rebuilding = false;
let insertedAt = null;  // { root, index, count }: the lines an insert just touched
const remembered = new WeakMap();  // root -> what the buttons did, for the selection on undo and redo
const REMEMBER = 50;

// Rewrite these lines' spans as one undoable step that changes no text.
function rebuild(root, element) {
  const range = document.createRange();
  range.selectNodeContents(element);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
  const html = lineMarkup(element.textContent);
  rebuilding = true;
  // The only line: without a block round it, the browser drops the line's <div>.
  document.execCommand("insertHTML", false, element.parentNode === root && root.children.length === 1 ? `<div>${html}</div>` : html);
  rebuilding = false;
}

/** After an edit: the lines it touched, and the line where a multi-line insert began. */
export function syncLines(root) {
  if (rebuilding) return false;
  const inserted = insertedAt?.root === root ? insertedAt : null;
  insertedAt = null;
  const selection = getSelection();
  if (!selection?.rangeCount) return false;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return false;
  const start = lineOf(root, range.startContainer);
  const end = lineOf(root, range.endContainer);
  const lines = inserted ? blocks(root) : null;
  const wanted = new Set([start?.previousElementSibling, start, end,
    inserted ? lines[inserted.index] : null, inserted ? lines[inserted.index + inserted.count - 1] : null]);
  // A block still holding blocks isn't a line: its spans are its lines' business.
  const wrong = [...wanted].filter((element) => element?.nodeType === Node.ELEMENT_NODE && root.contains(element) && !element.querySelector("div") && !lineIsTrue(element));
  if (!wrong.length) return false;
  const caret = selectionOffsets(root);
  const text = readText(root);
  const all = blocks(root);
  for (const index of wrong.map((element) => all.indexOf(element))) {
    if (index < 0) continue;
    rebuild(root, blocks(root)[index]);
    // Spans never change the text. If this did, it's taken back: not one word is lost for a look.
    if (readText(root) !== text) {
      document.execCommand("undo");
      console.error("Formatting a line would have changed its text, so it wasn't done.");
      break;
    }
  }
  if (caret) select(root, caret.from, caret.to);
  return true;
}

const sameLines = (lines, at, wanted) => wanted.every((line, i) => lines[at + i] === line);

// The browser puts a button's undo back with the whole line selected (that's what the
// command replaced); the selection goes back on the letters it was on.
function restoreSelection(root, command, before, now) {
  const list = remembered.get(root);
  if (!list) return;
  const was = before.split(NL);
  const is = now.split(NL);
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const entry = list[i];
    const [from, to, at] = command === "undo" ? [entry.after, entry.before, entry.selectedBefore] : [entry.before, entry.after, entry.selectedAfter];
    if (was.length - from.length === is.length - to.length && sameLines(was, entry.first, from) && sameLines(is, entry.first, to)) {
      const start = is.slice(0, entry.first).reduce((n, line) => n + line.length + 1, 0);
      select(root, start + at.from, start + at.to);
      return;
    }
  }
}

/** One press of undo or redo: steps that changed no text aren't a press of their own. */
export function historyStep(root, command) {
  const before = readText(root);
  let now = before;
  let steps = 0;
  rebuilding = true;
  try {
    do {
      if (!document.execCommand(command)) break;
      steps += 1;
      now = readText(root);
    } while (steps < 20 && now === before);
    if (command === "redo" && steps) {
      // A spans step belongs right after the edit it follows. Taken back if it isn't one;
      // either way the caret stays where this press put it.
      const caret = selectionOffsets(root);
      if (document.execCommand("redo") && readText(root) !== now) document.execCommand("undo");
      if (caret) select(root, caret.from, caret.to);
    }
  } finally {
    rebuilding = false;
  }
  if (now !== before) restoreSelection(root, command, before, now);
  return steps;
}

/** Bold, italic or underline on or off at the selection; one Ctrl+Z, the selection on the same letters. */
export function toggleFormat(root, kind) {
  const at = selectionOffsets(root);
  if (!at) return false;
  const text = readText(root);
  const change = toggleText(text, at.from, at.to, kind);
  if (!change) return false;
  const lines = text.split(NL);
  const start = lines.slice(0, change.first).reduce((n, l) => n + l.length + 1, 0);
  const old = lines.slice(change.first, change.last + 1);
  const expected = [...lines.slice(0, change.first), ...change.lines, ...lines.slice(change.last + 1)].join(NL);
  select(root, start, start + old.join(NL).length);
  rebuilding = true;
  // One line among others goes in as a line's content; otherwise as blocks (see rebuild).
  if (change.lines.length === 1 && lines.length > 1) document.execCommand("insertHTML", false, lineMarkup(change.lines[0]));
  else document.execCommand("insertHTML", false, blocksMarkup(change.lines));
  rebuilding = false;
  if (readText(root) !== expected) {
    // Only markers may change: anything else is taken back, and the button says so.
    document.execCommand("undo");
    console.error("Formatting would have changed the text, so it wasn't done.");
    select(root, at.from, at.to);
    return false;
  }
  select(root, change.from, change.to);
  const list = remembered.get(root) || [];
  list.push({
    first: change.first, before: old, after: change.lines,
    selectedBefore: { from: at.from - start, to: at.to - start }, selectedAfter: { from: change.from - start, to: change.to - start },
  });
  if (list.length > REMEMBER) list.shift();
  remembered.set(root, list);
  return readText(root) === expected;
}

/** The selection when it's inside one line: { text, from, to } in that line, cheap on long chapters. */
export function selectionInLine(root) {
  const selection = getSelection();
  if (!selection?.rangeCount) return null;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return null;
  const line = lineOf(root, range.startContainer);
  if (!line || line !== lineOf(root, range.endContainer) || line.nodeType !== Node.ELEMENT_NODE) return null;
  const offset = (node, at) => {
    const measure = document.createRange();
    measure.selectNodeContents(line);
    measure.setEnd(node, at);
    return measure.toString().length;
  };
  return { text: line.textContent, from: offset(range.startContainer, range.startOffset), to: offset(range.endContainer, range.endOffset) };
}

/** A DOM position for a character offset in readText(root)'s text. */
export function positionAt(root, offset) {
  const list = blocks(root);
  let start = 0;
  for (let i = 0; i < list.length; i += 1) {
    const length = list[i].textContent.length;
    if (offset <= start + length) return nodeOffset(list[i], offset - start);
    start += length + 1;
  }
  const last = list[list.length - 1];
  return last ? nodeOffset(last, last.textContent.length) : { node: root, offset: 0 };
}

function nodeOffset(element, offset) {
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  let remaining = offset;
  let lastNode = null;
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (remaining <= node.data.length) return { node, offset: remaining };
    remaining -= node.data.length;
    lastNode = node;
  }
  return lastNode ? { node: lastNode, offset: lastNode.data.length } : { node: element, offset: 0 };
}

/** The character offset (in readText's text) of a DOM position inside the root. */
export function offsetOf(root, node, offset) {
  const list = blocks(root);
  let start = 0;
  for (const element of list) {
    if (element === node || element.contains(node)) {
      const range = document.createRange();
      range.selectNodeContents(element);
      range.setEnd(node, offset);
      return start + range.toString().length;
    }
    start += element.textContent.length + 1;
  }
  return start;
}

export function rangeFor(root, from, to) {
  const a = positionAt(root, from);
  const b = positionAt(root, to);
  const range = document.createRange();
  range.setStart(a.node, a.offset);
  range.setEnd(b.node, b.offset);
  return range;
}

/** The selection as character offsets, or null when it isn't in the root. */
export function selectionOffsets(root) {
  const selection = getSelection();
  if (!selection?.rangeCount) return null;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return null;
  return { from: offsetOf(root, range.startContainer, range.startOffset), to: offsetOf(root, range.endContainer, range.endOffset) };
}

export function select(root, from, to = from) {
  const range = rangeFor(root, from, to);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
  return range;
}

/**
 * Turn the editor's text into `text` with one undoable edit of only the lines
 * that differ (a save from another window, a version restored, "use theirs"):
 * the browser's undo stack is kept, and so is the caret, mapped past the change.
 */
export function applyText(root, text) {
  const before = readText(root);
  if (before === text) return false;
  const oldLines = before.split(NL);
  const newLines = text.split(NL);
  let head = 0;
  while (head < oldLines.length && head < newLines.length && oldLines[head] === newLines[head]) head += 1;
  let tail = 0;
  while (tail < oldLines.length - head && tail < newLines.length - head
         && oldLines[oldLines.length - 1 - tail] === newLines[newLines.length - 1 - tail]) tail += 1;
  const from = oldLines.slice(0, head).reduce((n, l) => n + l.length + 1, 0);
  const to = before.length - oldLines.slice(oldLines.length - tail).reduce((n, l) => n + l.length + 1, 0);
  const middle = newLines.slice(head, newLines.length - tail).join(NL);
  // Where the caret was, to put it back after the change.
  const had = document.activeElement;
  const caret = root.contains(document.activeElement) || root === document.activeElement ? selectionOffsets(root) : null;
  const delta = text.length - before.length;
  root.focus({ preventScroll: true });
  select(root, Math.max(0, from), Math.max(from, Math.min(before.length, to)));
  if (middle || to > from) {
    if (!middle) document.execCommand("delete");
    else insertText(middle);
  }
  if (readText(root) !== text) {
    // The browser merged blocks differently than expected (rare): still undoable,
    // the whole text in one edit.
    select(root, 0, readText(root).length);
    insertText(text);
  }
  if (caret) {
    const map = (offset) => (offset <= from ? offset : offset >= to ? offset + delta : Math.min(offset, from + middle.length));
    select(root, map(caret.from), map(caret.to));
  } else if (had && had !== root && had.isConnected) {
    had.focus({ preventScroll: true });
  } else {
    root.blur();
  }
  return true;
}

export const countWords = count;
