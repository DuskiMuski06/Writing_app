// The planner's Board: one column per chapter, its scenes as cards in telling
// order. Columns, cards and their contents are kept by id and redrawn only when
// what they show changes, so a plan of 1,000 scenes doesn't rebuild on every
// edit; columns off screen skip layout and paint (`content-visibility`).
//
// Keyboard: the board is one Tab stop. Each column reads top to bottom: its
// heading, its scenes, "Add scene". ↑ ↓ move within a column, ← → to the next
// column at the same height, Home / End to a column's ends, Ctrl+Home / End to
// the first and last column. Alt+↑ ↓ move a scene (past a chapter's ends into
// the next), Alt+← → move it to the neighbouring chapter, Alt+← → on a heading
// moves the chapter. Enter edits, Space selects, Delete deletes (after asking),
// the Menu key or Shift+F10 opens the actions.
//
// Pointer: drag a scene to move it within or across chapters; a marker shows
// where it will land, and the board scrolls near its edges.
import { h, icon } from "../dom.js";
import { registerContextMenu } from "../contextmenu.js";
import { chapterLabel, indexPlan, sceneNumber, sceneSpoken, sceneTitle, statusKey, writtenWords } from "./model.js";
import { presentMarks, sceneChips, sceneSignature, sceneWhen } from "./parts.js";

const DRAG_SLOP = 5;      // px the pointer moves before a press becomes a drag
const EDGE = 64;          // px from an edge where dragging scrolls
const EDGE_SPEED = 18;    // px per frame at the very edge

export class Board {
  constructor(view) {
    this.view = view;
    this.columns = new Map();  // chapter id -> {el, head, list, add, signature}
    this.cards = new Map();    // scene id -> {item, card, signature}
    this.current = null;       // the key of the item that takes Tab ("scene:<id>", "chapter:<id>", "add:<id>")
    this.grid = [];            // [[key, ...] per shown chapter]
    this.drag = null;
    this.root = h("div", { class: "pl-board", role: "group", "aria-label": "Board", "aria-describedby": view.helpId("board") });
    this.root.addEventListener("keydown", (event) => this.onKey(event));
    this.root.addEventListener("click", (event) => this.onClick(event));
    this.root.addEventListener("pointerdown", (event) => this.onPointerDown(event));
    registerContextMenu(this.root, (target) => plannerContextItem(this.view, this.root, target));
    this.root.addEventListener("focusin", (event) => {
      const key = event.target.dataset?.key;
      if (key) this.setCurrent(key);
    });
  }

  get store() {
    return this.view.ctx.store;
  }

  // --- drawing ---

  update() {
    const { data } = this.view.doc;
    const { store } = this;
    const calendar = this.view.calendar;
    const hadFocus = this.root.contains(document.activeElement) ? document.activeElement.dataset.key || null : null;
    const hidden = new Set(data.hidden_statuses);
    const columns = [];
    const grid = [];
    const seenChapters = new Set();
    const seenScenes = new Set();

    data.chapters.forEach((chapter, c) => {
      seenChapters.add(chapter.id);
      const column = this.column(chapter);
      const label = chapterLabel(chapter, c);
      const shown = chapter.scenes.filter((scene) => !hidden.has(statusKey(data, scene)) || scene.id === this.view.revealed);
      const written = writtenWords(this.view.manuscript, chapter.id);
      const count = (shown.length === chapter.scenes.length
        ? `${chapter.scenes.length} ${chapter.scenes.length === 1 ? "scene" : "scenes"}`
        : `${shown.length} of ${chapter.scenes.length} scenes shown`) + (written ? ` · ${written}` : "");
      const signature = JSON.stringify([label, count]);
      if (signature !== column.signature) {
        column.signature = signature;
        column.title.textContent = label;
        column.count.textContent = count;
        column.head.setAttribute("aria-label", `${label}, ${count}`);
        column.el.setAttribute("aria-label", label);
        column.add.setAttribute("aria-label", `Add a scene to ${label}`);
      }
      const keys = [`chapter:${chapter.id}`];
      const items = [];
      for (const scene of shown) {
        seenScenes.add(scene.id);
        const s = chapter.scenes.indexOf(scene);
        const entry = { scene, chapter, c, s };
        const card = this.card(scene.id);
        const signature = sceneSignature(store, data, entry);
        if (signature !== card.signature || this.stale) {
          card.signature = signature;
          this.drawCard(card, entry, data, calendar);
        }
        items.push(card.item);
        keys.push(`scene:${scene.id}`);
      }
      keys.push(`add:${chapter.id}`);
      grid.push(keys);
      reorder(column.list, items);
      columns.push(column.el);
    });
    this.stale = false;

    for (const [id, column] of this.columns) if (!seenChapters.has(id)) { column.el.remove(); this.columns.delete(id); }
    for (const [id, card] of this.cards) if (!seenScenes.has(id)) { card.item.remove(); this.cards.delete(id); }
    reorder(this.root, columns);
    this.grid = grid;
    this.markSelected();
    this.fixCurrent(hadFocus);
  }

