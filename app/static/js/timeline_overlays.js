// A timeline's overlays (S5), on the view's side: the Overlays menu, choosing the
// cards followed (at most 8) with their Birth and Death fields, the date cursor's
// readout, and the checks panel with its dismissals. The working-out is in
// overlays.js; the drawing on the axis is in timeline_axis.js. Everything here
// is read-only: it shows what the user entered and never changes it, except the
// timeline's own overlay settings.
import { cardField, cardMark } from "./cardpicker.js";
import { formatDate, position, positionToDate, unitEnd } from "./calendar.js";
import { worldDateInput } from "./dateinput.js";
import { dialogShell } from "./dialogs.js";
import { announce, h, icon, toneStyle, typeIcon } from "./dom.js";
import { closeMenu, isMenuOpenFor, openMenu } from "./menu.js";

// Put `children` into `parent` in this order, moving only what's out of place
// (focus and scroll survive), and drop anything else.
function reorder(parent, children) {
  let node = parent.firstChild;
  for (const child of children) {
    if (child !== node) parent.insertBefore(child, node);
    else node = node.nextSibling;
  }
  while (node) {
    const next = node.nextSibling;
    node.remove();
    node = next;
  }
}
import { FLAG_LABELS, bands, flagText, flagsFor, itemsFor, readAt, readoutText, staleDismissals } from "./overlays.js";

export const MAX_CARDS = 8;
const CURSOR_SAVE = 600;       // ms: the cursor's date saves after it settles
const READOUT_SPEAK = 450;     // ms: the readout is announced once the cursor stops

export class TimelineOverlays {
  constructor(view) {
    this.view = view;
    this.cards = new Map();    // card id -> the card (its fields hold the dates)
    this.cache = null;
    this.button = h("button", { type: "button", class: "button ghost small", "aria-haspopup": "menu", "aria-expanded": "false" },
      icon("user", "icon small"), "Overlays");
    this.button.addEventListener("click", () => this.openMenu(this.button));
    this.readout = h("p", { class: "tl-readout", hidden: true });
    this.listDate = null;      // the List layout's date input, built when needed
    this.listRow = h("div", { class: "tl-readout-row", hidden: true });
    this.checks = h("section", { class: "tl-checks", hidden: true, "aria-label": "Checks" });
    this.onCard = (event) => {
      if (!this.followed().some((o) => o.card_id === event.detail.id)) return;
      this.cards.set(event.detail.id, event.detail.card);
      this.cache = null;
      this.view.render();
    };
    view.ctx.store.addEventListener("card", this.onCard);
  }

  get data() {
    return this.view.doc?.data || {};
  }

  get calendar() {
    return this.view.calendar;
  }

  followed() {
    return this.data.overlay_cards || [];
  }

  get on() {
    const d = this.data;
    return this.followed().length > 0 && (d.overlay_ages || d.overlay_locations || d.overlay_checks || d.overlay_cursor);
  }

  // Fetch the followed cards (their World date values) that aren't here yet.
  async load() {
    const missing = this.followed().map((o) => o.card_id).filter((id) => !this.cards.has(id) && this.view.ctx.store.getDoc("card", id));
    if (!missing.length) return;
    await Promise.all(missing.map(async (id) => {
      try {
        this.cards.set(id, (await this.view.ctx.store.loadCard(id)).card);
      } catch {
        // Gone meanwhile: left out.
      }
    }));
    this.cache = null;
  }

  // --- the working-out, kept until something it reads changes ---

