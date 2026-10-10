"""A read-only, cached view of a world's cards, for filters, search and GETs.

Reading and validating every card file costs about 0.6 s for 2,000 cards. This
keeps the parsed cards per world and re-reads a file only when its modified time
or size changed, the way storage/lexicon.py indexes words. Every call sweeps the
folder's times and sizes (cheap: os.scandir carries them), so a file edited by
hand is noticed on the very next call. The app's own writes also go straight in
(cards.save_card and delete_card call note/forget), because a file's time can
repeat within the clock's resolution.

Locks: one build lock per world, so concurrent callers wait for a single sweep
instead of each reading the folder; and a short data lock, so a save (note)
never waits for a sweep. A sweep that began before a save never puts back what
the save replaced. Nothing here takes a card lock, and writes never read from
here: every read-modify-write still reads the file inside card_lock.

`version(world)` changes whenever any card does, so derived indexes can be
rebuilt only when needed. The cards and lists handed out are shared: callers
must never change them.
"""

import os
import threading

from app.models import Card
from app.storage import paths
from app.storage.atomic import read_json


class _World:
    def __init__(self):
        self.build = threading.Lock()   # one sweep at a time
        self.data = threading.Lock()    # short: guards the fields below
        self.entries: dict[str, tuple[tuple[int, int], Card]] = {}
        self.version = 0
        self.noted: dict[str, int] = {}  # card id -> version when the app last wrote or removed it
        self.sorted: tuple[int, list[Card]] | None = None


_worlds: dict[str, _World] = {}
_guard = threading.Lock()


def _state(world_id: str) -> _World:
    with _guard:
        state = _worlds.get(world_id)
        if state is None:
            state = _worlds[world_id] = _World()
        return state


def _stamp(stat: os.stat_result) -> tuple[int, int]:
    return stat.st_mtime_ns, stat.st_size


def _sweep(world_id: str) -> _World:
    """Bring the world's entries up to date with its folder."""
    state = _state(world_id)
    directory = paths.cards_dir(world_id)
    with state.build:
        with state.data:
            started = state.version
            known = dict(state.entries)
        seen: set[str] = set()
        updates: dict[str, tuple[tuple[int, int], Card] | None] = {}
        if directory.is_dir():
            with os.scandir(directory) as found:
                for entry in found:
                    if not entry.name.endswith(".json") or not entry.is_file():
                        continue
                    card_id = entry.name[:-5]
                    seen.add(card_id)
                    stamp = _stamp(entry.stat())
                    cached = known.get(card_id)
                    if cached and cached[0] == stamp:
                        continue
                    data = read_json(entry.path)
                    updates[card_id] = (stamp, Card.model_validate(data)) if data is not None else None
        for gone in set(known) - seen:
            updates[gone] = None
        if updates:
            with state.data:
                for card_id, value in updates.items():
                    if state.noted.get(card_id, -1) > started:
                        continue  # the app wrote it during this sweep; its copy is newer
                    if value is None:
                        state.entries.pop(card_id, None)
                    else:
                        state.entries[card_id] = value
                state.version += 1
    return state


def cards(world_id: str) -> list[Card]:
    """Every card in the world, sorted by title like cards.all_cards."""
    state = _sweep(world_id)
    with state.data:
        if state.sorted and state.sorted[0] == state.version:
            return list(state.sorted[1])
        version = state.version
        result = [card for _, card in state.entries.values()]
    result.sort(key=lambda c: (c.title.lower(), c.id))  # the same order as cards.all_cards
    with state.data:
        if state.version == version:
            state.sorted = (version, result)
    return list(result)


def get(world_id: str, card_id: str) -> Card | None:
    """One card, from an up-to-date sweep (None if there's no such card)."""
    state = _sweep(world_id)
    with state.data:
        entry = state.entries.get(card_id)
    return entry[1] if entry else None


def version(world_id: str) -> int:
    """A number that changes whenever any of the world's cards does, whoever
    changed it (the folder is swept first)."""
    return _sweep(world_id).version


def note(world_id: str, card: Card) -> None:
    """A card was just written by the app: keep this copy."""
    try:
        stamp = _stamp(os.stat(paths.card_file(world_id, card.id)))
    except OSError:
        stamp = (0, 0)
    state = _state(world_id)
    with state.data:
        state.version += 1
        state.entries[card.id] = (stamp, card.model_copy(deep=True))
        state.noted[card.id] = state.version


def forget(world_id: str, card_id: str) -> None:
    state = _state(world_id)
    with state.data:
        state.version += 1
        state.entries.pop(card_id, None)
        state.noted[card_id] = state.version


def reset() -> None:
    """Drop everything (tests point the data folder somewhere new)."""
    with _guard:
        _worlds.clear()
