"""A read-only, cached view of a world's cards, for filters and (later) search.

Reading and validating every card file costs about 0.7 s for 2,000 cards. This
keeps the parsed cards per world and re-reads a file only when its modified time
or size changed, the way storage/lexicon.py indexes words. The app's own writes
go straight in (cards.save_card and delete_card call note/forget), because a
file's time can repeat within the clock's resolution; files changed by hand are
caught by the time and size check.

`version(world)` changes whenever any card does, so derived indexes can be
rebuilt only when needed.

The cards handed out are shared: callers must never change them.
"""

import os
import threading

from app.models import Card
from app.storage import paths
from app.storage.atomic import read_json

_entries: dict[str, dict[str, tuple[tuple[int, int], Card]]] = {}  # world -> card id -> (stamp, card)
_versions: dict[str, int] = {}
_lock = threading.Lock()


def _stamp(stat: os.stat_result) -> tuple[int, int]:
    return stat.st_mtime_ns, stat.st_size


def _bump(world_id: str) -> None:
    _versions[world_id] = _versions.get(world_id, 0) + 1


def cards(world_id: str) -> list[Card]:
    """Every card in the world, sorted by title like cards.all_cards."""
    directory = paths.cards_dir(world_id)
    with _lock:
        known = _entries.setdefault(world_id, {})
        seen: set[str] = set()
        changed = False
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
                    if data is None:
                        known.pop(card_id, None)
                        seen.discard(card_id)
                    else:
                        known[card_id] = (stamp, Card.model_validate(data))
                    changed = True
        for gone in set(known) - seen:
            del known[gone]
            changed = True
        if changed:
            _bump(world_id)
        result = [card for _, card in known.values()]
    result.sort(key=lambda c: c.title.lower())
    return result


def version(world_id: str) -> int:
    """A number that changes whenever any of the world's cards does. Reads the
    folder first, so changes made by hand count too."""
    cards(world_id)
    return _versions.get(world_id, 0)


def note(world_id: str, card: Card) -> None:
    """A card was just written by the app: keep this copy."""
    try:
        stamp = _stamp(os.stat(paths.card_file(world_id, card.id)))
    except OSError:
        stamp = (0, 0)
    with _lock:
        if world_id in _entries:
            _entries[world_id][card.id] = (stamp, card.model_copy(deep=True))
        _bump(world_id)


def forget(world_id: str, card_id: str) -> None:
    with _lock:
        _entries.get(world_id, {}).pop(card_id, None)
        _bump(world_id)


def reset() -> None:
    """Drop everything (tests point the data folder somewhere new)."""
    with _lock:
        _entries.clear()
        _versions.clear()

