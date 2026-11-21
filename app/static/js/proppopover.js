// The property popover (spec 1 and 2): "Add property" opens it to add one; a
// property's label opens it to edit that property.
//   A name field at the top. Adding: typing filters the type's fields not shown
//   yet (choosing one shows it); choosing a kind makes a property of this card
//   with that name. Editing: the name renames in place, the current kind is
//   ticked, and Delete is at the bottom.
//   "Type": the kinds of value. "Select ▸" opens the world's lists to copy.
//   "References": one row per top-level card type; a type with subtypes has a ▸
//   with "Any <type>" and each subtype.
// What each choice does is the PropertiesEditor's (properties.js): this only asks.
import { api, urls } from "./api.js";
import { fold, h, icon, typeIcon, toneStyle, uid } from "./dom.js";
import { openPopover } from "./popover.js";
import { optionChip } from "./pickers.js";

export const KINDS = [
  { kind: "text", label: "Text", icon: "letter" },
  { kind: "longtext", label: "Long text", icon: "align-left" },
  { kind: "number", label: "Number", icon: "hash" },
  { kind: "select", label: "Select", icon: "tag", lists: true },
  { kind: "multiselect", label: "Multi-select", icon: "tag", lists: true },
  { kind: "date", label: "Date", icon: "timeline" },
  { kind: "world_date", label: "World date", icon: "hourglass" },
  { kind: "boolean", label: "Yes/No", icon: "check" },
  { kind: "card_refs", label: "All cards", icon: "card", any: true },
];

export const kindLabel = (kind) => (kind === "card_ref" ? "One card" : KINDS.find((k) => k.kind === kind)?.label || kind);

// Rows move with ↑ ↓ (Home, End), → opens a row's ▸, ← closes a child popover.
function rovingRows(container) {
  container.addEventListener("keydown", (event) => {
    const rows = [...container.querySelectorAll(".pp-row:not([disabled])")];
    const at = rows.indexOf(document.activeElement);
    if (at < 0) return;
    const go = (i) => { event.preventDefault(); rows[(i + rows.length) % rows.length].focus(); };
    if (event.key === "ArrowDown") go(at + 1);
    else if (event.key === "ArrowUp") go(at - 1);
    else if (event.key === "Home") go(0);
    else if (event.key === "End") go(rows.length - 1);
    else if (event.key === "ArrowRight" && rows[at].getAttribute("aria-haspopup")) { event.preventDefault(); rows[at].click(); }
  });
}

function row({ iconNode, text, checked = false, submenu = false, danger = false, hint = "", onClick, style = null }) {
  const b = h("button", { type: "button", class: `pp-row${danger ? " is-danger" : ""}`, style,
    "aria-haspopup": submenu ? "dialog" : null, "aria-expanded": submenu ? "false" : null, "aria-pressed": checked ? "true" : null },
  h("span", { class: "pp-tick", "aria-hidden": "true" }, checked ? icon("check", "icon small") : null),
  iconNode, h("span", { class: "pp-text" }, text), hint ? h("span", { class: "pp-hint" }, hint) : null,
  submenu ? icon("chevron-right", "icon small pp-more") : null);
  b.addEventListener("click", onClick);
  return b;
}

/**
 * editor: the PropertiesEditor. target: null to add, or { field } / { prop } to edit.
 * Asks the editor: showField(key), createCustom(spec), rename(target, label),
 * retype(target, spec), remove(target), countForType() -> Promise<number>.
 */