  // Redraw every card on the next update (the calendar or card types changed).
  invalidate() {
    this.stale = true;
  }

  column(chapter) {
    let column = this.columns.get(chapter.id);
    if (column) return column;
    const title = h("span", { class: "pl-col-title" });
    const count = h("span", { class: "pl-col-count" });
    const head = h("button", { type: "button", class: "pl-col-head", tabindex: "-1", dataset: { key: `chapter:${chapter.id}` } }, title, count);
    const more = h("button", { type: "button", class: "icon-button pl-more-button", tabindex: "-1", "aria-label": "Chapter actions",
      "aria-haspopup": "menu", "aria-expanded": "false", dataset: { more: `chapter:${chapter.id}` } }, icon("more", "icon small"));
    const list = h("ul", { class: "pl-col-list", role: "list" });
    const add = h("button", { type: "button", class: "pl-col-add", tabindex: "-1", dataset: { key: `add:${chapter.id}` } },
      icon("plus", "icon small"), "Add scene");
    const el = h("section", { class: "pl-col", dataset: { chapter: chapter.id } },
      h("div", { class: "pl-col-top" }, head, more), list, add);
    column = { el, head, title, count, list, add, signature: null };
    this.columns.set(chapter.id, column);
    return column;
  }

  card(sceneId) {
    let card = this.cards.get(sceneId);
    if (card) return card;
    const button = h("button", { type: "button", class: "pl-card", tabindex: "-1", dataset: { key: `scene:${sceneId}` } });
    const more = h("button", { type: "button", class: "icon-button pl-more-button", tabindex: "-1", "aria-label": "Scene actions",
      "aria-haspopup": "menu", "aria-expanded": "false", dataset: { more: `scene:${sceneId}` } }, icon("more", "icon small"));
    const item = h("li", { class: "pl-item", dataset: { scene: sceneId } }, button, more);
    card = { item, button, signature: null };
    this.cards.set(sceneId, card);
    return card;
  }

  drawCard(card, entry, data, calendar) {
    const { store } = this;
    const { scene, c, s } = entry;
    card.button.setAttribute("aria-label", sceneSpoken(store, calendar, data, entry));
    card.button.replaceChildren(
      h("span", { class: "pl-card-top", "aria-hidden": "true" },
        h("span", { class: "pl-number" }, sceneNumber(c, s)), h("span", { class: `pl-card-title${scene.title ? "" : " is-untitled"}` }, sceneTitle(scene))),
      h("span", { class: "pl-chips", "aria-hidden": "true" }, sceneChips(store, data, scene)),
      h("span", { class: "pl-card-foot", "aria-hidden": "true" }, presentMarks(store, scene), sceneWhen(calendar, scene)));
  }

  markSelected() {
    const selected = this.view.selected;
    for (const [id, card] of this.cards) card.button.classList.toggle("is-selected", selected?.kind === "scene" && selected.id === id);
    for (const [id, column] of this.columns) column.head.classList.toggle("is-selected", selected?.kind === "chapter" && selected.id === id);
  }

  // --- the Tab stop ---

  element(key) {
    if (!key) return null;
    const [kind, id] = split(key);
    if (kind === "scene") return this.cards.get(id)?.button || null;
    const column = this.columns.get(id);
    return kind === "chapter" ? column?.head : column?.add;
  }

  where(key) {
    for (let col = 0; col < this.grid.length; col++) {
      const row = this.grid[col].indexOf(key);
      if (row >= 0) return { col, row };
    }
    return null;
  }

  setCurrent(key) {
    if (this.current === key && this.element(key)?.tabIndex === 0) return;
    this.element(this.current)?.setAttribute("tabindex", "-1");
    this.current = key;
    this.element(key)?.setAttribute("tabindex", "0");
  }

  // After a redraw: keep the Tab stop on something that's still there, and put
  // focus back if the focused item went away.
  fixCurrent(hadFocus) {
    let key = this.current;
    if (!key || !this.where(key)) {
      const selected = this.view.selected;
      key = selected && this.where(`${selected.kind}:${selected.id}`) ? `${selected.kind}:${selected.id}` : this.grid[0]?.[0] || null;
    }
    for (const el of this.root.querySelectorAll('[tabindex="0"]')) if (el.dataset.key !== key) el.setAttribute("tabindex", "-1");
    this.current = null;
    if (key) this.setCurrent(key);
    if (hadFocus && !this.root.contains(document.activeElement)) this.element(key)?.focus({ preventScroll: false });
  }

