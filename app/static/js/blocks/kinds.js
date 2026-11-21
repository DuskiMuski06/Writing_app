// What each kind of block draws inside its frame (spec 7). The frame (title bar,
// tools, menu, moving, resizing) is the BodyEditor's (body.js); a kind draws only
// its content:
//   mount(ctx) -> { root, update(block, apply), focus(at = "start" | "end") }
// ctx: { block, cardId, card() (the card as the session has it), store, open,
//        change(edit(data), { immediate }), notify }.
//   change() edits a copy of the block's data and saves it (debounced unless
//   immediate). update() brings the content up to date with a new copy of the
//   block; `apply(el, text)` sets text unless the user is typing in el (null: own
//   edit, leave text alone).
// Plain text stays plain: every text is a makeEditable region or an input.
import { h, icon, iconButton, typeIcon, toneStyle, announce } from "../dom.js";
import { focusEnd, focusStart, makeEditable, setText } from "../editable.js";
import { watch as detectWords } from "../detect.js";
import { openCardPicker } from "../pickers.js";
import { api, urls } from "../api.js";
import { newId } from "./ops.js";
import { media } from "./media.js";
import { embed, EMBED_KINDS } from "./embed.js";

// Keep a list of items (stats rows, conversation lines) drawn in order, by id:
// existing elements are updated in place, never rebuilt, so focus stays put.
function keyed(container, items, made, make, update) {
  const keep = new Set(items.map((item) => item.id));
  for (const [id, parts] of made) {
    if (!keep.has(id)) { parts.root.remove(); made.delete(id); }
  }
  items.forEach((item, index) => {
    let parts = made.get(item.id);
    if (!parts) { parts = make(item); made.set(item.id, parts); } else update(parts, item, index);
    if (container.children[index] !== parts.root) container.insertBefore(parts.root, container.children[index] || null);
  });
}

// An input that reads like text until touched.
function input(className, label, placeholder, value, onInput) {
  const el = h("input", { type: "text", class: `blk-input ${className}`, "aria-label": label, placeholder, autocomplete: "off", value: value ?? "" });
  el.addEventListener("input", () => onInput(el.value));
  return el;
}

const setInput = (apply) => (el, value) => {
  if (!apply) return;
  if (el === document.activeElement) return;
  if (el.value !== String(value ?? "")) el.value = String(value ?? "");
};

// Reorder by keyboard (Alt+↑/↓ on an item's handle) and by dragging the handle.
function itemHandle(label, list, onMove) {
  const handle = h("button", { type: "button", class: "blk-item-handle", "aria-label": label, title: `${label}. Drag, or Alt+↑ / Alt+↓.` }, icon("grip", "icon small"));
  handle.addEventListener("keydown", (event) => {
    if (!event.altKey || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    onMove(event.key === "ArrowUp" ? -1 : 1, handle);
  });
  handle.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    const item = handle.closest("[data-item]");
    const startY = event.clientY;
    item.classList.add("is-dragging");
    handle.setPointerCapture(event.pointerId);
    let to = null;
    const move = (e) => {
      const siblings = [...list.children];
      to = siblings.findIndex((s) => { const r = s.getBoundingClientRect(); return e.clientY < r.top + r.height / 2; });
      if (to < 0) to = siblings.length;
      for (const s of siblings) s.classList.toggle("is-drop-before", siblings.indexOf(s) === to && Math.abs(e.clientY - startY) > 4);
      list.classList.toggle("is-drop-end", to === siblings.length && Math.abs(e.clientY - startY) > 4);
    };
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", up);
      item.classList.remove("is-dragging");
      list.classList.remove("is-drop-end");
      for (const s of list.children) s.classList.remove("is-drop-before");
      const from = [...list.children].indexOf(item);
      if (to === null || from < 0) return;
      const target = to > from ? to - 1 : to;
      if (target !== from) onMove(target - from, handle);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", up);
  });
  return handle;
}

const moveItem = (items, id, delta) => {
  const from = items.findIndex((item) => item.id === id);
  const to = Math.max(0, Math.min(items.length - 1, from + delta));
  if (from < 0 || from === to) return null;
  const out = [...items];
  const [item] = out.splice(from, 1);
  out.splice(to, 0, item);
  return out;
};

// --- text: a plain-text body, edited and marked as section bodies were ---

function textBody(ctx, { label, placeholder }) {
  const body = makeEditable(h("div", { class: "section-body" }), {
    multiline: true, label, placeholder,
    onChange: (text) => ctx.change((data) => { data.body = text; }),
  });
  detectWords(body, { card: ctx.cardId });  // dictionary words, and other cards' names, are marked
  setText(body, ctx.block.data?.body || "");
  return body;
}

