// The chapter editor's text (manuscript, M2): one block (<div>) per line inside a
// contenteditable="true" root. Measured in M0: a block per line keeps typing in a
// 30,000-word chapter at 14 ms a key, where one long block costs 30+ ms.
//
// Only text ever goes in: formatting commands are refused, pastes and drops go in
// as escaped blocks through execCommand (so a paste is exact and one Ctrl+Z
// undoes it), and the text is read back by walking blocks. Nothing here changes
// what was typed; nothing outside these helpers touches the blocks while the
// chapter is being edited, so the browser's own undo stack stays whole.

const NL = "\n";

export const escapeHtml = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

function block(line) {
  const div = document.createElement("div");
  if (line) div.textContent = line;
  else div.append(document.createElement("br"));
  return div;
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

/** Lines of the root as blocks, for mapping text offsets to DOM positions. */
export function blocks(root) {
  return [...root.children];
}

/** Insert text at the selection, as the user's own edit (undoable). */
export function insertText(text) {
  const lines = String(text ?? "").replace(/\r\n?/g, NL).split(NL);
  if (lines.length === 1) return document.execCommand("insertText", false, lines[0]);
  return document.execCommand("insertHTML", false, lines.map((l) => `<div>${l ? escapeHtml(l) : "<br>"}</div>`).join(""));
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

/** Words: runs of non-space characters, as the server counts them. */
export function countWords(text) {
  const matches = String(text || "").match(/\S+/g);
  return matches ? matches.length : 0;
}
