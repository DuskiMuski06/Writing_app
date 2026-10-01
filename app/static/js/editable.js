// In-place plain-text editing on contenteditable elements.
//
// Only text ever goes in or out: pastes and drops are reduced to text/plain,
// formatting shortcuts are blocked, and content is read back by walking text
// nodes and line breaks. Nothing typed or pasted can become markup.

const PLAINTEXT_ONLY = (() => {
  const probe = document.createElement("div");
  try {
    probe.contentEditable = "plaintext-only";
  } catch {
    return false;
  }
  return probe.contentEditable === "plaintext-only";
})();

const FORMAT_INPUTS = /^format/;  // formatBold, formatItalic, …

export function normalizeText(text) {
  return String(text ?? "").replace(/\r\n?/g, "\n");
}

/** The element's text, with line breaks as "\n". */
export function readText(el) {
  let out = "";
  const walk = (node) => {
    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) {
        out += child.data;
      } else if (child.nodeName === "BR") {
        // Every <br> is a line break, except a trailing one: browsers (and setText)
        // add that only so an empty last line has height.
        if (child !== el.lastChild) out += "\n";
      } else if (child.nodeType === Node.ELEMENT_NODE) {
        // Browsers without plaintext-only wrap new lines in <div>s.
        if (/^(DIV|P)$/.test(child.nodeName) && out && !out.endsWith("\n")) out += "\n";
        walk(child);
      }
    }
  };
  walk(el);
  return out;
}

function caretOffset(el) {
  const selection = window.getSelection();
  if (!selection?.rangeCount || !el.contains(selection.focusNode)) return null;
  const range = document.createRange();
  range.selectNodeContents(el);
  range.setEnd(selection.focusNode, selection.focusOffset);
  return range.toString().length;
}

function placeCaret(el, offset) {
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let remaining = offset;
  let node = walker.nextNode();
  let last = null;
  while (node) {
    if (remaining <= node.data.length) break;
    remaining -= node.data.length;
    last = node;
    node = walker.nextNode();
  }
  const range = document.createRange();
  if (node) range.setStart(node, remaining);
  else if (last) range.setStart(last, last.data.length);
  else range.setStart(el, 0);
  range.collapse(true);
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}

/**
 * Replace the element's text. If it has focus, the caret keeps its character
 * offset (clamped to the new length) instead of jumping to the start.
 */
export function setText(el, text) {
  text = normalizeText(text);
  if (readText(el) === text) return;
  const offset = el.contains(document.activeElement) || document.activeElement === el ? caretOffset(el) : null;
  el.textContent = text;
  // An empty last line only shows (and takes the caret) if something follows it.
  if (text.endsWith("\n")) el.append(document.createElement("br"));
  el.classList.toggle("is-empty", text === "");
  if (offset !== null) placeCaret(el, Math.min(offset, text.length));
}

function insertPlainText(text) {
  // execCommand keeps the browser's undo stack intact; fall back to a range insert.
  if (document.execCommand?.("insertText", false, text)) return;
  const selection = window.getSelection();
  if (!selection?.rangeCount) return;
  const range = selection.getRangeAt(0);
  range.deleteContents();
  const node = document.createTextNode(text);
  range.insertNode(node);
  range.setStartAfter(node);
  range.collapse(true);
  selection.removeAllRanges();
  selection.addRange(range);
  node.parentElement?.closest("[contenteditable]")?.dispatchEvent(new Event("input", { bubbles: true }));
}

/**
 * Make `el` an in-place plain-text editor.
 *   multiline   allow line breaks (otherwise Enter calls onEnter and pastes are joined)
 *   label       accessible name
 *   placeholder shown while empty
 *   onChange    called with the new text after each edit
 *   onEnter     single-line only: called when Enter is pressed
 */
export function makeEditable(el, { multiline = false, label, placeholder = "", onChange, onEnter, onKeyDown } = {}) {
  el.contentEditable = PLAINTEXT_ONLY ? "plaintext-only" : "true";
  el.classList.add("editable");
  el.setAttribute("role", "textbox");
  el.setAttribute("aria-multiline", String(multiline));
  if (label) el.setAttribute("aria-label", label);
  el.dataset.placeholder = placeholder;
  el.spellcheck = true;

  const clean = (text) => {
    text = normalizeText(text);
    return multiline ? text : text.replace(/\s*\n\s*/g, " ");
  };

  let composing = false;
  const changed = () => {
    if (composing) return;
    const text = readText(el);
    if (text === "") el.replaceChildren();  // drop the browser's stray <br> so the placeholder shows
    el.classList.toggle("is-empty", text === "");
    onChange?.(text);
  };

  el.addEventListener("compositionstart", () => { composing = true; });
  el.addEventListener("compositionend", () => { composing = false; changed(); });
  el.addEventListener("input", changed);

  el.addEventListener("beforeinput", (event) => {
    if (FORMAT_INPUTS.test(event.inputType)) event.preventDefault();
    if (!multiline && (event.inputType === "insertParagraph" || event.inputType === "insertLineBreak")) {
      event.preventDefault();
    }
  });

  el.addEventListener("paste", (event) => {
    event.preventDefault();
    insertPlainText(clean(event.clipboardData?.getData("text/plain") || ""));
  });

  el.addEventListener("drop", (event) => {
    const text = event.dataTransfer?.getData("text/plain");
    event.preventDefault();
    if (!text) return;
    const range = document.caretRangeFromPoint?.(event.clientX, event.clientY)
      || (() => {
        const position = document.caretPositionFromPoint?.(event.clientX, event.clientY);
        if (!position) return null;
        const r = document.createRange();
        r.setStart(position.offsetNode, position.offset);
        return r;
      })();
    el.focus();
    if (range) {
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
    insertPlainText(clean(text));
  });

  el.addEventListener("keydown", (event) => {
    onKeyDown?.(event);
    if (event.defaultPrevented) return;
    if (event.key === "Enter" && !multiline) {
      event.preventDefault();
      onEnter?.(event);
    }
    // No rich formatting, even where plaintext-only isn't supported.
    if ((event.ctrlKey || event.metaKey) && ["b", "i", "u"].includes(event.key.toLowerCase())) {
      event.preventDefault();
    }
  });

  return el;
}

export function focusEnd(el) {
  el.focus();
  placeCaret(el, readText(el).length);
}

export function focusStart(el) {
  el.focus();
  placeCaret(el, 0);
}

export function selectAll(el) {
  el.focus();
  const range = document.createRange();
  range.selectNodeContents(el);
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}
