// Saved filters: named documents holding a filter spec (app/filters.py
// FilterSpec). The pane shows the spec, edited in place at the top, and the cards
// it matches below, live.
//
// Editing: every change saves after SAVE_DELAY as one PATCH, last write wins (as
// for relation trees), and the results are fetched again from the unsaved spec
// (POST /filter) after PREVIEW_DELAY, discarding answers that arrive out of
// order. Card changes anywhere refresh the results too.
//
// Results: a count, a sort, and rows with the type icon, title, tags and (for a
// text query) where it matched, with the matched text emphasised from the
// server's ranges. The rows are one Tab stop (arrow keys inside); Enter or click
// opens, Ctrl opens beside, and a row can be dragged onto a canvas like a
// sidebar card.
import { api, urls } from "../api.js";
import { chipEditor } from "../chips.js";
import { createDoc, docMenuItems, docUrl, renameDoc } from "../docactions.js";
import { announce, emphasised, h, icon, toneStyle, typeIcon, uid } from "../dom.js";
import { DRAG_TYPE } from "../sidebar.js";
import { adoptTag, cleanTag, MAX_TAG, suggestTags, tagKey } from "../tags.js";
import { tagCardButton } from "../tagcards.js";
import { registerKind } from "./index.js";

const SAVE_DELAY = 600;    // ms, as for cards and trees
const PREVIEW_DELAY = 250; // ms after an edit
const REFRESH_DELAY = 500; // ms after a card changes somewhere
const FIRST_ROWS = 200;    // rows drawn before "Show all"
const MAX_CONDITIONS = 6;
const NO_FOLDER = "none";  // app/filters.py NO_FOLDER
const CARD_EVENTS = ["card", "cards", "card-removed", "documents-refreshed", "world"];

// Mirrors app/filters.py FilterSpec defaults, OPS and KIND_OPS.
export const DEFAULT_SPEC = {
  query: "", types: [], tags: [], tag_mode: "any", folder: "", visibility: "all",
  relations: "any", image: "any", references: "any", plans: "any", plan_id: "", updated_within: null, conditions: [], sort: "title",
};
const OPS = {
  contains: "contains", equals: "is exactly", is: "is", is_any: "is any of", is_not: "is not",
  eq: "=", lt: "<", gt: ">", is_type: "is a card of type", empty: "is empty", not_empty: "has a value",
};
const KIND_OPS = {
  text: ["contains", "equals"], longtext: ["contains", "equals"],
  select: ["is", "is_any", "is_not"], multiselect: ["is", "is_any", "is_not"],
  boolean: ["is"], number: ["eq", "lt", "gt"], card_ref: ["is", "is_type"], card_refs: ["is", "is_type"], date: [], world_date: [],
};
const ANY_KIND = ["empty", "not_empty"];
const SORTS = { title: "Title", updated: "Recently updated", type: "Type", created: "Recently created" };

const titleOf = (ctx, id) => ctx.store.getDoc("filter", id)?.title || "this filter";
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const copy = (spec) => JSON.parse(JSON.stringify(spec));

class FilterView {
  constructor(container, id, ctx) {
    this.container = container;
    this.id = id;
    this.ctx = ctx;
    this.uid = uid("fl-");
    this.spec = null;
    this.pending = null;      // spec waiting to be saved
    this.saveTimer = null;
    this.previewTimer = null;
    this.seq = 0;             // newest results request
    this.result = null;
    this.showAll = false;
    this.focusRow = null;     // card id of the results' Tab stop
    this.announceNext = false;
    this.message = h("p", { class: "pane-message" }, "Loading…");
    container.append(this.message);

    const { store } = ctx;
    const view = this;
    this.flusher = { flush: () => view.flush(), get pending() { return Boolean(view.pending); } };
    store.flushers.add(this.flusher);
    this.onDocument = (event) => {
      const { doc, origin } = event.detail;
      if (doc.id !== id || origin === this || this.pending || !this.spec) return;
      this.spec = { ...copy(DEFAULT_SPEC), ...copy(doc.data) };
      this.renderEditor();
      this.preview(0);
    };
    // Cards changed, appeared or went (here or in another window). Not plain
    // "documents": that also fires for this filter's own saves.
    this.onCards = () => { if (this.spec) this.preview(REFRESH_DELAY); };
    store.addEventListener("document", this.onDocument);
    for (const type of CARD_EVENTS) store.addEventListener(type, this.onCards);

    Promise.all([api.get(docUrl(ctx, id)), api.get(`${docUrl(ctx, id)}/results`)])
      .then(([doc, result]) => {
        if (this.destroyed) return;
        this.spec = { ...copy(DEFAULT_SPEC), ...copy(doc.data) };
        this.build();
        this.showResults(result);
        if (this.wantFocus) this.focus();
      })
      .catch((error) => {
        this.message.textContent = `Couldn't open this filter. ${error.message}`;
      });
  }

