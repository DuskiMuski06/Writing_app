// Anchored popovers that stay open while someone works in them (the property
// popover, the card and option pickers), unlike menu.js's menus, which close on
// the first choice. They stack: a ▸ row opens a child beside its parent, and
// closing a popover closes everything opened from it.
//   Escape closes the top one and puts focus back where it came from;
//   a pointer press outside every open popover closes them all;
//   each is a non-modal dialog with an accessible name, kept on screen.
import { h } from "./dom.js";

const stack = [];  // open popovers, bottom first

function onKey(event) {
  if (event.key !== "Escape" || !stack.length) return;
  // A menu.js menu or a native dialog opened from here handles its own Escape.
  if (document.activeElement?.closest?.(".menu, dialog")) return;
  event.preventDefault();
  event.stopPropagation();
  stack.at(-1).close({ restoreFocus: true });
}

function onPointer(event) {
  if (!stack.length) return;
  if (stack.some((p) => p.el.contains(event.target) || p.anchor.contains?.(event.target))) return;
  if (event.target.closest?.(".menu, dialog")) return;  // a context menu or a confirm opened from one
  stack[0].close();
}

function listen(on) {
  const method = on ? "addEventListener" : "removeEventListener";
  document[method]("keydown", onKey, true);
  document[method]("pointerdown", onPointer, true);
  window[method]("resize", reposition);
}

function reposition() {
  for (const p of stack) p.reposition();
}

/**
 * Open `content` (a node) in a popover by `anchor`.
 * options: label (accessible name), className, side ("below" | "right"),
 * parent (a popover this one belongs to: it stays open), onClose(), returnFocus.
 * Returns { el, close({ restoreFocus }), reposition() }.
 */
export function openPopover(anchor, content, options = {}) {
  const { label = "", className = "", side = "below", parent = null, onClose = null, returnFocus = null } = options;
  // A popover opened without a parent replaces whatever was open.
  if (!parent) closeAll();
  else while (stack.length && stack.at(-1) !== parent) stack.at(-1).close();
  const el = h("div", { class: `popover ${className}`.trim(), role: "dialog", "aria-label": label || null });
  el.append(content);
  document.body.append(el);
  const popover = {
    el, anchor, parent,
    reposition() {
      const rect = anchor.getBoundingClientRect();
      const width = el.offsetWidth;
      const height = el.offsetHeight;
      const vw = document.documentElement.clientWidth;
      const vh = document.documentElement.clientHeight;
      let left;
      let top;
      if (side === "right") {
        left = rect.right + 4;
        if (left + width > vw - 8) left = Math.max(8, rect.left - width - 4);
        top = Math.min(rect.top - 6, vh - height - 8);
      } else {
        left = Math.min(rect.left, vw - width - 8);
        top = rect.bottom + 4;
        if (top + height > vh - 8 && rect.top - height - 4 > 8) top = rect.top - height - 4;
      }
      el.style.left = `${Math.max(8, left)}px`;
      el.style.top = `${Math.max(8, top)}px`;
    },
    close({ restoreFocus = false } = {}) {
      const at = stack.indexOf(popover);
      if (at < 0) return;
      while (stack.length > at + 1) stack.at(-1).close();
      stack.splice(at, 1);
      el.remove();
      anchor.setAttribute?.("aria-expanded", "false");
      if (!stack.length) listen(false);
      onClose?.();
      if (restoreFocus) {
        if (typeof returnFocus === "function") returnFocus();
        else (returnFocus || anchor).focus?.();
      }
    },
  };
  if (!stack.length) listen(true);
  stack.push(popover);
  anchor.setAttribute?.("aria-expanded", "true");
  popover.reposition();
  return popover;
}

export function closeAll() {
  while (stack.length) stack.at(-1).close();
}

export function isOpen(popover) {
  return stack.includes(popover);
}
