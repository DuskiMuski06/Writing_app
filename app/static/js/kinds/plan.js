// Story plans: chapters of scenes in telling order (see app/plans.py). Numbers
// ("Chapter 3", "3.2") come from that order and are never stored.
//
// The planner shows one plan as a Board (chapters as columns) or an Outline (one
// list, in telling order or story time), with the selected scene or chapter in a
// details panel beside it. Which view, the outline's order and the board's
// status filter are the plan's own settings (the document PATCH); the selection
// is the tab's.
//
// Chapters, scenes and the status list change through their own endpoints
// (app/routes/plans.py), each answering with the whole plan. Requests go one at
// a time, in order. Moves show at once; the answer then goes through
// store.setDocument when nothing else is waiting, so other panes and windows
// follow. A refused or failed change puts the plan back as the server has it.
//
// The manuscript (M5): each chapter's written words, and which cards its text
// names, come from GET …/manuscript?cards=1 once the plan is shown and again a
// moment after one of its chapters is saved (here or in another window); the
// outline and the board show the words, the Matrix shows written beside planned.
import { api } from "../api.js";
import { confirmDialog } from "../dialogs.js";
import { createDoc, docMenuItems, docUrl, renameDoc } from "../docactions.js";
import { announce, h, icon, uid } from "../dom.js";
import { closeMenu, isMenuOpenFor, openMenu } from "../menu.js";
import { Board } from "../plan/board.js";
import { Inspector } from "../plan/inspector.js";
import { Matrix } from "../plan/matrix.js";
import { chapterLabel, indexPlan, namedCards, sceneNumber, sceneTitle, statusKey } from "../plan/model.js";
import { Outline } from "../plan/outline.js";
import { editStatuses } from "../plan/statuses.js";
import { duplicatePlan, openCompileDialog, planDeleteNote } from "../manuscript/planflows.js";
import { restoreFromTrash } from "../trash.js";
import { offerUndo } from "../undo.js";
import { registerKind } from "./index.js";

export { chapterLabel, namedCards, sceneNumber } from "../plan/model.js";