const text = {
  label: "Text", icon: "letter",
  mount(ctx) {
    const body = textBody(ctx, { label: "Text", placeholder: "Write here…" });
    return {
      root: body,
      update(block, apply) { apply?.(body, block.data?.body || ""); },
      focus(at = "start") { (at === "end" ? focusEnd : focusStart)(body); },
    };
  },
};

// --- note: a callout in one of the style's tones, or none ---

const note = {
  label: "Note", icon: "note",
  mount(ctx) {
    const body = textBody(ctx, { label: "Note", placeholder: "Write here…" });
    const root = h("div", { class: "blk-note" }, body);
    return {
      root,
      update(block, apply) { apply?.(body, block.data?.body || ""); },
      focus(at = "start") { (at === "end" ? focusEnd : focusStart)(body); },
    };
  },
};

// --- stats: label and value rows; a numeric max draws a bar of value / max ---

const asNumber = (value) => {
  if (value === null || value === undefined || String(value).trim() === "") return null;
  const n = Number(String(value).trim().replace(",", "."));
  return Number.isFinite(n) ? n : null;
};

const stats = {
  label: "Stats", icon: "stats",
  mount(ctx) {
    let rows = structuredClone(ctx.block.data?.rows || []);
    const made = new Map();
    const tbody = h("tbody", {});
    const table = h("table", { class: "blk-stats" },
      h("thead", { class: "visually-hidden" }, h("tr", {}, h("th", {}, ""), h("th", { scope: "col" }, "Label"), h("th", { scope: "col" }, "Value"), h("th", { scope: "col" }, "Max"), h("th", {}, ""))),
      tbody);
    const add = h("button", { type: "button", class: "blk-add" }, icon("plus", "icon small"), "Add row");
    const root = h("div", { class: "blk-stats-wrap" }, table, add);

    const save = (immediate = false) => ctx.change((data) => { data.rows = structuredClone(rows); }, { immediate });
    const edit = (id, key, value) => {
      const row = rows.find((r) => r.id === id);
      if (!row) return;
      row[key] = key === "max" ? asNumber(value) : value;
      draw(made.get(id), row);
      save();
    };
    const draw = (parts, row) => {
      const max = asNumber(row.max);
      const value = asNumber(row.value);
      const shown = max !== null && max > 0 && value !== null;
      parts.bar.hidden = !shown;
      if (shown) {
        const share = Math.max(0, Math.min(1, value / max));
        parts.fill.style.width = `${share * 100}%`;
        parts.bar.setAttribute("aria-valuenow", String(value));
        parts.bar.setAttribute("aria-valuemax", String(max));
        parts.bar.setAttribute("aria-label", `${row.label || "Value"}: ${value} of ${max}`);
      }
    };
    const make = (row) => {
      const label = input("blk-stat-label", "Label", "Label", row.label, (v) => edit(row.id, "label", v));
      const value = input("blk-stat-value", `Value of ${row.label || "this row"}`, "Value", row.value, (v) => edit(row.id, "value", v));
      const max = input("blk-stat-max", `Maximum of ${row.label || "this row"}`, "Max", row.max ?? "", (v) => edit(row.id, "max", v));
      max.inputMode = "decimal";
      const fill = h("span", { class: "blk-bar-fill" });
      const bar = h("span", { class: "blk-bar", role: "meter", "aria-valuemin": "0" }, fill);
      const remove = iconButton("x", "Remove row", { class: "icon-button blk-item-x" });
      remove.addEventListener("click", () => {
        const index = rows.findIndex((r) => r.id === row.id);
        rows = rows.filter((r) => r.id !== row.id);
        sync();
        save(true);
        const next = rows[Math.min(index, rows.length - 1)];
        (next ? made.get(next.id).label : add).focus();
      });
      const handle = itemHandle("Move row", tbody, (delta, from) => {
        const moved = moveItem(rows, row.id, delta);
        if (!moved) return;
        rows = moved;
        sync();
        save(true);
        from.focus();
        announce(`Row moved ${delta < 0 ? "up" : "down"}.`);
      });
      label.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); value.focus(); } });
      value.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); addRow(row.id); } });
      const parts = {
        root: h("tr", { dataset: { item: row.id } },
          h("td", { class: "blk-stat-grip" }, handle),
          h("td", { class: "blk-stat-name" }, label),
          h("td", { class: "blk-stat-cell" }, h("span", { class: "blk-stat-line" }, value, h("span", { class: "blk-stat-of", "aria-hidden": "true" }, "/"), max), bar),
          h("td", {}, remove)),
        label, value, max, bar, fill,
      };
      draw(parts, row);
      return parts;
    };
    const update = (parts, row, apply) => {
      const set = setInput(apply);
      set(parts.label, row.label);
      set(parts.value, row.value);
      set(parts.max, row.max ?? "");
      draw(parts, row);
    };
    let applyNow = null;
    const sync = () => keyed(tbody, rows, made, make, (parts, row) => update(parts, row, applyNow));
    const addRow = (after = null) => {
      const row = { id: newId(), label: "", value: "", max: null };
      const at = after ? rows.findIndex((r) => r.id === after) + 1 : rows.length;
      rows.splice(at, 0, row);
      sync();
      save(true);
      made.get(row.id).label.focus();
    };
    add.addEventListener("click", () => addRow());
    sync();
    return {
      root,
      update(block, apply) {
        if (apply) rows = structuredClone(block.data?.rows || []);
        applyNow = apply;
        sync();
        applyNow = null;
      },
      focus(at = "start") {
        const list = [...made.values()];
        const parts = at === "end" ? list.at(-1) : list[0];
        (parts ? parts.label : add).focus();
      },
    };
  },
};

