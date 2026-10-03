// Timelines: saved documents holding entries (events with world dates, see
// app/timelines.py), plus the World date fields of cards they choose to show.
//
// This is the List layout: entries in date order (or in story order for an
// order-only timeline), each opening an editing dialog. The horizontal axis
// layout builds on the same data.
//
// Entries change one at a time through their own endpoints, and each change
// returns the whole timeline, which goes through store.setDocument so other
// panes and windows showing it update too.
import { api } from "../api.js";
import { formatDate, position } from "../calendar.js";
import { worldDateInput } from "../dateinput.js";
import { createDoc, docMenuItems, docUrl, renameDoc } from "../docactions.js";
import { announce, h, icon, iconButton, toneVar, typeIcon, uid } from "../dom.js";
import { closeMenu, isMenuOpenFor, openMenu } from "../menu.js";
import { registerKind } from "./index.js";

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// "c. 112 FA – 40 SA"
function whenText(calendar, entry) {
  if (!entry.start) return "Undated";
  return entry.end ? `${formatDate(calendar, entry.start)} – ${formatDate(calendar, entry.end)}` : formatDate(calendar, entry.start);
}

// --- the entry dialog ---

function entryDialog(ctx, { entry = null, calendar, lanes, onSave, onDelete }) {
  const id = uid("tl-");
  const dialog = h("dialog", { class: "dialog tl-dialog", "aria-labelledby": `${id}-title` });
  const close = iconButton("x", "Close", { class: "icon-button dialog-close" });
  close.addEventListener("click", () => dialog.close(""));

  const field = (name, label, control) => {
    const error = h("p", { class: "form-error tl-field-error", id: `${id}-${name}-error` });
    control.setAttribute?.("aria-describedby", error.id);
    return { name, control, error, el: h("div", { class: "form-field" }, label, control, error) };
  };
  const title = h("input", { type: "text", id: `${id}-t`, maxlength: 200, autocomplete: "off", placeholder: "e.g. Founding of Varn" });
  const card = h("select", { id: `${id}-c` }, h("option", { value: "" }, "— none —"),
    [...ctx.store.documents.values()].filter((d) => d.kind === "card")
      .sort((a, b) => a.title.localeCompare(b.title)).map((d) => h("option", { value: d.id }, d.title)));
  const start = worldDateInput(calendar, "Start", { inputClass: "tl-input" });
  const end = worldDateInput(calendar, "End", { inputClass: "tl-input" });
  const lane = h("input", { type: "text", id: `${id}-l`, maxlength: 60, list: `${id}-lanes`, autocomplete: "off", placeholder: "optional" });
  const note = h("textarea", { id: `${id}-n`, rows: 3, maxlength: 5000 });

  const fields = {
    title: field("title", h("label", { for: title.id }, "Title ", h("span", { class: "hint-inline" }, "or pick a card")), title),
    card_id: field("card_id", h("label", { for: card.id }, "Card"), card),
    start: field("start", h("span", { class: "tl-label" }, "Start"), start.el),
    end: field("end", h("span", { class: "tl-label" }, "End ", h("span", { class: "hint-inline" }, "for a span")), end.el),
    lane: field("lane", h("label", { for: lane.id }, "Lane"), lane),
    note: field("note", h("label", { for: note.id }, "Note"), note),
  };
  const formError = h("p", { class: "form-error", role: "alert" });
  const save = h("button", { type: "submit", class: "button primary" }, entry ? "Save entry" : "Add entry");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  cancel.addEventListener("click", () => dialog.close(""));
  const extras = [];
  if (entry && onDelete) {
    const remove = h("button", { type: "button", class: "button ghost danger" }, icon("trash", "icon small"), "Delete entry");
    remove.addEventListener("click", async () => {
      dialog.close("");
      await onDelete();
    });
    extras.push(remove);
  }
  const form = h("form", { class: "dialog-body tl-form" },
    h("div", { class: "tl-form-row" }, fields.title.el, fields.card_id.el),
    fields.start.el, fields.end.el,
    h("div", { class: "tl-form-row" }, fields.lane.el),
    fields.note.el,
    h("datalist", { id: `${id}-lanes` }, lanes.map((name) => h("option", { value: name }))),
    formError,
    h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }, extras), cancel, save));
  dialog.append(h("div", { class: "dialog-head" }, h("h2", { id: `${id}-title` }, entry ? "Edit entry" : "New entry"), close), form);

  title.value = entry?.title || "";
  card.value = entry?.card_id || "";
  start.set(entry?.start || null);
  end.set(entry?.end || null);
  lane.value = entry?.lane || "";
  note.value = entry?.note || "";

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    for (const f of Object.values(fields)) f.error.textContent = "";
    formError.textContent = "";
    if (start.badInput() || end.badInput()) {
      formError.textContent = "Dates need whole numbers.";
      return;
    }
    save.disabled = true;
    try {
      await onSave({ title: title.value, card_id: card.value, start: start.value(), end: end.value(), lane: lane.value, note: note.value });
      dialog.close("ok");
    } catch (error) {
      const errors = error.detail?.errors;
      if (errors) {
        for (const [key, message] of Object.entries(errors)) (fields[key]?.error || formError).textContent = message;
        (fields[Object.keys(errors)[0]]?.el.querySelector("input, select, textarea") || title).focus();
      } else {
        formError.textContent = error.message;
      }
      save.disabled = false;
    }
  });
  dialog.addEventListener("close", () => setTimeout(() => dialog.remove(), 0));
  document.body.append(dialog);
  dialog.showModal();
  (entry ? title : card.value ? start : title).focus();
}

