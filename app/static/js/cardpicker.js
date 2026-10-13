// Picking cards by typing: a combobox over the world's cards, and a field of
// chosen cards (one, or several) built on it. The same pattern as the timeline
// popover's "Link a card" search: type to narrow (titles and aliases, ignoring
// case and accents), ↑ ↓ to choose, Enter to pick, Escape to close the list.
import { announce, fold, h, icon, iconButton, toneStyle, typeIcon, uid } from "./dom.js";

const MAX_MATCHES = 8;

// A card's small mark: its picture in a circle, or its type's icon. Decorative.
export function cardMark(store, doc) {
  const type = store.cardType(doc?.type);
  return doc?.thumb
    ? h("img", { class: "card-mark", src: doc.thumb, alt: "", draggable: "false", loading: "lazy", decoding: "async" })
    : typeIcon(type, "icon small");
}

// Cards matching `typed`: names starting with it first, then names containing it,
// each group by title. `skip(id)` leaves cards out (those already chosen).
export function matchCards(store, typed, skip = () => false, limit = MAX_MATCHES) {
  const needle = fold(typed.trim());
  if (!needle) return [];
  const starts = [];
  const contains = [];
  for (const doc of store.documents.values()) {
    if (doc.kind !== "card" || skip(doc.id)) continue;
    const names = [doc.title, ...(doc.aliases || [])].map(fold);
    if (names.some((name) => name.startsWith(needle))) starts.push(doc);
    else if (names.some((name) => name.includes(needle))) contains.push(doc);
  }
  const byTitle = (a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base" });
  return [...starts.sort(byTitle), ...contains.sort(byTitle)].slice(0, limit);
}

/**
 * A text box that offers matching cards. onPick(doc) runs on Enter or a click;
 * the box is then cleared. Returns { el, input, focus() }.
 */
export function cardCombobox(ctx, { label, placeholder = "Type a card's name", skip = () => false, onPick }) {
  const { store } = ctx;
  const id = uid("cp-");
  let matches = [];
  let active = -1;
  const list = h("ul", { class: "cp-list", id: `${id}-list`, role: "listbox", "aria-label": `Cards for ${label}`, hidden: true });
  const input = h("input", { type: "text", class: "cp-input link-input", autocomplete: "off", role: "combobox",
    placeholder, "aria-label": label, "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": list.id });

  const showList = (open) => {
    list.hidden = !open;
    input.setAttribute("aria-expanded", String(open));
    if (!open) input.removeAttribute("aria-activedescendant");
  };
  const highlight = (index) => {
    active = index;
    [...list.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === index)));
    if (index >= 0) {
      input.setAttribute("aria-activedescendant", list.children[index].id);
      list.children[index].scrollIntoView({ block: "nearest" });
    }
  };
  const pick = (doc) => {
    input.value = "";
    showList(false);
    onPick(doc);
  };
  const search = () => {
    matches = matchCards(store, input.value, skip);
    list.replaceChildren(...matches.map((doc, i) => {
      const type = store.cardType(doc.type);
      const li = h("li", { id: `${id}-o${i}`, role: "option", "aria-selected": "false", style: toneStyle(type) },
        h("span", { class: "cp-icon" }, cardMark(store, doc)), h("span", { class: "cp-title" }, doc.title),
        h("span", { class: "cp-type" }, type?.name || ""));
      li.addEventListener("pointerdown", (event) => event.preventDefault());  // keep focus in the box
      li.addEventListener("click", () => pick(doc));
      return li;
    }));
    showList(matches.length > 0);
    highlight(matches.length ? 0 : -1);
  };
  const none = h("span", { class: "visually-hidden", id: `${id}-none`, "aria-live": "polite" });
  input.addEventListener("input", () => {
    search();
    none.textContent = input.value.trim() && !matches.length ? "No card matches." : "";
  });
  input.addEventListener("blur", () => showList(false));
  input.addEventListener("keydown", (event) => {
    const open = !list.hidden;
    if (event.key === "Escape" && open) {
      event.preventDefault();
      event.stopPropagation();
      showList(false);
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (open && active >= 0) pick(matches[active]);
    } else if (open && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      highlight((active + (event.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length);
    } else if (!open && event.key === "ArrowDown" && input.value.trim()) {
      event.preventDefault();
      search();
    }
  });
  return { el: h("div", { class: "cp-combo" }, input, list, none), input, focus: () => input.focus() };
}

/**
 * A labelled field of chosen cards: chips (each removable) and a box to add one.
 * `single`: one card at most, and picking replaces it. onChange(ids) after each
 * pick or removal. Ids of cards that no longer exist show as "Unknown card".
 * Returns { el, set(ids), focus() }.
 */
export function cardField(ctx, { label, single = false, placeholder, onChange }) {
  const { store } = ctx;
  const labelId = uid("cf-");
  let ids = [];
  const chips = h("ul", { class: "cf-chips", "aria-labelledby": labelId });
  const combo = cardCombobox(ctx, {
    label: single ? `${label}: choose a card` : `${label}: add a card`,
    placeholder: placeholder || (single ? "Choose a card" : "Add a card"),
    skip: (id) => ids.includes(id),
    onPick: (doc) => {
      ids = single ? [doc.id] : [...ids, doc.id];
      render();
      onChange(ids);
      announce(single ? `${label}: ${doc.title}.` : `Added ${doc.title} to ${label}.`);
    },
  });

  const render = () => {
    chips.replaceChildren(...ids.map((id, index) => {
      const doc = store.getDoc("card", id);
      const title = doc?.title || "Unknown card";
      const remove = iconButton("x", `Remove ${title} from ${label}`, { class: "icon-button cf-remove" });
      remove.addEventListener("click", () => {
        ids = ids.filter((other) => other !== id);
        render();
        onChange(ids);
        announce(`Removed ${title} from ${label}.`);
        (chips.querySelectorAll(".cf-remove")[Math.min(index, ids.length - 1)] || combo.input).focus();
      });
      return h("li", { class: `cf-chip${doc ? "" : " is-unknown"}`, style: toneStyle(store.cardType(doc?.type)) },
        doc ? cardMark(store, doc) : icon("alert", "icon small"),
        h("span", { class: "cf-title", title: doc ? null : "This card no longer exists" }, title), remove);
    }));
    chips.hidden = !ids.length;
  };

  return {
    el: h("div", { class: "cf-field", role: "group", "aria-labelledby": labelId },
      h("span", { class: "cf-label", id: labelId }, label), chips, combo.el),
    set(next) {
      ids = [...(next || [])];
      render();
    },
    focus: () => combo.focus(),
    get input() { return combo.input; },
  };
}