  get store() {
    return this.ctx.store;
  }

  // --- saving and fetching ---

  changed({ rerender = false } = {}) {
    if (rerender) this.renderEditor();
    this.pending = copy(this.spec);
    clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(() => this.flush(), SAVE_DELAY);
    this.announceNext = true;
    this.preview(PREVIEW_DELAY);
  }

  async flush() {
    clearTimeout(this.saveTimer);
    if (!this.pending) return;
    const data = this.pending;
    this.pending = null;
    try {
      this.store.setDocument(await api.patch(docUrl(this.ctx, this.id), { data }), this);
    } catch (error) {
      this.ctx.notify(`Couldn't save “${titleOf(this.ctx, this.id)}”. ${error.message}`, {
        action: "Retry",
        run: () => {
          this.pending ??= data;
          this.flush();
        },
      });
    }
  }

  preview(delay) {
    clearTimeout(this.previewTimer);
    this.previewTimer = setTimeout(() => this.fetchResults(), delay);
  }

  async fetchResults() {
    const seq = ++this.seq;
    try {
      const result = await api.post(`${urls.world(this.store.worldId)}/filter`, { spec: this.spec });
      if (seq !== this.seq || this.destroyed) return;  // a newer request is on its way
      this.showResults(result);
    } catch (error) {
      if (seq !== this.seq || this.destroyed) return;
      this.problems.replaceChildren(h("li", {}, icon("alert", "icon small"), `Couldn't show the results. ${error.message}`));
    }
  }

  // --- building ---

  build() {
    this.message.remove();
    this.editor = h("section", { class: "fl-editor", "aria-label": "Filter" });
    const countId = `${this.uid}-count`;
    this.count = h("h2", { class: "fl-count", id: countId });
    this.sortSelect = h("select", { class: "fl-select", id: `${this.uid}-sort`, dataset: { fk: "sort" } },
      Object.entries(SORTS).map(([value, label]) => h("option", { value }, label)));
    this.sortSelect.addEventListener("change", () => {
      this.spec.sort = this.sortSelect.value;
      this.changed();
    });
    this.problems = h("ul", { class: "fl-problems", "aria-label": "Ignored parts of this filter" });
    this.list = h("ul", { class: "fl-list", role: "list", "aria-labelledby": countId });
    this.more = h("button", { type: "button", class: "button ghost small fl-more", hidden: true });
    this.more.addEventListener("click", () => {
      this.showAll = true;
      this.renderRows();
    });
    this.results = h("section", { class: "fl-results", "aria-label": "Matching cards" },
      h("div", { class: "fl-results-head" }, this.count,
        h("label", { class: "fl-sort", for: `${this.uid}-sort` }, "Sort", this.sortSelect)),
      this.problems, this.list, this.more);
    this.root = h("div", { class: "fl-view" }, this.editor, this.results);
    this.container.append(this.root);
    this.enableRows();
    this.renderEditor();
  }

