// Timelines: saved documents holding entries (events with world dates, see
// app/timelines.py), plus the World date fields of cards they choose to show.
//
// Two layouts over the same data: the Axis (timeline_axis.js), a horizontal time
// line with era bands, zoom and dragging; and the List, entries in date order (or
// story order for an order-only timeline), which also reads well aloud. Either
// can be narrowed to one card and the cards within 1–2 relation steps of it.
//
// Entries change one at a time through their own endpoints, and each change
// returns the whole timeline, which goes through store.setDocument so other
// panes and windows showing it update too.
//
// A timeline can also show story plans' scenes (`scene_plans`): read-only, in a
// lane of their own on the axis and as rows in the List, each opening its plan
// at the scene. Scenes without a date are listed apart, folded.
//
// Overlays (S5, timeline_overlays.js and overlays.js) follow up to 8 cards:
// their lifespans and ages, where they are, a date cursor with a readout, and
// checks. All are off until chosen in the Overlays menu.
import { api, readsWith } from "../api.js";
import { cardField } from "../cardpicker.js";
import { formatDate, position } from "../calendar.js";
import { TimelineAxis } from "../timeline_axis.js";
import { TimelineOverlays } from "../timeline_overlays.js";
import { worldDateInput } from "../dateinput.js";
import { createDoc, docMenuItems, docUrl, renameDoc } from "../docactions.js";
import { announce, fold, h, icon, iconButton, toneStyle, typeIcon, uid } from "../dom.js";
import { closeMenu, isMenuOpenFor, openMenu } from "../menu.js";
import { registerKind } from "./index.js";

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// "c. 112 FA – 40 SA"
function whenText(calendar, entry) {
  if (!entry.start) return "Undated";
  return entry.end ? `${formatDate(calendar, entry.start)} – ${formatDate(calendar, entry.end)}` : formatDate(calendar, entry.start);
}

// --- the entry dialog ---

// `entry` edits an existing entry; `initial` pre-fills a new one (e.g. a start date).
// `onLostFocus` runs after closing if focus fell to the page: saving redraws the
// timeline under the dialog, so the button that opened it may be gone.
function entryDialog(ctx, { entry = null, initial = null, calendar, lanes, onSave, onDelete, onLostFocus }) {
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
  let placeId = "";
  const place = cardField(ctx, { label: "Place", single: true, placeholder: "optional", onChange: (ids) => { placeId = ids[0] || ""; } });
  const note = h("textarea", { id: `${id}-n`, rows: 3, maxlength: 5000 });

  const fields = {
    title: field("title", h("label", { for: title.id }, "Title ", h("span", { class: "hint-inline" }, "or pick a card")), title),
    card_id: field("card_id", h("label", { for: card.id }, "Card"), card),
    start: field("start", h("span", { class: "tl-label" }, "Start"), start.el),
    end: field("end", h("span", { class: "tl-label" }, "End ", h("span", { class: "hint-inline" }, "for a span")), end.el),
    lane: field("lane", h("label", { for: lane.id }, "Lane"), lane),
    place_id: field("place_id", null, place.el),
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
    h("div", { class: "tl-form-row" }, fields.place_id.el, fields.lane.el),
    fields.note.el,
    h("datalist", { id: `${id}-lanes` }, lanes.map((name) => h("option", { value: name }))),
    formError,
    h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }, extras), cancel, save));
  dialog.append(h("div", { class: "dialog-head" }, h("h2", { id: `${id}-title` }, entry ? "Edit entry" : "New entry"), close), form);

  const preset = entry || initial || {};
  title.value = preset.title || "";
  card.value = preset.card_id || "";
  start.set(preset.start || null);
  end.set(preset.end || null);
  lane.value = preset.lane || "";
  placeId = preset.place_id || "";
  place.set(placeId ? [placeId] : []);
  note.value = preset.note || "";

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
      await onSave({ title: title.value, card_id: card.value, start: start.value(), end: end.value(), lane: lane.value, note: note.value, place_id: placeId });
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
  dialog.addEventListener("close", () => setTimeout(() => {
    dialog.remove();
    if (!document.activeElement || document.activeElement === document.body) onLostFocus?.();
  }, 0));
  document.body.append(dialog);
  dialog.showModal();
  (entry ? title : card.value ? start : title).focus();
}

// A card's small mark: its picture (hero image) in a circle when it has one,
// otherwise its type's icon. Decorative: the text next to it names the card.
function cardMark(doc, type) {
  return doc?.thumb
    ? h("img", { class: "card-mark", src: doc.thumb, alt: "", draggable: "false", loading: "lazy", decoding: "async" })
    : typeIcon(type, "icon small");
}

// --- the popover for an entry started on the line ---

const QUICK_GRACE = 400;  // ms after opening when a click outside doesn't count (the rest of a double-click)
const MAX_MATCHES = 8;

