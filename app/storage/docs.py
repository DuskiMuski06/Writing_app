"""Saved documents other than cards: relation trees, timelines, canvases, languages,
saved filters, story plans and maps.

One JSON file per document in data/worlds/<world>/documents/. Writes follow the
same rules as cards: atomic, one lock per document for read-modify-write, and a
revision that a stale edit is refused against.
"""

import threading
from collections import defaultdict
from contextlib import contextmanager
from typing import Any, Callable

from app import doc_kinds
from app.models import Document, new_id, utcnow
from app.storage import docsnapshot, history, paths, worlds
from app.storage.atomic import read_json, write_json
from app.storage.worlds import NotFound

MAX_TITLE = 120


class InvalidTitle(ValueError):
    pass


class NotDuplicable(ValueError):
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
    path, data = paths.document_file(world_id, doc.id), doc.model_dump(mode="json")
    if doc.kind != "map":  # a map keeps no versions: its picture is in files a version wouldn't hold
        history.before_save(world_id, "document", doc.id, path, data)  # the version being replaced, if it's kept
    write_json(path, data)
    docsnapshot.note(world_id, doc.id, data)  # the read-only snapshot keeps what was written; writes never read it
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
    docs.sort(key=lambda d: (d.title.lower(), d.id))  # ties by id, not by the file system (as docsnapshot.docs)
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


def edit_data(world_id: str, doc_id: str, change: Callable[[dict[str, Any]], Any]) -> tuple[Document, Any]:
    """Change a document's data in place under its lock, then check and save it.

    `change(data)` mutates the dict and may return something for the caller (e.g.
    the id of an entry it added); raising inside it leaves the file untouched.
    """
    with doc_lock(world_id, doc_id):
        doc = get_doc(world_id, doc_id)
        data = dict(doc.data)
        result = change(data)
        doc.data = doc_kinds.clean_data(doc.kind, data)
        doc = save_doc(world_id, doc)
    worlds.touch(world_id)
    return doc, result


def sweep_card(world_id: str, card_id: str) -> list[dict]:
    """A card was deleted: timeline entries about it (or placed at it) keep their
    title but lose the link, canvases drop it, plans take it out of every
    scene, and maps' pins, regions and paths lose the link. Returns what was taken (the trash's fragments), each noted from the
    document as it was just before."""
    from app import plans  # plans builds on doc_kinds, as this module does
    removed: list[dict] = []

    def names(entry):
        return entry.get("card_id") == card_id or entry.get("place_id") == card_id

    def in_overlays(data):
        return any(o.get("card_id") == card_id for o in data.get("overlay_cards", [])) \
            or any(card_id in key.split("|") for key in data.get("overlay_dismissed", []))

    for doc in all_docs(world_id):
        title = doc.title
        if doc.kind == "timeline" and (any(names(e) for e in doc.data.get("entries", [])) or in_overlays(doc.data)):
            def unlink(data, doc_id=doc.id, title=title):
                taken = []
                for e in data["entries"]:
                    for key in ("card_id", "place_id"):
                        if e.get(key) == card_id:
                            taken.append({"type": "timeline_entry", "doc": doc_id, "entry": e["id"], "key": key,
                                          "where": f"The {'card' if key == 'card_id' else 'place'} of entry “{e.get('title', '')}” on “{title}”"})
                for index, o in enumerate(data.get("overlay_cards", [])):
                    if o.get("card_id") == card_id:
                        taken.append({"type": "timeline_overlay", "doc": doc_id, "overlay": o, "index": index,
                                      "where": f"A followed card on “{title}”"})
                for index, key in enumerate(data.get("overlay_dismissed", [])):
                    if card_id in key.split("|"):
                        taken.append({"type": "timeline_dismissal", "doc": doc_id, "key": key, "old_id": card_id, "index": index,
                                      "where": f"A dismissed check on “{title}”"})
                data["entries"] = [
                    {**e, **{key: "" for key in ("card_id", "place_id") if e.get(key) == card_id}} if names(e) else e
                    for e in data["entries"]
                ]
                # Overlays (S5): the card is no longer followed, and its flags' dismissals go.
                data["overlay_cards"] = [o for o in data.get("overlay_cards", []) if o.get("card_id") != card_id]
                data["overlay_dismissed"] = [k for k in data.get("overlay_dismissed", []) if card_id not in k.split("|")]
                return taken

            removed += edit_data(world_id, doc.id, unlink)[1]
        elif doc.kind == "plan" and plans.names_card(doc.data, card_id):
            def scrub(data, doc_id=doc.id, title=title):
                taken = []
                for c_index, chapter in enumerate(data.get("chapters", [])):
                    for s_index, scene in enumerate(chapter.get("scenes", [])):
                        label = f"Scene {c_index + 1}.{s_index + 1} in “{title}”"
                        for role in ("pov", "place"):
                            if scene.get(role) == card_id:
                                taken.append({"type": "scene_role", "doc": doc_id, "scene": scene["id"], "role": role,
                                              "where": f"{label}'s {'point of view' if role == 'pov' else 'place'}"})
                        for index, c in enumerate(scene.get("cards") or []):
                            if c == card_id:
                                taken.append({"type": "scene_present", "doc": doc_id, "scene": scene["id"], "index": index,
                                              "where": f"The cards present in {label}"})
                plans.drop_card(data, card_id)
                return taken

            removed += edit_data(world_id, doc.id, scrub)[1]
        elif doc.kind == "canvas" and any(i.get("card_id") == card_id for i in doc.data.get("items", [])):
            def drop(data, doc_id=doc.id, title=title):
                from app import canvases  # canvases builds on doc_kinds, as this module does
                taken = [{"type": "canvas_item", "doc": doc_id, "item": i, "index": index, "where": f"Its place on the canvas “{title}”"}
                         for index, i in enumerate(data["items"]) if i.get("card_id") == card_id]
                gone = {i["id"]: i for i in data["items"] if i.get("card_id") == card_id}
                # Connectors to it stay, their end let go where the card was (§25).
                data["items"] = [canvases.let_go(i, gone) if canvases.item_type(i) == "connector" else i
                                 for i in data["items"] if i.get("card_id") != card_id]
                return taken

            removed += edit_data(world_id, doc.id, drop)[1]
        elif doc.kind == "map":
            from app.storage import maps as map_store  # maps builds on this module
            removed += map_store.unlink_card(world_id, doc.id, title, card_id)
    return removed


