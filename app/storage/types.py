"""Create, edit and delete a world's card types.

Starter and user-made types are stored the same way, in world.json, and nothing else
in the app tells them apart. The rules here exist because cards store their field
values by key and their type by id, so both have to stay stable once cards use them.
"""

import re

from app import cardrefs
from app.models import CardType, FieldDef, FieldKind, slugify
from app.storage import cards, worlds
from app.storage.worlds import NotFound
from app.validation import TONE_KEYS, validate_card_type

# "new" would shadow the /types/new route.
RESERVED_TYPE_IDS = {"new"}

# Stands in for a new type's own id, which doesn't exist until it is saved, so a field
# like Place → "Located in" can point at its own type.
SELF_REF = "__self__"

_CHOICE_KINDS = {FieldKind.SELECT, FieldKind.MULTISELECT}


class InvalidCardType(ValueError):
    def __init__(self, errors: dict[str, str], card_type: CardType):
        super().__init__("; ".join(errors.values()))
        self.errors = errors
        self.card_type = card_type  # normalised draft, for re-rendering the form


class TypeInUse(ValueError):
    pass


def _unique(base: str, taken: set[str], sep: str) -> str:
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}{sep}{n}", n + 1
    return candidate


def _field_key(label: str) -> str:
    return slugify(label).replace("-", "_")


def _clean_list(values: list[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        value = str(value).strip()
        if value and value not in seen:
            seen.append(value)
    return seen


def _normalise(
    world_id: str, draft: CardType, existing: CardType | None, others: list[CardType]
) -> CardType:
    type_id = existing.id if existing else _unique(
        slugify(draft.name), {t.id for t in others} | RESERVED_TYPE_IDS, "-"
    )
    valid_refs = {t.id for t in others} | {type_id}

    old_fields = {f.key: f for f in existing.fields} if existing else {}
    # New keys must not reuse a removed field's key: cards may still hold values under
    # it, which would then be read as the new field (possibly of another kind).
    taken = set(old_fields)
    if existing:
        for card in cards.all_cards(world_id):
            if card.type == existing.id:
                taken.update(card.fields)

    fields: list[FieldDef] = []
    for field in draft.fields:
        old = old_fields.get(field.key)
        if old is not None:
            key, kind = old.key, old.kind  # frozen: see module docstring
        else:
            key = _unique(_field_key(field.label), taken, "_")
            kind = field.kind
            taken.add(key)

        ref_types = [type_id if r == SELF_REF else r for r in field.ref_types]
        fields.append(
            FieldDef(
                key=key,
                label=field.label.strip(),
                kind=kind,
                required=field.required,
                help=field.help.strip(),
                options=_clean_list(field.options) if kind in _CHOICE_KINDS else [],
                option_colors=(
                    {o: c for o, c in field.option_colors.items() if o in field.options and _color_ok(c)}
                    if kind in _CHOICE_KINDS else {}
                ),
                ref_types=(
                    [r for r in _clean_list(ref_types) if r in valid_refs]
                    if cardrefs.is_ref(kind)
                    else []
                ),
            )
        )

    return CardType(
        id=type_id,
        name=draft.name.strip(),
        icon=draft.icon.strip()[:16],   # the longest listed name is 9 ("hourglass"); 16 was the old text box's limit
        tone=draft.tone,
        color=draft.color,
        description=draft.description.strip(),
        fields=fields,
        parent=draft.parent.strip() if draft.parent and draft.parent != type_id else "",
    )


def _color_ok(value: str) -> bool:
    return isinstance(value, str) and (value in TONE_KEYS or bool(re.fullmatch(r"#[0-9a-fA-F]{6}", value)))


def save_card_type(world_id: str, draft: CardType, type_id: str | None = None) -> CardType:
    """Create a type (type_id=None) or replace an existing one with the draft.

    Draft fields whose key matches an existing field update that field; any other
    field is new and gets a fresh key. Existing fields missing from the draft are
    removed from the type, but cards keep their values.
    """
    world = worlds.get_world(world_id)
    existing = None
    if type_id is not None:
        existing = world.card_type(type_id)
        if existing is None:
            raise NotFound(f"card type {type_id!r} not found")

    others = [t for t in world.card_types if existing is None or t.id != existing.id]
    card_type = _normalise(world_id, draft, existing, others)
    errors = validate_card_type(card_type, others)
    if errors:
        raise InvalidCardType(errors, card_type)

    if existing is None:
        types = [*world.card_types, card_type]
    else:
        types = [card_type if t.id == existing.id else t for t in world.card_types]
    worlds.set_card_types(world_id, types)
    return card_type


def cards_per_type(world_id: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for card in cards.all_cards(world_id):
        counts[card.type] = counts.get(card.type, 0) + 1
    return counts


def delete_card_type(world_id: str, type_id: str) -> None:
    world = worlds.get_world(world_id)
    card_type = world.card_type(type_id)
    if card_type is None:
        raise NotFound(f"card type {type_id!r} not found")

    in_use = cards_per_type(world_id).get(type_id, 0)
    if in_use:
        raise TypeInUse(
            f"{card_type.name} is used by {in_use} card{'' if in_use == 1 else 's'}. "
            "Delete or change those cards first."
        )

    remaining = [t for t in world.card_types if t.id != type_id]
    # A reference field limited to the deleted type now accepts any card, rather than
    # being left pointing at a type that no longer exists.
    for other in remaining:
        for field in other.fields:
            if type_id in field.ref_types:
                field.ref_types = [r for r in field.ref_types if r != type_id]
    worlds.set_card_types(world_id, remaining)