  // The editor is rebuilt for structural changes (types, conditions); typing in a
  // field never rebuilds it. Focus goes back to the control with the same key.
  renderEditor() {
    if (!this.editor) return;
    const active = this.editor.contains(document.activeElement) ? document.activeElement : null;
    const focusKey = active?.dataset.fk;
    const selection = active && "selectionStart" in active && active.type !== "number"
      ? [active.selectionStart, active.selectionEnd] : null;
    const spec = this.spec;
    const world = this.store.world;
    const types = world?.card_types || [];
    const known = new Set(types.map((t) => t.id));
    const id = (name) => `${this.uid}-${name}`;

    // Text
    const query = h("input", { type: "search", class: "fl-input fl-query", id: id("query"), value: spec.query,
      maxlength: 200, autocomplete: "off", placeholder: "Anywhere in the card", dataset: { fk: "query" } });
    query.addEventListener("input", () => {
      spec.query = query.value;
      this.changed();
    });

    // Card types
    const typeButtons = types.map((type) => {
      const on = spec.types.includes(type.id);
      const button = h("button", { type: "button", class: "chip-toggle fl-type", "aria-pressed": String(on), dataset: { fk: `type:${type.id}` },
        style: toneStyle(type) }, typeIcon(type, "icon small"), type.name);
      button.addEventListener("click", () => {
        spec.types = on ? spec.types.filter((t) => t !== type.id) : [...spec.types, type.id];
        this.changed({ rerender: true });
      });
      return button;
    });
    const missingTypes = spec.types.filter((t) => !known.has(t)).map((t) => this.missingChip(
      `Deleted type “${t}”`, `type-missing:${t}`, () => {
        spec.types = spec.types.filter((x) => x !== t);
        this.changed({ rerender: true });
      }));

    // Tags
    const store = this.store;
    this.tags = chipEditor({
      label: "Tags", singular: "tag", iconName: "hash", className: "tags fl-tags",
      onChange: (tags) => {
        spec.tags = tags;
        this.changed();
      },
      maxLength: MAX_TAG + 1,
      normalize: (text) => {
        const tag = cleanTag(text.replace(/,/g, " "));
        if (tag.length > MAX_TAG) return { error: `A tag can be at most ${MAX_TAG} characters.` };
        return { value: tag && adoptTag(store, tag) };
      },
      same: (a, b) => tagKey(a) === tagKey(b),
      suggest: (text, values) => suggestTags(store, text, values),
    });
    this.tags.update(spec.tags);
    const modeButtons = ["any", "all"].map((mode) => {
      const button = h("button", { type: "button", class: "fl-seg", "aria-pressed": String(spec.tag_mode === mode), dataset: { fk: `mode:${mode}` } },
        mode === "any" ? "Any" : "All");
      button.addEventListener("click", () => {
        spec.tag_mode = mode;
        this.changed({ rerender: true });
      });
      return button;
    });

    // Folder, visibility, relations, picture, updated
    const folders = this.store.folders();
    const folderMissing = spec.folder && spec.folder !== NO_FOLDER && !folders.some((f) => f.id === spec.folder);
    const folder = this.select("folder", "Folder", spec.folder, [
      ["", "Any folder"], [NO_FOLDER, "Not in a folder"], ...folders.map((f) => [f.id, f.name]),
      ...(folderMissing ? [[spec.folder, "Deleted folder"]] : []),
    ], (value) => { spec.folder = value; this.changed(); });
    const visibility = this.select("visibility", "Shown to readers", spec.visibility,
      [["all", "Visible or hidden"], ["visible", "Visible only"], ["hidden", "Hidden only"]],
      (value) => { spec.visibility = value; this.changed(); });
    const relations = this.select("relations", "Relations", spec.relations,
      [["any", "With or without"], ["has", "Has relations"], ["none", "No relations"]],
      (value) => { spec.relations = value; this.changed(); });
    const image = this.select("image", "Picture", spec.image,
      [["any", "With or without"], ["has", "Has a picture"], ["none", "No picture"]],
      (value) => { spec.image = value; this.changed(); });
    // Named in other text or by a tag on another card (app/mentions.py).
    const references = this.select("references", "Referenced", spec.references,
      [["any", "With or without"], ["has", "Referenced somewhere"], ["none", "Isn't referenced anywhere"]],
      (value) => { spec.references = value; this.changed(); });
    // Where cards appear in story plans (app/appearances.py): one choice for both keys.
    const planDocs = [...this.store.documents.values()].filter((d) => d.kind === "plan").sort((a, b) => a.title.localeCompare(b.title));
    const planGone = spec.plans === "in" && spec.plan_id && !planDocs.some((d) => d.id === spec.plan_id);
    const plans = this.select("plans", "Story plans", spec.plans === "in" ? `in:${spec.plan_id}` : spec.plans,
      [["any", "In plans or not"], ["none", "Appears in no scene"],
        ...planDocs.map((d) => [`in:${d.id}`, `Appears in ${d.title}`]),
        ...(planGone ? [[`in:${spec.plan_id}`, "Appears in a deleted plan"]] : [])],
      (value) => {
        spec.plans = value.startsWith("in:") ? "in" : value;
        spec.plan_id = value.startsWith("in:") ? value.slice(3) : "";
        this.changed();
      });
    const days = h("input", { type: "number", class: "fl-input fl-days", id: id("days"), min: 1, max: 36500, step: 1,
      value: spec.updated_within ?? "", placeholder: "any", dataset: { fk: "days" }, "aria-describedby": id("days-unit") });
    days.addEventListener("input", () => {
      const n = Number.parseInt(days.value, 10);
      spec.updated_within = Number.isFinite(n) && n >= 1 ? Math.min(n, 36500) : null;
      this.changed();
    });

    this.editor.replaceChildren(
      h("div", { class: "fl-field fl-wide" }, h("label", { for: id("query") }, "Text"), query),
      h("div", { class: "fl-field fl-wide", role: "group", "aria-labelledby": id("types") },
        h("span", { class: "fl-label", id: id("types") }, "Card types"),
        h("div", { class: "chip-toggles" }, typeButtons, missingTypes,
          types.length ? null : h("span", { class: "fl-note" }, "This world has no card types."))),
      h("div", { class: "fl-field fl-wide fl-tag-field" },
        h("span", { class: "fl-label", "aria-hidden": "true" }, "Tags"), this.tags.root,
        h("div", { class: "fl-segs", role: "group", "aria-label": "Match tags" }, h("span", { class: "fl-seg-label", "aria-hidden": "true" }, "Match"), modeButtons)),
      h("div", { class: "fl-grid" }, folder, visibility, relations, image, references, plans,
        h("div", { class: "fl-field" }, h("label", { for: id("days") }, "Saved in the last"),
          h("span", { class: "fl-days-row" }, days, h("span", { id: id("days-unit"), class: "fl-unit" }, "days")))),
      this.conditionsBlock(),
    );

    if (focusKey) {
      const again = this.editor.querySelector(`[data-fk="${CSS.escape(focusKey)}"]`);
      if (again) {
        again.focus({ preventScroll: true });
        if (selection && "setSelectionRange" in again) {
          try { again.setSelectionRange(...selection); } catch { /* not a text field */ }
        }
      }
    }
    this.sortSelect.value = spec.sort;
  }

