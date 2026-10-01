// An editable row of chips (aliases, tags): each chip has a remove button, and
// "+ Add" opens a small input.
//   Enter or ","        commit the typed text as a chip and stay ready for another
//   Escape              cancel and return to "+ Add"
//   Backspace (empty)   remove the last chip
//   leaving the input   commits anything typed
// Chip nodes are keyed by value, so updates from elsewhere never steal focus.
import { h, icon } from "./dom.js";

export function chipEditor({ label, singular, iconName, className = "", onChange }) {
  let values = [];
  const nodes = new Map();  // lowercased value -> <li>

  const list = h("ul", { class: "chip-list", role: "list" });
  const add = h("button", { type: "button", class: "chip-add" }, icon("plus", "icon small"), "Add");
  add.setAttribute("aria-label", `Add ${singular}`);
  const input = h("input", {
    type: "text", class: "chip-input", hidden: true, maxlength: 120,
    "aria-label": `New ${singular}`, placeholder: `New ${singular}…`, autocomplete: "off",
  });
  const root = h("div", { class: `chip-row ${className}`, role: "group", "aria-label": label },
    icon(iconName, "icon small chip-row-icon"), list, input, add);

  const emit = (next, focusAfter) => {
    values = next;
    render();
    onChange(next);
    focusAfter?.();
  };

  const commit = () => {
    const text = input.value.replace(/,/g, " ").replace(/\s+/g, " ").trim();
    input.value = "";
    if (!text) return false;
    if (values.some((v) => v.toLowerCase() === text.toLowerCase())) return false;
    emit([...values, text]);
    return true;
  };

  const open = () => {
    add.hidden = true;
    input.hidden = false;
    input.focus();
  };
  const close = ({ refocus = false } = {}) => {
    input.value = "";
    input.hidden = true;
    add.hidden = false;
    if (refocus) add.focus();
  };

  add.addEventListener("click", open);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      commit();
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close({ refocus: true });
    } else if (event.key === "Backspace" && !input.value && values.length) {
      event.preventDefault();
      emit(values.slice(0, -1));
    }
  });
  input.addEventListener("blur", () => {
    commit();
    // Let a click on another control land before collapsing the input.
    setTimeout(() => { if (document.activeElement !== input) close(); }, 0);
  });

  function remove(value) {
    const index = values.indexOf(value);
    const next = values.filter((v) => v !== value);
    emit(next, () => {
      // Focus the chip that took its place, else the one before, else "+ Add".
      const neighbour = next[index] ?? next[index - 1];
      const target = neighbour ? nodes.get(neighbour.toLowerCase())?.querySelector("button") : add;
      target?.focus();
    });
  }

  function chip(value) {
    const button = h("button", { type: "button", class: "chip-remove", "aria-label": `Remove ${singular} ${value}`, title: "Remove" },
      icon("x", "icon small"));
    button.addEventListener("click", () => remove(value));
    return h("li", { class: "chip" }, h("span", { class: "chip-text" }, value), button);
  }

  function render() {
    const keep = new Set(values.map((v) => v.toLowerCase()));
    for (const [key, node] of nodes) {
      if (!keep.has(key)) {
        node.remove();
        nodes.delete(key);
      }
    }
    values.forEach((value, index) => {
      const key = value.toLowerCase();
      let node = nodes.get(key);
      if (!node || node.firstChild.textContent !== value) {
        node?.remove();
        node = chip(value);
        nodes.set(key, node);
      }
      if (list.children[index] !== node) list.insertBefore(node, list.children[index] || null);
    });
  }

  return {
    root,
    update(next) {
      values = [...(next || [])];
      render();
    },
  };
}
