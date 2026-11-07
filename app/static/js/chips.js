// An editable row of chips (aliases, tags): each chip has a remove button, and
// "+ Add" opens a small input.
//   Enter or ","        commit the typed text as a chip and stay ready for another
//   Escape              close the suggestions, else cancel and return to "+ Add"
//   Backspace (empty)   remove the last chip
//   leaving the input   commits anything typed
// Chip nodes are keyed by value, so updates from elsewhere never steal focus.
//
// Options for tags:
//   normalize(text, values) -> { value } | { error }   clean a typed chip (default:
//                                  commas and runs of spaces become one space)
//   same(a, b)                  whether two chips are the same (default: ignoring case)
//   suggest(text, values) -> [{ value, hint, label }]   turns the input into a
//                                  combobox (WAI-ARIA 1.2: listbox popup,
//                                  aria-activedescendant); ↑ ↓ move, Enter picks
//   onChipClick(value, event)   makes each chip's text a button
//   chipLabel(value)            that button's accessible name
//   decorate(value) -> { key, node } | null   something shown before the chip's
//                                  text (a tag's card button); rebuilt by
//                                  refresh() only when its key changes
// A suggestion may carry `icon` (a node shown before it) and `exact: true` (added
// exactly as spelled, skipping normalize: a card's title chosen as a tag).
import { h, icon, uid } from "./dom.js";

const defaultNormalize = (text) => ({ value: text.replace(/,/g, " ").replace(/\s+/g, " ").trim() });
const defaultSame = (a, b) => a.toLowerCase() === b.toLowerCase();

