"""A read-only, cached view of a world's documents (everything in documents/ that
isn't a card: relation trees, timelines, canvases, languages, saved filters, plans).

Same design as storage/snapshot.py, which explains it at length: the parsed
documents are kept per world, and every call sweeps the folder's modified times
and sizes with os.scandir, re-reading only a file that changed, so a file edited,
added or removed by hand shows on the very next call. The app's own writes go
straight in (docs.save_doc calls note; delete_doc and delete_language call
forget), because a file's time can repeat within the clock's resolution. A trash
or backup restore puts files back without a call here: their times and sizes
differ from what was cached (or the file wasn't cached), so the sweep finds them.

Only `*.json` files directly inside documents/ are looked at; a sub-folder or any
other file (a later job keeps big binary map files elsewhere) is never opened.
A file that doesn't parse, or whose kind isn't known, is skipped as
docs.all_docs skips it; its time and size are remembered so it isn't re-read
on every call.

Locks: one build lock per world (callers wait for a single sweep) and a short
data lock (a save never waits for a sweep). A sweep that began before a save
never puts back what the save replaced. Nothing here takes a doc_lock, and
writes never read from here: every read-modify-write still reads the file
inside doc_lock.

`version(world)` changes whenever any document does. The documents and lists
handed out are shared: callers must never change them.
"""

import os
import threading

from app import doc_kinds
from app.models import Document
from app.storage import paths
from app.storage.atomic import read_json


class _World:
    def __init__(self):
        self.build = threading.Lock()   # one sweep at a time
        self.data = threading.Lock()    # short: guards the fields below
        # doc id -> (stamp, the document; None for a file that's skipped)
        self.entries: dict[str, tuple[tuple[int, int], Document | None]] = {}
        self.version = 0
        self.noted: dict[str, int] = {}  # doc id -> version when the app last wrote or removed it
        self.sorted: tuple[int, list[Document]] | None = None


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


def _parse(data) -> Document | None:
    """What docs.all_docs keeps: a document of a known kind."""
    if isinstance(data, dict) and data.get("kind") in doc_kinds.KINDS:
        return Document.model_validate(data)
    return None


def _sweep(world_id: str) -> _World:
    """Bring the world's entries up to date with its folder."""
    state = _state(world_id)
    directory = paths.documents_dir(world_id)
    with state.build:
        with state.data:
            started = state.version
            known = dict(state.entries)
        seen: set[str] = set()
        updates: dict[str, tuple[tuple[int, int], Document | None] | None] = {}
        if directory.is_dir():
            with os.scandir(directory) as found:
                for entry in found:
                    if not entry.name.endswith(".json") or not entry.is_file():
                        continue
                    doc_id = entry.name[:-5]
                    seen.add(doc_id)
                    stamp = _stamp(entry.stat())
                    cached = known.get(doc_id)
                    if cached and cached[0] == stamp:
                        continue
                    updates[doc_id] = (stamp, _parse(read_json(entry.path)))
        for gone in set(known) - seen:
            updates[gone] = None
        if updates:
            with state.data:
                for doc_id, value in updates.items():
                    if state.noted.get(doc_id, -1) > started:
                        continue  # the app wrote it during this sweep; its copy is newer
                    if value is None:
                        state.entries.pop(doc_id, None)
                    else:
                        state.entries[doc_id] = value
                state.version += 1
    return state


def docs(world_id: str) -> list[Document]:
    """Every document of a known kind, sorted by title like docs.all_docs."""
    state = _sweep(world_id)
    with state.data:
        if state.sorted and state.sorted[0] == state.version:
            return list(state.sorted[1])
        version = state.version
        result = [doc for _, doc in state.entries.values() if doc is not None]
    result.sort(key=lambda d: (d.title.lower(), d.id))  # the same order as docs.all_docs
    with state.data:
        if state.version == version:
            state.sorted = (version, result)
    return list(result)


def get(world_id: str, doc_id: str) -> Document | None:
    """One document, from an up-to-date sweep (None if there's no such document)."""
    state = _sweep(world_id)
    with state.data:
        entry = state.entries.get(doc_id)
    return entry[1] if entry else None


def version(world_id: str) -> int:
    """A number that changes whenever any of the world's documents does, whoever
    changed it (the folder is swept first)."""
    return _sweep(world_id).version


def note(world_id: str, doc_id: str, data: dict) -> None:
    """A document was just written by the app: keep it. `data` is what went into
    the file (the dump save_doc made), which nothing else holds, so the document
    is built from it rather than copied from the caller's: copying a big plan or
    timeline cost 5 to 7 ms on every save, building it from the dump nothing
    measurable."""
    try:
        stamp = _stamp(os.stat(paths.document_file(world_id, doc_id)))
    except OSError:
        stamp = (0, 0)
    document = _parse(data)
    state = _state(world_id)
    with state.data:
        state.version += 1
        state.entries[doc_id] = (stamp, document)
        state.noted[doc_id] = state.version


def forget(world_id: str, doc_id: str) -> None:
    """A document file was just removed by the app."""
    state = _state(world_id)
    with state.data:
        state.version += 1
        state.entries.pop(doc_id, None)
        state.noted[doc_id] = state.version


def reset() -> None:
    """Drop everything (tests point the data folder somewhere new)."""
    with _guard:
        _worlds.clear()
