// Searchable pickers in popovers (spec 3 and 5): cards for reference properties,
// options for select properties, and the colour of an option.
//   A search box (a combobox) above a listbox: typing narrows, ↑ ↓ move, Enter
//   picks or toggles, Escape closes. Ticked rows are already chosen.
//   Cards: those of the property's types, a subtype's cards under their parent
//   marked with the subtype's name; "Create <type> “…”" when nothing matches.
//   Options: coloured chips; "Create “…”" adds one; the context menu (right-click,
//   Shift+F10 or the menu key) colours, renames or removes an option.
import { expandTypes } from "./cardrefs.js";
import { fold, h, icon, toneStyle, typeIcon, uid } from "./dom.js";
import { openMenu } from "./menu.js";
import { openPopover } from "./popover.js";

const MAX_ROWS = 150;
export const TONE_KEYS = ["tone-1", "tone-2", "tone-3", "tone-4", "tone-5", "tone-6"];

// --- an option's colour, as the tone properties a chip reads (--tone, --tone-ui, --tone-text) ---

export function optionToneStyle(color) {
  if (!color) return {};
  const tone = TONE_KEYS.indexOf(color) + 1;
  if (tone) return toneStyle({ id: `opt-tone-${tone}`, tone });
  if (/^#[0-9a-f]{6}$/i.test(color)) return toneStyle({ id: `opt-${color.slice(1).toLowerCase()}`, color });
  return {};
}

export function optionChip(text, color, { remove = null, label = "" } = {}) {
  const chip = h("span", { class: `opt-chip${color ? " has-tone" : ""}`, style: optionToneStyle(color) }, h("span", { class: "opt-chip-text" }, text));
  if (remove) {
    const x = h("button", { type: "button", class: "chip-x", "aria-label": `Remove ${label || text}` }, icon("x", "icon small"));
    x.addEventListener("click", (event) => { event.stopPropagation(); remove(); });
    chip.append(x);
  }
  return chip;
}

// The next tone no option of the list uses yet (spec 5), or the least used.
export function nextTone(colors) {
  const used = Object.values(colors || {});
  return TONE_KEYS.find((t) => !used.includes(t))
    || TONE_KEYS.reduce((best, t) => (used.filter((u) => u === t).length < used.filter((u) => u === best).length ? t : best));
}

// --- the shared list ---

/**
 * rows(): [{ key, node, label (spoken), selected, action, group }] in order; a row
 * with `action` runs it on Enter or click, others call onPick(row).
 */
function pickerList({ label, placeholder, rows, onPick, onRowMenu = null, multi = true, note = "", emptyText = "No matching cards" }) {
  const listId = uid("pl-");
  const input = h("input", { type: "text", class: "picker-search", role: "combobox", "aria-expanded": "true",
    "aria-controls": listId, "aria-autocomplete": "list", "aria-label": label, placeholder, autocomplete: "off", spellcheck: "false" });
  const list = h("div", { class: "picker-list", role: "listbox", id: listId, "aria-label": label, "aria-multiselectable": multi ? "true" : null });
  const status = h("p", { class: "picker-status", role: "status" });
  const root = h("div", { class: "picker" }, input, note ? h("p", { class: "picker-note" }, note) : null, list, status);
  let current = [];
  let active = -1;

  const setActive = (index) => {
    active = Math.max(-1, Math.min(index, current.length - 1));
    current.forEach((row, i) => row.el.classList.toggle("is-active", i === active));
    const row = current[active];
    if (row) {
      input.setAttribute("aria-activedescendant", row.el.id);
      row.el.scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  };

  const render = () => {
    const keepKey = current[active]?.key;
    const built = rows(input.value);
    current = [];
    const parts = [];
    let group = null;
    for (const row of built) {
      if (row.group && row.group !== group) {
        group = row.group;
        const groupId = uid("pg-");
        const g = h("div", { role: "group", "aria-labelledby": groupId, class: "picker-group" },
          h("div", { class: "picker-group-head", id: groupId, role: "presentation" }, row.group));
        parts.push(g);
      }
      const el = h("div", { class: `picker-row${row.action ? " is-action" : ""}`, role: "option", id: uid("po-"),
        "aria-selected": row.action ? null : String(Boolean(row.selected)), "aria-label": row.label || null },
        row.action ? null : h("span", { class: "picker-tick", "aria-hidden": "true" }, row.selected ? icon("check", "icon small") : null),
        row.node);
      el.addEventListener("mousedown", (event) => event.preventDefault());  // keep focus in the search box
      el.addEventListener("click", () => choose(current.findIndex((r) => r.el === el)));
      if (onRowMenu && !row.action) {
        el.addEventListener("contextmenu", (event) => {
          event.preventDefault();
          onRowMenu(row, { x: event.clientX, y: event.clientY }, el);
        });
      }
      current.push({ ...row, el });
      const last = parts.at(-1);
      if (row.group && last?.getAttribute("role") === "group") last.append(el);
      else parts.push(el);
    }
    list.replaceChildren(...parts);
    const options = built.filter((r) => !r.action).length;
    status.textContent = options ? "" : emptyText;
    const again = current.findIndex((r) => r.key === keepKey);
    setActive(again >= 0 ? again : (input.value.trim() ? 0 : -1));
  };

  const choose = (index) => {
    const row = current[index];
    if (!row) return;
    active = index;
    if (row.action) row.action(input.value);
    else onPick(row);
  };

  input.addEventListener("input", render);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") { event.preventDefault(); setActive(active + 1); }
    else if (event.key === "ArrowUp") { event.preventDefault(); setActive(active - 1); }
    else if (event.key === "Home" && event.ctrlKey) { event.preventDefault(); setActive(0); }
    else if (event.key === "End" && event.ctrlKey) { event.preventDefault(); setActive(current.length - 1); }
    else if (event.key === "Enter") { event.preventDefault(); choose(active >= 0 ? active : 0); }
    else if ((event.key === "F10" && event.shiftKey) || event.key === "ContextMenu") {
      const row = current[active];
      if (row && onRowMenu && !row.action) {
        event.preventDefault();
        const r = row.el.getBoundingClientRect();
        onRowMenu(row, { x: r.left + 12, y: r.bottom }, row.el);
      }
    }
  });
  return { root, input, render, status, setStatus: (text) => { status.textContent = text; } };
}

