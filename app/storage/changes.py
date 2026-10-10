"""How in-memory indexes learn that a world's files changed.

Two signals, because the data folder is meant to be hand-editable (and may sit
in a synced folder):
- `generation(world)` counts the app's own writes. storage/atomic.py bumps it on
  every write_json and write_bytes, so a write is visible to the very next read
  even when a file's time doesn't change within the clock's resolution.
- `stamp(path)` and `folder_stamp(folder)` are cheap stat sweeps (os.scandir
  already carries the size and time on Windows), so files changed outside the
  app are noticed too.

Indexes key their caches on these, together with snapshot.version (cards) and
lexicon.words_version (dictionary words), which sweep their own folders.
"""

import os
import threading
from pathlib import Path

from app.storage import paths

_generations: dict[str, int] = {}
_lock = threading.Lock()


def world_of(path: Path) -> str | None:
    """The world a file under the data folder belongs to."""
    try:
        relative = Path(path).resolve().relative_to(paths.DATA_DIR)
    except (ValueError, OSError):
        return None
    return relative.parts[0] if relative.parts else None


def bump(path: Path) -> None:
    world = world_of(path)
    if world:
        with _lock:
            _generations[world] = _generations.get(world, 0) + 1


def generation(world_id: str) -> int:
    return _generations.get(world_id, 0)


def stamp(path: Path) -> tuple[int, int] | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def folder_stamp(folder: Path, suffix: str = ".json") -> tuple:
    """(name, time, size) of every file in the folder: changes when any file is
    added, removed or rewritten, whoever did it."""
    if not folder.is_dir():
        return ()
    found = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.name.endswith(suffix) and entry.is_file():
                stat = entry.stat()
                found.append((entry.name, stat.st_mtime_ns, stat.st_size))
    found.sort()
    return tuple(found)


def reset() -> None:
    with _lock:
        _generations.clear()
