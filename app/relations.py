"""Relationships between cards, combined from links and card-reference fields.

A relationship is stored once, on the card where it was added: as a `Link` in its
`links`, or as the value of one of its type's card-reference fields. Nothing is
stored on the other end; this module works out how each one reads and points.

A stored relation names a world relation type by its id or label ("located-in"),
or by the type's inverse reading ("child-of" for "parent of"), in which case it
points the other way. Anything else is a one-off relation, read as written and
pointing from the card that holds it.

Edges are canonical: always in the type's forward direction, and for symmetric
types in a fixed order. So "A parent of B" stored on A and "B child of A" stored
on B are the same edge, and only one of them is reported.
"""

from typing import Any

from app import cardrefs, world_calendar
from app.models import Card, RelationType, World, slugify

MAX_LABEL = 60
DEFAULT_RELATION = "related-to"


class InvalidRelationTypes(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__("invalid relation types")
        self.errors = errors


def relation_key(text: str) -> str:
    """The comparable form of a relation: "Located in" and "located-in" match."""
    return slugify(text, max_length=MAX_LABEL) if text.strip() else DEFAULT_RELATION


def resolve(world: World, relation: str) -> tuple[RelationType, bool]:
    """The type a stored relation names, and whether it's stored backwards."""
    key = relation_key(relation)
    for rtype in world.relation_types:
        if key in (rtype.id, relation_key(rtype.label)):
            return rtype, False
    for rtype in world.relation_types:
        if rtype.inverse and key == relation_key(rtype.inverse):
            return rtype, not rtype.symmetric
    label = " ".join(relation.replace("-", " ").split()) or key
    return RelationType(id=key, label=label), False


def stored_form(world: World, relation: str) -> str:
    """How a relation typed by the user is written into a link.

    A type's name becomes its id ("Located in" -> "located-in"), and an inverse
    reading its slug ("Child of" -> "child-of"), so links stay matched to their
    type when its label is renamed later. Anything else is kept as typed.
    """
    key = relation_key(relation)
    for rtype in world.relation_types:
        if key in (rtype.id, relation_key(rtype.label)):
            return rtype.id
        if rtype.inverse and key == relation_key(rtype.inverse):
            return key
    return " ".join(relation.split()) or DEFAULT_RELATION


def usage(world: World, cards: list[Card]) -> dict[str, int]:
    """How many links use each relation type (by type id)."""
    counts: dict[str, int] = {}
    for card in cards:
        for link in card.links:
            rtype, _ = resolve(world, link.relation)
            counts[rtype.id] = counts.get(rtype.id, 0) + 1
    return counts


def canonical(world: World, source: str, target: str, relation: str) -> tuple[RelationType, str, str]:
    """(type, source, target) with the edge turned to point the type's way."""
    rtype, backwards = resolve(world, relation)
    if backwards:
        source, target = target, source
    if rtype.symmetric and target < source:
        source, target = target, source
    return rtype, source, target


def _ref_fields(world: World, card: Card):
    """(ref) for every card this card's properties name (card_ref and card_refs,
    on type fields and typed custom properties)."""
    yield from cardrefs.world_references(world, card)


def graph(world: World, cards: list[Card]) -> dict[str, Any]:
    """Every relationship in the world, as canonical edges, plus the types they use.

    Links come before fields, so when a link and a field say the same thing the
    edge reported is the link (the one that can be edited as a relationship).
    Relationships to cards that no longer exist are left out.
    """
    ids = {card.id for card in cards}
    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    used: dict[str, RelationType] = {}

    def add(owner: Card, other: str, stated: str, **origin: str) -> None:
        if other not in ids or other == owner.id:
            return
        rtype, source, target = canonical(world, owner.id, other, stated)
        key = (rtype.id, source, target)
        if key in seen:
            return
        seen.add(key)
        used.setdefault(rtype.id, rtype)
        edges.append({
            "id": ":".join([origin["origin"], owner.id, origin.get("field") or stated, other]),
            "type": rtype.id,
            "source": source,
            "target": target,
            "owner": owner.id,
            **origin,
        })

    for card in cards:
        for link in card.links:
            add(card, link.target_card_id, link.relation, origin="link", relation=link.relation)
    for card in cards:
        for ref in _ref_fields(world, card):
            add(card, ref.target, ref.label, origin="field", field=ref.row if ref.custom else ref.key)

    registered = {rtype.id for rtype in world.relation_types}
    types = [
        {**rtype.model_dump(mode="json"), "registered": True} for rtype in world.relation_types
    ] + [
        {**rtype.model_dump(mode="json"), "registered": False}
        for rtype in used.values()
        if rtype.id not in registered
    ]
    return {"relation_types": types, "edges": edges}


def find_equivalent(world: World, source: Card, target: Card, relation: str) -> bool:
    """Whether either card already holds a link saying the same thing."""
    wanted = canonical(world, source.id, target.id, relation)
    wanted = (wanted[0].id, wanted[1], wanted[2])
    for owner, other in ((source, target), (target, source)):
        for link in owner.links:
            if link.target_card_id != other.id:
                continue
            rtype, a, b = canonical(world, owner.id, other.id, link.relation)
            if (rtype.id, a, b) == wanted:
                return True
    return False


def clean_relation_types(world: World, raw: list[dict[str, Any]]) -> list[RelationType]:
    """Validate an edited list of relation types; raise InvalidRelationTypes.

    Ids never change once given, so renaming a type's label keeps every link that
    uses it. A new type (no id, or an unknown one) gets its id from its label.
    """
    existing = {rtype.id for rtype in world.relation_types}
    errors: dict[str, str] = {}
    cleaned: list[RelationType] = []
    taken: dict[str, int] = {}  # every comparable name (id, label, inverse) -> row

    for index, item in enumerate(raw):
        where = f"relation_types.{index}"
        label = " ".join(str(item.get("label") or "").split())
        inverse = " ".join(str(item.get("inverse") or "").split())
        symmetric = bool(item.get("symmetric"))
        if symmetric:
            inverse = ""
        if not label:
            errors[f"{where}.label"] = "A relation needs a name."
            continue
        if len(label) > MAX_LABEL or len(inverse) > MAX_LABEL:
            errors[f"{where}.label"] = f"Names can be at most {MAX_LABEL} characters."
            continue
        given = str(item.get("id") or "")
        rtype_id = given if given in existing else relation_key(label)

        names = {rtype_id, relation_key(label)}
        if inverse:
            if relation_key(inverse) in names:
                errors[f"{where}.inverse"] = "The reverse reading must differ from the name."
                continue
            names.add(relation_key(inverse))
        clash = next((n for n in names if n in taken), None)
        if clash is not None:
            field = "inverse" if inverse and clash == relation_key(inverse) else "label"
            errors[f"{where}.{field}"] = (
                f"“{clash.replace('-', ' ')}” is already used by another relation."
            )
            continue
        for name in names:
            taken[name] = index
        cleaned.append(RelationType(id=rtype_id, label=label, inverse=inverse, symmetric=symmetric))

    if errors:
        raise InvalidRelationTypes(errors)
    return cleaned


def date_positions(world: World, cards: list[Card]) -> dict[str, float]:
    """Card id -> the position (years from the start of the world's first era) of
    the card's first World date field with a value that can be placed, in its
    type's field order. Cards without one are left out. The family layout orders
    siblings by it, earliest first."""
    out: dict[str, float] = {}
    for card in cards:
        for _, value in world_calendar.date_fields(world, card):
            at = world_calendar.position(world.calendar, value if isinstance(value, dict) else None)
            if at is not None:
                out[card.id] = at
                break
    return out
