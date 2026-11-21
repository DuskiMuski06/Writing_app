// Card references in properties: the twin of app/cardrefs.py. `card_ref` holds one
// card id, `card_refs` a list; both can be type fields or typed custom properties.
// A card listed in a card_refs value is linked exactly as a card_ref target is, and
// a card of a subtype counts as a card of its parent.

export const REF_KINDS = ["card_ref", "card_refs"];

export const isRef = (kind) => REF_KINDS.includes(kind);

// The ids a value names, in order, without blanks or repeats.
export function refIds(kind, value) {
  if (kind === "card_ref") return typeof value === "string" && value ? [value] : [];
  if (kind === "card_refs") {
    if (!Array.isArray(value)) return typeof value === "string" && value ? [value] : [];
    return [...new Set(value.filter((v) => typeof v === "string" && v))];
  }
  return [];
}

// [rowKey, definition, value, custom] for every value with a definition: the
// type's fields the card has a value for, then its custom properties.
export function typedValues(card, type) {
  const out = [];
  for (const field of type?.fields || []) {
    if (Object.prototype.hasOwnProperty.call(card.fields || {}, field.key)) out.push([`f:${field.key}`, field, card.fields[field.key], false]);
  }
  for (const prop of card.custom_properties || []) {
    out.push([`c:${prop.id}`, { key: `c:${prop.id}`, label: prop.label || "Property", kind: prop.kind || "text",
      options: prop.options || [], option_colors: prop.option_colors || {}, ref_types: prop.ref_types || [] }, prop.value, true]);
  }
  return out;
}

// Every card this card's properties name: { row, key, label, target, custom, index }.
export function references(card, type) {
  const found = [];
  for (const [row, def, value, custom] of typedValues(card, type)) {
    if (!isRef(def.kind)) continue;
    refIds(def.kind, value).forEach((target, index) => found.push({ row, key: row.slice(2), label: def.label, target, custom, index }));
  }
  return found;
}

// `types` is the world's card_types list.
export function subtypes(types, typeId) {
  return (types || []).filter((t) => t.parent === typeId).map((t) => t.id);
}

export function expandTypes(types, ids) {
  const wanted = new Set(ids || []);
  for (const t of types || []) if (t.parent && wanted.has(t.parent)) wanted.add(t.id);
  return wanted;
}

export function typeAllowed(types, typeId, refTypes) {
  if (!refTypes?.length || refTypes.includes(typeId)) return true;
  const type = (types || []).find((t) => t.id === typeId);
  return Boolean(type?.parent && refTypes.includes(type.parent));
}