// --- the view ---

class TimelineView {
  constructor(container, id, ctx) {
    this.ctx = ctx;
    this.id = id;
    this.doc = null;
    this.cardDates = { fields: [], items: [] };
    this.alive = true;

    this.addButton = h("button", { type: "button", class: "button primary small" }, icon("plus", "icon small"), "Add entry");
    this.addButton.addEventListener("click", () => this.edit(null));
    const modeButton = (mode, label) => {
      const button = h("button", { type: "button", class: "rel-mode", "aria-pressed": "false", dataset: { mode } }, label);
      button.addEventListener("click", () => this.setData({ mode }, `${label}.`));
      return button;
    };
    this.modeButtons = [modeButton("dated", "By date"), modeButton("sequence", "Order only")];
    this.datesButton = h("button", { type: "button", class: "button ghost small", "aria-haspopup": "menu", "aria-expanded": "false" },
      icon("card", "icon small"), "Card dates");
    this.datesButton.addEventListener("click", () => {
      if (isMenuOpenFor(this.datesButton)) closeMenu();
      else openMenu(this.datesButton, this.datesMenu(), { label: "Card dates" });
    });
    this.summary = h("p", { class: "rel-summary" });
    this.list = h("div", { class: "tl-list" });
    this.message = h("p", { class: "pane-message" }, "Loading…");
    this.root = h("div", { class: "tl-view" },
      h("div", { class: "rel-toolbar" },
        this.addButton,
        h("div", { class: "rel-modes", role: "group", "aria-label": "Order" }, this.modeButtons),
        this.datesButton),
      this.summary, this.message, this.list);
    container.append(this.root);

    this.onDocument = (event) => {
      if (event.detail.doc.id !== this.id) return;
      const before = JSON.stringify(this.doc?.data.card_dates);
      this.doc = event.detail.doc;
      if (JSON.stringify(this.doc.data.card_dates) !== before) this.loadCardDates();
      else this.render();
    };
    this.onCards = () => this.scheduleCardDates();
    ctx.store.addEventListener("document", this.onDocument);
    ctx.store.addEventListener("card", this.onCards);
    ctx.store.addEventListener("documents", this.onCards);
    ctx.store.addEventListener("world", this.onCards);
    this.load();
  }

  get calendar() {
    return this.ctx.store.world?.calendar || { eras: [], months: [] };
  }

  get url() {
    return docUrl(this.ctx, this.id);
  }

  async load() {
    try {
      this.doc = await api.get(this.url);
      await this.loadCardDates();
      this.message.hidden = true;
      if (this.focusWhenReady) this.focus();
    } catch (error) {
      this.message.textContent = `Couldn't open this timeline. ${error.message}`;
    }
  }

  async loadCardDates() {
    try {
      this.cardDates = await api.get(`${this.url}/card-dates`);
    } catch {
      // Cards' dates are extra; the timeline's own entries still show.
    }
    if (this.alive) this.render();
  }

