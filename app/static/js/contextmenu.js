// Right-click menus. An item's right-click menu is the menu it already has from
// its ⋯ button or the Menu key: one list per item, reached three ways. The Menu
// key and Shift+F10 raise the same "contextmenu" event as the right button, so
// they come through here too, wherever no older key handler has taken them.
//
// The browser keeps its own menu (spelling, "Add to dictionary", copy and paste)
// in anything you can type in, over selected text, on Shift+right-click, and
// anywhere nothing is registered.
//
// A place registers its root with a resolver: resolve(target) returns
//   { target, focus, open(options) } — the item, what to focus if nothing had
//     focus before, and how to open its menu with openMenu's options;
//   null  — not one of mine: the next registered root further out decides;
//   false — leave it to the browser (items whose own menu comes later).
// The innermost registered root decides first.
import { rememberFocus } from "./dom.js";

const places = new WeakMap();
const TYPING = "input, textarea, select, [contenteditable]:not([contenteditable='false']), [role='textbox']";

export function registerContextMenu(root, resolve) {
  places.set(root, resolve);
}

const typing = (el) => Boolean(el.closest(TYPING)) || el.isContentEditable === true;

// Is the pointer over text that's selected?
function overSelection(event) {
  const selection = getSelection();
  if (!selection.rangeCount || selection.isCollapsed) return false;
  const point = document.caretRangeFromPoint?.(event.clientX, event.clientY);
  if (!point) return false;
  try {
    return selection.getRangeAt(0).isPointInRange(point.startContainer, point.startOffset);
  } catch {
    return false;
  }
}

function resolve(target) {
  for (let node = target; node; node = node.parentElement) {
    const find = places.get(node);
    if (!find) continue;
    const hit = find(target);
    if (hit) return hit;
    if (hit === false) return null;
  }
  return null;
}

// The item whose menu this event opens, or null for the browser's own menu.
function itemFor(event) {
  const mouse = event.button === 2;
  const target = event.target instanceof Element ? event.target : event.target?.parentElement;
  if (!target || (mouse && event.shiftKey) || typing(target) || (mouse && overSelection(event))) return null;
  return resolve(target);
}

// A keyboard menu opens just under the focused element (inside it, if it's big).
function under(el) {
  const rect = el.getBoundingClientRect();
  return rect.height > 120 ? { x: rect.left + 16, y: rect.top + 16 } : { x: rect.left, y: rect.bottom + 4 };
}

// The right button's press would move focus, the caret and the selection, make
// a pane active or a row current. When the menu will be ours, it does none of that.
document.addEventListener("mousedown", (event) => {
  if (event.button === 2 && itemFor(event)) event.preventDefault();
}, true);

document.addEventListener("contextmenu", (event) => {
  // The Menu key's own event, arriving after a key handler already opened a
  // menu and moved focus into it: the browser's menu mustn't open on top.
  if (event.target instanceof Element && event.target.closest(".menu")) {
    event.preventDefault();
    return;
  }
  const item = itemFor(event);
  if (!item) return;
  event.preventDefault();
  const before = rememberFocus();
  const at = event.button === 2 ? { x: event.clientX, y: event.clientY } : under(event.target);
  item.open({
    at,
    target: item.target,
    returnFocus: () => before?.restore() || item.focus?.focus({ preventScroll: true }),
  });
});
