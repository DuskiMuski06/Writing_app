// Keeps other browser windows/tabs of the same world in step.
//
// After a save, the new card goes out on a BroadcastChannel; other windows put it
// in their store, where each card's session decides whether it merges quietly or,
// if it touches something being edited there, raises the usual conflict prompt.
// Document-list and world changes (create, delete, folders) are announced too, and
// the receivers re-fetch. Anything received is marked `remote`/"broadcast" so it
// is never sent back out.

export function startSync(store) {
  if (!("BroadcastChannel" in window) || !store.worldId) return null;
  const channel = new BroadcastChannel(`worldbuilder:${store.worldId}`);
  const post = (message) => {
    try {
      channel.postMessage(message);
    } catch {
      // A closed channel (page unloading) has nobody left to tell.
    }
  };

  store.addEventListener("card", (event) => {
    const { card, origin, batch } = event.detail;
    if (origin !== "broadcast" && card && !batch) post({ type: "card", card });
  });
  store.addEventListener("cards", (event) => {
    const { cards, origin } = event.detail;
    if (origin !== "broadcast") post({ type: "cards", cards });
  });
  store.addEventListener("documents-refreshed", (event) => {
    if (!event.detail.remote) post({ type: "documents" });
  });
  store.addEventListener("world", (event) => {
    if (!event.detail.remote) post({ type: "world" });
  });
  store.addEventListener("word", (event) => {
    const { word, origin } = event.detail;
    if (origin !== "broadcast" && word) post({ type: "word", word });
  });
  store.addEventListener("lexicon", (event) => {
    if (!event.detail.remote) post({ type: "lexicon", languageId: event.detail.languageId });
  });
  store.addEventListener("document", (event) => {
    if (event.detail.origin !== "broadcast" && event.detail.doc) post({ type: "document", doc: event.detail.doc });
  });
  // A chapter's written text saved here: other windows showing it follow, or meet
  // it as a conflict at their next save (manuscript/session.js).
  store.addEventListener("chapter", (event) => {
    const { planId, chapterId, chapter, origin } = event.detail;
    if (origin !== "broadcast" && chapter) post({ type: "chapter", planId, chapterId, chapter });
  });

  channel.addEventListener("message", ({ data }) => {
    if (data?.type === "card" && data.card?.id) {
      if (store.getDoc("card", data.card.id) || store.cards.has(data.card.id)) {
        store.setCard(data.card, "broadcast");
      }
    } else if (data?.type === "cards" && Array.isArray(data.cards)) {
      store.setCards(data.cards.filter((card) => store.getDoc("card", card.id) || store.cards.has(card.id)), "broadcast");
    } else if (data?.type === "documents") {
      store.refreshDocuments({ remote: true }).catch(() => {});
    } else if (data?.type === "document" && data.doc?.id) {
      if (store.getDoc(data.doc.kind, data.doc.id)) store.setDocument(data.doc, "broadcast");
    } else if (data?.type === "chapter" && data.chapter && data.planId && data.chapterId) {
      store.emit("chapter", { planId: data.planId, chapterId: data.chapterId, chapter: data.chapter, origin: "broadcast" });
    } else if (data?.type === "word" && data.word?.id) {
      store.setWord(data.word, "broadcast");
    } else if (data?.type === "lexicon" && data.languageId) {
      store.lexiconChanged(data.languageId, { remote: true });
    } else if (data?.type === "world") {
      store.refreshWorld({ remote: true }).catch(() => {});
    } else if (data?.type === "world-restored") {
      store.emit("world-restored", {});  // the whole world was replaced from a backup (restore.js)
    }
  });

  return channel;
}
