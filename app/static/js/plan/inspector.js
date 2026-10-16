// The planner's details panel: the selected scene or chapter, edited in place
// beside the board or outline (not in a dialog, so card names in its notes can
// be marked, previewed and opened as in a card's text).
//
// Edits save like a card's: text after a pause (600 ms), choices at once, each
// as a PATCH of the keys that changed (app/routes/plans.py). Changes from
// elsewhere update the panel, except a field being edited here. A refused value
// stays on screen with the reason under it, and is sent again after the next edit.
import { cardField } from "../cardpicker.js";
import { worldDateInput } from "../dateinput.js";
import { watch } from "../detect.js";
import { h, icon, uid } from "../dom.js";
import { makeEditable, setText } from "../editable.js";
import { offerLinkUpdate } from "../manuscript/relink.js";
import { chapterLabel, isKnownStatus, sceneNumber } from "./model.js";

const SAVE_DELAY = 600;
const RENAME_SETTLE = 1200;  // ms after a saved chapter title before offering to update links

export class Inspector {
  constructor(view) {
    this.view = view;
    this.target = null;  // {kind, id}
    this.fields = null;
    this.pending = {};
    this.unwatch = [];
    this.root = h("aside", { class: "pl-inspector", hidden: true });
    this.root.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !event.defaultPrevented) {
        event.preventDefault();
        this.view.focusSelected();
      }
    });
  }

  get store() {
    return this.view.ctx.store;
  }

  // Show `target` (or nothing). Rebuilds only when the target changes.
  show(target) {
    const same = target && this.target && target.kind === this.target.kind && target.id === this.target.id;
    if (!same) {
      this.flush();
      this.clear();
      this.target = target;
      if (target) this.build();
    }
    this.root.hidden = !this.target;
    if (this.target) this.update();
  }

  clear() {
    for (const stop of this.unwatch) stop();
    this.unwatch = [];
    this.fields = null;
    this.root.replaceChildren();
  }

  entry() {
    const { kind, id } = this.target;
    const index = this.view.index;
    return kind === "scene" ? index.scenes.get(id) : index.chapters.get(id);
  }

  // --- building ---

  build() {
    const id = uid("pi-");
    const heading = h("h2", { class: "pl-inspector-title", id: `${id}-h` });
    const close = h("button", { type: "button", class: "icon-button", "aria-label": "Close details" }, icon("x", "icon small"));
    close.addEventListener("click", () => this.view.select(null, { focusBack: true }));
    this.root.setAttribute("aria-labelledby", heading.id);
    const errors = {};
    const error = (key) => (errors[key] = h("p", { class: "form-error pl-field-error", id: `${id}-${key}-e` }));
    const title = makeEditable(h("div", { class: "pl-field-title" }), {
      label: this.target.kind === "scene" ? "Scene title" : "Chapter title",
      placeholder: this.target.kind === "scene" ? "Untitled scene" : "Untitled chapter",
      onChange: (text) => this.edit("title", text),
    });
    title.setAttribute("aria-describedby", `${id}-title-e`);
    const note = makeEditable(h("div", { class: "pl-field-note" }), {
      multiline: true, label: "Note", placeholder: "Notes", onChange: (text) => this.edit("note", text),
    });
    note.setAttribute("aria-describedby", `${id}-note-e`);
    this.unwatch.push(watch(note, {}));
    this.fields = { heading, title, note, errors };

    const actions = h("div", { class: "pl-inspector-actions" });
    const body = [h("div", { class: "pl-inspector-head" }, heading, close),
      h("div", { class: "pl-field" }, title, error("title"))];

    if (this.target.kind === "scene") {
      const status = h("select", { class: "link-input", id: `${id}-st`, "aria-describedby": `${id}-status-e` });
      status.addEventListener("change", () => this.edit("status", status.value, { now: true }));
      const pov = cardField(this.view.ctx, { label: "Point of view", single: true, onChange: (ids) => this.edit("pov", ids[0] || "", { now: true }) });
      const place = cardField(this.view.ctx, { label: "Place", single: true, onChange: (ids) => this.edit("place", ids[0] || "", { now: true }) });
      const cards = cardField(this.view.ctx, { label: "Cards present", onChange: (ids) => this.edit("cards", ids, { now: true }) });
      const calendar = this.view.calendar;
      const dates = () => ({ start: start.value(), end: end.value() });
      const start = worldDateInput(calendar, "Start", {
        inputClass: "link-input", onInput: () => this.editDates(dates, start, end), onChange: () => this.editDates(dates, start, end, true) });
      const end = worldDateInput(calendar, "End", {
        inputClass: "link-input", onInput: () => this.editDates(dates, start, end), onChange: () => this.editDates(dates, start, end, true) });
      Object.assign(this.fields, { status, pov, place, cards, start, end });
      body.push(
        h("div", { class: "pl-field" }, h("label", { class: "cf-label", for: status.id }, "Status"), status, error("status")),
        h("div", { class: "pl-field" }, pov.el, error("pov")),
        h("div", { class: "pl-field" }, place.el, error("place")),
        h("div", { class: "pl-field" }, cards.el, error("cards")),
        h("div", { class: "pl-field" }, h("span", { class: "cf-label" }, "Start"), start.el, error("start")),
        h("div", { class: "pl-field" }, h("span", { class: "cf-label" }, "End ", h("span", { class: "hint-inline" }, "for a span")), end.el, error("end")),
      );
      actions.append(
        this.action("copy", "Duplicate", () => this.view.duplicateScene(this.target.id)),
        this.action("chevron-right", "Move to…", (button) => this.view.moveMenu(button, this.target.id)),
        this.action("trash", "Delete scene…", () => this.view.deleteScene(this.target.id), true));
    } else {
      actions.append(
        this.action("pen", "Write", () => this.view.write(this.target.id)),
        this.action("plus", "Add scene", () => this.view.addScene(this.target.id)),
        this.action("trash", "Delete chapter…", () => this.view.deleteChapter(this.target.id), true));
    }
    body.push(h("div", { class: "pl-field" }, h("span", { class: "cf-label", "aria-hidden": "true" }, "Note"), note, error("note")), actions);
    this.root.replaceChildren(...body);
  }

  action(iconName, label, run, danger = false) {
    const button = h("button", { type: "button", class: `button ghost small${danger ? " danger" : ""}` }, icon(iconName, "icon small"), label);
    button.addEventListener("click", () => run(button));
    return button;
  }

  // --- showing the current values ---

  update() {
    const entry = this.entry();
    if (!entry) {
      this.view.select(null);
      return;
    }
    const f = this.fields;
    const keep = (key, el) => key in this.pending || (el && el.contains(document.activeElement));
    if (this.target.kind === "scene") {
      const { scene, c, s } = entry;
      f.heading.textContent = `Scene ${sceneNumber(c, s)}`;
      this.root.setAttribute("aria-label", `Scene ${sceneNumber(c, s)} details`);
      if (!keep("title", f.title)) setText(f.title, scene.title);
      if (!keep("note", f.note)) setText(f.note, scene.note);
      if (!keep("status", f.status)) {
        const { data } = this.view.doc;
        const options = data.statuses.map((label) => h("option", { value: label }, label));
        if (scene.status && !isKnownStatus(data, scene.status)) options.push(h("option", { value: scene.status }, `${scene.status} (other)`));
        if (!scene.status) options.unshift(h("option", { value: "" }, "—"));
        f.status.replaceChildren(...options);
        f.status.value = scene.status;
      }
      if (!keep("pov", f.pov.el)) f.pov.set(scene.pov ? [scene.pov] : []);
      if (!keep("place", f.place.el)) f.place.set(scene.place ? [scene.place] : []);
      if (!keep("cards", f.cards.el)) f.cards.set(scene.cards);
      if (!keep("start", f.start.el) && !keep("end", f.end.el)) {
        f.start.set(scene.start);
        f.end.set(scene.end);
      }
    } else {
      const { chapter, c } = entry;
      f.heading.textContent = chapterLabel({ title: "" }, c);
      this.root.setAttribute("aria-label", `${chapterLabel(chapter, c)} details`);
      if (!keep("title", f.title)) setText(f.title, chapter.title);
      if (!keep("note", f.note)) setText(f.note, chapter.note);
    }
    for (const [key, el] of Object.entries(f.errors)) if (!(key in this.pending)) el.textContent = this.errors?.[key] || "";
  }

  focus() {
    this.fields?.title.focus();
  }

  // --- saving ---

  edit(key, value, { now = false } = {}) {
    if (!this.target) return;
    // A chapter's title as it was saved before this edit began: once a new title
    // has settled, links in chapters that reached it by the old one are offered an
    // update (manuscript/relink.js).
    if (key === "title" && this.target.kind === "chapter" && this.renaming?.id !== this.target.id) {
      const saved = this.view.index.chapters.get(this.target.id)?.chapter.title;
      if (saved) this.renaming = { id: this.target.id, from: saved };
    }
    this.pending[key] = value;
    if (this.fields.errors[key]) this.fields.errors[key].textContent = "";
    clearTimeout(this.timer);
    if (now) this.flush();
    else this.timer = setTimeout(() => this.flush(), SAVE_DELAY);
  }

  editDates(dates, start, end, now = false) {
    if (start.badInput() || end.badInput()) {
      this.fields.errors.start.textContent = "Dates need whole numbers.";
      return;
    }
    const { start: from, end: to } = dates();
    this.pending.end = to;
    this.edit("start", from, { now });
  }

  get hasPending() {
    return Object.keys(this.pending).length > 0;
  }

  // Send what's waiting. Returns a promise that settles when it's saved (or refused).
  flush() {
    clearTimeout(this.timer);
    if (!this.target || !this.hasPending) return Promise.resolve();
    const { kind, id } = this.target;
    const changes = this.pending;
    this.pending = {};
    const path = kind === "scene" ? `/scenes/${encodeURIComponent(id)}` : `/chapters/${encodeURIComponent(id)}`;
    // Sent keys' old refusals go now: the answer redraws the panel before this settles.
    for (const key of Object.keys(changes)) delete this.errors?.[key];
    if ("start" in changes || "end" in changes) for (const key of ["start", "end"]) delete this.errors?.[key];
    return this.view.request("patch", path, changes, { quiet: true }).then(() => {
      for (const key of Object.keys(changes)) if (this.fields?.errors[key] && !(key in this.pending)) this.fields.errors[key].textContent = "";
      if (kind === "chapter" && "title" in changes && this.renaming?.id === id) this.settleRename();
    }, (error) => {
      const refused = error.detail?.errors;
      if (!refused) {
        // Not saved (offline, say): keep the values waiting and say so.
        this.pending = { ...changes, ...this.pending };
        this.view.ctx.notify(`Couldn't save the ${kind}. ${error.message}`, { action: "Retry", run: () => this.flush() });
        return;
      }
      this.errors = { ...this.errors, ...refused };
      if (this.target?.id === id && this.fields) {
        for (const [key, message] of Object.entries(refused)) {
          if (this.fields.errors[key]) this.fields.errors[key].textContent = message;
        }
      }
    });
  }

  settleRename() {
    clearTimeout(this.renameTimer);
    this.renameTimer = setTimeout(() => {
      const renaming = this.renaming;
      this.renaming = null;
      if (!renaming || "title" in this.pending) return;
      const now = this.view.index.chapters.get(renaming.id)?.chapter.title;
      if (now === undefined || now === renaming.from) return;
      offerLinkUpdate(this.view.ctx, { kind: "chapter", id: renaming.id, planId: this.view.id, before: { title: renaming.from }, after: now || "the chapter" });
    }, RENAME_SETTLE);
  }

  destroy() {
    this.flush();
    clearTimeout(this.renameTimer);
    this.clear();
    this.root.remove();
  }
}
