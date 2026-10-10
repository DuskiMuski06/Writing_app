// A tag that names a card (tagrefs.js) shows that card's type icon in its tone,
// as a button of its own: "Open card <title>" (Ctrl+click opens beside). A tag
// that names several cards opens a menu to choose one. The rest of the chip
// keeps filtering the sidebar (F1).
import { fold, h, icon, toneStyle, typeIcon } from "./dom.js";
import { openMenu } from "./menu.js";
import { resolverFor } from "./tagrefs.js";
import { cardNames } from "./mentionmarks.js";

function cardsFor(store, tag, sourceId) {
  return resolverFor(store).resolve(tag, sourceId)
    .map((id) => store.getDoc("card", id))
    .filter(Boolean);
}

const typeName = (store, doc) => store.cardType(doc.type)?.name || "Card";

function mark(store, doc, className = "tag-card-mark") {
  const type = store.cardType(doc.type);
  return h("span", { class: className, style: toneStyle(type), "aria-hidden": "true" }, typeIcon(type, "icon small"));
}

// { key, node } for chipEditor's `decorate`, or null for a plain tag. The key
// changes when what the button shows would (title, type, which cards).
export function tagCardButton(ctx, tag, sourceId, { tabindex = null } = {}) {
  const { store } = ctx;
  const cards = cardsFor(store, tag, sourceId);
  if (!cards.length) return null;
  const key = cards.map((doc) => `${doc.id}:${doc.title}:${doc.type}`).join("|");
  if (cards.length === 1) {
    const [doc] = cards;
    // Hovering (or focusing) it shows the card's preview, the one card names in
    // writing show (mentionmarks.js), in place of a plain title tooltip.
    const button = h("button", {
      type: "button", class: "tag-card", style: toneStyle(store.cardType(doc.type)), tabindex,
      "aria-label": `Open card ${doc.title}`, dataset: { cardId: doc.id },
    }, typeIcon(store.cardType(doc.type), "icon small"));
    cardNames.attach(button, [doc.id]);
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      ctx.open("card", doc.id, { beside: event.ctrlKey || event.metaKey, focus: true });
    });
    return { key, node: button };
  }
  const button = h("button", {
    type: "button", class: "tag-card is-ambiguous", tabindex, "aria-haspopup": "menu", "aria-expanded": "false",
    "aria-label": `Open a card named ${tag} (${cards.length} cards)`,
  }, icon("card", "icon small"));
  cardNames.attach(button, cards.map((doc) => doc.id));
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    const choose = cardsFor(store, tag, sourceId);  // fresh, in case something changed
    openMenu(button, [
      { heading: `Cards named “${tag}”` },
      ...choose.map((doc) => ({
        label: doc.title, icon: mark(store, doc, "tone-icon"), hint: typeName(store, doc),
        onSelect: () => ctx.open("card", doc.id, { focus: true }),
      })),
    ], { label: `Cards named ${tag}` });
  });
  return { key, node: button };
}

// The same identification without a control (search results, which are options
// of a listbox and can't hold buttons). Hidden from screen readers: the hit
// itself says the tag.
export function tagCardMark(store, tag, sourceId) {
  const cards = cardsFor(store, tag, sourceId);
  if (cards.length === 1) return mark(store, cards[0]);
  if (cards.length > 1) return h("span", { class: "tag-card-mark", "aria-hidden": "true" }, icon("card", "icon small"));
  return null;
}

// Cards whose title or an alias matches what's being typed, for the tag editor.
// Choosing one adds the card's title exactly as spelled.
export function cardSuggestions(store, typed, current, sourceId, limit = 5) {
  const needle = fold(typed.trim());
  if (!needle) return [];
  const taken = new Set(current.map((t) => fold(t)));
  const starts = [];
  const contains = [];
  for (const doc of store.documents.values()) {
    if (doc.kind !== "card" || doc.id === sourceId || doc.track_mentions === false || taken.has(fold(doc.title))) continue;
    const names = [doc.title, ...(doc.aliases || [])].map(fold);
    if (names.some((name) => name.startsWith(needle))) starts.push(doc);
    else if (names.some((name) => name.includes(needle))) contains.push(doc);
  }
  const byTitle = (a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base" });
  return [...starts.sort(byTitle), ...contains.sort(byTitle)].slice(0, limit).map((doc) => ({
    value: doc.title, exact: true, hint: "card", icon: mark(store, doc, "tag-card-mark"),
    label: `${doc.title}, the ${typeName(store, doc)} card`,
  }));
}
