import shutil
import threading
from collections import defaultdict
from contextlib import contextmanager
from typing import Any, Iterable

from app import cardrefs, cardtext, relations
from app import tags as tag_rules
from app.models import Card, Link, Row, World, new_id, utcnow
from app.storage import docs, history, paths, snapshot, worlds
from app.storage.atomic import read_json, write_json
from app.storage.worlds import NotFound


class RevisionConflict(Exception):
    """A write was based on an older revision than the one on disk."""

    def __init__(self, current: Card):
        super().__init__(f"card {current.id!r} has changed since the revision being edited")
        self.current = current


# One lock per card file, so a read-modify-write can't interleave with another
# write to the same card (two tabs autosaving, an upload landing mid-edit).
_locks: defaultdict[tuple[str, str], threading.Lock] = defaultdict(threading.Lock)
_locks_guard = threading.Lock()


@contextmanager
def card_lock(world_id: str, card_id: str):
    with _locks_guard:
        lock = _locks[(world_id, card_id)]
    with lock:
        yield


def save_card(world_id: str, card: Card, bump: bool = True) -> Card:
    """Write the card atomically. Every real change bumps its revision."""
    if bump:
        card.revision += 1
        card.updated_at = utcnow()
    path, data = paths.card_file(world_id, card.id), card.model_dump(mode="json")
    history.before_save(world_id, "card", card.id, path, data)  # the version being replaced, if it's kept
    write_json(path, data)
    snapshot.note(world_id, card)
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
    # Ties by id, which is the folder's own order on Windows (ids are [a-z0-9-]),
    # so the result doesn't depend on the file system.
    cards.sort(key=lambda c: (c.title.lower(), c.id))
    return cards


def card_index(world_id: str) -> dict[str, str]:
    return {card.id: card.type for card in all_cards(world_id)}


def _matches(card: Card, query: str) -> bool:
    haystack = [card.title, " ".join(card.aliases), " ".join(card.tags)]
    haystack.append(cardtext.card_text(card))
    haystack.extend(str(value) for value in card.fields.values())
    haystack.extend(f"{p.label} {cardtext.value_text(p.kind, p.value)}" for p in card.custom_properties)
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
        key = tag_rules.fold(tag)
        cards = [c for c in cards if any(tag_rules.fold(t) == key for t in c.tags)]
    if query and query.strip():
        needle = query.strip().lower()
        cards = [c for c in cards if _matches(c, needle)]
    return cards


def all_tags(world_id: str) -> list[str]:
    tags: set[str] = set()
    for card in all_cards(world_id):
        tags.update(card.tags)
    return sorted(tags)


def known_tags(world_id: str) -> dict[str, str]:
    """{folded tag: the spelling the world uses most}, for new tags to adopt."""
    return tag_rules.preferred(tag_rules.spelling_counts(card.tags for card in all_cards(world_id)))


def retag(world_id: str, changes: dict[str, str | None]) -> dict[str, Any]:
    """Rename, merge or delete tags across the world, one card at a time.

    Each card is re-read under its lock, so an edit saved meanwhile is kept. A
    card that can't be written is skipped and reported; the changes are by exact
    spelling, so running the same request again finishes the job. `undo` holds
    each changed card's tags before and after, for restore_tags.
    """
    changed: list[Card] = []
    skipped: list[dict[str, str]] = []
    undo: list[dict[str, Any]] = []
    with history.forced("bulk"):
        _retag(world_id, changes, changed, skipped, undo)
    if changed:
        worlds.touch(world_id)
    return {"changed": changed, "skipped": skipped, "undo": undo}


def _retag(world_id: str, changes: dict[str, str | None], changed: list[Card], skipped: list[dict[str, str]],
           undo: list[dict[str, Any]]) -> None:
    for card in all_cards(world_id):
        if not any(tag in changes for tag in card.tags):
            continue
        try:
            with card_lock(world_id, card.id):
                fresh = get_card(world_id, card.id)
                after = tag_rules.retagged(fresh.tags, changes)
                if after == fresh.tags:
                    continue
                before = list(fresh.tags)
                fresh.tags = after
                save_card(world_id, fresh)
        except NotFound:
            continue  # deleted meanwhile: nothing left to change
        except Exception as exc:  # noqa: BLE001 - reported to the user, the rest go on
            skipped.append({"card_id": card.id, "title": card.title, "error": str(exc) or type(exc).__name__})
            continue
        changed.append(fresh)
        undo.append({"card_id": fresh.id, "before": before, "after": after})