// --- conversation: lines of a speaker (a card, or a name) and what they say ---

function speakerOf(line) {
  return line.speaker_card_id ? `card:${line.speaker_card_id}` : line.speaker_name ? `name:${line.speaker_name.toLowerCase()}` : "";
}

const conversation = {
  label: "Conversation", icon: "chat",
  mount(ctx) {
    const { store } = ctx;
    let lines = structuredClone(ctx.block.data?.lines || []);
    const made = new Map();
    const list = h("ol", { class: "blk-lines" });
    const add = h("button", { type: "button", class: "blk-add" }, icon("plus", "icon small"), "Add line");
    const root = h("div", { class: "blk-conversation" }, list, add);
    const save = (immediate = false) => ctx.change((data) => { data.lines = structuredClone(lines); }, { immediate });
    const find = (id) => lines.find((l) => l.id === id);

    const drawSpeaker = (parts, line) => {
      const doc = line.speaker_card_id ? store.getDoc("card", line.speaker_card_id) : null;
      const type = doc ? store.cardType(doc.type) : null;
      const name = doc ? doc.title : line.speaker_card_id ? "(a card no longer here)" : line.speaker_name;
      parts.speaker.className = `blk-speaker${line.speaker_card_id ? " is-card" : ""}${name ? "" : " is-empty"}`;
      Object.assign(parts.speaker.style, { "--tone": "", "--tone-ui": "", "--tone-text": "" });
      for (const [k, v] of Object.entries(type ? toneStyle(type) : {})) parts.speaker.style.setProperty(k, v);
      parts.speaker.replaceChildren(...(doc ? [typeIcon(type, "icon small")] : []), h("span", {}, name || "Speaker"));
      parts.speaker.setAttribute("aria-label", name ? `Speaker: ${name}. Change` : "Choose the speaker");
      parts.open.hidden = !doc;
      parts.open.setAttribute("aria-label", doc ? `Open ${doc.title}` : "Open");
    };
    const pickSpeaker = (line, button) => openCardPicker(button, ctx, {
      label: "Speaker", single: true, chosen: () => (find(line.id)?.speaker_card_id ? [find(line.id).speaker_card_id] : []),
      returnFocus: button,
      extra: (typed) => {
        const name = typed.trim();
        const current = find(line.id);
        const rows = [];
        if (name) rows.push({ key: "name", label: `Use “${name}” as the name`, node: h("span", { class: "picker-create" }, icon("letter", "icon small"), `Use “${name}” as the name`),
          action: () => setSpeaker(line.id, { speaker_card_id: "", speaker_name: name }) });
        if (current && (current.speaker_card_id || current.speaker_name)) rows.push({ key: "none", label: "No speaker", node: h("span", { class: "picker-create" }, icon("x", "icon small"), "No speaker"),
          action: () => setSpeaker(line.id, { speaker_card_id: "", speaker_name: "" }) });
        return rows;
      },
      onToggle: (id) => setSpeaker(line.id, { speaker_card_id: id, speaker_name: "" }),
      onCreate: async (typeId, title) => {
        const card = await api.post(urls.cards(store.worldId), { type: typeId, title, body: [] });
        await store.refreshDocuments();
        announce(`Created ${title}.`);
        return card.id;
      },
    });
    const setSpeaker = (id, speaker) => {
      const line = find(id);
      if (!line) return;
      Object.assign(line, speaker);
      drawSpeaker(made.get(id), line);
      save(true);
    };
    const make = (line) => {
      const speaker = h("button", { type: "button", class: "blk-speaker", "aria-haspopup": "dialog" });
      speaker.addEventListener("click", () => pickSpeaker(line, speaker));
      const open = iconButton("external", "Open", { class: "icon-button blk-speaker-open" });
      open.addEventListener("click", (event) => {
        const id = find(line.id)?.speaker_card_id;
        if (id) ctx.open("card", id, { beside: event.ctrlKey || event.metaKey });
      });
      const said = makeEditable(h("div", { class: "blk-line-text" }), {
        multiline: true, label: "What is said", placeholder: "Write here…",
        onChange: (value) => { const l = find(line.id); if (l) { l.text = value; save(); } },
        onKeyDown: (event) => {
          if (event.key !== "Enter" || event.isComposing || event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return false;
          event.preventDefault();
          addLine(line.id);
          return true;
        },
      });
      detectWords(said, { card: ctx.cardId });
      setText(said, line.text || "");
      const remove = iconButton("x", "Remove line", { class: "icon-button blk-item-x" });
      remove.addEventListener("click", () => {
        const index = lines.findIndex((l) => l.id === line.id);
        lines = lines.filter((l) => l.id !== line.id);
        sync();
        save(true);
        const next = lines[Math.min(index, lines.length - 1)];
        (next ? made.get(next.id).said : add).focus();
      });
      const handle = itemHandle("Move line", list, (delta, from) => {
        const moved = moveItem(lines, line.id, delta);
        if (!moved) return;
        lines = moved;
        sync();
        save(true);
        from.focus();
        announce(`Line moved ${delta < 0 ? "up" : "down"}.`);
      });
      const parts = { root: h("li", { class: "blk-line", dataset: { item: line.id } }, handle, h("span", { class: "blk-speaker-box" }, speaker, open), said, remove), speaker, open, said };
      drawSpeaker(parts, line);
      return parts;
    };
    // Enter in a line: the next line, with the other speaker of the last two.
    const addLine = (after = null) => {
      const at = after ? lines.findIndex((l) => l.id === after) : lines.length - 1;
      const current = lines[at];
      const before = lines[at - 1];
      const other = current && before && speakerOf(before) !== speakerOf(current) ? before : null;
      const line = { id: newId(), speaker_card_id: other?.speaker_card_id || "", speaker_name: other?.speaker_name || "", text: "" };
      lines.splice(at + 1, 0, line);
      sync();
      save(true);
      made.get(line.id).said.focus();
    };
    add.addEventListener("click", () => addLine());
    let applyNow = null;
    const sync = () => keyed(list, lines, made, make, (parts, line) => {
      drawSpeaker(parts, line);
      applyNow?.(parts.said, line.text || "");
    });
    sync();
    return {
      root,
      update(block, apply) {
        if (apply) lines = structuredClone(block.data?.lines || []);
        applyNow = apply;
        sync();  // speakers' titles too, which change elsewhere
        applyNow = null;
      },
      focus(at = "start") {
        const all = [...made.values()];
        const parts = at === "end" ? all.at(-1) : all[0];
        if (parts) (at === "end" ? focusEnd : focusStart)(parts.said);
        else add.focus();
      },
    };
  },
};

// --- a kind this version doesn't know: kept exactly as it is, never dropped ---

const unknown = {
  label: "Unknown block", icon: "alert",
  mount(ctx) {
    const root = h("p", { class: "blk-unknown" }, icon("alert", "icon small"),
      h("span", {}, `Unknown block (“${String(ctx.block.kind)}”). It's kept as it is.`));
    return { root, update() {}, focus() { root.closest(".block")?.querySelector(".block-handle")?.focus(); } };
  },
};

export const KINDS = { text, media, note, stats, conversation, embed };
// What "Add block" and the quick-add bar offer, in their order there (spec 11).
// "embed:<kind>" is an embed block of that document kind, picked when added.
export const OFFERED = ["text", "media", "stats", "embed:map", "embed:canvas", "embed:timeline", "embed:tree", "note", "conversation"];
const OFFERS = Object.fromEntries(Object.entries(EMBED_KINDS).map(([kind, info]) => [`embed:${kind}`, info]));

export const kindOf = (kind) => KINDS[kind] || OFFERS[kind] || unknown;
export const kindLabel = (kind) => kindOf(kind).label;
