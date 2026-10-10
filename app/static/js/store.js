// One copy of the world's data on the client. Views read from here and listen for
// changes rather than keeping their own copies, so a card shown in two places
// can't drift.
//
// Events (CustomEvent, detail shown):
//   "documents"  {}                       the summary list changed
//   "card"       { id, card, origin }     a card's full data changed
//   "cards"      { cards, origin }        several cards changed at once (setCards)
//   "card-removed" { id }
//   "world"      { remote }               world info (folders, types) changed
//   "documents-refreshed" { remote }      the list was re-fetched from the server
//   "document"   { doc, origin }          a saved document (relation tree…) changed
//   "doc-removed" { kind, id }            a saved document is gone
//   "lexicon"    { languageId, remote }   a language's words were added or removed
//   "word"       { id, word, origin }     a dictionary word's full data changed
//   "word-removed" { id }                 a word was deleted
// `remote` is true when the news came from another window (see sync.js), so it
// isn't echoed back.
import { api, urls } from "./api.js";
import { CardSession, DocSession, WordSession } from "./session.js";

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
    this.words = new Map();       // word id -> { word, targets, incoming } (GET …/words/{id})
    this.wordPending = new Map(); // word id -> in-flight load promise
    this.wordSessions = new Map(); // word id -> WordSession
    this.docSessions = new Map(); // document id -> DocSession (a language's settings)
    this.flushers = new Set();    // other autosaving views: { flush(), pending }
    this.setDocuments(documents);
  }

  emit(type, detail = {}) {
    // Counts changes to the summaries, so derived lookups (tagrefs.js) know when to rebuild.
    if (type === "documents") this.docStamp = (this.docStamp || 0) + 1;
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

  upsertDoc(summary, { quiet = false } = {}) {
    this.documents.set(docKey(summary.kind, summary.id), summary);
    if (!quiet) this.emit("documents");
  }

  async refreshDocuments({ remote = false } = {}) {
    const before = [...this.documents.values()].filter((doc) => doc.kind !== "card");
    this.setDocuments(await api.get(urls.documents(this.worldId)));
    // Saved documents that went away (deleted here or in another window) close.
    for (const doc of before) {
      if (this.getDoc(doc.kind, doc.id)) continue;
      this.docSessions.get(doc.id)?.dispose();
      this.docSessions.delete(doc.id);
      this.emit("doc-removed", { kind: doc.kind, id: doc.id });
    }
    if (remote) {
      // Another window deleted something we may have open.
      for (const id of [...this.cards.keys()]) {
        if (!this.getDoc("card", id)) this.removeCard(id);
      }
    }
    this.emit("documents-refreshed", { remote });
  }

  async refreshWorld({ remote = false } = {}) {
    this.world = await api.get(`${urls.world(this.worldId)}/workspace`);
    this.emit("world", { remote });
  }

  folders() {
    return [...(this.world?.folders || [])].sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));
  }

  // File a card in a folder ("" for none). Goes through the card's editing session
  // when it's open, so the move joins its other unsaved edits in order.
  async moveCard(id, folderId) {
    const summary = this.getDoc("card", id);
    if (!summary || summary.folder_id === folderId) return;
    this.upsertDoc({ ...summary, folder_id: folderId });  // show it moved straight away
    const session = this.sessions.get(id);
    if (session?.base) {
      session.edit("folder_id", folderId, "move", { immediate: true });
      return;
    }
    try {
      this.setCard(await api.patch(urls.card(this.worldId, id), { folder_id: folderId }), "server");
    } catch (error) {
      this.upsertDoc(summary);
      throw error;
    }
  }

  // File any document in a folder ("" for none). Cards go through moveCard (their
  // editing session); other documents are patched directly.
  async moveDoc(kind, id, folderId) {
    if (kind === "card") return this.moveCard(id, folderId);
    const summary = this.getDoc(kind, id);
    if (!summary || summary.folder_id === folderId) return;
    this.upsertDoc({ ...summary, folder_id: folderId });
    try {
      const doc = await api.patch(`${urls.world(this.worldId)}/documents/${encodeURIComponent(id)}`, { folder_id: folderId });
      this.upsertDoc({ ...summary, folder_id: doc.folder_id, updated_at: doc.updated_at });
      this.emit("documents-refreshed", { remote: false });  // tells other windows to re-fetch
    } catch (error) {
      this.upsertDoc(summary);
      throw error;
    }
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

  allSessions() {
    return [...this.sessions.values(), ...this.wordSessions.values(), ...this.docSessions.values()];
  }

  get hasUnsaved() {
    return this.allSessions().some((session) => session.hasUnsaved)
      || [...this.flushers].some((flusher) => flusher.pending);
  }

  flushAll() {
    return Promise.all([...this.allSessions(), ...this.flushers].map((saver) => saver.flush()));
  }

  // --- saved documents edited through a session (a language's settings) ---

  async openDocSession(id) {
    let session = this.docSessions.get(id);
    if (!session) {
      session = new DocSession(this, id);
      this.docSessions.set(id, session);
    }
    if (!session.base) session.setBase(await api.get(`${urls.world(this.worldId)}/documents/${encodeURIComponent(id)}`));
    return session;
  }

  // --- dictionary words ---

  async loadWord(languageId, id, { force = false } = {}) {
    if (!force && this.words.has(id)) return this.words.get(id);
    if (this.wordPending.has(id)) return this.wordPending.get(id);
    const promise = api.get(`${urls.words(this.worldId, languageId)}/${encodeURIComponent(id)}`)
      .then((data) => {
        this.words.set(id, data);
        return data;
      })
      .finally(() => this.wordPending.delete(id));
    this.wordPending.set(id, promise);
    return promise;
  }

  // A newer version of a word arrived (a save, a link change, another window).
  // Uncached words are announced too: word lists show their spelling and meaning.
  setWord(word, origin = null) {
    const entry = this.words.get(word.id);
    if (entry && word.revision >= entry.word.revision) entry.word = word;
    this.emit("word", { id: word.id, word, origin });
  }

  // Fetch a word again (its links or the links pointing at it changed) and tell
  // every view.
  async refreshWord(languageId, id) {
    const data = await this.loadWord(languageId, id, { force: true });
    this.setWord(data.word, "server");
    return data;
  }

  wordSession(languageId, id) {
    let session = this.wordSessions.get(id);
    if (!session) {
      session = new WordSession(this, languageId, id);
      this.wordSessions.set(id, session);
    }
    return session;
  }

  async openWordSession(languageId, id) {
    const session = this.wordSession(languageId, id);
    if (!session.base) session.setBase((await this.loadWord(languageId, id)).word);
    return session;
  }

  removeWord(id) {
    this.wordSessions.get(id)?.dispose();
    this.wordSessions.delete(id);
    this.words.delete(id);
    this.emit("word-removed", { id });
  }

  // A saved document (not a card) came back from the server, or from another
  // window. Its sidebar entry and tab titles follow; views showing it decide what
  // to do with the rest (`origin` lets a view skip its own saves).
  setDocument(doc, origin = null) {
    const summary = this.getDoc(doc.kind, doc.id);
    if (summary) this.upsertDoc({ ...summary, title: doc.title, folder_id: doc.folder_id, updated_at: doc.updated_at });
    this.emit("document", { doc, origin });
  }

  // Words were added to or removed from a language (here or in another window).
  // Views showing its word list fetch it again; the sidebar's word count follows
  // the next documents refresh.
  lexiconChanged(languageId, { remote = false } = {}) {
    this.emit("lexicon", { languageId, remote });
  }

  // A newer version of a card arrived (from a save, or another view).
  setCard(card, origin = null) {
    if (this.updateCard(card)) this.emit("documents");
    this.emit("card", { id: card.id, card, origin });
  }

  // Many cards changed at once (the tag manager): the summaries update with one
  // "documents" event, and only cards that are loaded somewhere get a "card"
  // event (their views and editing sessions). Other windows hear one "cards".
  setCards(cards, origin = null) {
    if (!cards.length) return;
    for (const card of cards) this.updateCard(card);
    this.emit("documents");
    for (const card of cards) {
      if (this.cards.has(card.id) || this.sessions.has(card.id)) this.emit("card", { id: card.id, card, origin, batch: true });
    }
    this.emit("cards", { cards, origin });
  }

  updateCard(card) {
    // Only cards already loaded are cached: a cache entry also carries backlinks,
    // which a bare card can't supply.
    const entry = this.cards.get(card.id);
    if (entry && (!entry.card || card.revision >= entry.card.revision)) entry.card = card;
    const summary = this.getDoc("card", card.id);
    if (!summary) return false;
    this.upsertDoc({
      ...summary,
      title: card.title,
      type: card.type,
      aliases: card.aliases || [],
      tags: card.tags || [],
      folder_id: card.folder_id || "",
      visible: card.visible !== false,
      track_mentions: card.track_mentions !== false,
      updated_at: card.updated_at,
    }, { quiet: true });
    return true;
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