def restore_tags(world_id: str, entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Undo a retag: put back `before` on cards whose tags are still `after`."""
    changed: list[Card] = []
    skipped: list[dict[str, str]] = []
    with history.forced("bulk"):
        _restore_tags(world_id, entries, changed, skipped)
    if changed:
        worlds.touch(world_id)
    return {"changed": changed, "skipped": skipped}


def _restore_tags(world_id: str, entries: list[dict[str, Any]], changed: list[Card], skipped: list[dict[str, str]]) -> None:
    for entry in entries:
        card_id = entry["card_id"]
        try:
            with card_lock(world_id, card_id):
                fresh = get_card(world_id, card_id)
                if fresh.tags != entry["after"]:
                    skipped.append({"card_id": card_id, "title": fresh.title, "error": "Its tags changed since."})
                    continue
                fresh.tags = list(entry["before"])
                save_card(world_id, fresh)
        except NotFound:
            continue
        except Exception as exc:  # noqa: BLE001
            skipped.append({"card_id": card_id, "title": card_id, "error": str(exc) or type(exc).__name__})
            continue
        changed.append(fresh)


def create_card(
    world_id: str,
    type_id: str,
    title: str,
    fields: dict[str, Any] | None = None,
    tags: Iterable[str] | None = None,
    body: list[Row] | None = None,
) -> Card:
    title = title.strip() or "Untitled"
    card = Card(
        id=new_id(title),
        type=type_id,
        title=title,
        fields=fields or {},
        tags=list(tags or []),
        body=body or [],
    )
    save_card(world_id, card)
    worlds.touch(world_id)
    return card


def patch_card(
    world_id: str, card_id: str, changes: dict[str, Any], base_revision: int | None = None
) -> Card:
    """Apply already-validated changes to top-level card attributes.

    `fields` merges into the existing values (only the keys given change); every
    other key replaces the attribute. With `base_revision`, the write is refused
    with RevisionConflict if the card has been saved since that revision.
    """
    with card_lock(world_id, card_id):
        card = get_card(world_id, card_id)
        if base_revision is not None and base_revision != card.revision:
            raise RevisionConflict(card)
        data = card.model_dump(mode="json")
        for key, value in changes.items():
            data[key] = {**data["fields"], **value} if key == "fields" else value
        card = save_card(world_id, Card.model_validate(data))
    worlds.touch(world_id)
    return card


def duplicate_card(world_id: str, card_id: str) -> Card:
    """A full copy under a new id, titled "Copy of …", images included."""
    source = get_card(world_id, card_id)
    title = f"Copy of {source.title}"
    copy = source.model_copy(
        deep=True,
        update={"id": new_id(title), "title": title, "created_at": utcnow(), "revision": 0},
    )
    images = paths.card_images_dir(world_id, source.id)
    if images.is_dir():
        # Image ids are random, so the copies keep theirs; only the folder differs.
        shutil.copytree(images, paths.card_images_dir(world_id, copy.id))
    save_card(world_id, copy)
    worlds.touch(world_id)
    return copy


def add_link(world_id: str, card_id: str, target_card_id: str, relation: str) -> Card:
    """Add the link unless either card already says the same thing.

    "Same" covers the reverse reading too: with "A parent-of B" stored, adding
    "B child-of A" (or, for a symmetric type, "B ally-of A") changes nothing.
    """
    world = worlds.get_world(world_id)
    relation = relations.stored_form(world, relation)
    with card_lock(world_id, card_id):
        card = get_card(world_id, card_id)
        target = get_card(world_id, target_card_id)
        if not relations.find_equivalent(world, card, target, relation):
            card.links.append(Link(target_card_id=target_card_id, relation=relation))
            save_card(world_id, card)
    return card


def remove_link(world_id: str, card_id: str, target_card_id: str, relation: str) -> Card:
    with card_lock(world_id, card_id):
        card = get_card(world_id, card_id)
        card.links = [
            link
            for link in card.links
            if not (link.target_card_id == target_card_id and link.relation == relation)
        ]
        return save_card(world_id, card)


def backlinks(world_id: str, card_id: str, cards: list[Card] | None = None) -> list[tuple[Card, str, str]]:
    """Cards pointing at this one: (card, relation, origin "link" or "field").

    `cards` lets a read use the snapshot instead of reading every file; writes
    never pass it.

    Links are stored only on the source card, so the reverse direction is derived
    here rather than duplicated on both ends where it could fall out of sync. For a
    card-reference field the relation is the field's label ("Located in").
    """
    world = worlds.get_world(world_id)
    if cards is not None:
        return [entry for entry in _incoming(world, world_id, cards).get(card_id, []) if entry[0].id != card_id]
    found: list[tuple[Card, str, str]] = []
    for card in all_cards(world_id):
        if card.id == card_id:
            continue
        for link in card.links:
            if link.target_card_id == card_id:
                found.append((card, link.relation, "link"))
        for ref in cardrefs.world_references(world, card):
            if ref.target == card_id:
                found.append((card, ref.label, "field"))
    return found


# The reverse of every link and reference property, for the read path (a snapshot's
# cards). Kept while the snapshot hands out the very same card objects and the
# types' fields are unchanged; the cards are held, so their ids can't be reused.
_incoming_cache: dict[str, tuple[tuple, list[Card], dict[str, list[tuple[Card, str, str]]]]] = {}
# Per card: what it points at, kept while the snapshot hands out the same object
# (a save replaces only the saved card's), so after a save only that card is read
# again and the index is just put back together.
_outgoing_cache: dict[str, tuple[Any, dict[str, tuple[Card, list[tuple[str, str, str]]]]]] = {}
_incoming_lock = threading.Lock()


def _outgoing(world: World, card: Card) -> list[tuple[str, str, str]]:
    """(target, relation or label, origin) for every link and reference, in order."""
    out = [(link.target_card_id, link.relation, "link") for link in card.links]
    out += [(ref.target, ref.label, "field") for ref in cardrefs.world_references(world, card)]
    return out


def _incoming(world: World, world_id: str, cards: list[Card]) -> dict[str, list[tuple[Card, str, str]]]:
    types_key = tuple((t.id, t.parent, tuple((f.key, f.label, f.kind) for f in t.fields)) for t in world.card_types)
    key = (tuple(map(id, cards)), types_key)
    with _incoming_lock:
        cached = _incoming_cache.get(world_id)
        known = _outgoing_cache.get(world_id)
    if cached is not None and cached[0] == key:
        return cached[2]
    per_card = known[1] if known is not None and known[0] == types_key else {}
    fresh: dict[str, tuple[Card, list[tuple[str, str, str]]]] = {}
    index: dict[str, list[tuple[Card, str, str]]] = defaultdict(list)
    for card in cards:  # in the same order, per card links then properties, as a scan gives
        entry = per_card.get(card.id)
        if entry is None or entry[0] is not card:
            entry = (card, _outgoing(world, card))
        fresh[card.id] = entry
        for target, relation, origin in entry[1]:
            index[target].append((card, relation, origin))
    with _incoming_lock:
        _incoming_cache[world_id] = (key, list(cards), index)
        _outgoing_cache[world_id] = (types_key, fresh)
    return index


def delete_card(world_id: str, card_id: str) -> str:
    """Move the card (and its pictures) to the trash, and take it out of other
    cards and documents, recording what was taken so a restore can put it back.
    Returns the trash entry's name."""
    from app.storage import trash  # trash restores through this module
    with card_lock(world_id, card_id):
        card = get_card(world_id, card_id)
        entry = trash.open_entry(world_id, "card", card_id, card.title)
        entry.move_in(f"cards/{card_id}.json")
        entry.move_in(f"images/{card_id}")
    snapshot.forget(world_id, card_id)
    with history.forced("sweep"):
        fragments = _sweep_references(world_id, card_id) + docs.sweep_card(world_id, card_id)
    name = entry.close(fragments)
    worlds.touch(world_id)
    return name


def _strip_reference(world: World, card: Card, card_id: str) -> list[dict]:
    """Take the card out of this card's links and reference properties, in place.
    Returns the properties changed (cardrefs.strip's records); a link taken out
    adds {"link": True}, so the result is empty only when nothing changed."""
    taken: list[dict] = []
    kept = [link for link in card.links if link.target_card_id != card_id]
    if len(kept) != len(card.links):
        card.links = kept
        taken.append({"link": True})
    return taken + cardrefs.strip(card, world.card_type(card.type), card_id)


def _sweep_references(world_id: str, card_id: str) -> list[dict]:
    """Strip references to a deleted card so no dangling pointers survive on disk.
    Returns what was taken (the trash's fragments)."""
    world: World = worlds.get_world(world_id)
    removed: list[dict] = []
    for card in all_cards(world_id):
        if not _strip_reference(world, card.model_copy(deep=True), card_id):
            continue
        # Re-read under the lock so an edit saved in between isn't overwritten.
        with card_lock(world_id, card.id):
            fresh = get_card(world_id, card.id)
            before = fresh.model_copy(deep=True)
            taken = _strip_reference(world, fresh, card_id)
            if taken:
                save_card(world_id, fresh)
                for link in before.links:
                    if link.target_card_id == card_id:
                        removed.append({"type": "card_link", "holder": fresh.id, "link": link.model_dump(mode="json"),
                                        "where": f"A link on “{fresh.title}”"})
                labels = {r.row: r.label for r in cardrefs.world_references(world, before)}
                for place in taken:
                    if "link" in place:
                        continue
                    row = f"c:{place['custom']}" if "custom" in place else f"f:{place['field']}"
                    removed.append({"type": "card_field", "holder": fresh.id, **place,
                                    "where": f"“{fresh.title}”'s {labels.get(row, row[2:])}"})
    return removed
