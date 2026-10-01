// The document sidebar: live search, the grouped document list and quick-create.
// The list is one tab stop; arrow keys move within it (roving tabindex).
import { h, icon, fold } from "./dom.js";
import { allKinds, getKind } from "./kinds/index.js";
import { docKey } from "./store.js";

export class Sidebar {
  constructor({ store, workspace, root }) {
    this.store = store;
    this.workspace = workspace;
    this.root = root;
    this.list = root.querySelector("#doc-list");
    this.search = root.querySelector("#doc-search");
    this.quickCreate = root.querySelector("#quick-create");
    this.toggleButton = document.getElementById("toggle-sidebar");
    this.query = "";
    this.focusKey = null;

    this.search.addEventListener("input", () => {
      this.query = this.search.value;
      this.render();
    });
    this.search.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        this.items()[0]?.focus();
      } else if (event.key === "Enter") {
        const first = this.items()[0];
        if (first) this.openItem(first, event.ctrlKey || event.metaKey);
      } else if (event.key === "Escape" && this.search.value) {
        event.preventDefault();
        this.search.value = "";
        this.query = "";
        this.render();
      }
    });
    this.list.addEventListener("keydown", (event) => this.onListKey(event));
    this.list.addEventListener("focusin", (event) => {
      const item = event.target.closest(".doc-item");
      if (item) this.setRoving(item);
    });
    this.list.addEventListener("click", (event) => {
      const item = event.target.closest(".doc-item");
      if (item) this.openItem(item, event.ctrlKey || event.metaKey);
    });
    // Middle-click opens beside. Suppress the browser's autoscroll on mousedown.
    this.list.addEventListener("mousedown", (event) => {
      if (event.button === 1 && event.target.closest(".doc-item")) event.preventDefault();
    });
    this.list.addEventListener("auxclick", (event) => {
      const item = event.target.closest(".doc-item");
      if (item && event.button === 1) {
        event.preventDefault();
        this.openItem(item, true);
      }
    });
    this.toggleButton.addEventListener("click", () => this.setCollapsed(!this.collapsed));

    store.addEventListener("documents", () => this.render());
    this.renderQuickCreate();
    this.render();
  }

  get collapsed() {
    return document.body.classList.contains("sidebar-collapsed");
  }

  setCollapsed(collapsed) {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    this.root.inert = collapsed;
    this.toggleButton.setAttribute("aria-expanded", String(!collapsed));
    this.toggleButton.setAttribute("aria-label", collapsed ? "Show sidebar" : "Hide sidebar");
    this.workspace.emitLayout();
  }

  items() {
    return [...this.list.querySelectorAll(".doc-item")];
  }

  openItem(item, beside) {
    this.workspace.open(item.dataset.kind, item.dataset.id, { beside });
  }

  onListKey(event) {
    const items = this.items();
    const index = items.indexOf(document.activeElement);
    if (index < 0) return;
    let next = null;
    switch (event.key) {
      case "ArrowDown": next = items[Math.min(index + 1, items.length - 1)]; break;
      case "ArrowUp":
        if (index === 0) { event.preventDefault(); this.search.focus(); return; }
        next = items[index - 1];
        break;
      case "Home": next = items[0]; break;
      case "End": next = items.at(-1); break;
      case "Enter":
        if (event.ctrlKey || event.metaKey) {
          event.preventDefault();
          this.openItem(items[index], true);
        }
        return;
      default: return;
    }
    event.preventDefault();
    this.setRoving(next);
    next.focus();
  }

  setRoving(target) {
    for (const item of this.items()) item.tabIndex = item === target ? 0 : -1;
    this.focusKey = target ? docKey(target.dataset.kind, target.dataset.id) : null;
  }

  matches(doc) {
    const needle = fold(this.query.trim());
    if (!needle) return true;
    const type = doc.kind === "card" ? this.store.cardType(doc.type) : null;
    return [doc.title, ...(doc.aliases || []), type?.name].some((text) => fold(text).includes(needle));
  }

  render() {
    const activeKey = this.workspace.activeKey();
    const shown = this.workspace.shownKeys();
    const docs = [...this.store.documents.values()].filter((doc) => this.matches(doc));
    const groups = [];

    // Kinds in registration order: cards first, later kinds after.
    for (const kind of allKinds()) {
      if (!kind.listed || kind.placeholder) continue;
      const ofKind = docs
        .filter((doc) => doc.kind === kind.name)
        .sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base" }));
      if (!ofKind.length && this.query) continue;
      groups.push(h("section", { class: "doc-group", "aria-label": kind.label },
        h("h2", { class: "doc-group-head" }, kind.label, h("span", { class: "count" }, ofKind.length)),
        ofKind.length
          ? h("ul", { class: "doc-items", role: "list" }, ofKind.map((doc) => h("li", {}, this.item(doc, kind, activeKey, shown))))
          : h("p", { class: "doc-empty" }, `No ${kind.label.toLowerCase()} yet.`)));
    }

    if (!groups.length) {
      groups.push(h("p", { class: "doc-empty" }, `Nothing matches “${this.query.trim()}”.`));
    }
    const hadFocus = this.list.contains(document.activeElement);
    this.list.replaceChildren(...groups);

    const items = this.items();
    const keep = items.find((item) => docKey(item.dataset.kind, item.dataset.id) === this.focusKey)
      || items.find((item) => item.getAttribute("aria-current") === "true")
      || items[0];
    this.setRoving(keep || null);
    // Re-rendering replaces the buttons; put keyboard focus back where it was.
    if (hadFocus) keep?.focus({ preventScroll: true });
  }

  item(doc, kind, activeKey, shown) {
    const key = docKey(doc.kind, doc.id);
    const thumb = doc.thumb
      ? h("img", { class: "doc-thumb", src: doc.thumb, alt: "", width: 24, height: 30, loading: "lazy", decoding: "async" })
      : h("span", { class: "doc-thumb is-icon", style: { "--tone": kind.docTone?.(doc, this.store) || "" } },
          kind.docIcon?.(doc, this.store) || icon(kind.icon, "icon small"));
    const classes = ["doc-item"];
    if (shown.has(key) && key !== activeKey) classes.push("is-shown");
    return h("button", {
      type: "button",
      class: classes.join(" "),
      dataset: { kind: doc.kind, id: doc.id },
      "aria-current": key === activeKey ? "true" : null,
      title: `${doc.title}\nCtrl-click or middle-click to open beside`,
      tabindex: "-1",
    }, thumb, h("span", { class: "doc-title" }, doc.title));
  }

  renderQuickCreate() {
    const buttons = allKinds().filter((kind) => kind.listed).map((kind) => {
      const ready = typeof kind.create === "function";
      const label = ready ? `New ${kind.singular.toLowerCase()}` : `New ${kind.singular.toLowerCase()} (coming later)`;
      const button = h("button", {
        type: "button", class: "icon-button", "aria-label": label, title: label,
        disabled: !ready, "aria-haspopup": kind.name === "card" ? "menu" : null, "aria-expanded": kind.name === "card" ? "false" : null,
      }, icon(kind.icon));
      if (ready) button.addEventListener("click", () => getKind(kind.name).create(this.workspace.ctx, button));
      return button;
    });
    this.quickCreate.replaceChildren(...buttons);
  }
}