export function chipEditor({
  label, singular, iconName, className = "", onChange,
  normalize = defaultNormalize, same = defaultSame, suggest = null, onChipClick = null, chipLabel = null,
  chipTitle = "", maxLength = 120, decorate = null,
}) {
  let values = [];
  const nodes = new Map();  // value -> <li>

  const list = h("ul", { class: "chip-list", role: "list" });
  const add = h("button", { type: "button", class: "chip-add" }, icon("plus", "icon small"), "Add");
  add.setAttribute("aria-label", `Add ${singular}`);
  const input = h("input", {
    type: "text", class: "chip-input", hidden: true, maxlength: maxLength,
    "aria-label": `New ${singular}`, placeholder: `New ${singular}…`, autocomplete: "off",
  });
  const error = h("p", { class: "chip-error", role: "status" });

  // The suggestion list (only with `suggest`).
  const listId = uid("chip-options-");
  const options = suggest ? h("ul", { class: "chip-options", id: listId, role: "listbox", "aria-label": `Existing ${singular}s`, hidden: true }) : null;
  let shown = [];   // suggestions on screen
  let active = -1;  // index into shown, -1 for none
  if (suggest) {
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", listId);
  }
  const inputWrap = suggest ? h("span", { class: "chip-combo" }, input, options) : input;
  const root = h("div", { class: `chip-row ${className}`, role: "group", "aria-label": label },
    icon(iconName, "icon small chip-row-icon"), list, inputWrap, add, error);

  const emit = (next, focusAfter) => {
    values = next;
    render();
    onChange(next);
    focusAfter?.();
  };

  const commit = (text = input.value, { exact = false } = {}) => {
    input.value = "";
    if (!text.trim()) return false;
    const result = exact ? { value: text } : normalize(text, values);
    if (result.error) {
      error.textContent = result.error;
      input.value = text;  // keep it so it can be fixed
      return false;
    }
    error.textContent = "";
    if (!result.value || values.some((v) => same(v, result.value))) return false;
    emit([...values, result.value]);
    return true;
  };

  // --- suggestions ---

  function setActive(index) {
    active = index;
    [...(options?.children || [])].forEach((li, i) => li.setAttribute("aria-selected", String(i === index)));
    if (index >= 0 && options.children[index]) {
      input.setAttribute("aria-activedescendant", options.children[index].id);
      options.children[index].scrollIntoView({ block: "nearest" });
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  }

  function showOptions(open) {
    if (!suggest) return;
    shown = open ? suggest(input.value, values) : [];
    options.replaceChildren(...shown.map((option, i) => {
      const li = h("li", { class: "chip-option", role: "option", id: `${listId}-${i}`, "aria-selected": "false",
        "aria-label": option.label || option.value },
        option.icon || null,
        h("span", { class: "chip-option-text" }, option.value),
        option.hint ? h("span", { class: "chip-option-hint", "aria-hidden": "true" }, option.hint) : null);
      // Keep focus in the input while choosing with the mouse.
      li.addEventListener("pointerdown", (event) => event.preventDefault());
      li.addEventListener("click", () => pick(i));
      return li;
    }));
    options.hidden = !shown.length;
    input.setAttribute("aria-expanded", String(shown.length > 0));
    setActive(-1);
  }

  function pick(index) {
    const option = shown[index];
    if (!option) return;
    commit(option.value, { exact: Boolean(option.exact) });
    showOptions(false);
    input.focus();
  }

  const open = () => {
    add.hidden = true;
    input.hidden = false;
    input.focus();
    showOptions(true);
  };
  const close = ({ refocus = false } = {}) => {
    input.value = "";
    input.hidden = true;
    add.hidden = false;
    error.textContent = "";
    showOptions(false);
    if (refocus) add.focus();
  };

  add.addEventListener("click", open);
  input.addEventListener("input", () => {
    error.textContent = "";
    showOptions(true);
  });
  input.addEventListener("keydown", (event) => {
    const listOpen = shown.length > 0;
    if (suggest && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      if (!listOpen) {
        showOptions(true);
        if (shown.length) setActive(event.key === "ArrowDown" ? 0 : shown.length - 1);
        return;
      }
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive(active < 0 ? (step > 0 ? 0 : shown.length - 1) : (active + step + shown.length) % shown.length);
    } else if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      if (event.key === "Enter" && listOpen && active >= 0) pick(active);
      else {
        commit();
        showOptions(false);
      }
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      if (listOpen) showOptions(false);
      else close({ refocus: true });
    } else if (event.key === "Backspace" && !input.value && values.length) {
      event.preventDefault();
      emit(values.slice(0, -1));
    } else if (event.key === "Tab") {
      showOptions(false);
    }
  });
  input.addEventListener("blur", () => {
    commit();
    // Let a click on another control land before collapsing the input.
    setTimeout(() => {
      if (document.activeElement === input) return;
      if (error.textContent) {
        showOptions(false);  // keep the typed text and its message on screen
        return;
      }
      close();
    }, 0);
  });

  function remove(value) {
    const index = values.indexOf(value);
    const next = values.filter((v) => v !== value);
    emit(next, () => {
      // Focus the chip that took its place, else the one before, else "+ Add".
      const neighbour = next[index] ?? next[index - 1];
      const target = neighbour ? nodes.get(neighbour)?.querySelector(".chip-remove") : add;
      target?.focus();
    });
  }

  function chip(value) {
    const button = h("button", { type: "button", class: "chip-remove", "aria-label": `Remove ${singular} ${value}`, title: "Remove" },
      icon("x", "icon small"));
    button.addEventListener("click", () => remove(value));
    let text;
    if (onChipClick) {
      text = h("button", { type: "button", class: "chip-text chip-link", "aria-label": chipLabel ? chipLabel(value) : value, title: chipTitle || null }, value);
      text.addEventListener("click", (event) => onChipClick(value, event));
    } else {
      text = h("span", { class: "chip-text" }, value);
    }
    const li = h("li", { class: "chip", dataset: { singular } }, text, button);
    decorateChip(li, value);
    return li;
  }

  // The decoration (a tag's card button) sits first in the chip. Rebuilt only
  // when its key changes, so a focused button isn't pulled away.
  function decorateChip(li, value) {
    if (!decorate) return;
    const result = decorate(value);
    const key = result?.key ?? "";
    if (li.dataset.decoration === key) return;
    li.dataset.decoration = key;
    li.querySelector(".chip-decoration")?.remove();
    li.classList.toggle("is-decorated", Boolean(result));
    if (result) {
      result.node.classList.add("chip-decoration");
      li.prepend(result.node);
    }
  }

  function render() {
    const keep = new Set(values);
    for (const [key, node] of nodes) {
      if (!keep.has(key)) {
        node.remove();
        nodes.delete(key);
      }
    }
    values.forEach((value, index) => {
      let node = nodes.get(value);
      if (!node) {
        node = chip(value);
        nodes.set(value, node);
      }
      if (list.children[index] !== node) list.insertBefore(node, list.children[index] || null);
    });
  }

  return {
    root,
    update(next) {
      values = [...new Set(next || [])];
      render();
      this.refresh();
    },
    // Re-check every chip's decoration (titles or aliases changed somewhere).
    refresh() {
      for (const [value, li] of nodes) decorateChip(li, value);
    },
  };
}
