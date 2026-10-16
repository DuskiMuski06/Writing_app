// Saving one chapter's text (manuscript, M2; the server side is storage/
// manuscript.py). Never lose a word:
//
// - Autosave a moment after typing stops, and at once on blur, when the page is
//   hidden or closed, and on Ctrl+S. Every save names the revision it's based on.
// - What the page shows is the text: a failed save never touches it. It's also
//   copied to localStorage (this viewer's convenience only; it can fail and the
//   page still works) and offered back when the chapter opens with a newer draft
//   than the saved text.
// - A save refused because the chapter changed elsewhere (409) never overwrites:
//   this text is set aside in the chapter's history at once, then the choice is
//   the writer's (keep mine / use theirs / compare). Autosave waits meanwhile.
// - A save from another pane or window, while nothing here is unsaved, is
//   applied as one undoable edit (text.js applyText), so undo and the caret
//   survive it.
//
// Events: "status" (this.status changed), "saved", "remote" ({text}), "conflict".
import { api, urls } from "../api.js";

const SAVE_DELAY = 1000;          // ms after the last keystroke
const DRAFT_DELAY = 800;          // ms: the local copy follows typing closely
const RETRY_MS = [2000, 5000, 15000, 30000, 60000];
const KEEPALIVE_LIMIT = 60_000;   // bytes: browsers cap a keepalive request at 64 KB

export const draftKey = (worldId, planId, chapterId) => `worldbuilder:chapter-draft:${worldId}:${planId}:${chapterId}`;

export function readDraft(worldId, planId, chapterId) {
  try {
    const stored = JSON.parse(localStorage.getItem(draftKey(worldId, planId, chapterId)) || "null");
    return stored && typeof stored.text === "string" ? stored : null;
  } catch {
    return null;
  }
}

export function clearDraft(worldId, planId, chapterId) {
  try {
    localStorage.removeItem(draftKey(worldId, planId, chapterId));
  } catch {
    // Nothing kept, nothing to clear.
  }
}

export class ChapterSession extends EventTarget {
  // read(): the editor's text now.
  constructor(store, planId, chapterId, read) {
    super();
    this.store = store;
    this.planId = planId;
    this.chapterId = chapterId;
    this.read = read;
    this.base = null;          // the last version the server confirmed
    this.dirty = false;        // typed since the last save was sent
    this.status = "idle";      // idle | dirty | saving | saved | error | conflict | too-long
    this.error = "";
    this.conflict = null;      // the server's copy, while the choice waits
    this.savedAt = null;
    this.retries = 0;
    this.timer = null;
    this.draftTimer = null;
    this.inflight = null;
    this.again = false;
    this.pendingMeta = {};     // language / target to send with the next save
    this.url = `${urls.world(store.worldId)}/documents/${encodeURIComponent(planId)}/chapters/${encodeURIComponent(chapterId)}/text`;

    this.onNews = (event) => {
      const { planId: p, chapterId: c, chapter, origin } = event.detail;
      if (p !== this.planId || c !== this.chapterId || origin === this || !this.base) return;
      if (chapter.revision <= this.base.revision) return;
      if (this.dirty || this.inflight || this.status === "conflict") return;  // our next save meets it as a conflict
      this.base = chapter;
      this.dispatchEvent(new CustomEvent("remote", { detail: { text: chapter.text, chapter } }));
    };
    store.addEventListener("chapter", this.onNews);
  }

  get hasUnsaved() {
    return this.dirty || Boolean(this.inflight) || this.status === "conflict" || this.status === "error";
  }

  setStatus(status, error = "") {
    this.status = status;
    this.error = error;
    this.dispatchEvent(new CustomEvent("status"));
  }

  async load() {
    this.base = await api.get(this.url);
    return this.base;
  }

  // --- typing ---

  touched() {
    this.dirty = true;
    if (this.status !== "conflict" && this.status !== "too-long") this.setStatus("dirty");
    clearTimeout(this.draftTimer);
    this.draftTimer = setTimeout(() => this.keepDraft(), DRAFT_DELAY);
    this.schedule();
  }

  setMeta(meta) {
    Object.assign(this.pendingMeta, meta);
    this.dirty = true;
    this.schedule(0);
  }

  keepDraft(text = this.read()) {
    clearTimeout(this.draftTimer);
    if (!this.base) return;
    try {
      if (text === this.base.text) {
        localStorage.removeItem(this.key);
      } else {
        localStorage.setItem(this.key, JSON.stringify({ base_revision: this.base.revision, text, at: new Date().toISOString() }));
      }
    } catch {
      // Storage full or blocked: the page still holds the text, and saves go on.
    }
  }

  get key() {
    return draftKey(this.store.worldId, this.planId, this.chapterId);
  }