  model() {
    const d = this.data;
    const plans = [...this.view.plans.values()].map((doc) => ({ id: doc.id, title: this.view.ctx.store.getDoc("plan", doc.id)?.title || doc.title, data: doc.data }));
    const key = JSON.stringify([d.entries?.length, this.view.doc?.revision, plans.map((p) => [p.id, p.title]), [...this.view.plans.values()].map((p) => p.revision),
      this.followed(), d.overlay_assume, d.overlay_checks, [...this.cards.values()].map((c) => [c.id, c.revision, c.title]), this.calendar,
      this.view.ctx.store.docStamp]);
    if (this.cache?.key === key) return this.cache.value;
    const store = this.view.ctx.store;
    const cards = [];
    for (const follow of this.followed()) {
      const card = this.cards.get(follow.card_id);
      const summary = store.getDoc("card", follow.card_id);
      if (!card || !summary) continue;
      const birth = follow.birth ? card.fields?.[follow.birth] || null : null;
      const death = follow.death ? card.fields?.[follow.death] || null : null;
      const items = itemsFor(this.calendar, card.id, { entries: d.entries || [], plans });
      const deathEnd = death ? unitEnd(this.calendar, death) : null;
      const cardBands = bands(items, { assume: d.overlay_assume, limit: deathEnd ?? Infinity });
      const flags = flagsFor(this.calendar, card.id, items, { birth, death });
      const birthPos = birth ? position(this.calendar, birth) : null;
      cards.push({
        id: card.id, title: summary.title, type: summary.type, birth, death, items, bands: cardBands, flags,
        life: { from: birthPos, to: birthPos == null ? null : deathEnd ?? Infinity, approx: Boolean(birth?.approx || death?.approx) },
      });
    }
    const dismissed = new Set(d.overlay_dismissed || []);
    const flags = cards.flatMap((card) => card.flags.map((flag) => ({ ...flag, text: flagText(this.calendar, flag, {
      titleOf: (id) => this.view.titleOf(id), cardTitle: card.title }) })));
    const value = { cards, flags: flags.filter((f) => !dismissed.has(f.key)), dismissedFlags: flags.filter((f) => dismissed.has(f.key)) };
    this.cache = { key, value };
    return value;
  }

  // What the axis draws (null when nothing is on).
  axisModel() {
    const d = this.data;
    if (!this.on || d.mode === "sequence") return null;
    const store = this.view.ctx.store;
    const look = (id) => {
      const doc = store.getDoc("card", id);
      const type = store.cardType(doc?.type);
      return { title: doc?.title || "a deleted card", tone: toneStyle(type), icon: () => (doc ? cardMark(store, doc) : typeIcon(null, "icon small")) };
    };
    const model = this.model();
    const shown = new Set(model.flags.map((f) => f.key));
    return {
      ages: d.overlay_ages, locations: d.overlay_locations, checks: d.overlay_checks,
      cards: model.cards.map((card) => ({
        ...card, ...look(card.id),
        bands: card.bands.map((band) => ({ ...band, place: look(band.placeId) })),
        flags: model.flags.filter((f) => f.cardId === card.id && shown.has(f.key)),
      })),
    };
  }

  // --- the readout ---

  readoutFor(date) {
    const d = this.data;
    const model = this.model();
    const rows = readAt(this.calendar, model.cards, date, { ages: d.overlay_ages || !d.overlay_locations, locations: d.overlay_locations });
    return readoutText(this.calendar, date, rows, (id) => this.view.titleOf(id));
  }

  // Where the cursor is: the date it was just moved to (while that saves), else
  // the timeline's saved one; null when there's no cursor.
  cursor() {
    if (this.saving && this.cursorDate) return this.cursorDate;
    this.cursorDate = null;
    return this.data.overlay_cursor || null;
  }

  // The cursor moved (axis or List): show the readout, say it once it settles, save.
  onCursor(date) {
    this.cursorDate = date;
    this.saving = true;
    const text = this.readoutFor(date);
    this.readout.textContent = text;
    this.view.axis.setCursor(position(this.calendar, date), formatDate(this.calendar, date));
    clearTimeout(this.speakTimer);
    this.speakTimer = setTimeout(() => announce(text), READOUT_SPEAK);
    clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(async () => {
      await this.view.setData({ overlay_cursor: this.cursorDate });
      this.saving = false;
    }, CURSOR_SAVE);
  }

  // --- the menu and the cards dialog ---

  // The menu: the plans whose scenes show (S4), then the overlays. From the
  // toolbar's button, or from the pane's ⋯ menu when the button has no room.
  openMenu(anchor) {
    if (isMenuOpenFor(anchor)) closeMenu();
    else openMenu(anchor, this.menuItems(), { label: "Scenes and overlays", rebuild: () => this.menuItems() });
  }

