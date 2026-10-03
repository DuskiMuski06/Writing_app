// How a stored relation reads, from either card. Mirrors app/relations.py:
// a relation names a world relation type by its id or label ("located-in"), or by
// the type's inverse reading ("child-of"), which points the other way. Anything
// else is a one-off relation, read as written from the card that holds it.

export const DEFAULT_RELATION = "related-to";

// Same as the server's slugify: "Located in" and "located-in" compare equal.
export function relationKey(text) {
  const slug = String(text || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60).replace(/-+$/, "");
  return slug || (String(text || "").trim() ? "untitled" : DEFAULT_RELATION);
}

const plain = (text) => String(text || "").replace(/-/g, " ").split(/\s+/).filter(Boolean).join(" ");

// { type, backwards, known } for a stored relation. `type` is a world type, or a
// stand-in for a one-off relation ({ id, label, inverse: "", symmetric: false }).
export function resolve(types, relation) {
  const key = relationKey(relation);
  for (const type of types) {
    if (key === type.id || key === relationKey(type.label)) return { type, backwards: false, known: true };
  }
  for (const type of types) {
    if (type.inverse && key === relationKey(type.inverse)) return { type, backwards: !type.symmetric, known: true };
  }
  return { type: { id: key, label: plain(relation) || key, inverse: "", symmetric: false }, backwards: false, known: false };
}

// How the relation reads looking out from one of its two cards.
//   side "holder": the card that stores it      (Varn → "located in" → Kalud)
//   side "other":  the card it points at        (Kalud → "contains" → Varn)
// Returns { text, arrow } where `arrow` is "back" when there's no reverse reading,
// so the text has to be read as "<other card> <text> this card".
// `origin` "field" marks a card-reference field, whose relation is the field label.
export function reading(types, relation, side, origin = "link") {
  const { type, backwards, known } = resolve(types, relation);
  const forward = side === "holder" ? !backwards : backwards;
  if (type.symmetric || forward) return { text: type.label, arrow: "" };
  if (type.inverse) return { text: type.inverse, arrow: "" };
  // A field such as "Leader" read from the card it names: "leader of".
  if (origin === "field" && !known) return { text: `${type.label.toLowerCase()} of`, arrow: "" };
  return { text: type.label, arrow: "back" };
}

// Every phrase a user can pick, each with what it means. Inverses come after the
// main names so the list reads in the familiar direction first.
export function readingChoices(types) {
  return [
    ...types.map((type) => ({ text: type.label, type })),
    ...types.filter((type) => type.inverse && !type.symmetric).map((type) => ({ text: type.inverse, type })),
  ];
}