const plural = (n, one, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const MANUSCRIPT_DELAY = 600;  // ms after a chapter of this plan is saved before its counts are asked for again

const HELP = {
  board: "Arrow keys move between chapters and scenes. Enter edits, Space selects. Alt+arrows move a scene; Alt+Left or Right moves a chapter. Delete deletes. Shift+F10 opens the actions.",
  matrix: "Arrow keys move between cells; Home and End go to a row's ends, Control with them to the corners, Page Up and Down by a screen. Enter lists the cell's scenes; on a card's name, Enter opens the card beside.",
  outline: "Up and Down move through the list. Enter edits, Space selects. Alt+Up or Down moves a scene in telling order; on a chapter, Alt+Up or Down moves the chapter. Delete deletes. Shift+F10 opens the actions.",
};

class PlanView {
  constructor(container, id, ctx) {
    this.ctx = ctx;
    this.id = id;
    this.doc = null;
    this.index = { scenes: new Map(), chapters: new Map(), count: 0 };
    this.missing = new Set();
    this.queue = Promise.resolve();
    this.waiting = 0;          // requests sent and not yet answered
    this.latest = null;        // the newest plan the server answered with
    this.failed = false;
    this.revealed = null;      // a scene shown on the board although the status filter hides it
    this.uid = uid("pl-");
    ctx.tab.state ??= {};
    this.selected = ctx.tab.state.select || null;
    this.manuscript = { chapters: {}, cards: {} };  // written words by chapter; cards each chapter's text names

    // --- the toolbar ---
    this.newChapter = h("button", { type: "button", class: "button primary small" }, icon("plus", "icon small"), "New chapter");
    this.newChapter.addEventListener("click", () => this.addChapter());
    this.newScene = h("button", { type: "button", class: "button ghost small" }, icon("plus", "icon small"), "New scene");
    this.newScene.addEventListener("click", () => this.addScene(this.chapterForNew()));
    const modeButton = (key, value, label, iconName) => {
      const button = h("button", { type: "button", class: "rel-mode", "aria-pressed": "false", dataset: { [key]: value } },
        iconName ? icon(iconName, "icon small") : null, label);
      button.addEventListener("click", () => this.setting({ [key]: value }, `${label}.`));
      return button;
    };
    this.viewButtons = [modeButton("view", "board", "Board", "plan"), modeButton("view", "outline", "Outline", "file"),
      modeButton("view", "matrix", "Matrix", "matrix")];
    this.orderButtons = [modeButton("order", "telling", "Telling order"), modeButton("order", "story", "Story time")];
    this.orderGroup = h("div", { class: "rel-modes", role: "group", "aria-label": "Order" }, this.orderButtons);
    this.filterButton = h("button", { type: "button", class: "button ghost small rel-filter", "aria-haspopup": "menu", "aria-expanded": "false" },
      icon("filter", "icon small"), "Status");
    this.filterButton.addEventListener("click", () => {
      if (isMenuOpenFor(this.filterButton)) closeMenu();
      else openMenu(this.filterButton, this.filterItems(), { label: "Show statuses", rebuild: () => this.filterItems() });
    });
    this.statusesButton = h("button", { type: "button", class: "button ghost small" }, "Statuses…");
    this.statusesButton.addEventListener("click", () => editStatuses(this));
    this.summary = h("p", { class: "rel-summary pl-summary" });
    this.message = h("p", { class: "pane-message" }, "Loading…");
    this.help = Object.fromEntries(Object.entries(HELP).map(([key, text]) => [key, h("p", { class: "visually-hidden", id: this.helpId(key) }, text)]));

    this.board = new Board(this);
    this.outline = new Outline(this);
    this.matrix = new Matrix(this);
    this.inspector = new Inspector(this);
    this.main = h("div", { class: "pl-main" });
    this.empty = h("div", { class: "pl-empty-state", hidden: true }, h("p", {}, "No chapters yet."));
    this.root = h("div", { class: "pl-view" },
      h("div", { class: "rel-toolbar" },
        this.newChapter, this.newScene,
        h("div", { class: "rel-modes", role: "group", "aria-label": "View" }, this.viewButtons),
        this.orderGroup, this.filterButton, this.statusesButton),
      this.summary, this.message,
      h("div", { class: "pl-body" }, this.main, this.inspector.root),
      Object.values(this.help));
    container.append(this.root);

    // Unsaved typing in the details panel is sent when the pane or page closes.
    const view = this;
    this.flusher = { flush: () => view.inspector.flush(), get pending() { return view.inspector.hasPending; } };
    ctx.store.flushers.add(this.flusher);

    this.onDocument = (event) => {
      if (event.detail.doc.id !== this.id) return;
      if (this.waiting && event.detail.origin !== this) return;  // our own answers settle the plan first
      this.setDoc(event.detail.doc);
    };
    this.onCards = () => this.schedule();
    this.onWorld = () => {
      this.board.invalidate();
      this.outline.invalidate();
      this.matrix.invalidate();
      this.schedule();
    };
    // Deleting a card takes it out of every scene on the server (docs.sweep_card):
    // when the list no longer has a card this plan names, fetch the plan again.
    // (Ids already missing when it loaded, from a hand-edited file, don't count.)
    this.onRefreshed = () => {
      if (this.doc && namedCards(this.doc).some((cardId) => !this.missing.has(cardId) && !ctx.store.getDoc("card", cardId))) this.load();
    };
    ctx.store.addEventListener("document", this.onDocument);
    ctx.store.addEventListener("documents", this.onCards);
    ctx.store.addEventListener("world", this.onWorld);
    ctx.store.addEventListener("documents-refreshed", this.onRefreshed);
    ctx.store.addEventListener("card-removed", this.onRefreshed);
    this.onChapterSaved = (event) => { if (event.detail.planId === this.id) this.scheduleManuscript(); };
    ctx.store.addEventListener("chapter", this.onChapterSaved);
    this.onNamesChanged = () => this.scheduleManuscript(1500);  // cards renamed: what the text names may change
    ctx.store.addEventListener("documents", this.onNamesChanged);
    this.load();
  }

  scheduleManuscript(delay = MANUSCRIPT_DELAY) {
    clearTimeout(this.manuscriptTimer);
    this.manuscriptTimer = setTimeout(() => this.loadManuscript(), delay);
  }

  async loadManuscript() {
    try {
      const answer = await api.get(`${this.url}/manuscript?cards=1`);
      if (!this.root.isConnected) return;
      const signature = JSON.stringify(answer);
      if (signature === this.manuscriptSignature) return;
      this.manuscriptSignature = signature;
      this.manuscript = { chapters: answer.chapters || {}, cards: answer.cards || {} };
      this.schedule();
    } catch {
      // The counts stay as they were; the next save asks again.
    }
  }

  helpId(key) {
    return `${this.uid}-help-${key}`;
  }

  get calendar() {
    return this.ctx.store.world?.calendar || { eras: [], months: [] };
  }

  get url() {
    return docUrl(this.ctx, this.id);
  }

  get layout() {
    return { outline: this.outline, matrix: this.matrix }[this.doc?.data.view] || this.board;
  }

  async load() {
    try {
      const doc = await api.get(this.url);
      if (!this.root.isConnected) return;
      this.missing = new Set(namedCards(doc).filter((cardId) => !this.ctx.store.getDoc("card", cardId)));
      this.setDoc(doc);
      this.message.hidden = true;
      this.loadManuscript();
      if (this.focusWhenReady) this.focus(this.focusWhenReady === true ? undefined : this.focusWhenReady);
    } catch (error) {
      this.message.hidden = false;
      this.message.textContent = `Couldn't open this plan. ${error.message}`;
      console.error(error);
    }
  }

  setDoc(doc) {
    // A plan saved before a setting existed (or edited by hand) reads with its default.
    const data = { statuses: [], chapters: [], view: "board", order: "telling", hidden_statuses: [],
      matrix_type: "", matrix_tag: "", matrix_filter: "", matrix_sort: "first", matrix_gaps: false, matrix_written: true, ...doc.data };
    data.chapters = data.chapters.map((chapter) => ({ title: "", note: "", ...chapter,
      scenes: (chapter.scenes || []).map((scene) => ({ title: "", note: "", status: "", pov: "", place: "", cards: [], start: null, end: null, ...scene })) }));
    doc = { ...doc, data };
    this.doc = doc;
    this.index = indexPlan(doc.data);
    this.render();
  }

  // Several triggers in one frame draw once.
  schedule() {
    if (this.frame || !this.doc) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = null;
      this.render();
    });
  }

  render() {
    if (!this.doc || !this.root.isConnected) return;
    if (this.board.drag) {
      this.renderAfterDrag = true;
      return;
    }
    cancelAnimationFrame(this.frame);
    this.frame = null;
    this.renderAfterDrag = false;
    const { data } = this.doc;
    const layout = this.layout;
    let refocus = false;
    for (const other of [this.board, this.outline, this.matrix]) {
      if (other === layout || !other.root.isConnected) continue;
      refocus ||= other.root.contains(document.activeElement);
      other.root.remove();
    }
    if (!layout.root.isConnected) this.main.append(layout.root);

    for (const [buttons, key] of [[this.viewButtons, "view"], [this.orderButtons, "order"]]) {
      for (const button of buttons) {
        const on = button.dataset[key] === data[key];
        button.setAttribute("aria-pressed", String(on));
        button.classList.toggle("is-on", on);
      }
    }
    this.orderGroup.hidden = data.view !== "outline";
    this.filterButton.hidden = data.view !== "board";
    this.filterButton.classList.toggle("has-filter", data.hidden_statuses.length > 0);
    this.filterButton.setAttribute("aria-label", data.hidden_statuses.length ? "Status filter, some statuses hidden" : "Status filter");
    this.newScene.disabled = !data.chapters.length;
    this.empty.hidden = data.chapters.length > 0;
    if (!this.empty.isConnected) this.main.prepend(this.empty);

    if (this.selected && !(this.selected.kind === "scene" ? this.index.scenes : this.index.chapters).has(this.selected.id)) {
      this.selected = null;
      this.saveSelection();
    }
    layout.update();
    this.inspector.show(this.selected);
    this.renderSummary();
    if (refocus) layout.focusCurrent();
  }

  renderSummary() {
    const { data } = this.doc;
    const parts = [plural(data.chapters.length, "chapter"), plural(this.index.count, "scene")];
    const written = data.chapters.reduce((sum, chapter) => sum + (this.manuscript.chapters[chapter.id]?.words || 0), 0);
    if (written) parts.push(`${plural(written, "word")} written`);
    if (data.view === "board" && data.hidden_statuses.length) {
      const hidden = new Set(data.hidden_statuses);
      let count = 0;
      for (const { scene } of this.index.scenes.values()) if (hidden.has(statusKey(data, scene))) count++;
      parts.push(`${count} hidden by the status filter`);
    }
    const unknown = namedCards(this.doc).filter((cardId) => !this.ctx.store.getDoc("card", cardId)).length;
    if (unknown) parts.push(`${plural(unknown, "card")} named here no longer ${unknown === 1 ? "exists" : "exist"}`);
    this.summary.textContent = parts.join(" · ");
  }

  say(message) {
    announce(message);
  }

  // --- talking to the server ---

  // Send a request after any already waiting; resolves with the answer. When the
  // last one is answered, the newest plan goes to the store (and other windows).
  request(method, path, body, { quiet = false } = {}) {
    this.waiting++;
    const url = `${this.url}${path}`;
    const run = () => (method === "delete" ? api.delete(url) : api[method](url, body));
    const sent = this.queue.then(run, run);
    this.queue = sent.catch(() => {});
    return sent.then((answer) => {
      this.latest = answer.document || answer;
      this.settle();
      return answer;
    }, (error) => {
      this.failed = true;
      if (!quiet) this.ctx.notify(error.detail?.errors ? Object.values(error.detail.errors)[0] : `Couldn't save the plan. ${error.message}`);
      this.settle();
      throw error;
    });
  }

  settle() {
    this.waiting--;
    if (this.waiting) return;
    if (this.latest) this.ctx.store.setDocument(this.latest, this);
    this.latest = null;
    if (this.failed) {
      this.failed = false;
      this.load();  // put back anything shown before the server refused it
    }
  }

  // A setting of the plan (view, order, status filter): shown at once, then saved.
  setting(change, message) {
    this.doc = { ...this.doc, data: { ...this.doc.data, ...change } };
    this.render();
    if (message) announce(message);
    this.request("patch", "", { data: change }).catch(() => {});
  }

  // Change the plan on screen before the server answers (moves).
  local(change) {
    const data = structuredClone(this.doc.data);
    change(data);
    this.doc = { ...this.doc, data };
    this.index = indexPlan(data);
    this.render();
  }

  // --- selection ---

  select(target, { edit = false, focusBack = false } = {}) {
    const before = this.selected;
    this.selected = target;
    this.saveSelection();
    this.render();
    if (edit && target) this.inspector.focus();
    if (focusBack && before) this.layout.focusKey(`${before.kind}:${before.id}`);
  }

  saveSelection() {
    this.ctx.tab.state = { ...this.ctx.tab.state, select: this.selected };
    this.ctx.workspace.tabChanged(this.ctx.tab.key);
  }

  focusSelected() {
    const target = this.selected;
    if (target && this.layout.focusKey(`${target.kind}:${target.id}`)) return;
    this.layout.focusCurrent();
  }

  // From search, a card's "Appears in", or the workspace: {scene: id} or {chapter: id}.
  focus(target) {
    if (!this.doc) {
      this.focusWhenReady = target || true;
      return;
    }
    this.focusWhenReady = null;
    const kind = target?.scene ? "scene" : target?.chapter ? "chapter" : null;
    if (kind && (kind === "scene" ? this.index.scenes : this.index.chapters).has(target[kind])) {
      const id = target[kind];
      if (kind === "scene") {
        const { scene } = this.index.scenes.get(id);
        if (this.doc.data.view === "board" && this.doc.data.hidden_statuses.includes(statusKey(this.doc.data, scene))) {
          this.revealed = id;  // shown although the filter hides its status
          announce("This scene's status is hidden by the board's filter; it's shown for now.");
        }
      }
      this.select({ kind, id });
      this.layout.focusKey(`${kind}:${id}`);
      return;
    }
    this.layout.focusCurrent();
  }

  // --- chapters ---

  chapterForNew() {
    const target = this.selected;
    if (target?.kind === "chapter") return target.id;
    if (target?.kind === "scene") return this.index.scenes.get(target.id)?.chapter.id;
    return this.doc.data.chapters.at(-1)?.id;
  }

  async addChapter() {
    try {
      const answer = await this.request("post", "/chapters", {});
      this.setDoc(answer.document);
      this.select({ kind: "chapter", id: answer.chapter_id }, { edit: true });
      announce(`Added ${chapterLabel({}, this.index.chapters.get(answer.chapter_id).c)}.`);
    } catch {
      // Told already.
    }
  }

  moveChapterBy(id, delta) {
    const entry = this.index.chapters.get(id);
    if (!entry) return;
    const to = entry.c + delta;
    if (to < 0 || to >= this.doc.data.chapters.length) {
      announce(delta < 0 ? "Already the first chapter." : "Already the last chapter.");
      return;
    }
    this.local((data) => data.chapters.splice(to, 0, data.chapters.splice(entry.c, 1)[0]));
    this.layout.focusKey(`chapter:${id}`);
    announce(`Moved to ${chapterLabel(entry.chapter, to)}.`);
    this.request("post", `/chapters/${encodeURIComponent(id)}/move`, { index: to }).catch(() => {});
  }

  async deleteChapter(id) {
    const entry = this.index.chapters.get(id);
    if (!entry) return;
    const count = entry.chapter.scenes.length;
    const label = chapterLabel(entry.chapter, entry.c);
    // With written text, the chapter and its text go to the trash together (M1),
    // and come back together.
    await this.ctx.store.flushAll().catch(() => {});
    await this.loadManuscript();
    const words = this.manuscript.chapters[id]?.words || 0;
    const written = this.manuscript.chapters[id] !== undefined;
    const sure = await confirmDialog({
      title: "Delete chapter?",
      message: written
        ? `Delete ${label}${count ? ` and its ${plural(count, "scene")}` : ""}? Its written text (${plural(words, "word")}) goes to the trash with it; `
          + "Undo, or Trash… for 60 days, brings both back. The cards they name stay."
        : `Delete ${label}${count ? ` and its ${plural(count, "scene")}` : ""}? This can't be undone. The cards they name stay.`,
      confirmLabel: "Delete chapter",
    });
    if (!sure) return;
    const neighbour = this.doc.data.chapters[entry.c + 1] || this.doc.data.chapters[entry.c - 1];
    try {
      const answer = await this.request("delete", `/chapters/${encodeURIComponent(id)}`);
      this.setDoc(answer.document);
      if (this.selected?.id === id) this.select(null);
      announce(`Deleted ${label}.`);
      if (answer.trash) {
        this.scheduleManuscript(0);
        offerUndo(this.ctx.notify, `Moved ${label} and its written text (${plural(answer.words || 0, "word")}) to the trash.`,
          () => restoreFromTrash(this.ctx, answer.trash).catch((error) => this.ctx.notify(`Couldn't restore it. ${error.message}`)));
      }
      if (neighbour) this.layout.focusKey(`chapter:${neighbour.id}`);
      else this.newChapter.focus();
    } catch {
      // Told already.
    }
  }

  // --- scenes ---

  async addScene(chapterId) {
    if (!chapterId) return;
    try {
      const answer = await this.request("post", "/scenes", { chapter_id: chapterId });
      this.setDoc(answer.document);
      const { c, s } = this.index.scenes.get(answer.scene_id);
      this.select({ kind: "scene", id: answer.scene_id }, { edit: true });
      announce(`Added scene ${sceneNumber(c, s)}.`);
    } catch {
      // Told already.
    }
  }

  async duplicateScene(id) {
    try {
      const answer = await this.request("post", `/scenes/${encodeURIComponent(id)}/duplicate`, {});
      this.setDoc(answer.document);
      const { c, s } = this.index.scenes.get(answer.scene_id);
      this.select({ kind: "scene", id: answer.scene_id });
      this.layout.focusKey(`scene:${answer.scene_id}`);
      announce(`Duplicated as scene ${sceneNumber(c, s)}.`);
    } catch {
      // Told already.
    }
  }

  async deleteScene(id) {
    const entry = this.index.scenes.get(id);
    if (!entry) return;
    const label = `scene ${sceneNumber(entry.c, entry.s)} ${sceneTitle(entry.scene)}`;
    const sure = await confirmDialog({
      title: "Delete scene?", message: `Delete ${label}? This can't be undone. The cards it names stay.`, confirmLabel: "Delete scene",
    });
    if (!sure) return;
    const { scenes } = entry.chapter;
    const neighbour = scenes[entry.s + 1] || scenes[entry.s - 1];
    try {
      const answer = await this.request("delete", `/scenes/${encodeURIComponent(id)}`);
      this.setDoc(answer.document);
      if (this.selected?.id === id) this.select(null);
      announce(`Deleted ${label}.`);
      this.layout.focusKey(neighbour ? `scene:${neighbour.id}` : `chapter:${entry.chapter.id}`);
    } catch {
      // Told already.
    }
  }

  // Move a scene to `index` in a chapter (the index leaves the scene itself out).
  moveScene(id, chapterId, index) {
    const from = this.index.scenes.get(id);
    const to = this.index.chapters.get(chapterId);
    if (!from || !to) return;
    if (from.chapter.id === chapterId && from.s === index) return;
    this.local((data) => {
      const [scene] = data.chapters[from.c].scenes.splice(from.s, 1);
      data.chapters[to.c].scenes.splice(index, 0, scene);
    });
    const now = this.index.scenes.get(id);
    announce(`Moved ${sceneTitle(now.scene)} to ${sceneNumber(now.c, now.s)}${from.c === now.c ? "" : `, in ${chapterLabel(now.chapter, now.c)}`}.`);
    this.request("post", `/scenes/${encodeURIComponent(id)}/move`, { chapter_id: chapterId, index }).catch(() => {});
  }

  // Alt+arrows: up and down within the chapter, past its ends into the next one;
  // left and right to the neighbouring chapter, at the same place (or its end).
  moveSceneBy(id, key) {
    const entry = this.index.scenes.get(id);
    if (!entry) return;
    const { chapters } = this.doc.data;
    const { c, s } = entry;
    let target = null;
    if (key === "ArrowUp") target = s > 0 ? [c, s - 1] : c > 0 ? [c - 1, chapters[c - 1].scenes.length] : null;
    else if (key === "ArrowDown") target = s < chapters[c].scenes.length - 1 ? [c, s + 1] : c < chapters.length - 1 ? [c + 1, 0] : null;
    else if (key === "ArrowLeft") target = c > 0 ? [c - 1, Math.min(s, chapters[c - 1].scenes.length)] : null;
    else if (key === "ArrowRight") target = c < chapters.length - 1 ? [c + 1, Math.min(s, chapters[c + 1].scenes.length)] : null;
    if (!target) {
      announce(key === "ArrowUp" || key === "ArrowLeft" ? "Already at the start." : "Already at the end.");
      return;
    }
    this.moveScene(id, chapters[target[0]].id, target[1]);
    this.layout.focusKey(`scene:${id}`);
  }

  // "Move to…": a chapter, the scene going to its end.
  moveMenu(anchor, id) {
    const entry = this.index.scenes.get(id);
    if (!entry) return;
    openMenu(anchor, [{ heading: "Move to the end of" }, ...this.doc.data.chapters.map((chapter, c) => ({
      label: chapterLabel(chapter, c),
      checked: chapter.id === entry.chapter.id,
      onSelect: () => {
        const others = chapter.scenes.filter((scene) => scene.id !== id).length;
        this.moveScene(id, chapter.id, others);
        if (!this.layout.focusKey(`scene:${id}`)) anchor.focus();
      },
    }))], { label: "Move to" });
  }

  // The chapter's written text (manuscript): its writing page, in a pane.
  write(chapterId) {
    const entry = this.index.chapters.get(chapterId);
    const title = entry ? chapterLabel(entry.chapter, entry.c) : "Chapter";
    this.ctx.open("chapter", `${this.id}~${chapterId}`, { focus: true, state: { title } });
  }

  // --- menus ---

  openMenu(anchor, { kind, id }, options = {}) {
    if (kind === "scene") {
      openMenu(anchor, [
        { label: "Edit details", icon: "pen", hint: "Enter", onSelect: () => this.select({ kind, id }, { edit: true }) },
        { label: "Move up", icon: "arrow-up", hint: "Alt+↑", hintLabel: "Alt+Up", onSelect: () => this.moveSceneBy(id, "ArrowUp") },
        { label: "Move down", icon: "arrow-down", hint: "Alt+↓", hintLabel: "Alt+Down", onSelect: () => this.moveSceneBy(id, "ArrowDown") },
        { label: "Move to…", icon: "chevron-right", onSelect: () => this.moveMenu(anchor, id) },
        { label: "Duplicate scene", icon: "copy", onSelect: () => this.duplicateScene(id) },
        { separator: true },
        { label: "Delete scene…", icon: "trash", danger: true, hint: "Delete", onSelect: () => this.deleteScene(id) },
      ], { label: "Scene actions", ...options });
    } else {
      const { c } = this.index.chapters.get(id) || {};
      const last = this.doc.data.chapters.length - 1;
      openMenu(anchor, [
        { label: "Write", icon: "pen", onSelect: () => this.write(id) },
        { label: "Edit details", icon: "pen", hint: "Enter", onSelect: () => this.select({ kind, id }, { edit: true }) },
        { label: "Add scene", icon: "plus", onSelect: () => this.addScene(id) },
        { label: "Move chapter earlier", icon: "arrow-left", disabled: c === 0, onSelect: () => this.moveChapterBy(id, -1) },
        { label: "Move chapter later", icon: "chevron-right", disabled: c === last, onSelect: () => this.moveChapterBy(id, 1) },
        { separator: true },
        { label: "Delete chapter…", icon: "trash", danger: true, hint: "Delete", onSelect: () => this.deleteChapter(id) },
      ], { label: "Chapter actions", ...options });
    }
  }

  // The board's status filter: a checkbox per status, plus statuses not in the list.
  filterItems() {
    const { data } = this.doc;
    const hidden = new Set(data.hidden_statuses);
    const counts = new Map();
    for (const { scene } of this.index.scenes.values()) counts.set(statusKey(data, scene), (counts.get(statusKey(data, scene)) || 0) + 1);
    const toggle = (key, label) => ({
      label: `${label} (${counts.get(key) || 0})`, checkbox: true, checked: !hidden.has(key), keepOpen: true,
      onSelect: () => {
        const next = hidden.has(key) ? data.hidden_statuses.filter((k) => k !== key) : [...data.hidden_statuses, key];
        this.revealed = null;
        this.setting({ hidden_statuses: next }, `${label} ${hidden.has(key) ? "shown" : "hidden"}.`);
      },
    });
    return [
      { heading: "Show scenes with status" },
      ...data.statuses.map((label) => toggle(label, label)),
      toggle("", "Other statuses"),
      { separator: true },
      { label: "Show all", disabled: !data.hidden_statuses.length, onSelect: () => { this.revealed = null; this.setting({ hidden_statuses: [] }, "Showing every status."); } },
    ];
  }

  destroy() {
    cancelAnimationFrame(this.frame);
    this.inspector.destroy();
    this.ctx.store.flushers.delete(this.flusher);
    this.board.destroy();
    this.outline.destroy();
    this.matrix.destroy();
    const { store } = this.ctx;
    store.removeEventListener("document", this.onDocument);
    store.removeEventListener("documents", this.onCards);
    store.removeEventListener("world", this.onWorld);
    store.removeEventListener("documents-refreshed", this.onRefreshed);
    store.removeEventListener("card-removed", this.onRefreshed);
    store.removeEventListener("chapter", this.onChapterSaved);
    store.removeEventListener("documents", this.onNamesChanged);
    clearTimeout(this.manuscriptTimer);
    this.root.remove();
  }
}

registerKind("plan", {
  label: "Plans",
  singular: "Story plan",
  icon: "plan",
  fullBleed: true,
  mount: (container, id, ctx) => new PlanView(container, id, ctx),
  create: (ctx) => createDoc(ctx, "plan", { dialogTitle: "New story plan", placeholder: "Name of the book or part" }),
  menuItems: (id, ctx) => docMenuItems("plan", id, ctx, {
    noun: "story plan", deleteMessage: "Its chapters and scenes go with it; the cards they name stay.",
    duplicate: () => duplicatePlan(ctx, id),
    deleteNote: () => planDeleteNote(ctx, id),
    extra: [{ label: "Compile manuscript…", icon: "book", onSelect: () => openCompileDialog(ctx, id) }],
  }),
  rename: (ctx, id) => renameDoc(ctx, "plan", id, "story plan"),
  docIcon: () => icon("plan", "icon small"),
});
