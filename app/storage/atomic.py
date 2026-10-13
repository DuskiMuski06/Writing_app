import json
import os
import time
from pathlib import Path
from typing import Any

# Windows refuses to rename over a file another thread has open for reading (a
# request served in the threadpool reading the document being saved), and briefly
# refuses to open one that's being renamed over. Both clear within milliseconds.
_RETRIES = 40
_RETRY_WAIT = 0.005  # s; 40 tries is at most about 0.2 s


def _retrying(action):
    for attempt in range(_RETRIES):
        try:
            return action()
        except PermissionError:
            if attempt == _RETRIES - 1:
                raise
            time.sleep(_RETRY_WAIT)


def read_json(path: Path) -> Any | None:
    def read():
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    try:
        return _retrying(read)
    except FileNotFoundError:
        return None


def write_json(path: Path, data: Any) -> None:
    # Write to a sibling temp file and rename: os.replace is atomic, so a crash
    # mid-write leaves the previous version intact rather than a truncated file.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    _retrying(lambda: os.replace(tmp, path))
    _changed(path)


def _changed(path: Path) -> None:
    # Tell in-memory indexes (search, the card snapshot) that the world changed.
    from app.storage import changes  # imported here: changes needs paths, not the other way round
    changes.bump(path)


def write_bytes(path: Path, data: bytes) -> None:
    """Binary twin of write_json (uploaded fonts and icons): temp file, fsync, rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    _retrying(lambda: os.replace(tmp, path))
    _changed(path)
