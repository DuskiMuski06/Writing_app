// Property rows on a card: the type's fields chosen for display (`properties`,
// values in `fields`) followed by one-off custom properties. Every value is edited
// in place with a control that suits its field kind. Rows are keyed and updated in
// place, so a row being edited is never rebuilt under the caret.
import { worldDateInput } from "./dateinput.js";
import { refIds } from "./cardrefs.js";
import { h, icon, iconButton, setTone } from "./dom.js";
import { watch as detectWords } from "./detect.js";
import { makeEditable, setText } from "./editable.js";
import { openMenu } from "./menu.js";

const EMPTY = { multiselect: [], boolean: false, number: null, world_date: null };
export const emptyValue = (kind) => (kind in EMPTY ? structuredClone(EMPTY[kind]) : "");

const focusedWithin = (el) => el.contains(document.activeElement);

// Rows are rebuilt only when what they edit changes shape (e.g. after a type
// change, or for a world date, after the calendar changed).
const signatureOf = (field, calendar) => {
  if (!field) return "custom";
  const shape = `${field.kind}|${field.label}|${(field.options || []).join("\u0001")}`;
  return field.kind === "world_date" ? `${shape}|${JSON.stringify(calendar || null)}` : shape;
};

// --- one editor per field kind: { el, set(value), focus() } ---

function textEditor(field, onValue, multiline, cardId = "") {
  const el = makeEditable(h(multiline ? "div" : "span", { class: `prop-text${multiline ? " is-multiline" : ""}` }), {
    multiline, label: field.label, placeholder: "Empty", onChange: onValue,
  });
  // Long text: dictionary words with detection on, and other cards' names, are marked.
  // One line: card names only, and a plain click edits (P3).
  detectWords(el, multiline ? { card: cardId } : { card: cardId, shortField: true });
  return { el, set: (value) => setText(el, value ?? ""), focus: () => el.focus() };
}

function numberEditor(field, onValue, onInvalid) {
  const el = h("input", { type: "number", step: "any", class: "prop-input", "aria-label": field.label, placeholder: "Empty" });
  el.addEventListener("input", () => {
    // A half-typed number ("1e") is badInput: say so here rather than sending it.
    if (el.validity.badInput) return onInvalid(`${field.label} must be a number.`);
    onInvalid("");
    onValue(el.value === "" ? null : Number(el.value));
  });
  return { el, set: (value) => { el.value = value ?? ""; }, focus: () => el.focus() };
}

function dateEditor(field, onValue) {
  const el = h("input", { type: "date", class: "prop-input", "aria-label": field.label });
  el.addEventListener("change", () => onValue(el.value));
  return { el, set: (value) => { el.value = value || ""; }, focus: () => el.focus() };
}

// A World date field: the shared date input, saving as it changes.
function worldDateEditor(field, onValue, onInvalid, ctx) {
  const calendar = ctx.store.world?.calendar;
  const send = (immediate) => {
    if (input.badInput()) return onInvalid(`${field.label} needs whole numbers.`);
    onInvalid("");
    onValue(input.value(), immediate);
  };
  const input = worldDateInput(calendar, field.label, { onInput: () => send(false), onChange: () => send(true) });
  return { el: input.el, set: input.set, focus: input.focus };
}

function booleanEditor(field, onValue) {
  const box = h("input", { type: "checkbox", class: "prop-check" });
  const el = h("label", { class: "prop-boolean" }, box, h("span", {}, "Yes"));
  box.setAttribute("aria-label", field.label);
  box.addEventListener("change", () => onValue(box.checked, true));
  return { el, set: (value) => { box.checked = Boolean(value); }, focus: () => box.focus() };
}

function selectEditor(field, onValue) {
  const el = h("select", { class: "prop-input", "aria-label": field.label },
    h("option", { value: "" }, "—"),
    field.options.map((option) => h("option", { value: option }, option)));
  el.addEventListener("change", () => onValue(el.value, true));
  return {
    el,
    set(value) {
      // Keep a stored value that's no longer an option visible rather than blanking it.
      if (value && !field.options.includes(value) && ![...el.options].some((o) => o.value === value)) {
        el.append(h("option", { value }, `${value} (not an option)`));
      }
      el.value = value || "";
    },
    focus: () => el.focus(),
  };
}