  menuItems() {
    return [...this.view.scenesMenu(), { separator: true }, { heading: "Overlays" }, ...this.overlayItems()];
  }

  overlayItems() {
    const d = this.data;
    const none = !this.followed().length;
    const toggle = (key, label, { disabled = false, said } = {}) => ({
      label, checkbox: true, checked: Boolean(d[key]), disabled, keepOpen: true,
      onSelect: () => this.view.setData({ [key]: !d[key] }, `${said || label} ${d[key] ? "off" : "on"}.`),
    });
    return [
      { label: none ? "Choose cards to follow…" : `Cards followed (${this.followed().length})…`, icon: "user", onSelect: () => this.chooseCards() },
      { separator: true },
      toggle("overlay_ages", "Ages", { disabled: none, said: "Lifespans and ages" }),
      toggle("overlay_locations", "Locations", { disabled: none, said: "Where each card is" }),
      toggle("overlay_assume", "Assume a card stays where it was last known", { disabled: none || !d.overlay_locations, said: "Assumed places" }),
      {
        label: "Date cursor", checkbox: true, checked: Boolean(d.overlay_cursor), disabled: none, keepOpen: true,
        onSelect: () => {
          const at = d.overlay_cursor ? null : this.middleDate();
          this.view.setData({ overlay_cursor: at }, at ? `Date cursor at ${formatDate(this.calendar, at)}. Arrow keys move it.` : "Date cursor off.");
        },
      },
      toggle("overlay_checks", "Checks", { disabled: none }),
    ];
  }

  // A date to start the cursor at: the middle of what's on screen.
  middleDate() {
    const axis = this.view.axis;
    if (axis.view && axis.width) {
      const date = positionToDate(this.calendar, axis.posAt(axis.width / 2), axis.resolution());
      if (date) return date;
    }
    const dated = (this.data.entries || []).find((e) => e.start);
    return dated ? { ...dated.start, approx: undefined } : { era: this.calendar.eras[0]?.id, year: 1 };
  }

