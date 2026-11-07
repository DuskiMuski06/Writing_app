// The planner's Outline: the plan as one list that reads well aloud. In telling
// order, each chapter's heading, its scenes and "Add scene"; in story time, the
// dated scenes by date (telling order breaks ties), then the undated ones.
//
// Keyboard: the list is one Tab stop; ↑ ↓ Home End move. Enter edits, Space
// selects, Delete deletes (after asking), Alt+↑ ↓ move a scene (telling order
// only), Alt+← → on a chapter moves it, the Menu key or Shift+F10 opens actions.
//
// Rows are kept by id and redrawn only when they change, so a plan of 1,000
// scenes doesn't rebuild its list on every save.
import { h, icon } from "../dom.js";
import { registerContextMenu } from "../contextmenu.js";
import { plannerContextItem } from "./board.js";
import { chapterLabel, sceneNumber, sceneSpoken, sceneTitle, storyOrder, writtenWords } from "./model.js";
import { reorder } from "./board.js";
import { presentMarks, sceneChips, sceneSignature, sceneWhen } from "./parts.js";

export class Outline {
  constructor(view) {
    this.view = view;
    this.keys = [];
    this.elements = new Map();  // key -> button (what takes focus)
    this.rows = new Map();      // scene key -> {item, button, signature}
    this.chapters = new Map();  // chapter id -> {block, head, list, add, signature}
    this.current = null;
    this.stale = false;
    this.tellingRoot = h("ul", { class: "pl-rows pl-chapters" });
    this.datedTitle = h("h3", { class: "pl-group-title" });
    this.datedList = h("ul", { class: "pl-rows" });
    this.datedEmpty = h("p", { class: "pl-empty" }, "No scene has a date yet.");
    this.undatedTitle = h("h3", { class: "pl-group-title" });
    this.undatedList = h("ul", { class: "pl-rows" });
    this.root = h("div", { class: "pl-outline", role: "group", "aria-label": "Outline", "aria-describedby": view.helpId("outline") });
    this.root.addEventListener("keydown", (event) => this.onKey(event));
    this.root.addEventListener("click", (event) => this.onClick(event));
    registerContextMenu(this.root, (target) => plannerContextItem(this.view, this.root, target));
    this.root.addEventListener("focusin", (event) => {
      const key = event.target.dataset?.key;
      if (key) this.setCurrent(key);
    });
  }

  // Redraw every row on the next update (the calendar or card types changed).
  invalidate() {
    this.stale = true;
  }