  select(key, label, value, options, onChange) {
    const selectId = `${this.uid}-${key}`;
    const el = h("select", { class: "fl-select", id: selectId, dataset: { fk: key } },
      options.map(([v, text]) => h("option", { value: v }, text)));
    el.value = value;
    el.addEventListener("change", () => onChange(el.value));
    return h("div", { class: "fl-field" }, h("label", { for: selectId }, label), el);
  }

  missingChip(text, fk, remove) {
    const button = h("button", { type: "button", class: "chip-remove", "aria-label": `Remove ${text}`, title: "Remove", dataset: { fk } },
      icon("x", "icon small"));
    button.addEventListener("click", remove);
    return h("span", { class: "chip fl-missing" }, icon("alert", "icon small"), h("span", {}, text), button);
  }

  // --- property conditions (only with exactly one card type) ---

  conditionsBlock() {
    const spec = this.spec;
    const known = (this.store.world?.card_types || []).filter((t) => spec.types.includes(t.id));
    const type = known.length === 1 ? known[0] : null;
    if (!type) {
      const kept = spec.conditions.length;
      return h("div", { class: "fl-conditions" },
        h("p", { class: "fl-note" }, kept
          ? `${plural(kept, "property condition is", "property conditions are")} kept for when exactly one card type is chosen.`
          : "Choose exactly one card type to filter on its properties."));
    }
    const headId = `${this.uid}-conds`;
    const add = h("button", { type: "button", class: "button ghost small", dataset: { fk: "cond-add" },
      disabled: spec.conditions.length >= MAX_CONDITIONS }, icon("plus", "icon small"), "Add condition");
    add.addEventListener("click", () => {
      const field = type.fields[0];
      spec.conditions.push({ field: field?.key || "", op: field ? this.opsFor(field)[0] : "", value: null });
      this.changed({ rerender: true });
      this.editor.querySelector(`[data-fk="cond:${spec.conditions.length - 1}:field"]`)?.focus();
    });
    return h("div", { class: "fl-conditions", role: "group", "aria-labelledby": headId },
      h("h3", { class: "fl-cond-head", id: headId }, `Properties of ${type.name}`),
      spec.conditions.length
        ? h("ol", { class: "fl-cond-list" }, spec.conditions.map((cond, index) => this.conditionRow(type, cond, index)))
        : null,
      type.fields.length ? add : h("p", { class: "fl-note" }, `${type.name} has no properties.`),
      spec.conditions.length >= MAX_CONDITIONS ? h("p", { class: "fl-note" }, `At most ${MAX_CONDITIONS} conditions.`) : null);
  }

