// Property rows on a card: the type's fields chosen for display (`properties`,
// values in `fields`) and the card's own typed properties (`custom_properties`),
// in two columns (`property_columns`, spec 6). Every value is edited in place with
// a control that suits its kind; rows are keyed and updated in place, so a row
// being edited is never rebuilt under the caret.
//   A row's label opens the property popover (proppopover.js): rename, change
//   kind, delete. Its handle (⋮⋮) drags it within or across the columns, moves it
//   with Alt+arrows, and opens the row menu.
//   Changing a type's field (its name, kind or options) changes it on every card
//   of the type, through the server (app/storage/props.py), after showing how many
//   cards and values it touches; Undo puts it all back.
import { api, urls } from "./api.js";
import { convert, empty as emptyOf, isEmpty, seedOptions } from "./convert.js";
import { worldDateInput } from "./dateinput.js";
import { refIds } from "./cardrefs.js";
import { confirmDialog, formDialog } from "./dialogs.js";
import { announce, h, icon, iconButton, toneStyle, typeIcon } from "./dom.js";
import { watch as detectWords } from "./detect.js";
import { makeEditable, setText } from "./editable.js";
import { openMenu } from "./menu.js";
import { nextTone, openCardPicker, openOptionPicker, optionChip } from "./pickers.js";
import { kindLabel, openPropertyPopover } from "./proppopover.js";

export const emptyValue = (kind) => emptyOf(kind);
const NARROW = 560;  // px of property area under which the columns stack
const newId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 10);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const focusedWithin = (el) => el.contains(document.activeElement);

// Rows are rebuilt only when what they edit changes shape. (Options and their
// colours aren't part of it: the chips read them live, and a picker stays open
// on its row while an option is added.)
const signatureOf = (def, calendar) => {
  const shape = [def.kind, def.label, (def.ref_types || []).join(",")].join("|");
  return def.kind === "world_date" ? `${shape}|${JSON.stringify(calendar || null)}` : shape;
};

// A custom property read as a field definition.
const defOf = (prop) => ({ key: `c:${prop.id}`, label: prop.label || "", kind: prop.kind || "text",
  options: prop.options || [], option_colors: prop.option_colors || {}, ref_types: prop.ref_types || [] });

// --- one editor per kind: { el, set(value), focus() } ---

function textEditor(def, onValue, multiline, cardId = "") {
  const el = makeEditable(h(multiline ? "div" : "span", { class: `prop-text${multiline ? " is-multiline" : ""}` }), {
    multiline, label: def.label || "Property value", placeholder: "Empty", onChange: onValue,
  });
  // Long text: dictionary words and other cards' names are marked; one line: card names only.
  detectWords(el, multiline ? { card: cardId } : { card: cardId, shortField: true });
  return { el, set: (value) => setText(el, value ?? ""), focus: () => el.focus() };
}

function numberEditor(def, onValue, onInvalid) {
  const el = h("input", { type: "number", step: "any", class: "prop-input", "aria-label": def.label, placeholder: "Empty" });
  el.addEventListener("input", () => {
    if (el.validity.badInput) return onInvalid(`${def.label || "This"} must be a number.`);
    onInvalid("");
    onValue(el.value === "" ? null : Number(el.value));
  });
  return { el, set: (value) => { el.value = value ?? ""; }, focus: () => el.focus() };
}

function dateEditor(def, onValue) {
  const el = h("input", { type: "date", class: "prop-input", "aria-label": def.label });
  el.addEventListener("change", () => onValue(el.value, true));
  return { el, set: (value) => { el.value = value || ""; }, focus: () => el.focus() };
}

function worldDateEditor(def, onValue, onInvalid, ctx) {
  const calendar = ctx.store.world?.calendar;
  const send = (immediate) => {
    if (input.badInput()) return onInvalid(`${def.label || "This"} needs whole numbers.`);
    onInvalid("");
    onValue(input.value(), immediate);
  };
  const input = worldDateInput(calendar, def.label, { onInput: () => send(false), onChange: () => send(true) });
  return { el: input.el, set: input.set, focus: input.focus };
}

function booleanEditor(def, onValue) {
  const box = h("input", { type: "checkbox", class: "prop-check" });
  const el = h("label", { class: "prop-boolean" }, box, h("span", {}, "Yes"));
  box.setAttribute("aria-label", def.label);
  box.addEventListener("change", () => onValue(box.checked, true));
  return { el, set: (value) => { box.checked = Boolean(value); }, focus: () => box.focus() };
}