  chooseCards() {
    const store = this.view.ctx.store;
    const types = store.world?.card_types || [];
    let rows = this.followed().map((o) => ({ ...o }));
    const dialog = dialogShell("Cards followed");
    const list = h("ul", { class: "tl-ov-rows" });
    const note = h("p", { class: "hint" }, `Up to ${MAX_CARDS} cards. For each, choose which of its World date properties is its birth and, if any, its death.`);
    const error = h("p", { class: "form-error", role: "alert" });
    const dateFields = (cardId) => {
      const type = types.find((t) => t.id === store.getDoc("card", cardId)?.type);
      return (type?.fields || []).filter((f) => f.kind === "world_date");
    };
    // A sensible first choice: a field named like a birth (or a death), else the first date.
    const guess = (fields, pattern) => fields.find((f) => pattern.test(f.label))?.key || "";
    const picker = cardField(this.view.ctx, {
      label: "Cards followed", placeholder: "Add a card",
      onChange: (ids) => {
        if (ids.length > MAX_CARDS) {
          error.textContent = `At most ${MAX_CARDS} cards.`;
          picker.set(rows.map((r) => r.card_id));
          return;
        }
        error.textContent = "";
        rows = ids.map((id) => rows.find((r) => r.card_id === id) || (() => {
          const fields = dateFields(id);
          return { card_id: id, birth: guess(fields, /birth|born/i) || fields[0]?.key || "", death: guess(fields, /death|died/i) };
        })());
        render();
      },
    });
    picker.set(rows.map((r) => r.card_id));
    const render = () => {
      list.replaceChildren(...rows.map((row) => {
        const fields = dateFields(row.card_id);
        const title = store.getDoc("card", row.card_id)?.title || "a deleted card";
        const select = (key, label, optional) => {
          const el = h("select", { class: "link-input", "aria-label": `${title}: ${label}` },
            optional ? h("option", { value: "" }, "none") : h("option", { value: "" }, "— choose —"),
            fields.map((f) => h("option", { value: f.key }, f.label)));
          el.value = row[key];
          el.addEventListener("change", () => { row[key] = el.value; });
          return h("label", { class: "tl-ov-field" }, h("span", {}, label), el);
        };
        return h("li", { class: "tl-ov-card" }, h("strong", {}, title),
          fields.length ? [select("birth", "Birth", false), select("death", "Death", true)]
            : h("span", { class: "hint" }, "Its card type has no World date property: ages can't be worked out, places still can."));
      }));
    };
    render();
    const save = h("button", { type: "submit", class: "button primary" }, "Save");
    const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
    cancel.addEventListener("click", () => dialog.close(""));
    const form = h("form", { class: "dialog-body tl-ov-form" }, note, picker.el, list, error,
      h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, save));
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      await this.view.setData({ overlay_cards: rows.map((r) => ({ card_id: r.card_id, birth: r.birth, death: r.death })) },
        rows.length ? `Following ${rows.length} card${rows.length === 1 ? "" : "s"}.` : "Following no cards.");
      dialog.close("ok");
    });
    dialog.append(form);
    document.body.append(dialog);
    dialog.showModal();
    picker.focus();
  }

  // --- the panels: the readout, the List's date, and the checks ---

  render(layout) {
    const d = this.data;
    const on = this.on && d.mode !== "sequence";
    const cursor = on ? this.cursor() : null;
    // Axis: the cursor's readout. List: a date to read at.
    this.readout.hidden = !on || (layout === "axis" ? !cursor : false);
    this.listRow.hidden = !on || layout === "axis";
    if (on && layout !== "axis") this.renderListDate();
    const at = layout === "axis" ? cursor : this.listDate?.value() || cursor;
    this.readout.textContent = on && at ? this.readoutFor(at) : on ? "Choose a date to read the cards at." : "";
    this.renderChecks(on && d.overlay_checks);
    this.prune();
  }

  renderListDate() {
    if (!this.listDate) {
      this.listDate = worldDateInput(this.calendar, "Read the cards at", {
        inputClass: "tl-input",
        onInput: () => this.listChanged(), onChange: () => this.listChanged(),
      });
      this.listRow.replaceChildren(h("span", { class: "tl-label" }, "Read the cards at"), this.listDate.el);
      this.listDate.set(this.data.overlay_cursor || null);
    }
  }

  listChanged() {
    const date = this.listDate.value();
    if (!date || this.listDate.badInput()) return;
    this.onCursor(date);
  }

  // The checks panel is redrawn only when its flags or dismissals change (a cheap
  // signature of them), and then row by row, by flag key: a redraw of the
  // timeline (a pan's save, say) leaves it alone.
  renderChecks(on) {
    this.checks.hidden = !on;
    if (!on) return;
    const model = this.model();
    const rowKey = (flag, dismissed) => JSON.stringify([flag.certainty, flag.text, dismissed, flag.items.map((i) => [i.key, i.label])]);
    const signature = JSON.stringify([model.cards.length, model.flags.map((f) => rowKey(f, false)), model.dismissedFlags.map((f) => rowKey(f, true))]);
    if (signature === this.checksSignature) return;
    this.checksSignature = signature;
    if (!this.checkParts) {
      const heading = h("h3", { class: "tl-group" });
      const list = h("ul", { class: "tl-flags" });
      const hint = h("p", { class: "tl-hint" });
      const dismissedList = h("ul", { class: "tl-flags" });
      const summary = h("summary", {});
      const dismissed = h("details", { class: "tl-dismissed" }, summary, dismissedList);
      this.checks.replaceChildren(heading, list, hint, dismissed);
      this.checkParts = { heading, list, hint, dismissedList, summary, dismissed, rows: new Map() };
    }
    const parts = this.checkParts;
    const hadFocus = this.checks.contains(document.activeElement) ? document.activeElement.dataset.fk : null;
    const itemButton = (item) => {
      const button = h("button", { type: "button", class: "ref", dataset: { fk: `item:${item.key}` } },
        icon(item.source.kind === "scene" ? "plan" : "timeline", "icon small"), item.label);
      button.addEventListener("click", (event) => this.open(item, event));
      return button;
    };
    const flagRow = (flag, dismissed) => {
      const id = `${dismissed ? "d" : "f"}:${flag.key}`;
      const sig = rowKey(flag, dismissed);
      const kept = parts.rows.get(id);
      if (kept?.sig === sig) return kept.row;
      const action = h("button", { type: "button", class: "button ghost small", dataset: { fk: `${dismissed ? "restore" : "dismiss"}:${flag.key}` } },
        dismissed ? "Restore" : "Not a conflict");
      action.addEventListener("click", () => this.dismiss(flag, !dismissed));
      const row = h("li", { class: `tl-flag-row is-${flag.certainty}`, dataset: { flag: flag.key } },
        h("span", { class: `tl-flag-mark is-${flag.certainty}`, "aria-hidden": "true" }),
        h("div", { class: "tl-flag-main" },
          h("span", { class: "tl-flag-kind" }, `${FLAG_LABELS[flag.kind]} · ${flag.certainty}`),
          h("p", { class: "tl-flag-text" }, flag.text),
          h("span", { class: "tl-flag-items" }, "Open: ", flag.items.map(itemButton))),
        action);
      parts.rows.set(id, { row, sig });
      return row;
    };
    const shown = model.flags.map((f) => flagRow(f, false));
    const gone = model.dismissedFlags.map((f) => flagRow(f, true));
    const live = new Set([...model.flags.map((f) => `f:${f.key}`), ...model.dismissedFlags.map((f) => `d:${f.key}`)]);
    for (const id of [...parts.rows.keys()]) if (!live.has(id)) parts.rows.delete(id);
    reorder(parts.list, shown);
    reorder(parts.dismissedList, gone);
    parts.heading.textContent = `Checks (${model.flags.length})`;
    parts.list.hidden = !shown.length;
    parts.hint.hidden = shown.length > 0;
    parts.hint.textContent = model.cards.length ? "Nothing to point out for the cards followed." : "Follow some cards to see checks.";
    parts.dismissed.hidden = !gone.length;
    parts.summary.textContent = `Dismissed (${gone.length})`;
    if (hadFocus && !this.checks.contains(document.activeElement)) this.checks.querySelector(`[data-fk="${CSS.escape(hadFocus)}"]`)?.focus();
  }

  // From a marker on the axis: bring its flag into view in the panel.
  focusFlag(key) {
    const row = this.checks.querySelector(`[data-flag="${CSS.escape(key)}"]`);
    row?.scrollIntoView({ block: "nearest" });
    row?.querySelector("button.ref")?.focus();
  }

  open(item, event) {
    if (item.source.kind === "scene") this.view.openScene(item.source, event);
    else this.view.edit(this.data.entries.find((e) => e.id === item.source.entry.id) || item.source.entry);
  }

  async dismiss(flag, dismissing) {
    const list = this.data.overlay_dismissed || [];
    const next = dismissing ? [...new Set([...list, flag.key])] : list.filter((k) => k !== flag.key);
    await this.view.setData({ overlay_dismissed: next }, dismissing ? "Marked as not a conflict." : "Restored to the checks.");
  }

  // Dismissals whose card or item is gone are dropped, once everything they
  // could name has been looked at.
  prune() {
    const list = this.data.overlay_dismissed || [];
    if (!list.length || this.pruning) return;
    const store = this.view.ctx.store;
    const loadedPlans = new Map([...this.view.plans.values()].map((p) => [p.id, new Set((p.data.chapters || []).flatMap((c) => (c.scenes || []).map((s) => s.id)))]));
    for (const id of this.data.scene_plans || []) if (!store.getDoc("plan", id)) loadedPlans.set(id, new Set());
    const stale = staleDismissals(list, {
      cardExists: (id) => Boolean(store.getDoc("card", id)), entryIds: new Set((this.data.entries || []).map((e) => e.id)), loadedPlans,
    });
    if (!stale.length) return;
    this.pruning = true;
    this.view.setData({ overlay_dismissed: list.filter((k) => !stale.includes(k)) }).finally(() => { this.pruning = false; });
  }

  destroy() {
    clearTimeout(this.saveTimer);
    clearTimeout(this.speakTimer);
    this.view.ctx.store.removeEventListener("card", this.onCard);
  }
}
