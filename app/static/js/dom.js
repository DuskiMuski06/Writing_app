// Small DOM helpers. All user text goes in as text nodes (append/textContent),
// never through innerHTML, so nothing a user types can become markup.

// A card type's colour and its readable variants (see tones.js).
export { setTone, toneStyle } from "./tones.js";

const SVG_NS = "http://www.w3.org/2000/svg";

export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value == null || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key === "style") {
      // setProperty, not assignment: custom properties (--tone) are ignored otherwise.
      for (const [name, styleValue] of Object.entries(value)) {
        if (styleValue !== "" && styleValue != null) el.style.setProperty(name, styleValue);
      }
    }
    else if (key.startsWith("on") && typeof value === "function") {
      el.addEventListener(key.slice(2), value);
    } else if (value === true) el.setAttribute(key, "");
    else el.setAttribute(key, String(value));
  }
  append(el, children);
  return el;
}

export function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false) continue;
    el.append(child instanceof Node ? child : String(child));
  }
  return el;
}

// An SVG element with attributes set one by one (never parsed from a string).
export function svg(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attrs)) el.setAttribute(name, String(value));
  return el;
}

export function icon(name, className = "icon") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", className);
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

export function iconButton(name, label, props = {}) {
  return h("button", { type: "button", class: "icon-button", "aria-label": label, title: label, ...props },
    icon(name));
}

// Card types store either a named icon or (from older data) a short glyph.
const GLYPH_ICONS = { "@": "user", "#": "map-pin", "*": "gem", "&": "shield" };
export const TYPE_ICONS = ["user", "map-pin", "gem", "shield", "flag", "crown", "book", "star", "shapes",
                              "leaf", "paw", "users", "castle", "mountain", "sword", "scroll", "flask", "hourglass", "sun", "ship", "coins"];

export function typeIcon(cardType, className = "icon") {
  const raw = cardType?.icon || "";
  const name = GLYPH_ICONS[raw] || (TYPE_ICONS.includes(raw) ? raw : "");
  if (name) return icon(name, className);
  if (raw) return h("span", { class: `${className} glyph`, "aria-hidden": "true" }, raw);
  return icon("shapes", className);
}


// Text with highlight ranges (UTF-16 offsets, as the server sends them for
// search and filter snippets) wrapped in <mark>, built as nodes: the text itself
// is never parsed.
export function emphasised(text, ranges = [], className = "fl-hit") {
  const out = [];
  let at = 0;
  for (const [start, end] of [...ranges].sort((a, b) => a[0] - b[0])) {
    if (start < at || end <= start) continue;
    if (start > at) out.push(text.slice(at, start));
    out.push(h("mark", { class: className }, text.slice(start, end)));
    at = end;
  }
  if (at < text.length) out.push(text.slice(at));
  return out;
}

export function clear(el) {
  el.replaceChildren();
  return el;
}

// Accent- and case-insensitive text for search matching.
export function fold(text) {
  return String(text || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

let announcer;
export function announce(message) {
  announcer ??= document.getElementById("announcer");
  if (!announcer) return;
  announcer.textContent = "";
  // A fresh text node after a tick so screen readers repeat identical messages.
  setTimeout(() => { announcer.textContent = message; }, 30);
}

// Where focus is now, with its caret or selection, to put back later (after a
// right-click menu, or a pane drag that took it away). null when nothing has it.
export function rememberFocus() {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  const selection = getSelection();
  const range = selection.rangeCount && el.contains(selection.anchorNode) ? selection.getRangeAt(0).cloneRange() : null;
  const field = typeof el.selectionStart === "number" ? [el.selectionStart, el.selectionEnd, el.selectionDirection] : null;
  return {
    el,
    restore() {
      if (!el.isConnected) return false;
      el.focus({ preventScroll: true });
      if (field) {
        try { el.setSelectionRange(...field); } catch { /* not a text field after all */ }
      } else if (range) {
        selection.removeAllRanges();
        selection.addRange(range);
      }
      return document.activeElement === el;
    },
  };
}

export function uid(prefix = "") {
  return prefix + Math.random().toString(36).slice(2, 10);
}