// Select and multiselect: the chosen values as coloured chips; the value area
// opens the option picker (spec 5). `ops` creates, colours, renames and removes options.
function optionEditor(def, onValue, ctx, ops) {
  const multi = def.kind === "multiselect";
  let value = multi ? [] : "";
  const chips = h("span", { class: "prop-chips" });
  const add = h("button", { type: "button", class: "prop-pick", "aria-haspopup": "dialog", "aria-expanded": "false" });
  const el = h("div", { class: "prop-opts", role: "group", "aria-label": def.label }, chips, add);
  const chosen = () => (multi ? value : value ? [value] : []);
  const toggle = (option) => {
    if (multi) value = value.includes(option) ? value.filter((v) => v !== option) : [...value, option];
    else value = value === option ? "" : option;
    render();
    onValue(multi ? [...value] : value, true);
  };
  const render = () => {
    const colors = ops.colors();
    chips.replaceChildren(...chosen().map((option) => {
      const known = ops.options().includes(option);
      return optionChip(known ? option : `${option} (not an option)`, known ? colors[option] : "", {
        remove: () => toggle(option), label: `${option} from ${def.label}`,
      });
    }));
    add.replaceChildren(icon(chosen().length && !multi ? "chevron-down" : "plus", "icon small"),
      h("span", { class: chosen().length ? "visually-hidden" : "" }, chosen().length ? `Change ${def.label}` : "Choose"));
    add.setAttribute("aria-label", `${chosen().length ? "Change" : "Choose"} ${def.label || "a value"}`);
  };
  const open = () => openOptionPicker(add, ctx, {
    label: def.label || "Options", multi, options: ops.options, colors: ops.colors, chosen, note: ops.note,
    onToggle: toggle,
    onCreate: async (text) => { await ops.create(text); toggle(text); },
    onColor: ops.color, onRename: ops.rename, onRemove: ops.remove, returnFocus: add,
  });
  add.addEventListener("click", open);
  el.addEventListener("click", (event) => { if (event.target === el || event.target === chips) open(); });
  return {
    el,
    set(next) { value = multi ? [...(next || [])] : (next || ""); render(); },
    focus: () => add.focus(),
  };
}

// card_ref and card_refs: chips with the card's icon and title in its type's
// colour; a chip opens the card (Ctrl/Cmd-click beside), × removes it; the value
// area opens the card picker (spec 3).
function refEditor(def, onValue, ctx, selfId) {
  const single = def.kind === "card_ref";
  let value = [];
  const chips = h("span", { class: "prop-chips" });
  const add = h("button", { type: "button", class: "prop-pick", "aria-haspopup": "dialog", "aria-expanded": "false" });
  const el = h("div", { class: "prop-refs", role: "group", "aria-label": def.label }, chips, add);
  const send = () => onValue(single ? (value[0] || "") : [...value], true);
  const render = () => {
    const { store } = ctx;
    chips.replaceChildren(...value.map((id) => {
      const doc = store.getDoc("card", id);
      const type = doc && store.cardType(doc.type);
      const open = h("button", { type: "button", class: "ref-chip-open", title: "Open. Ctrl+click opens it beside." },
        typeIcon(type, "icon small"), h("span", {}, doc ? doc.title : "(a card no longer here)"));
      open.addEventListener("click", (event) => doc && ctx.open("card", id, { beside: event.ctrlKey || event.metaKey }));
      const x = h("button", { type: "button", class: "chip-x", "aria-label": `Remove ${doc?.title || "card"} from ${def.label}` }, icon("x", "icon small"));
      x.addEventListener("click", () => { value = value.filter((v) => v !== id); render(); send(); add.focus(); });
      return h("span", { class: `ref-chip${doc ? "" : " is-missing"}`, style: toneStyle(type) }, open, x);
    }));
    const any = value.length > 0;
    add.replaceChildren(icon(any && single ? "chevron-down" : "plus", "icon small"),
      h("span", { class: any ? "visually-hidden" : "" }, any ? `Change ${def.label}` : "Choose"));
    add.setAttribute("aria-label", `${any && single ? "Change" : "Choose"} ${def.label || "cards"}`);
  };
  const open = () => openCardPicker(add, ctx, {
    label: def.label || "Cards", refTypes: def.ref_types || [], single, selfId, chosen: () => value, returnFocus: add,
    onToggle: (id) => {
      if (single) value = value[0] === id ? [] : [id];
      else value = value.includes(id) ? value.filter((v) => v !== id) : [...value, id];
      render();
      send();
    },
    onCreate: async (typeId, title) => {
      const row = { id: newId(), widths: [1], blocks: [{ id: newId(), kind: "text", title: "", show_title: true, title_size: 2, collapsed: false, data: { body: "" } }] };
      const card = await api.post(urls.cards(ctx.store.worldId), { type: typeId, title, body: [row] });
      await ctx.store.refreshDocuments();
      announce(`Created ${title}.`);
      return card.id;
    },
  });
  add.addEventListener("click", open);
  el.addEventListener("click", (event) => { if (event.target === el || event.target === chips) open(); });
  return {
    el,
    set(next) { value = refIds(def.kind, next); render(); },
    focus: () => add.focus(),
  };
}

