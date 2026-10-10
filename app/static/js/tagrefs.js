// Which card a tag refers to: the same rule as app/mentions.py (TagResolver),
// checked against it by tests/test_mentions.py on one table of cases (run under
// Node). Pure: no DOM, so it runs in Node too.
//
// A tag refers to a card when, trimmed, with inner spaces collapsed and case and
// accents ignored, it equals the card's title or one of its aliases, as a whole
// string ("Varn" names "Varn", never "Varn City"). The tag's own card never
// counts. A title match beats an alias match; if several cards still match, the
// tag is ambiguous and refers to all of them (sorted by id). Cards with
// track_mentions off are never named. No minimum length.

// Whitespace as JavaScript's \s sees it, spelled out so Python can use exactly the same class.
const SPACE = /[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+/u;

export function nameKey(text) {
  const collapsed = String(text ?? "").split(SPACE).filter(Boolean).join(" ");
  return collapsed.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

export class TagResolver {
  // cards: [{ id, title, aliases, track_mentions }] (card summaries will do).
  constructor(cards) {
    this.titles = new Map();
    this.aliases = new Map();
    for (const card of cards) {
      if (card.track_mentions === false) continue;
      push(this.titles, nameKey(card.title), card.id);
      for (const alias of card.aliases || []) push(this.aliases, nameKey(alias), card.id);
    }
  }

  // The ids of the cards `tag` refers to, on the card `sourceId`.
  resolve(tag, sourceId = "") {
    const key = nameKey(tag);
    if (!key) return [];
    const byTitle = (this.titles.get(key) || []).filter((id) => id !== sourceId);
    if (byTitle.length) return byTitle.sort(byId);
    return (this.aliases.get(key) || []).filter((id) => id !== sourceId).sort(byId);
  }
}

function push(map, key, id) {
  if (!key) return;
  const ids = map.get(key) || [];
  if (!ids.includes(id)) ids.push(id);
  map.set(key, ids);
}

// Ids compare by UTF-16 code units, which for ids ([a-z0-9-]) is Python's order too.
const byId = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

// One resolver per state of the store's card summaries, rebuilt when they change.
const cache = new WeakMap();
export function resolverFor(store) {
  const stamp = store.docStamp;
  const cached = cache.get(store);
  if (cached && cached.stamp === stamp) return cached.resolver;
  const cards = [...store.documents.values()].filter((doc) => doc.kind === "card");
  const resolver = new TagResolver(cards);
  cache.set(store, { stamp, resolver });
  return resolver;
}
