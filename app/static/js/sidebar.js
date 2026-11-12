// The document sidebar: live search, filter/sort, the grouped document list with
// folders, and quick-create.
//
// Keyboard: the list is one tab stop and arrow keys move within it (roving
// tabindex). On a folder, Right/Left expand/collapse, F2 renames and the Menu key
// (or Shift+F10) opens its actions. On a document, Ctrl+Enter opens it beside.
// Folders are shared by every kind: a card or a saved document (relation tree…)
// is filed by dragging it onto a folder, or with "Move to folder…" in its pane
// menu. Each kind's group shows the folders that hold something of that kind;
// the Cards group also shows empty ones, so there's somewhere to drop.
//
// Tags: the filter menu filters cards by tag (any or all of those chosen), and
// clicking a tag chip anywhere calls filterByTag. Tags compare ignoring case and
// accents (tags.js), so the filter keeps whichever spelling was chosen.
//
// Only the rows in view are in the page (virtuallist.js): a world of 2,000 cards
// redraws as fast as one of 20. Every row still has its place in `order`, the
// list in reading order, which is what the keyboard moves through; the row with
// the tab stop and a row being dragged stay in the page wherever the list is
// scrolled to, so neither the focus nor the drag is ever dropped.
//
// Emits "change" when something worth remembering changes (collapsed, sort,
// filters, closed folders); persist.js saves it.
import { api, urls } from "./api.js";
import { confirmDialog } from "./dialogs.js";
import { announce, fold, h, icon } from "./dom.js";
import { undoMove } from "./folders.js";
import { allKinds, getKind } from "./kinds/index.js";
import { openMenu } from "./menu.js";
import { registerContextMenu } from "./contextmenu.js";
import { docKey } from "./store.js";
import { tagGroups, tagKey } from "./tags.js";
import { openTagManager } from "./tagmanager.js";
import { VirtualList } from "./virtuallist.js";

// Documents dragged from the list: onto a folder here, or a card onto a canvas.
export const DRAG_TYPE = "application/x-worldbuilder-doc";
const SORTS = { title: "Title A–Z", updated: "Recently updated", type: "Type" };
const VISIBILITY = { all: "All cards", visible: "Visible only", hidden: "Hidden only" };
const TAG_MODES = { any: "Any of these tags", all: "All of these tags" };