export function openPropertyPopover(anchor, editor, target = null) {
  const view = editor.view;
  const { store } = view.ctx;
  const card = view.card;
  const type = store.cardType(card.type);
  const types = store.world?.card_types || [];
  const topTypes = types.filter((t) => !t.parent);
  const editing = Boolean(target);
  let current = target?.field || target?.prop || null;
  const isField = Boolean(target?.field);
  const nameId = uid("pp-name-");
  const name = h("input", { type: "text", id: nameId, class: "pp-name", autocomplete: "off", spellcheck: "false",
    maxlength: 120, value: current?.label || "", placeholder: "Property name" });
  const fieldsBox = h("div", { class: "pp-section pp-fields" });
  const note = h("p", { class: "pp-note", role: "status" });
  const body = h("div", { class: "pp" },
    h("label", { class: "visually-hidden", for: nameId }, editing ? "Name" : "New property's name"), name, note, fieldsBox);
  let popover = null;

  const spec = (kind, extra = {}) => ({ label: name.value.trim(), kind, options: [], option_colors: {}, ref_types: [], ...extra });
  const choose = async (kind, extra = {}) => {
    if (editing) {
      const done = await editor.retype(target, { kind, ...extra });
      if (done !== false) popover.close({ restoreFocus: true });
    } else {
      popover.close();
      editor.createCustom(spec(kind, extra));
    }
  };

  // --- the name ---
  if (editing) {
    // Enter commits; so does leaving the field. Opening the confirmation takes focus
    // from the field too, so one name is committed once.
    let committing = null;
    const commit = async () => {
      const label = name.value.trim();
      if (!label || label === current.label || committing === label) return;
      committing = label;
      const ok = await editor.rename(target, label);
      if (ok === false) name.value = current.label;
      else current = { ...current, label };
      committing = null;
    };
    name.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); commit(); } });
    name.addEventListener("change", commit);
  } else {
    name.addEventListener("input", () => renderFields());
    name.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        const first = fieldsBox.querySelector(".pp-row");
        if (first) first.click();
        else choose("text");
      }
    });
  }

  // Adding: the type's fields not on this card yet, narrowed by the name.
  const renderFields = () => {
    if (editing) return;
    const needle = fold(name.value.trim());
    const unused = (type?.fields || []).filter((f) => !(card.properties || []).includes(f.key)
      && (!needle || fold(f.label).includes(needle)));
    fieldsBox.replaceChildren(...(unused.length ? [h("p", { class: "pp-head" }, `${type.name} properties`)] : []),
      ...unused.map((f) => row({ iconNode: icon("plus", "icon small"), text: f.label, hint: kindLabel(f.kind),
        onClick: () => { popover.close(); editor.showField(f.key); } })));
  };

  // --- "Type" ---
  const kindRows = KINDS.map((k) => {
    const checked = editing && (current.kind === k.kind && (!k.any || !(current.ref_types || []).length));
    if (k.lists) {
      const r = row({ iconNode: icon(k.icon, "icon small"), text: k.label, checked, submenu: true,
        onClick: () => openLists(r, k.kind) });
      return r;
    }
    return row({ iconNode: icon(k.icon, "icon small"), text: k.label, checked,
      onClick: () => choose(k.kind, k.any ? { ref_types: [] } : {}) });
  });

  // "Select ▸": a new list, or a copy of one of the world's lists (not linked after).
  const openLists = async (anchorRow, kind) => {
    const box = h("div", { class: "pp pp-lists" });
    const child = openPopover(anchorRow, box, { label: kindLabel(kind), side: "right", parent: popover, className: "pp-popover" });
    const keepOptions = editing && ["select", "multiselect"].includes(current.kind);
    box.append(row({ iconNode: icon("plus", "icon small"), text: keepOptions ? "Keep this list" : "New list",
      onClick: () => { child.close(); choose(kind, keepOptions ? {} : { options: [], option_colors: {} }); } }));
    rovingRows(box);
    box.querySelector(".pp-row").focus();
    try {
      const { lists } = await api.get(`${urls.world(store.worldId)}/option-lists`);
      if (lists.length) box.append(h("p", { class: "pp-head" }, "Copy a list"));
      for (const list of lists) {
        box.append(row({
          iconNode: null, text: list.label, hint: list.source,
          onClick: () => { child.close(); choose(kind, { options: [...list.options], option_colors: { ...list.option_colors } }); },
        }));
        box.lastChild.append(h("span", { class: "pp-sample", "aria-hidden": "true" },
          list.options.slice(0, 3).map((o) => optionChip(o, list.option_colors[o]))));
      }
    } catch {
      box.append(h("p", { class: "pp-note" }, "Couldn't load the world's lists."));
    }
  };

  // --- "References" ---
  const refRows = topTypes.map((t) => {
    const subs = types.filter((s) => s.parent === t.id);
    const refs = current?.ref_types || [];
    const checked = editing && ["card_ref", "card_refs"].includes(current.kind)
      && (refs.includes(t.id) || subs.some((s) => refs.includes(s.id)));
    const r = row({ iconNode: typeIcon(t, "icon small"), text: t.name, checked, submenu: subs.length > 0, style: toneStyle(t),
      onClick: () => {
        if (!subs.length) return choose(refKind(), { ref_types: [t.id] });
        const box = h("div", { class: "pp pp-subtypes" },
          row({ iconNode: typeIcon(t, "icon small"), text: `Any ${t.name}`, checked: editing && refs.includes(t.id),
            onClick: () => { child.close(); choose(refKind(), { ref_types: [t.id] }); } }),
          ...subs.map((s) => row({ iconNode: typeIcon(s, "icon small"), text: s.name, style: toneStyle(s),
            checked: editing && refs.includes(s.id),
            onClick: () => { child.close(); choose(refKind(), { ref_types: [s.id] }); } })));
        const child = openPopover(r, box, { label: t.name, side: "right", parent: popover, className: "pp-popover" });
        rovingRows(box);
        box.querySelector(".pp-row").focus();
      } });
    return r;
  });
  // One card or several, for a reference being edited.
  let several = !editing || current.kind !== "card_ref";
  const refKind = () => (several ? "card_refs" : "card_ref");
  const severalBox = h("input", { type: "checkbox", id: uid("pp-several-") });
  severalBox.checked = several;
  severalBox.addEventListener("change", async () => {
    several = severalBox.checked;
    if (editing && ["card_ref", "card_refs"].includes(current.kind) && current.kind !== refKind()) {
      const ok = await editor.retype(target, { kind: refKind() });
      if (ok === false) { several = !several; severalBox.checked = several; }
    }
  });
  const severalRow = h("label", { class: "pp-check", for: severalBox.id }, severalBox, "Holds several cards");

  const sections = [
    h("p", { class: "pp-head" }, "Type"), h("div", { class: "pp-section" }, kindRows),
    h("p", { class: "pp-head" }, "References"), h("div", { class: "pp-section" }, refRows),
  ];
  if (editing && ["card_ref", "card_refs"].includes(current.kind)) sections.push(severalRow);
  body.append(...sections);

  if (editing) {
    const remove = row({ iconNode: icon("trash", "icon small"), text: isField ? `Hide from this card` : "Delete", danger: true,
      onClick: async () => { popover.close(); editor.remove(target); } });
    body.append(h("div", { class: "pp-foot" }, remove));
    if (isField) {
      editor.countForType().then((n) => {
        note.textContent = `Changes this property on all ${n} ${type?.name || ""} card${n === 1 ? "" : "s"}.`;
      }).catch(() => {});
    }
  }

  rovingRows(body);
  renderFields();
  popover = openPopover(anchor, body, { label: editing ? `Property ${current.label || ""}`.trim() : "Add property", className: "pp-popover" });
  name.focus();
  if (editing) name.select();
  return popover;
}
