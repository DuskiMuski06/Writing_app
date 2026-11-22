// Tabs and panes.
//
// A tab is an open document. A pane shows one tab, side by side with the other
// panes. The active pane's tab is the selected tab; other tabs are either shown
// in another pane or waiting in the tab bar. Opening a document that is already
// shown focuses its pane instead of opening it twice; "Open in split" is the one
// deliberate way to show the same document in two panes.
//
// Events: "change" when the open/shown/active set changes, "layout" when pane
// sizes change.
import { h, icon, iconButton, uid, announce, rememberFocus } from "./dom.js";
import { registerContextMenu } from "./contextmenu.js";
import { itemMenuFor } from "./itemmenus.js";
import { getKind } from "./kinds/index.js";
import { closeMenu, isMenuOpenFor, openMenu } from "./menu.js";
import { docKey } from "./store.js";

const tabDomId = (key) => `tab-${key.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
const KEY_STEP = 32;  // px a focused gutter moves per arrow press
const RECENT = 12;    // documents remembered for search's empty state (it shows 8)
const EDGE = 48;      // px from either end of the pane row where a pane drag scrolls it
const BAND = 0.25;    // a pane's left and right drop zones: this share of its width…
const BAND_MAX = 160; // …at most this many px; the rest is its centre
// A pane being dragged by its title, or a tab from the tab bar. Their own types,
// never text/plain, so nothing that takes text (or the sidebar's DRAG_TYPE, as the
// canvas does) can take them.
export const PANE_DRAG_TYPE = "application/x-worldbuilder-pane";
export const TAB_DRAG_TYPE = "application/x-worldbuilder-tab";

// The left or right half of a pane's rectangle (where a pane dropped on that edge lands).
const half = (rect, zone) => ({
  left: zone === "right" ? rect.left + rect.width / 2 : rect.left,
  top: rect.top, width: rect.width / 2, height: rect.height,
});

export class Workspace extends EventTarget {
  constructor({ store, tabsEl, panesEl, newTabButton, notify }) {
    super();
    this.store = store;
    this.tabsEl = tabsEl;
    this.panesEl = panesEl;
    this.tabs = [];      // [{ key, kind, id }]
    this.panes = [];     // see addPane()
    this.activePane = null;
    this.maximized = null;
    this.recent = [];    // keys of documents most recently shown, newest first (search's empty state)
    this.ctx = {
      store,
      workspace: this,
      notify,
      open: (kind, id, options) => this.open(kind, id, options),
    };

    newTabButton.addEventListener("click", () => this.newTab());
    tabsEl.addEventListener("keydown", (event) => this.onTabKey(event));
    tabsEl.addEventListener("mousedown", (event) => {
      if (event.button === 1 && event.target.closest(".tab")) event.preventDefault();
    });
    tabsEl.addEventListener("auxclick", (event) => {
      const tab = event.target.closest(".tab");
      if (tab && event.button === 1) this.closeTab(tab.dataset.key);
    });
    this.enableTabDragging();
    this.enablePaneDragging();
    // Right-click (or the Menu key) on a pane bar or a pane's background: the pane's ⋯ menu.
    registerContextMenu(panesEl, (target) => this.paneContextItem(target));
    // A tab: Close tab, then its document's own menu.
    registerContextMenu(tabsEl, (target) => this.tabContextItem(target));
    // Alt+Shift+Page Up / Page Down move the active pane, from anywhere. Caught
    // before the views (a grid or a timeline cursor reads Page Up whatever is held).
    document.addEventListener("keydown", (event) => this.onMoveKey(event), true);

    store.addEventListener("documents", () => {
      this.renderTabs();
      for (const pane of this.panes) this.renderPaneBar(pane);
    });
    store.addEventListener("card-removed", (event) => this.closeTab(docKey("card", event.detail.id)));
    store.addEventListener("doc-removed", (event) => this.closeTab(docKey(event.detail.kind, event.detail.id)));
  }

  // --- queries ---

  tab(key) {
    return this.tabs.find((tab) => tab.key === key) || null;
  }

  paneShowing(key) {
    return this.panes.find((pane) => pane.tabKey === key) || null;
  }

  activeKey() {
    return this.activePane?.tabKey || null;
  }

  shownKeys() {
    return new Set(this.panes.map((pane) => pane.tabKey).filter(Boolean));
  }

  tabTitle(tab) {
    const doc = this.store.getDoc(tab.kind, tab.id);
    if (doc) return doc.title;
    return getKind(tab.kind)?.title?.(tab.id, this.store, tab.state) || "Untitled";
  }

  tabIcon(tab) {
    const kind = getKind(tab.kind);
    const doc = this.store.getDoc(tab.kind, tab.id);
    return h("span", { class: "tab-icon", style: (doc && kind?.docTone?.(doc, this.store)) || {} },
      doc && kind?.docIcon ? kind.docIcon(doc, this.store) : icon(kind?.icon || "file", "icon small"));
  }

  changed() {
    this.dispatchEvent(new CustomEvent("change"));
  }

  // Tabs that stand in for something not yet made: never saved with the layout.
  isTransient(tab) {
    return tab.kind === "newtab" || Boolean(getKind(tab.kind)?.transient);
  }

  emitLayout() {
    this.dispatchEvent(new CustomEvent("layout"));
  }

  // --- opening and closing ---

  // `state` seeds a new tab's own settings (e.g. which word a language opens on).
  open(kind, id, { beside = false, focus = false, state = null } = {}) {
    const key = docKey(kind, id);
    const existing = this.paneShowing(key);
    if (existing) {
      if (this.maximized && this.maximized !== existing) this.setMaximized(null);
      this.setActive(existing);
      if (focus) existing.view?.focus?.(focus === true ? undefined : focus);
      announce(`${this.tabTitle(this.tab(key))} is already open.`);
      return existing;
    }

    const from = this.activePane || this.panes[0] || null;
    const current = from?.tabKey ? this.tab(from.tabKey) : null;
    if (!this.tab(key)) {
      const at = current ? this.tabs.indexOf(current) + 1 : this.tabs.length;
      this.tabs.splice(at, 0, { key, kind, id, ...(state ? { state } : {}) });
    }

    let pane;
    if (beside && from) {
      pane = this.addPane(this.panes.indexOf(from) + 1);
    } else {
      pane = from || this.addPane();
      // A blank "new tab" (or another transient tab, such as the new-language
      // form) is used up by whatever it opens in its place.
      if (current && this.isTransient(current) && current.key !== key) this.tabs.splice(this.tabs.indexOf(current), 1);
    }
    this.show(pane, key, { focus });
    if (beside && from) this.focusFollows(pane);
    return pane;
  }

  // Show the pane's document again in a new pane beside it.
  split(pane) {
    if (!pane?.tabKey) return;
    const copy = this.addPane(this.panes.indexOf(pane) + 1);
    this.show(copy, pane.tabKey);
    this.focusFollows(copy);
  }

  // A pane opened beside becomes the active one, so the keyboard comes with it
  // when it was in another pane (to the new pane's panel, unless its view took
  // focus itself). Left behind, focus would make the old pane active again as
  // soon as anything handed focus back to it (a dialog or a menu closing), and
  // the next document opened would replace the pane being worked in. The old
  // pane keeps its scroll and its undo history; focus outside the panes (the
  // sidebar, a dialog) stays where it is.
  focusFollows(pane) {
    const held = this.panes.some((other) => other !== pane && other.el.contains(document.activeElement));
    if (held) pane.scroll.focus({ preventScroll: true });
  }

  newTab() {
    const key = docKey("newtab", uid());
    const pane = this.activePane || this.panes[0] || this.addPane();
    const current = pane.tabKey ? this.tab(pane.tabKey) : null;
    const at = current ? this.tabs.indexOf(current) + 1 : this.tabs.length;
    this.tabs.splice(at, 0, { key, kind: "newtab", id: key.split(":")[1] });
    this.show(pane, key, { focus: true });
  }

  show(pane, key, { focus = false } = {}) {
    const tab = this.tab(key);
    pane.view?.destroy();
    pane.view = null;
    pane.body.replaceChildren();
    pane.tabKey = key;
    pane.scroll.setAttribute("aria-labelledby", tabDomId(key));
    pane.scroll.scrollTop = 0;

    const kind = getKind(tab.kind);
    // Views that draw their own surface (relations) fill the pane edge to edge.
    pane.el.classList.toggle("is-full-bleed", Boolean(kind?.fullBleed));
    // Such a view scrolls itself, so its panel isn't a scroller worth a Tab stop.
    pane.scroll.tabIndex = kind?.fullBleed ? -1 : 0;
    try {
      pane.view = kind?.mount
        ? kind.mount(pane.body, tab.id, { ...this.ctx, pane, tab })
        : { destroy() {} };
    } catch (error) {
      // A view that fails to open says so (and offers a reload) rather than
      // leaving the pane half-built, e.g. stuck on "Loading…".
      console.error(error);
      const reload = h("button", { type: "button", class: "button ghost small" }, icon("retry", "icon small"), "Reload the page");
      reload.addEventListener("click", () => window.location.reload());
      pane.body.replaceChildren(h("div", { class: "pane-message" },
        h("p", {}, `Couldn't open “${this.tabTitle(tab)}”. ${error.message}`), reload));
      pane.view = { destroy() {} };
    }
    this.renderPaneBar(pane);

    this.setActive(pane, { force: true });
    if (focus) pane.view.focus?.(focus === true ? undefined : focus);
  }

  // A pane whose tab is closed shows the nearest tab nobody is looking at, or goes
  // away if there's nothing left to show and other panes remain.
  closeTab(key, { restoreFocus = false } = {}) {
    const index = this.tabs.findIndex((tab) => tab.key === key);
    if (index < 0) return;
    if (this.tabDrag?.key === key) {   // closed while dragged (a deletion in another window)
      this.tabDrag = null;
      this.endPaneDrag();
    }
    this.tabs.splice(index, 1);

    for (const pane of this.panes.filter((p) => p.tabKey === key)) {
      const shown = this.shownKeys();
      const next = [...this.tabs.slice(index), ...this.tabs.slice(0, index).reverse()]
        .find((tab) => !shown.has(tab.key));
      if (next) this.show(pane, next.key);
      else if (this.panes.length > 1) this.removePane(pane);
      else {
        pane.tabKey = null;
        this.newTab();
      }
    }
    this.renderTabs();
    this.changed();
    if (restoreFocus) this.tabsEl.querySelector('[role="tab"][aria-selected="true"]')?.focus();
  }

  // The pane's close button: the pane goes, and so does its tab unless another
  // pane is still showing that document.
  closePane(pane) {
    const key = pane.tabKey;
    const elsewhere = this.panes.some((p) => p !== pane && p.tabKey === key);
    if (this.panes.length > 1) {
      this.removePane(pane);
      if (!elsewhere && key) this.tabs = this.tabs.filter((tab) => tab.key !== key);
      this.renderTabs();
      this.changed();
      this.activePane?.scroll.focus({ preventScroll: true });
    } else if (key) {
      this.closeTab(key);
    }
  }

  // A view changed its tab's own settings (`tab.state`) or what its title shows.
  // A tab's own state changed (a chapter's title or mode): its label and pane bar
  // follow and the layout is saved, without the full "change", which redraws the
  // sidebar (about half a second with 2,000 cards).
  tabStateChanged(key) {
    this.renderTabs();
    for (const pane of this.panes.filter((p) => p.tabKey === key)) this.renderPaneBar(pane);
    this.dispatchEvent(new CustomEvent("tab-state"));
  }

  tabChanged(key) {
    this.renderTabs();
    for (const pane of this.panes.filter((p) => p.tabKey === key)) this.renderPaneBar(pane);
    this.changed();
  }

  // Documents (not views or temporary tabs) most recently shown, newest first.
  noteRecent(tab) {
    const kind = getKind(tab.kind);
    if (!kind || this.isTransient(tab) || kind.documents === false || tab.kind === "newtab") return;
    this.recent = [tab.key, ...this.recent.filter((key) => key !== tab.key)].slice(0, RECENT);
  }

  activateTab(key) {
    const pane = this.paneShowing(key);
    if (pane) {
      if (this.maximized && this.maximized !== pane) this.setMaximized(pane);
      this.setActive(pane);
      return;
    }
    if (this.tab(key)) this.show(this.activePane || this.panes[0] || this.addPane(), key);
  }

  // --- panes ---

  // `share`: a pane whose width the new one splits in half (a drop beside it);
  // otherwise every pane gets an equal share. `keep`: see layout().
  addPane(index = this.panes.length, { share = null, keep = null } = {}) {
    if (this.maximized) this.setMaximized(null);
    const id = uid("pane-");
    const pane = { id, tabKey: null, view: null, weight: 1 };

    pane.title = h("span", { class: "pane-title" });
    pane.status = h("span", { class: "pane-status", role: "status" });
    const more = iconButton("more", "More actions", { "aria-haspopup": "menu", "aria-expanded": "false" });
    pane.moreButton = more;  // menus opened from a pane action (e.g. "Move to folder…") anchor here
    more.addEventListener("click", () => {
      if (isMenuOpenFor(more)) closeMenu();
      else openMenu(more, this.paneMenu(pane), { label: "Pane actions", align: "end" });
    });
    pane.maximizeButton = iconButton("maximize", "Maximize pane", { "aria-pressed": "false" });
    pane.maximizeButton.addEventListener("click", () => this.setMaximized(this.maximized === pane ? null : pane));
    const close = iconButton("x", "Close pane");
    close.addEventListener("click", () => this.closePane(pane));

    pane.bar = h("div", { class: "pane-bar" },
      pane.title, pane.status,
      h("div", { class: "pane-controls" }, more, pane.maximizeButton, close));
    // The scroller is the tab panel: focusable, so arrow keys and Page Up/Down scroll it.
    pane.scroll = h("div", { class: "pane-scroll", id: `${id}-panel`, role: "tabpanel", tabindex: "0" });
    pane.body = h("div", { class: "pane-body" });
    pane.scroll.append(pane.body);
    pane.el = h("section", { class: "pane", id }, pane.bar, pane.scroll);
    // Not on a right-click: that opens a menu about the pane and changes nothing.
    pane.el.addEventListener("pointerdown", (event) => { if (event.button !== 2) this.setActive(pane); });
    pane.el.addEventListener("focusin", () => this.setActive(pane));
    this.bindPaneHandle(pane);

    this.panes.splice(index, 0, pane);
    if (share && this.panes.includes(share)) {
      share.weight /= 2;
      pane.weight = share.weight;
    } else {
      // New panes share the width equally with the others.
      for (const other of this.panes) other.weight = 1;
    }
    this.layout({ keep });
    return pane;
  }

  removePane(pane, { keep = null } = {}) {
    if (this.paneDrag?.pane === pane) this.endPaneDrag();
    if (this.maximized === pane) this.setMaximized(null);
    pane.view?.destroy();
    pane.el.remove();
    const index = this.panes.indexOf(pane);
    this.panes.splice(index, 1);
    if (this.activePane === pane) {
      this.activePane = null;
      this.setActive(this.panes[Math.max(0, index - 1)] || null, { force: true });
    }
    this.layout({ keep });
  }

  // What a right-click in the pane row is about (see contextmenu.js): an item
  // inside the pane (itemmenus.js), else the pane itself. Something inside a
  // pane that stands for another document never gets the pane's menu, whose
  // "Delete" would mean the pane's own document.
  paneContextItem(target) {
    const pane = this.panes.find((p) => p.el.contains(target));
    if (!pane) return null;
    if (!pane.bar.contains(target)) {
      const item = itemMenuFor(target, pane.body, { pane, workspace: this, ctx: this.ctx, view: pane.view });
      if (item === false) return false;
      if (item?.run) return { target: null, focus: null, open: () => { this.setActive(pane); item.run(); } };
      if (item) {
        // Choosing acts as a click there would: in this pane, made active first.
        const activate = (items) => items.map((entry) => (entry.onSelect
          ? { ...entry, onSelect: () => { this.setActive(pane); entry.onSelect(); } } : entry));
        return {
          target: item.target,
          focus: item.focus,
          open: (options) => openMenu(item.focus || item.target, activate(item.items()), { label: item.label, ...options }),
        };
      }
    }
    return {
      target: pane.el,
      focus: pane.scroll,
      open: (options) => openMenu(pane.moreButton, this.paneMenu(pane), { label: "Pane actions", align: "end", ...options }),
    };
  }

  tabContextItem(target) {
    const el = target.closest(".tab");
    const tab = el && this.tab(el.dataset.key);
    if (!tab) return null;
    const button = el.querySelector('[role="tab"]');
    return {
      target: el,
      focus: button,
      open: (options) => {
        const doc = !this.isTransient(tab) && getKind(tab.kind)?.menuItems?.(tab.id, { ...this.ctx, anchor: button }) || [];
        const here = this.tabPlan(tab.key, "here");
        const beside = this.tabPlan(tab.key, "beside");
        openMenu(button, [
          { label: "Close tab", icon: "x", hint: "Delete", onSelect: () => this.closeTab(tab.key) },
          { label: "Show in active pane", icon: "file", disabled: !here, onSelect: () => this.runDrop(here) },
          { label: "Open beside", icon: "columns", hint: "Ctrl+Enter", disabled: !beside, onSelect: () => this.runDrop(beside) },
          ...(doc.length ? [{ separator: true }, ...doc] : []),
        ], { label: `Tab ${this.tabTitle(tab)}`, ...options });
      },
    };
  }

  // Ctrl+click or Ctrl+Enter on a tab. Where that changes nothing (it's the
  // active pane's, or already just right of it), it says so.
  openTabBeside(key) {
    const plan = this.tabPlan(key, "beside");
    if (plan || !this.tab(key)) {
      if (plan) this.runDrop(plan);
      return;
    }
    const shown = this.paneShowing(key);
    const name = this.tabTitle(this.tab(key));
    if (shown && this.maximized) announce("Restore the pane to move it.");
    else if (shown === this.activePane) announce(`${name} is already open.`);
    else announce(`${name} is already open beside.`);
  }

  // A tab's "Show in active pane" ("here") or "Open beside" ("beside", to the
  // right of the active pane), as a drop on the active pane would do it; null
  // when it would change nothing. A tab shown in another pane brings that pane.
  tabPlan(key, where) {
    const target = this.activePane;
    if (!target || !this.tab(key)) return null;
    const shown = this.paneShowing(key);
    if (shown === target) return null;
    if (shown && this.maximized) return null;   // the panes it would move are hidden
    if (where === "here") return shown ? { action: "replace", pane: shown, target } : { action: "show", key, target };
    if (!shown) return { action: "beside", key, target, zone: "right", equal: true };
    const from = this.panes.indexOf(shown);
    const slot = this.panes.indexOf(target) + 1;
    if (slot === from || slot === from + 1) return null;
    return { action: "move", pane: shown, to: slot > from ? slot - 1 : slot, target, zone: "right" };
  }

  paneMenu(pane) {
    const tab = pane.tabKey ? this.tab(pane.tabKey) : null;
    const kind = tab ? getKind(tab.kind) : null;
    const kindItems = kind?.menuItems?.(tab.id, { ...this.ctx, pane }) || [];
    const at = this.panes.indexOf(pane);
    const locked = !this.canMovePanes();
    return [
      { label: "Open in split", icon: "columns", disabled: !tab || tab.kind === "newtab", onSelect: () => this.split(pane) },
      { label: "Move pane left", icon: "arrow-left", hint: "Alt+Shift+PgUp", hintLabel: "Alt+Shift+Page Up",
        disabled: locked || at <= 0, onSelect: () => this.movePane(pane, at - 1) },
      { label: "Move pane right", icon: "arrow-right", hint: "Alt+Shift+PgDn", hintLabel: "Alt+Shift+Page Down",
        disabled: locked || at >= this.panes.length - 1, onSelect: () => this.movePane(pane, at + 1) },
      ...kindItems,
    ];
  }

  renderPaneBar(pane) {
    const tab = pane.tabKey ? this.tab(pane.tabKey) : null;
    this.syncPaneHandles();
    if (!tab) {
      pane.title.replaceChildren();
      return;
    }
    pane.title.replaceChildren(this.tabIcon(tab), h("span", { class: "pane-title-text" }, this.tabTitle(tab)));
  }

  // --- moving panes ---

  // Panes can move when there are several and none is maximized (the others are hidden then).
  canMovePanes() {
    return this.panes.length > 1 && !this.maximized;
  }

  paneLabel(pane) {
    const tab = pane.tabKey ? this.tab(pane.tabKey) : null;
    return tab ? this.tabTitle(tab) : "The pane";
  }

  // A pane's title is its drag handle only while it can move.
  syncPaneHandles() {
    const movable = this.canMovePanes();
    for (const pane of this.panes) {
      const on = movable && Boolean(pane.tabKey);
      pane.title.draggable = on;
      pane.title.classList.toggle("is-handle", on);
      if (on) pane.title.title = "Drag to move this pane";
      else pane.title.removeAttribute("title");
    }
  }

  // Put `pane` at position `to` (from 0). It becomes the active pane and the new
  // order is saved with the workspace. `keep` is the pane that stays in the page
  // while the others move around it (see layout()). Returns whether it moved.
  movePane(pane, to, { keep = null } = {}) {
    const from = this.panes.indexOf(pane);
    if (from < 0 || !this.canMovePanes()) return false;
    to = Math.max(0, Math.min(to, this.panes.length - 1));
    if (to === from) return false;
    this.panes.splice(from, 1);
    this.panes.splice(to, 0, pane);
    this.layout({ keep });
    this.setActive(pane, { force: true });  // its "change" saves the order
    announce(`Moved ${this.paneLabel(pane)} to position ${to + 1} of ${this.panes.length}.`);
    return true;
  }

  onMoveKey(event) {
    if ((event.key !== "PageUp" && event.key !== "PageDown") || !event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey) return;
    // A dialog or an open menu has the keyboard; the move waits until it's closed.
    if (document.querySelector("dialog[open], .menu[role='menu']")) return;
    const pane = this.activePane;
    if (!pane) return;
    event.preventDefault();
    event.stopPropagation();
    const from = this.panes.indexOf(pane);
    const to = from + (event.key === "PageUp" ? -1 : 1);
    if (this.panes.length < 2) announce("There's only one pane.");
    else if (this.maximized) announce("Restore the pane to move it.");
    else if (to < 0 || to >= this.panes.length) announce(`${this.paneLabel(pane)} is already at position ${from + 1} of ${this.panes.length}.`);
    else this.movePane(pane, to);  // focus, and the caret, stay where they are
  }

  // Pressing the title takes focus from whatever had it (often text being written).
  // It's remembered here, so a drag that changes nothing, or that moves this very
  // pane, can give it back with its caret.
  bindPaneHandle(pane) {
    const title = pane.title;
    title.addEventListener("pointerdown", (event) => {
      if (event.button === 0 && title.draggable) this.pressFocus = rememberFocus();
    });
    title.addEventListener("dragstart", (event) => {
      if (!title.draggable || !this.canMovePanes()) {
        event.preventDefault();
        return;
      }
      closeMenu();
      event.dataTransfer.clearData();
      event.dataTransfer.setData(PANE_DRAG_TYPE, pane.id);
      event.dataTransfer.effectAllowed = "move";
      this.paneDrag = { pane, focus: this.pressFocus || null };
      pane.el.classList.add("is-moving");
      // Changing the page under the pointer inside dragstart can end a drag at
      // once in Chromium; a tick later is safe.
      setTimeout(() => { if (this.paneDrag?.pane === pane) this.showDropLayer(); }, 0);
    });
    // No drop (Escape, a place that changes nothing, outside the row): as it was.
    title.addEventListener("dragend", () => {
      if (!this.paneDrag) return;
      const { pane: dragged, focus } = this.paneDrag;
      this.endPaneDrag();
      this.giveBackFocus(focus, dragged);
    });
  }

  // While a pane or a tab is dragged, one invisible layer covers the whole pane
  // row, so no editor, caption, gallery or canvas underneath ever sees the drag.
  // Over a pane, its left and right edges mean "beside it, on that side" and the
  // rest "here, in this pane" (dropPlan()). One region shows where it will land.
  enablePaneDragging() {
    this.paneDrag = null;   // { pane, focus }: a pane dragged by its title
    this.tabDrag = null;    // { key, focus }: a tab dragged from the tab bar
    this.pressFocus = null;
    this.dropMarker = h("div", { class: "pane-drop-marker" });
    this.dropLayer = h("div", { class: "pane-drop-layer", "aria-hidden": "true" }, this.dropMarker);
    const layer = this.dropLayer;
    const ours = (event) => {
      const drag = this.currentDrag();
      return drag && event.dataTransfer?.types.includes(drag.type) ? drag : null;
    };

    layer.addEventListener("dragover", (event) => {
      const drag = ours(event);
      if (!drag) return;
      event.preventDefault();
      this.edgeScroll(event.clientX);
      const plan = this.dropPlan(drag, event.clientX);
      // A drop that would change nothing: no region, and the browser's "can't drop here" cursor.
      event.dataTransfer.dropEffect = plan ? "move" : "none";
      this.showDropRegion(plan?.region || null);
    });
    layer.addEventListener("dragleave", (event) => {
      if (!layer.contains(event.relatedTarget)) this.showDropRegion(null);
    });
    layer.addEventListener("drop", (event) => {
      const drag = ours(event);
      if (!drag) return;
      event.preventDefault();
      const plan = this.dropPlan(drag, event.clientX);
      if (this.tabDrag) this.tabDrag.done = Boolean(plan);   // the tab's dragend gives focus back otherwise
      this.endPaneDrag();
      if (!plan) {
        if (drag.pane) this.giveBackFocus(drag.focus, drag.pane);
        else drag.focus?.restore();
        return;
      }
      this.runDrop({ ...plan, split: true }, { focus: drag.focus, dropped: true });
    });
    // Pointer events never arrive during a drag: one here means the drag ended unseen.
    layer.addEventListener("pointermove", () => {
      this.tabDrag = null;
      this.endPaneDrag();
    });
  }

  // The drag under way over the pane row: a pane's (it shows `key`) or a tab's.
  currentDrag() {
    if (this.paneDrag) return { type: PANE_DRAG_TYPE, pane: this.paneDrag.pane, key: this.paneDrag.pane.tabKey, focus: this.paneDrag.focus };
    if (this.tabDrag) return { type: TAB_DRAG_TYPE, pane: null, key: this.tabDrag.key, focus: this.tabDrag.focus };
    return null;
  }

  // The pane a drag at x is over (between panes, the nearer one) and the zone:
  // its left or right edge, or its centre.
  dropTarget(x) {
    let best = null;
    for (const pane of this.panes) {
      if (this.maximized && pane !== this.maximized) continue;
      const rect = pane.el.getBoundingClientRect();
      const distance = x < rect.left ? rect.left - x : x > rect.right ? x - rect.right : 0;
      if (!best || distance < best.distance) best = { pane, rect, distance };
    }
    if (!best) return null;
    const { pane, rect } = best;
    const band = Math.min(rect.width * BAND, BAND_MAX);
    const zone = x < rect.left + band ? "left" : x > rect.right - band ? "right" : "centre";
    return { pane, rect, zone };
  }

  // What a drop at x would do, or null when it would change nothing.
  //   show     a tab not in any pane, shown in this pane (its tab stays open)
  //   beside   a tab not in any pane, opened in a new pane on that side
  //   move     the pane showing it, put before or after this pane
  //   replace  the pane showing it, in this pane's place and size; this pane
  //            closes and its tab stays open (the centre)
  // A document is shown once: a tab already in a pane brings that pane.
  dropPlan(drag, x) {
    const spot = this.dropTarget(x);
    if (!spot) return null;
    const { pane: target, zone, rect } = spot;
    const shown = drag.pane || this.paneShowing(drag.key);
    if (shown === target) return null;
    if (this.maximized) {
      // Only the maximized pane is on screen: a tab can be shown in it, nothing moves.
      return !shown && zone === "centre" ? { action: "show", key: drag.key, target, region: rect } : null;
    }
    if (zone === "centre") {
      return shown ? { action: "replace", pane: shown, target, region: rect } : { action: "show", key: drag.key, target, region: rect };
    }
    if (!shown) return { action: "beside", key: drag.key, target, zone, region: half(rect, zone) };
    const from = this.panes.indexOf(shown);
    const slot = this.panes.indexOf(target) + (zone === "right" ? 1 : 0);
    if (slot === from || slot === from + 1) return null;
    return { action: "move", pane: shown, to: slot > from ? slot - 1 : slot, target, zone, region: half(rect, zone) };
  }

  // Carry out a drop (or the tab menu's equivalent, see tabPlan()). `focus` was
  // remembered when the title or tab was pressed: it comes back with its caret
  // if it was in the pane that moved. The pane whose text had it stays put, so
  // its undo history survives. `split`: a new pane takes half the target's width
  // (a drop, where the region showed that half); otherwise all share equally.
  runDrop(plan, { focus = null, dropped = false } = {}) {
    const keep = (focus && this.panes.find((p) => p.el.contains(focus.el))) || null;
    const title = (key) => this.tabTitle(this.tab(key));
    const landed = (pane) => {
      if (!this.giveBackFocus(focus, pane) && dropped) pane.scroll.focus({ preventScroll: true });
    };
    switch (plan.action) {
      case "show": {
        const current = plan.target.tabKey ? this.tab(plan.target.tabKey) : null;
        // A blank "new tab" (or another transient tab) is used up, as when opening.
        if (current && this.isTransient(current) && current.key !== plan.key) this.tabs.splice(this.tabs.indexOf(current), 1);
        if (this.maximized && this.maximized !== plan.target) this.setMaximized(null);
        this.show(plan.target, plan.key);
        if (dropped) plan.target.scroll.focus({ preventScroll: true });
        announce(`Showing ${title(plan.key)}.`);
        break;
      }
      case "beside": {
        const other = this.paneLabel(plan.target);
        const at = this.panes.indexOf(plan.target) + (plan.zone === "right" ? 1 : 0);
        const pane = this.addPane(at, { share: plan.split ? plan.target : null, keep });
        this.show(pane, plan.key);
        if (dropped) pane.scroll.focus({ preventScroll: true });
        else this.focusFollows(pane);
        announce(`Opened ${title(plan.key)} beside ${other}.`);
        break;
      }
      case "move":
        if (this.movePane(plan.pane, plan.to, { keep })) landed(plan.pane);
        break;
      case "replace": {
        const { pane, target } = plan;
        const other = this.paneLabel(target);
        this.panes.splice(this.panes.indexOf(pane), 1);
        this.panes.splice(this.panes.indexOf(target), 0, pane);
        pane.weight = target.weight;
        this.removePane(target, { keep: keep || pane });
        this.setActive(pane, { force: true });  // its "change" saves the layout
        this.renderTabs();
        landed(pane);
        announce(`Moved ${this.paneLabel(pane)} in place of ${other}.`);
        break;
      }
      default:
    }
  }

  showDropLayer() {
    const rect = this.panesEl.getBoundingClientRect();
    Object.assign(this.dropLayer.style, {
      left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px`,
    });
    this.showDropRegion(null);
    document.body.append(this.dropLayer);
  }

  // Ends a pane's or a tab's drag over the row (the tab bar's own state is
  // cleared by its dragend).
  endPaneDrag() {
    this.paneDrag = null;
    this.pressFocus = null;
    this.showDropRegion(null);
    this.dropLayer.remove();
    for (const pane of this.panes) pane.el.classList.remove("is-moving");
  }

  // The region where the pane or tab would land: a whole pane, or half of one.
  showDropRegion(rect) {
    const marker = this.dropMarker;
    if (!rect) {
      marker.classList.remove("is-shown");
      return;
    }
    const layer = this.panesEl.getBoundingClientRect();
    const inset = 4;
    Object.assign(marker.style, {
      left: `${Math.max(rect.left - layer.left, 0) + inset}px`,
      top: `${Math.max(rect.top - layer.top, 0) + inset}px`,
      width: `${Math.max(Math.min(rect.width, layer.right - rect.left) - inset * 2, 0)}px`,
      height: `${Math.max(rect.height - inset * 2, 0)}px`,
    });
    marker.classList.add("is-shown");
  }

  // Panes wider than the window: holding the drag near either end scrolls the row.
  edgeScroll(x) {
    const row = this.panesEl;
    if (row.scrollWidth <= row.clientWidth) return;
    const rect = row.getBoundingClientRect();
    if (x < rect.left + EDGE) row.scrollLeft -= 16;
    else if (x > rect.right - EDGE) row.scrollLeft += 16;
  }

  // Put focus back where it was before the title was pressed, if that was in
  // `pane`, caret and selection included. Returns whether it did.
  giveBackFocus(focus, pane) {
    return Boolean(focus && pane.el.contains(focus.el) && focus.restore());
  }

  setMaximized(pane) {
    this.maximized = pane;
    this.panesEl.classList.toggle("has-maximized", Boolean(pane));
    for (const other of this.panes) {
      const isMax = other === pane;
      other.el.classList.toggle("is-maximized", isMax);
      other.maximizeButton.setAttribute("aria-pressed", String(isMax));
      other.maximizeButton.setAttribute("aria-label", isMax ? "Restore pane" : "Maximize pane");
      other.maximizeButton.title = isMax ? "Restore pane" : "Maximize pane";
      other.maximizeButton.querySelector("use").setAttribute("href", isMax ? "#i-restore" : "#i-maximize");
    }
    this.syncPaneHandles();
    if (pane) this.setActive(pane);
    this.emitLayout();
  }

  setActive(pane, { force = false } = {}) {
    if (this.activePane === pane && !force) return;
    this.activePane = pane;
    if (pane?.tabKey && this.tab(pane.tabKey)) this.noteRecent(this.tab(pane.tabKey));
    for (const other of this.panes) other.el.classList.toggle("is-active", other === pane);
    this.renderTabs();
    this.changed();
  }

  // Put the pane row in order, with a draggable gutter between each pair.
  //
  // Taking a pane out of the page and putting it back resets every scroll
  // position in it, drops its focus, and loses the undo history of the text in it
  // (Edge does this even with moveBefore). So the row is never rebuilt: the gutters
  // are, and the panes are only moved where they're out of order, around one pane
  // that never moves. That's `keep`, or else the pane with the focus, so the text
  // being written keeps its caret and its Ctrl+Z.
  layout({ keep = null } = {}) {
    const row = this.panesEl;
    const els = this.panes.map((pane) => pane.el);
    for (const child of [...row.children]) if (!els.includes(child)) child.remove();
    const inRow = (pane) => pane?.el.parentNode === row;
    const stay = (inRow(keep) && keep)
      || this.panes.find((pane) => inRow(pane) && pane.el.contains(document.activeElement))
      || this.panes.find(inRow);
    const at = this.panes.indexOf(stay);
    if (at < 0) {
      row.append(...els);
    } else {
      for (let i = at - 1; i >= 0; i--) if (els[i].nextElementSibling !== els[i + 1]) this.placePane(els[i], els[i + 1]);
      for (let i = at + 1; i < els.length; i++) if (els[i - 1].nextElementSibling !== els[i]) this.placePane(els[i], els[i - 1].nextElementSibling);
    }
    this.panes.forEach((pane, index) => {
      pane.el.style.setProperty("--weight", pane.weight);
      if (index > 0) row.insertBefore(this.gutter(this.panes[index - 1], pane), pane.el);
    });
    row.classList.toggle("is-split", this.panes.length > 1);
    this.syncPaneHandles();
    this.emitLayout();
  }

  // Move a pane within the row. moveBefore keeps its scroll positions and focus;
  // where the browser lacks it, the pane is re-inserted and its scroll positions
  // put back. A new pane is simply inserted.
  placePane(el, before) {
    const row = this.panesEl;
    if (el.isConnected && typeof row.moveBefore === "function") {
      try {
        row.moveBefore(el, before);
        return;
      } catch { /* re-inserted below */ }
    }
    const scrolled = el.isConnected
      ? [el, ...el.querySelectorAll("*")].filter((n) => n.scrollTop || n.scrollLeft).map((n) => [n, n.scrollTop, n.scrollLeft])
      : [];
    row.insertBefore(el, before);
    for (const [n, top, left] of scrolled) {
      n.scrollTop = top;
      n.scrollLeft = left;
    }
  }

  gutter(left, right) {
    const gutter = h("div", {
      class: "gutter", role: "separator", tabindex: "0",
      "aria-orientation": "vertical", "aria-label": "Resize panes",
      "aria-controls": `${left.id} ${right.id}`,
      title: "Drag to resize · double-click to make equal",
    });
    const sync = () => {
      const share = left.weight / (left.weight + right.weight);
      gutter.setAttribute("aria-valuenow", String(Math.round(share * 100)));
    };
    sync();
    gutter.setAttribute("aria-valuemin", "0");
    gutter.setAttribute("aria-valuemax", "100");

    const resizeBy = (dx) => {
      const leftPx = left.el.getBoundingClientRect().width;
      const rightPx = right.el.getBoundingClientRect().width;
      const min = parseFloat(getComputedStyle(left.el).minWidth) || 0;
      const total = leftPx + rightPx;
      const nextLeft = Math.min(Math.max(leftPx + dx, min), total - min);
      const weight = left.weight + right.weight;
      left.weight = (weight * nextLeft) / total;
      right.weight = weight - left.weight;
      left.el.style.setProperty("--weight", left.weight);
      right.el.style.setProperty("--weight", right.weight);
      sync();
    };

    gutter.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      gutter.setPointerCapture(event.pointerId);
      gutter.classList.add("is-dragging");
      document.body.classList.add("is-resizing");
      let lastX = event.clientX;
      const move = (moveEvent) => {
        resizeBy(moveEvent.clientX - lastX);
        lastX = moveEvent.clientX;
      };
      const end = () => {
        gutter.removeEventListener("pointermove", move);
        gutter.classList.remove("is-dragging");
        document.body.classList.remove("is-resizing");
        this.emitLayout();
      };
      gutter.addEventListener("pointermove", move);
      gutter.addEventListener("pointerup", end, { once: true });
      gutter.addEventListener("pointercancel", end, { once: true });
    });
    gutter.addEventListener("dblclick", () => {
      const weight = (left.weight + right.weight) / 2;
      left.weight = right.weight = weight;
      left.el.style.setProperty("--weight", weight);
      right.el.style.setProperty("--weight", weight);
      sync();
      this.emitLayout();
    });
    gutter.addEventListener("keydown", (event) => {
      const step = event.shiftKey ? KEY_STEP * 4 : KEY_STEP;
      if (event.key === "ArrowLeft") resizeBy(-step);
      else if (event.key === "ArrowRight") resizeBy(step);
      else if (event.key === "Enter") gutter.dispatchEvent(new MouseEvent("dblclick"));
      else return;
      event.preventDefault();
      this.emitLayout();
    });
    return gutter;
  }

  // --- saving and restoring the layout (see persist.js) ---

  serialize() {
    return {
      tabs: this.tabs.filter((tab) => !this.isTransient(tab))
        .map(({ kind, id, state }) => (state ? { kind, id, state } : { kind, id })),
      recent: this.recent.map((key) => { const i = key.indexOf(":"); return { kind: key.slice(0, i), id: key.slice(i + 1) }; }),
      panes: this.panes.map((pane) => ({ key: pane.tabKey, weight: Math.round(pane.weight * 1000) / 1000 })),
      active: this.panes.indexOf(this.activePane),
      maximized: this.panes.indexOf(this.maximized),
    };
  }

  // Rebuild tabs and panes from a saved layout, keeping only documents that still
  // exist (`exists(kind, id)`). Returns false if nothing could be restored.
  restore(state, exists) {
    const recent = (Array.isArray(state?.recent) ? state.recent : [])
      .filter((doc) => doc && getKind(doc.kind)?.mount && exists(doc.kind, doc.id))
      .map((doc) => docKey(doc.kind, doc.id)).slice(0, RECENT);
    const tabs = (state?.tabs || [])
      .filter((tab) => getKind(tab.kind)?.mount && exists(tab.kind, tab.id))
      .map((tab) => ({ key: docKey(tab.kind, tab.id), kind: tab.kind, id: tab.id,
        ...(tab.state && typeof tab.state === "object" ? { state: tab.state } : {}) }));
    if (!tabs.length) return false;
    this.tabs = tabs;

    let panes = (state.panes || []).filter((pane) => pane && this.tab(pane.key));
    if (!panes.length) panes = [{ key: tabs[0].key, weight: 1 }];
    const created = panes.map((_, index) => this.addPane(index));
    created.forEach((pane, index) => {
      const weight = Number(panes[index].weight);
      pane.weight = weight > 0 && weight < 100 ? weight : 1;
      this.show(pane, panes[index].key);
    });
    this.layout();
    this.setActive(created[state.active] || created[0], { force: true });
    if (created[state.maximized]) this.setMaximized(created[state.maximized]);
    // Showing the restored panes noted them as recent; keep the saved order instead.
    if (recent.length) this.recent = recent;
    this.renderTabs();
    this.changed();
    return true;
  }

  // --- tab bar ---

  renderTabs() {
    const activeKey = this.activeKey();
    const shown = this.shownKeys();
    const hadFocus = this.tabsEl.contains(document.activeElement)
      ? document.activeElement.closest(".tab")?.dataset.key
      : null;

    this.tabsEl.replaceChildren(...this.tabs.map((tab) => {
      const title = this.tabTitle(tab);
      const selected = tab.key === activeKey;
      const pane = this.paneShowing(tab.key);

      const button = h("button", {
        type: "button",
        role: "tab",
        id: tabDomId(tab.key),
        class: "tab-button",
        "aria-selected": String(selected),
        "aria-controls": pane ? pane.scroll.id : null,
        tabindex: selected ? "0" : "-1",
        title,
      }, this.tabIcon(tab), h("span", { class: "tab-title" }, title));
      // Ctrl+click (and Ctrl+Enter, onTabKey) opens it beside the active pane.
      button.addEventListener("click", (event) => {
        if (event.ctrlKey || event.metaKey) this.openTabBeside(tab.key);
        else this.activateTab(tab.key);
      });

      const close = h("button", { type: "button", class: "tab-close", tabindex: "-1", "aria-label": `Close ${title}`, title: "Close (Delete)" },
        icon("x", "icon small"));
      close.addEventListener("click", (event) => {
        event.stopPropagation();
        this.closeTab(tab.key);
      });

      const classes = ["tab"];
      if (selected) classes.push("is-selected");
      else if (shown.has(tab.key)) classes.push("is-shown");
      return h("div", { class: classes.join(" "), role: "presentation", draggable: "true", dataset: { key: tab.key } },
        button, close);
    }));

    if (hadFocus) this.tabsEl.querySelector(`.tab[data-key="${CSS.escape(hadFocus)}"] [role="tab"]`)?.focus();
    this.tabsEl.querySelector(".tab.is-selected")?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  onTabKey(event) {
    const buttons = [...this.tabsEl.querySelectorAll('[role="tab"]')];
    const index = buttons.indexOf(document.activeElement);
    if (index < 0) return;
    let target = null;
    switch (event.key) {
      case "ArrowRight": target = buttons[(index + 1) % buttons.length]; break;
      case "ArrowLeft": target = buttons[(index - 1 + buttons.length) % buttons.length]; break;
      case "Home": target = buttons[0]; break;
      case "End": target = buttons.at(-1); break;
      case "Delete":
        event.preventDefault();
        this.closeTab(buttons[index].closest(".tab").dataset.key, { restoreFocus: true });
        return;
      case "Enter":
        if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return;
        event.preventDefault();  // not the button's click
        this.openTabBeside(buttons[index].closest(".tab").dataset.key);
        return;
      default: return;
    }
    event.preventDefault();
    for (const button of buttons) button.tabIndex = button === target ? 0 : -1;
    target.focus();
  }

  // Drag a tab along the bar to reorder it, or onto a pane (enablePaneDragging()).
  enableTabDragging() {
    let dragged = null;
    // Pressing a tab takes focus from whatever had it (often text being written):
    // a drag that changes nothing gives it back.
    this.tabsEl.addEventListener("pointerdown", (event) => {
      if (event.button === 0 && event.target.closest(".tab")) this.tabPressFocus = rememberFocus();
    });
    const clearMarks = () => {
      for (const el of this.tabsEl.querySelectorAll(".drop-before, .drop-after")) {
        el.classList.remove("drop-before", "drop-after");
      }
    };
    const placement = (event) => {
      const target = event.target.closest(".tab");
      if (!target || target.dataset.key === dragged) return null;
      const rect = target.getBoundingClientRect();
      return { target, after: event.clientX > rect.left + rect.width / 2 };
    };

    this.tabsEl.addEventListener("dragstart", (event) => {
      const tab = event.target.closest(".tab");
      if (!tab) return;
      const key = tab.dataset.key;
      dragged = key;
      closeMenu();
      event.dataTransfer.clearData();
      event.dataTransfer.setData(TAB_DRAG_TYPE, key);
      event.dataTransfer.effectAllowed = "move";
      tab.classList.add("is-dragging");
      this.tabDrag = { key, focus: this.tabPressFocus || null, done: false };
      // On the tab itself: a drop redraws the tab bar, and a removed tab's
      // dragend no longer reaches the bar.
      tab.addEventListener("dragend", () => {
        const drag = this.tabDrag;
        dragged = null;
        clearMarks();
        tab.classList.remove("is-dragging");
        this.tabsEl.querySelector(".is-dragging")?.classList.remove("is-dragging");
        if (drag?.key !== key) return;
        this.tabDrag = null;
        this.tabPressFocus = null;
        this.endPaneDrag();
        // Esc, a drop outside the panes, or one that changed nothing: as it was.
        if (!drag.done) drag.focus?.restore();
      }, { once: true });
      // As for a pane: changing the page inside dragstart can end the drag at once.
      setTimeout(() => { if (this.tabDrag?.key === key && !this.paneDrag) this.showDropLayer(); }, 0);
    });
    this.tabsEl.addEventListener("dragover", (event) => {
      if (!dragged) return;
      event.preventDefault();
      clearMarks();
      const spot = placement(event);
      if (spot) spot.target.classList.add(spot.after ? "drop-after" : "drop-before");
    });
    this.tabsEl.addEventListener("dragleave", (event) => {
      if (!this.tabsEl.contains(event.relatedTarget)) clearMarks();
    });
    this.tabsEl.addEventListener("drop", (event) => {
      if (!dragged) return;
      event.preventDefault();
      const spot = placement(event);
      clearMarks();
      const moving = this.tab(dragged);
      if (!spot || !moving) return;
      const order = this.tabs.map((tab) => tab.key).join();
      this.tabs.splice(this.tabs.indexOf(moving), 1);
      const at = this.tabs.findIndex((tab) => tab.key === spot.target.dataset.key) + (spot.after ? 1 : 0);
      this.tabs.splice(at, 0, moving);
      if (this.tabDrag) this.tabDrag.done = this.tabs.map((tab) => tab.key).join() !== order;
      this.renderTabs();
      this.changed();
    });
  }
}