// A small form anchored to a draft dot: title, an optional card (searchable),
// the date, and "More…" for the full dialog. Enter saves; Escape cancels;
// clicking outside saves when there's a title or a card, else discards.
// Returns { el, focus(), cancel() }.
function quickEntry(ctx, { date, calendar, cards, onSave, onMore, onClose, ignoreNextLineClick }) {
  const id = uid("tlq-");
  const opened = Date.now();
  let cardId = "";
  let active = -1;
  let matches = [];
  let busy = false;
  let closed = false;

  const when = formatDate(calendar, date);
  const title = h("input", { type: "text", class: "tl-quick-input", maxlength: 200, autocomplete: "off",
    placeholder: "Title", "aria-label": "Title" });
  const list = h("ul", { class: "tl-quick-list", id: `${id}-list`, role: "listbox", "aria-label": "Cards", hidden: true });
  const card = h("input", { type: "text", class: "tl-quick-input", autocomplete: "off", role: "combobox",
    placeholder: "Link a card (optional)", "aria-label": "Link a card",
    "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": list.id });
  const error = h("p", { class: "tl-quick-error", role: "alert" });
  const more = h("button", { type: "button", class: "link-button" }, "More…");
  const el = h("form", { class: "tl-quick", role: "dialog", "aria-label": `New entry, ${when}` },
    h("p", { class: "tl-quick-date" }, icon("timeline", "icon small"), when),
    title,
    h("div", { class: "tl-quick-card" }, card, list),
    error,
    h("div", { class: "tl-quick-foot" }, h("span", { class: "tl-quick-hint" }, "Enter to save · Esc to cancel"), more));

  const values = () => ({ title: title.value, card_id: cardId, start: date });

  // --- the card search (a combobox: type to narrow, arrows to choose, Enter to pick) ---
  const showList = (open) => {
    list.hidden = !open;
    card.setAttribute("aria-expanded", String(open));
    if (!open) card.removeAttribute("aria-activedescendant");
  };
  const highlight = (index) => {
    active = index;
    [...list.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === index)));
    if (index >= 0) {
      card.setAttribute("aria-activedescendant", list.children[index].id);
      list.children[index].scrollIntoView({ block: "nearest" });
    }
  };
  const pick = (doc) => {
    cardId = doc.id;
    card.value = doc.title;
    showList(false);
    announce(`Linked to ${doc.title}.`);
  };
  const search = () => {
    const needle = fold(card.value.trim());
    cardId = cards.some((d) => d.id === cardId && d.title === card.value) ? cardId : "";
    matches = needle ? cards.filter((d) => fold(d.title).includes(needle)).slice(0, MAX_MATCHES) : [];
    list.replaceChildren(...matches.map((doc, i) => {
      const type = ctx.store.cardType(doc.type);
      const li = h("li", { id: `${id}-o${i}`, role: "option", "aria-selected": "false", style: toneStyle(type) },
        h("span", { class: "tl-quick-icon" }, cardMark(doc, type)), doc.title);
      li.addEventListener("pointerdown", (event) => event.preventDefault());  // keep focus in the box
      li.addEventListener("click", () => pick(doc));
      return li;
    }));
    showList(matches.length > 0);
    highlight(matches.length ? 0 : -1);
  };
  card.addEventListener("input", search);

  // --- finishing ---
  const finish = async ({ save, viaKeyboard }) => {
    if (closed || busy) return;
    const v = values();
    const empty = !v.title.trim() && !v.card_id;
    if (save && empty) {
      if (viaKeyboard) {
        error.textContent = card.value.trim() ? "Pick a card from the list, or type a title." : "Type a title or pick a card.";
        title.focus();
        return;
      }
      save = false;  // clicking away from an empty draft just drops it
    }
    if (!save) {
      close({ viaKeyboard });
      if (viaKeyboard) announce("New entry cancelled.");
      return;
    }
    busy = true;
    error.textContent = "";
    try {
      const savedId = await onSave(v);
      close({ savedId, viaKeyboard });
    } catch (failure) {
      busy = false;
      error.textContent = failure.detail?.errors ? Object.values(failure.detail.errors)[0] : failure.message;
    }
  };
  const close = (result) => {
    closed = true;
    document.removeEventListener("pointerdown", outside, true);
    document.removeEventListener("mousedown", keepFocus, true);
    onClose(result);
  };

  // Clicking anywhere else saves (or drops an empty draft).
  const outside = (event) => {
    if (el.contains(event.target) || Date.now() - opened < QUICK_GRACE) return;
    ignoreNextLineClick();
    finish({ save: true, viaKeyboard: false });
  };
  document.addEventListener("pointerdown", outside, true);
  // The second click of a double-click on the line lands just after opening:
  // it mustn't take focus out of the title box.
  const keepFocus = (event) => {
    if (!el.contains(event.target) && Date.now() - opened < QUICK_GRACE) event.preventDefault();
  };
  document.addEventListener("mousedown", keepFocus, true);

  el.addEventListener("submit", (event) => event.preventDefault());
  el.addEventListener("keydown", (event) => {
    const listOpen = !list.hidden;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      if (listOpen) showList(false);
      else finish({ save: false, viaKeyboard: true });
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (event.target === card && listOpen && active >= 0) pick(matches[active]);
      else if (event.target === more) more.click();
      else finish({ save: true, viaKeyboard: true });
    } else if (event.target === card && listOpen && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      highlight((active + step + matches.length) % matches.length);
    } else if (event.key === "Tab") {
      // Tab stays inside the popover.
      const stops = [title, card, more];
      const at = stops.indexOf(document.activeElement);
      event.preventDefault();
      stops[(at + (event.shiftKey ? -1 : 1) + stops.length) % stops.length].focus();
    }
  });
  more.addEventListener("click", () => {
    const v = values();
    close({ viaKeyboard: false });
    onMore({ title: v.title, card_id: v.card_id, start: v.start });
  });

  return {
    el,
    focus: () => title.focus({ preventScroll: true }),
    cancel: () => finish({ save: false, viaKeyboard: false }),
  };
}

