// A note being written on a canvas (P2). A note is an item with no card, holding
// its own text (app/canvases.py); on the board it's a tile drawn by canvas.js, and
// this is what takes that tile's place while it's edited: plain text, card names
// marked as in other writing, saved after a pause, on leaving and when the page goes.
//
// A new note isn't on the server until something is written in it, so one left
// empty leaves nothing behind. Clearing a note that had text keeps it, empty, where
// it is, and offers Undo. Over the limit nothing is sent: the text stays here, with
// a message, and the editor stays open until it's shortened. Text is never dropped:
// if the note was removed in another window, the next save puts it back.
//
// P5 (§25): the text can be formatted (bold, italics, headings, bullets), kept
// beside the plain text (canvasrich.js); a row of buttons sits above it.
import { api } from "../api.js";
import { watch as markText } from "../detect.js";
import { announce, h } from "../dom.js";
import { offerUndo } from "../undo.js";
import { richField, sameFormat, storedFormat } from "./canvasrich.js";

export const MAX_NOTE = 5000;  // the server's limit (app/canvases.py)
const SAVE_DELAY = 700;        // ms after typing stops

const tooLong = (length) => `Notes can be up to ${MAX_NOTE.toLocaleString("en-US")} characters, and this one has ${length.toLocaleString("en-US")}. It wasn't saved; your text is still here.`;
const errorText = (error) => (error.detail?.errors ? Object.values(error.detail.errors)[0] : error.message);

export const isNote = (item) => !item.card_id && (!item.type || item.type === "note");

// A note's first line with something on it, to name it in words.
export function noteTitle(text, limit = 60) {
  const line = String(text || "").split("\n").map((part) => part.trim()).find(Boolean) || "";
  return line.length <= limit ? line : `${line.slice(0, limit).trimEnd()}…`;
}

export class NoteEditor {
  constructor(view, { id = "", x, y, text = "", format = null }) {
    this.view = view;
    this.id = id;           // "" until the note is on the server
    this.openedAs = id;     // the id it was opened with ("" for a new note), for the undo history
    this.x = x;
    this.y = y;
    this.saved = text;      // what the server holds, once there is an id
    this.savedFormat = format || null;
    this.started = text;    // what it held when editing began, for Undo
    this.startedFormat = format || null;
    this.timer = null;
    this.sending = null;
    this.rich = richField({
      label: "Note text",
      placeholder: "Write a note",
      onChange: () => this.onChange(),
      onKeyDown: (event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        this.finish({ focus: true });
      },
    });
    this.field = this.rich.el;
    this.rich.set({ text, format });
    this.error = h("p", { class: "form-error cv-note-error", role: "alert" });
    this.el = h("div", { class: "cv-note cv-note-editor", dataset: { id }, style: { left: `${x}px`, top: `${y}px` } }, this.rich.bar, this.field, this.error);
    this.field.addEventListener("focusout", () => {
      // Focus went out of the note (a click elsewhere, Tab): it's finished, if it can be.
      setTimeout(() => {
        if (!this.el.contains(document.activeElement) && document.hasFocus()) this.finish();
      }, 0);
    });
    // Only for the page going: a tab merely hidden saves as usual (store.flushAll).
    this.onPageHide = () => this.sendLeaving();
    window.addEventListener("pagehide", this.onPageHide);
  }

  get text() { return this.rich.model().text; }
  get format() { return storedFormat(this.rich.model()); }
  get url() { return `${this.view.url}/notes`; }
  get dirty() { return this.id ? this.text !== this.saved || !sameFormat(this.format, this.savedFormat) : Boolean(this.text.trim()); }
  get pending() { return this.dirty; }

  start() {
    this.rich.focusEnd();
    this.stopMarks = markText(this.field, {});
  }

  stop() {
    clearTimeout(this.timer);
    this.stopMarks?.();
    this.rich.stop();
    window.removeEventListener("pagehide", this.onPageHide);
  }

  say(message) {
    if (this.error.textContent !== message) this.error.textContent = message;
    if (message) this.field.setAttribute("aria-invalid", "true");
    else this.field.removeAttribute("aria-invalid");
  }

  onChange() {
    clearTimeout(this.timer);
    if (this.text.length > MAX_NOTE) {
      this.say(tooLong(this.text.length));
      return;
    }
    this.say("");
    this.timer = setTimeout(() => this.save(), SAVE_DELAY);
  }

  // One request at a time; what's typed during one goes after it. True when what's
  // in the field is safely on the server (or there's nothing to keep).
  async save() {
    clearTimeout(this.timer);
    if (this.sending) {
      await this.sending.catch(() => {});
      return this.save();
    }
    const text = this.text;
    const format = this.format;
    if (text.length > MAX_NOTE) {
      this.say(tooLong(text.length));
      return false;
    }
    if (!this.dirty) return true;
    this.sending = this.send(text, format);
    try {
      await this.sending;
      this.say("");
      return true;
    } catch (error) {
      this.say(`${errorText(error)}${error.status === 422 ? " Your text is still here." : " It wasn't saved; your text is still here."}`);
      return false;
    } finally {
      this.sending = null;
    }
  }

  async send(text, format) {
    if (this.id) {
      try {
        this.view.apply((await api.patch(`${this.url}/${encodeURIComponent(this.id)}`, { text, format })).document);
        this.saved = text;
        this.savedFormat = format;
        return;
      } catch (error) {
        if (error.status !== 404) throw error;
        this.id = "";  // removed in another window: what's here goes back on the canvas
      }
    }
    const result = await api.post(this.url, { notes: [{ text, x: this.x, y: this.y, ...(format ? { format } : {}) }] });
    this.id = result.item_ids[0];
    this.el.dataset.id = this.id;
    this.saved = text;
    this.savedFormat = format;
    this.view.apply(result.document);
  }

  // The page is going: a request that outlives it, with no answer to read.
  sendLeaving() {
    const text = this.text;
    const format = this.format;
    if (!this.dirty || text.length > MAX_NOTE) return;
    const options = { headers: { "Content-Type": "application/json" }, keepalive: true };
    if (this.id) {
      fetch(`${this.url}/${encodeURIComponent(this.id)}`, { ...options, method: "PATCH", body: JSON.stringify({ text, format }) }).catch(() => {});
    } else if (!this.sending) {
      fetch(this.url, { ...options, method: "POST", body: JSON.stringify({ notes: [{ text, x: this.x, y: this.y, ...(format ? { format } : {}) }] }) }).catch(() => {});
    }
  }

  // Leave editing, if what's here can be kept. It stays open when it can't.
  async finish({ focus = false } = {}) {
    if (this.finishing) return false;
    this.finishing = true;
    try {
      if (!await this.save()) {
        if (focus) this.field.focus();
        return false;
      }
    } finally {
      this.finishing = false;
    }
    const { view } = this;
    if (view.editor !== this) return true;
    const blank = !this.text.trim();
    if (!this.id) {
      view.closeEditor(this, { focusId: "" });
      if (focus) view.focusBoard();
      announce("Empty note left out.");
      return true;
    }
    view.closeEditor(this, { focusId: focus ? this.id : "" });
    const step = view.recordNote(this);  // one step on the canvas's undo history (§25)
    if (blank && this.started.trim() && step) {
      // Emptied, not deleted: the note stays where it is, and the words can come back
      // (the same step as Ctrl+Z on the canvas).
      offerUndo(view.ctx.notify, "The note's text was cleared. The empty note stays on the canvas.", () => view.undoStep(step));
    }
    return true;
  }
}