function multiselectEditor(field, onValue) {
  let current = [];
  const buttons = field.options.map((option) => {
    const button = h("button", { type: "button", class: "chip-toggle", "aria-pressed": "false" }, option);
    button.addEventListener("click", () => {
      const on = !current.includes(option);
      current = field.options.filter((o) => (o === option ? on : current.includes(o)));
      button.setAttribute("aria-pressed", String(on));
      onValue(current, true);
    });
    return button;
  });
  const el = h("div", { class: "chip-toggles", role: "group", "aria-label": field.label }, buttons);
  return {
    el,
    set(value) {
      current = [...(value || [])];
      buttons.forEach((button, i) => button.setAttribute("aria-pressed", String(current.includes(field.options[i]))));
    },
    focus: () => buttons[0]?.focus(),
  };
}

function cardRefEditor(field, onValue, ctx, selfId) {
  const select = h("select", { class: "prop-input", "aria-label": field.label });
  const openButton = iconButton("link", "Open linked card", { class: "icon-button prop-open" });
  const el = h("div", { class: "prop-ref" }, select, openButton);
  let value = "";

  const options = () => {
    const docs = [...ctx.store.documents.values()]
      .filter((doc) => doc.kind === "card" && doc.id !== selfId && (!field.ref_types?.length || field.ref_types.includes(doc.type)))
      .sort((a, b) => a.title.localeCompare(b.title));
    select.replaceChildren(h("option", { value: "" }, "—"), ...docs.map((doc) => h("option", { value: doc.id }, doc.title)));
    if (value && !docs.some((doc) => doc.id === value)) select.append(h("option", { value }, "Missing card"));
    select.value = value;
  };
  const sync = () => {
    openButton.hidden = !value;
    const doc = value && ctx.store.getDoc("card", value);
    setTone(el, doc && ctx.store.cardType(doc.type), { clear: !doc });
  };
  select.addEventListener("change", () => {
    value = select.value;
    sync();
    onValue(value, true);
  });
  openButton.addEventListener("click", (event) => value && ctx.open("card", value, { beside: event.ctrlKey || event.metaKey }));
  return {
    el,
    set(next) {
      value = next || "";
      if (document.activeElement !== select) options();
      sync();
    },
    focus: () => select.focus(),
  };
}

// A value that can't be edited here yet, shown as plain text: card refs as titles,
// lists joined with ", ", booleans Yes/No. Never writes.
function readOnlyText(value, kind, ctx) {
  const title = (id) => ctx.store.getDoc("card", id)?.title || "(a card no longer here)";
  const one = (v) => {
    if (v == null || v === "") return "";
    if (typeof v === "boolean") return v ? "Yes" : "No";
    if (Array.isArray(v)) return v.map(one).filter(Boolean).join(", ");
    if (typeof v === "object") return JSON.stringify(v);
    return String(v);
  };
  if (kind === "card_ref" || kind === "card_refs") return refIds(kind, value).map(title).join(", ");
  return one(value);
}

function readOnlyEditor(field, ctx) {
  const el = h("span", { class: "prop-text prop-readonly", role: "group", "aria-label": field.label, tabindex: "0" });
  return { el, set: (value) => { el.textContent = readOnlyText(value, field.kind, ctx); }, focus: () => el.focus() };
}

