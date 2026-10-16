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
import { h, icon, iconButton, uid, announce } from "./dom.js";
import { getKind } from "./kinds/index.js";
import { closeMenu, isMenuOpenFor, openMenu } from "./menu.js";
import { docKey } from "./store.js";

const tabDomId = (key) => `tab-${key.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
const KEY_STEP = 32;  // px a focused gutter moves per arrow press
const RECENT = 12;    // documents remembered for search's empty state (it shows 8)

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
    return pane;
  }

  // Show the pane's document again in a new pane beside it.
  split(pane) {
    if (!pane?.tabKey) return;
    const copy = this.addPane(this.panes.indexOf(pane) + 1);
    this.show(copy, pane.tabKey);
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

  addPane(index = this.panes.length) {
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
    pane.el.addEventListener("pointerdown", () => this.setActive(pane));
    pane.el.addEventListener("focusin", () => this.setActive(pane));

    this.panes.splice(index, 0, pane);
    // New panes share the width equally with the others.
    for (const other of this.panes) other.weight = 1;
    this.layout();
    return pane;
  }

  removePane(pane) {
    if (this.maximized === pane) this.setMaximized(null);
    pane.view?.destroy();
    pane.el.remove();
    const index = this.panes.indexOf(pane);
    this.panes.splice(index, 1);
    if (this.activePane === pane) {
      this.activePane = null;
      this.setActive(this.panes[Math.max(0, index - 1)] || null, { force: true });
    }
    this.layout();
  }

  paneMenu(pane) {
    const tab = pane.tabKey ? this.tab(pane.tabKey) : null;
    const kind = tab ? getKind(tab.kind) : null;
    const kindItems = kind?.menuItems?.(tab.id, { ...this.ctx, pane }) || [];
    return [
      { label: "Open in split", icon: "columns", disabled: !tab || tab.kind === "newtab", onSelect: () => this.split(pane) },
      ...kindItems,
    ];
  }

  renderPaneBar(pane) {
    const tab = pane.tabKey ? this.tab(pane.tabKey) : null;
    if (!tab) {
      pane.title.replaceChildren();
      return;
    }
    pane.title.replaceChildren(this.tabIcon(tab), h("span", { class: "pane-title-text" }, this.tabTitle(tab)));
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

  // Rebuild the pane row: panes in order with a draggable gutter between each pair.
  layout() {
    const children = [];
    this.panes.forEach((pane, index) => {
      pane.el.style.setProperty("--weight", pane.weight);
      if (index > 0) children.push(this.gutter(this.panes[index - 1], pane));
      children.push(pane.el);
    });
    this.panesEl.replaceChildren(...children);
    this.panesEl.classList.toggle("is-split", this.panes.length > 1);
    this.emitLayout();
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
      button.addEventListener("click", () => this.activateTab(tab.key));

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
      default: return;
    }
    event.preventDefault();
    for (const button of buttons) button.tabIndex = button === target ? 0 : -1;
    target.focus();
  }

  // Drag a tab along the bar to reorder it.
  enableTabDragging() {
    let dragged = null;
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
      dragged = tab.dataset.key;
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", this.tabTitle(this.tab(dragged)));
      tab.classList.add("is-dragging");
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
      if (!spot) return;
      const moving = this.tab(dragged);
      this.tabs.splice(this.tabs.indexOf(moving), 1);
      const at = this.tabs.findIndex((tab) => tab.key === spot.target.dataset.key) + (spot.after ? 1 : 0);
      this.tabs.splice(at, 0, moving);
      this.renderTabs();
      this.changed();
    });
    this.tabsEl.addEventListener("dragend", () => {
      dragged = null;
      clearMarks();
      this.tabsEl.querySelector(".is-dragging")?.classList.remove("is-dragging");
    });
  }
}
