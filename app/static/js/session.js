// Autosave for one saved object (a card, a dictionary word), shared by every view
// showing it.
//
// `base` is the last version the server confirmed; `draft` holds edits not yet
// saved (top-level keys; the adapter's `nested` key, `fields` for cards, holds only
// the changed sub-keys). Views read `value` (base + draft; `card` for cards) and
// call edit(). Saves are debounced, carry the revision they're based on, and never
// drop the user's text: on failure the draft stays, is copied to localStorage, and
// is retried.
//
// What differs between kinds lives in an adapter (CARD, WORD and DOC below): where
// to PATCH, which store event brings news, how a save is published, where a 409
// keeps the server's copy, the noun for messages, and the localStorage key.
//
// Events:
//   "change"  { origin }  the merged value changed. origin is the view that made an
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

export const CARD = {
  noun: "card",                        // for messages, and the 409 body's key unless conflictKey says otherwise
  event: "card",                       // the store event bringing news: { id, card, origin }
  nested: "fields",                    // merged key by key
  fromEvent: (detail) => detail.card,
  url: (store, id) => urls.card(store.worldId, id),
  publish: (store, card, origin) => store.setCard(card, origin),
  storageKey: (store, id) => `worldbuilder:draft:${store.worldId}:${id}`,
};

// A dictionary word; its language is part of its URL.
export const WORD = {
  noun: "word",
  event: "word",                       // { id, word, origin }
  nested: null,
  fromEvent: (detail) => detail.word,
  url: (store, id, session) => `${urls.words(store.worldId, session.languageId)}/${encodeURIComponent(id)}`,
  publish: (store, word, origin) => store.setWord(word, origin),
  storageKey: (store, id) => `worldbuilder:draft:${store.worldId}:word:${id}`,
};

// A saved document's settings (a language): `title`, plus `data` merged key by key,
// as the document PATCH does. Files and other managed keys never go through here.
export const DOC = {
  noun: "language",
  conflictKey: "document",
  event: "document",                   // { doc, origin }
  nested: "data",
  fromEvent: (detail) => detail.doc,
  url: (store, id) => `${urls.world(store.worldId)}/documents/${encodeURIComponent(id)}`,
  publish: (store, doc, origin) => store.setDocument(doc, origin),
  storageKey: (store, id) => `worldbuilder:draft:${store.worldId}:doc:${id}`,
};

export class EditSession extends EventTarget {
  constructor(store, id, adapter, extra = {}) {
    super();
    this.store = store;
    this.id = id;
    this.adapter = adapter;
    this.nested = adapter.nested;
    Object.assign(this, extra);  // e.g. languageId for words
    this.base = null;
    this.draft = {};
    this.status = "idle";   // idle | dirty | saving | saved | error | conflict
    this.error = "";
    this.conflict = null;   // the server's copy when a real conflict is waiting on the user
    this.recoveredFrom = null;  // revision a draft restored from localStorage was based on
    this.timer = null;
    this.inflight = null;
    this.again = false;
    this.retries = 0;
    // Values the server refused (422), by error key ("title", "fields.status", …).
    // They stay in the draft, on screen, but are left out of saves until edited
    // again, so one bad value never holds back the rest.
    this.invalid = new Map();
    // For each unsaved key, the value it had before the user touched it. A change
    // from elsewhere is only a conflict if it altered one of these.
    this.draftBase = {};

    this.onStoreNews = (event) => {
      const { origin } = event.detail;
      const value = this.adapter.fromEvent(event.detail);
      if (!value || value.id !== this.id || origin === this) return;
      if (this.base && value.revision < this.base.revision) return;
      if (this.base && value.revision > this.base.revision && this.clashesWith(value)) {
        // Someone else changed something we're in the middle of editing.
        this.conflict = value;
        this.setStatus("conflict", this.changedElsewhere);
        return;
      }
      this.base = value;
      this.emitChange(origin || "server");
    };
    store.addEventListener(adapter.event, this.onStoreNews);
  }

