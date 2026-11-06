// The world's languages as script spans need them (expression, §18, P4). The summary list
// says nothing of a language's script, so each language's document is read, once, and again
// when a language changes. Read only: a span never writes to its language.
import { api, urls } from "../api.js";
import { getScript } from "../scripts/index.js";

const perStore = new WeakMap();

class ScriptLanguages {
  constructor(store) {
    this.store = store;
    this.loaded = null;
    this.known = new Map();
    const stale = () => { this.loaded = null; };
    store.addEventListener("documents-refreshed", stale);
    store.addEventListener("documents", stale);
    store.addEventListener("document", (event) => { if (event.detail.doc?.kind === "language") stale(); });
  }

  // Map of language id -> { id, title, data, drawable }.
  all() {
    if (!this.loaded) {
      const docs = [...this.store.documents.values()].filter((doc) => doc.kind === "language");
      const world = urls.world(this.store.worldId);
      this.loaded = Promise.all(docs.map((doc) => api.get(`${world}/documents/${encodeURIComponent(doc.id)}`).catch(() => null))).then((full) => {
        this.known = new Map(full.filter(Boolean).map((doc) => [doc.id, {
          id: doc.id, title: doc.title, data: doc.data,
          drawable: doc.data?.script === "font" ? Boolean(doc.data?.font) : Boolean(getScript(doc.data?.script)),
        }]));
        return this.known;
      });
    }
    return this.loaded;
  }
}

export function languagesOf(store) {
  if (!perStore.has(store)) perStore.set(store, new ScriptLanguages(store));
  return perStore.get(store);
}