  opsFor(field) {
    return [...(KIND_OPS[field.kind] || []), ...ANY_KIND];
  }

  conditionRow(type, cond, index) {
    const spec = this.spec;
    const fk = (part) => `cond:${index}:${part}`;
    const n = index + 1;
    const field = type.fields.find((f) => f.key === cond.field) || null;
    const fieldSelect = h("select", { class: "fl-select", "aria-label": `Condition ${n}: property`, dataset: { fk: fk("field") } },
      type.fields.map((f) => h("option", { value: f.key }, f.label)),
      field ? null : h("option", { value: cond.field }, `Deleted property “${cond.field}”`));
    fieldSelect.value = cond.field;
    fieldSelect.addEventListener("change", () => {
      const next = type.fields.find((f) => f.key === fieldSelect.value);
      spec.conditions[index] = { field: fieldSelect.value, op: next ? this.opsFor(next)[0] : "", value: null };
      this.changed({ rerender: true });
    });

    const parts = [fieldSelect];
    if (field) {
      const ops = this.opsFor(field);
      const opSelect = h("select", { class: "fl-select", "aria-label": `Condition ${n}: test`, dataset: { fk: fk("op") } },
        ops.map((op) => h("option", { value: op }, OPS[op])));
      opSelect.value = ops.includes(cond.op) ? cond.op : ops[0];
      if (!ops.includes(cond.op)) cond.op = ops[0];
      opSelect.addEventListener("change", () => {
        const wasList = cond.op === "is_any";
        cond.op = opSelect.value;
        if (ANY_KIND.includes(cond.op) || wasList !== (cond.op === "is_any") || cond.op === "is_type" || (field.kind === "card_ref" || field.kind === "card_refs")) cond.value = null;
        this.changed({ rerender: true });
      });
      parts.push(opSelect);
      if (!ANY_KIND.includes(cond.op)) parts.push(this.valueControl(field, cond, n, fk("value")));
    } else {
      parts.push(h("span", { class: "fl-note" }, icon("alert", "icon small"), "Ignored: this property no longer exists."));
    }
    const remove = h("button", { type: "button", class: "icon-button", "aria-label": `Remove condition ${n}`, title: "Remove", dataset: { fk: fk("remove") } },
      icon("x", "icon small"));
    remove.addEventListener("click", () => {
      spec.conditions.splice(index, 1);
      this.changed({ rerender: true });
      (this.editor.querySelector(`[data-fk="${CSS.escape(`cond:${Math.min(index, spec.conditions.length - 1)}:field`)}"]`)
        || this.editor.querySelector('[data-fk="cond-add"]'))?.focus();
    });
    parts.push(remove);
    return h("li", { class: "fl-cond" }, parts);
  }

  valueControl(field, cond, n, fk) {
    const label = `Condition ${n}: value`;
    const set = (value, rerender = false) => {
      cond.value = value;
      this.changed({ rerender });
    };
    const choose = (options, current, parse = (v) => v) => {
      const el = h("select", { class: "fl-select", "aria-label": label, dataset: { fk } },
        h("option", { value: "" }, "Choose…"), options.map(([v, text]) => h("option", { value: v }, text)));
      el.value = current ?? "";
      el.addEventListener("change", () => set(el.value === "" ? null : parse(el.value)));
      return el;
    };
    if (field.kind === "boolean") {
      return choose([["true", "Yes"], ["false", "No"]], cond.value === true ? "true" : cond.value === false ? "false" : "",
        (v) => v === "true");
    }
    if ((field.kind === "select" || field.kind === "multiselect") && cond.op === "is_any") {
      const chosen = Array.isArray(cond.value) ? cond.value : [];
      return h("div", { class: "chip-toggles", role: "group", "aria-label": label }, (field.options || []).map((option, i) => {
        const on = chosen.includes(option);
        const button = h("button", { type: "button", class: "chip-toggle", "aria-pressed": String(on), dataset: { fk: `${fk}:${i}` } }, option);
        button.addEventListener("click", () => set(on ? chosen.filter((o) => o !== option) : [...chosen, option], true));
        return button;
      }));
    }
    if (field.kind === "select" || field.kind === "multiselect") {
      return choose((field.options || []).map((o) => [o, o]), cond.value);
    }
    if ((field.kind === "card_ref" || field.kind === "card_refs") && cond.op === "is_type") {
      return choose((this.store.world?.card_types || []).map((t) => [t.id, t.name]), cond.value);
    }
    if ((field.kind === "card_ref" || field.kind === "card_refs")) {
      const refTypes = field.ref_types || [];
      const cards = [...this.store.documents.values()]
        .filter((d) => d.kind === "card" && (!refTypes.length || refTypes.includes(d.type)))
        .sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base" }));
      return choose(cards.map((d) => [d.id, d.title]), cond.value);
    }
    const number = field.kind === "number";
    const input = h("input", { type: number ? "number" : "text", class: "fl-input", "aria-label": label, step: number ? "any" : null,
      value: cond.value ?? "", autocomplete: "off", dataset: { fk } });
    input.addEventListener("input", () => {
      if (number) {
        const value = Number.parseFloat(input.value);
        set(Number.isFinite(value) ? value : null);
      } else {
        set(input.value || null);
      }
    });
    return input;
  }

