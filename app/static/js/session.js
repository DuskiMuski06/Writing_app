// Autosave for one card, shared by every view showing it.
//
// `base` is the last version the server confirmed; `draft` holds edits not yet
// saved (top-level keys; `fields` holds only the changed field keys). Views read
// `card` (base + draft) and call edit(). Saves are debounced, carry the revision
// they're based on, and never drop the user's text: on failure the draft stays,
// is copied to localStorage, and is retried.
//
// Events:
//   "change"  { origin }  the merged card changed. origin is the view that made an
//             edit, this session for a save echo, or "server" for outside news.
//   "status"  {}          status / error / conflict changed
import { api, urls } from "./api.js";

const DEBOUNCE_MS = 600;
const RETRY_MS = [2000, 5000, 15000, 30000, 60000];

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const clone = (value) => (value === undefined ? undefined : JSON.parse(JSON.stringify(value)));

function errorMessage(error) {
  const errors = error.detail?.errors;
  if (errors && typeof errors === "object") return Object.values(errors)[0];
  if (error.status === 0) return "Can't reach the server.";
  return error.message || "Something went wrong.";
}

export class CardSession extends EventTarget {
  constructor(store, id) {
    super();
    this.store = store;
    this.id = id;
    this.base = null;
    this.draft = {};
    this.status = "idle";   // idle | dirty | saving | saved | error | conflict
    this.error = "";
    this.conflict = null;   // the server's card when a real conflict is waiting on the user
    this.recoveredFrom = null;  // revision a draft restored from localStorage was based on
    this.timer = null;
    this.inflight = null;
    this.again = false;
    this.retries = 0;

    this.onStoreCard = (event) => {
      const { id: cardId, card, origin } = event.detail;
      if (cardId !== this.id || origin === this) return;
      if (!this.base || card.revision >= this.base.revision) {
        this.base = card;
        this.emitChange(origin || "server");
      }
    };
    store.addEventListener("card", this.onStoreCard);
  }

  get storageKey() {
    return `worldbuilder:draft:${this.store.worldId}:${this.id}`;
  }

  get card() {
    if (!this.base) return null;
    const merged = { ...this.base, ...this.draft };
    if (this.draft.fields) merged.fields = { ...this.base.fields, ...this.draft.fields };
    return merged;
  }

  get hasUnsaved() {
    return Object.keys(this.draft).length > 0 || Boolean(this.inflight);
  }

  emitChange(origin) {
    this.dispatchEvent(new CustomEvent("change", { detail: { origin } }));
  }

  setStatus(status, error = "") {
    this.status = status;
    this.error = error;
    this.dispatchEvent(new CustomEvent("status"));
  }

  setBase(card) {
    this.base = card;
    this.restoreDraft();
  }

  // --- editing ---

  edit(key, value, origin) {
    if (key === "fields") this.draft.fields = { ...this.draft.fields, ...clone(value) };
    else this.draft[key] = clone(value);
    this.persistDraft();
    if (this.status !== "conflict") this.setStatus("dirty");
    this.schedule();
    this.emitChange(origin);
  }

