// A menu in a popover, with ▸ submenus (the block menu and "Add block", spec 8
// and 9). menu.js menus can't nest, so this builds on popover.js's stack: a ▸ row
// opens a child menu beside it, and closing a menu closes what it opened.
//   ↑ ↓ Home End move; → or Enter on a ▸ row opens it; ← closes a submenu and
//   goes back to its row; Escape closes the top menu (popover.js); choosing an
//   item closes them all, then runs it.
// items: [{ label, icon (name or node), onSelect, disabled, hint, checked, danger,
//           submenu: () => items, label for the submenu: submenuLabel }
//         | { separator: true } | { heading }]
import { h, icon } from "../dom.js";
import { openPopover } from "../popover.js";

const HOVER_MS = 160;

export function openPopMenu(anchor, items, { label = "", parent = null, side = "below", returnFocus = null, root = null, onClose = null } = {}) {
  const list = h("div", { class: "pmenu", role: "menu", "aria-label": label || null });
  let popover = null;
  let child = null;
  let hoverTimer = null;
  const top = root || null;  // the menu all of these belong to

  const closeTree = () => (top || popover).close();
  const openChild = (button, item, { focus = true } = {}) => {
    if (child && child.anchor === button) { if (focus) child.focusFirst(); return; }
    child?.close();
    child = openPopMenu(button, item.submenu(), { label: item.submenuLabel || item.label, parent: popover, side: "right", root: top || popover,
      onClose: () => { button.setAttribute("aria-expanded", "false"); child = null; } });
    if (focus) child.focusFirst();
  };

  for (const item of items) {
    if (item.separator) { list.append(h("div", { class: "pmenu-sep", role: "separator" })); continue; }
    if (item.heading) { list.append(h("div", { class: "pmenu-heading", role: "presentation" }, item.heading)); continue; }
    const checkable = item.checked !== undefined;
    const button = h("button", {
      type: "button", tabindex: "-1",
      class: `pmenu-item${item.danger ? " is-danger" : ""}`,
      role: checkable ? "menuitemradio" : "menuitem",
      "aria-checked": checkable ? String(Boolean(item.checked)) : null,
      "aria-disabled": item.disabled ? "true" : null,
      "aria-haspopup": item.submenu ? "menu" : null,
      "aria-expanded": item.submenu ? "false" : null,
      title: item.disabled && item.hint ? item.hint : null,
    },
    item.icon ? (item.icon instanceof Node ? item.icon : icon(item.icon, "icon small")) : h("span", { class: "icon small" }),
    h("span", { class: "pmenu-label" }, item.label),
    checkable && item.checked ? icon("check", "icon small pmenu-check") : null,
    item.hint ? h("span", { class: "pmenu-hint" }, item.hint) : null,
    item.submenu ? icon("chevron-right", "icon small pmenu-more") : null);
    button.addEventListener("click", () => {
      if (item.disabled) return;
      if (item.submenu) { openChild(button, item); return; }
      const back = returnFocus || anchor;
      closeTree();
      item.onSelect?.();
      // Nothing took focus (the action stayed put): back to where the menu opened.
      if (!document.activeElement || document.activeElement === document.body) {
        if (typeof back === "function") back(); else back?.focus?.();
      }
    });
    button.addEventListener("mouseenter", () => {
      clearTimeout(hoverTimer);
      button.focus({ preventScroll: true });
      hoverTimer = setTimeout(() => {
        if (item.submenu && !item.disabled) openChild(button, item, { focus: false });
        else child?.close();
      }, HOVER_MS);
    });
    list.append(button);
  }

  const rows = () => [...list.querySelectorAll(".pmenu-item")];
  list.addEventListener("keydown", (event) => {
    const all = rows();
    const at = all.indexOf(document.activeElement);
    const go = (i) => { event.preventDefault(); all[(i + all.length) % all.length]?.focus(); };
    if (event.key === "ArrowDown") go(at + 1);
    else if (event.key === "ArrowUp") go(at - 1);
    else if (event.key === "Home") go(0);
    else if (event.key === "End") go(all.length - 1);
    else if (event.key === "ArrowRight" && all[at]?.getAttribute("aria-haspopup")) { event.preventDefault(); all[at].click(); }
    else if (event.key === "ArrowLeft" && parent) { event.preventDefault(); popover.close({ restoreFocus: true }); }
    else if (event.key === "Tab") { event.preventDefault(); closeTree(); (typeof returnFocus === "function" ? null : (returnFocus || anchor))?.focus?.(); }
  });

  popover = openPopover(anchor, list, { label, className: "pmenu-popover", side, parent, returnFocus,
    onClose: () => { clearTimeout(hoverTimer); onClose?.(); } });
  popover.focusFirst = () => (rows().find((r) => !r.getAttribute("aria-disabled")) || rows()[0])?.focus();
  if (!parent) popover.focusFirst();
  return popover;
}