  // --- results ---

  showResults(result) {
    this.result = result;
    const n = result.total;
    this.count.textContent = plural(n, "card", "cards");
    this.problems.replaceChildren(...result.problems.map((p) =>
      h("li", {}, icon("alert", "icon small"), `Ignored: ${p.message}`)));
    this.problems.hidden = !result.problems.length;
    this.renderRows();
    if (this.announceNext) {
      this.announceNext = false;
      announce(`${plural(n, "card matches", "cards match")}.`);
    }
  }

  renderRows() {
    const rows = this.result.rows;
    const shown = this.showAll ? rows : rows.slice(0, FIRST_ROWS);
    const hadFocus = this.list.contains(document.activeElement);
    if (!shown.some((row) => row.id === this.focusRow)) this.focusRow = shown[0]?.id || null;
    this.list.replaceChildren(...shown.map((row) => h("li", { class: "fl-item" }, this.row(row), this.rowTags(row))));
    if (!rows.length) {
      this.list.append(h("li", { class: "fl-empty" },
        this.store.documents.size ? "No cards match this filter." : "This world has no cards yet."));
    }
    this.more.hidden = shown.length === rows.length;
    this.more.textContent = `Show all ${rows.length}`;
    if (hadFocus) this.list.querySelector(`[data-id="${CSS.escape(this.focusRow || "")}"]`)?.focus({ preventScroll: true });
  }

  row(row) {
    const type = this.store.cardType(row.type);
    const thumb = row.thumb
      ? h("img", { class: "doc-thumb", src: row.thumb, alt: "", width: 24, height: 30, loading: "lazy", decoding: "async" })
      : h("span", { class: "doc-thumb is-icon", style: toneStyle(type) }, typeIcon(type, "icon small"));
    const meta = type?.name || row.type;
    const snippet = row.snippet
      ? h("span", { class: "fl-snippet" }, h("span", { class: "fl-where" }, `${row.snippet.where}: `), emphasised(row.snippet.text, row.snippet.ranges))
      : null;
    return h("button", {
      type: "button", class: `fl-row${row.visible === false ? " is-hidden-doc" : ""}`, draggable: "true",
      tabindex: row.id === this.focusRow ? "0" : "-1", dataset: { id: row.id },
      title: "Ctrl-click to open beside",
    }, thumb,
      h("span", { class: "fl-row-text" },
        h("span", { class: "fl-row-title" }, emphasised(row.title, row.title_ranges)),
        h("span", { class: "fl-row-meta" }, meta),
        snippet),
      row.visible === false ? h("span", { class: "doc-hidden", title: "Hidden", "aria-label": "hidden" }, icon("eye-off", "icon small")) : null);
  }

  // The row's tags. A tag that names a card gets that card's button (out of the
  // Tab order: → from the row reaches it, ← or Escape goes back).
  rowTags(row) {
    if (!row.tags.length) return null;
    return h("ul", { class: "fl-tags", "aria-label": `Tags of ${row.title}` }, row.tags.map((tag) => {
      const named = tagCardButton(this.ctx, tag, row.id, { tabindex: "-1" });
      return h("li", { class: `chip fl-tag${named ? " is-decorated" : ""}` }, named?.node || null, h("span", {}, `#${tag}`));
    }));
  }