  focusKey(key, { scroll = true } = {}) {
    if (!this.where(key)) return false;
    this.setCurrent(key);
    const el = this.element(key);
    el.focus({ preventScroll: !scroll });
    if (scroll) el.scrollIntoView({ block: "nearest", inline: "nearest" });
    return true;
  }

  focusCurrent() {
    return this.focusKey(this.current || this.grid[0]?.[0]);
  }

  // --- keys ---

  onKey(event) {
    const key = event.target.dataset?.key;
    if (!key) return;
    const at = this.where(key);
    if (!at) return;
    const [kind, id] = split(key);
    const column = this.grid[at.col];
    const go = (col, row) => {
      const target = this.grid[col];
      if (!target) return;
      this.focusKey(target[Math.max(0, Math.min(row, target.length - 1))]);
    };
    const handled = () => { event.preventDefault(); event.stopPropagation(); };

    if (event.altKey && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) {
      handled();
      if (kind === "scene") this.view.moveSceneBy(id, event.key);
      else if (kind === "chapter" && (event.key === "ArrowLeft" || event.key === "ArrowRight")) this.view.moveChapterBy(id, event.key === "ArrowLeft" ? -1 : 1);
      else this.view.say(kind === "chapter" ? "Alt+Left and Alt+Right move a chapter." : "Only scenes and chapters move.");
      return;
    }
    switch (event.key) {
      case "ArrowDown": handled(); go(at.col, at.row + 1); break;
      case "ArrowUp": handled(); go(at.col, at.row - 1); break;
      case "ArrowRight": handled(); go(at.col + 1, at.row); break;
      case "ArrowLeft": handled(); go(at.col - 1, at.row); break;
      case "Home": handled(); event.ctrlKey ? go(0, 0) : go(at.col, 0); break;
      case "End": handled(); event.ctrlKey ? go(this.grid.length - 1, Infinity) : go(at.col, column.length - 1); break;
      case "Enter":
      case "F2":
        handled();
        if (kind === "add") this.view.addScene(id);
        else this.view.select({ kind, id }, { edit: true });
        break;
      case " ":
        handled();
        if (kind === "add") this.view.addScene(id);
        else this.view.select({ kind, id });
        break;
      case "Delete":
        if (kind === "add") return;
        handled();
        kind === "scene" ? this.view.deleteScene(id) : this.view.deleteChapter(id);
        break;
      case "ContextMenu":
        handled();
        if (kind !== "add") this.view.openMenu(event.target, { kind, id });
        break;
      case "F10":
        if (!event.shiftKey || kind === "add") return;
        handled();
        this.view.openMenu(event.target, { kind, id });
        break;
      default:
    }
  }

  onClick(event) {
    if (this.suppressClick) {
      this.suppressClick = false;
      event.preventDefault();
      return;
    }
    const more = event.target.closest("[data-more]");
    if (more) {
      const [kind, id] = split(more.dataset.more);
      this.view.openMenu(more, { kind, id });
      return;
    }
    const item = event.target.closest("[data-key]");
    if (!item) return;
    const [kind, id] = split(item.dataset.key);
    if (kind === "add") this.view.addScene(id);
    else this.view.select({ kind, id });
  }

  // --- dragging a scene ---

  onPointerDown(event) {
    const button = event.target.closest(".pl-card");
    if (!button || event.button !== 0 || event.target.closest("[data-more]")) return;
    const [, id] = split(button.dataset.key);
    const start = { x: event.clientX, y: event.clientY };
    const move = (e) => {
      if (!this.drag) {
        if (Math.hypot(e.clientX - start.x, e.clientY - start.y) < DRAG_SLOP) return;
        this.startDrag(id, button, e, start);
      }
      this.dragTo(e.clientX, e.clientY);
    };
    const up = (e) => {
      cleanup();
      if (this.drag) this.endDrag(e.type === "pointerup");
    };
    const key = (e) => {
      if (e.key === "Escape" && this.drag) {
        e.preventDefault();
        e.stopPropagation();
        cleanup();
        this.endDrag(false);
        this.view.say("Move cancelled.");
      }
    };
    const cleanup = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      window.removeEventListener("keydown", key, true);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    window.addEventListener("keydown", key, true);
  }