  scheduleCardDates() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.loadCardDates(), 400);
  }

  // Apply a change the server returns as the whole timeline.
  apply(doc) {
    this.ctx.store.setDocument(doc, this);
  }

  async setData(data, message) {
    try {
      this.apply(await api.patch(this.url, { data }));
      if (message) announce(message);
    } catch (error) {
      this.ctx.notify(`Couldn't change the timeline. ${error.message}`);
    }
  }

  datesMenu() {
    const chosen = this.doc?.data.card_dates || [];
    const fields = this.cardDates.fields;
    if (!fields.length) {
      return [{ label: "No World date properties yet", disabled: true, hint: "add one in Card types" }];
    }
    return [
      { heading: "Show cards' dates" },
      ...fields.map((f) => ({
        label: f.label, checkbox: true, checked: chosen.includes(f.key),
        onSelect: () => this.setData({ card_dates: chosen.includes(f.key) ? chosen.filter((k) => k !== f.key) : [...chosen, f.key] },
          `${chosen.includes(f.key) ? "Hiding" : "Showing"} ${f.label} dates.`),
      })),
    ];
  }

  lanes() {
    return [...new Set((this.doc?.data.entries || []).map((e) => e.lane).filter(Boolean))].sort();
  }

  edit(entry) {
    entryDialog(this.ctx, {
      entry,
      calendar: this.calendar,
      lanes: this.lanes(),
      onSave: async (values) => {
        const result = entry
          ? await api.patch(`${this.url}/entries/${encodeURIComponent(entry.id)}`, values)
          : await api.post(`${this.url}/entries`, values);
        this.apply(result.document);
        this.focusEntry = result.entry_id;
        announce(entry ? "Entry saved." : "Entry added.");
      },
      onDelete: entry ? () => this.remove(entry) : null,
    });
  }

  async remove(entry) {
    const index = this.doc.data.entries.findIndex((e) => e.id === entry.id);
    try {
      this.apply((await api.delete(`${this.url}/entries/${encodeURIComponent(entry.id)}`)).document);
      this.addButton.focus();
      this.ctx.notify(`Deleted “${entry.title}”.`, {
        action: "Undo",
        run: async () => {
          const { id, ...values } = entry;
          const result = await api.post(`${this.url}/entries`, { ...values, index });
          this.apply(result.document);
        },
      });
    } catch (error) {
      this.ctx.notify(`Couldn't delete the entry. ${error.message}`);
    }
  }

  async move(entry, delta, button) {
    const index = this.doc.data.entries.findIndex((e) => e.id === entry.id);
    try {
      const result = await api.post(`${this.url}/entries/${encodeURIComponent(entry.id)}/move`, { index: index + delta });
      this.apply(result.document);
      this.focusAfter = { id: entry.id, action: button.dataset.action };
      announce(`Moved to position ${Math.max(1, Math.min(index + delta + 1, this.doc.data.entries.length))}.`);
    } catch (error) {
      this.ctx.notify(`Couldn't move the entry. ${error.message}`);
    }
  }

  // --- rendering ---

  cardRef(cardId) {
    const doc = this.ctx.store.getDoc("card", cardId);
    if (!doc) return null;
    const type = this.ctx.store.cardType(doc.type);
    const button = h("button", { type: "button", class: "ref", style: { "--tone": toneVar(type) }, title: "Open the card" },
      typeIcon(type, "icon small"), doc.title);
    button.addEventListener("click", () => this.ctx.open("card", cardId, { beside: true }));
    return button;
  }

  entryRow(entry, number) {
    const title = h("button", { type: "button", class: "tl-title", dataset: { entry: entry.id } }, entry.title);
    title.addEventListener("click", () => this.edit(entry));
    const tools = [];
    if (number) {
      const up = iconButton("arrow-up", `Move ${entry.title} earlier`, { class: "icon-button tl-tool", dataset: { action: "up" } });
      const down = iconButton("arrow-down", `Move ${entry.title} later`, { class: "icon-button tl-tool", dataset: { action: "down" } });
      up.addEventListener("click", () => this.move(entry, -1, up));
      down.addEventListener("click", () => this.move(entry, 1, down));
      tools.push(up, down);
    }
    // The linked card, unless the entry is simply named after it: then an icon opens it.
    const card = entry.card_id ? this.ctx.store.getDoc("card", entry.card_id) : null;
    let link = null;
    if (card && card.title !== entry.title) {
      link = h("span", { class: "tl-linked" }, "· ", this.cardRef(entry.card_id));
    } else if (card) {
      link = iconButton("link", `Open card ${card.title}`, { class: "icon-button tl-tool tl-open" });
      link.addEventListener("click", () => this.ctx.open("card", card.id, { beside: true }));
    }
    return h("li", { class: `tl-row${entry.end ? " is-span" : ""}`, dataset: { entry: entry.id } },
      h("span", { class: "tl-when" }, number ? `${number}.` : entry.start ? whenText(this.calendar, entry) : "—"),
      h("div", { class: "tl-main" },
        title,
        link,
        entry.lane ? h("span", { class: "chip tl-lane" }, entry.lane) : null,
        number && entry.start ? h("span", { class: "tl-sub" }, whenText(this.calendar, entry)) : null,
        entry.note ? h("p", { class: "tl-note" }, entry.note) : null),
      h("div", { class: "tl-tools" }, tools));
  }

  cardDateRow(item) {
    const doc = this.ctx.store.getDoc("card", item.card_id);
    return h("li", { class: "tl-row is-card-date" },
      h("span", { class: "tl-when" }, formatDate(this.calendar, item.date)),
      h("div", { class: "tl-main" }, this.cardRef(item.card_id) || doc?.title || "", h("span", { class: "tl-sub" }, item.label)),
      h("div", { class: "tl-tools" }));
  }

  render() {
    if (!this.doc) return;
    const { mode, entries, card_dates: chosen } = this.doc.data;
    for (const button of this.modeButtons) {
      const on = button.dataset.mode === mode;
      button.setAttribute("aria-pressed", String(on));
      button.classList.toggle("is-on", on);
    }
    const shownDates = mode === "dated" ? this.cardDates.items.filter((i) => chosen.includes(i.field) && this.ctx.store.getDoc("card", i.card_id)) : [];
    this.datesButton.classList.toggle("has-filter", chosen.length > 0);
    this.datesButton.setAttribute("aria-label", chosen.length ? `Card dates (${chosen.length} shown)` : "Card dates");

    const hadFocus = this.list.contains(document.activeElement)
      ? { entry: document.activeElement.closest("[data-entry]")?.dataset.entry, action: document.activeElement.dataset.action }
      : null;
    const sections = [];
    let undated = [];
    if (mode === "sequence") {
      sections.push(h("ol", { class: "tl-items" }, entries.map((e, i) => this.entryRow(e, i + 1))));
      if (chosen.length) sections.push(h("p", { class: "tl-hint" }, "Cards' dates show only on timelines ordered by date."));
    } else {
      const placed = [
        ...entries.filter((e) => e.start).map((e) => ({ at: position(this.calendar, e.start), row: () => this.entryRow(e) })),
        ...shownDates.map((i) => ({ at: position(this.calendar, i.date), row: () => this.cardDateRow(i) })),
      ];
      // Dates whose era left the calendar can't be placed: they go last, still shown.
      placed.sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity));
      undated = entries.filter((e) => !e.start);
      if (placed.length) sections.push(h("ul", { class: "tl-items" }, placed.map((p) => p.row())));
      if (undated.length) {
        sections.push(h("h3", { class: "tl-group" }, "Undated"), h("ul", { class: "tl-items" }, undated.map((e) => this.entryRow(e))));
      }
    }
    if (!entries.length && !shownDates.length) {
      sections.push(h("p", { class: "tl-empty" }, "No entries yet. Add one, or show cards' dates (Born, Founded…) from the Card dates menu."));
    }
    this.list.replaceChildren(...sections);

    const parts = [plural(entries.length, "entry", "entries")];
    if (shownDates.length) parts.push(plural(shownDates.length, "card date"));
    if (undated.length) parts.push(`${undated.length} undated`);
    this.summary.textContent = parts.join(" · ");

    // Keep keyboard focus on the entry being worked on.
    const target = this.focusAfter || (this.focusEntry && { id: this.focusEntry }) || (hadFocus?.entry && { id: hadFocus.entry, action: hadFocus.action });
    this.focusAfter = null;
    this.focusEntry = null;
    if (target?.id) {
      const row = this.list.querySelector(`.tl-row[data-entry="${CSS.escape(target.id)}"]`);
      (target.action && row?.querySelector(`[data-action="${target.action}"]`) || row?.querySelector(".tl-title"))?.focus();
    }
  }

  focus() {
    if (!this.doc) {
      this.focusWhenReady = true;
      return;
    }
    (this.list.querySelector(".tl-title") || this.addButton).focus();
  }

  destroy() {
    this.alive = false;
    clearTimeout(this.timer);
    const { store } = this.ctx;
    store.removeEventListener("document", this.onDocument);
    store.removeEventListener("card", this.onCards);
    store.removeEventListener("documents", this.onCards);
    store.removeEventListener("world", this.onCards);
    this.root.remove();
  }
}

registerKind("timeline", {
  label: "Timelines",
  singular: "Timeline",
  icon: "timeline",
  mount: (container, id, ctx) => new TimelineView(container, id, ctx),
  create: (ctx) => createDoc(ctx, "timeline", {
    dialogTitle: "New timeline", suggested: `History of ${ctx.store.world?.name || "the world"}`, placeholder: "History of Kalud",
  }),
  menuItems: (id, ctx) => docMenuItems("timeline", id, ctx, {
    noun: "timeline", deleteMessage: "Its entries go with it; the cards they mention stay.",
  }),
  rename: (ctx, id) => renameDoc(ctx, "timeline", id, "timeline"),
  docIcon: () => icon("timeline", "icon small"),
});
