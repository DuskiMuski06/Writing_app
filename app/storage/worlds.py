import shutil
import threading
from contextlib import contextmanager

from app import schema_upgrade
from app.card_types import default_card_types
from app.models import Calendar, CardType, RelationType, StatusLabel, World, WorldSummary, check_style, new_id, utcnow
from app.storage import history, paths
from app.storage.atomic import read_json, write_json


class NotFound(Exception):
    pass


# world.json is rewritten by card saves (touch), type edits and folder edits;
# one lock per world keeps those read-modify-writes from interleaving.
_world_locks: dict[str, threading.RLock] = {}
_guard = threading.Lock()


@contextmanager
def world_lock(world_id: str):
    with _guard:
        lock = _world_locks.setdefault(world_id, threading.RLock())
    with lock:
        yield


def _save(world: World) -> World:
    path, data = paths.world_file(world.id), world.model_dump(mode="json")
    history.before_save(world.id, "world", "world", path, data)  # the version being replaced, if it's kept
    write_json(path, data)
    return world


def get_world(world_id: str) -> World:
    data = read_json(paths.world_file(world_id))
    if data is None:
        raise NotFound(f"world {world_id!r} not found")
    return World.model_validate(data)


def list_worlds() -> list[WorldSummary]:
    root = paths.worlds_dir()
    if not root.is_dir():
        return []

    summaries: list[WorldSummary] = []
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        data = read_json(entry / "world.json")
        if data is None:
            continue
        cards = entry / "cards"
        summaries.append(
            WorldSummary(
                id=data.get("id", entry.name),
                name=data.get("name", entry.name),
                description=data.get("description", ""),
                card_count=len(list(cards.glob("*.json"))) if cards.is_dir() else 0,
                updated_at=data.get("updated_at", ""),
            )
        )

    summaries.sort(key=lambda w: w.updated_at, reverse=True)
    return summaries


def create_world(name: str, description: str = "") -> World:
    name = name.strip() or "Untitled World"
    world = World(
        id=new_id(name),
        name=name,
        description=description.strip(),
        card_types=default_card_types(),
        style=schema_upgrade.NEW_WORLD_STYLE,
    )
    paths.cards_dir(world.id).mkdir(parents=True, exist_ok=True)
    return _save(world)


def update_world(world_id: str, name: str | None = None, description: str | None = None,
                 style: str | None = None, manuscript_language: str | None = None) -> World:
    with world_lock(world_id):
        world = get_world(world_id)
        if name is not None and name.strip():
            world.name = name.strip()
        if description is not None:
            world.description = description.strip()
        if style is not None:
            world.style = check_style(style)
        if manuscript_language is not None:
            world.manuscript_language = manuscript_language.strip()
        world.updated_at = utcnow()
        return _save(world)


def touch(world_id: str) -> None:
    """Bump the world's updated_at so the worlds list reflects card activity."""
    with world_lock(world_id):
        world = get_world(world_id)
        world.updated_at = utcnow()
        _save(world)


def set_card_types(world_id: str, card_types: list[CardType]) -> World:
    with world_lock(world_id):
        world = get_world(world_id)
        world.card_types = card_types
        world.updated_at = utcnow()
        return _save(world)


def edit_templates(world_id: str, change) -> World:
    """`change(templates)` edits the world's templates (spec 14) in place, under the world's lock."""
    with world_lock(world_id):
        world = get_world(world_id)
        change(world.templates)
        world.updated_at = utcnow()
        return _save(world)


def set_relation_types(world_id: str, relation_types: list[RelationType]) -> World:
    # Links name types by id and keep their text if a type is removed, so this
    # never touches cards: a removed type's links read as one-off relations.
    with world_lock(world_id):
        world = get_world(world_id)
        world.relation_types = relation_types
        world.updated_at = utcnow()
        return _save(world)


def set_status_labels(world_id: str, labels: list[StatusLabel]) -> World:
    # Items name labels by id; a deleted label's id is simply not shown.
    with world_lock(world_id):
        world = get_world(world_id)
        world.status_labels = labels
        world.updated_at = utcnow()
        return _save(world)


def set_calendar(world_id: str, calendar: Calendar) -> World:
    # Dates are stored as written and placed through the calendar when read, so
    # nothing else needs rewriting here.
    with world_lock(world_id):
        world = get_world(world_id)
        world.calendar = calendar
        world.updated_at = utcnow()
        return _save(world)


def delete_world(world_id: str) -> str:
    """Move the whole world to the trash (data/trash/); returns the entry's name."""
    directory = paths.world_dir(world_id)
    if not directory.is_dir():
        raise NotFound(f"world {world_id!r} not found")
    from app.storage import trash  # trash builds on this module
    with world_lock(world_id):
        return trash.delete_world(world_id)