  // --- saving ---

  schedule(delay = SAVE_DELAY) {
    clearTimeout(this.timer);
    if (this.status === "conflict" || this.status === "too-long") return;
    this.timer = setTimeout(() => this.save(), delay);
  }

  flush() {
    clearTimeout(this.timer);
    return this.save();
  }

  async save({ replacing = false } = {}) {
    clearTimeout(this.timer);
    if (this.inflight) {
      this.again = true;
      return this.inflight;
    }
    if (!this.base || (!this.dirty && !replacing) || (this.status === "conflict" && !replacing)) return undefined;
    if (this.composing && !replacing) {
      // An accented letter or IME text is still being composed: save once it's in.
      this.schedule();
      return undefined;
    }
    const text = this.read();
    this.dirty = false;
    const meta = this.pendingMeta;
    this.pendingMeta = {};
    if (text === this.base.text && !Object.keys(meta).length && !replacing) {
      this.keepDraft(text);
      this.setStatus("saved");
      return undefined;
    }
    this.keepDraft(text);
    this.setStatus("saving");
    const body = { text, base_revision: this.base.revision, ...meta, ...(replacing ? { replacing: true } : {}) };
    this.inflight = api.put(this.url, body)
      .then((saved) => this.saved(saved, text))
      .catch((error) => this.failed(error, text, meta))
      .finally(() => {
        this.inflight = null;
        if (this.again) {
          this.again = false;
          if (this.dirty) this.schedule(0);
        }
      });
    return this.inflight;
  }

  saved(saved, sent) {
    this.base = saved;
    this.retries = 0;
    this.savedAt = new Date();
    if (this.read() === sent) {
      try {
        localStorage.removeItem(this.key);
      } catch {
        // Nothing kept.
      }
    }
    this.store.emit("chapter", { planId: this.planId, chapterId: this.chapterId, chapter: saved, origin: this });
    this.setStatus(this.dirty ? "dirty" : "saved");
    this.dispatchEvent(new CustomEvent("saved", { detail: saved }));
    if (this.dirty) this.schedule();
  }

  async failed(error, text, meta) {
    this.dirty = true;  // what was sent isn't saved: it goes again
    Object.assign(this.pendingMeta, { ...meta, ...this.pendingMeta });
    if (error.status === 409 && error.detail?.current) {
      this.conflict = error.detail.current;
      // This text is kept in history at once, labelled, before anything else.
      try {
        await api.post(`${this.url}/set-aside`, { text });
      } catch {
        // The page and the local copy still hold it.
      }
      this.setStatus("conflict", "This chapter was changed in another window.");
      this.dispatchEvent(new CustomEvent("conflict", { detail: this.conflict }));
      return;
    }
    if (error.status === 413) {
      this.setStatus("too-long", typeof error.detail === "string" ? error.detail : error.message);
      return;
    }
    const wait = RETRY_MS[Math.min(this.retries, RETRY_MS.length - 1)];
    this.retries += 1;
    this.setStatus("error", error.status === 0 || !error.status ? "Can't reach the server." : error.message);
    this.retryAt = Date.now() + wait;
    this.schedule(wait);
  }

  retryNow() {
    if (this.status === "too-long") this.setStatus("dirty");
    this.retries = 0;
    this.schedule(0);
  }

  // --- the conflict's choices ---

  async keepMine() {
    if (!this.conflict) return;
    this.base = this.conflict;
    this.conflict = null;
    this.dirty = true;
    this.setStatus("dirty");
    await this.save({ replacing: true });
  }

  useTheirs() {
    if (!this.conflict) return null;
    const theirs = this.conflict;
    this.base = theirs;
    this.conflict = null;
    this.dirty = false;
    this.setStatus("saved");
    return theirs.text;  // the view applies it (undoable); this text is already in history
  }

  // --- leaving ---

  // The page is going: the local copy now, and a last save the browser may finish
  // after the page has gone (keepalive), if it's small enough to be allowed.
  leave() {
    if (!this.base || (!this.dirty && !this.inflight)) return;
    const text = this.read();
    this.keepDraft(text);
    if (this.status === "conflict" || this.inflight) return;
    const body = JSON.stringify({ text, base_revision: this.base.revision, ...this.pendingMeta });
    if (new Blob([body]).size > KEEPALIVE_LIMIT) return;  // the local copy is offered when the chapter opens again
    try {
      fetch(this.url, { method: "PUT", headers: { "Content-Type": "application/json" }, body, keepalive: true });
    } catch {
      // The local copy has it.
    }
  }

  dispose() {
    clearTimeout(this.timer);
    clearTimeout(this.draftTimer);
    this.store.removeEventListener("chapter", this.onNews);
  }
}