function editorFor(def, handlers, ctx, selfId, ops) {
  switch (def.kind) {
    case "longtext": return textEditor(def, handlers.onValue, true, selfId);
    case "number": return numberEditor(def, handlers.onValue, handlers.onInvalid);
    case "date": return dateEditor(def, handlers.onValue);
    case "boolean": return booleanEditor(def, handlers.onValue);
    case "select":
    case "multiselect": return optionEditor(def, handlers.onValue, ctx, ops);
    case "card_ref":
    case "card_refs": return refEditor(def, handlers.onValue, ctx, selfId);
    case "world_date": return worldDateEditor(def, handlers.onValue, handlers.onInvalid, ctx);
    default: return textEditor(def, handlers.onValue, false, selfId);
  }
}

// --- the property list ---

export class PropertiesEditor {
  constructor(view) {
    this.view = view;
    this.rows = new Map();  // "f:<key>" or "c:<id>" -> row
    this.cols = [0, 1].map((n) => h("dl", { class: "prop-col", dataset: { col: String(n) } }));
    this.grid = h("div", { class: "props" }, ...this.cols);
    this.addButton = h("button", { type: "button", class: "button ghost add-property", "aria-haspopup": "dialog", "aria-expanded": "false" },
      icon("plus", "icon small"), "Add property");
    this.addButton.addEventListener("click", () => openPropertyPopover(this.addButton, this));
    this.dropLine = h("div", { class: "prop-drop", hidden: true });
    this.root = h("div", { class: "props-block" }, this.grid, this.addButton, this.dropLine);
    this.narrow = false;
    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(([entry]) => {
        const narrow = entry.contentRect.width < NARROW;
        if (narrow !== this.narrow) {
          this.narrow = narrow;
          this.root.classList.toggle("is-narrow", narrow);
        }
      }).observe(this.root);
    }
  }

  get session() { return this.view.session; }
  get ctx() { return this.view.ctx; }
  get card() { return this.view.card; }
  get type() { return this.ctx.store.cardType(this.card.type); }

  fieldOf(type, key) {
    return type?.fields.find((f) => f.key === key) || { key, label: key, kind: "text", options: [], option_colors: {}, ref_types: [] };
  }

  // --- rows ---

  row(id, def, target) {
    const view = this.view;
    const error = h("p", { class: "prop-error", id: `${view.uid}-err-${id.replace(":", "-")}` });
    let localError = "";
    const ops = this.optionOps(target);
    const editor = editorFor(def, {
      onValue: (value, immediate = false) => {
        if (target.field) this.session.edit("fields", { [def.key]: value }, view, { immediate });
        else this.editCustom(target.prop.id, { value }, immediate);
      },
      onInvalid: (message) => { localError = message; error.textContent = message; },
    }, view.ctx, view.id, ops);
    editor.el.setAttribute?.("aria-describedby", error.id);
    const handle = h("button", { type: "button", class: "prop-handle", "aria-haspopup": "menu", "aria-expanded": "false",
      title: "Drag to move. Alt+arrow keys move it; Enter opens its menu." }, icon("grip", "icon small"));
    const label = h("button", { type: "button", class: "prop-label", "aria-haspopup": "dialog", "aria-expanded": "false" });
    label.addEventListener("click", () => openPropertyPopover(label, this, this.target(id)));
    handle.addEventListener("click", () => { if (!this.dragged) this.openRowMenu(id, handle); });
    handle.addEventListener("keydown", (event) => this.handleKey(event, id));
    handle.addEventListener("pointerdown", (event) => this.startDrag(event, id));
    const el = h("div", { class: `prop${target.prop ? " is-custom" : ""}`, dataset: { kind: def.kind, key: id } },
      h("dt", {}, handle, label),
      h("dd", {}, editor.el, error));
    const entry = {
      id, el, handle, label, editor, error,
      signature: signatureOf(def, this.ctx.store.world?.calendar),
      update: (value, ownEcho, def2) => {
        const name = def2.label || (target.prop ? "Unnamed property" : def2.key);
        label.replaceChildren(h("span", { class: def2.label ? "" : "is-placeholder" }, name));
        label.setAttribute("aria-label", `${name}: edit property`);
        handle.setAttribute("aria-label", `Move ${name}`);
        if (!(ownEcho && focusedWithin(editor.el))) editor.set(value);
        error.textContent = localError || (target.field ? this.session.fieldError(def2.key) : "");
      },
    };
    return entry;
  }

  target(id) {
    if (id.startsWith("f:")) return { field: this.fieldOf(this.type, id.slice(2)) };
    return { prop: (this.card.custom_properties || []).find((p) => p.id === id.slice(2)) };
  }

  // Rows in order: each column holds its type fields (in `properties` order) then
  // its own properties (in `custom_properties` order).
  wanted(card, type) {
    const columns = card.property_columns || {};
    const list = [
      ...(card.properties || []).map((key) => ({ id: `f:${key}`, def: this.fieldOf(type, key), value: card.fields?.[key], target: { field: this.fieldOf(type, key) } })),
      ...(card.custom_properties || []).map((prop) => ({ id: `c:${prop.id}`, def: defOf(prop), value: prop.value, target: { prop } })),
    ];
    for (const w of list) w.col = columns[w.id] === 1 ? 1 : 0;
    return list;
  }

  update(card, type, ownEcho) {
    const wanted = this.wanted(card, type);
    const keep = new Set(wanted.map((w) => w.id));
    for (const [id, entry] of this.rows) {
      if (!keep.has(id)) { entry.el.remove(); this.rows.delete(id); }
    }
    const placed = [0, 0];
    const focused = [...this.rows.values()].find((e) => focusedWithin(e.el));
    const focusTarget = focused && document.activeElement;
    for (const want of wanted) {
      let entry = this.rows.get(want.id);
      const signature = signatureOf(want.def, this.ctx.store.world?.calendar);
      if (entry && entry.signature !== signature) { entry.el.remove(); entry = null; }
      if (!entry) {
        entry = this.row(want.id, want.def, want.target);
        this.rows.set(want.id, entry);
      }
      entry.update(want.value, ownEcho, want.def);
      const col = this.cols[want.col];
      const index = placed[want.col]++;
      if (col.children[index] !== entry.el) col.insertBefore(entry.el, col.children[index] || null);
    }
    if (focusTarget && !focusedWithin(this.root) && focusTarget.isConnected) focusTarget.focus();
    this.root.classList.toggle("has-second-column", wanted.some((w) => w.col === 1));
  }

  focusRow(id, part = "editor") {
    const entry = this.rows.get(id);
    if (!entry) return;
    if (part === "handle") entry.handle.focus();
    else entry.editor.focus();
  }

  // --- the session's lists ---

  editCustom(id, change, immediate = true) {
    const list = this.card.custom_properties.map((p) => (p.id === id ? { ...p, ...change } : { ...p }));
    this.session.edit("custom_properties", list, this.view, { immediate });
  }

  // --- adding (spec 1) ---

  showField(key) {
    const columns = { ...(this.card.property_columns || {}) };
    delete columns[`f:${key}`];  // new rows go at the end of column 0
    this.session.edit("properties", [...(this.card.properties || []), key], this.view, { immediate: true });
    this.session.edit("property_columns", columns, this.view, { immediate: true });
    this.focusRow(`f:${key}`);
  }

  createCustom(spec) {
    const prop = { id: newId(), label: spec.label, kind: spec.kind, options: spec.options || [],
      option_colors: spec.option_colors || {}, ref_types: spec.ref_types || [], value: emptyValue(spec.kind) };
    this.session.edit("custom_properties", [...(this.card.custom_properties || []), prop], this.view, { immediate: true });
    announce(`Added ${prop.label || "a property"}, ${kindLabel(prop.kind)}.`);
    this.focusRow(`c:${prop.id}`);
  }

  // --- the property popover's requests (spec 2) ---

  async countForType() {
    let n = 0;
    for (const doc of this.ctx.store.documents.values()) if (doc.kind === "card" && doc.type === this.card.type) n += 1;
    return n;
  }

  fieldUrl(key, what) {
    return `${urls.world(this.ctx.store.worldId)}/card-types/${encodeURIComponent(this.card.type)}/fields/${encodeURIComponent(key)}/${what}`;
  }

  // A change made on the server to the type and several cards: bring the world and
  // the cards up to date, and offer Undo.
  async applied(result, message) {
    await this.ctx.store.refreshWorld();
    this.ctx.store.setCards(result.cards_changed || [], "server");
    this.ctx.notify(message, {
      action: "Undo",
      run: async () => {
        try {
          const back = await api.post(`${urls.world(this.ctx.store.worldId)}/properties/undo`, { undo: result.undo });
          await this.ctx.store.refreshWorld();
          this.ctx.store.setCards(back.cards_changed || [], "server");
          if (back.skipped.length) this.ctx.notify(`${plural(back.skipped.length, "card was", "cards were")} saved since and left as they are: ${back.skipped.slice(0, 5).join(", ")}.`);
        } catch (error) {
          this.ctx.notify(`Couldn't undo. ${error.message}`);
        }
      },
    });
  }

  async rename(target, label) {
    if (target.prop) {
      this.editCustom(target.prop.id, { label });
      return true;
    }
    const field = target.field;
    try {
      const dry = await api.post(this.fieldUrl(field.key, "change"), { label, dry_run: true });
      const sure = await confirmDialog({
        title: "Rename this property?", danger: false, confirmLabel: "Rename",
        message: `Changes this property on all ${plural(dry.cards, `${dry.type} card`)}: “${field.label}” becomes “${label}”.`,
      });
      if (!sure) return false;
      await this.session.flush();
      const result = await api.post(this.fieldUrl(field.key, "change"), { label });
      await this.applied(result, `Renamed ${field.label} to ${label} on every ${dry.type} card.`);
      return true;
    } catch (error) {
      this.ctx.notify(`Couldn't rename it. ${error.message}`);
      return false;
    }
  }

  // Change a property's kind (or its list or ref types). Values are converted by
  // convert.js; what can't be is counted and confirmed first, and Undo restores it.
  async retype(target, change) {
    if (target.prop) return this.retypeCustom(target.prop, change);
    const field = target.field;
    try {
      const dry = await api.post(this.fieldUrl(field.key, "change"), { ...change, dry_run: true });
      const lines = [`Changes this property on all ${plural(dry.cards, `${dry.type} card`)}.`];
      if (dry.lost) lines.push(`${plural(dry.lost, "value")} can't be converted and will be removed.`);
      if (dry.confirm) lines.push(`${plural(dry.confirm, "value")} will keep only the first of several.`);
      if (dry.lost || dry.confirm) lines.push("Undo restores them.");
      const sure = await confirmDialog({ title: `Make ${field.label} ${kindLabel(change.kind || field.kind)}?`,
        danger: Boolean(dry.lost || dry.confirm), confirmLabel: "Change", message: lines.join(" ") });
      if (!sure) return false;
      await this.session.flush();
      const result = await api.post(this.fieldUrl(field.key, "change"), change);
      await this.applied(result, `Changed ${field.label} on every ${dry.type} card.`);
      return true;
    } catch (error) {
      this.ctx.notify(`Couldn't change it. ${error.message}`);
      return false;
    }
  }

  async retypeCustom(prop, change) {
    const kind = change.kind || prop.kind;
    const calendar = this.ctx.store.world?.calendar;
    let options = change.options ?? prop.options ?? [];
    let colors = change.option_colors ?? prop.option_colors ?? {};
    if (["select", "multiselect"].includes(kind) && ["text", "longtext"].includes(prop.kind) && !change.options) {
      options = seedOptions([prop.value]);  // its own text becomes the option
    }
    if (!["select", "multiselect"].includes(kind)) { options = []; colors = {}; }
    const [outcome, converted] = convert(prop.value, prop.kind, kind, options, calendar);
    if (outcome !== "kept") {
      const sure = await confirmDialog({
        title: `Make ${prop.label || "this property"} ${kindLabel(kind)}?`, confirmLabel: "Change",
        message: outcome === "lost"
          ? "1 value can't be converted and will be removed. Undo restores it."
          : "The value will keep only the first of several. Undo restores the rest.",
      });
      if (!sure) return false;
    }
    const before = { ...prop };
    const value = outcome === "lost" ? emptyValue(kind) : converted;
    const refTypes = ["card_ref", "card_refs"].includes(kind) ? (change.ref_types ?? prop.ref_types ?? []) : [];
    this.editCustom(prop.id, { kind, options, option_colors: colors, ref_types: refTypes, value });
    this.ctx.notify(`${prop.label || "The property"} is now ${kindLabel(kind)}.`, {
      action: "Undo", run: () => this.editCustom(prop.id, before),
    });
    return true;
  }

  async remove(target) {
    if (target.prop) return this.removeCustom(target.prop.id);
    return this.hideField(target.field);
  }

  // "Delete" on a type's field only hides it from this card; its value is kept.
  hideField(field) {
    const card = this.card;
    const index = card.properties.indexOf(field.key);
    this.session.edit("properties", card.properties.filter((k) => k !== field.key), this.view, { immediate: true });
    this.ctx.notify(`Hid ${field.label} on this card. Its value is kept.`, {
      action: "Undo",
      run: () => {
        const properties = [...this.card.properties];
        properties.splice(Math.min(index, properties.length), 0, field.key);
        this.session.edit("properties", properties, this.view, { immediate: true });
        this.focusRow(`f:${field.key}`);
      },
    });
    this.addButton.focus();
  }

  removeCustom(id) {
    const list = [...this.card.custom_properties];
    const index = list.findIndex((p) => p.id === id);
    const [removed] = list.splice(index, 1);
    const columns = { ...(this.card.property_columns || {}) };
    const column = columns[`c:${id}`];
    delete columns[`c:${id}`];
    this.session.edit("custom_properties", list, this.view, { immediate: true });
    this.session.edit("property_columns", columns, this.view, { immediate: true });
    if (removed.label || !isEmpty(removed.value)) {
      this.ctx.notify(`Deleted ${removed.label || "the property"}.`, {
        action: "Undo",
        run: () => {
          const restored = [...this.card.custom_properties];
          restored.splice(Math.min(index, restored.length), 0, removed);
          this.session.edit("custom_properties", restored, this.view, { immediate: true });
          if (column) this.session.edit("property_columns", { ...(this.card.property_columns || {}), [`c:${id}`]: column }, this.view, { immediate: true });
          this.focusRow(`c:${removed.id}`);
        },
      });
    }
    this.addButton.focus();
  }

  // "Add to card type" (spec 1): the property becomes a field of the type.
  async addToType(prop) {
    const type = this.type;
    if (!prop.label?.trim()) {
      this.ctx.notify("Give the property a name first.");
      return;
    }
    try {
      await this.session.flush();
      const url = `${urls.world(this.ctx.store.worldId)}/cards/${encodeURIComponent(this.card.id)}/custom/${encodeURIComponent(prop.id)}/to-type`;
      const dry = await api.post(url, { dry_run: true });
      const sure = await confirmDialog({
        title: `Add to ${dry.type}?`, danger: false, confirmLabel: "Add to type",
        message: `“${prop.label}” becomes a property of the ${dry.type} type, shown on all ${plural(dry.cards, `${dry.type} card`)}. Its value stays on this card.`,
      });
      if (!sure) return;
      const result = await api.post(url, {});
      await this.applied(result, `Added ${prop.label} to the ${type?.name || dry.type} type.`);
      this.focusRow(`f:${result.key}`, "handle");
    } catch (error) {
      this.ctx.notify(`Couldn't add it to the type. ${error.message}`);
    }
  }

  // --- options (spec 5) ---

  optionOps(target) {
    const view = this.view;
    if (target.prop) {
      const prop = () => (this.card.custom_properties || []).find((p) => p.id === target.prop.id) || target.prop;
      return {
        options: () => prop().options || [],
        colors: () => prop().option_colors || {},
        note: "",
        create: async (text) => {
          const p = prop();
          this.editCustom(p.id, { options: [...(p.options || []), text], option_colors: { ...(p.option_colors || {}), [text]: nextTone(p.option_colors) } });
        },
        color: async (option, color) => {
          const colors = { ...(prop().option_colors || {}) };
          if (color) colors[option] = color; else delete colors[option];
          this.editCustom(prop().id, { option_colors: colors });
        },
        rename: async (option) => {
          const p = prop();
          const values = await formDialog({ title: "Rename option", submitLabel: "Rename",
            fields: [{ name: "name", label: "Option", value: option, required: true }] });
          const to = values?.name?.trim();
          if (!to || to === option) return;
          if ((p.options || []).includes(to)) { this.ctx.notify(`There's already an option ${to}.`); return; }
          const colors = { ...(p.option_colors || {}) };
          if (option in colors) { colors[to] = colors[option]; delete colors[option]; }
          const value = Array.isArray(p.value) ? p.value.map((v) => (v === option ? to : v)) : (p.value === option ? to : p.value);
          this.editCustom(p.id, { options: p.options.map((o) => (o === option ? to : o)), option_colors: colors, value });
        },
        remove: async (option) => {
          const p = prop();
          const used = Array.isArray(p.value) ? p.value.includes(option) : p.value === option;
          if (used) {
            const sure = await confirmDialog({ title: "Remove option?", confirmLabel: "Remove",
              message: `“${option}” is this card's value; removing the option removes it from the card. Undo restores it.` });
            if (!sure) return;
          }
          const before = { ...p };
          const colors = { ...(p.option_colors || {}) };
          delete colors[option];
          const value = Array.isArray(p.value) ? p.value.filter((v) => v !== option) : (p.value === option ? "" : p.value);
          this.editCustom(p.id, { options: p.options.filter((o) => o !== option), option_colors: colors, value });
          this.ctx.notify(`Removed the option ${option}.`, { action: "Undo", run: () => this.editCustom(p.id, before) });
        },
      };
    }
    const key = target.field.key;
    const field = () => this.fieldOf(this.type, key);
    const op = async (body) => api.post(this.fieldUrl(key, "options"), body);
    return {
      options: () => field().options || [],
      colors: () => field().option_colors || {},
      note: `New options are added to the ${this.type?.name || ""} type's options.`,
      create: async (option) => {
        await op({ op: "add", option, color: nextTone(field().option_colors) });
        await this.ctx.store.refreshWorld();
      },
      color: async (option, color) => {
        try {
          await op({ op: "color", option, color });
          await this.ctx.store.refreshWorld();
        } catch (error) { this.ctx.notify(`Couldn't change the colour. ${error.message}`); }
      },
      rename: async (option) => {
        const values = await formDialog({ title: "Rename option", submitLabel: "Rename",
          fields: [{ name: "name", label: "Option", value: option, required: true }] });
        const to = values?.name?.trim();
        if (!to || to === option) return;
        try {
          await this.session.flush();
          const result = await op({ op: "rename", option, to });
          await this.applied(result, `Renamed the option to ${to} on ${plural(result.cards_using, "card")}.`);
        } catch (error) { this.ctx.notify(`Couldn't rename the option. ${error.message}`); }
      },
      remove: async (option) => {
        try {
          const dry = await op({ op: "remove", option, dry_run: true });
          const sure = await confirmDialog({ title: "Remove option?", confirmLabel: "Remove",
            message: dry.cards_using
              ? `${plural(dry.cards_using, "card uses", "cards use")} “${option}”; it's taken off ${dry.cards_using === 1 ? "it" : "them"}. Undo restores it.`
              : `No card uses “${option}”. It's removed from the ${dry.type} type's options.` });
          if (!sure) return;
          await this.session.flush();
          const result = await op({ op: "remove", option });
          await this.applied(result, `Removed the option ${option}.`);
        } catch (error) { this.ctx.notify(`Couldn't remove the option. ${error.message}`); }
      },
    };
  }

  // --- moving rows (spec 6) ---

  // Swap a row with its neighbour of the same sort (type field or own property)
  // in its column.
  moveRow(id, delta) {
    const card = this.card;
    const wanted = this.wanted(card, this.type);
    const me = wanted.find((w) => w.id === id);
    if (!me) return false;
    const peers = wanted.filter((w) => w.col === me.col && w.id[0] === id[0]);
    const at = peers.findIndex((w) => w.id === id);
    const other = peers[at + delta];
    if (!other) return false;
    this.reorder(id, other.id, delta > 0 ? "after" : "before");
    announce(`Moved ${delta < 0 ? "up" : "down"}.`);
    return true;
  }

  // Put row `id` before or after row `anchor` (both of the same sort).
  reorder(id, anchor, where) {
    const custom = id.startsWith("c:");
    const list = custom ? this.card.custom_properties.map((p) => ({ ...p })) : [...this.card.properties];
    const keyOf = (item) => (custom ? `c:${item.id}` : `f:${item}`);
    const from = list.findIndex((item) => keyOf(item) === id);
    if (from < 0) return;
    const [item] = list.splice(from, 1);
    let to = list.findIndex((x) => keyOf(x) === anchor);
    if (to < 0) to = list.length;
    else if (where === "after") to += 1;
    list.splice(to, 0, item);
    this.session.edit(custom ? "custom_properties" : "properties", list, this.view, { immediate: true });
  }

  moveColumn(id, col) {
    const columns = { ...(this.card.property_columns || {}) };
    if ((columns[id] === 1 ? 1 : 0) === col) return false;
    if (col === 1) columns[id] = 1; else delete columns[id];
    this.session.edit("property_columns", columns, this.view, { immediate: true });
    announce(`Moved to the ${col === 0 ? "first" : "second"} column.`);
    return true;
  }

  handleKey(event, id) {
    if (!event.altKey) return;
    const moves = { ArrowUp: () => this.moveRow(id, -1), ArrowDown: () => this.moveRow(id, 1),
      ArrowLeft: () => !this.narrow && this.moveColumn(id, 0), ArrowRight: () => !this.narrow && this.moveColumn(id, 1) };
    if (!moves[event.key]) return;
    event.preventDefault();
    if (moves[event.key]()) this.focusRow(id, "handle");
  }

  openRowMenu(id, handle) {
    const target = this.target(id);
    const wanted = this.wanted(this.card, this.type);
    const me = wanted.find((w) => w.id === id);
    const peers = wanted.filter((w) => w.col === me.col && w.id[0] === id[0]);
    const at = peers.findIndex((w) => w.id === id);
    const name = (target.field || target.prop)?.label || "this property";
    openMenu(handle, [
      { label: "Move up", icon: "arrow-up", disabled: at <= 0, onSelect: () => { this.moveRow(id, -1); this.focusRow(id, "handle"); } },
      { label: "Move down", icon: "arrow-down", disabled: at >= peers.length - 1, onSelect: () => { this.moveRow(id, 1); this.focusRow(id, "handle"); } },
      ...(this.narrow ? [] : [{ label: "Move to other column", icon: "columns", onSelect: () => { this.moveColumn(id, me.col ? 0 : 1); this.focusRow(id, "handle"); } }]),
      { separator: true },
      { label: "Edit property…", icon: "pen", onSelect: () => openPropertyPopover(this.rows.get(id).label, this, target) },
      ...(target.prop ? [{ label: "Add to card type…", icon: "plus", onSelect: () => this.addToType(target.prop) }] : []),
      { separator: true },
      target.prop
        ? { label: "Delete", icon: "trash", danger: true, onSelect: () => this.removeCustom(target.prop.id) }
        : { label: "Hide from this card", icon: "eye-off", onSelect: () => this.hideField(target.field) },
    ], { label: `Property ${name}` });
  }

  // Drag a row by its handle: within its column, or into the other one. A line
  // shows where it will go; a row lands among rows of its own sort.
  startDrag(event, id) {
    if (event.button !== 0) return;
    const entry = this.rows.get(id);
    const startY = event.clientY;
    const startX = event.clientX;
    let moving = false;
    let drop = null;
    this.dragged = false;
    const move = (e) => {
      if (!moving && Math.hypot(e.clientX - startX, e.clientY - startY) < 5) return;
      if (!moving) {
        moving = true;
        this.dragged = true;
        entry.el.classList.add("is-dragging");
        entry.handle.setPointerCapture?.(e.pointerId);
      }
      drop = this.dropAt(e.clientX, e.clientY, id);
      this.showDrop(drop);
    };
    const up = () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", up);
      entry.el.classList.remove("is-dragging");
      this.dropLine.hidden = true;
      if (moving && drop) this.applyDrop(id, drop);
      setTimeout(() => { this.dragged = false; }, 0);
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
  }

  // Where a drop at (x, y) puts `id`: { col, anchor (a row of the same sort) or
  // null, where: "before" | "after", y (for the line), x, width }.
  dropAt(x, y, id) {
    let col = 0;
    if (!this.narrow) {
      const second = this.cols[1].getBoundingClientRect();
      const first = this.cols[0].getBoundingClientRect();
      col = x >= (first.right + second.left) / 2 ? 1 : 0;
    } else {
      col = this.card.property_columns?.[id] === 1 ? 1 : 0;
    }
    const rows = [...this.cols[col].children].filter((el) => el.dataset.key !== id && el.dataset.key?.[0] === id[0]);
    const box = this.cols[col].getBoundingClientRect();
    let anchor = null;
    let where = "after";
    for (const el of rows) {
      const r = el.getBoundingClientRect();
      if (y < r.top + r.height / 2) { anchor = el.dataset.key; where = "before"; break; }
      anchor = el.dataset.key;
      where = "after";
    }
    const ref = anchor && this.rows.get(anchor)?.el.getBoundingClientRect();
    const lineY = ref ? (where === "before" ? ref.top : ref.bottom) : box.top + (rows.length ? 0 : 4);
    return { col, anchor, where, y: lineY, x: box.left, width: box.width };
  }

  showDrop(drop) {
    const base = this.root.getBoundingClientRect();
    Object.assign(this.dropLine.style, { top: `${drop.y - base.top - 1}px`, left: `${drop.x - base.left}px`, width: `${drop.width}px` });
    this.dropLine.hidden = false;
  }

  applyDrop(id, drop) {
    if (drop.anchor) this.reorder(id, drop.anchor, drop.where);
    this.moveColumn(id, drop.col);
    this.focusRow(id, "handle");
  }
}
