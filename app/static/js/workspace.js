// Tabs and panes.
//
// A tab is an open document. A pane shows one tab. The active pane's tab is the
// selected tab; other tabs are either shown in another pane or waiting in the
// tab bar. Opening a document that is already shown focuses its pane instead of
// opening it twice.
//
// Emits "change" whenever the open/shown/active set changes.
import { h, icon, uid } from "./dom.js";
import { getKind } from "./kinds/index.js";
import { docKey } from "./store.js";

const tabDomId = (key) => `tab-${key.replace(/[^a-zA-Z0-9_-]/g, "-")}`;

export class Workspace extends EventTarget {
  constructor({ store, tabsEl, panesEl, newTabButton, notify }) {
    super();
    this.store = store;
    this.tabsEl = tabsEl;
    this.panesEl = panesEl;
    this.tabs = [];      // [{ key, kind, id }]
    this.panes = [];     // [{ id, el, scroll, body, tabKey, view, weight }]
    this.activePane = null;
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
    store.addEventListener("documents", () => this.renderTabs());
    store.addEventListener("card-removed", (event) => this.closeTab(docKey("card", event.detail.id)));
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
    return getKind(tab.kind)?.title?.() || "Untitled";
  }

  changed() {
    this.dispatchEvent(new CustomEvent("change"));
  }

  emitLayout() {
    this.dispatchEvent(new CustomEvent("layout"));
  }

  // --- opening and closing ---

  open(kind, id, { beside = false, focus = false } = {}) {
    const key = docKey(kind, id);
    const existing = this.paneShowing(key);
    if (existing) {
      this.setActive(existing);
      existing.view?.focus?.();
      return existing;
    }

    const pane = this.activePane || this.panes[0] || this.addPane();
    const current = pane.tabKey ? this.tab(pane.tabKey) : null;
    if (!this.tab(key)) {
      const at = current ? this.tabs.indexOf(current) + 1 : this.tabs.length;
      this.tabs.splice(at, 0, { key, kind, id });
    }
    // A blank "new tab" is used up by whatever it opens.
    if (current?.kind === "newtab") this.tabs.splice(this.tabs.indexOf(current), 1);
    this.show(pane, key, { focus });
    return pane;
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
    pane.view = kind?.mount
      ? kind.mount(pane.body, tab.id, { ...this.ctx, pane })
      : { destroy() {} };

    this.setActive(pane, { force: true });
    if (focus) pane.view.focus?.();
  }

  closeTab(key, { restoreFocus = false } = {}) {
    const index = this.tabs.findIndex((tab) => tab.key === key);
    if (index < 0) return;
    const pane = this.paneShowing(key);
    this.tabs.splice(index, 1);

    if (pane) {
      const shown = this.shownKeys();
      // Prefer the neighbour to the right, then to the left, that isn't already shown.
      const next = [...this.tabs.slice(index), ...this.tabs.slice(0, index).reverse()]
        .find((tab) => !shown.has(tab.key));
      if (next) this.show(pane, next.key);
      else if (this.panes.length > 1) this.removePane(pane);
      else this.newTab();
    }
    this.renderTabs();
    this.changed();
    if (restoreFocus) this.tabsEl.querySelector('[role="tab"][aria-selected="true"]')?.focus();
  }

  activateTab(key) {
    const pane = this.paneShowing(key);
    if (pane) {
      this.setActive(pane);
      return;
    }
    const tab = this.tab(key);
    if (tab) this.show(this.activePane || this.panes[0] || this.addPane(), key);
  }

  // --- panes ---

  addPane(index = this.panes.length) {
    const id = uid("pane-");
    const el = h("section", { class: "pane", id });
    // The scroller is the tab panel: focusable, so arrow keys and Page Up/Down scroll it.
    const scroll = h("div", { class: "pane-scroll", id: `${id}-panel`, role: "tabpanel", tabindex: "0" });
    const body = h("div", { class: "pane-body" });
    scroll.append(body);
    el.append(scroll);
    const pane = { id, el, scroll, body, tabKey: null, view: null, weight: 1 };
    el.addEventListener("pointerdown", () => this.setActive(pane));
    el.addEventListener("focusin", () => this.setActive(pane));

    const before = this.panes[index]?.el || null;
    this.panesEl.insertBefore(el, before);
    this.panes.splice(index, 0, pane);
    return pane;
  }

  removePane(pane) {
    pane.view?.destroy();
    pane.el.remove();
    const index = this.panes.indexOf(pane);
    this.panes.splice(index, 1);
    if (this.activePane === pane) {
      this.activePane = null;
      this.setActive(this.panes[Math.max(0, index - 1)] || null, { force: true });
    }
    this.emitLayout();
  }

  setActive(pane, { force = false } = {}) {
    if (this.activePane === pane && !force) return;
    this.activePane = pane;
    for (const other of this.panes) other.el.classList.toggle("is-active", other === pane);
    this.renderTabs();
    this.changed();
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
      const kind = getKind(tab.kind);
      const doc = this.store.getDoc(tab.kind, tab.id);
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
      },
        h("span", { class: "tab-icon", style: { "--tone": doc ? kind?.docTone?.(doc, this.store) || "" : "" } },
          doc && kind?.docIcon ? kind.docIcon(doc, this.store) : icon(kind?.icon || "file", "icon small")),
        h("span", { class: "tab-title" }, title));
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
      return h("div", { class: classes.join(" "), role: "presentation", dataset: { key: tab.key } }, button, close);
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
}
