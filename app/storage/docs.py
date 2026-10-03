"""Saved documents other than cards: relation trees now, timelines and canvases later.

One JSON file per document in data/worlds/<world>/documents/. Writes follow the
same rules as cards: atomic, one lock per document for read-modify-write, and a
revision that a stale edit is refused against.
"""

import threading
from collections import defaultdict
from contextlib import contextmanager
from typing import Any

from app import doc_kinds
from app.models import Document, new_id, utcnow
from app.storage import paths, worlds
from app.storage.atomic import read_json, write_json
from app.storage.worlds import NotFound

MAX_TITLE = 120


class InvalidTitle(ValueError):
    pass


class DocumentConflict(Exception):
    """A write was based on an older revision than the one on disk."""

    def __init__(self, current: Document):
        super().__init__(f"document {current.id!r} has changed since the revision being edited")
        self.current = current


_locks: defaultdict[tuple[str, str], threading.Lock] = defaultdict(threading.Lock)
_locks_guard = threading.Lock()


@contextmanager
def doc_lock(world_id: str, doc_id: str):
    with _locks_guard:
        lock = _locks[(world_id, doc_id)]
    with lock:
        yield


def clean_title(title: str) -> str:
    title = " ".join(str(title or "").split())
    if not title:
        raise InvalidTitle("A document needs a name.")
    if len(title) > MAX_TITLE:
        raise InvalidTitle(f"Names can be at most {MAX_TITLE} characters.")
    return title


def save_doc(world_id: str, doc: Document) -> Document:
    doc.revision += 1
    doc.updated_at = utcnow()
    write_json(paths.document_file(world_id, doc.id), doc.model_dump(mode="json"))
    return doc


def get_doc(world_id: str, doc_id: str) -> Document:
    data = read_json(paths.document_file(world_id, doc_id))
    if data is None:
        raise NotFound(f"document {doc_id!r} not found")
    return Document.model_validate(data)


def all_docs(world_id: str) -> list[Document]:
    # Like cards, the directory listing is the index.
    directory = paths.documents_dir(world_id)
    if not directory.is_dir():
        return []
    docs = []
    for path in directory.glob("*.json"):
        data = read_json(path)
        if data is not None and data.get("kind") in doc_kinds.KINDS:
            docs.append(Document.model_validate(data))
    docs.sort(key=lambda d: d.title.lower())
    return docs


def create_doc(world_id: str, kind: str, title: str, data: dict[str, Any], folder_id: str = "") -> Document:
    title = clean_title(title)
    doc = Document(id=new_id(title), kind=kind, title=title, folder_id=folder_id,
                   data=doc_kinds.clean_data(kind, data))
    save_doc(world_id, doc)
    worlds.touch(world_id)
    return doc


def patch_doc(world_id: str, doc_id: str, changes: dict[str, Any], base_revision: int | None = None) -> Document:
    """Apply already-checked changes. `data` merges key by key into the stored data
    and the result is checked against the kind again; other keys replace."""
    with doc_lock(world_id, doc_id):
        doc = get_doc(world_id, doc_id)
        if base_revision is not None and base_revision != doc.revision:
            raise DocumentConflict(doc)
        if "title" in changes:
            doc.title = clean_title(changes["title"])
        if "folder_id" in changes:
            doc.folder_id = changes["folder_id"]
        if "data" in changes:
            doc.data = doc_kinds.clean_data(doc.kind, {**doc.data, **changes["data"]})
        doc = save_doc(world_id, doc)
    worlds.touch(world_id)
    return doc


def duplicate_doc(world_id: str, doc_id: str) -> Document:
    source = get_doc(world_id, doc_id)
    title = clean_title(f"Copy of {source.title}")[:MAX_TITLE]
    copy = source.model_copy(deep=True, update={
        "id": new_id(title), "title": title, "created_at": utcnow(), "revision": 0,
    })
    save_doc(world_id, copy)
    worlds.touch(world_id)
    return copy


def delete_doc(world_id: str, doc_id: str) -> None:
    path = paths.document_file(world_id, doc_id)
    if not path.is_file():
        raise NotFound(f"document {doc_id!r} not found")
    path.unlink()
    worlds.touch(world_id)
