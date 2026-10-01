// One copy of the world's data on the client. Views read from here and listen for
// changes rather than keeping their own copies, so a card shown in two places
// can't drift.
//
// Events (CustomEvent, detail shown):
//   "documents"  {}                       the summary list changed
//   "card"       { id, card, origin }     a card's full data changed
//   "card-removed" { id }
import { api, urls } from "./api.js";
import { CardSession } from "./session.js";

export const docKey = (kind, id) => `${kind}:${id}`;

export class Store extends EventTarget {
  constructor({ world, worlds, documents }) {
    super();
    this.world = world;
    this.worlds = worlds;
    this.documents = new Map();
    this.cards = new Map();       // id -> { card, backlinks }
    this.pending = new Map();     // id -> in-flight load promise
    this.sessions = new Map();    // id -> CardSession (autosave), shared by all views
    this.setDocuments(documents);
  }

  emit(type, detail = {}) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }

  get worldId() {
    return this.world?.id;
  }

  cardType(typeId) {
    return this.world?.card_types.find((t) => t.id === typeId) || null;
  }

  // --- document summaries (sidebar, tabs) ---

  setDocuments(list) {
    this.documents = new Map(list.map((doc) => [docKey(doc.kind, doc.id), doc]));
    this.emit("documents");
  }

  getDoc(kind, id) {
    return this.documents.get(docKey(kind, id)) || null;
  }

  upsertDoc(summary) {
    this.documents.set(docKey(summary.kind, summary.id), summary);
    this.emit("documents");
  }

  async refreshDocuments() {
    this.setDocuments(await api.get(urls.documents(this.worldId)));
  }

  // --- cards ---

  async loadCard(id, { force = false } = {}) {
    if (!force && this.cards.has(id)) return this.cards.get(id);
    if (this.pending.has(id)) return this.pending.get(id);
    const promise = api.get(urls.card(this.worldId, id))
      .then((data) => {
        this.cards.set(id, data);
        return data;
      })
      .finally(() => this.pending.delete(id));
    this.pending.set(id, promise);
    return promise;
  }

  cachedCard(id) {
    return this.cards.get(id)?.card || null;
  }

  session(id) {
    let session = this.sessions.get(id);
    if (!session) {
      session = new CardSession(this, id);
      this.sessions.set(id, session);
    }
    return session;
  }

  // The card's editing session, with its server copy loaded.
  async openSession(id) {
    const session = this.session(id);
    if (!session.base) session.setBase((await this.loadCard(id)).card);
    return session;
  }

  get hasUnsaved() {
    return [...this.sessions.values()].some((session) => session.hasUnsaved);
  }

  flushAll() {
    return Promise.all([...this.sessions.values()].map((session) => session.flush()));
  }

  // A newer version of a card arrived (from a save, or another view).
  setCard(card, origin = null) {
    const entry = this.cards.get(card.id) || { backlinks: [] };
    entry.card = card;
    this.cards.set(card.id, entry);
    const summary = this.getDoc("card", card.id);
    if (summary) {
      this.upsertDoc({
        ...summary,
        title: card.title,
        type: card.type,
        aliases: card.aliases || [],
        updated_at: card.updated_at,
      });
    }
    this.emit("card", { id: card.id, card, origin });
  }

  // Fetch one card again after a change that didn't go through its session
  // (image upload, links), and tell every view.
  async refreshCard(id) {
    const data = await this.loadCard(id, { force: true });
    this.setCard(data.card, "server");
    return data;
  }

  // Fetch every cached card again, e.g. after a change on the server touched several.
  async reloadCachedCards() {
    await Promise.all([...this.cards.keys()].map(async (id) => {
      try {
        const data = await this.loadCard(id, { force: true });
        this.emit("card", { id, card: data.card, origin: "server" });
      } catch {
        // Gone or unreachable: the views showing it report that themselves.
      }
    }));
  }

  removeCard(id) {
    this.sessions.get(id)?.dispose();
    this.sessions.delete(id);
    this.cards.delete(id);
    this.documents.delete(docKey("card", id));
    this.emit("card-removed", { id });
    this.emit("documents");
  }
}