  startDrag(id, button, event, start) {
    const rect = button.getBoundingClientRect();
    const ghost = button.cloneNode(true);
    ghost.classList.add("pl-ghost");
    ghost.removeAttribute("data-key");
    ghost.setAttribute("aria-hidden", "true");
    ghost.style.width = `${rect.width}px`;
    document.body.append(ghost);
    const item = this.cards.get(id).item;
    item.classList.add("is-drag-source");
    const marker = h("li", { class: "pl-drop", "aria-hidden": "true" });
    this.drag = { id, item, ghost, marker, offset: { x: start.x - rect.left, y: start.y - rect.top }, x: event.clientX, y: event.clientY, target: null };
    this.root.classList.add("is-dragging");
    this.scrollLoop();
  }

  dragTo(x, y) {
    const drag = this.drag;
    drag.x = x;
    drag.y = y;
    drag.ghost.style.transform = `translate(${x - drag.offset.x}px, ${y - drag.offset.y}px)`;
    const column = document.elementFromPoint(x, y)?.closest(".pl-col");
    if (!column || !this.root.contains(column)) return;
    const list = this.columns.get(column.dataset.chapter).list;
    // The index among the column's shown scenes, the dragged one left out.
    const items = [...list.children].filter((li) => li.classList.contains("pl-item") && li !== drag.item);
    let index = items.findIndex((li) => {
      const r = li.getBoundingClientRect();
      return y < r.top + r.height / 2;
    });
    if (index < 0) index = items.length;
    const before = items[index] || null;
    if (drag.marker.parentElement !== list || drag.marker.nextSibling !== before) list.insertBefore(drag.marker, before);
    drag.target = { chapterId: column.dataset.chapter, before: before?.dataset.scene || null };
  }

  // While dragging, the board and the column under the pointer scroll near their edges.
  scrollLoop() {
    const drag = this.drag;
    if (!drag) return;
    const edge = (pos, lo, hi) => pos < lo + EDGE ? -EDGE_SPEED * (1 - (pos - lo) / EDGE) : pos > hi - EDGE ? EDGE_SPEED * (1 - (hi - pos) / EDGE) : 0;
    const board = this.root.getBoundingClientRect();
    const dx = edge(drag.x, board.left, board.right);
    if (dx) this.root.scrollLeft += dx;
    const list = drag.marker.parentElement;
    if (list) {
      const r = list.getBoundingClientRect();
      const dy = drag.x >= r.left && drag.x <= r.right ? edge(drag.y, r.top, r.bottom) : 0;
      if (dy) list.scrollTop += dy;
    }
    if (dx) this.dragTo(drag.x, drag.y);
    requestAnimationFrame(() => this.scrollLoop());
  }

  endDrag(drop) {
    const drag = this.drag;
    this.drag = null;
    drag.ghost.remove();
    drag.marker.remove();
    drag.item.classList.remove("is-drag-source");
    this.root.classList.remove("is-dragging");
    this.suppressClick = true;
    setTimeout(() => { this.suppressClick = false; }, 0);
    if (!drop || !drag.target) return;
    // The index counts all the chapter's scenes (some may be filtered out).
    const { data } = this.view.doc;
    const chapter = indexPlan(data).chapters.get(drag.target.chapterId)?.chapter;
    if (!chapter) return;
    const others = chapter.scenes.filter((scene) => scene.id !== drag.id);
    const index = drag.target.before ? others.findIndex((scene) => scene.id === drag.target.before) : others.length;
    this.view.moveScene(drag.id, drag.target.chapterId, index < 0 ? others.length : index);
    this.focusKey(`scene:${drag.id}`, { scroll: false });
  }

  destroy() {
    if (this.drag) this.endDrag(false);
    this.root.remove();
  }
}

const split = (key) => {
  const at = key.indexOf(":");
  return [key.slice(0, at), key.slice(at + 1)];
};

// Put `children` into `parent` in this order, moving only nodes that are out of
// place (so focus and scroll positions survive), and drop anything else.
export function reorder(parent, children) {
  let node = parent.firstChild;
  for (const child of children) {
    if (child !== node) parent.insertBefore(child, node);
    else node = node.nextSibling;
  }
  while (node) {
    const next = node.nextSibling;
    if (!node.classList?.contains("pl-drop")) node.remove();
    node = next;
  }
}

// Right-click a scene or a chapter: the menu its ⋯ button and the Menu key give.
// "Add scene" isn't an item: it gets the plan's own menu, as the background does.
export function plannerContextItem(view, root, target) {
  const el = target.closest("[data-key], [data-more]");
  if (!el || !root.contains(el)) return null;
  const key = el.dataset.key || el.dataset.more;
  const at = key.indexOf(":");
  const [kind, id] = [key.slice(0, at), key.slice(at + 1)];
  if (kind === "add") return null;
  const item = root.querySelector(`[data-key="${CSS.escape(key)}"]`) || el;
  return { target: item, focus: item, open: (options) => view.openMenu(item, { kind, id }, options) };
}
