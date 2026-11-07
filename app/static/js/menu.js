// Popover menus anchored to a button, following the WAI-ARIA menu pattern:
// arrow keys / Home / End move, Enter or Space picks, Escape closes and returns
// focus to the button that opened it. A right-click menu (contextmenu.js) opens
// at a point instead, returns focus to where it was, and marks its target.
import { h, icon } from "./dom.js";

let current = null;

export function closeMenu({ restoreFocus = false } = {}) {
  if (!current) return;
  const { menu, anchor, cleanup, returnFocus } = current;
  current = null;
  cleanup();
  menu.remove();
  anchor.setAttribute("aria-expanded", "false");
  if (!restoreFocus) return;
  if (typeof returnFocus === "function") returnFocus();
  else (returnFocus || anchor).focus();
}

export function isMenuOpenFor(anchor) {
  return current?.anchor === anchor;
}

/**
 * items: [{ label, icon, onSelect, disabled, checked, checkbox, danger, hint, keepOpen } | { separator: true } | { heading }]
 * `checked` makes an item a radio choice; add `checkbox: true` for an on/off toggle.
 * With `rebuild` (a function returning fresh items), `keepOpen` items leave the
 * menu open after they act: it's rebuilt in place, scrolled and focused as it was,
 * so several choices can be made in a row.
 * `at` ({x, y}) opens it there, kept on screen, instead of under the anchor;
 * `returnFocus` (an element, or a function that puts focus back) replaces the
 * anchor as where focus goes on close; `target` is marked as what the menu is
 * about while it's open.
 */
export function openMenu(anchor, items, options = {}) {
  const { label = "", align = "start", rebuild = null, at = null, returnFocus = null, target = null } = options;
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
      item.hint ? h("span", { class: "menu-hint", "aria-hidden": item.hintLabel ? "true" : null }, item.hint) : null,
      item.hintLabel ? h("span", { class: "visually-hidden" }, `, ${item.hintLabel}`) : null,
    );
    button.addEventListener("click", () => {
      if (item.keepOpen && rebuild) {
        const index = enabled().indexOf(button);
        const scroll = menu.scrollTop;
        item.onSelect?.();
        const next = openMenu(anchor, rebuild(), options);
        next.scrollTop = scroll;
        const again = [...next.querySelectorAll(".menu-item:not(:disabled)")];
        again[Math.min(index, again.length - 1)]?.focus({ preventScroll: true });
        return;
      }
      closeMenu({ restoreFocus: true });
      item.onSelect?.();
    });
    menu.append(button);
  }

  document.body.append(menu);
  place(menu, anchor, align, at);
  anchor.setAttribute("aria-expanded", "true");
  target?.classList.add("is-menu-target");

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
    menu, anchor, returnFocus,
    cleanup() {
      target?.classList.remove("is-menu-target");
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

function place(menu, anchor, align, at) {
  const width = menu.offsetWidth;
  const height = menu.offsetHeight;
  let left;
  let top;
  if (at) {
    // At the pointer, opening away from an edge it would cross.
    left = at.x + width > window.innerWidth - 8 ? at.x - width : at.x;
    top = at.y + height > window.innerHeight - 8 ? at.y - height : at.y;
    top = Math.max(8, Math.min(top, window.innerHeight - height - 8));
  } else {
    const rect = anchor.getBoundingClientRect();
    left = align === "end" ? rect.right - width : rect.left;
    top = rect.bottom + 4;
    if (top + height > window.innerHeight - 8) top = Math.max(8, rect.top - height - 4);
  }
  left = Math.max(8, Math.min(left, window.innerWidth - width - 8));
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;
}
