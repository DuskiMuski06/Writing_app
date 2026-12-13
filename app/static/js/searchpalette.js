// Global search (Ctrl+K, or the search button in the top bar): a modal palette
// over GET /api/worlds/{w}/search (app/search.py).
//
// The input is a combobox driving a listbox of results (WAI-ARIA 1.2, with
// aria-activedescendant, so focus never leaves the input). ↑ ↓ move, Enter opens
// (bringing an already-open tab forward), Ctrl+Enter opens beside, Escape closes
// and focus goes back to where it was. Kind chips (Cards, Words, Events,
// Map places, Documents) and Filter (card type and tag selects, shown in the dialog itself:
// a popup menu would sit outside the modal, where it can't be reached) narrow
// the search. With nothing
// typed it lists the documents opened most recently. A key after a pause asks at
// once; keys in quick succession wait SEARCH_DELAY after the last one (M4, option
// (b)); an answer older than the newest request is dropped. The
// dialog has its own live region, since a modal hides the page's announcer.
import { api, urls } from "./api.js";
import { dialogShell } from "./dialogs.js";
import { emphasised, h, icon, toneStyle, typeIcon, uid } from "./dom.js";
import { getKind } from "./kinds/index.js";
import { showWordIn } from "./kinds/language.js";
import { tagGroups } from "./tags.js";
import { tagCardMark } from "./tagcards.js";

export const SEARCH_SHORTCUT = { key: "k", label: "Ctrl+K" };
const SEARCH_DELAY = 120;  // ms
const RECENT_SHOWN = 8;
const KIND_CHIPS = [["card", "Cards"], ["word", "Words"], ["event", "Events"], ["scene", "Scenes"], ["chapter", "Chapters"], ["note", "Notes"], ["mapitem", "Map places"], ["doc", "Documents"]];
const KIND_ICONS = { word: "language", event: "timeline", scene: "plan", chapter: "pen", note: "canvas", frame: "canvas", checklist: "canvas", mapitem: "map" };

// Remembered while the page is open, so reopening keeps the chosen narrowing.
const memory = { kinds: new Set(KIND_CHIPS.map(([k]) => k)), type: "", tag: "" };
let openDialog = null;