// --- the view ---

const AXIS_SAVE_DELAY = 600;  // ms; panning and zooming save once they settle

export class TimelineView {
  // `embed` (spec 13): { view: { x, y, k } | null, onView(view) }: a timeline shown
  // in a card's block, read-only; where it was left is the block's.
  constructor(container, id, ctx, { embed = null } = {}) {
    this.ctx = ctx;
    this.embed = embed;
    this.api = embed?.signal ? readsWith(embed.signal) : api;  // an embed's reads stop when it's taken down
    this.id = id;
    this.doc = null;
    this.cardDates = { fields: [], items: [] };
    this.relations = null;  // fetched when focusing on a card
    this.alive = true;
    this.pendingAxis = null;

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
    // Story plans whose scenes show here (read-only). Chosen in the Overlays menu.
    this.plans = new Map();  // plan id -> plan document, fetched when chosen
    this.overlays = new TimelineOverlays(this);
    const layoutButton = (layout, label, iconName) => {
      const button = h("button", { type: "button", class: "rel-mode", "aria-pressed": "false", dataset: { layout } },
        icon(iconName, "icon small"), label);
      button.addEventListener("click", () => this.setData({ layout }, `${label} layout.`));
      return button;
    };
    this.layoutButtons = [layoutButton("axis", "Axis", "timeline"), layoutButton("list", "List", "file")];

    // Focus: one card and the cards within N relation steps of it.
    this.focusSelect = h("select", { class: "link-input", "aria-label": "Focus on a card" });
    this.focusSelect.addEventListener("change", () => this.setData({ focus: this.focusSelect.value },
      this.focusSelect.value ? `Focused on ${this.titleOf(this.focusSelect.value)}.` : "Showing everything."));
    this.depthSelect = h("select", { class: "link-input", "aria-label": "Include related cards" },
      h("option", { value: "0" }, "only that card"), h("option", { value: "1" }, "+ 1 step"), h("option", { value: "2" }, "+ 2 steps"));
    this.depthSelect.addEventListener("change", () => this.setData({ focus_depth: Number(this.depthSelect.value) }));

    // Zoom (Axis only).
    const zoomOut = iconButton("minus", "Zoom out", { class: "icon-button" });
    const zoomIn = iconButton("plus", "Zoom in", { class: "icon-button" });
    zoomOut.addEventListener("click", () => this.axis.zoomBy(1 / 1.5));
    zoomIn.addEventListener("click", () => this.axis.zoomBy(1.5));
    this.zoomSelect = h("select", { class: "link-input", "aria-label": "Zoom to" });
    this.zoomSelect.addEventListener("change", () => {
      const choice = this.zoomSelect.value;
      this.zoomSelect.value = "";
      if (choice === "all") this.axis.fit();
      else if (choice === "era") this.axis.zoomEra();
      else if (choice) this.axis.zoomTo(Number(choice));
      if (choice) announce(`Zoomed to ${this.zoomSelect.querySelector(`[value="${choice}"]`)?.textContent || choice}.`);
    });
    this.zoomTools = h("div", { class: "rel-zoom", role: "group", "aria-label": "Zoom" }, zoomOut, this.zoomSelect, zoomIn);

    this.axis = new TimelineAxis({
      onEdit: (entry) => this.edit(entry),
      onOpenCard: (cardId) => this.ctx.open("card", cardId, { beside: true }),
      onOpenScene: (ref, event) => this.openScene(ref, event),
      onCursor: (date) => this.overlays.onCursor(date),
      onFlag: (key) => this.overlays.focusFlag(key),
      onAdd: (start) => this.edit(null, { start }),
      onLineClick: (at) => this.quickAdd(at),
      onMove: (entry, changes) => this.moveEntry(entry, changes),
      onReorder: (entry, index) => this.reorder(entry, index),
      onViewChange: (view) => (embed ? embed.onView({ x: Math.round(view.x * 100) / 100, y: 0, k: view.k }) : this.saveAxis(view)),
      readOnly: Boolean(embed),
    });

    this.summary = h("p", { class: "rel-summary" });
    this.list = h("div", { class: "tl-list" });
    this.message = h("p", { class: "pane-message" }, "Loading…");
    this.root = h("div", { class: `tl-view${embed ? " is-embed" : ""}` },
      h("div", { class: "rel-toolbar" },
        this.addButton,
        h("div", { class: "rel-modes", role: "group", "aria-label": "Layout" }, this.layoutButtons),
        h("div", { class: "rel-modes", role: "group", "aria-label": "Order" }, this.modeButtons),
        this.datesButton,
        this.overlays.button,
        h("span", { class: "tl-focus" }, h("span", { class: "rel-centre-label", "aria-hidden": "true" }, "Focus"), this.focusSelect, this.depthSelect),
        h("span", { class: "rel-spacer" }),
        this.zoomTools),
      this.summary, this.overlays.readout, this.overlays.listRow, this.message, this.axis.root, this.list, this.overlays.checks);
    container.append(this.root);
    // The Overlays button shows only where it fits on the toolbar's rows as they
    // were: it never adds a row, so a timeline's drawing sits where it always
    // did. When it doesn't fit, the pane's ⋯ menu has "Scenes and overlays…".
    this.toolbar = this.root.querySelector(".rel-toolbar");
    this.toolbarWidth = -1;
    this.resizeToolbar = new ResizeObserver(() => {
      if (this.root.clientWidth !== this.toolbarWidth) this.fitToolbar();
    });
    this.resizeToolbar.observe(this.root);

    // Pan and zoom save after a pause, like a card's text; closing the pane or
    // the page sends what's pending.
    const view = this;
    this.flusher = { flush: () => view.flushAxis(), get pending() { return Boolean(view.pendingAxis); } };
    ctx.store.flushers.add(this.flusher);

    this.onDocument = (event) => {
      const changed = event.detail.doc;
      if (changed.kind === "plan" && this.plans.has(changed.id)) {
        this.plans.set(changed.id, changed);  // a scene shown here changed
        this.render();
        return;
      }
      if (event.detail.doc.id !== this.id) return;
      if (this.isOwnAxisEcho(changed, event.detail.origin)) {
        this.doc = changed;  // nothing on screen changes
        this.ownAxisRevision = null;
        return;
      }
      if (this.onlyDismissalsChanged(changed)) {
        // Not a conflict / Restore: the checks panel redraws just the rows that
        // changed, and a dismissed flag's marker is taken off the axis by its key.
        // A restored one needs its place on the axis again: the axis alone redraws.
        // (The panel first: if its new height resizes the axis, the axis then
        // draws once at its new size, not again when told of the resize.)
        const was = new Set(this.doc.data.overlay_dismissed || []);
        const now = new Set(changed.data.overlay_dismissed || []);
        this.doc = changed;
        // The axis keeps the model it was given: give it the one without the
        // dismissed flags, so any later draw (a resize, a pan) leaves them off.
        this.axis.overlays = changed.data.mode === "sequence" ? null : this.overlays.axisModel();
        this.overlays.render(changed.data.layout === "axis" ? "axis" : "list");
        if (changed.data.layout === "axis") {
          if ([...was].some((key) => !now.has(key)) || this.axis.sizeKey() !== this.axis.drawnSize) this.axis.draw();
          else {
            for (const marker of this.axis.root.querySelectorAll(".tla-flag")) {
              if (now.has(marker.dataset.flag)) marker.remove();
            }
          }
        }
        return;
      }
      const before = this.doc?.data;
      this.doc = event.detail.doc;
      if (JSON.stringify(this.doc.data.scene_plans || []) !== JSON.stringify(before?.scene_plans || [])) this.loadPlans();
      if (JSON.stringify(this.doc.data.overlay_cards || []) !== JSON.stringify(before?.overlay_cards || [])) {
        this.overlays.load().then(() => this.alive && this.render());
      }
      if (JSON.stringify(this.doc.data.card_dates) !== JSON.stringify(before?.card_dates)) this.loadCardDates();
      else if (this.doc.data.focus && this.doc.data.focus !== before?.focus) this.loadRelations();
      else this.render();
    };
    // (The store's "documents" news while our own save is applied is only this
    // timeline's summary: there's nothing new about cards to fetch. A change of
    // which cards' dates show is handled in onDocument.)
    this.onCards = () => {
      if (!this.applying) this.scheduleCardDates();
    };
    // A plan shown here was deleted, or its cards changed: fetch the plans again.
    this.onRefreshed = () => this.loadPlans();
    ctx.store.addEventListener("documents-refreshed", this.onRefreshed);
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
      this.doc = await this.api.get(this.url);
      await this.loadPlans({ render: false });
      await this.overlays.load();
      await this.loadCardDates();
      this.message.hidden = true;
      if (this.focusWhenReady) this.focus(this.focusWhenReady === true ? undefined : this.focusWhenReady);
    } catch (error) {
      this.message.textContent = `Couldn't open this timeline. ${error.message}`;
    }
  }

  async loadCardDates() {
    try {
      this.cardDates = await this.api.get(`${this.url}/card-dates`);
    } catch {
      // Cards' dates are extra; the timeline's own entries still show.
    }
    if (this.doc?.data.focus) await this.loadRelations({ render: false });
    if (this.alive) this.render();
  }

  // The relation graph, to know which cards are within reach of the focus card.
  async loadRelations({ render = true } = {}) {
    try {
      this.relations = await this.api.get(`/api/worlds/${encodeURIComponent(this.ctx.store.worldId)}/relations`);
    } catch {
      this.relations = null;
    }
    if (render && this.alive) this.render();
  }

  fitToolbar() {
    if (!this.toolbar) return;
    this.toolbarWidth = this.root.clientWidth;
    const button = this.overlays.button;
    const hadFocus = button === document.activeElement;
    button.hidden = true;
    const rows = this.toolbar.offsetHeight;
    button.hidden = false;
    if (this.toolbar.offsetHeight > rows) {
      button.hidden = true;
      if (hadFocus) this.ctx.pane?.moreButton?.focus?.();
    }
  }

  // The plans this timeline shows scenes from (ids of plans that no longer exist
  // are skipped; the Scenes menu offers to drop them).
  async loadPlans({ render = true } = {}) {
    const wanted = (this.doc?.data.scene_plans || []).filter((id) => this.ctx.store.getDoc("plan", id));
    const plans = new Map();
    await Promise.all(wanted.map(async (id) => {
      try {
        plans.set(id, await this.api.get(`/api/worlds/${encodeURIComponent(this.ctx.store.worldId)}/documents/${encodeURIComponent(id)}`));
      } catch {
        // Gone meanwhile: left out.
      }
    }));
    this.plans = new Map(wanted.filter((id) => plans.has(id)).map((id) => [id, plans.get(id)]));
    if (render && this.alive) this.render();
  }

  // The scenes shown, in the plans' order then telling order: [{plan, scene, number}].
  // With a focus card, only scenes naming a card within reach.
  sceneRefs(reach) {
    const refs = [];
    for (const doc of this.plans.values()) {
      (doc.data.chapters || []).forEach((chapter, c) => (chapter.scenes || []).forEach((scene, s) => {
        const named = [scene.pov, scene.place, ...(scene.cards || [])].filter(Boolean);
        if (reach && !named.some((id) => reach.has(id))) return;
        refs.push({ plan: { id: doc.id, title: this.ctx.store.getDoc("plan", doc.id)?.title || doc.title }, scene, number: `${c + 1}.${s + 1}` });
      }));
    }
    return refs;
  }

  openScene(ref, event) {
    this.ctx.open("plan", ref.plan.id, { beside: !(event?.ctrlKey || event?.metaKey), focus: { scene: ref.scene.id } });
  }

  scenesMenu() {
    const chosen = this.doc?.data.scene_plans || [];
    const plans = [...this.ctx.store.documents.values()].filter((d) => d.kind === "plan").sort((a, b) => a.title.localeCompare(b.title));
    const toggle = (id, label) => ({
      label, checkbox: true, checked: chosen.includes(id), keepOpen: true,
      onSelect: () => this.setData({ scene_plans: chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id] },
        `${chosen.includes(id) ? "Hiding" : "Showing"} scenes from ${label}.`),
    });
    const gone = chosen.filter((id) => !plans.some((d) => d.id === id));
    if (!plans.length && !gone.length) return [{ label: "No story plans yet", disabled: true }];
    return [
      { heading: "Show scenes from" },
      ...plans.map((d) => toggle(d.id, d.title)),
      ...gone.map((id) => toggle(id, "A deleted plan")),
    ];
  }

  scheduleCardDates() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.loadCardDates(), 400);
  }

  titleOf(cardId) {
    return this.ctx.store.getDoc("card", cardId)?.title || "Missing card";
  }

  // Card ids within `depth` relation steps of the focus card (itself included),
  // or null when not focusing.
  focusSet() {
    const { focus, focus_depth: depth } = this.doc.data;
    if (!focus) return null;
    const reach = new Set([focus]);
    let frontier = [focus];
    for (let step = 0; step < depth && frontier.length; step++) {
      const next = [];
      for (const edge of this.relations?.edges || []) {
        for (const [a, b] of [[edge.source, edge.target], [edge.target, edge.source]]) {
          if (frontier.includes(a) && !reach.has(b)) {
            reach.add(b);
            next.push(b);
          }
        }
      }
      frontier = next;
    }
    return reach;
  }

  saveAxis(view) {
    this.pendingAxis = { x: Math.round(view.x * 100) / 100, k: view.k };
    clearTimeout(this.axisTimer);
    this.axisTimer = setTimeout(() => this.flushAxis(), AXIS_SAVE_DELAY);
  }

  async flushAxis() {
    clearTimeout(this.axisTimer);
    if (!this.pendingAxis) return;
    const axis = this.pendingAxis;
    this.pendingAxis = null;
    try {
      const doc = await api.patch(this.url, { data: { axis } });
      // The answer is our own pan or zoom: the axis already shows it, so its echo
      // needn't redraw anything (see isOwnAxisEcho). Only this revision counts.
      this.ownAxisRevision = doc.revision;
      this.apply(doc);
    } catch {
      // Only the zoom is lost; the next pan or zoom tries again.
    }
  }

  // Is this incoming timeline just the echo of our own pan or zoom save? Only
  // when it comes from this view, carries the revision our PATCH produced, and
  // differs from what's on screen in nothing but `axis` (and the revision and
  // save time). Anything else (another window's change, or one that reached the
  // server just before our save and came back in its answer) redraws as usual.
  isOwnAxisEcho(doc, origin) {
    if (origin !== this || !this.doc || doc.revision !== this.ownAxisRevision) return false;
    const bare = (d) => JSON.stringify({ ...d, revision: 0, updated_at: "", data: { ...d.data, axis: null } });
    return bare(doc) === bare(this.doc);
  }

  // Does the incoming timeline differ from what's on screen only in its dismissed
  // checks (and the revision and save time)?
  onlyDismissalsChanged(doc) {
    if (!this.doc) return false;
    const bare = (d) => JSON.stringify({ ...d, revision: 0, updated_at: "", data: { ...d.data, overlay_dismissed: null } });
    return bare(doc) === bare(this.doc);
  }

  async moveEntry(entry, changes) {
    if (this.embed) return null;  // shown in a card's block: looked at, never edited
    try {
      const result = await api.patch(`${this.url}/entries/${encodeURIComponent(entry.id)}`, changes);
      this.apply(result.document);
      const moved = result.document.data.entries.find((e) => e.id === entry.id);
      announce(`${entry.title}: ${whenText(this.calendar, moved)}.`);
    } catch (error) {
      this.ctx.notify(`Couldn't move “${entry.title}”. ${error.message}`);
      this.render();
    }
  }

  async reorder(entry, index) {
    if (this.embed) return null;  // shown in a card's block: looked at, never edited
    try {
      const result = await api.post(`${this.url}/entries/${encodeURIComponent(entry.id)}/move`, { index });
      this.apply(result.document);
      announce(`${entry.title} moved to position ${result.document.data.entries.findIndex((e) => e.id === entry.id) + 1}.`);
    } catch (error) {
      this.ctx.notify(`Couldn't move “${entry.title}”. ${error.message}`);
      this.render();
    }
  }

  // Apply a change the server returns as the whole timeline.
  // Our own save's answer: shown here and sent to the other windows.
  apply(doc) {
    this.applying = true;
    try {
      this.ctx.store.setDocument(doc, this);
    } finally {
      this.applying = false;
    }
  }

  async setData(data, message) {
    if (this.embed) return null;  // shown in a card's block: looked at, never edited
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

  // The one save path for entries: the entry dialog (Add entry, Edit) and the
  // popover on the line both come through here. Returns the entry's id.
  async saveEntry(entry, values) {
    if (this.embed) return null;  // shown in a card's block: looked at, never edited
    const result = entry
      ? await api.patch(`${this.url}/entries/${encodeURIComponent(entry.id)}`, values)
      : await api.post(`${this.url}/entries`, values);
    this.apply(result.document);
    this.focusEntry = result.entry_id;
    this.axis.makeCurrent(result.entry_id);  // the next Tab into the axis lands on it
    announce(entry ? "Entry saved." : "Entry added.");
    return result.entry_id;
  }

  // Clicking the line: a draft dot at that date and a small popover for a title
  // and an optional card. Nothing is saved until Enter (or clicking away with
  // something typed); Escape leaves nothing behind.
  quickAdd(at) {
    if (this.embed) return null;  // shown in a card's block: looked at, never edited
    if (this.quick) return;
    const before = document.activeElement;
    const cards = [...this.ctx.store.documents.values()].filter((d) => d.kind === "card")
      .sort((a, b) => a.title.localeCompare(b.title));
    this.quick = quickEntry(this.ctx, {
      date: at.date,
      calendar: this.calendar,
      cards,
      onSave: (values) => this.saveEntry(null, values),
      onMore: (values) => this.edit(null, values),
      onClose: ({ savedId, viaKeyboard }) => {
        this.quick = null;
        this.axis.hideDraft();
        // Clicking away a little later than the press shouldn't start another entry.
        if (savedId && viaKeyboard) this.focusOn(savedId);
        else if (!savedId && viaKeyboard && before?.isConnected) before.focus({ preventScroll: true });
      },
      // Set for the click that closes the popover only (the press on the axis, if
      // any, is handled during this same event).
      ignoreNextLineClick: () => {
        this.axis.ignoreLineClick = true;
        setTimeout(() => { this.axis.ignoreLineClick = false; }, 0);
      },
    });
    this.axis.showDraft(at, this.quick.el);
    this.axis.placeDraft();  // now that the popover has a size
    this.quick.focus();
  }

  edit(entry, initial = null) {
    if (this.embed) return null;  // shown in a card's block: looked at, never edited
    let saved = entry?.id || null;
    entryDialog(this.ctx, {
      entry,
      initial,
      calendar: this.calendar,
      lanes: this.lanes(),
      onSave: async (values) => {
        saved = await this.saveEntry(entry, values);
      },
      onDelete: entry ? () => this.remove(entry) : null,
      onLostFocus: () => this.focusOn(saved),
    });
  }

  // Focus an entry in whichever layout is showing, or Add entry when it isn't shown.
  focusOn(entryId) {
    if (!this.alive || !this.doc) return;
    if (this.doc.data.layout === "axis") {
      if (!entryId || !this.axis.focusKey(entryId)) this.addButton.focus();
    } else {
      const row = entryId && this.list.querySelector(`.tl-row[data-entry="${CSS.escape(entryId)}"]`);
      (row?.querySelector(".tl-title") || this.addButton).focus();
    }
  }

  async remove(entry) {
    if (this.embed) return null;  // shown in a card's block: looked at, never edited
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
    if (this.embed) return null;  // shown in a card's block: looked at, never edited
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
    const button = h("button", { type: "button", class: "ref", style: toneStyle(type), title: "Open the card", dataset: { card: cardId, opens: "beside" } },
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
        entry.place_id ? h("span", { class: "tl-linked tl-place" }, "· at ", this.cardRef(entry.place_id) || "a deleted card") : null,
        entry.lane ? h("span", { class: "chip tl-lane" }, entry.lane) : null,
        number && entry.start ? h("span", { class: "tl-sub" }, whenText(this.calendar, entry)) : null,
        entry.note ? h("p", { class: "tl-note" }, entry.note) : null),
      h("div", { class: "tl-tools" }, tools));
  }

  // A scene from a story plan: read-only; its number and title open the plan there.
  sceneRow(ref) {
    const { scene } = ref;
    const open = h("button", { type: "button", class: "ref tl-scene", title: "Open the plan at this scene (Ctrl-click to open it here)" },
      icon("plan", "icon small"), `${ref.number} ${scene.title || "Untitled scene"}`);
    open.addEventListener("click", (event) => this.openScene(ref, event));
    return h("li", { class: `tl-row is-scene${scene.end ? " is-span" : ""}` },
      h("span", { class: "tl-when" }, scene.start ? whenText(this.calendar, scene) : "—"),
      h("div", { class: "tl-main" }, open, h("span", { class: "tl-sub" }, `Scene in ${ref.plan.title}`)),
      h("div", { class: "tl-tools" }));
  }

  cardDateRow(item) {
    const doc = this.ctx.store.getDoc("card", item.card_id);
    return h("li", { class: "tl-row is-card-date" },
      h("span", { class: "tl-when" }, formatDate(this.calendar, item.date)),
      h("div", { class: "tl-main" }, this.cardRef(item.card_id) || doc?.title || "", h("span", { class: "tl-sub" }, item.label)),
      h("div", { class: "tl-tools" }));
  }

  renderToolbar() {
    const { mode, layout, focus, focus_depth: depth, card_dates: chosen } = this.doc.data;
    const press = (buttons, key, value) => buttons.forEach((button) => {
      const on = button.dataset[key] === value;
      button.setAttribute("aria-pressed", String(on));
      button.classList.toggle("is-on", on);
    });
    press(this.modeButtons, "mode", mode);
    press(this.layoutButtons, "layout", layout);
    this.datesButton.classList.toggle("has-filter", chosen.length > 0);
    this.datesButton.setAttribute("aria-label", chosen.length ? `Card dates (${chosen.length} shown)` : "Card dates");
    const plansShown = this.doc.data.scene_plans || [];
    const on = plansShown.length > 0 || this.overlays.on;
    this.overlays.button.classList.toggle("has-filter", on);
    this.overlays.button.setAttribute("aria-label", plansShown.length
      ? `Scenes and overlays (scenes from ${plural(plansShown.length, "plan")}${this.overlays.on ? ", overlays on" : ""})`
      : this.overlays.on ? "Scenes and overlays (overlays on)" : "Scenes and overlays");

    const cards = [...this.ctx.store.documents.values()].filter((d) => d.kind === "card").sort((a, b) => a.title.localeCompare(b.title));
    if (document.activeElement !== this.focusSelect) {
      this.focusSelect.replaceChildren(h("option", { value: "" }, "Everything"), ...cards.map((d) => h("option", { value: d.id }, d.title)));
      this.focusSelect.value = cards.some((d) => d.id === focus) ? focus : "";
    }
    this.focusSelect.classList.toggle("has-filter", Boolean(focus));
    this.depthSelect.hidden = !focus;
    this.depthSelect.value = String(depth);

    const months = this.calendar.months?.length;
    const zooms = mode === "sequence"
      ? [["all", "Whole timeline"]]
      : [["all", "Whole timeline"], ["era", "Era"], ["100", "Century"], ["10", "Decade"], ["1", "Year"], ...(months ? [[String(1 / months), "Month"]] : [])];
    this.zoomSelect.replaceChildren(h("option", { value: "" }, "Zoom to…"), ...zooms.map(([v, label]) => h("option", { value: v }, label)));
    this.zoomTools.hidden = layout !== "axis";
  }

  render() {
    if (!this.doc) return;
    this.renderToolbar();
    const { mode, card_dates: chosen, layout } = this.doc.data;
    const reach = this.focusSet();
    const entries = reach ? this.doc.data.entries.filter((e) => reach.has(e.card_id)) : this.doc.data.entries;
    const shownDates = mode === "dated"
      ? this.cardDates.items.filter((i) => chosen.includes(i.field) && this.ctx.store.getDoc("card", i.card_id) && (!reach || reach.has(i.card_id)))
      : [];
    const scenes = mode === "dated" ? this.sceneRefs(reach) : [];

    this.axis.root.hidden = layout !== "axis";
    this.list.hidden = layout === "axis";
    if (layout === "axis") {
      const { store } = this.ctx;
      this.axis.update({
        entries, mode, calendar: this.calendar, view: this.embed ? this.embed.view : this.doc.data.axis, titleOf: (id) => this.titleOf(id),
        cardDates: shownDates, scenes, overlays: this.overlays.axisModel(),
        // A linked card's type icon and colour, for its label pill.
        look: (id) => {
          const doc = store.getDoc("card", id);
          if (!doc) return null;
          const type = store.cardType(doc.type);
          return { icon: () => cardMark(doc, type), tone: toneStyle(type) };
        },
      });
      const cursor = this.overlays.on && mode === "dated" ? this.overlays.cursor() : null;
      this.axis.setCursor(cursor ? position(this.calendar, cursor) : null, cursor ? formatDate(this.calendar, cursor) : "");
      this.renderSummary(entries, shownDates, reach, scenes);
      this.overlays.render("axis");
      this.fitToolbar();
      return;
    }
    this.renderList(entries, shownDates, reach, scenes);
    this.overlays.render("list");
    this.fitToolbar();
  }

  renderSummary(entries, shownDates, reach, scenes = []) {
    const parts = [plural(entries.length, "entry", "entries")];
    if (shownDates.length) parts.push(plural(shownDates.length, "card date"));
    if (scenes.length) {
      const undatedScenes = scenes.filter((r) => !r.scene.start || position(this.calendar, r.scene.start) == null).length;
      parts.push(`${plural(scenes.length, "scene")} from ${plural(this.plans.size, "plan")}${undatedScenes ? ` (${undatedScenes} undated)` : ""}`);
    }
    const undated = entries.filter((e) => !e.start).length;
    if (undated && this.doc.data.mode === "dated") parts.push(`${undated} undated`);
    if (reach) {
      const { focus, focus_depth: depth } = this.doc.data;
      const hidden = this.doc.data.entries.length - entries.length;
      parts.unshift(`Focused on ${this.titleOf(focus)}${depth ? ` and cards within ${plural(depth, "step")}` : ""}`);
      if (hidden) parts.push(`${hidden} other${hidden === 1 ? "" : "s"} hidden`);
    }
    this.summary.textContent = parts.join(" · ");
  }

  renderList(entries, shownDates, reach, scenes = []) {
    const { mode, card_dates: chosen } = this.doc.data;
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
      if (this.doc.data.scene_plans?.length) sections.push(h("p", { class: "tl-hint" }, "Scenes show only on timelines ordered by date."));
    } else {
      const placed = [
        ...entries.filter((e) => e.start).map((e) => ({ at: position(this.calendar, e.start), row: () => this.entryRow(e) })),
        ...shownDates.map((i) => ({ at: position(this.calendar, i.date), row: () => this.cardDateRow(i) })),
        ...scenes.filter((r) => r.scene.start && position(this.calendar, r.scene.start) != null)
          .map((r) => ({ at: position(this.calendar, r.scene.start), row: () => this.sceneRow(r) })),
      ];
      // Dates whose era left the calendar can't be placed: they go last, still shown.
      placed.sort((a, b) => (a.at ?? Infinity) - (b.at ?? Infinity));
      undated = entries.filter((e) => !e.start);
      if (placed.length) sections.push(h("ul", { class: "tl-items" }, placed.map((p) => p.row())));
      if (undated.length) {
        sections.push(h("h3", { class: "tl-group" }, "Undated"), h("ul", { class: "tl-items" }, undated.map((e) => this.entryRow(e))));
      }
      const undatedScenes = scenes.filter((r) => !r.scene.start || position(this.calendar, r.scene.start) == null);
      if (undatedScenes.length) {
        const open = this.list.querySelector("details.tl-undated-scenes")?.open || false;
        const details = h("details", { class: "tl-undated-scenes" }, h("summary", { class: "tl-group" }, `Undated scenes (${undatedScenes.length})`),
          h("ul", { class: "tl-items" }, undatedScenes.map((r) => this.sceneRow(r))));
        details.open = open;
        sections.push(details);
      }
    }
    if (!entries.length && !shownDates.length) {
      sections.push(h("p", { class: "tl-empty" }, "No entries yet. Add one, or show cards' dates (Born, Founded…) from the Card dates menu."));
    }
    this.list.replaceChildren(...sections);

    this.renderSummary(entries, shownDates, reach);

    // Keep keyboard focus on the entry being worked on.
    const target = this.focusAfter || (this.focusEntry && { id: this.focusEntry }) || (hadFocus?.entry && { id: hadFocus.entry, action: hadFocus.action });
    this.focusAfter = null;
    this.focusEntry = null;
    if (target?.id) {
      const row = this.list.querySelector(`.tl-row[data-entry="${CSS.escape(target.id)}"]`);
      (target.action && row?.querySelector(`[data-action="${target.action}"]`) || row?.querySelector(".tl-title"))?.focus();
    }
  }

  // `target.entry` (from search) focuses that entry; otherwise the first one.
  focus(target) {
    if (!this.doc) {
      this.focusWhenReady = target || true;
      return;
    }
    if (target?.entry) {
      // Drawn after the data arrives; wait a frame so the axis has its items.
      requestAnimationFrame(() => this.focusOn(target.entry));
      return;
    }
    if (this.doc.data.layout === "axis" && this.axis.items.length) this.axis.focus();
    else (this.list.querySelector(".tl-title") || this.addButton).focus();
  }

  destroy() {
    this.alive = false;
    this.quick?.cancel();
    clearTimeout(this.timer);
    this.flushAxis().finally(() => this.ctx.store.flushers.delete(this.flusher));
    this.axis.destroy();
    const { store } = this.ctx;
    store.removeEventListener("document", this.onDocument);
    store.removeEventListener("card", this.onCards);
    store.removeEventListener("documents", this.onCards);
    store.removeEventListener("world", this.onCards);
    store.removeEventListener("documents-refreshed", this.onRefreshed);
    this.resizeToolbar.disconnect();
    this.overlays.destroy();
    this.root.remove();
  }
}

registerKind("timeline", {
  label: "Timelines",
  singular: "Timeline",
  icon: "timeline",
  fullBleed: true,
  mount: (container, id, ctx) => new TimelineView(container, id, ctx),
  create: (ctx) => createDoc(ctx, "timeline", {
    dialogTitle: "New timeline", suggested: `History of ${ctx.store.world?.name || "the world"}`, placeholder: "History of Kalud",
  }),
  menuItems: (id, ctx) => {
    // Scenes and overlays are also here, for when the toolbar has no room for them.
    const view = ctx.pane?.view;
    const extra = view?.overlays ? [{
      label: "Scenes and overlays…", icon: "user",
      onSelect: () => view.overlays.openMenu(ctx.pane.moreButton),
    }, { separator: true }] : [];
    return [...extra, ...docMenuItems("timeline", id, ctx, {
      noun: "timeline", deleteMessage: "Its entries go with it; the cards they mention stay.",
    })];
  },
  rename: (ctx, id) => renameDoc(ctx, "timeline", id, "timeline"),
  docIcon: () => icon("timeline", "icon small"),
});