// --- cards ---

/**
 * Pick cards for a reference property.
 * options: label, refTypes ([] = any card), single, selfId, chosen() -> ids,
 * onToggle(id) (single: onPick(id) and close), onCreate(typeId, title) -> Promise<id>,
 * extra(typed) -> rows with an `action`, listed first (a conversation's free-text
 * speaker name; single pickers close after one runs).
 */
export function openCardPicker(anchor, ctx, { label, refTypes = [], single = false, selfId = "", chosen, onToggle, onCreate, returnFocus, extra = null }) {
  const { store } = ctx;
  const types = store.world?.card_types || [];
  const allowed = refTypes.length ? expandTypes(types, refTypes) : null;
  const top = (type) => (type?.parent ? types.find((t) => t.id === type.parent) || type : type);
  const typeName = (id) => types.find((t) => t.id === id)?.name || id;
  let popover = null;

  const rows = (typed) => {
    const needle = fold(typed.trim());
    const picked = new Set(chosen());
    const found = [];
    let exact = false;
    for (const doc of store.documents.values()) {
      if (doc.kind !== "card" || doc.id === selfId) continue;
      if (allowed && !allowed.has(doc.type)) continue;
      const names = [doc.title, ...(doc.aliases || [])].map(fold);
      if (needle && !names.some((n) => n.includes(needle))) continue;
      if (needle && names.some((n) => n === needle)) exact = true;
      found.push(doc);
    }
    const typeOf = (doc) => types.find((t) => t.id === doc.type);
    found.sort((a, b) => (top(typeOf(a))?.name || "").localeCompare(top(typeOf(b))?.name || "")
      || a.title.localeCompare(b.title, undefined, { sensitivity: "base" }));
    const first = (extra?.(typed) || []).map((row) => ({ ...row, group: "", action: async (text) => {
      await row.action(text);
      if (single) popover.close({ restoreFocus: true });
      else list.render();
    } }));
    const out = found.slice(0, MAX_ROWS).map((doc) => {
      const type = typeOf(doc);
      const sub = type?.parent ? type.name : "";
      return {
        key: doc.id, selected: picked.has(doc.id), group: top(type)?.name || "Cards",
        label: `${doc.title}${sub ? `, ${sub}` : ""}`,
        node: h("span", { class: "picker-card", style: toneStyle(type) }, typeIcon(type, "icon small"),
          h("span", { class: "picker-card-title" }, doc.title), sub ? h("span", { class: "picker-sub" }, sub) : null),
      };
    });
    out.push(...first);
    if (typed.trim() && !exact && onCreate) {
      const creatable = refTypes.length ? refTypes : types.filter((t) => !t.parent).map((t) => t.id);
      for (const typeId of creatable.slice(0, 8)) {
        const type = types.find((t) => t.id === typeId);
        out.push({
          key: `create:${typeId}`, label: `Create ${typeName(typeId)} “${typed.trim()}”`,
          node: h("span", { class: "picker-create" }, icon("plus", "icon small"), `Create ${typeName(typeId)} “${typed.trim()}”`),
          action: async (text) => {
            try {
              const id = await onCreate(type?.id || typeId, text.trim());
              if (id) pick(id);
            } catch (error) {
              list.setStatus(`Couldn't create the card. ${error.message}`);
            }
          },
        });
      }
    }
    return out;
  };

  const pick = (id) => {
    onToggle(id);
    if (single) popover.close({ restoreFocus: true });
    else list.render();
  };
  const list = pickerList({ label, placeholder: "Search cards", rows, multi: !single, onPick: (row) => pick(row.key) });
  popover = openPopover(anchor, list.root, { label, className: "picker-popover", returnFocus });
  list.render();
  list.input.focus();
  return popover;
}