def duplicate_doc(world_id: str, doc_id: str, copy_text: bool = False) -> Document:
    """A copy titled "Copy of …". A plan's chapters' written text (manuscript) is
    copied only when asked (`copy_text`)."""
    source = get_doc(world_id, doc_id)
    if source.kind == "language":
        # Word ids are unique across the world (links name only the id), so a
        # copied language's words would clash with the originals.
        raise NotDuplicable("Languages can't be duplicated.")
    if source.kind == "map":
        raise NotDuplicable("Maps can't be duplicated.")
    title = clean_title(f"Copy of {source.title}")[:MAX_TITLE]
    copy = source.model_copy(deep=True, update={
        "id": new_id(title), "title": title, "created_at": utcnow(), "revision": 0,
    })
    save_doc(world_id, copy)
    if copy_text and source.kind == "plan":
        from app.storage import manuscript  # manuscript builds on this module
        manuscript.copy_plan_text(world_id, source.id, copy.id)
    worlds.touch(world_id)
    return copy


def delete_doc(world_id: str, doc_id: str) -> str:
    """Move the document to the trash; returns the trash entry's name. Nothing
    else names a document in a way a delete has to sweep (a timeline's chosen
    plans, a saved filter used elsewhere: those are kept and flagged as gone)."""
    from app.storage import trash  # trash restores through this module
    path = paths.document_file(world_id, doc_id)
    if not path.is_file():
        raise NotFound(f"document {doc_id!r} not found")
    doc = get_doc(world_id, doc_id)
    if doc.kind == "language":
        from app.storage import lexicon  # lexicon builds on this module
        return lexicon.delete_language(world_id, doc_id)  # its words, files and links in
    with doc_lock(world_id, doc_id):
        entry = trash.open_entry(world_id, "document", doc_id, doc.title, doc_kind=doc.kind)
        entry.move_in(f"documents/{doc_id}.json")
        docsnapshot.forget(world_id, doc_id)
        if doc.kind == "plan":
            entry.move_in(f"manuscript/{doc_id}")  # its chapters' written text goes with it
        if doc.kind == "map":
            entry.move_in(f"maps/{doc_id}")  # its painted cells and overlays go with it
    worlds.touch(world_id)
    return entry.close([])
