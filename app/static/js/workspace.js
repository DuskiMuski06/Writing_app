// Tabs and panes.
//
// A tab is an open document. A pane shows one tab. Panes sit in columns side by
// side, each column a stack of panes top to bottom (panelayout.js holds the
// model). The active pane's tab is the selected tab; other tabs are either shown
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
import {
  MIN_HEIGHT, canWalk, cloneModel, find, fits, flat, normalize, placeColumn, placeStack, signature, stackPlacement, swap, take, walk,
} from "./panelayout.js";
import { docKey } from "./store.js";

const tabDomId = (key) => `tab-${key.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
const KEY_STEP = 32;  // px a focused gutter moves per arrow press
const RECENT = 12;    // documents remembered for search's empty state (it shows 8)
const EDGE = 48;      // px from either end of the pane row where a pane drag scrolls it
const BAND = 0.25;    // a pane's left and right drop zones: this share of its width…
const BAND_MAX = 160; // …at most this many px; the rest is its centre
const BAND_MAX_Y = 120; // its top and bottom zones: the same share of its height, at most this
// A pane being dragged by its title, or a tab from the tab bar. Their own types,
// never text/plain, so nothing that takes text (or the sidebar's DRAG_TYPE, as the
// canvas does) can take them.
export const PANE_DRAG_TYPE = "application/x-worldbuilder-pane";
export const TAB_DRAG_TYPE = "application/x-worldbuilder-tab";

// The left or right half of a rectangle (where a pane dropped on that edge lands).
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
    this.model = { columns: [] };  // columns of panes (panelayout.js); a column's weight is its width share
    this.panes = [];     // every pane in reading order, column by column (see createPane())
    this.activePane = null;
    this.maximized = null;
    this.recent = [];    // keys of documents most recently shown, newest first (search's empty state)
    this.windows = null; // the other windows of this world (windows.js), set by app.js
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
    // Tab in reading order across columns (onPaneTab(), onTabLanded()), with
    // invisible marks at the row's start and end to start the browser's own Tab from.
    this.tabMarks = { start: h("span", { class: "pane-tab-mark", tabindex: "-1" }), end: h("span", { class: "pane-tab-mark", tabindex: "-1" }) };
    panesEl.prepend(this.tabMarks.start);
    panesEl.append(this.tabMarks.end);
    panesEl.addEventListener("keydown", (event) => this.onPaneTab(event));
    panesEl.addEventListener("focusin", (event) => this.onTabLanded(event), true);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Tab") this.lastTab = { dir: event.shiftKey ? -1 : 1, at: performance.now() };
    }, true);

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
      pane = this.addPane({ beside: from });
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

  // Show the pane's document again in a new pane beside it ("Open in split"),
  // or below it in its column ("Split down", half its height).
  split(pane, { down = false } = {}) {
    if (!pane?.tabKey) return;
    if (down && !this.roomBelow(pane)) {
      announce("There's no room for another pane in this column.");
      return;
    }
    const copy = this.addPane(down ? { stack: pane, side: "bottom" } : { beside: pane });
    this.show(copy, pane.tabKey);
    this.focusFollows(copy);
  }

  // Whether the column of `pane` has room for one more pane (MIN_HEIGHT each).
  roomBelow(pane) {
    const at = find(this.model, pane.id);
    return Boolean(at) && fits(at.column.panes.length + 1, this.panesEl.clientHeight, this.gutterPx());
  }

  gutterPx() {
    return parseFloat(getComputedStyle(this.panesEl).getPropertyValue("--gutter")) || 7;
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

  // A new pane, placed:
  //   { beside: pane, side, share }  in a new column beside that pane's column
  //       ("right" unless said); `share`: half that column's width, else every
  //       column gets an equal share, as opening beside always did
  //   { stack: pane, side }          above ("top") or below ("bottom") that pane,
  //       in its column, with half its height
  //   nothing                        in a new column at the end
  addPane(place = {}) {
    if (this.maximized) this.setMaximized(null);
    const pane = this.createPane();
    const columns = this.model.columns;
    if (place.stack && find(this.model, place.stack.id)) {
      placeStack(this.model, pane, place.stack.id, place.side || "bottom");
    } else if (place.beside && find(this.model, place.beside.id)) {
      placeColumn(this.model, pane, place.beside.id, place.side || "right", { share: Boolean(place.share) });
      if (!place.share) for (const column of columns) column.weight = 1;
    } else {
      columns.push({ weight: 1, panes: [pane] });
      for (const column of columns) column.weight = 1;
    }
    this.layout();
    return pane;
  }

  // A pane and its page parts, not yet placed. `weight` is its share of its
  // column's height.
  createPane() {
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
    // The browser's own Shift+Tab into this pane starts from here (onPaneTab()).
    pane.tabEnd = h("span", { class: "pane-tab-mark", tabindex: "-1" });
    pane.el = h("section", { class: "pane", id }, pane.bar, pane.scroll, pane.tabEnd);
    // Not on a right-click: that opens a menu about the pane and changes nothing.
    pane.el.addEventListener("pointerdown", (event) => { if (event.button !== 2) this.setActive(pane); });
    pane.el.addEventListener("focusin", () => this.setActive(pane));
    this.bindPaneHandle(pane);

    return pane;
  }

  // Its column closes with it when it was the last there; the others share out
  // its height, or the column's width.
  removePane(pane) {
    if (this.paneDrag?.pane === pane) this.endPaneDrag();
    if (this.maximized === pane) this.setMaximized(null);
    pane.view?.destroy();
    pane.el.remove();
    const index = this.panes.indexOf(pane);
    take(this.model, pane.id);
    this.panes = flat(this.model);
    if (this.activePane === pane) {
      this.activePane = null;
      this.setActive(this.panes[Math.max(0, index - 1)] || null, { force: true });
    }
    this.layout();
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
          ...this.windowItems({ key: tab.key }, tab, button),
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

  // A tab's "Show in active pane" ("here") or "Open beside" ("beside", in a new
  // column right of the active pane's), as a drop on the active pane would do it;
  // null when it would change nothing. A tab shown in another pane brings that pane.
  tabPlan(key, where) {
    const target = this.activePane;
    if (!target || !this.tab(key)) return null;
    const shown = this.paneShowing(key);
    if (shown === target) return null;
    if (shown && this.maximized) return null;   // the panes it would move are hidden
    if (where === "here") return shown ? { action: "swap", pane: shown, target } : { action: "show", key, target };
    if (!shown) return { action: "beside", key, target, zone: "right" };
    return this.movePlan(shown, target, "right");
  }

  // The pane showing a document, moved to a target's edge: left or right, a
  // column of its own beside the target's column; top or bottom, above or below
  // the target in its column. Null when that would change nothing, or when the
  // target's column has no room for it.
  movePlan(pane, target, zone) {
    const trial = cloneModel(this.model);
    const before = signature(trial);
    const item = find(trial, pane.id)?.item;
    if (!item) return null;
    const vertical = zone === "top" || zone === "bottom";
    if (vertical && find(this.model, pane.id).column !== find(this.model, target.id).column && !this.roomBelow(target)) return null;
    const done = vertical ? placeStack(trial, item, target.id, zone) : placeColumn(trial, item, target.id, zone, { share: true });
    return done && signature(trial) !== before ? { action: "move", pane, target, zone } : null;
  }

  paneMenu(pane) {
    const tab = pane.tabKey ? this.tab(pane.tabKey) : null;
    const kind = tab ? getKind(tab.kind) : null;
    const kindItems = kind?.menuItems?.(tab.id, { ...this.ctx, pane }) || [];
    const locked = !this.canMovePanes();
    const can = (dir) => !locked && canWalk(this.model, pane.id, dir);
    const move = (label, iconName, dir, hint, hintLabel) => ({
      label, icon: iconName, hint, hintLabel, disabled: !can(dir), onSelect: () => this.stepPane(pane, dir),
    });
    const splittable = Boolean(tab) && tab.kind !== "newtab";
    return [
      { label: "Open in split", icon: "columns", disabled: !splittable, onSelect: () => this.split(pane) },
      { label: "Split down", icon: "rows", disabled: !splittable || !this.roomBelow(pane), onSelect: () => this.split(pane, { down: true }) },
      move("Move pane left", "arrow-left", "left", "Alt+Shift+PgUp", "Alt+Shift+Page Up"),
      move("Move pane right", "arrow-right", "right", "Alt+Shift+PgDn", "Alt+Shift+Page Down"),
      move("Move pane up", "arrow-up", "up", "Alt+Shift+Home", "Alt+Shift+Home"),
      move("Move pane down", "arrow-down", "down", "Alt+Shift+End", "Alt+Shift+End"),
      ...this.windowItems({ pane }, tab, pane.moreButton),
      ...kindItems,
    ];
  }

  // "Move to new window" and "Move to window…" (the other open windows of the
  // world, by what they show and their number) for a pane or a tab (P3).
  windowItems(subject, tab, anchor) {
    if (!this.windows) return [];
    const movable = Boolean(tab) && !this.isTransient(tab);
    const others = this.windows.others();
    return [
      { label: "Move to new window", icon: "external", disabled: !movable, onSelect: () => this.windows.moveToNew(subject) },
      { label: "Move to window…", icon: "panel-right", disabled: !movable || !others.length, onSelect: () => this.openWindowPicker(subject, anchor) },
    ];
  }

  openWindowPicker(subject, anchor) {
    openMenu(anchor, [
      { heading: "Move to window" },
      ...this.windows.others().map((other) => ({
        label: other.name, hint: `Window ${other.number}`, onSelect: () => this.windows.moveTo(other.id, subject),
      })),
    ], { label: "Move to window", align: "end" });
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

  // Where a pane is, in words: "column 2 of 3", and ", row 1 of 2" when it
  // shares its column.
  placeWords(pane) {
    const at = find(this.model, pane.id);
    if (!at) return "";
    const n = at.column.panes.length;
    return `column ${at.c + 1} of ${this.model.columns.length}${n > 1 ? `, row ${at.r + 1} of ${n}` : ""}`;
  }

  // [column, row] of a pane (saved with the layout), or null.
  placeOf(pane) {
    const at = pane && find(this.model, pane.id);
    return at ? [at.c, at.r] : null;
  }

  // One step of Move pane left / right / up / down (panelayout.js walk()). The
  // pane becomes the active one and the new layout is saved. No pane moves in
  // the page (layout()), so none loses its scroll, focus or undo history.
  stepPane(pane, dir) {
    if (!this.canMovePanes() || !walk(this.model, pane.id, dir)) return false;
    this.layout();
    this.setActive(pane, { force: true });  // its "change" saves the layout
    announce(`Moved ${this.paneLabel(pane)} to ${this.placeWords(pane)}.`);
    return true;
  }

  // Alt+Shift+Page Up / Page Down: left and right; Alt+Shift+Home / End: up and
  // down in the column. From anywhere, text included; focus and caret stay put.
  // Caught before the views (the planner, the matrix, the sidebar and a
  // timeline's cursor read Home, End and Page Up whatever is held).
  onMoveKey(event) {
    const dir = { PageUp: "left", PageDown: "right", Home: "up", End: "down" }[event.key];
    if (!dir || !event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey) return;
    // A dialog or an open menu has the keyboard; the move waits until it's closed.
    if (document.querySelector("dialog[open], .menu[role='menu']")) return;
    const pane = this.activePane;
    if (!pane) return;
    event.preventDefault();
    event.stopPropagation();
    if (this.panes.length < 2) announce("There's only one pane.");
    else if (this.maximized) announce("Restore the pane to move it.");
    else if (!this.stepPane(pane, dir)) announce(this.endWords(pane, dir));
  }

  // Why a move went nowhere.
  endWords(pane, dir) {
    const name = this.paneLabel(pane);
    const at = find(this.model, pane.id);
    if ((dir === "up" || dir === "down") && at?.column.panes.length === 1) return `${name} is the only pane in its column.`;
    return {
      left: `${name} is already in the first column.`,
      right: `${name} is already in the last column.`,
      up: `${name} is already at the top of its column.`,
      down: `${name} is already at the bottom of its column.`,
    }[dir];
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
      // Its window and document go with it, for a drop in another window (P3).
      event.dataTransfer.setData(PANE_DRAG_TYPE, JSON.stringify({ window: this.windows?.id || null, pane: pane.id, key: pane.tabKey }));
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
    this.foreignDrag = null; // { type }: a pane or tab dragged here from another window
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
      const plan = this.dropPlan(drag, event.clientX, event.clientY);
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
      if (drag.foreign) {
        this.dropForeign(drag, event);
        return;
      }
      const plan = this.dropPlan(drag, event.clientX, event.clientY);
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

    // A pane or a tab dragged here from another window of the world (P3): the
    // same layer and zones. Only the types can be read until the drop.
    document.addEventListener("dragenter", (event) => {
      if (this.paneDrag || this.tabDrag || this.foreignDrag || !this.windows) return;
      const types = [...(event.dataTransfer?.types || [])];
      const type = types.includes(PANE_DRAG_TYPE) ? PANE_DRAG_TYPE : types.includes(TAB_DRAG_TYPE) ? TAB_DRAG_TYPE : null;
      if (!type) return;
      this.foreignDrag = { type };
      this.showDropLayer();
    });
    // Out of the window, or dropped anywhere else: gone.
    document.addEventListener("dragleave", (event) => { if (this.foreignDrag && !event.relatedTarget) this.endPaneDrag(); });
    document.addEventListener("drop", () => { if (this.foreignDrag) this.endPaneDrag(); });
  }

  // Dropped here from another window: that window is asked for it (windows.js
  // pull()). A document already open here gets its pane focused instead.
  dropForeign(drag, event) {
    let data = null;
    try {
      data = JSON.parse(event.dataTransfer.getData(drag.type));
    } catch {
      data = null;
    }
    this.endPaneDrag();
    if (!data?.window || !data.key || data.window === this.windows?.id) return;
    const plan = this.paneShowing(data.key) ? null : this.dropPlan({ ...drag, key: data.key }, event.clientX, event.clientY);
    this.windows.pull(data, plan);
  }

  // The drag under way over the pane row: a pane's (it shows `key`) or a tab's.
  currentDrag() {
    if (this.paneDrag) return { type: PANE_DRAG_TYPE, pane: this.paneDrag.pane, key: this.paneDrag.pane.tabKey, focus: this.paneDrag.focus };
    if (this.tabDrag) return { type: TAB_DRAG_TYPE, pane: null, key: this.tabDrag.key, focus: this.tabDrag.focus };
    if (this.foreignDrag) return { type: this.foreignDrag.type, pane: null, key: null, focus: null, foreign: true };
    return null;
  }

  // The pane a drag at (x, y) is over (between panes, the nearest) and the zone:
  // an edge (left, right, top, bottom) or its centre. A corner goes to the
  // nearer edge, measured in each edge's band.
  dropTarget(x, y) {
    let best = null;
    for (const pane of this.panes) {
      if (this.maximized && pane !== this.maximized) continue;
      const rect = pane.el.getBoundingClientRect();
      const dx = x < rect.left ? rect.left - x : x > rect.right ? x - rect.right : 0;
      const dy = y < rect.top ? rect.top - y : y > rect.bottom ? y - rect.bottom : 0;
      const distance = Math.hypot(dx, dy);
      if (!best || distance < best.distance) best = { pane, rect, distance };
    }
    if (!best) return null;
    const { pane, rect } = best;
    const bandX = Math.min(rect.width * BAND, BAND_MAX);
    const bandY = Math.min(rect.height * BAND, BAND_MAX_Y);
    const near = [["left", (x - rect.left) / bandX], ["right", (rect.right - x) / bandX],
      ["top", (y - rect.top) / bandY], ["bottom", (rect.bottom - y) / bandY]]
      .filter(([, d]) => d < 1).sort((a, b) => a[1] - b[1]);
    return { pane, rect, zone: near[0]?.[0] || "centre" };
  }

  // Where it would land: the whole pane (centre), the half of its column on
  // that side (left, right: a new column), or the half of the pane (top, bottom).
  dropRegion(zone, pane, rect) {
    if (zone === "centre") return rect;
    if (zone === "top" || zone === "bottom") {
      return { left: rect.left, width: rect.width, height: rect.height / 2, top: zone === "bottom" ? rect.top + rect.height / 2 : rect.top };
    }
    const rects = find(this.model, pane.id).column.panes.map((p) => p.el.getBoundingClientRect());
    return half({ left: rect.left, width: rect.width, top: rects[0].top, height: rects.at(-1).bottom - rects[0].top }, zone);
  }

  // What a drop at (x, y) would do, or null when it would change nothing.
  //   show     a tab not in any pane, shown in this pane (its tab stays open)
  //   beside   a tab not in any pane, opened in a new column on that side
  //   stack    a tab not in any pane, opened above or below this pane
  //   move     the pane showing it, put on that side (movePlan())
  //   swap     the pane showing it and this pane trade places and sizes (the
  //            centre); both stay on screen
  // A document is shown once: a tab already in a pane brings that pane.
  dropPlan(drag, x, y) {
    const spot = this.dropTarget(x, y);
    if (!spot) return null;
    const { pane: target, zone, rect } = spot;
    const shown = drag.pane || this.paneShowing(drag.key);
    if (shown === target) return null;
    const region = this.dropRegion(zone, target, rect);
    if (this.maximized) {
      // Only the maximized pane is on screen: a tab can be shown in it, nothing moves.
      return !shown && zone === "centre" ? { action: "show", key: drag.key, target, region } : null;
    }
    if (zone === "centre") {
      return shown ? { action: "swap", pane: shown, target, region } : { action: "show", key: drag.key, target, region };
    }
    const vertical = zone === "top" || zone === "bottom";
    if (!shown) {
      if (vertical && !this.roomBelow(target)) return null;
      return { action: vertical ? "stack" : "beside", key: drag.key, target, zone, region };
    }
    const plan = this.movePlan(shown, target, zone);
    return plan && { ...plan, region };
  }

  // Carry out a drop (or the tab menu's equivalent, see tabPlan()). `focus` was
  // remembered when the title or tab was pressed: it comes back, caret included,
  // if it was in the pane that moved. No pane moves in the page (layout()), so
  // each keeps its scroll and undo history. `split`: a new column takes half the
  // target column's width (a drop, where the region showed that half); otherwise
  // the columns share equally, as opening beside always did.
  runDrop(plan, { focus = null, dropped = false } = {}) {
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
      case "beside":
      case "stack": {
        const other = this.paneLabel(plan.target);
        const stack = plan.action === "stack";
        const pane = this.addPane(stack ? { stack: plan.target, side: plan.zone } : { beside: plan.target, side: plan.zone, share: plan.split });
        this.show(pane, plan.key);
        if (dropped) pane.scroll.focus({ preventScroll: true });
        else this.focusFollows(pane);
        const where = !stack ? "beside" : plan.zone === "top" ? "above" : "below";
        announce(`Opened ${title(plan.key)} ${where} ${other}.`);
        break;
      }
      case "move": {
        const { pane, target, zone } = plan;
        const done = zone === "top" || zone === "bottom"
          ? placeStack(this.model, pane, target.id, zone)
          : placeColumn(this.model, pane, target.id, zone, { share: true });
        if (!done) break;
        this.layout();
        this.setActive(pane, { force: true });  // its "change" saves the layout
        landed(pane);
        announce(`Moved ${this.paneLabel(pane)} to ${this.placeWords(pane)}.`);
        break;
      }
      case "swap": {
        const { pane, target } = plan;
        if (!swap(this.model, pane.id, target.id)) break;
        this.layout();
        this.setActive(pane, { force: true });
        landed(pane);
        announce(`Swapped ${this.paneLabel(pane)} with ${this.paneLabel(target)}.`);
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
    this.foreignDrag = null;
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

  // The maximized pane covers the whole row; the others stay where they are,
  // hidden (`visibility`, so nothing in them is rebuilt or resized).
  setMaximized(pane) {
    const row = this.panesEl;
    if (pane && !this.maximized) this.scrollBeforeMax = row.scrollLeft;
    this.maximized = pane;
    row.classList.toggle("has-maximized", Boolean(pane));
    for (const other of this.panes) {
      const isMax = other === pane;
      other.el.classList.toggle("is-maximized", isMax);
      other.maximizeButton.setAttribute("aria-pressed", String(isMax));
      other.maximizeButton.setAttribute("aria-label", isMax ? "Restore pane" : "Maximize pane");
      other.maximizeButton.title = isMax ? "Restore pane" : "Maximize pane";
      other.maximizeButton.querySelector("use").setAttribute("href", isMax ? "#i-restore" : "#i-maximize");
    }
    this.place();
    row.scrollLeft = pane ? 0 : this.scrollBeforeMax || 0;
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

  // Lay out the panes: the columns are grid tracks, and each pane is placed in
  // its column by CSS alone, with gutters between the columns and between the
  // panes of a column. A pane never moves in the page: moving it, or anything
  // around it, costs it its undo history, even with moveBefore (§23, P0). A new
  // pane is added at the end of the page; CSS `order` gives the reading order,
  // which Tab follows through onPaneTab().
  layout() {
    const row = this.panesEl;
    normalize(this.model);   // weights average 1, or a lone column wouldn't fill the row
    this.panes = flat(this.model);
    const els = new Set(this.panes.map((pane) => pane.el));
    for (const child of [...row.children]) {
      if (child.classList.contains("gutter") || (child.classList.contains("pane") && !els.has(child))) child.remove();
    }
    for (const pane of this.panes) if (pane.el.parentNode !== row) row.append(pane.el);
    this.gutters = [];
    this.model.columns.forEach((column, c) => {
      column.panes.forEach((pane, r) => { if (r > 0) this.gutters.push(this.gutter(c, r)); });
      if (c < this.model.columns.length - 1) this.gutters.push(this.gutter(c));
    });
    row.append(...this.gutters.map((gutter) => gutter.el), this.tabMarks.end);   // the end mark stays last
    row.classList.toggle("is-split", this.panes.length > 1);
    this.place();
    this.syncPaneHandles();
    this.emitLayout();
  }

  // Sizes and places from the weights (also on every step of a gutter drag).
  // Panes take the even `order` numbers, gutters the odd ones between them.
  place() {
    const row = this.panesEl;
    const columns = this.model.columns;
    const g = this.gutterPx();
    row.style.gridTemplateColumns = columns
      .map((column) => `minmax(var(--pane-min), ${+column.weight.toFixed(4)}fr)`).join(" var(--gutter) ");
    let order = 0;
    this.spots = new Map();
    columns.forEach((column, c) => {
      const stack = stackPlacement(column.panes.map((pane) => pane.weight), g);
      column.panes.forEach((pane, r) => {
        order += 2;
        this.spots.set(pane, { track: c * 2 + 1, order, ...stack[r] });
      });
    });
    for (const pane of this.panes) {
      const spot = this.spots.get(pane);
      // The maximized pane: CSS lays it over the whole row (.is-maximized).
      Object.assign(pane.el.style, this.maximized === pane
        ? { gridColumn: "auto", top: "", height: "", order: String(spot.order) }
        : { gridColumn: String(spot.track), top: spot.top, height: spot.height, order: String(spot.order) });
    }
    for (const gutter of this.gutters || []) gutter.place();
  }

  // A gutter: between columns c and c + 1 (`r` undefined: vertical, resizes
  // their widths), or between panes r - 1 and r of column c (horizontal,
  // resizes their heights). Mouse, arrow keys (Shift for bigger steps), Enter
  // and double-click (make equal) as before.
  gutter(c, r) {
    const across = r === undefined;
    const column = this.model.columns[c];
    const a = across ? column : column.panes[r - 1];
    const b = across ? this.model.columns[c + 1] : column.panes[r];
    const panesOf = (item) => (across ? item.panes : [item]);
    const el = h("div", {
      class: `gutter${across ? "" : " is-row"}`, role: "separator", tabindex: "0",
      "aria-orientation": across ? "vertical" : "horizontal", "aria-label": "Resize panes",
      "aria-controls": [...panesOf(a), ...panesOf(b)].map((pane) => pane.id).join(" "),
      title: "Drag to resize · double-click to make equal",
    });
    el.setAttribute("aria-valuemin", "0");
    el.setAttribute("aria-valuemax", "100");
    const sync = () => el.setAttribute("aria-valuenow", String(Math.round((a.weight / (a.weight + b.weight)) * 100)));
    const place = () => {
      const g = this.gutterPx();
      if (across) {
        el.style.gridColumn = String(c * 2 + 2);
        el.style.order = String(this.spots.get(column.panes.at(-1)).order + 1);
      } else {
        const spot = this.spots.get(b);
        Object.assign(el.style, { gridColumn: String(spot.track), top: `calc(${spot.top} - ${g}px)`, order: String(spot.order - 1) });
      }
      sync();
    };
    // The two sides' sizes in px, and the least each may have.
    const size = (item) => {
      const rect = panesOf(item)[0].el.getBoundingClientRect();
      return across ? rect.width : rect.height;
    };
    const least = () => (across ? parseFloat(getComputedStyle(column.panes[0].el).minWidth) || 0 : MIN_HEIGHT);
    const resizeBy = (delta) => {
      const sa = size(a);
      const total = sa + size(b);
      const min = Math.min(least(), total / 2);
      const next = Math.min(Math.max(sa + delta, min), total - min);
      const weight = a.weight + b.weight;
      a.weight = (weight * next) / total;
      b.weight = weight - a.weight;
      this.place();
    };
    const equal = () => {
      a.weight = b.weight = (a.weight + b.weight) / 2;
      this.place();
      this.emitLayout();
    };

    el.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      el.setPointerCapture(event.pointerId);
      el.classList.add("is-dragging");
      document.body.classList.add("is-resizing");
      document.body.classList.toggle("is-resizing-rows", !across);
      let last = across ? event.clientX : event.clientY;
      const move = (moveEvent) => {
        const at = across ? moveEvent.clientX : moveEvent.clientY;
        resizeBy(at - last);
        last = at;
      };
      const end = () => {
        el.removeEventListener("pointermove", move);
        el.classList.remove("is-dragging");
        document.body.classList.remove("is-resizing", "is-resizing-rows");
        this.emitLayout();
      };
      el.addEventListener("pointermove", move);
      el.addEventListener("pointerup", end, { once: true });
      el.addEventListener("pointercancel", end, { once: true });
    });
    el.addEventListener("dblclick", equal);
    el.addEventListener("keydown", (event) => {
      const step = event.shiftKey ? KEY_STEP * 4 : KEY_STEP;
      const back = across ? "ArrowLeft" : "ArrowUp";
      const forth = across ? "ArrowRight" : "ArrowDown";
      if (event.key === back) resizeBy(-step);
      else if (event.key === forth) resizeBy(step);
      else if (event.key === "Enter") {
        equal();
        event.preventDefault();
        return;
      } else return;
      event.preventDefault();
      this.emitLayout();
    });
    return { el, place };
  }

  // --- a document moved here from another window (windows.js) ---

  // Show a document another window is handing over: where it was dropped
  // (`plan`, from dropPlan()), else in a blank pane, else beside the active one.
  // Already open here: its pane is focused. `scroll`: where its pane was.
  async receiveDocument({ kind, id, state = null }, plan = null, scroll = null) {
    const has = () => getKind(kind)?.exists?.(id, this.store) ?? Boolean(this.store.getDoc(kind, id));
    if (!getKind(kind)?.mount) return { ok: false, reason: "it can't be shown here" };
    if (!has()) await this.store.refreshDocuments?.({ remote: true }).catch(() => {});
    if (!has()) return { ok: false, reason: "it isn't in this window's list yet" };
    const key = docKey(kind, id);
    const shown = this.paneShowing(key);
    if (shown) {
      if (this.maximized && this.maximized !== shown) this.setMaximized(null);
      this.setActive(shown);
      return { ok: true, existing: true };
    }
    const from = this.activePane || this.panes[0] || null;
    const current = from?.tabKey ? this.tab(from.tabKey) : null;
    if (!this.tab(key)) {
      const at = current ? this.tabs.indexOf(current) + 1 : this.tabs.length;
      this.tabs.splice(at, 0, { key, kind, id, ...(state && typeof state === "object" ? { state } : {}) });
    }
    const usedUp = (pane) => {
      const was = pane.tabKey ? this.tab(pane.tabKey) : null;
      if (was && this.isTransient(was) && was.key !== key) this.tabs.splice(this.tabs.indexOf(was), 1);
    };
    let pane;
    if (plan && this.panes.includes(plan.target) && (plan.action === "beside" || plan.action === "stack")) {
      pane = this.addPane(plan.action === "stack" ? { stack: plan.target, side: plan.zone } : { beside: plan.target, side: plan.zone, share: true });
    } else if (plan && this.panes.includes(plan.target) && plan.action === "show") {
      pane = plan.target;
      usedUp(pane);
    } else if (from && (!current || this.isTransient(current))) {
      pane = from;
      usedUp(pane);
    } else {
      pane = this.addPane(from ? { beside: from } : {});
    }
    this.show(pane, key);
    if (scroll) this.restoreScroll(pane, key, scroll);
    return { ok: true, existing: false };
  }

  // A moved pane's scroll, put back once its view has drawn enough to reach it
  // (views draw after loading; tried each frame for up to 3 s).
  restoreScroll(pane, key, [top, left]) {
    const until = performance.now() + 3000;
    const step = () => {
      if (pane.tabKey !== key || !this.panes.includes(pane)) return;
      pane.scroll.scrollTop = top;
      pane.scroll.scrollLeft = left;
      if (Math.abs(pane.scroll.scrollTop - top) > 1 && performance.now() < until) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  // --- Tab in reading order ---

  // Inside a pane, Tab and Shift+Tab are the browser's own. Between panes and
  // gutters the app keeps reading order (column by column, top to bottom),
  // though the panes sit in the page in the order they were opened (layout()):
  // CSS reading-flow lost its order now and then in Edge 158 (§23, P2). Going
  // into a pane backwards, or out of the row, the browser's own Tab starts from
  // an invisible mark (a pane's end, the row's start or end), so it lands where
  // it would by itself: on editable text, an embed or a scroller alike.
  onPaneTab(event) {
    if (event.key !== "Tab" || event.ctrlKey || event.altKey || event.metaKey || event.defaultPrevented) return;
    const active = document.activeElement;
    const items = this.readingItems();
    const at = items.findIndex((item) => item.el.contains(active));
    if (at < 0) return;
    const item = items[at];
    if (event.shiftKey) {
      // Back inside a pane: the browser's own, unless this is the pane's first stop.
      if (!item.gutter && active !== this.firstStop(item.pane)) return;
      this.tabTo(items[at - 1] || null, -1, event);
    } else if (item.gutter) {
      this.tabTo(items[at + 1] || null, 1, event);
    } else {
      // Forward inside a pane: the browser's own. If that leaves the pane for
      // somewhere reading order doesn't go, onTabLanded() puts it right.
      this.tabbing = { from: item, next: items[at + 1] || null, until: performance.now() + 500 };
    }
  }

  // Tab to `item` in reading order: a gutter is focused; a pane forwards at its
  // first stop, backwards at its last (the browser's own Shift+Tab from the
  // pane's end mark); none: out of the row (the browser's own Tab from the row's
  // start or end mark).
  tabTo(item, dir, event) {
    if (item?.gutter) {
      event.preventDefault();
      item.el.focus();
    } else if (item && dir > 0) {
      const first = this.firstStop(item.pane);
      if (first) {
        event.preventDefault();
        first.focus();
      }
    } else {
      (item ? item.pane.tabEnd : dir > 0 ? this.tabMarks.end : this.tabMarks.start).focus({ preventScroll: true });
    }
  }

  // Focus arriving in the row by the browser's own Tab: from outside, it goes to
  // the first pane in reading order; out of a pane, to the next in reading order
  // (or out of the row, after the last). Caught before the pane hears it, so the
  // pane passed through doesn't become active.
  onTabLanded(event) {
    const tabbing = this.tabbing;
    this.tabbing = null;
    const target = event.target;
    if (target.classList?.contains("pane-tab-mark")) return;
    const fromOutside = event.relatedTarget && !this.panesEl.contains(event.relatedTarget) && this.lastTab && performance.now() - this.lastTab.at < 500;
    let next;
    if (tabbing && performance.now() < tabbing.until && !tabbing.from.el.contains(target)) {
      next = tabbing.next;
      if (next?.el.contains(target)) return;   // the browser went where reading order goes
    } else if (fromOutside && this.lastTab.dir > 0) {
      next = this.readingItems()[0];
      if (!next || next.el.contains(target)) return;
    } else {
      return;
    }
    event.stopPropagation();
    if (next?.gutter) next.el.focus();
    else if (next) this.firstStop(next.pane)?.focus({ preventScroll: true });
    else this.leaveRow();
  }

  // Past the last pane in reading order, when that pane isn't the last in the
  // page: on to what follows the row, if anything there takes focus.
  leaveRow() {
    const after = [...document.querySelectorAll("button, a[href], input, select, textarea, [tabindex]")].find((el) =>
      !this.panesEl.contains(el) && (this.panesEl.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)
      && el.tabIndex >= 0 && !el.disabled && el.checkVisibility());
    if (after) after.focus();
    else document.activeElement?.blur();
  }

  // A pane's first Tab stop: the first button in its bar (its title isn't one).
  firstStop(pane) {
    return [...pane.bar.querySelectorAll("button, a[href], [tabindex]")]
      .find((el) => el.tabIndex >= 0 && !el.disabled && el.checkVisibility()) || null;
  }

  // The panes and gutters in reading order (their CSS `order`, see place()).
  readingItems() {
    const gutters = new Set((this.gutters || []).map((gutter) => gutter.el));
    return [...this.panes.map((pane) => pane.el), ...gutters]
      .filter((el) => el.checkVisibility({ visibilityProperty: true }))
      .sort((a, b) => Number(a.style.order) - Number(b.style.order))
      .map((el) => (gutters.has(el) ? { el, gutter: true } : { el, pane: this.panes.find((pane) => pane.el === el) }));
  }

  // --- saving and restoring the layout (see persist.js) ---

  // v: 2. Columns of panes with their widths and heights; the active and the
  // maximized pane as [column, row].
  serialize() {
    const round = (weight) => Math.round(weight * 1000) / 1000;
    return {
      tabs: this.tabs.filter((tab) => !this.isTransient(tab))
        .map(({ kind, id, state }) => (state ? { kind, id, state } : { kind, id })),
      recent: this.recent.map((key) => { const i = key.indexOf(":"); return { kind: key.slice(0, i), id: key.slice(i + 1) }; }),
      columns: this.model.columns.map((column) => ({
        weight: round(column.weight),
        panes: column.panes.map((pane) => ({ key: pane.tabKey, weight: round(pane.weight) })),
      })),
      active: this.placeOf(this.activePane),
      maximized: this.maximized ? this.placeOf(this.maximized) : null,
    };
  }

  // Rebuild tabs and panes from a saved layout (v: 2; persist.js turns a v: 1
  // layout into one), keeping only documents that still exist (`exists(kind,
  // id)`). Returns false if nothing could be restored.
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

    const weight = (value) => (Number(value) > 0 && Number(value) < 100 ? Number(value) : 1);
    let columns = (Array.isArray(state.columns) ? state.columns : [])
      .map((column) => ({
        weight: weight(column?.weight),
        panes: (Array.isArray(column?.panes) ? column.panes : []).filter((pane) => pane && this.tab(pane.key)),
      }))
      .filter((column) => column.panes.length);
    if (!columns.length) columns = [{ weight: 1, panes: [{ key: tabs[0].key, weight: 1 }] }];
    const keys = new Map();
    this.model.columns = columns.map((column) => ({
      weight: column.weight,
      panes: column.panes.map((saved) => {
        const pane = this.createPane();
        pane.weight = weight(saved.weight);
        keys.set(pane, saved.key);
        return pane;
      }),
    }));
    this.layout();
    for (const pane of this.panes) this.show(pane, keys.get(pane));
    const at = (spot) => (Array.isArray(spot) ? this.model.columns[spot[0]]?.panes[spot[1]] : null) || null;
    this.setActive(at(state.active) || this.panes[0], { force: true });
    if (at(state.maximized)) this.setMaximized(at(state.maximized));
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
      event.dataTransfer.setData(TAB_DRAG_TYPE, JSON.stringify({ window: this.windows?.id || null, key }));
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
