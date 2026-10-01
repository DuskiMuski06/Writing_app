// Popover menus anchored to a button, following the WAI-ARIA menu pattern:
// arrow keys / Home / End move, Enter or Space picks, Escape closes and returns
// focus to the button that opened it.
import { h, icon } from "./dom.js";

let current = null;

export function closeMenu({ restoreFocus = false } = {}) {
  if (!current) return;
  const { menu, anchor, cleanup } = current;
  current = null;
  cleanup();
  menu.remove();
  anchor.setAttribute("aria-expanded", "false");
  if (restoreFocus) anchor.focus();
}

export function isMenuOpenFor(anchor) {
  return current?.anchor === anchor;
}

/**
 * items: [{ label, icon, onSelect, disabled, checked, checkbox, danger, hint } | { separator: true } | { heading }]
 * `checked` makes an item a radio choice; add `checkbox: true` for an on/off toggle.
 */
export function openMenu(anchor, items, { label = "", align = "start" } = {}) {
  closeMenu();
  const menu = h("div", { class: "menu", role: "menu", "aria-label": label || null });

  for (const item of items) {
    if (item.separator) {
      menu.append(h("div", { class: "menu-sep", role: "separator" }));
      continue;
    }
    if (item.heading) {
      menu.append(h("div", { class: "menu-heading", role: "presentation" }, item.heading));
      continue;
    }
    const checkable = item.checked !== undefined;
    const button = h("button", {
      type: "button",
      class: `menu-item${item.danger ? " danger" : ""}`,
      role: item.checkbox ? "menuitemcheckbox" : checkable ? "menuitemradio" : "menuitem",
      "aria-checked": checkable ? String(Boolean(item.checked)) : null,
      disabled: item.disabled,
      tabindex: "-1",
    },
      item.icon ? (item.icon instanceof Node ? item.icon : icon(item.icon)) : h("span", { class: "icon" }),
      h("span", { class: "menu-label" }, item.label),
      checkable && item.checked ? icon("check", "icon small menu-check") : null,
      item.hint ? h("span", { class: "menu-hint" }, item.hint) : null,
    );
    button.addEventListener("click", () => {
      closeMenu({ restoreFocus: true });
      item.onSelect?.();
    });
    menu.append(button);
  }

  document.body.append(menu);
  place(menu, anchor, align);
  anchor.setAttribute("aria-expanded", "true");

  const enabled = () => [...menu.querySelectorAll(".menu-item:not(:disabled)")];
  const move = (delta) => {
    const list = enabled();
    if (!list.length) return;
    const index = list.indexOf(document.activeElement);
    list[(index + delta + list.length) % list.length].focus();
  };
  const onKey = (event) => {
    const list = enabled();
    switch (event.key) {
      case "ArrowDown": event.preventDefault(); move(1); break;
      case "ArrowUp": event.preventDefault(); move(-1); break;
      case "Home": event.preventDefault(); list[0]?.focus(); break;
      case "End": event.preventDefault(); list.at(-1)?.focus(); break;
      case "Escape": event.preventDefault(); event.stopPropagation(); closeMenu({ restoreFocus: true }); break;
      case "Tab": closeMenu(); break;
    }
  };
  const onPointer = (event) => {
    if (!menu.contains(event.target) && !anchor.contains(event.target)) closeMenu();
  };
  const onScroll = (event) => { if (!menu.contains(event.target)) closeMenu(); };
  menu.addEventListener("keydown", onKey);
  document.addEventListener("pointerdown", onPointer, true);
  window.addEventListener("resize", closeMenu);
  document.addEventListener("scroll", onScroll, true);

  current = {
    menu, anchor,
    cleanup() {
      document.removeEventListener("pointerdown", onPointer, true);
      window.removeEventListener("resize", closeMenu);
      document.removeEventListener("scroll", onScroll, true);
    },
  };
  enabled()[0]?.focus();
  return menu;
}

// Toggle helper for buttons that open a menu.
export function menuButton(anchor, buildItems, options) {
  anchor.addEventListener("click", () => {
    if (isMenuOpenFor(anchor)) closeMenu();
    else openMenu(anchor, buildItems(), options);
  });
  anchor.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" && !isMenuOpenFor(anchor)) {
      event.preventDefault();
      openMenu(anchor, buildItems(), options);
    }
  });
}

function place(menu, anchor, align) {
  const rect = anchor.getBoundingClientRect();
  const width = menu.offsetWidth;
  const height = menu.offsetHeight;
  let left = align === "end" ? rect.right - width : rect.left;
  let top = rect.bottom + 4;
  left = Math.max(8, Math.min(left, window.innerWidth - width - 8));
  if (top + height > window.innerHeight - 8) top = Math.max(8, rect.top - height - 4);
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;
}
