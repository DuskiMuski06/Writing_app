"""Card references in properties: the one place that knows `card_ref` (one card) and
`card_refs` (several), on type fields and on typed custom properties, and how
subtypes count as their parent. Every reader (relations, backlinks, filters, search,
export, history, trash, validation) goes through here. Its twin is static/js/cardrefs.js.

A card listed in a `card_refs` value is linked exactly as a `card_ref` target is.
Type fields count only while the type defines them as a reference (a value left
behind by a field since removed or retyped isn't a reference), as before.
"""

from typing import Any, Iterable, NamedTuple

from app.models import Card, CardType, FieldDef, FieldKind, World

REF_KINDS = (FieldKind.CARD_REF, FieldKind.CARD_REFS)


def is_ref(kind: Any) -> bool:
    return kind in REF_KINDS or kind in ("card_ref", "card_refs")


def ids(kind: Any, value: Any) -> list[str]:
    """The card ids a value of this kind names, in order, without blanks or repeats."""
    if kind in (FieldKind.CARD_REF, "card_ref"):
        return [value] if isinstance(value, str) and value else []
    if kind in (FieldKind.CARD_REFS, "card_refs"):
        if not isinstance(value, list):
            return [value] if isinstance(value, str) and value else []
        return list(dict.fromkeys(v for v in value if isinstance(v, str) and v))
    return []


class Ref(NamedTuple):
    row: str      # the property row's key: "f:<field key>" or "c:<custom id>"
    key: str      # the field key, or the custom property's id
    label: str    # the field's or property's label
    target: str   # the card it names
    custom: bool
    index: int    # its place in the value (0 for card_ref)


def typed_values(card: Card, card_type: CardType | None) -> Iterable[tuple[str, FieldDef, Any, bool]]:
    """(row key, definition, value, custom) for every value the card holds that has
    a definition: the type's fields it has a value for, then its custom properties."""
    for field in card_type.fields if card_type else []:
        if field.key in card.fields:
            yield f"f:{field.key}", field, card.fields[field.key], False
    for prop in card.custom_properties:
        yield f"c:{prop.id}", prop.as_field(), prop.value, True


def references(card: Card, card_type: CardType | None) -> list[Ref]:
    """Every card this card's properties name, in property order."""
    found: list[Ref] = []
    for row, definition, value, custom in typed_values(card, card_type):
        if not is_ref(definition.kind):
            continue
        key = row[2:]
        label = definition.label
        for index, target in enumerate(ids(definition.kind, value)):
            found.append(Ref(row, key, label, target, custom, index))
    return found


def world_references(world: World, card: Card) -> list[Ref]:
    return references(card, world.card_type(card.type))


# --- subtypes ---

def subtypes(world: World, type_id: str) -> list[str]:
    return [t.id for t in world.card_types if t.parent == type_id]


def expand_types(world: World, type_ids: Iterable[str]) -> set[str]:
    """The types named plus the subtypes of each (one level). Empty in, empty out:
    callers read an empty `ref_types` as "any type"."""
    wanted = set(type_ids)
    return wanted | {t.id for t in world.card_types if t.parent and t.parent in wanted}


def type_allowed(world: World | None, type_id: str, ref_types: list[str]) -> bool:
    """Whether a card of `type_id` may be named by a reference limited to `ref_types`."""
    if not ref_types:
        return True
    if type_id in ref_types:
        return True
    if world is None:
        return False
    card_type = world.card_type(type_id)
    return bool(card_type and card_type.parent and card_type.parent in ref_types)


def is_of_type(world: World | None, type_id: str, wanted: str) -> bool:
    """A card of a subtype counts as a card of its parent (filters' "is a")."""
    return type_allowed(world, type_id, [wanted])


# --- taking a deleted card out, and putting it back ---

def strip(card: Card, card_type: CardType | None, target: str) -> list[dict[str, Any]]:
    """Take `target` out of every reference the card holds, in place. Returns one
    record per value changed, enough for put_back: {"field": key} for a type field
    ({"custom": id} for a custom property), plus "index" for a card_refs list."""
    taken: list[dict[str, Any]] = []
    for row, definition, value, custom in list(typed_values(card, card_type)):
        if not is_ref(definition.kind) or target not in ids(definition.kind, value):
            continue
        place = {"custom": row[2:]} if custom else {"field": row[2:]}
        if definition.kind is FieldKind.CARD_REF:
            new: Any = ""
        else:
            items = value if isinstance(value, list) else [value]
            place["index"] = items.index(target)
            new = [v for v in items if v != target]
        _set(card, row, new)
        taken.append(place)
    return taken


def _set(card: Card, row: str, value: Any) -> None:
    if row.startswith("f:"):
        card.fields[row[2:]] = value
        return
    for prop in card.custom_properties:
        if prop.id == row[2:]:
            prop.value = value


def _get(card: Card, place: dict[str, Any]) -> tuple[bool, Any, FieldKind | None]:
    """(found, current value, kind) for a record from strip()."""
    if "custom" in place:
        prop = next((p for p in card.custom_properties if p.id == place["custom"]), None)
        return (prop is not None, prop.value if prop else None, prop.kind if prop else None)
    return (True, card.fields.get(place["field"], ""), None)


def put_back(card: Card, card_type: CardType | None, place: dict[str, Any], target: str) -> tuple[bool, str]:
    """Put a reference strip() took back, in place. (done, why not)."""
    found, current, kind = _get(card, place)
    if not found:
        return False, "that property is gone"
    if kind is None and "field" in place:
        definition = card_type.field(place["field"]) if card_type else None
        kind = definition.kind if definition else (FieldKind.CARD_REFS if "index" in place else FieldKind.CARD_REF)
    row = f"c:{place['custom']}" if "custom" in place else f"f:{place['field']}"
    if kind is FieldKind.CARD_REFS:
        items = ids(kind, current)
        if target in items:
            return True, ""
        items.insert(min(int(place.get("index", len(items))), len(items)), target)
        _set(card, row, items)
        return True, ""
    if current == target:
        return True, ""
    if current not in ("", None):
        return False, "it now holds another card, so it was left as it is"
    _set(card, row, target)
    return True, ""
