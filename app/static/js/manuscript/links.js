// Explicit links in a chapter's text (manuscript, M3): what a [[link]] says and
// what it points at. The same rules as app/manuscript_links.py, checked against
// it by tests/test_manuscript_links.py on one table of cases (run under Node).
// Pure: no DOM, so it runs in Node too.
//
// Forms (the text is never changed by reading it):
//   [[Name]]                a card (title or alias) or a chapter of this plan (title)
//   [[Name|shown text]]     the same, read as "shown text"
//   [[card:Name]]           only cards;  [[chapter:Name]] only this plan's chapters
//   [[card:@id|shown]]      a card by id; [[chapter:@id|shown]] a chapter by id
//   [[#tag]]                a tag on the world's cards
// The prefixes ignore case ("Card:" works). Inside the brackets: 1 to MAX_INNER
// characters, no brackets and no line break; the first "|" starts the shown text.
//
// Resolution, as mentions and tags compare names (nameKey: trimmed, inner spaces
// collapsed, case and accents ignored): a card's title beats its aliases; a card
// and a chapter both matching, or several of either, is "ambiguous"; nothing is
// "missing". Explicit links reach every card, "Find mentions" on or off.
import { nameKey } from "../tagrefs.js";

export const MAX_INNER = 200;
export const LINK_SOURCE = `\\[\\[([^\\[\\]\\n]{1,${MAX_INNER}})\\]\\]`;
const PREFIX = /^(card|chapter):/i;
// Whitespace as trim() sees it, spelled out so Python can use exactly the same class.
const TRIM = /^[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+|[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+$/gu;
const trim = (text) => text.replace(TRIM, "");

/** What one link's inner text says: { kind: "any"|"card"|"chapter"|"tag", name, id, shown } or null. */
export function parseInner(inner) {
  const bar = inner.indexOf("|");
  let target = trim(bar < 0 ? inner : inner.slice(0, bar));
  const shown = bar < 0 ? "" : trim(inner.slice(bar + 1));
  let kind = "any";
  if (target.startsWith("#")) {
    const name = trim(target.slice(1));
    return name ? { kind: "tag", name, id: "", shown } : null;
  }
  const prefix = target.match(PREFIX);
  if (prefix) {
    kind = prefix[1].toLowerCase();
    target = trim(target.slice(prefix[0].length));
  }
  if (kind !== "any" && target.startsWith("@")) {
    const id = trim(target.slice(1));
    return id ? { kind, name: "", id, shown } : null;
  }
  return target ? { kind, name: target, id: "", shown } : null;
}

/** Every link in a text, in order: [{ start, end, raw, kind, name, id, shown }] (UTF-16 offsets). */
export function parseLinks(text) {
  const out = [];
  const pattern = new RegExp(LINK_SOURCE, "g");
  let match;
  while ((match = pattern.exec(text))) {
    const link = parseInner(match[1]);
    if (link) out.push({ start: match.index, end: match.index + match[0].length, raw: match[0], ...link });
  }
  return out;
}

const push = (map, key, value) => {
  if (!key) return;
  if (!map.has(key)) map.set(key, []);
  if (!map.get(key).includes(value)) map.get(key).push(value);
};
const byId = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

export class LinkResolver {
  // cards: [{ id, title, aliases }]; chapters: [{ id, title }] in plan order; tags: [spelling].
  constructor({ cards = [], chapters = [], tags = [] } = {}) {
    this.cards = new Map(cards.map((card) => [card.id, card]));
    this.chapters = new Map(chapters.map((chapter) => [chapter.id, chapter]));
    this.order = chapters.map((chapter) => chapter.id);
    this.titles = new Map();
    this.aliases = new Map();
    this.chapterTitles = new Map();
    this.tags = new Map();  // key -> the first spelling given
    for (const card of cards) {
      push(this.titles, nameKey(card.title), card.id);
      for (const alias of card.aliases || []) push(this.aliases, nameKey(alias), card.id);
    }
    for (const chapter of chapters) push(this.chapterTitles, nameKey(chapter.title), chapter.id);
    for (const tag of tags) {
      const key = nameKey(tag);
      if (key && !this.tags.has(key)) this.tags.set(key, tag);
    }
  }

  cardsNamed(name) {
    const key = nameKey(name);
    const byTitle = this.titles.get(key) || [];
    return [...(byTitle.length ? byTitle : this.aliases.get(key) || [])].sort(byId);
  }

  chaptersNamed(name) {
    const ids = this.chapterTitles.get(nameKey(name)) || [];
    return this.order.filter((id) => ids.includes(id));
  }

  /** { state: "ok"|"missing"|"ambiguous", targets: [{ kind: "card"|"chapter"|"tag", id }] } */
  resolve(link) {
    let targets = [];
    if (link.kind === "tag") {
      const tag = this.tags.get(nameKey(link.name));
      targets = tag ? [{ kind: "tag", id: tag }] : [];
    } else if (link.id) {
      const there = link.kind === "card" ? this.cards.has(link.id) : this.chapters.has(link.id);
      targets = there ? [{ kind: link.kind, id: link.id }] : [];
    } else {
      if (link.kind !== "chapter") targets.push(...this.cardsNamed(link.name).map((id) => ({ kind: "card", id })));
      if (link.kind !== "card") targets.push(...this.chaptersNamed(link.name).map((id) => ({ kind: "chapter", id })));
    }
    const state = targets.length === 1 ? "ok" : targets.length ? "ambiguous" : "missing";
    return { state, targets };
  }

  /** The text a link to this target should say: the shortest form that reaches only it. */
  linkTo(target, typed = "") {
    if (target.kind === "tag") return `[[#${target.id}]]`;
    const reaches = (inner) => {
      const link = parseInner(inner);
      if (!link) return false;
      const { state, targets } = this.resolve(link);
      return state === "ok" && targets[0].kind === target.kind && targets[0].id === target.id;
    };
    const item = target.kind === "card" ? this.cards.get(target.id) : this.chapters.get(target.id);
    const title = String(item?.title || "").trim();
    // The alias that was typed, when it reaches the card by itself.
    const names = typed && target.kind === "card" && nameKey(typed) !== nameKey(title)
      ? (item?.aliases || []).filter((alias) => nameKey(alias) === nameKey(typed)) : [];
    for (const name of [...names, title].filter(Boolean)) {
      if (name.includes("|") || name.includes("]") || name.includes("[") || name.includes("\n")) continue;
      if (reaches(name) && !PREFIX.test(name) && !name.startsWith("#") && !name.startsWith("@")) return `[[${name}]]`;
      if (reaches(`${target.kind}:${name}`) && !name.startsWith("@")) return `[[${target.kind}:${name}]]`;
    }
    const shown = (title || target.label || "").replace(/[[\]|\n]/g, " ").trim();
    return `[[${target.kind}:@${target.id}${shown ? `|${shown}` : ""}]]`;
  }
}

/** The text with each link as words: its shown text, else its name (a tag without
 *  "#"), else `label(kind, id)` for an id form (the id when there's no label). */
export function flatten(text, label = () => "") {
  return String(text).replace(new RegExp(LINK_SOURCE, "g"), (raw, inner) => {
    const link = parseInner(inner);
    if (!link) return raw;
    if (link.shown) return link.shown;
    if (link.name) return link.name;
    return label(link.kind, link.id) || link.id;
  });
}