// --- options ---

/**
 * Pick options for a select or multiselect property.
 * options: label, multi, options(), colors(), chosen() -> values, note (where a new
 * option goes), onToggle(option), onCreate(text) -> Promise, onColor(option, color),
 * onRename(option) -> Promise, onRemove(option) -> Promise.
 */
export function openOptionPicker(anchor, ctx, p) {
  let popover = null;
  const rows = (typed) => {
    const needle = fold(typed.trim());
    const picked = new Set(p.chosen());
    const colors = p.colors();
    const out = p.options().filter((o) => !needle || fold(o).includes(needle)).map((option) => ({
      key: option, selected: picked.has(option), label: option, option,
      node: optionChip(option, colors[option]),
    }));
    const text = typed.trim();
    if (text && !p.options().some((o) => o === text) && p.onCreate) {
      out.push({
        key: "create", label: `Create “${text}”`,
        node: h("span", { class: "picker-create" }, icon("plus", "icon small"), `Create “${text}”`),
        action: async () => {
          try {
            await p.onCreate(text);
            list.input.value = "";
            if (!p.multi) popover.close({ restoreFocus: true });
            else list.render();
          } catch (error) {
            list.setStatus(error.message);
          }
        },
      });
    }
    return out;
  };
  const rowMenu = (row, at, el) => {
    openMenu(el, [
      { label: "Colour…", icon: "palette", onSelect: () => openTonePicker(el, {
        label: `Colour of ${row.option}`, current: p.colors()[row.option] || "", parent: popover,
        onPick: async (color) => { await p.onColor(row.option, color); list.render(); },
      }) },
      { label: "Rename option…", icon: "edit", onSelect: async () => { await p.onRename(row.option); list.render(); } },
      { separator: true },
      { label: "Remove option…", icon: "trash", danger: true, onSelect: async () => { await p.onRemove(row.option); list.render(); } },
    ], { label: `Option ${row.option}`, at, returnFocus: list.input });
  };
  const list = pickerList({
    label: p.label, placeholder: "Search or create an option", rows, multi: p.multi, note: p.note || "",
    emptyText: p.options().length ? "No matching options" : "No options yet",
    onPick: (row) => {
      p.onToggle(row.option);
      if (!p.multi) popover.close({ restoreFocus: true });
      else list.render();
    },
    onRowMenu: rowMenu,
  });
  popover = openPopover(anchor, list.root, { label: p.label, className: "picker-popover", returnFocus: p.returnFocus });
  list.render();
  list.input.focus();
  return popover;
}

// --- an option's colour: the style's six tones, none, or any colour ---

export function openTonePicker(anchor, { label, current = "", onPick, parent = null }) {
  let popover = null;
  const choose = (value) => {
    onPick(value);
    popover.close({ restoreFocus: true });
  };
  const swatches = TONE_KEYS.map((tone, i) => {
    const b = h("button", { type: "button", class: `tone-swatch${current === tone ? " is-current" : ""}`, style: optionToneStyle(tone),
      "aria-label": `Tone ${i + 1}`, "aria-pressed": String(current === tone) });
    b.addEventListener("click", () => choose(tone));
    return b;
  });
  const none = h("button", { type: "button", class: "button ghost small", "aria-pressed": String(!current) }, "No colour");
  none.addEventListener("click", () => choose(""));
  const hexId = uid("hex-");
  const wheel = h("input", { type: "color", class: "tone-wheel", value: /^#/.test(current) ? current : "#888888", "aria-label": "Custom colour" });
  const hex = h("input", { type: "text", id: hexId, class: "tone-hex", value: /^#/.test(current) ? current : "", maxlength: 7, placeholder: "#rrggbb", autocomplete: "off", spellcheck: "false" });
  const error = h("p", { class: "form-error", role: "alert" });
  const apply = h("button", { type: "button", class: "button small" }, "Use");
  wheel.addEventListener("input", () => { hex.value = wheel.value; });
  apply.addEventListener("click", () => {
    if (!/^#[0-9a-fA-F]{6}$/.test(hex.value.trim())) {
      error.textContent = "Use # and six hex digits.";
      return;
    }
    choose(hex.value.trim().toLowerCase());
  });
  hex.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); apply.click(); } });
  const root = h("div", { class: "tone-picker" },
    h("div", { class: "tone-swatches", role: "group", "aria-label": "Tones" }, swatches),
    none,
    h("div", { class: "tone-custom" }, wheel, h("label", { for: hexId, class: "visually-hidden" }, "Custom colour as hex"), hex, apply),
    error);
  popover = openPopover(anchor, root, { label, className: "tone-popover", side: "right", parent });
  (swatches.find((s) => s.classList.contains("is-current")) || swatches[0]).focus();
  return popover;
}