  schedule(delay = DEBOUNCE_MS) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.save(), delay);
  }

  flush() {
    clearTimeout(this.timer);
    return this.save();
  }

  // --- saving ---

  async save() {
    clearTimeout(this.timer);
    if (this.inflight) {
      this.again = true;
      return this.inflight;
    }
    if (!Object.keys(this.draft).length || this.status === "conflict" || !this.base) return;

    const sent = clone(this.draft);
    const baseRevision = this.recoveredFrom ?? this.base.revision;
    this.setStatus("saving");
    this.inflight = api.patch(urls.card(this.store.worldId, this.id), { base_revision: baseRevision, ...sent })
      .then((card) => this.saved(card, sent))
      .catch((error) => this.failed(error, sent))
      .finally(() => {
        this.inflight = null;
        if (this.again) {
          this.again = false;
          if (Object.keys(this.draft).length && this.status === "dirty") this.schedule(0);
        }
      });
    return this.inflight;
  }

  saved(card, sent) {
    // Keep anything typed while the request was in flight.
    for (const [key, value] of Object.entries(sent)) {
      if (key === "fields") {
        for (const [field, fieldValue] of Object.entries(value)) {
          if (same(this.draft.fields?.[field], fieldValue)) delete this.draft.fields[field];
        }
        if (this.draft.fields && !Object.keys(this.draft.fields).length) delete this.draft.fields;
      } else if (same(this.draft[key], value)) {
        delete this.draft[key];
      }
    }
    this.base = card;
    this.recoveredFrom = null;
    this.retries = 0;
    this.persistDraft();
    this.store.setCard(card, this);
    if (Object.keys(this.draft).length) {
      this.setStatus("dirty");
      this.schedule();
    } else {
      this.setStatus("saved");
    }
    this.emitChange(this);
  }

  failed(error, sent) {
    if (error.status === 409 && error.detail?.card) {
      const server = error.detail.card;
      if (this.untouchedElsewhere(sent, server)) {
        // Someone saved other parts of the card; ours can go on top of theirs.
        this.base = server;
        this.store.setCard(server, this);
        this.emitChange("server");
        this.setStatus("dirty");
        this.schedule(0);
      } else {
        this.conflict = server;
        this.setStatus("conflict", "This card was changed somewhere else.");
      }
      return;
    }
    if (error.status === 404) {
      this.setStatus("error", "This card no longer exists. Copy any text you want to keep.");
      return;
    }
    if (error.status === 422) {
      this.setStatus("error", errorMessage(error));  // waits for the next edit or Retry
      return;
    }
    // Network or server trouble: keep retrying with growing gaps.
    const delay = RETRY_MS[Math.min(this.retries, RETRY_MS.length - 1)];
    this.retries += 1;
    this.setStatus("error", `${errorMessage(error)} Retrying in ${Math.round(delay / 1000)}s.`);
    this.timer = setTimeout(() => {
      if (this.status === "error") this.setStatus("dirty");
      this.save();
    }, delay);
  }

  // True if the server's copy still has the values our edit started from for every
  // key we're changing, i.e. the other save touched different things.
  untouchedElsewhere(sent, server) {
    if (this.recoveredFrom !== null) return false;  // no snapshot to compare against
    return Object.entries(sent).every(([key, value]) => {
      if (key !== "fields") return same(server[key], this.base[key]);
      return Object.keys(value).every((field) => same(server.fields?.[field], this.base.fields?.[field]));
    });
  }

  retry() {
    if (this.status === "error") this.setStatus("dirty");
    return this.flush();
  }

  // Conflict, option 1: put my version on top of theirs.
  keepMine() {
    if (!this.conflict) return;
    this.base = this.conflict;
    this.conflict = null;
    this.recoveredFrom = null;
    this.store.setCard(this.base, this);
    this.setStatus("dirty");
    this.emitChange("server");
    this.flush();
  }

  // Conflict, option 2: drop my unsaved edits and show theirs.
  loadTheirs() {
    if (!this.conflict) return;
    this.base = this.conflict;
    this.conflict = null;
    this.recoveredFrom = null;
    this.draft = {};
    this.persistDraft();
    this.store.setCard(this.base, this);
    this.setStatus("saved");
    this.emitChange("server");
  }

  // --- crash safety: unsaved edits survive a reload ---

  persistDraft() {
    try {
      if (!Object.keys(this.draft).length) localStorage.removeItem(this.storageKey);
      else {
        localStorage.setItem(this.storageKey, JSON.stringify({
          base_revision: this.recoveredFrom ?? this.base?.revision ?? 0,
          draft: this.draft,
        }));
      }
    } catch {
      // Storage full or blocked: the in-memory draft and retries still protect the text.
    }
  }

  restoreDraft() {
    let stored = null;
    try {
      stored = JSON.parse(localStorage.getItem(this.storageKey) || "null");
    } catch {
      return;
    }
    if (!stored?.draft || !Object.keys(stored.draft).length) return;
    this.draft = stored.draft;
    if (stored.base_revision !== this.base.revision) this.recoveredFrom = stored.base_revision;
    this.setStatus("dirty");
    this.recovered = true;
    this.schedule(0);
  }

  dispose() {
    clearTimeout(this.timer);
    this.store.removeEventListener("card", this.onStoreCard);
    try {
      localStorage.removeItem(this.storageKey);
    } catch {
      // nothing to clean up
    }
  }
}
