// Tag rules on the client, mirroring app/tags.py: a tag is trimmed, loses one
// leading "#", has its inner whitespace collapsed and is at most MAX_TAG
// characters. Tags compare by fold() (case and accents ignored), so "Magic",
// "magic" and "Mágic" are spellings of one tag; a new tag takes the spelling the
// world already uses most.
import { fold } from "./dom.js";

export const MAX_TAG = 40;
export const tagKey = (tag) => fold(tag);

export function cleanTag(text) {
  let tag = String(text || "").normalize("NFC").split(/\s+/).filter(Boolean).join(" ");
  if (tag.startsWith("#")) tag = tag.slice(1).trim();
  return tag;
}

// Every tag on the world's cards, variants together, most used first:
// [{ key, tag (most-used spelling), count (cards), spellings: [{ tag, count }] }].
export function tagGroups(store) {
  const spellings = new Map();  // exact spelling -> cards
  const perKey = new Map();     // key -> cards with any spelling
  for (const doc of store.documents.values()) {
    if (doc.kind !== "card" || !doc.tags?.length) continue;
    const keys = new Set();
    for (const tag of new Set(doc.tags)) {
      spellings.set(tag, (spellings.get(tag) || 0) + 1);
      keys.add(tagKey(tag));
    }
    for (const key of keys) perKey.set(key, (perKey.get(key) || 0) + 1);
  }
  const groups = new Map();
  for (const [tag, count] of spellings) {
    const key = tagKey(tag);
    if (!groups.has(key)) groups.set(key, { key, tag, count: perKey.get(key), spellings: [] });
    groups.get(key).spellings.push({ tag, count });
  }
  // Ties go to the first spelling in code-point order, as on the server.
  const byUse = (a, b) => b.count - a.count || (a.tag < b.tag ? -1 : a.tag > b.tag ? 1 : 0);
  for (const group of groups.values()) {
    group.spellings.sort(byUse);
    group.tag = group.spellings[0].tag;
  }
  return [...groups.values()].sort((a, b) => b.count - a.count || a.key.localeCompare(b.key));
}

// The world's spelling for a tag, or the tag as given when it's new.
export function adoptTag(store, tag) {
  const key = tagKey(tag);
  return tagGroups(store).find((group) => group.key === key)?.tag ?? tag;
}

// Suggestions for a tag being typed: tags not already on the card, matching at
// the start of a word first, then anywhere; most used first within each.
export function suggestTags(store, typed, current, limit = 8) {
  const taken = new Set(current.map(tagKey));
  const needle = tagKey(cleanTag(typed));
  const scored = [];
  for (const group of tagGroups(store)) {
    if (taken.has(group.key)) continue;
    let rank = 0;
    if (needle) {
      if (group.key.startsWith(needle)) rank = 0;
      else if (group.key.split(/[\s\-_/]+/).some((word) => word.startsWith(needle))) rank = 1;
      else if (group.key.includes(needle)) rank = 2;
      else continue;
    }
    scored.push({ rank, group });
  }
  scored.sort((a, b) => a.rank - b.rank);  // stable: most used first within a rank
  return scored.slice(0, limit).map(({ group }) => ({
    value: group.tag, hint: `${group.count}`, label: `${group.tag}, ${group.count} ${group.count === 1 ? "card" : "cards"}`,
  }));
}