function editorFor(field, handlers, ctx, selfId) {
  switch (field.kind) {
    case "longtext": return textEditor(field, handlers.onValue, true, selfId);
    case "number": return numberEditor(field, handlers.onValue, handlers.onInvalid);
    case "date": return dateEditor(field, handlers.onValue);
    case "boolean": return booleanEditor(field, handlers.onValue);
    case "select": return selectEditor(field, handlers.onValue);
    case "multiselect": return multiselectEditor(field, handlers.onValue);
    case "card_ref": return cardRefEditor(field, handlers.onValue, ctx, selfId);
    case "card_refs": return readOnlyEditor(field, ctx);
    case "world_date": return worldDateEditor(field, handlers.onValue, handlers.onInvalid, ctx);
    default: return textEditor(field, handlers.onValue, false, selfId);
  }
}

// --- the property list ---

export class PropertiesEditor {
  constructor(view) {
    this.view = view;
    this.rows = new Map();  // "f:<key>" or "c:<id>" -> row
    this.list = h("dl", { class: "props" });
    this.addButton = h("button", { type: "button", class: "button ghost add-property", "aria-haspopup": "menu", "aria-expanded": "false" },
      icon("plus", "icon small"), "Add property");
    this.addButton.addEventListener("click", () => this.openAddMenu());
    this.root = h("div", { class: "props-block" }, this.list, this.addButton);
  }

  get session() {
    return this.view.session;
  }

  fieldOf(type, key) {
    return type?.fields.find((f) => f.key === key) || { key, label: key, kind: "text", options: [], ref_types: [] };
  }

  // --- rows for the type's fields ---

  fieldRow(field) {
    const view = this.view;
    const error = h("p", { class: "prop-error", id: `${view.uid}-err-${field.key}` });
    let localError = "";
    const editor = editorFor(field, {
      onValue: (value, immediate = false) => {
        this.session.edit("fields", { [field.key]: value }, view, { immediate });
      },
      onInvalid: (message) => {
        localError = message;
        error.textContent = message;
      },
    }, view.ctx, view.id);
    const remove = iconButton("x", `Remove property ${field.label}`, { class: "icon-button prop-remove" });
    remove.addEventListener("click", () => this.removeField(field));
    const row = h("div", { class: "prop", dataset: { kind: field.kind } },
      h("dt", {}, field.label),
      h("dd", {}, editor.el, remove, error));
    editor.el.setAttribute?.("aria-describedby", error.id);
    return {
      row, editor, signature: signatureOf(field, view.ctx.store.world?.calendar),
      update: (value, ownEcho) => {
        if (!(ownEcho && focusedWithin(editor.el))) editor.set(value);
        error.textContent = localError || this.session.fieldError(field.key);
      },
    };
  }

  customRow(prop) {
    const view = this.view;
    const label = makeEditable(h("span", { class: "prop-label-text" }), {
      label: "Property name", placeholder: "Name",
      onChange: (text) => this.editCustom(prop.id, { label: text }),
    });
    const typed = prop.kind && prop.kind !== "text" && prop.kind !== "longtext";
    const value = typed
      ? h("span", { class: "prop-text prop-readonly", role: "group", "aria-label": "Property value", tabindex: "0" })
      : makeEditable(h("span", { class: "prop-text" }), {
        label: "Property value", placeholder: "Empty",
        onChange: (text) => this.editCustom(prop.id, { value: text }),
      });
    if (!typed) detectWords(value, { card: view.id, shortField: true });
    const remove = iconButton("x", "Remove custom property", { class: "icon-button prop-remove" });
    remove.addEventListener("click", () => this.removeCustom(prop.id));
    const row = h("div", { class: "prop is-custom" }, h("dt", {}, label), h("dd", {}, value, remove));
    return {
      row, signature: `custom|${prop.kind || "text"}`, label, editor: { focus: () => label.focus() },
      update: (current, ownEcho) => {
        if (!(ownEcho && focusedWithin(label))) setText(label, current.label);
        if (typed) value.textContent = readOnlyText(current.value, current.kind, view.ctx);
        else if (!(ownEcho && focusedWithin(value))) setText(value, current.value);
        remove.setAttribute("aria-label", `Remove property ${current.label || "Untitled"}`);
      },
    };
  }