  // Rows and chapters are kept by id and redrawn only when what they show
  // changes, as on the board; rows off screen skip layout (content-visibility).
  update() {
    const { view } = this;
    const { store } = view.ctx;
    const { data } = view.doc;
    const calendar = view.calendar;
    const hadFocus = this.root.contains(document.activeElement) ? document.activeElement.dataset.key || null : null;
    const story = data.order === "story";
    this.keys = [];
    this.elements = new Map();
    const seen = new Set();

    const sceneRow = (entry) => {
      const { scene, c, s } = entry;
      const key = `scene:${scene.id}`;
      seen.add(key);
      let row = this.rows.get(key);
      if (!row) {
        const button = h("button", { type: "button", class: "pl-row", tabindex: "-1", dataset: { key } });
        const item = h("li", { class: "pl-row-item" }, button,
          h("button", { type: "button", class: "icon-button pl-more-button", tabindex: "-1", "aria-label": "Scene actions",
            "aria-haspopup": "menu", "aria-expanded": "false", dataset: { more: key } }, icon("more", "icon small")));
        row = { item, button, signature: null };
        this.rows.set(key, row);
      }
      const signature = `${story}${sceneSignature(store, data, entry)}`;
      if (signature !== row.signature || this.stale) {
        row.signature = signature;
        row.button.setAttribute("aria-label", sceneSpoken(store, calendar, data, entry));
        // (No null among replaceChildren's arguments: it would be written as "null".)
        row.button.replaceChildren(...[
          h("span", { class: "pl-number", "aria-hidden": "true" }, sceneNumber(c, s)),
          h("span", { class: `pl-row-title${scene.title ? "" : " is-untitled"}`, "aria-hidden": "true" }, sceneTitle(scene)),
          h("span", { class: "pl-chips", "aria-hidden": "true" }, sceneChips(store, data, scene)),
          h("span", { class: "pl-card-foot", "aria-hidden": "true" }, presentMarks(store, scene), sceneWhen(calendar, scene)),
          story ? h("span", { class: "visually-hidden" }, `, in ${chapterLabel(entry.chapter, c)}`) : null].filter(Boolean));
      }
      this.keys.push(key);
      this.elements.set(key, row.button);
      return row.item;
    };

    if (story) {
      const { dated, undated } = storyOrder(data, calendar);
      this.datedTitle.textContent = `In story time (${dated.length})`;
      reorder(this.datedList, dated.map(sceneRow));
      this.undatedTitle.textContent = `Undated (${undated.length})`;
      reorder(this.undatedList, undated.map(sceneRow));
      this.datedEmpty.hidden = dated.length > 0;
      this.datedList.hidden = !dated.length;
      this.undatedTitle.hidden = this.undatedList.hidden = !undated.length;
      reorder(this.root, [this.datedTitle, this.datedEmpty, this.datedList, this.undatedTitle, this.undatedList]);
    } else {
      const blocks = data.chapters.map((chapter, c) => {
        let block = this.chapters.get(chapter.id);
        const headKey = `chapter:${chapter.id}`;
        const addKey = `add:${chapter.id}`;
        if (!block) {
          const head = h("button", { type: "button", class: "pl-row pl-row-chapter", tabindex: "-1", dataset: { key: headKey } });
          const list = h("ul", { class: "pl-rows" });
          const add = h("button", { type: "button", class: "pl-col-add", tabindex: "-1", dataset: { key: addKey } },
            icon("plus", "icon small"), "Add scene");
          const element = h("li", { class: "pl-outline-chapter" },
            h("div", { class: "pl-row-item" }, head,
              h("button", { type: "button", class: "icon-button pl-more-button", tabindex: "-1", "aria-label": "Chapter actions",
                "aria-haspopup": "menu", "aria-expanded": "false", dataset: { more: headKey } }, icon("more", "icon small"))),
            list, add);
          block = { element, head, list, add, signature: null };
          this.chapters.set(chapter.id, block);
        }
        const label = chapterLabel(chapter, c);
        const written = writtenWords(view.manuscript, chapter.id);
        const count = `${chapter.scenes.length} ${chapter.scenes.length === 1 ? "scene" : "scenes"}${written ? ` · ${written}` : ""}`;
        if (block.signature !== label + count) {
          block.signature = label + count;
          block.head.setAttribute("aria-label", `${label}, ${count}`);
          block.head.replaceChildren(h("span", { class: "pl-col-title", "aria-hidden": "true" }, label),
            h("span", { class: "pl-col-count", "aria-hidden": "true" }, count));
          block.add.setAttribute("aria-label", `Add a scene to ${label}`);
        }
        this.keys.push(headKey);
        this.elements.set(headKey, block.head);
        reorder(block.list, chapter.scenes.map((scene, s) => sceneRow({ scene, chapter, c, s })));
        this.keys.push(addKey);
        this.elements.set(addKey, block.add);
        return block.element;
      });
      for (const [id, block] of this.chapters) if (!data.chapters.some((chapter) => chapter.id === id)) this.chapters.delete(id);
      reorder(this.tellingRoot, blocks);
      reorder(this.root, [this.tellingRoot]);
    }
    for (const [key, row] of this.rows) if (!seen.has(key)) { row.item.remove(); this.rows.delete(key); }
    this.stale = false;

    const selected = view.selected;
    const selectedKey = selected ? `${selected.kind}:${selected.id}` : null;
    for (const [key, el] of this.elements) el.classList.toggle("is-selected", key === selectedKey);
    const keep = this.keys.includes(this.current) ? this.current : this.keys.includes(selectedKey) ? selectedKey : this.keys[0];
    for (const el of this.root.querySelectorAll('[tabindex="0"]')) if (el.dataset.key !== keep) el.setAttribute("tabindex", "-1");
    this.current = null;
    if (keep) this.setCurrent(keep);
    if (hadFocus && !this.root.contains(document.activeElement)) this.focusKey(this.keys.includes(hadFocus) ? hadFocus : keep);
  }

  setCurrent(key) {
    this.elements.get(this.current)?.setAttribute("tabindex", "-1");
    this.current = key;
    this.elements.get(key)?.setAttribute("tabindex", "0");
  }

  focusKey(key) {
    const el = this.elements.get(key);
    if (!el) return false;
    this.setCurrent(key);
    el.focus();
    el.scrollIntoView({ block: "nearest" });
    return true;
  }

  focusCurrent() {
    return this.focusKey(this.current || this.keys[0]);
  }

  onKey(event) {
    const key = event.target.dataset?.key;
    if (!key) return;
    const [kind, id] = split(key);
    const at = this.keys.indexOf(key);
    const handled = () => { event.preventDefault(); event.stopPropagation(); };
    const story = this.view.doc.data.order === "story";
    if (event.altKey && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) {
      handled();
      if (kind === "scene" && story) this.view.say("Scenes move in telling order. Switch the order to Telling order to move them.");
      else if (kind === "scene") this.view.moveSceneBy(id, event.key);
      else if (kind === "chapter") this.view.moveChapterBy(id, event.key === "ArrowUp" || event.key === "ArrowLeft" ? -1 : 1);
      return;
    }
    switch (event.key) {
      case "ArrowDown": handled(); this.focusKey(this.keys[Math.min(at + 1, this.keys.length - 1)]); break;
      case "ArrowUp": handled(); this.focusKey(this.keys[Math.max(at - 1, 0)]); break;
      case "Home": handled(); this.focusKey(this.keys[0]); break;
      case "End": handled(); this.focusKey(this.keys.at(-1)); break;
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

  destroy() {
    this.root.remove();
  }
}

const split = (key) => {
  const at = key.indexOf(":");
  return [key.slice(0, at), key.slice(at + 1)];
};
