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
    // Values the server refused (422), by error key ("title", "fields.status", …).
    // They stay in the draft, on screen, but are left out of saves until edited
    // again, so one bad value never holds back the rest of the card.
    this.invalid = new Map();
    // For each unsaved key, the value it had before the user touched it. A change
    // from elsewhere is only a conflict if it altered one of these.
    this.draftBase = {};

    this.onStoreCard = (event) => {
      const { id: cardId, card, origin } = event.detail;
      if (cardId !== this.id || origin === this) return;
      if (this.base && card.revision < this.base.revision) return;
      if (this.base && card.revision > this.base.revision && this.clashesWith(card)) {
        // Someone else changed something we're in the middle of editing.
        this.conflict = card;
        this.setStatus("conflict", "This card was changed somewhere else.");
        return;
      }
      this.base = card;
      this.emitChange(origin || "server");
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

  // `immediate` is for discrete actions (a toggle, a chip, a type change) that
  // have nothing to wait for; typing waits for a pause.
  edit(key, value, origin, { immediate = false } = {}) {
    this.rememberBase(key, value);
    if (key === "fields") {
      this.draft.fields = { ...this.draft.fields, ...clone(value) };
      for (const field of Object.keys(value)) this.invalid.delete(`fields.${field}`);
    } else {
      this.draft[key] = clone(value);
      this.invalid.delete(key);
    }
    this.persistDraft();
    if (this.status !== "conflict") this.setStatus("dirty");
    this.schedule(immediate ? 0 : DEBOUNCE_MS);
    this.emitChange(origin);
  }

  rememberBase(key, value) {
    if (!this.base) return;
    if (key === "fields") {
      this.draftBase.fields ??= {};
      for (const field of Object.keys(value)) {
        if (!(field in this.draftBase.fields)) this.draftBase.fields[field] = clone(this.base.fields?.[field]);
      }
    } else if (!(key in this.draftBase)) {
      this.draftBase[key] = clone(this.base[key]);
    }
  }

  // The starting value of an unsaved edit (falls back to the server copy).
  startOf(key, field) {
    if (field !== undefined) {
      return this.draftBase.fields && field in this.draftBase.fields ? this.draftBase.fields[field] : this.base?.fields?.[field];
    }
    return key in this.draftBase ? this.draftBase[key] : this.base?.[key];
  }

  // Does `card` change any value we have unsaved edits for?
  clashesWith(card) {
    return Object.entries(this.draft).some(([key, value]) => {
      if (key !== "fields") return !same(card[key], this.startOf(key));
      return Object.keys(value).some((field) => !same(card.fields?.[field], this.startOf("fields", field)));
    });
  }

  fieldError(key) {
    return this.invalid.get(`fields.${key}`) || "";
  }

  // The draft minus values the server has already refused.
  sendable() {
    const payload = clone(this.draft);
    for (const key of this.invalid.keys()) {
      if (key.startsWith("fields.")) {
        if (payload.fields) delete payload.fields[key.slice(7)];
      } else {
        delete payload[key];
      }
    }
    if (payload.fields && !Object.keys(payload.fields).length) delete payload.fields;
    return payload;
  }

  showInvalid() {
    this.setStatus("error", this.invalid.values().next().value);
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

    const sent = this.sendable();
    if (!Object.keys(sent).length) {
      if (this.invalid.size) this.showInvalid();
      return;
    }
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
    // A newer copy may already have arrived (an upload or link change that
    // landed after this save on the server); never step back to an older one.
    if (!this.base || card.revision >= this.base.revision) this.base = card;
    this.resetDraftBase(card);
    this.recoveredFrom = null;
    this.retries = 0;
    this.persistDraft();
    this.store.setCard(this.base, this);
    if (Object.keys(this.sendable()).length) {
      this.setStatus("dirty");
      this.schedule();
    } else if (this.invalid.size) {
      this.showInvalid();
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
      // Set aside each refused value we can pin to something we sent, and save the rest.
      const errors = error.detail?.errors || {};
      let pinned = 0;
      for (const [key, message] of Object.entries(errors)) {
        const sentIt = key.startsWith("fields.") ? sent.fields && key.slice(7) in sent.fields : key in sent;
        if (sentIt) {
          this.invalid.set(key, message);
          pinned += 1;
        }
      }
      this.setStatus("error", errorMessage(error));  // waits for the next edit or Retry
      if (pinned && Object.keys(this.sendable()).length) this.schedule(0);
      this.emitChange("server");  // lets views show the message next to the value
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
      if (key !== "fields") return same(server[key], this.startOf(key));
      return Object.keys(value).every((field) => same(server.fields?.[field], this.startOf("fields", field)));
    });
  }

  // Keep starting values only for keys still unsaved, taken from `card`.
  resetDraftBase(card) {
    const next = {};
    for (const [key, value] of Object.entries(this.draft)) {
      if (key === "fields") {
        next.fields = {};
        for (const field of Object.keys(value)) next.fields[field] = clone(card.fields?.[field]);
      } else {
        next[key] = clone(card[key]);
      }
    }
    this.draftBase = next;
  }

  retry() {
    if (this.status === "error") this.setStatus("dirty");
    return this.flush();
  }

  // Conflict, option 1: put my version on top of theirs.
  keepMine() {
    if (!this.conflict) return;
    this.base = this.conflict;
    this.resetDraftBase(this.conflict);  // we've seen theirs; ours goes on top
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
    this.draftBase = {};
    this.invalid.clear();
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