  update(card, type, ownEcho) {
    const wanted = [
      ...(card.properties || []).map((key) => ({ id: `f:${key}`, field: this.fieldOf(type, key), value: card.fields?.[key] })),
      ...(card.custom_properties || []).map((prop) => ({ id: `c:${prop.id}`, prop })),
    ];
    const keep = new Set(wanted.map((w) => w.id));
    for (const [id, entry] of this.rows) {
      if (!keep.has(id)) {
        entry.row.remove();
        this.rows.delete(id);
      }
    }
    wanted.forEach((want, index) => {
      let entry = this.rows.get(want.id);
      const signature = want.field ? signatureOf(want.field, this.view.ctx.store.world?.calendar) : `custom|${want.prop.kind || "text"}`;
      if (entry && entry.signature !== signature) {  // the type changed under this row
        entry.row.remove();
        entry = null;
      }
      if (!entry) {
        entry = want.field ? this.fieldRow(want.field) : this.customRow(want.prop);
        this.rows.set(want.id, entry);
      }
      entry.update(want.field ? want.value : want.prop, ownEcho);
      if (this.list.children[index] !== entry.row) this.list.insertBefore(entry.row, this.list.children[index] || null);
    });
  }

  focusRow(id) {
    this.rows.get(id)?.editor.focus();
  }

  // --- adding and removing ---

  openAddMenu() {
    const card = this.view.card;
    const type = this.view.ctx.store.cardType(card.type);
    const unused = (type?.fields || []).filter((f) => !(card.properties || []).includes(f.key));
    openMenu(this.addButton, [
      ...unused.map((field) => ({ label: field.label, onSelect: () => this.addField(field.key) })),
      ...(unused.length ? [{ separator: true }] : []),
      { label: "Custom property…", icon: "plus", onSelect: () => this.addCustom() },
    ], { label: "Add property" });
  }

  addField(key) {
    this.session.edit("properties", [...(this.view.card.properties || []), key], this.view, { immediate: true });
    this.focusRow(`f:${key}`);
  }

  addCustom() {
    const prop = { id: crypto.randomUUID().replace(/-/g, "").slice(0, 10), label: "", value: "" };
    this.session.edit("custom_properties", [...(this.view.card.custom_properties || []), prop], this.view, { immediate: true });
    this.focusRow(`c:${prop.id}`);
  }

  removeField(field) {
    const card = this.view.card;
    const index = card.properties.indexOf(field.key);
    const previous = card.fields?.[field.key];
    this.session.edit("properties", card.properties.filter((k) => k !== field.key), this.view, { immediate: true });
    this.session.edit("fields", { [field.key]: emptyValue(field.kind) }, this.view, { immediate: true });
    this.view.ctx.notify(`Removed ${field.label}.`, {
      action: "Undo",
      run: () => {
        const properties = [...this.view.card.properties];
        properties.splice(Math.min(index, properties.length), 0, field.key);
        this.session.edit("properties", properties, this.view, { immediate: true });
        this.session.edit("fields", { [field.key]: previous ?? emptyValue(field.kind) }, this.view, { immediate: true });
        this.focusRow(`f:${field.key}`);
      },
    });
    this.addButton.focus();
  }

  editCustom(id, change) {
    const list = this.view.card.custom_properties.map((p) => (p.id === id ? { ...p, ...change } : { ...p }));
    this.session.edit("custom_properties", list, this.view);
  }

  removeCustom(id) {
    const list = [...this.view.card.custom_properties];
    const index = list.findIndex((p) => p.id === id);
    const [removed] = list.splice(index, 1);
    this.session.edit("custom_properties", list, this.view, { immediate: true });
    if (removed.label || removed.value) {
      this.view.ctx.notify(`Removed ${removed.label || "property"}.`, {
        action: "Undo",
        run: () => {
          const restored = [...this.view.card.custom_properties];
          restored.splice(Math.min(index, restored.length), 0, removed);
          this.session.edit("custom_properties", restored, this.view, { immediate: true });
          this.focusRow(`c:${removed.id}`);
        },
      });
    }
    this.addButton.focus();
  }
}

