import shutil
from typing import Any, Iterable

from app.models import Card, FieldKind, Link, World, new_id, utcnow
from app.storage import paths, worlds
from app.storage.atomic import read_json, write_json
from app.storage.worlds import NotFound


def save_card(world_id: str, card: Card) -> Card:
    write_json(paths.card_file(world_id, card.id), card.model_dump(mode="json"))
    return card


def get_card(world_id: str, card_id: str) -> Card:
    data = read_json(paths.card_file(world_id, card_id))
    if data is None:
        raise NotFound(f"card {card_id!r} not found")
    return Card.model_validate(data)


def all_cards(world_id: str) -> list[Card]:
    # The directory listing IS the index. Deriving it on read means there is no
    # second source of truth to drift out of sync with the files.
    directory = paths.cards_dir(world_id)
    if not directory.is_dir():
        return []
    cards: list[Card] = []
    for path in directory.glob("*.json"):
        data = read_json(path)
        if data is not None:
            cards.append(Card.model_validate(data))
    cards.sort(key=lambda c: c.title.lower())
    return cards


def card_index(world_id: str) -> dict[str, str]:
    return {card.id: card.type for card in all_cards(world_id)}


def _matches(card: Card, query: str) -> bool:
    haystack = [card.title, card.description, " ".join(card.tags)]
    haystack.extend(str(value) for value in card.fields.values())
    return query in " ".join(haystack).lower()


def list_cards(
    world_id: str,
    type_id: str | None = None,
    tag: str | None = None,
    query: str | None = None,
) -> list[Card]:
    cards = all_cards(world_id)
    if type_id:
        cards = [c for c in cards if c.type == type_id]
    if tag:
        cards = [c for c in cards if tag in c.tags]
    if query and query.strip():
        needle = query.strip().lower()
        cards = [c for c in cards if _matches(c, needle)]
    return cards


def all_tags(world_id: str) -> list[str]:
    tags: set[str] = set()
    for card in all_cards(world_id):
        tags.update(card.tags)
    return sorted(tags)


def create_card(
    world_id: str,
    type_id: str,
    title: str,
    description: str = "",
    fields: dict[str, Any] | None = None,
    tags: Iterable[str] | None = None,
) -> Card:
    title = title.strip() or "Untitled"
    card = Card(
        id=new_id(title),
        type=type_id,
        title=title,
        description=description.strip(),
        fields=fields or {},
        tags=list(tags or []),
    )
    save_card(world_id, card)
    worlds.touch(world_id)
    return card


def update_card(
    world_id: str,
    card_id: str,
    title: str | None = None,
    description: str | None = None,
    fields: dict[str, Any] | None = None,
    tags: Iterable[str] | None = None,
    type_id: str | None = None,
) -> Card:
    card = get_card(world_id, card_id)
    if title is not None and title.strip():
        card.title = title.strip()
    if description is not None:
        card.description = description.strip()
    if fields is not None:
        card.fields = fields
    if tags is not None:
        card.tags = list(tags)
    if type_id is not None:
        card.type = type_id
    card.updated_at = utcnow()
    save_card(world_id, card)
    worlds.touch(world_id)
    return card


def duplicate_card(world_id: str, card_id: str) -> Card:
    """A full copy under a new id, titled "Copy of …", images included."""
    source = get_card(world_id, card_id)
    now = utcnow()
    title = f"Copy of {source.title}"
    copy = source.model_copy(
        deep=True, update={"id": new_id(title), "title": title, "created_at": now, "updated_at": now}
    )
    images = paths.card_images_dir(world_id, source.id)
    if images.is_dir():
        # Image ids are random, so the copies keep theirs; only the folder differs.
        shutil.copytree(images, paths.card_images_dir(world_id, copy.id))
    save_card(world_id, copy)
    worlds.touch(world_id)
    return copy


def add_link(world_id: str, card_id: str, target_card_id: str, relation: str) -> Card:
    card = get_card(world_id, card_id)
    relation = relation.strip() or "related-to"
    already = any(
        link.target_card_id == target_card_id and link.relation == relation
        for link in card.links
    )
    if not already:
        card.links.append(Link(target_card_id=target_card_id, relation=relation))
        card.updated_at = utcnow()
        save_card(world_id, card)
    return card


def remove_link(world_id: str, card_id: str, target_card_id: str, relation: str) -> Card:
    card = get_card(world_id, card_id)
    card.links = [
        link
        for link in card.links
        if not (link.target_card_id == target_card_id and link.relation == relation)
    ]
    card.updated_at = utcnow()
    return save_card(world_id, card)


def backlinks(world_id: str, card_id: str) -> list[tuple[Card, str]]:
    """Cards pointing at this one, via an explicit link or a card_ref field.

    Links are stored only on the source card, so the reverse direction is derived
    here rather than duplicated on both ends where it could fall out of sync.
    """
    world = worlds.get_world(world_id)
    found: list[tuple[Card, str]] = []

    for card in all_cards(world_id):
        if card.id == card_id:
            continue
        for link in card.links:
            if link.target_card_id == card_id:
                found.append((card, link.relation))
        card_type = world.card_type(card.type)
        if card_type is None:
            continue
        for field in card_type.fields:
            if field.kind is FieldKind.CARD_REF and card.fields.get(field.key) == card_id:
                found.append((card, field.label.lower()))

    return found


def delete_card(world_id: str, card_id: str) -> None:
    path = paths.card_file(world_id, card_id)
    if not path.is_file():
        raise NotFound(f"card {card_id!r} not found")
    path.unlink()
    shutil.rmtree(paths.card_images_dir(world_id, card_id), ignore_errors=True)
    _sweep_references(world_id, card_id)
    worlds.touch(world_id)


def _sweep_references(world_id: str, card_id: str) -> None:
    """Strip references to a deleted card so no dangling pointers survive on disk."""
    world: World = worlds.get_world(world_id)
    for card in all_cards(world_id):
        changed = False

        kept = [link for link in card.links if link.target_card_id != card_id]
        if len(kept) != len(card.links):
            card.links = kept
            changed = True

        card_type = world.card_type(card.type)
        if card_type is not None:
            for field in card_type.fields:
                if field.kind is FieldKind.CARD_REF and card.fields.get(field.key) == card_id:
                    card.fields[field.key] = ""
                    changed = True

        if changed:
            card.updated_at = utcnow()
            save_card(world_id, card)
