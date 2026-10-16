import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

# Windows refuses to rename over a file that someone else has open (a request in
# the threadpool reading the document being saved, OneDrive syncing it, antivirus
# scanning it) and briefly refuses to open one that's being renamed over. Those
# clear within milliseconds, so such a refusal is retried, for at most about a
# second in all; after that it is an error and nothing on disk has changed.
_RETRY_BUDGET = 1.0  # s, in all
_RETRY_WAITS = (0.005, 0.01, 0.02, 0.05)  # then 0.05 s until the budget is spent


def _retrying(action):
    deadline = time.monotonic() + _RETRY_BUDGET
    attempt = 0
    while True:
        try:
            return action()
        except PermissionError:
            wait = _RETRY_WAITS[min(attempt, len(_RETRY_WAITS) - 1)]
            if time.monotonic() + wait > deadline:
                raise
            time.sleep(wait)
            attempt += 1


# Within this process, writers of one file take turns and readers wait for them:
# two saves of the same path land one after the other, whole, and no read here
# holds a file open while it is replaced (Windows would refuse the replace, and
# reads in a row could refuse it for longer than the retry allows). Reads of a
# file run side by side, but a waiting writer stops new reads from starting, so
# writers can't be starved. Files don't wait on each other; holders outside the
# app (OneDrive, antivirus) are what the retry is for.
class _PathLock:
    def __init__(self):
        self.turn = threading.Condition()
        self.readers = 0
        self.writing = False
        self.waiting = 0  # writers queued

    @contextmanager
    def reading(self):
        with self.turn:
            while self.writing or self.waiting:
                self.turn.wait()
            self.readers += 1
        try:
            yield
        finally:
            with self.turn:
                self.readers -= 1
                if not self.readers:
                    self.turn.notify_all()

    @contextmanager
    def writing_turn(self):
        with self.turn:
            self.waiting += 1
            while self.writing or self.readers:
                self.turn.wait()
            self.waiting -= 1
            self.writing = True
        try:
            yield
        finally:
            with self.turn:
                self.writing = False
                self.turn.notify_all()


_locks: dict[str, _PathLock] = {}
_locks_guard = threading.Lock()


def _lock_for(path: Path) -> _PathLock:
    key = os.path.normcase(os.path.abspath(path))
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = _locks[key] = _PathLock()
        return lock


def read_json(path: Path) -> Any | None:
    def read():
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    try:
        with _lock_for(path).reading():
            return _retrying(read)
    except FileNotFoundError:
        return None


def read_bytes(path: Path) -> bytes:
    """A whole file's bytes, read under its reading turn and the bounded retry,
    so a copy never catches one of the app's writes half-way (backups). Raises
    FileNotFoundError, or PermissionError when something outside the app still
    holds the file after the retry."""
    def read():
        with open(path, "rb") as handle:
            return handle.read()

    with _lock_for(path).reading():
        return _retrying(read)


class WorldGone(FileNotFoundError):
    """A save into a world whose folder is gone (the world was deleted meanwhile)."""


def _make_folders(folder: Path) -> None:
    """The folders a file goes in. Inside the worlds folder, a world's own folder
    is never made here (create_world makes it): a save racing the world's delete
    fails, rather than bringing back a folder holding part of a world."""
    if folder.is_dir():
        return
    from app.storage import paths  # paths builds on nothing here; imported late like changes
    root = paths.worlds_dir()
    try:
        parts = folder.relative_to(root).parts
    except ValueError:
        parts = ()
    if not parts:
        folder.mkdir(parents=True, exist_ok=True)
        return
    current = root / parts[0]
    if not current.is_dir():
        raise WorldGone(f"The world {parts[0]!r} isn't there any more; it may have been deleted.")
    for part in parts[1:]:
        current = current / part
        try:
            current.mkdir()  # fails if the world went meanwhile: never made again
        except FileExistsError:
            pass


def _write(path: Path, mode: str, fill, encoding: str | None = None) -> None:
    # Write to a sibling temp file and rename: os.replace is atomic, so a crash
    # mid-write leaves the previous version intact rather than a truncated file.
    # The temp name is unique per write, and removed if anything fails before the
    # rename, so a failed save leaves the folder as it was.
    _make_folders(path.parent)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:12]}.tmp")
    with _lock_for(path).writing_turn():
        try:
            with open(tmp, mode, encoding=encoding) as handle:
                fill(handle)
                handle.flush()
                os.fsync(handle.fileno())
            _retrying(lambda: os.replace(tmp, path))
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
    _changed(path)


def write_json(path: Path, data: Any) -> None:
    _write(path, "w", lambda handle: json.dump(data, handle, indent=2, ensure_ascii=False), "utf-8")


def _changed(path: Path) -> None:
    # Tell in-memory indexes (search, the card snapshot) that the world changed.
    from app.storage import changes  # imported here: changes needs paths, not the other way round
    changes.bump(path)


def write_staged(files: dict[Path, bytes]) -> None:
    """New files in a folder nothing reads yet (a restore's staging folder): each
    written straight to its place and flushed to disk, its folder made once. No
    temp file, rename or change tracking, as nothing live is touched until the
    folder itself is renamed into place. A file already there is an error, never
    overwritten; one that fails part-way is removed before trying again."""
    made: set[Path] = set()
    for path, data in files.items():
        if path.parent not in made:
            _make_folders(path.parent)
            made.add(path.parent)

        def write(path=path, data=data):
            handle = open(path, "xb")  # refused if it's there: nothing is created, so nothing to remove
            try:
                with handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
            except BaseException:
                try:
                    path.unlink()  # only the file this call created
                except OSError:
                    pass
                raise
        _retrying(write)


def write_bytes(path: Path, data: bytes) -> None:
    """Binary twin of write_json (uploaded fonts and icons): temp file, fsync, rename."""
    _write(path, "wb", lambda handle: handle.write(data))
