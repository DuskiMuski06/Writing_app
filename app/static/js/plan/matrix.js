// The planner's Matrix: cards down the side, chapters across, each cell marked
// with the card's strongest role in that chapter (POV, present, setting, or
// absent: shapes, never colours). By default the rows are the cards that appear
// in the plan; a type, a tag and a saved filter narrow them, and they sort by
// first appearance, by count or by title. "Highlight gaps" marks the chapters a
// card is absent from between its first and its last.
//
// Written (manuscript, M5; on unless turned off): beside what's planned, where
// each card is named or linked in the chapter's written text (the plan view's
// GET …/manuscript?cards=1). A bar under the cell's shape marks it, and every
// cell says which in words: "planned and written", "planned only", "written
// only". Cards only written get their rows too. A cell's details open the
// chapter at the first place the card is written.
//
// Only the cells on screen exist: rows and cells are created as they scroll into
// view and dropped as they leave, so 300 cards by 100 chapters stay quick. The
// grid follows the ARIA grid pattern (aria-rowcount, -colcount, -rowindex,
// -colindex, so a screen reader knows where it is among cells not drawn).
//
// Keyboard: one Tab stop on the active cell; arrows move, Home / End to a row's
// ends, Ctrl+Home / End to the corners, Page Up / Down by a screen. Enter or a
// click lists the cell's scenes under the grid (a scene there selects it in the
// details panel); on a card's name, Enter opens the card beside.
import { api } from "../api.js";
import { cardMark } from "../cardpicker.js";
import { announce, h, icon, toneStyle } from "../dom.js";
import { tagGroups, tagKey } from "../tags.js";
import { chapterLabel, sceneNumber, sceneTitle } from "./model.js";
import { ROLE_ORDER, roleLegend, rolesText, strongestRole } from "./parts.js";