export class Sidebar extends EventTarget {
  constructor({ store, workspace, root, notify }) {
    super();
    this.buttons = new Map();  // key → its item button, for the rows in the page now
    this.order = [];           // every row in reading order: { el, folder } for a folder head, { key, doc, kind, section, index } for a document
    this.orderIndex = new Map();  // document key → its place in order
    this.roving = null;        // the row that takes Tab
    this.draggingKey = null;   // the document being dragged
    this.store = store;
    this.workspace = workspace;
    this.root = root;
    this.notify = notify;
    this.list = root.querySelector("#doc-list");
    this.search = root.querySelector("#doc-search");
    this.quickCreate = root.querySelector("#quick-create");
    this.filterButton = root.querySelector("#doc-filter");
    this.folderButton = root.querySelector("#new-folder");
    this.toggleButton = document.getElementById("toggle-sidebar");
    this.query = "";
    this.focusKey = null;
    this.sort = "title";
    this.visibility = "all";
    this.types = [];              // empty = every type
    this.tags = [];               // tag spellings; empty = no tag filter
    this.tagMode = "any";         // "any" or "all" of this.tags
    this.closedFolders = new Set();
    this.renaming = null;         // folder id being renamed

    this.search.addEventListener("input", () => {
      this.query = this.search.value;
      this.render();
    });
    this.search.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        this.focusEntry(this.order[0]);
      } else if (event.key === "Enter") {
        const first = this.order.find((entry) => entry.doc);
        if (first) this.workspace.open(first.doc.kind, first.doc.id, { beside: event.ctrlKey || event.metaKey });
      } else if (event.key === "Escape" && this.search.value) {
        event.preventDefault();
        this.search.value = "";
        this.query = "";
        this.render();
      }
    });

    this.list.addEventListener("keydown", (event) => this.onListKey(event));
    this.virtual = new VirtualList(this.list);
    this.list.addEventListener("focusin", (event) => {
      const item = event.target.closest(".doc-item, .folder-head");
      if (item) this.setRoving(this.entryOf(item));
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
    this.enableDragging();
    // Right-click a row: the same menu as the Menu key there; a folder, the folder's.
    registerContextMenu(this.list, (target) => {
      const item = target.closest(".doc-item");
      if (item) return { target: item, focus: item, open: (options) => this.docMenu(item, options) };
      const head = target.closest(".folder-head") || target.closest(".folder-more")?.parentElement?.querySelector(".folder-head");
      const folder = head && this.store.world.folders.find((f) => f.id === head.dataset.folder);
      if (folder) return { target: head, focus: head, open: (options) => this.folderMenu(folder, head, options) };
      return null;
    });

    this.toggleButton.addEventListener("click", () => this.setCollapsed(!this.collapsed));
    this.filterButton.addEventListener("click", () => this.openFilterMenu());
    this.folderButton.addEventListener("click", () => this.createFolder());

    store.addEventListener("documents", () => this.render());
    store.addEventListener("world", () => this.render());
    this.renderQuickCreate();
    this.render();
  }

  changed() {
    this.dispatchEvent(new CustomEvent("change"));
  }

  // --- remembered state ---

  serialize() {
    return {
      collapsed: this.collapsed,
      sort: this.sort,
      visibility: this.visibility,
      types: this.types,
      tags: this.tags,
      tagMode: this.tagMode,
      closedFolders: [...this.closedFolders],
    };
  }

  restore(state) {
    if (!state) return;
    if (state.sort in SORTS) this.sort = state.sort;
    if (state.visibility in VISIBILITY) this.visibility = state.visibility;
    const known = new Set((this.store.world?.card_types || []).map((t) => t.id));
    this.types = (state.types || []).filter((id) => known.has(id));
    // Tags no card has any more stay in the filter (shown with 0) until cleared.
    this.tags = Array.isArray(state.tags) ? state.tags.filter((tag) => typeof tag === "string") : [];
    if (state.tagMode in TAG_MODES) this.tagMode = state.tagMode;
    this.closedFolders = new Set(state.closedFolders || []);
    if (state.collapsed) this.setCollapsed(true, { silent: true });
    this.render();
  }

  get collapsed() {
    return document.body.classList.contains("sidebar-collapsed");
  }

  setCollapsed(collapsed, { silent = false } = {}) {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    this.root.inert = collapsed;
    this.toggleButton.setAttribute("aria-expanded", String(!collapsed));
    this.toggleButton.setAttribute("aria-label", collapsed ? "Show sidebar" : "Hide sidebar");
    this.workspace.emitLayout();
    if (!silent) this.changed();
  }

  // --- filtering and sorting ---

  get filtered() {
    return this.visibility !== "all" || this.types.length > 0 || this.tags.length > 0;
  }

  // The current filter and search text as a saved filter's spec (app/filters.py).
  spec() {
    return { query: this.query.trim(), types: [...this.types], tags: [...this.tags], tag_mode: this.tagMode, visibility: this.visibility };
  }

  clearFilters() {
    this.visibility = "all";
    this.types = [];
    this.tags = [];
  }

  matches(doc) {
    if (doc.kind === "card") {
      if (this.types.length && !this.types.includes(doc.type)) return false;
      if (this.visibility === "visible" && doc.visible === false) return false;
      if (this.visibility === "hidden" && doc.visible !== false) return false;
      if (this.tags.length) {
        const has = new Set((doc.tags || []).map(tagKey));
        const wanted = this.tags.map(tagKey);
        if (this.tagMode === "all" ? !wanted.every((key) => has.has(key)) : !wanted.some((key) => has.has(key))) return false;
      }
    } else if (this.tags.length) {
      return false;  // only cards have tags
    }
    const needle = fold(this.query.trim());
    if (!needle) return true;
    const type = doc.kind === "card" ? this.store.cardType(doc.type) : null;
    return [doc.title, ...(doc.aliases || []), ...(doc.tags || []), type?.name].some((text) => fold(text).includes(needle));
  }

  // A tag chip was clicked: show cards with that tag, or (add) add it to the tags
  // already filtered on.
  filterByTag(tag, { add = false } = {}) {
    const key = tagKey(tag);
    const has = this.tags.some((t) => tagKey(t) === key);
    if (add) {
      if (!has) this.tags = [...this.tags, tag];
    } else {
      this.tags = [tag];
    }
    if (this.collapsed) this.setCollapsed(false, { silent: true });
    this.render();
    this.changed();
    const count = [...this.store.documents.values()].filter((doc) => this.matches(doc)).length;
    const names = this.tags.join(this.tagMode === "all" ? " and " : " or ");
    announce(`Sidebar filtered to tag ${names}: ${count} ${count === 1 ? "card" : "cards"}.`);
  }

  // The tag manager renamed, merged or deleted tags: the filter follows.
  followTagChanges(changes) {
    if (!this.tags.length) return;
    const next = [];
    for (const tag of this.tags) {
      const renamed = Object.entries(changes).find(([old]) => tagKey(old) === tagKey(tag));
      const value = renamed ? renamed[1] : tag;
      if (value !== null && !next.some((t) => tagKey(t) === tagKey(value))) next.push(value);
    }
    this.tags = next;
    this.render();
    this.changed();
  }

  tagMenuItems(set) {
    const groups = tagGroups(this.store);
    const chosen = new Set(this.tags.map(tagKey));
    // Chosen tags no card has any more still show, so they can be unticked.
    const missing = this.tags.filter((tag) => !groups.some((g) => g.key === tagKey(tag)));
    const toggle = (tag) => set(() => {
      const key = tagKey(tag);
      this.tags = chosen.has(key) ? this.tags.filter((t) => tagKey(t) !== key) : [...this.tags, tag];
    });
    if (!groups.length && !missing.length) return [{ label: "No tags yet", disabled: true }];
    const cards = (n) => `${n} ${n === 1 ? "card" : "cards"}`;
    return [
      ...Object.entries(TAG_MODES).map(([value, label]) => ({
        label, checked: this.tagMode === value, keepOpen: true,
        onSelect: set(() => { this.tagMode = value; }),
      })),
      ...missing.map((tag) => ({
        label: tag, checkbox: true, checked: true, keepOpen: true, hint: "0", hintLabel: "no cards", onSelect: toggle(tag),
      })),
      ...groups.map((group) => ({
        label: group.tag, checkbox: true, checked: chosen.has(group.key), keepOpen: true,
        hint: String(group.count), hintLabel: cards(group.count), onSelect: toggle(group.tag),
      })),
    ];
  }

  compare = (a, b) => {
    const byTitle = a.title.localeCompare(b.title, undefined, { sensitivity: "base" });
    if (this.sort === "updated") return (b.updated_at || "").localeCompare(a.updated_at || "") || byTitle;
    if (this.sort === "type") {
      const typeName = (doc) => this.store.cardType(doc.type)?.name || doc.type || "";
      return typeName(a).localeCompare(typeName(b)) || byTitle;
    }
    return byTitle;
  };

  openFilterMenu() {
    const set = (apply) => () => {
      apply();
      this.render();
      this.changed();
    };
    const types = this.store.world?.card_types || [];
    const build = () => [
      { heading: "Sort by" },
      ...Object.entries(SORTS).map(([value, label]) => ({
        label, checked: this.sort === value, onSelect: set(() => { this.sort = value; }),
      })),
      { separator: true },
      { heading: "Show" },
      ...Object.entries(VISIBILITY).map(([value, label]) => ({
        label, checked: this.visibility === value, onSelect: set(() => { this.visibility = value; }),
      })),
      { separator: true },
      { heading: "Card types" },
      ...types.map((type) => ({
        label: type.name,
        checkbox: true,
        checked: this.types.includes(type.id),
        keepOpen: true,
        onSelect: set(() => {
          this.types = this.types.includes(type.id)
            ? this.types.filter((id) => id !== type.id)
            : [...this.types, type.id];
        }),
      })),
      { separator: true },
      { heading: "Tags" },
      ...this.tagMenuItems(set),
      { label: "Manage tags…", icon: "hash", onSelect: () => openTagManager(this.workspace.ctx, { sidebar: this, opener: this.filterButton }) },
      { separator: true },
      { label: "Save as filter…", icon: "filter", onSelect: () => getKind("filter")?.saveAs(this.workspace.ctx, this.spec()) },
      { label: "Clear filters", icon: "x", disabled: !this.filtered, onSelect: set(() => this.clearFilters()) },
    ];
    openMenu(this.filterButton, build(), { label: "Filter and sort", rebuild: build });
  }

  // --- folders ---

  async createFolder() {
    try {
      const folder = await api.post(`${urls.world(this.store.worldId)}/folders`, { name: "New folder" });
      this.closedFolders.delete(folder.id);
      this.renaming = folder.id;
      await this.store.refreshWorld();
      announce("Folder created. Type a name and press Enter.");
    } catch (error) {
      this.notify(`Couldn't create the folder. ${error.message}`);
    }
  }

  startRename(folderId) {
    this.renaming = folderId;
    this.render();
  }

  async finishRename(folder, name, { cancel = false } = {}) {
    this.renaming = null;
    name = name.trim();
    if (cancel || !name || name === folder.name) {
      this.render();
      this.focusFolder(folder.id);
      return;
    }
    try {
      await api.patch(`${urls.world(this.store.worldId)}/folders/${encodeURIComponent(folder.id)}`, { name });
      await this.store.refreshWorld();
    } catch (error) {
      this.notify(`Couldn't rename the folder. ${error.detail?.errors?.name || error.message}`);
      this.render();
    }
    this.focusFolder(folder.id);
  }

  async deleteFolder(folder) {
    const inside = [...this.store.documents.values()].filter((doc) => doc.folder_id === folder.id);
    const count = inside.length;
    const what = inside.every((doc) => doc.kind === "card") ? ["card", "cards"] : ["item", "items"];
    const sure = await confirmDialog({
      title: "Delete folder?",
      message: count
        ? `Delete “${folder.name}”? Its ${count} ${what[count === 1 ? 0 : 1]} will move out of the folder; nothing is deleted.`
        : `Delete the empty folder “${folder.name}”?`,
      confirmLabel: "Delete folder",
    });
    if (!sure) return;
    try {
      await api.delete(`${urls.world(this.store.worldId)}/folders/${encodeURIComponent(folder.id)}`);
      await Promise.all([this.store.refreshWorld(), this.store.refreshDocuments()]);
      await this.store.reloadCachedCards();  // their folder_id changed on the server
      announce(`Deleted folder ${folder.name}.`);
    } catch (error) {
      this.notify(`Couldn't delete the folder. ${error.message}`);
    }
  }

  folderMenu(folder, anchor, options = {}) {
    openMenu(anchor, [
      { label: "Rename", hint: "F2", onSelect: () => this.startRename(folder.id) },
      { label: "Delete folder…", icon: "trash", danger: true, onSelect: () => this.deleteFolder(folder) },
    ], { label: `Folder ${folder.name}`, ...options });
  }

  // A document's own actions (the same as its pane's ⋯ menu), from the keyboard
  // or a right-click.
  docMenu(item, options = {}) {
    const kind = getKind(item.dataset.kind);
    const ctx = { ...this.workspace.ctx, anchor: item };
    const items = kind?.menuItems?.(item.dataset.id, ctx) || [];
    if (items.length) openMenu(item, items, { label: `Actions for ${item.textContent.trim()}`, ...options });
  }

  toggleFolder(folderId, open) {
    const isOpen = !this.closedFolders.has(folderId);
    if (open === isOpen) return;
    if (isOpen) this.closedFolders.add(folderId);
    else this.closedFolders.delete(folderId);
    this.render();
    this.focusFolder(folderId);
    this.changed();
  }

  focusFolder(folderId) {
    const head = this.list.querySelector(`.folder-head[data-folder="${CSS.escape(folderId)}"]`);
    if (head) {
      this.setRoving(this.entryOf(head));
      head.focus();
    }
  }

  async moveDoc(kind, id, folderId) {
    const previous = this.store.getDoc(kind, id)?.folder_id || "";
    try {
      await this.store.moveDoc(kind, id, folderId);
      const folder = this.store.world?.folders?.find((f) => f.id === folderId);
      const text = folder ? `Moved to ${folder.name}.` : "Moved out of the folder.";
      announce(text);
      if (folderId !== previous) undoMove(this.notify, this.store, kind, id, previous, text);
    } catch (error) {
      this.notify(`Couldn't move it. ${error.message}`);
    }
  }

  // --- drag a document onto a folder (or onto its group heading to unfile it) ---

  enableDragging() {
    const target = (event) => event.target.closest("[data-drop-folder]");
    const clear = () => this.list.querySelectorAll(".is-drop-target").forEach((el) => el.classList.remove("is-drop-target"));
    this.list.addEventListener("dragstart", (event) => {
      const item = event.target.closest(".doc-item");
      if (!item) return;
      event.dataTransfer.setData(DRAG_TYPE, `${item.dataset.kind}:${item.dataset.id}`);
      event.dataTransfer.setData("text/plain", item.textContent.trim());
      event.dataTransfer.effectAllowed = "copyMove";  // move into a folder, copy onto a canvas
      item.classList.add("is-dragging");
      // The row stays in the page while it's dragged, however far the list scrolls:
      // a row taken out mid-drag would never hear the drag end.
      this.draggingKey = docKey(item.dataset.kind, item.dataset.id);
    });
    this.list.addEventListener("dragend", () => {
      clear();
      this.list.querySelector(".doc-item.is-dragging")?.classList.remove("is-dragging");
      this.draggingKey = null;
      this.virtual.refresh();
    });
    this.list.addEventListener("dragover", (event) => {
      const zone = target(event);
      if (!zone || !event.dataTransfer.types.includes(DRAG_TYPE)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      if (!zone.classList.contains("is-drop-target")) {
        clear();
        zone.classList.add("is-drop-target");
      }
    });
    this.list.addEventListener("dragleave", (event) => {
      if (!this.list.contains(event.relatedTarget)) clear();
    });
    this.list.addEventListener("drop", (event) => {
      const zone = target(event);
      const dragged = event.dataTransfer.getData(DRAG_TYPE);
      clear();
      if (!zone || !dragged) return;
      event.preventDefault();
      const split = dragged.indexOf(":");
      this.moveDoc(dragged.slice(0, split), dragged.slice(split + 1), zone.dataset.dropFolder);
    });
  }

  // --- the list ---

  // The rows in the page now (documents in view, and every folder head).
  items() {
    return [...this.list.querySelectorAll(".doc-item, .folder-head")];
  }

  openItem(item, beside) {
    this.workspace.open(item.dataset.kind, item.dataset.id, { beside });
  }

  itemKey(item) {
    return item.classList.contains("folder-head") ? `folder:${item.dataset.folder}` : docKey(item.dataset.kind, item.dataset.id);
  }

  entryKey(entry) {
    return entry.el ? `folder:${entry.folder}` : entry.key;
  }

  // A row's place in `order`, from its element.
  entryOf(item) {
    if (!item) return null;
    if (item.classList.contains("folder-head")) return this.order.find((entry) => entry.el === item) || null;
    return this.order[this.orderIndex.get(docKey(item.dataset.kind, item.dataset.id))] || null;
  }

  // A row's button (a folder's head, a document's item), if it's in the page.
  entryEl(entry) {
    return entry ? entry.el || entry.section.element(entry.index)?.firstElementChild || null : null;
  }

  // Move the keyboard to a row. A row out of view is drawn first (the tab stop
  // always is); the browser then scrolls to it as it does for any focused element.
  focusEntry(entry) {
    if (!entry) return;
    this.setRoving(entry);
    this.entryEl(entry)?.focus();
  }

  onListKey(event) {
    if (event.target.closest(".folder-rename")) return;
    const items = this.order;
    const current = event.target.closest(".doc-item, .folder-head");
    const index = current ? items.indexOf(this.entryOf(current)) : -1;
    if (index < 0) return;
    const isFolder = current.classList.contains("folder-head");
    let next = null;
    switch (event.key) {
      case "ArrowDown": next = items[Math.min(index + 1, items.length - 1)]; break;
      case "ArrowUp":
        if (index === 0) { event.preventDefault(); this.search.focus(); return; }
        next = items[index - 1];
        break;
      case "Home": next = items[0]; break;
      case "End": next = items.at(-1); break;
      case "ArrowRight":
        if (isFolder) { event.preventDefault(); this.toggleFolder(current.dataset.folder, true); }
        return;
      case "ArrowLeft":
        event.preventDefault();
        if (isFolder) this.toggleFolder(current.dataset.folder, false);
        else if (current.dataset.folderId) this.focusFolder(current.dataset.folderId);
        return;
      case "F2":
        if (isFolder) { event.preventDefault(); this.startRename(current.dataset.folder); return; }
        // Documents with a name of their own (relation trees) rename here too.
        if (getKind(current.dataset.kind)?.rename) {
          event.preventDefault();
          getKind(current.dataset.kind).rename(this.workspace.ctx, current.dataset.id);
        }
        return;
      case "ContextMenu":
      case "F10":
        if (event.key === "F10" && !event.shiftKey) return;
        event.preventDefault();
        if (isFolder) {
          const folder = this.store.world.folders.find((f) => f.id === current.dataset.folder);
          if (folder) this.folderMenu(folder, current);
        } else {
          this.docMenu(current);
        }
        return;
      case "Enter":
        if (!isFolder && (event.ctrlKey || event.metaKey)) {
          event.preventDefault();
          this.openItem(current, true);
        }
        return;
      default: return;
    }
    event.preventDefault();
    this.focusEntry(next);
  }

  // The one row that takes Tab. A document's row is kept in the page while it
  // does, wherever the list is scrolled to.
  setRoving(entry) {
    if (this.roving && this.roving !== entry) {
      const old = this.entryEl(this.roving);
      if (old) old.tabIndex = -1;
    }
    this.roving = entry || null;
    this.focusKey = entry ? this.entryKey(entry) : null;
    if (!entry) return;
    if (!entry.el && !entry.section.element(entry.index)) this.virtual.refresh();
    const el = this.entryEl(entry);
    if (el) el.tabIndex = 0;
  }

  // The rows a list keeps in the page whatever is in view: the tab stop and a
  // row being dragged.
  pinnedIn(section) {
    const pinned = [];
    for (const key of [this.focusKey, this.draggingKey]) {
      const entry = key == null ? null : this.order[this.orderIndex.get(key)];
      if (entry && entry.section === section) pinned.push(entry.index);
    }
    return pinned;
  }

  // What a row measures, so the lists know their height without drawing every
  // row: a row with a picture is taller than one with an icon. Measured from two
  // sample rows, since fonts and sizes differ between styles.
  measureRows() {
    const sample = (thumb) => h("li", {}, h("button", { type: "button", class: "doc-item", tabindex: "-1" },
      thumb ? h("img", { class: "doc-thumb", alt: "", width: 24, height: 30 }) : h("span", { class: "doc-thumb is-icon" }),
      h("span", { class: "doc-title" }, "M")));
    const probe = h("ul", { class: "doc-items", role: "list", "aria-hidden": "true", style: { position: "absolute", visibility: "hidden", left: "0", right: "0" } },
      sample(false), sample(true));
    this.list.append(probe);
    const [plain, pictured] = [...probe.children].map((li) => li.firstChild.offsetHeight);
    const gap = parseFloat(getComputedStyle(probe).rowGap) || 0;
    probe.remove();
    // Not laid out (the sidebar is hidden): the stylesheet's own sizes.
    this.rowSize = plain ? { plain, pictured, gap } : { plain: 36, pictured: 40, gap: 1 };
  }

  // Of the workspace, the list shows only which of its documents are open and which
  // is active; everything else it shows comes with the store's own events.
  viewSignature() {
    const listed = (key) => this.drawnKeys?.has(key);
    const active = this.workspace.activeKey();
    return [listed(active) ? active : "", ...[...this.workspace.shownKeys()].filter(listed).sort()].join("\n");
  }

  // The workspace changed (a tab opened, closed or moved, a pane split…). The
  // items that became or stopped being open or active are marked in place: a
  // redraw of 2,000 cards costs about half a second of the browser's time.
  workspaceChanged() {
    const view = this.viewSignature();
    if (view === this.drawnView) return;
    this.drawnView = view;
    const activeKey = this.workspace.activeKey();
    const shown = this.workspace.shownKeys();
    for (const [key, button] of this.buttons) {
      const current = key === activeKey ? "true" : null;
      if (button.getAttribute("aria-current") !== current) {
        if (current) button.setAttribute("aria-current", current);
        else button.removeAttribute("aria-current");
      }
      const isShown = shown.has(key) && key !== activeKey;
      if (button.classList.contains("is-shown") !== isShown) button.classList.toggle("is-shown", isShown);
    }
  }

  render() {
    const activeKey = this.workspace.activeKey();
    const searching = Boolean(this.query.trim()) || this.filtered;
    const all = [...this.store.documents.values()];
    const docs = all.filter((doc) => this.matches(doc));
    const groups = [];
    this.drawnKeys = new Set(docs.map((doc) => docKey(doc.kind, doc.id)));
    this.drawnView = this.viewSignature();
    this.buttons = new Map();
    this.order = [];
    this.orderIndex = new Map();
    this.virtual.clear();
    this.measureRows();

    if (this.filtered) {
      const clear = h("button", { type: "button", class: "link-button" }, "Clear");
      clear.addEventListener("click", () => {
        this.clearFilters();
        this.render();
        this.changed();
        this.filterButton.focus();
      });
      const tagNote = this.tags.length
        ? ` · ${this.tags.length > 1 ? `${this.tagMode} of ` : ""}${this.tags.map((t) => `#${t}`).join(", ")}`
        : "";
      groups.push(h("p", { class: "doc-filter-note" }, `Filtered: ${docs.length} of ${all.length}${tagNote}`, " · ", clear));
    }

    // Kinds in registration order: cards first, later kinds after.
    for (const kind of allKinds()) {
      if (!kind.listed || kind.placeholder || kind.documents === false) continue;
      const ofKind = docs.filter((doc) => doc.kind === kind.name).sort(this.compare);
      const total = all.filter((doc) => doc.kind === kind.name).length;
      if (!ofKind.length && searching) continue;

      const body = [];
      const folders = this.store.folders();
      const known = new Set(folders.map((f) => f.id));
      for (const folder of folders) {
        const inside = ofKind.filter((doc) => doc.folder_id === folder.id);
        // Empty folders show under Cards only, unless something of this kind is in them.
        if (!inside.length && (searching || kind.name !== "card")) continue;
        body.push(this.folderBlock(folder, inside, kind, searching));
      }
      const loose = ofKind.filter((doc) => !known.has(doc.folder_id));
      if (loose.length) body.push(this.itemList(loose, kind));
      if (!ofKind.length && !body.length) body.push(h("p", { class: "doc-empty" }, `No ${kind.label.toLowerCase()} yet.`));

      const head = h("h2", { class: "doc-group-head", dataset: { dropFolder: "" } },
        kind.label, h("span", { class: "count" }, searching ? `${ofKind.length}/${total}` : total));
      groups.push(h("section", { class: "doc-group", "aria-label": kind.label }, head, body));
    }

    if (!docs.length && (searching || all.length)) {
      groups.push(h("p", { class: "doc-empty" }, this.query.trim() ? `Nothing matches “${this.query.trim()}”.` : "No cards match the filters."));
    }

    const hadFocus = this.list.contains(document.activeElement);
    this.list.replaceChildren(...groups);

    this.filterButton.classList.toggle("has-filter", this.filtered);
    this.filterButton.setAttribute("aria-label", this.filtered ? "Filter and sort (filters on)" : "Filter and sort");

    const renameInput = this.list.querySelector(".folder-rename");
    if (renameInput) {
      this.roving = null;
      this.virtual.refresh();
      renameInput.focus();
      renameInput.select();
      return;
    }
    const keep = this.order.find((entry) => this.entryKey(entry) === this.focusKey)
      || this.order.find((entry) => entry.key === activeKey)
      || this.order[0];
    this.roving = null;  // the old rows are gone
    this.focusKey = keep ? this.entryKey(keep) : null;
    this.virtual.refresh();  // draws the rows in view, and the tab stop's
    this.setRoving(keep || null);
    // Re-rendering replaces the buttons; put keyboard focus back where it was.
    if (hadFocus) this.entryEl(keep)?.focus({ preventScroll: true });
  }

  folderBlock(folder, docs, kind, searching) {
    const open = searching || !this.closedFolders.has(folder.id);
    const listId = `folder-${kind.name}-${folder.id}`;
    let label;
    if (this.renaming === folder.id) {
      label = h("input", { type: "text", class: "folder-rename", value: folder.name, maxlength: 80, "aria-label": "Folder name" });
      let done = false;
      const finish = (cancel) => {
        if (done) return;
        done = true;
        this.finishRename(folder, label.value, { cancel });
      };
      label.addEventListener("keydown", (event) => {
        if (event.key === "Enter") { event.preventDefault(); finish(false); }
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); finish(true); }
      });
      label.addEventListener("blur", () => finish(false));
    } else {
      label = h("span", { class: "folder-name" }, folder.name);
    }

    const head = h("button", {
      type: "button",
      class: `folder-head${open ? " is-open" : ""}`,
      dataset: { folder: folder.id, dropFolder: folder.id },
      "aria-expanded": String(open),
      "aria-controls": listId,
      title: "F2 to rename · Menu key for more · drop documents here",
      tabindex: "-1",
    }, icon("chevron-right", "icon small folder-chevron"), icon("folder", "icon small"),
      this.renaming === folder.id ? null : label, h("span", { class: "count" }, docs.length));
    const more = h("button", { type: "button", class: "icon-button folder-more", tabindex: "-1",
      "aria-label": `Folder actions for ${folder.name}`, "aria-haspopup": "menu", "aria-expanded": "false" }, icon("more", "icon small"));
    more.addEventListener("click", (event) => {
      event.stopPropagation();
      this.folderMenu(folder, more);
    });
    head.addEventListener("click", (event) => {
      if (event.target.closest(".folder-rename")) return;
      this.toggleFolder(folder.id, !open);
    });
    head.addEventListener("dblclick", (event) => {
      event.preventDefault();
      this.startRename(folder.id);
    });

    // While renaming, the input sits beside the header instead of inside the button.
    const row = this.renaming === folder.id
      ? h("div", { class: "folder-row is-renaming", dataset: { dropFolder: folder.id } }, icon("folder", "icon small"), label)
      : h("div", { class: "folder-row", dataset: { dropFolder: folder.id } }, head, more);
    if (this.renaming !== folder.id) this.order.push({ el: head, folder: folder.id });
    return h("div", { class: "folder" },
      row,
      open ? (docs.length
        ? this.itemList(docs, kind, listId, folder.id)
        : h("p", { class: "doc-empty folder-empty", id: listId, dataset: { dropFolder: folder.id } }, "Empty. Drag cards or other documents here."))
        : null);
  }

  // A list of documents. Its rows are drawn as they come into view, and each
  // says its place in the whole list (a screen reader can't count rows that
  // aren't in the page).
  itemList(docs, kind, id = null, folderId = "") {
    const list = h("ul", { class: `doc-items is-virtual${folderId ? " in-folder" : ""}`, role: "list", id, dataset: folderId ? { dropFolder: folderId } : {} });
    const { plain, pictured, gap } = this.rowSize;
    const section = this.virtual.add(list, {
      count: docs.length,
      gap,
      heightOf: (index) => (docs[index].thumb ? pictured : plain),
      render: (index) => h("li", { "aria-setsize": String(docs.length), "aria-posinset": String(index + 1) }, this.item(docs[index], kind, folderId)),
      release: (index) => this.buttons.delete(docKey(docs[index].kind, docs[index].id)),
      pinned: () => this.pinnedIn(section),
    });
    docs.forEach((doc, index) => {
      const key = docKey(doc.kind, doc.id);
      this.orderIndex.set(key, this.order.length);
      this.order.push({ key, doc, kind, section, index });
    });
    return list;
  }

  item(doc, kind, folderId) {
    const key = docKey(doc.kind, doc.id);
    const activeKey = this.workspace.activeKey();
    const thumb = doc.thumb
      ? h("img", { class: "doc-thumb", src: doc.thumb, alt: "", width: 24, height: 30, loading: "lazy", decoding: "async" })
      : h("span", { class: "doc-thumb is-icon", style: kind.docTone?.(doc, this.store) || {} },
          kind.docIcon?.(doc, this.store) || icon(kind.icon, "icon small"));
    const classes = ["doc-item"];
    if (key !== activeKey && this.workspace.shownKeys().has(key)) classes.push("is-shown");
    if (doc.visible === false) classes.push("is-hidden-doc");
    if (key === this.draggingKey) classes.push("is-dragging");
    const button = h("button", {
      type: "button",
      class: classes.join(" "),
      dataset: { kind: doc.kind, id: doc.id, folderId },
      draggable: "true",
      "aria-current": key === activeKey ? "true" : null,
      title: `${doc.title}\nCtrl-click or middle-click to open beside`,
      tabindex: key === this.focusKey ? "0" : "-1",
    }, thumb, h("span", { class: "doc-title" }, doc.title),
      doc.visible === false ? h("span", { class: "doc-hidden", title: "Hidden", "aria-label": "hidden" }, icon("eye-off", "icon small")) : null);
    this.buttons.set(key, button);
    return button;
  }

  renderQuickCreate() {
    const buttons = allKinds().filter((kind) => kind.listed).map((kind) => {
      const ready = typeof kind.create === "function";
      const label = ready ? kind.actionLabel || `New ${kind.singular.toLowerCase()}` : `New ${kind.singular.toLowerCase()} (coming later)`;
      const button = h("button", {
        type: "button", class: "icon-button", "aria-label": label, title: label,
        disabled: !ready, "aria-haspopup": kind.createMenu ? "menu" : null, "aria-expanded": kind.createMenu ? "false" : null,
      }, icon(kind.icon));
      if (ready) button.addEventListener("click", () => getKind(kind.name).create(this.workspace.ctx, button));
      return button;
    });
    this.quickCreate.replaceChildren(...buttons);
  }
}