  get changedElsewhere() {
    return `This ${this.adapter.noun} was changed somewhere else.`;
  }

  get storageKey() {
    return this.adapter.storageKey(this.store, this.id);
  }

  get value() {
    if (!this.base) return null;
    const merged = { ...this.base, ...this.draft };
    const n = this.nested;
    if (n && this.draft[n]) merged[n] = { ...this.base[n], ...this.draft[n] };
    return merged;
  }

  get card() {
    return this.value;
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

  setBase(value) {
    this.base = value;
    this.restoreDraft();
  }

  // --- editing ---

  // `immediate` is for discrete actions (a toggle, a chip, a type change) that
  // have nothing to wait for; typing waits for a pause.
  edit(key, value, origin, { immediate = false } = {}) {
    this.rememberBase(key, value);
    if (key === this.nested) {
      this.draft[key] = { ...this.draft[key], ...clone(value) };
      for (const field of Object.keys(value)) this.clearInvalid((k) => this.nestedKey(k) === field);
    } else {
      this.draft[key] = clone(value);
      this.clearInvalid((k) => k === key || k.startsWith(`${key}.`));
    }
    this.persistDraft();
    if (this.status !== "conflict") this.setStatus("dirty");
    this.schedule(immediate ? 0 : DEBOUNCE_MS);
    this.emitChange(origin);
  }

  rememberBase(key, value) {
    if (!this.base) return;
    if (key === this.nested) {
      this.draftBase[key] ??= {};
      for (const field of Object.keys(value)) {
        if (!(field in this.draftBase[key])) this.draftBase[key][field] = clone(this.base[key]?.[field]);
      }
    } else if (!(key in this.draftBase)) {
      this.draftBase[key] = clone(this.base[key]);
    }
  }

  // The starting value of an unsaved edit (falls back to the server copy).
  startOf(key, field) {
    if (field !== undefined) {
      return this.draftBase[key] && field in this.draftBase[key] ? this.draftBase[key][field] : this.base?.[key]?.[field];
    }
    return key in this.draftBase ? this.draftBase[key] : this.base?.[key];
  }

  // Does `value` (a newer server copy) change anything we have unsaved edits for?
  clashesWith(value) {
    return Object.entries(this.draft).some(([key, edited]) => {
      if (key !== this.nested) return !same(value[key], this.startOf(key));
      return Object.keys(edited).some((field) => !same(value[key]?.[field], this.startOf(key, field)));
    });
  }

  // The refused value's message: a nested sub-key (a card field) or a top-level key.
  fieldError(key) {
    return this.invalid.get(this.nested ? `${this.nested}.${key}` : key) || "";
  }

  // An error key from a 422 that points inside the nested value: the sub-key it
  // belongs to ("fields.status" -> "status"; "data.letter_maps.glyph.3.seq" ->
  // "letter_maps", the unit that is sent and set aside).
  nestedKey(errorKey) {
    const prefix = `${this.nested}.`;
    return this.nested && errorKey.startsWith(prefix) ? errorKey.slice(prefix.length).split(".")[0] : null;
  }

  // Errors whose value was edited again: that value goes out with the next save.
  clearInvalid(matches) {
    for (const key of [...this.invalid.keys()]) if (matches(key)) this.invalid.delete(key);
  }

  // Refused values under a prefix, by error key ("data.letter_maps.glyph.").
  errorsUnder(prefix) {
    return [...this.invalid].filter(([key]) => key.startsWith(prefix));
  }

  // The draft minus values the server has already refused.
  sendable() {
    const payload = clone(this.draft);
    const n = this.nested;
    for (const key of this.invalid.keys()) {
      const sub = this.nestedKey(key);
      if (sub !== null) {
        if (payload[n]) delete payload[n][sub];
      } else {
        delete payload[key];
      }
    }
    if (n && payload[n] && !Object.keys(payload[n]).length) delete payload[n];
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
    this.inflight = api.patch(this.adapter.url(this.store, this.id, this), { base_revision: baseRevision, ...sent })
      .then((value) => this.saved(value, sent))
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

  saved(result, sent) {
    // Keep anything typed while the request was in flight.
    for (const [key, value] of Object.entries(sent)) {
      if (key === this.nested) {
        for (const [field, fieldValue] of Object.entries(value)) {
          if (same(this.draft[key]?.[field], fieldValue)) delete this.draft[key][field];
        }
        if (this.draft[key] && !Object.keys(this.draft[key]).length) delete this.draft[key];
      } else if (same(this.draft[key], value)) {
        delete this.draft[key];
      }
    }
    // A newer copy may already have arrived (an upload or link change that
    // landed after this save on the server); never step back to an older one.
    if (!this.base || result.revision >= this.base.revision) this.base = result;
    this.resetDraftBase(result);
    this.recoveredFrom = null;
    this.retries = 0;
    this.persistDraft();
    this.adapter.publish(this.store, this.base, this);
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
    const server = error.status === 409 ? error.detail?.[this.adapter.conflictKey || this.adapter.noun] : null;
    if (server) {
      if (this.alreadyThere(sent, server)) {
        // The server already holds exactly what we sent (another window restored
        // and saved the same draft, or a retry landed): nothing to resolve.
        this.saved(server, sent);
      } else if (this.untouchedElsewhere(sent, server)) {
        // Someone saved other parts of it; ours can go on top of theirs.
        this.base = server;
        this.adapter.publish(this.store, server, this);
        this.emitChange("server");
        this.setStatus("dirty");
        this.schedule(0);
      } else {
        this.conflict = server;
        this.setStatus("conflict", this.changedElsewhere);
      }
      return;
    }
    if (error.status === 404) {
      this.setStatus("error", `This ${this.adapter.noun} no longer exists. Copy any text you want to keep.`);
      return;
    }
    if (error.status === 422) {
      // Set aside each refused value we can pin to something we sent, and save the rest.
      const errors = error.detail?.errors || {};
      let pinned = 0;
      for (const [key, message] of Object.entries(errors)) {
        const sub = this.nestedKey(key);
        const sentIt = sub !== null ? sent[this.nested] && sub in sent[this.nested] : key in sent;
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

  // True if the server's copy already has every value we sent.
  alreadyThere(sent, server) {
    return Object.entries(sent).every(([key, value]) => {
      if (key !== this.nested) return same(server[key], value);
      return Object.entries(value).every(([field, fieldValue]) => same(server[key]?.[field], fieldValue));
    });
  }

  // True if the server's copy still has the values our edit started from for every
  // key we're changing, i.e. the other save touched different things.
  untouchedElsewhere(sent, server) {
    if (this.recoveredFrom !== null) return false;  // no snapshot to compare against
    return Object.entries(sent).every(([key, value]) => {
      if (key !== this.nested) return same(server[key], this.startOf(key));
      return Object.keys(value).every((field) => same(server[key]?.[field], this.startOf(key, field)));
    });
  }

  // Keep starting values only for keys still unsaved, taken from `value`.
  resetDraftBase(value) {
    const next = {};
    for (const [key, edited] of Object.entries(this.draft)) {
      if (key === this.nested) {
        next[key] = {};
        for (const field of Object.keys(edited)) next[key][field] = clone(value[key]?.[field]);
      } else {
        next[key] = clone(value[key]);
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
    this.adapter.publish(this.store, this.base, this);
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
    this.adapter.publish(this.store, this.base, this);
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
    this.store.removeEventListener(this.adapter.event, this.onStoreNews);
    try {
      localStorage.removeItem(this.storageKey);
    } catch {
      // nothing to clean up
    }
  }
}

// Cards keep their own name: the store and the views know them so.
export class CardSession extends EditSession {
  constructor(store, id) {
    super(store, id, CARD);
  }
}

export class WordSession extends EditSession {
  constructor(store, languageId, id) {
    super(store, id, WORD, { languageId });
  }
}

export class DocSession extends EditSession {
  constructor(store, id) {
    super(store, id, DOC);
  }
}