const ROW = 30;        // px per card row
const COL = 30;        // px per chapter column
const HEAD_W = 220;    // the card-name column
const HEAD_H = 34;     // the chapter-number row
const OVERSCAN = 3;    // rows and columns drawn beyond the edges
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export class Matrix {
  constructor(view) {
    this.view = view;
    this.rows = [];             // [{id, doc, cells: Map(c -> {roles, scenes}), first, last, count}]
    this.drawnRows = new Map(); // row index -> {el, head, cells: Map(c -> el)}
    this.drawnHeads = new Map();// column index -> el
    this.active = { r: 0, c: -1 };
    this.filterIds = null;      // the saved filter's cards, once fetched
    this.filterFor = null;
    this.chosen = null;         // the cell whose scenes are listed

    const select = (label, onChange) => {
      const el = h("select", { class: "link-input", "aria-label": label });
      el.addEventListener("change", () => onChange(el.value));
      return el;
    };
    this.typeSelect = select("Card type", (value) => this.view.setting({ matrix_type: value }, value ? `Only ${this.typeName(value)} cards.` : "Every card type."));
    this.tagSelect = select("Tag", (value) => this.view.setting({ matrix_tag: value }, value ? `Only cards tagged ${value}.` : "Any tag."));
    this.filterSelect = select("Saved filter", (value) => this.view.setting({ matrix_filter: value }, value ? "Only that saved filter's cards." : "No saved filter."));
    this.sortSelect = select("Sort cards by", (value) => this.view.setting({ matrix_sort: value }, "Sorted."));
    this.sortSelect.append(h("option", { value: "first" }, "First appearance"), h("option", { value: "count" }, "Most scenes"),
      h("option", { value: "title" }, "Title"));
    this.gapsButton = h("button", { type: "button", class: "rel-mode", "aria-pressed": "false" }, "Highlight gaps");
    this.gapsButton.addEventListener("click", () => {
      const on = !this.view.doc.data.matrix_gaps;
      this.view.setting({ matrix_gaps: on }, on ? "Gaps highlighted: chapters a card misses between its first and last." : "Gaps not highlighted.");
    });
    this.writtenButton = h("button", { type: "button", class: "rel-mode", "aria-pressed": "true" }, "Written");
    this.writtenButton.addEventListener("click", () => {
      const on = this.view.doc.data.matrix_written === false;
      this.view.setting({ matrix_written: on }, on
        ? "Written shown: where each card is named in the chapters' text, beside what's planned."
        : "Written not shown: only what's planned.");
    });
    this.legend = h("div", { class: "mx-legend" });
    this.count = h("p", { class: "mx-count", "aria-live": "polite" });

    this.sizer = h("div", { class: "mx-sizer" });
    this.headRow = h("div", { class: "mx-headrow", role: "row", "aria-rowindex": "1" },
      h("div", { class: "mx-corner", role: "columnheader", "aria-colindex": "1" }, "Card"));
    this.sizer.append(this.headRow);
    this.grid = h("div", { class: "mx-scroll", role: "grid", "aria-label": "Cards by chapter", "aria-describedby": view.helpId("matrix") }, this.sizer);
    this.grid.addEventListener("scroll", () => this.schedulePaint(), { passive: true });
    this.grid.addEventListener("keydown", (event) => this.onKey(event));
    this.grid.addEventListener("click", (event) => this.onClick(event));
    this.grid.addEventListener("focusin", (event) => {
      const cell = event.target.closest("[data-r]");
      if (cell) this.active = { r: Number(cell.dataset.r), c: Number(cell.dataset.c) };
    });
    this.detail = h("section", { class: "mx-detail", "aria-live": "polite", hidden: true });
    this.empty = h("p", { class: "pl-empty mx-empty", hidden: true });
    this.root = h("div", { class: "pl-matrix" },
      h("div", { class: "mx-controls" }, this.typeSelect, this.tagSelect, this.filterSelect, this.sortSelect, this.gapsButton, this.writtenButton, this.count),
      this.legend, this.empty, this.grid, this.detail);
    this.resize = new ResizeObserver(() => this.schedulePaint());
    this.resize.observe(this.grid);
  }

  get store() {
    return this.view.ctx.store;
  }

  typeName(id) {
    return this.store.cardType(id)?.name || "that type of";
  }

  invalidate() {
    this.stale = true;
  }

  // --- the rows ---

  model() {
    const { data } = this.view.doc;
    const { store } = this;
    const byCard = new Map();
    data.chapters.forEach((chapter, c) => chapter.scenes.forEach((scene, s) => {
      const add = (id, role) => {
        if (!id || !store.getDoc("card", id)) return;  // ids of deleted cards are ignored
        let row = byCard.get(id);
        if (!row) byCard.set(id, row = { id, cells: new Map(), written: new Map(), first: [c, s], last: [c, s], count: 0, seen: null });
        let cell = row.cells.get(c);
        if (!cell) row.cells.set(c, cell = { roles: new Set(), scenes: [] });
        cell.roles.add(role);
        if (row.seen !== scene.id) {
          row.seen = scene.id;
          row.count += 1;
          cell.scenes.push({ scene, c, s, roles: new Set() });
        }
        cell.scenes.at(-1).roles.add(role);
        row.last = [c, s];
      };
      add(scene.pov, "pov");
      add(scene.place, "place");
      for (const id of scene.cards) add(id, "present");
    }));

    // Written: the cards each chapter's text names or links to.
    this.writtenOn = data.matrix_written !== false;
    if (this.writtenOn) {
      const written = this.view.manuscript?.cards || {};
      data.chapters.forEach((chapter, c) => {
        for (const [id, info] of Object.entries(written[chapter.id] || {})) {
          if (!store.getDoc("card", id)) continue;
          let row = byCard.get(id);
          if (!row) byCard.set(id, row = { id, cells: new Map(), written: new Map(), first: [c, -1], last: [c, -1], count: 0, seen: null });
          row.written.set(c, info);
          if (!row.count) {  // only written: its first and last are where it's written
            if (c < row.first[0]) row.first = [c, -1];
            if (c > row.last[0]) row.last = [c, -1];
          }
        }
      });
    }

    const problems = [];
    const tag = data.matrix_tag ? tagKey(data.matrix_tag) : "";
    const filtering = Boolean(data.matrix_filter) && store.getDoc("filter", data.matrix_filter);
    if (data.matrix_filter && !filtering) problems.push("the saved filter chosen no longer exists");
    if (data.matrix_type && !store.cardType(data.matrix_type)) problems.push("the card type chosen no longer exists");
    let rows = [...byCard.values()].map((row) => ({ ...row, doc: store.getDoc("card", row.id) })).filter(({ doc }) =>
      (!data.matrix_type || !store.cardType(data.matrix_type) || doc.type === data.matrix_type)
      && (!tag || (doc.tags || []).some((t) => tagKey(t) === tag))
      && (!filtering || !this.filterIds || this.filterIds.has(doc.id)));
    const byTitle = (a, b) => a.doc.title.localeCompare(b.doc.title, undefined, { sensitivity: "base" });
    const byFirst = (a, b) => a.first[0] - b.first[0] || a.first[1] - b.first[1] || byTitle(a, b);
    rows.sort(data.matrix_sort === "title" ? byTitle : data.matrix_sort === "count" ? (a, b) => b.count - a.count || byFirst(a, b) : byFirst);
    this.rows = rows;
    this.appearing = byCard.size;
    this.problems = problems;
    if (filtering && this.filterFor !== data.matrix_filter) this.loadFilter(data.matrix_filter);
  }

  async loadFilter(id) {
    this.filterFor = id;
    this.filterIds = null;
    try {
      const answer = await api.get(`/api/worlds/${encodeURIComponent(this.store.worldId)}/documents/${encodeURIComponent(id)}/results`);
      if (this.filterFor !== id) return;
      this.filterIds = new Set(answer.rows.map((row) => row.id));
      if (this.root.isConnected) this.update();
    } catch {
      this.filterIds = null;
    }
  }

  // --- drawing ---

  update() {
    const { data } = this.view.doc;
    const { store } = this;
    const hadFocus = this.grid.contains(document.activeElement);
    this.model();

    // Controls follow the plan's settings.
    const option = (value, label) => h("option", { value }, label);
    // (No null among replaceChildren's arguments: it would be written as "null".)
    this.typeSelect.replaceChildren(...[option("", "Any type"), ...(store.world?.card_types || []).map((t) => option(t.id, t.name)),
      data.matrix_type && !store.cardType(data.matrix_type) ? option(data.matrix_type, "Deleted type") : null].filter(Boolean));
    this.typeSelect.value = data.matrix_type;
    const tags = tagGroups(store).slice(0, 60);
    this.tagSelect.replaceChildren(...[option("", "Any tag"), ...tags.map((g) => option(g.tag, `#${g.tag}`)),
      data.matrix_tag && !tags.some((g) => g.tag === data.matrix_tag) ? option(data.matrix_tag, `#${data.matrix_tag}`) : null].filter(Boolean));
    this.tagSelect.value = data.matrix_tag;
    const filters = [...store.documents.values()].filter((d) => d.kind === "filter").sort((a, b) => a.title.localeCompare(b.title));
    this.filterSelect.replaceChildren(...[option("", "No saved filter"), ...filters.map((d) => option(d.id, d.title)),
      data.matrix_filter && !filters.some((d) => d.id === data.matrix_filter) ? option(data.matrix_filter, "Deleted saved filter") : null].filter(Boolean));
    this.filterSelect.value = data.matrix_filter;
    this.sortSelect.value = data.matrix_sort;
    this.gapsButton.setAttribute("aria-pressed", String(data.matrix_gaps));
    this.gapsButton.classList.toggle("is-on", data.matrix_gaps);
    this.writtenButton.setAttribute("aria-pressed", String(this.writtenOn));
    this.writtenButton.classList.toggle("is-on", this.writtenOn);
    this.legend.replaceChildren(roleLegend({ gap: true, written: this.writtenOn }));

    const narrowed = this.rows.length !== this.appearing;
    const what = this.writtenOn ? "planned or written" : "that appear";
    this.count.textContent = [
      narrowed ? `${this.rows.length} of ${plural(this.appearing, "card")} ${what}` : `${plural(this.rows.length, "card")} ${this.writtenOn ? what : "appear"}`,
      `${plural(data.chapters.length, "chapter")}`,
      ...this.problems.map((p) => `Ignored: ${p}`),
    ].join(" · ");
    this.empty.hidden = this.rows.length > 0;
    this.empty.textContent = this.appearing ? "No card that appears here matches."
      : this.writtenOn ? "No card is planned or written in this plan yet." : "No card appears in this plan yet.";
    this.grid.hidden = !this.rows.length;

    const cols = data.chapters.length;
    this.grid.setAttribute("aria-rowcount", String(this.rows.length + 1));
    this.grid.setAttribute("aria-colcount", String(cols + 1));
    this.sizer.style.width = `${HEAD_W + cols * COL}px`;
    this.sizer.style.height = `${HEAD_H + this.rows.length * ROW}px`;
    // What's drawn is redrawn only when what it shows changed (a save that changed
    // nothing here, such as the answer to a settings change, leaves the cells be).
    const signature = JSON.stringify([data.matrix_gaps, this.writtenOn, data.chapters.map((chapter, c) => chapterLabel(chapter, c)),
      Object.keys(this.view.manuscript?.chapters || {}),
      this.rows.map((row) => [row.id, row.doc.title, row.doc.type, row.doc.thumb || "", row.count,
        [...row.cells].map(([c, cell]) => [c, [...cell.roles].sort(), cell.scenes.length]),
        [...row.written].map(([c, info]) => [c, info.count])])]);
    if (signature !== this.signature || this.stale) {
      for (const row of this.drawnRows.values()) row.el.remove();
      this.drawnRows.clear();
      for (const head of this.drawnHeads.values()) head.remove();
      this.drawnHeads.clear();
    }
    this.signature = signature;
    this.stale = false;
    this.active.r = Math.min(this.active.r, Math.max(0, this.rows.length - 1));
    this.active.c = Math.min(this.active.c, cols - 1);
    this.paint();
    if (this.chosen) this.showCell(this.chosen.id, this.chosen.c, { quiet: true });
    if (hadFocus) this.focusActive();
  }

  schedulePaint() {
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = null;
      this.paint();
    });
  }

  range() {
    const { scrollTop, scrollLeft, clientHeight, clientWidth } = this.grid;
    const cols = this.view.doc.data.chapters.length;
    const r0 = Math.max(0, Math.floor(scrollTop / ROW) - OVERSCAN);
    const r1 = Math.min(this.rows.length - 1, Math.ceil((scrollTop + clientHeight) / ROW) + OVERSCAN);
    const c0 = Math.max(0, Math.floor(scrollLeft / COL) - OVERSCAN);
    const c1 = Math.min(cols - 1, Math.ceil((scrollLeft + clientWidth - HEAD_W) / COL) + OVERSCAN);
    return { r0, r1, c0, c1 };
  }

  paint() {
    if (!this.view.doc || !this.root.isConnected) return;
    const { data } = this.view.doc;
    const { r0, r1, c0, c1 } = this.range();
    const keepCol = (c) => (c >= c0 && c <= c1) || c === this.active.c;
    const keepRow = (r) => (r >= r0 && r <= r1) || r === this.active.r;

    // Column headings.
    for (const [c, el] of this.drawnHeads) if (!keepCol(c)) { el.remove(); this.drawnHeads.delete(c); }
    for (let c = c0; c <= c1; c++) if (!this.drawnHeads.has(c)) this.drawHead(c, data.chapters[c]);
    if (!this.drawnHeads.has(this.active.c) && data.chapters[this.active.c]) this.drawHead(this.active.c, data.chapters[this.active.c]);

    // Rows, and their cells.
    for (const [r, row] of this.drawnRows) if (!keepRow(r)) { row.el.remove(); this.drawnRows.delete(r); }
    const wanted = new Set();
    for (let r = r0; r <= r1; r++) wanted.add(r);
    if (this.rows[this.active.r]) wanted.add(this.active.r);
    for (const r of wanted) {
      const row = this.drawnRows.get(r) || this.drawRow(r);
      for (const [c, el] of row.cells) if (!keepCol(c)) { el.remove(); row.cells.delete(c); }
      for (let c = c0; c <= c1; c++) if (!row.cells.has(c)) this.drawCell(row, r, c);
      if (this.active.c >= 0 && !row.cells.has(this.active.c) && this.active.c < data.chapters.length) this.drawCell(row, r, this.active.c);
    }
    this.markActive();
  }

  drawHead(c, chapter) {
    const label = chapterLabel(chapter, c);
    const el = h("div", { class: "mx-colhead", role: "columnheader", "aria-colindex": String(c + 2), "aria-label": label, title: label,
      style: { left: `${HEAD_W + c * COL}px` } }, String(c + 1));
    this.headRow.append(el);
    this.drawnHeads.set(c, el);
  }

  drawRow(r) {
    const { doc, count, written } = this.rows[r];
    const type = this.store.cardType(doc.type);
    const writtenIn = this.writtenOn && written.size ? `, written in ${plural(written.size, "chapter")}` : "";
    const head = h("div", { class: "mx-rowhead", role: "rowheader", tabindex: "-1", "aria-colindex": "1",
      "aria-label": `${doc.title}, ${plural(count, "scene")}${writtenIn}`, title: `${doc.title} (Enter opens it beside)`,
      dataset: { r, c: -1, card: doc.id }, style: toneStyle(type) },
    h("span", { class: "mx-mark", "aria-hidden": "true" }, cardMark(this.store, doc)),
    h("span", { class: "mx-name", "aria-hidden": "true" }, doc.title),
    h("span", { class: "mx-n", "aria-hidden": "true" }, String(count)));
    const el = h("div", { class: "mx-row", role: "row", "aria-rowindex": String(r + 2), style: { top: `${HEAD_H + r * ROW}px` } }, head);
    this.sizer.append(el);
    const row = { el, head, cells: new Map() };
    this.drawnRows.set(r, row);
    return row;
  }

  // A cell in words: what's planned (roles, scenes) and, with Written on, whether
  // the chapter's text names the card ("planned and written", "planned only",
  // "written only").
  cellWords(data, c) {
    const cell = data.cells.get(c);
    const written = this.writtenOn ? data.written.get(c) : null;
    const chapter = this.view.doc.data.chapters[c];
    const where = chapterLabel(chapter, c);
    const times = written ? plural(written.count, "time") : "";
    if (cell) {
      const planned = `${rolesText([...cell.roles])}, ${plural(cell.scenes.length, "scene")}`;
      if (!this.writtenOn) return `${where}: ${planned}`;
      if (written) return `${where}: ${planned}; planned and written (${times})`;
      const hasText = Boolean(this.view.manuscript?.chapters?.[chapter.id]);
      return `${where}: ${planned}; planned only${hasText ? "" : " (nothing written yet)"}`;
    }
    if (written) return `${where}: written only (${times}), not planned`;
    const gap = this.view.doc.data.matrix_gaps && data.count > 0 && c > data.first[0] && c < data.last[0];
    return `${where}: absent${gap ? ", a gap" : ""}`;
  }

  drawCell(row, r, c) {
    const data = this.rows[r];
    const cell = data.cells.get(c);
    const roles = cell ? [...cell.roles] : [];
    const written = this.writtenOn && data.written.has(c);
    const gap = !cell && !written && this.view.doc.data.matrix_gaps && data.count > 0 && c > data.first[0] && c < data.last[0];
    const label = this.cellWords(data, c);
    const el = h("div", { class: `mx-cell ap-mark is-${strongestRole(roles)}${gap ? " is-gap" : ""}${written ? " is-written" : ""}`, role: "gridcell", tabindex: "-1",
      "aria-colindex": String(c + 2), "aria-label": label, title: `${data.doc.title} · ${label}`, dataset: { r, c },
      style: { left: `${HEAD_W + c * COL}px` } },
    written ? h("span", { class: "mx-written", "aria-hidden": "true" }) : null);
    row.el.append(el);
    row.cells.set(c, el);
  }

  // --- the active cell ---

  cellEl(r, c) {
    const row = this.drawnRows.get(r);
    return row ? (c < 0 ? row.head : row.cells.get(c)) : null;
  }

  markActive() {
    for (const el of this.grid.querySelectorAll('[tabindex="0"]')) el.setAttribute("tabindex", "-1");
    this.cellEl(this.active.r, this.active.c)?.setAttribute("tabindex", "0");
  }

  // Scroll the active cell into view (beyond the sticky heads), draw, focus.
  focusActive() {
    if (!this.rows.length) return false;
    const { r, c } = this.active;
    const g = this.grid;
    const top = r * ROW;  // within the rows area, under the sticky heading row
    if (top < g.scrollTop) g.scrollTop = top;
    else if (top + ROW > g.scrollTop + g.clientHeight - HEAD_H) g.scrollTop = top + ROW - g.clientHeight + HEAD_H;
    if (c >= 0) {
      const left = c * COL;
      if (left < g.scrollLeft) g.scrollLeft = left;
      else if (left + COL > g.scrollLeft + g.clientWidth - HEAD_W) g.scrollLeft = left + COL - g.clientWidth + HEAD_W;
    }
    this.paint();
    const el = this.cellEl(r, c);
    el?.focus({ preventScroll: true });
    return Boolean(el);
  }

  focusCurrent() {
    return this.focusActive();
  }

  // From the planner: a scene key ("scene:<id>") isn't a cell; land on the grid.
  focusKey() {
    return this.focusActive();
  }

  onKey(event) {
    const from = event.target.closest("[data-r]");
    if (!from) return;
    const cols = this.view.doc.data.chapters.length;
    const page = Math.max(1, Math.floor((this.grid.clientHeight - HEAD_H) / ROW) - 1);
    let r = Number(from.dataset.r);
    let c = Number(from.dataset.c);
    switch (event.key) {
      case "ArrowDown": r += 1; break;
      case "ArrowUp": r -= 1; break;
      case "ArrowRight": c += 1; break;
      case "ArrowLeft": c -= 1; break;
      case "PageDown": r += page; break;
      case "PageUp": r -= page; break;
      case "Home": if (event.ctrlKey) r = 0; c = -1; break;
      case "End": if (event.ctrlKey) r = this.rows.length - 1; c = cols - 1; break;
      case "Enter":
      case " ":
        event.preventDefault();
        if (c < 0) this.view.ctx.open("card", this.rows[r].id, { beside: true });
        else this.showCell(this.rows[r].id, c);
        return;
      default:
        return;
    }
    event.preventDefault();
    this.active = { r: Math.max(0, Math.min(r, this.rows.length - 1)), c: Math.max(-1, Math.min(c, cols - 1)) };
    this.focusActive();
  }

  onClick(event) {
    const cell = event.target.closest("[data-r]");
    if (!cell) return;
    this.active = { r: Number(cell.dataset.r), c: Number(cell.dataset.c) };
    this.markActive();
    if (this.active.c < 0) this.view.ctx.open("card", this.rows[this.active.r].id, { beside: true });
    else this.showCell(this.rows[this.active.r].id, this.active.c);
  }

  // List a cell's scenes under the grid; each selects its scene in the planner.
  showCell(cardId, c, { quiet = false } = {}) {
    const row = this.rows.find((x) => x.id === cardId);
    const chapter = this.view.doc.data.chapters[c];
    if (!row || !chapter) {
      this.chosen = null;
      this.detail.hidden = true;
      return;
    }
    this.chosen = { id: cardId, c };
    const cell = row.cells.get(c);
    const where = chapterLabel(chapter, c);
    // Written (M5): how the chapter's text names the card, and a way there.
    const written = this.writtenOn ? row.written.get(c) : null;
    const writtenPart = () => {
      if (!this.writtenOn) return [];
      if (!written) {
        const hasText = Boolean(this.view.manuscript?.chapters?.[chapter.id]);
        return [h("p", { class: "pl-empty" }, hasText ? "Not named in the chapter's written text." : "Nothing written in this chapter yet.")];
      }
      const open = h("button", { type: "button", class: "button ghost small" }, icon("pen", "icon small"), "Open the chapter there");
      open.addEventListener("click", () => this.view.ctx.open("chapter", `${this.view.id}~${chapter.id}`, {
        focus: { at: written.at, length: written.length }, state: { title: where } }));
      const split = [written.links ? plural(written.links, "link") : "", written.names ? `${written.names.toLocaleString()} by name` : ""].filter(Boolean).join(", ");
      return [h("p", { class: "mx-written-line" }, `Written ${plural(written.count, "time")} (${split}). `, open)];
    };
    const close = h("button", { type: "button", class: "icon-button", "aria-label": "Close the list" }, icon("x", "icon small"));
    close.addEventListener("click", () => {
      this.chosen = null;
      this.detail.hidden = true;
      this.focusActive();
    });
    let summary;
    if (cell) {
      const items = cell.scenes.map(({ scene, c: ci, s, roles }) => {
        const button = h("button", { type: "button", class: "ref", dataset: { scene: scene.id } },
          `${sceneNumber(ci, s)} ${sceneTitle(scene)}`);
        button.addEventListener("click", () => this.view.select({ kind: "scene", id: scene.id }));
        return h("li", {}, button, h("span", { class: "relation" }, ` · ${rolesText(ROLE_ORDER.filter((x) => roles.has(x)))}`));
      });
      summary = `${row.doc.title} in ${where}: ${plural(cell.scenes.length, "scene")}${written ? `, written ${plural(written.count, "time")}` : ""}.`;
      this.detail.replaceChildren(h("div", { class: "mx-detail-head" }, h("h4", {}, `${row.doc.title} in ${where}`), close),
        h("ul", { class: "link-list" }, items), ...writtenPart());
    } else if (written) {
      summary = `${row.doc.title} isn't planned in ${where}, and is written there ${plural(written.count, "time")}.`;
      this.detail.replaceChildren(h("div", { class: "mx-detail-head" }, h("h4", {}, `${row.doc.title} in ${where}`), close),
        h("p", { class: "pl-empty" }, "Not planned in this chapter (written only)."), ...writtenPart());
    } else {
      const gap = row.count > 0 && c > row.first[0] && c < row.last[0];
      summary = `${row.doc.title} doesn't appear in ${where}${gap ? ", between its first and last chapters" : ""}.`;
      this.detail.replaceChildren(h("div", { class: "mx-detail-head" }, h("h4", {}, `${row.doc.title} in ${where}`), close),
        h("p", { class: "pl-empty" }, summary));
    }
    this.detail.hidden = false;
    if (!quiet) announce(summary);
  }

  destroy() {
    cancelAnimationFrame(this.frame);
    this.resize.disconnect();
    this.root.remove();
  }
}