  enableRows() {
    const open = (button, beside) => this.ctx.open("card", button.dataset.id, { beside });
    this.list.addEventListener("click", (event) => {
      const button = event.target.closest(".fl-row");
      if (button) open(button, event.ctrlKey || event.metaKey);
    });
    this.list.addEventListener("mousedown", (event) => {
      if (event.button === 1 && event.target.closest(".fl-row")) event.preventDefault();
    });
    this.list.addEventListener("auxclick", (event) => {
      const button = event.target.closest(".fl-row");
      if (button && event.button === 1) open(button, true);
    });
    this.list.addEventListener("focusin", (event) => {
      const button = event.target.closest(".fl-row");
      if (!button) return;
      this.focusRow = button.dataset.id;
      for (const other of this.list.querySelectorAll(".fl-row")) other.tabIndex = other === button ? 0 : -1;
    });
    this.list.addEventListener("keydown", (event) => {
      const tagButton = event.target.closest(".tag-card");
      if (tagButton) {
        const all = [...tagButton.closest(".fl-item").querySelectorAll(".tag-card")];
        const at = all.indexOf(tagButton);
        if (event.key === "ArrowRight" && all[at + 1]) all[at + 1].focus();
        else if (event.key === "ArrowLeft" && all[at - 1]) all[at - 1].focus();
        else if (event.key === "ArrowLeft" || event.key === "Escape") tagButton.closest(".fl-item").querySelector(".fl-row").focus();
        else return;
        event.preventDefault();
        return;
      }
      const button = event.target.closest(".fl-row");
      if (!button) return;
      if (event.key === "ArrowRight") {
        const first = button.closest(".fl-item").querySelector(".tag-card");
        if (first) {
          event.preventDefault();
          first.focus();
        }
        return;
      }
      const all = [...this.list.querySelectorAll(".fl-row")];
      const index = all.indexOf(button);
      let next = null;
      if (event.key === "ArrowDown") next = all[index + 1];
      else if (event.key === "ArrowUp") next = all[index - 1];
      else if (event.key === "Home") next = all[0];
      else if (event.key === "End") next = all.at(-1);
      else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        open(button, true);
        return;
      } else return;
      event.preventDefault();
      next?.focus();
    });
    // Rows drag like sidebar cards: onto a canvas (not onto folders: a filter
    // shows cards, it doesn't hold them).
    this.list.addEventListener("dragstart", (event) => {
      const button = event.target.closest(".fl-row");
      if (!button) return;
      event.dataTransfer.setData(DRAG_TYPE, `card:${button.dataset.id}`);
      event.dataTransfer.setData("text/plain", button.querySelector(".fl-row-title").textContent);
      event.dataTransfer.effectAllowed = "copy";
    });
  }

  focus() {
    if (!this.editor) {
      this.wantFocus = true;
      return;
    }
    this.editor.querySelector(".fl-query")?.focus();
  }

  destroy() {
    this.destroyed = true;
    const { store } = this;
    store.removeEventListener("document", this.onDocument);
    for (const type of CARD_EVENTS) store.removeEventListener(type, this.onCards);
    clearTimeout(this.previewTimer);
    this.flush().finally(() => store.flushers.delete(this.flusher));  // closing never drops a change
    this.root?.remove();
    this.message.remove();
  }
}

// A name for a filter made from the sidebar: its tags or search text, if any.
function suggestedName(spec) {
  if (spec.tags?.length) return spec.tags.map((t) => `#${t}`).join(" ");
  if (spec.query?.trim()) return `“${spec.query.trim()}”`;
  return "Saved filter";
}

async function saveAs(ctx, spec) {
  const doc = await createDoc(ctx, "filter", {
    dialogTitle: "Save as filter", suggested: suggestedName(spec), data: { ...copy(DEFAULT_SPEC), ...copy(spec) },
  });
  if (doc) announce(`Saved as ${doc.title}.`);
}

const create = (ctx) => saveAs(ctx, DEFAULT_SPEC);

const rename = (ctx, id) => renameDoc(ctx, "filter", id, "filter");

const menuItems = (id, ctx) => docMenuItems("filter", id, ctx, {
  noun: "filter", deleteMessage: "Only the filter goes; the cards it shows stay.",
});

registerKind("filter", {
  label: "Saved filters",
  singular: "Saved filter",
  actionLabel: "New saved filter",
  icon: "filter",
  mount: (container, id, ctx) => new FilterView(container, id, ctx),
  create,
  menuItems,
  rename,
  saveAs,
  docIcon: () => icon("filter", "icon small"),
});