export function isShortcut(event) {
  return (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === SEARCH_SHORTCUT.key;
}

export function openSearch(ctx, { opener = document.activeElement } = {}) {
  if (openDialog) {
    openDialog.querySelector(".sp-input")?.focus();
    return;
  }
  const { store, workspace } = ctx;
  const id = uid("sp-");
  const dialog = dialogShell("Search");
  dialog.classList.add("search-palette");
  openDialog = dialog;

  const input = h("input", {
    type: "text", class: "sp-input", role: "combobox", autocomplete: "off", spellcheck: "false",
    "aria-autocomplete": "list", "aria-expanded": "true", "aria-controls": `${id}-list`,
    "aria-label": "Search cards, words, events, scenes, chapters, places on maps and documents", "aria-describedby": `${id}-hint`,
    placeholder: "Search everything…  #tag narrows to a tag",
  });
  const list = h("ul", { class: "sp-list", id: `${id}-list`, role: "listbox", "aria-label": "Results" });
  const status = h("p", { class: "sp-status", "aria-hidden": "true" });
  const live = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  const chips = KIND_CHIPS.map(([kind, label]) => {
    const chip = h("button", { type: "button", class: "chip-toggle sp-kind", "aria-pressed": String(memory.kinds.has(kind)), dataset: { kind } },
      icon(kind === "card" ? "card" : kind === "doc" ? "file" : KIND_ICONS[kind], "icon small"), label);
    chip.addEventListener("click", () => {
      if (memory.kinds.has(kind) && memory.kinds.size === 1) return;  // keep at least one
      if (memory.kinds.has(kind)) memory.kinds.delete(kind);
      else memory.kinds.add(kind);
      chip.setAttribute("aria-pressed", String(memory.kinds.has(kind)));
      run(0);
    });
    return chip;
  });
  const filterButton = h("button", { type: "button", class: "button ghost small sp-filter", "aria-expanded": "false",
    "aria-controls": `${id}-filters` }, icon("filter", "icon small"), "Filter");
  const typeSelect = h("select", { class: "fl-select", id: `${id}-type` });
  const tagSelect = h("select", { class: "fl-select", id: `${id}-tag` });
  const filters = h("div", { class: "sp-filters", id: `${id}-filters`, hidden: true },
    h("label", { for: `${id}-type` }, "Card type"), typeSelect,
    h("label", { for: `${id}-tag` }, "Tag"), tagSelect);
  const narrowed = h("span", { class: "sp-narrowed" });
  dialog.append(h("div", { class: "dialog-body sp-body" },
    h("div", { class: "sp-bar" }, icon("search", "icon small sp-icon"), input),
    h("div", { class: "sp-tools" },
      h("div", { class: "sp-kinds", role: "group", "aria-label": "Search in" }, chips),
      filterButton, narrowed),
    filters, status, list, live,
    h("p", { class: "sp-hint", id: `${id}-hint` }, "↑ ↓ to move · Enter to open · Ctrl+Enter to open beside · Esc to close")));

  let items = [];   // what the list shows: hits or recent documents
  let active = -1;
  let seq = 0;
  let timer = null;
  let lastKey = -Infinity;  // when the last key asked for a search

  // --- narrowing by card type and tag ---

  function renderNarrowed() {
    const type = store.cardType(memory.type);
    const parts = [];
    if (memory.type) parts.push(type ? type.name : "a deleted type");
    if (memory.tag) parts.push(`#${memory.tag}`);
    narrowed.replaceChildren();
    filterButton.classList.toggle("has-filter", parts.length > 0);
    filterButton.setAttribute("aria-label", parts.length ? `Filter: cards, ${parts.join(", ")}` : "Filter by card type or tag");
    if (!parts.length) return;
    const clear = h("button", { type: "button", class: "link-button" }, "Clear");
    clear.addEventListener("click", () => {
      memory.type = "";
      memory.tag = "";
      typeSelect.value = "";
      tagSelect.value = "";
      renderNarrowed();
      run(0);
      input.focus();
    });
    narrowed.append(`Cards only · ${parts.join(" · ")} · `, clear);
  }

  function fillFilters() {
    const types = store.world?.card_types || [];
    typeSelect.replaceChildren(h("option", { value: "" }, "Any type"), ...types.map((t) => h("option", { value: t.id }, t.name)));
    tagSelect.replaceChildren(h("option", { value: "" }, "Any tag"),
      ...tagGroups(store).map((g) => h("option", { value: g.tag }, `#${g.tag} (${g.count})`)));
    typeSelect.value = memory.type;
    tagSelect.value = memory.tag;
  }
  filterButton.addEventListener("click", () => {
    const open = filters.hidden;
    if (open) fillFilters();
    filters.hidden = !open;
    filterButton.setAttribute("aria-expanded", String(open));
    if (open) typeSelect.focus();
  });
  typeSelect.addEventListener("change", () => { memory.type = typeSelect.value; renderNarrowed(); run(0); });
  tagSelect.addEventListener("change", () => { memory.tag = tagSelect.value; renderNarrowed(); run(0); });

  // --- results ---

  function recentItems() {
    return workspace.recent
      .map((key) => {
        const i = key.indexOf(":");
        const kind = key.slice(0, i);
        const docId = key.slice(i + 1);
        const doc = store.getDoc(kind, docId);
        if (!doc) return null;
        const subtitle = kind === "card" ? store.cardType(doc.type)?.name || "Card" : getKind(kind)?.singular || kind;
        return { kind: kind === "card" ? "card" : "doc", doc_kind: kind, id: docId, title: doc.title, subtitle, type: doc.type, recent: true };
      })
      .filter(Boolean).slice(0, RECENT_SHOWN);
  }

  function itemIcon(item) {
    if (item.kind === "card") {
      const type = store.cardType(item.type);
      return h("span", { class: "sp-mark", style: toneStyle(type) }, typeIcon(type, "icon small"));
    }
    const name = item.kind === "doc" ? getKind(item.doc_kind)?.icon || "file" : KIND_ICONS[item.kind];
    return h("span", { class: "sp-mark" }, icon(name, "icon small"));
  }

  function render(newItems, statusText, spoken) {
    items = newItems;
    list.replaceChildren(...items.map((item, index) => {
      const option = h("li", { class: "sp-option", role: "option", id: `${id}-opt-${index}`, "aria-selected": "false" },
        itemIcon(item),
        h("span", { class: "sp-text" },
          h("span", { class: "sp-title" }, emphasised(item.title, item.title_ranges || [], "sp-hit")),
          h("span", { class: "sp-sub" }, item.subtitle || ""),
          item.tags?.length
            ? h("span", { class: "sp-tags" }, item.tags.map((tag) => h("span", { class: "sp-tag" }, tagCardMark(store, tag, item.id), `#${tag}`)))
            : null,
          item.snippet
            ? h("span", { class: "sp-snippet" }, h("span", { class: "sp-where" }, `${item.field}: `), emphasised(item.snippet.text, item.snippet.ranges, "sp-hit"))
            : null));
      option.addEventListener("pointerdown", (event) => event.preventDefault());  // keep focus in the input
      option.addEventListener("pointermove", () => { if (active !== index) setActive(index); });
      option.addEventListener("click", (event) => choose(index, event.ctrlKey || event.metaKey));
      return option;
    }));
    status.textContent = statusText;
    live.textContent = "";
    setTimeout(() => { live.textContent = spoken; }, 30);
    setActive(items.length ? 0 : -1);
  }

  function setActive(index) {
    active = index;
    [...list.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === index)));
    if (index >= 0) {
      input.setAttribute("aria-activedescendant", list.children[index].id);
      list.children[index].scrollIntoView({ block: "nearest" });
    } else {
      input.removeAttribute("aria-activedescendant");
    }
  }

  function showRecent() {
    const recent = recentItems();
    render(recent, recent.length ? "Recently opened" : "Type to search.",
      recent.length ? `${recent.length} recently opened ${recent.length === 1 ? "document" : "documents"}.` : "Type to search.");
  }

  function run(delay = SEARCH_DELAY) {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q && !memory.type && !memory.tag) {
      seq += 1;  // anything still on its way is now stale
      showRecent();
      return;
    }
    // A key after a pause asks at once; keys in quick succession wait SEARCH_DELAY
    // after the last one, so a fast typist still sends one request, not five.
    const now = performance.now();
    if (delay && now - lastKey >= SEARCH_DELAY) delay = 0;
    lastKey = now;
    timer = setTimeout(async () => {
      const mine = ++seq;
      const params = new URLSearchParams({ q, kinds: [...memory.kinds].join(","), limit: "40" });
      if (memory.type) params.set("type", memory.type);
      if (memory.tag) params.set("tag", memory.tag);
      try {
        const result = await api.get(`${urls.world(store.worldId)}/search?${params}`);
        if (mine !== seq || !dialog.open) return;
        const n = result.total;
        const shown = result.hits.length;
        const text = n === 0 ? "No results." : n > shown ? `${n} results; the best ${shown} are shown.` : `${n} ${n === 1 ? "result" : "results"}.`;
        render(result.hits, text, text);
      } catch (error) {
        if (mine !== seq) return;
        render([], `Search failed. ${error.message}`, `Search failed. ${error.message}`);
      }
    }, delay);
  }

  // --- opening ---

  function choose(index, beside) {
    const item = items[index];
    if (!item) return;
    close(false);
    if (item.kind === "word") {
      showWordIn(ctx, item.language_id, item.id, { beside });
    } else if (item.kind === "event") {
      ctx.open("timeline", item.doc_id, { beside, focus: { entry: item.id } });
    } else if (item.kind === "scene") {
      ctx.open("plan", item.doc_id, { beside, focus: { [item.target]: item.id } });
    } else if (item.kind === "note" || item.kind === "frame" || item.kind === "checklist") {
      ctx.open("canvas", item.doc_id, { beside, focus: { item: item.id } });
    } else if (item.kind === "mapitem") {
      ctx.open("map", item.doc_id, { beside, focus: { x: item.x, y: item.y, item: item.id, layer: item.layer_id } });
    } else if (item.kind === "chapter") {
      // The chapter's written text, opened at the first match (or the start).
      ctx.open("chapter", `${item.doc_id}~${item.id}`, { beside, state: { title: item.title },
        focus: item.at !== undefined ? { at: item.at, length: item.length } : true });
    } else {
      ctx.open(item.kind === "card" ? "card" : item.doc_kind, item.id, { beside, focus: true });
    }
  }

  input.addEventListener("input", () => run());
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!items.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive(Math.max(0, Math.min(items.length - 1, active + step)));
    } else if (event.key === "Home" && event.ctrlKey && items.length) {
      event.preventDefault();
      setActive(0);
    } else if (event.key === "End" && event.ctrlKey && items.length) {
      event.preventDefault();
      setActive(items.length - 1);
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (active >= 0) choose(active, event.ctrlKey || event.metaKey);
    }
  });

  let restore = true;
  function close(restoreFocus = true) {
    restore = restoreFocus;
    if (dialog.open) dialog.close();
  }
  dialog.addEventListener("close", () => {
    clearTimeout(timer);
    seq += 1;
    openDialog = null;
    if (restore && opener?.isConnected) opener.focus();
  });

  document.body.append(dialog);
  renderNarrowed();
  dialog.showModal();
  input.focus();
  run(0);
}
