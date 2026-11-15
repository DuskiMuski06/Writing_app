"""The trash (B3): deleting moves things here instead of removing them.

- **Items** (a card, a document, a language with its words and files, a word, one
  image of a card) go to `<world>/trash/<entry>/`, holding the item's files at their world-relative
  paths (`cards/<id>.json`, `images/<id>/…`, `languages/<id>/…`) and `record.json`.
- **A whole world** goes to `data/trash/<entry>/world/`, with `record.json` beside.
- **Nothing in the trash is live:** every listing reads only the folders it knows
  (cards/, documents/, languages/), backups leave `trash/` out, and `data/trash/`
  is outside the worlds folder.

`record.json`: the kind, id, title, when, the files, and the **fragments**: what
the delete took out of other items (a link on another card, a card-reference
value, a timeline entry's card or place, a followed card or dismissal on a
timeline, a scene's point of view, place or card present, a canvas item, a link
on another word). Restoring moves the files back and re-adds only the fragments
still missing, never over a newer edit (a property that now holds another card
stays as it is), and says which it couldn't. If the item's id has been taken
meanwhile, it comes back as a copy under a new id, and says so.

Entries older than PURGE_DAYS are deleted for good by `purge()` (run with the
automatic backups: at launch and every 6 hours) and logged in
`data/trash/purged.json`, which the Trash view shows.
"""

import json
import logging
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.storage import atomic, changes, paths

log = logging.getLogger("worldbuilder.trash")

FORMAT = 1
PURGE_DAYS = 60
LOG_KEEP = 200
# Restoring and deleting for good take turns, so one entry is never used twice at once.
_lock = threading.RLock()
_ENTRY = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}-(card|doc|word|world|chapter|image)-[a-z0-9][a-z0-9_-]{0,80}$")


class TrashError(Exception):
    status = 422


class TrashNotFound(TrashError):
    status = 404


def world_trash(world_id: str) -> Path:
    return paths.world_dir(world_id) / "trash"


def global_trash() -> Path:
    return paths.worlds_dir().parent / "trash"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _rename(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    atomic._retrying(lambda: os.rename(src, dst))


# --- putting things in ---

class Entry:
    """One thing being moved into the trash. Open it, move its files in, then
    close it with the fragments the delete removed from other items."""

    def __init__(self, folder: Path, root: Path, record: dict):
        self.folder, self.root, self.record = folder, root, record

    @property
    def name(self) -> str:
        return self.folder.name

    def move_in(self, rel: str) -> bool:
        """The file or folder at `rel` (relative to the world) into the entry."""
        source = self.root / rel
        if not source.exists():
            return False
        _rename(source, self.folder / rel)
        self.record["files"].append(rel)
        self._save()
        return True

    def close(self, fragments: list[dict]) -> str:
        self.record["fragments"] = fragments
        self.record["complete"] = True
        self._save()
        return self.name

    def _save(self) -> None:
        atomic.write_json(self.folder / "record.json", self.record)


def open_entry(world_id: str | None, kind: str, item_id: str, title: str, **extra) -> Entry:
    """A new entry in the world's trash (or, for a world, the global one). The
    record is written first, so even an entry a crash stopped half-way says what
    it holds."""
    short = {"card": "card", "document": "doc", "word": "word", "world": "world", "chapter": "chapter", "image": "image"}[kind]
    name = f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}-{short}-{paths.check_id(item_id)}"
    folder = (world_trash(world_id) if world_id else global_trash()) / name
    folder.mkdir(parents=True)
    root = paths.world_dir(world_id) if world_id else paths.worlds_dir()
    record = {"format": FORMAT, "kind": kind, "id": item_id, "title": title, "deleted_at": _now(),
              "files": [], "fragments": [], "complete": False, **extra}
    entry = Entry(folder, root, record)
    entry._save()
    return entry


# --- listing ---

def _read(folder: Path) -> dict | None:
    try:
        record = atomic.read_json(folder / "record.json")
    except (OSError, ValueError):
        record = None
    return record if isinstance(record, dict) else None


def _purge_at(record: dict) -> str:
    try:
        return (datetime.fromisoformat(record["deleted_at"]) + timedelta(days=PURGE_DAYS)).isoformat(timespec="seconds")
    except (KeyError, TypeError, ValueError):
        return ""


def _summary(folder: Path, record: dict | None) -> dict:
    record = record or {}
    return {
        "entry": folder.name, "kind": record.get("kind", ""), "id": record.get("id", ""),
        "title": record.get("title") or "(untitled)", "doc_kind": record.get("doc_kind", ""),
        "language_id": record.get("language_id", ""), "deleted_at": record.get("deleted_at", ""),
        "purge_at": _purge_at(record), "fragments": len(record.get("fragments", [])),
        "words": record.get("words", 0), "complete": bool(record.get("complete")),
        "readable": bool(record), "left": record.get("left", []),
        "card_id": record.get("card_id", ""), "card_title": record.get("card_title", ""),
    }


def list_entries(world_id: str) -> list[dict]:
    folder = world_trash(world_id)
    if not folder.is_dir():
        return []
    out = [_summary(f, _read(f)) for f in folder.iterdir() if f.is_dir() and _ENTRY.match(f.name)]
    out.sort(key=lambda r: r["deleted_at"], reverse=True)
    return out


def list_worlds() -> list[dict]:
    folder = global_trash()
    if not folder.is_dir():
        return []
    out = [_summary(f, _read(f)) for f in folder.iterdir() if f.is_dir() and _ENTRY.match(f.name)]
    out.sort(key=lambda r: r["deleted_at"], reverse=True)
    return out


def _entry(world_id: str | None, name: str) -> tuple[Path, dict]:
    if not _ENTRY.match(name or ""):
        raise TrashNotFound("That isn't in the trash.")
    folder = (world_trash(world_id) if world_id else global_trash()) / name
    record = _read(folder) if folder.is_dir() else None
    if record is None:
        raise TrashNotFound("That isn't in the trash any more.")
    return folder, record


# --- deleting for good ---

def _remove(folder: Path) -> None:
    def gone():
        shutil.rmtree(folder)
    atomic._retrying(gone)


def delete_forever(world_id: str | None, name: str) -> None:
    with _lock:
        folder, record = _entry(world_id, name)
        # Already restored (files left over): its history belongs to the item again.
        owned = [] if record.get("left") else _history_of(folder, record)
        _remove(folder)
        for kind, item_id in owned:
            _forget_history(world_id, kind, item_id)


def empty(world_id: str) -> int:
    count = 0
    with _lock:
        for item in list_entries(world_id):
            delete_forever(world_id, item["entry"])
            count += 1
    return count


def _history_of(folder: Path, record: dict) -> list[tuple[str, str]]:
    """The items whose history goes when this entry is deleted for good: the item,
    and a language's words (read from the entry before it goes). A deleted world's
    history is inside the world, so it goes with it."""
    kind, item_id = record.get("kind"), record.get("id", "")
    if kind == "card":
        return [("card", item_id)]
    if kind == "word":
        return [("word", item_id)]
    if kind == "document":
        words = folder / "languages" / item_id / "words"
        return ([("document", item_id)] + ([("word", p.stem) for p in words.glob("*.json")] if words.is_dir() else [])
                + ([("plan-chapters", item_id)] if record.get("doc_kind") == "plan" else []))
    if kind == "chapter":
        return [("chapter", f"{record.get('plan_id', '')}/{item_id}")]
    return []


def _forget_history(world_id: str | None, kind: str, item_id: str) -> None:
    """Version history (B4) of an item removed for good goes with it."""
    if not world_id:
        return
    from app.storage import history
    try:
        if kind == "plan-chapters":  # a plan's chapters' text history (manuscript)
            history.forget_plan_chapters(world_id, item_id)
        else:
            history.forget(world_id, kind, item_id)
    except (OSError, paths.InvalidId) as error:
        log.warning("Couldn't remove the history of %s %s: %s", kind, item_id, error)


def purge(now: datetime | None = None) -> list[dict]:
    """Delete what's been in the trash longer than PURGE_DAYS, and log it."""
    now = now or datetime.now().astimezone()
    purged = []
    targets: list[tuple[str | None, str, dict]] = []
    root = paths.worlds_dir()
    if root.is_dir():
        for world_dir in root.iterdir():
            if world_dir.is_dir() and (world_dir / "trash").is_dir():
                for item in list_entries(world_dir.name):
                    targets.append((world_dir.name, item["entry"], item))
    for item in list_worlds():
        targets.append((None, item["entry"], item))
    for world_id, name, item in targets:
        try:
            deleted = datetime.fromisoformat(item["deleted_at"])
        except (TypeError, ValueError):
            continue
        if now - deleted <= timedelta(days=PURGE_DAYS):
            continue
        try:
            delete_forever(world_id, name)
        except (TrashError, OSError) as error:
            log.warning("Couldn't purge %s from the trash: %s", name, error)
            continue
        purged.append({"kind": item["kind"], "title": item["title"], "world": world_id or "",
                       "deleted_at": item["deleted_at"], "purged_at": now.isoformat(timespec="seconds")})
    if purged:
        log.info("Purged %d item(s) from the trash after %d days", len(purged), PURGE_DAYS)
        entries = purged_log() + purged
        atomic.write_json(global_trash() / "purged.json", entries[-LOG_KEEP:])
    return purged


def purged_log() -> list[dict]:
    try:
        data = atomic.read_json(global_trash() / "purged.json")
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


# --- restoring ---

def restore(world_id: str, name: str) -> dict:
    """Put an item back. Returns {kind, id, title, as_copy, restored, missed, notes}."""
    with _lock:
        return _restore(world_id, name)


def _not_restored_yet(record: dict) -> None:
    if record.get("left"):
        raise TrashError("It was restored already; only files that couldn't go back are left here. "
                         "Delete it for good when you no longer need them.")


def _finish(folder: Path, record: dict, result: dict) -> None:
    """The entry should now hold only its record. Anything else is named in the
    report and kept here (the entry stays, marked restored), never removed unseen."""
    left = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and p.name != "record.json")
    if not left:
        _remove(folder)
        return
    record["left"] = left
    record["restored_at"] = _now()
    atomic.write_json(folder / "record.json", record)
    result["missed"].append(f"These files couldn't go back and are still in the trash: {', '.join(left)}")


def _restore(world_id: str, name: str) -> dict:
    folder, record = _entry(world_id, name)
    _not_restored_yet(record)
    kind = record.get("kind")
    if kind == "card":
        result = _restore_card(world_id, folder, record)
    elif kind == "document" and record.get("doc_kind") == "language":
        result = _restore_language(world_id, folder, record)
    elif kind == "document":
        result = _restore_doc(world_id, folder, record)
    elif kind == "word":
        result = _restore_word(world_id, folder, record)
    elif kind == "chapter":
        result = _restore_chapter(world_id, folder, record)
    elif kind == "image":
        result = _restore_image(world_id, folder, record)
    else:
        raise TrashError("That can't be restored here.")
    from app.storage import history
    with history.forced("restore"):  # what other items hold now is kept before anything is put back
        restored, missed = _readd(world_id, record.get("fragments", []), result["id"], result.get("word_ids"))
    if not record.get("complete"):
        result["notes"].append("The delete was interrupted part-way, so what it took out of other items isn't known; nothing else was put back.")
    from app.storage import worlds
    worlds.touch(world_id)
    result.update(restored=restored, missed=missed)
    result.pop("word_ids", None)
    _finish(folder, record, result)
    return result


def _take_back(folder: Path, root: Path, rel: str, new_rel: str | None = None) -> None:
    source = folder / rel
    if source.exists():
        _rename(source, root / (new_rel or rel))


def _rewrite(path: Path, **changes_) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(changes_)
    atomic.write_json(path, data)
    return data


def _restore_card(world_id: str, folder: Path, record: dict) -> dict:
    from app.models import Card, new_id
    from app.storage import snapshot
    old = record["id"]
    root = paths.world_dir(world_id)
    card_id, as_copy = old, False
    if paths.card_file(world_id, old).exists():
        as_copy = True
        card_id = new_id(record.get("title") or "card")
        while paths.card_file(world_id, card_id).exists():
            card_id = new_id(record.get("title") or "card")
    _take_back(folder, root, f"cards/{old}.json", f"cards/{card_id}.json")
    _take_back(folder, root, f"images/{old}", f"images/{card_id}")
    path = paths.card_file(world_id, card_id)
    data = _rewrite(path, id=card_id) if as_copy else json.loads(path.read_text(encoding="utf-8"))
    card = Card.model_validate(data)
    if card.folder_id:
        from app.storage import worlds
        if card.folder_id not in {f.id for f in worlds.get_world(world_id).folders}:
            card.folder_id = ""
            atomic.write_json(path, card.model_dump(mode="json"))
    snapshot.note(world_id, card)
    changes.bump(path)
    if as_copy:
        _history_follows(world_id, "card", old, card_id)
    notes = [f"Its id was taken meanwhile, so it came back as a copy under a new id."] if as_copy else []
    return {"kind": "card", "id": card_id, "title": card.title, "as_copy": as_copy, "notes": notes}


def _restore_doc(world_id: str, folder: Path, record: dict) -> dict:
    from app.models import new_id
    old = record["id"]
    root = paths.world_dir(world_id)
    doc_id, as_copy = old, False
    if paths.document_file(world_id, old).exists():
        as_copy = True
        doc_id = new_id(record.get("title") or "document")
        while paths.document_file(world_id, doc_id).exists():
            doc_id = new_id(record.get("title") or "document")
    _take_back(folder, root, f"documents/{old}.json", f"documents/{doc_id}.json")
    path = paths.document_file(world_id, doc_id)
    data = _rewrite(path, id=doc_id) if as_copy else json.loads(path.read_text(encoding="utf-8"))
    changes.bump(path)
    notes = ["Its id was taken meanwhile, so it came back as a copy under a new id."] if as_copy else []
    # A plan's written chapters (manuscript) went with it.
    if (folder / "manuscript" / old).is_dir():
        target = paths.plan_manuscript_dir(world_id, doc_id)
        if target.exists():
            notes.append("Its chapters' text couldn't go back: there's already text under that plan. It's still in the trash.")
        else:
            _take_back(folder, root, f"manuscript/{old}", f"manuscript/{doc_id}")
            if as_copy:
                from app.storage import history, manuscript
                manuscript.retarget_plan(world_id, old, doc_id)
                history.follow_plan_chapters(world_id, old, doc_id, old_in_use=True)
    # A map's painted cells and overlays went with it.
    if (folder / "maps" / old).is_dir():
        if paths.map_dir(world_id, doc_id).exists():
            notes.append("Its painted cells couldn't go back: there are already map files under that id. They're still in the trash.")
        else:
            _take_back(folder, root, f"maps/{old}", f"maps/{doc_id}")
    if as_copy:
        _history_follows(world_id, "document", old, doc_id)
    return {"kind": "document", "doc_kind": data.get("kind", ""), "id": doc_id, "title": data.get("title", ""),
            "as_copy": as_copy, "notes": notes}


def delete_chapter(world_id: str, plan_id: str, chapter_id: str) -> tuple[Any, dict, str, int]:
    """A chapter with written text (manuscript): the text and the chapter (with its
    scenes) go to the trash together, and come back together. The text moves in
    first; if the chapter can't then be taken out of the plan, the text goes back
    and nothing changes. Returns (plan, chapter removed, entry, words)."""
    from app import plans
    from app.storage import docs, manuscript
    from app.storage.worlds import NotFound
    with manuscript.chapter_lock(world_id, plan_id, chapter_id):
        text = manuscript.get(world_id, plan_id, chapter_id)
        doc = docs.get_doc(world_id, plan_id)
        at = plans.find_chapter(doc.data, chapter_id)
        if at is None:
            raise NotFound("That chapter isn't in this plan.")
        chapter = doc.data["chapters"][at]
        count = manuscript.words(text.text) if text else 0
        entry = open_entry(world_id, "chapter", chapter_id, plans.chapter_label(chapter, at),
                           plan_id=plan_id, plan_title=doc.title, words=count)
        rel = f"manuscript/{plan_id}/{chapter_id}.json"
        entry.move_in(rel)
        try:
            def remove(data):
                chapters = list(data.get("chapters", []))
                index = plans.find_chapter(data, chapter_id)
                removed = chapters.pop(index)
                data["chapters"] = chapters
                return removed, index
            doc, (removed, index) = docs.edit_data(world_id, plan_id, remove)
        except Exception:
            _take_back(entry.folder, paths.world_dir(world_id), rel)
            _remove(entry.folder)
            raise
        entry.record.update(chapter=removed, index=index)
        name = entry.close([])
    return doc, removed, name, count


def undo_move_in(entry: Entry, rels: list[str]) -> None:
    """A delete that couldn't finish: its files go back and the entry goes."""
    for rel in rels:
        _take_back(entry.folder, entry.root, rel)
    _remove(entry.folder)


def _restore_image(world_id: str, folder: Path, record: dict) -> dict:
    """One image back on its card, at its place, with its caption. It comes back as
    the hero only if the card has none now: a hero chosen since is newer. Its card
    must be here; the entry stays until it is."""
    from app.models import CardImage
    from app.storage import cards, history
    from app.storage.worlds import NotFound
    card_id = record.get("card_id", "")
    notes: list[str] = []
    with cards.card_lock(world_id, card_id):
        try:
            card = cards.get_card(world_id, card_id)
        except NotFound:
            raise TrashError(f"Its card, “{record.get('card_title') or card_id}”, isn't in this world now. "
                             "Restore the card first, then this image.")
        image = CardImage.model_validate(record["image"])
        root = paths.world_dir(world_id)
        for rel in record.get("files", []):
            _take_back(folder, root, rel)
        if card.image(image.id) is None:
            card.images.insert(min(int(record.get("index") or 0), len(card.images)), image)
        if record.get("was_hero"):
            if not card.hero_image:
                card.hero_image = image.id
            elif card.hero_image != image.id:
                notes.append("It was the main image; the card has another one now, which stays.")
        with history.forced("restore"):
            cards.save_card(world_id, card)
    return {"kind": "image", "id": image.id, "card_id": card_id, "title": record.get("title") or "Image",
            "as_copy": False, "notes": notes}


def take_image_back(world_id: str, card_id: str, image_id: str) -> dict | None:
    """An image of `card_id` still in the trash, its files back in place and its entry
    gone, for restoring a version that names it. Returns its record, or None when
    there's none (it was purged or deleted for good). The caller writes the card, so
    it holds `_lock` and then the card's lock, the order every restore takes them."""
    trash_dir = world_trash(world_id)
    if not trash_dir.is_dir():
        return None
    root = paths.world_dir(world_id)
    for folder in sorted(trash_dir.glob(f"*-image-{image_id}"), reverse=True):
        record = _read(folder)
        if not record or record.get("card_id") != card_id or record.get("restored_at"):
            continue
        for rel in record.get("files", []):
            _take_back(folder, root, rel)
        _finish(folder, record, {"missed": []})
        return record.get("image")
    return None


def _restore_chapter(world_id: str, folder: Path, record: dict) -> dict:
    """The chapter back in its plan at its place (with its scenes), and its text.
    If the plan is gone the text still comes back, listed as without a chapter."""
    from app import plans
    from app.models import ChapterText
    from app.schema_upgrade import new_section_id
    from app.storage import cards, docs, history, manuscript
    from app.storage.worlds import NotFound
    plan_id, old = record.get("plan_id", ""), record["id"]
    chapter = dict(record.get("chapter") or {"id": old, "title": "", "note": "", "scenes": []})
    root = paths.world_dir(world_id)
    notes: list[str] = []
    doc = None
    try:
        doc = docs.get_doc(world_id, plan_id)
        plan_here = doc.kind == "plan"
    except (NotFound, paths.InvalidId):
        plan_here = False
    chapter_id, as_copy = old, False
    if plan_here and (plans.find_chapter(doc.data, old) is not None or paths.chapter_text_file(world_id, plan_id, old).exists()):
        as_copy, chapter_id = True, new_section_id()
        notes.append("Its id was taken meanwhile, so it came back as a copy under a new id.")
    if plan_here:
        live = {c.id for c in cards.all_cards(world_id)}
        taken = {s["id"] for c in doc.data.get("chapters", []) for s in c.get("scenes", [])}
        scenes = []
        for scene in chapter.get("scenes", []):
            scene = dict(scene)
            if scene.get("id") in taken:
                scene["id"] = new_section_id()
            gone = [c for c in [scene.get("pov"), scene.get("place"), *(scene.get("cards") or [])] if c and c not in live]
            for card_id in gone:
                plans.drop_card({"chapters": [{"scenes": [scene]}]}, card_id)
            if gone:
                notes.append("Cards deleted since were left out of its scenes.")
            scenes.append(scene)
        chapter.update(id=chapter_id, scenes=scenes)

        def put_back(data):
            chapters = list(data.get("chapters", []))
            plans.insert_at(chapters, min(int(record.get("index") or 0), len(chapters)), chapter)
            data["chapters"] = chapters

        with history.forced("restore"):
            docs.edit_data(world_id, plan_id, put_back)
    else:
        notes.append("Its plan isn't in this world now: the text is back, listed under \"Chapter text without a chapter\" in Trash….")
    rel = f"manuscript/{plan_id}/{old}.json"
    if (folder / rel).exists():
        _take_back(folder, root, rel, f"manuscript/{plan_id}/{chapter_id}.json")
        if as_copy:
            path = paths.chapter_text_file(world_id, plan_id, chapter_id)
            data = ChapterText.model_validate(json.loads(path.read_text(encoding="utf-8")))
            data.chapter_id = chapter_id
            atomic.write_json(path, data.model_dump(mode="json"))
            history.follow(world_id, "chapter", manuscript.key(plan_id, old), manuscript.key(plan_id, chapter_id), old_in_use=True)
    title = record.get("title") or "Chapter"
    return {"kind": "chapter", "id": chapter_id, "plan_id": plan_id, "title": title, "as_copy": as_copy,
            "notes": list(dict.fromkeys(notes)), "words": record.get("words", 0)}


def _restore_language(world_id: str, folder: Path, record: dict) -> dict:
    from app.lexicon import new_word_id
    from app.models import new_id
    from app.storage import lexicon
    old = record["id"]
    root = paths.world_dir(world_id)
    words_folder = folder / "languages" / old / "words"
    words = [json.loads(p.read_text(encoding="utf-8")) for p in words_folder.glob("*.json")] if words_folder.is_dir() else []
    taken = {w.id for w in lexicon.all_words(world_id)}
    clash = paths.document_file(world_id, old).exists() or paths.language_dir(world_id, old).exists() or any(w["id"] in taken for w in words)
    if not clash:
        _take_back(folder, root, f"documents/{old}.json")
        _take_back(folder, root, f"languages/{old}")
        path = paths.document_file(world_id, old)
        changes.bump(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"kind": "document", "doc_kind": "language", "id": old, "title": data.get("title", ""), "as_copy": False,
                "notes": [f"With its {len(words)} words."], "word_ids": {w["id"]: w["id"] for w in words}}
    # Taken meanwhile: a copy, with new ids for the language and every word.
    lang_id = new_id(record.get("title") or "language")
    while paths.document_file(world_id, lang_id).exists() or paths.language_dir(world_id, lang_id).exists():
        lang_id = new_id(record.get("title") or "language")
    mapping = {}
    for w in words:
        fresh = new_word_id(w.get("spelling", "word"))
        while fresh in taken or fresh in mapping.values():
            fresh = new_word_id(w.get("spelling", "word"))
        mapping[w["id"]] = fresh
    _take_back(folder, root, f"documents/{old}.json", f"documents/{lang_id}.json")
    data = _rewrite(paths.document_file(world_id, lang_id), id=lang_id)
    # The whole folder (words, files, anything else) moves, then each word takes its new id in place.
    _take_back(folder, root, f"languages/{old}", f"languages/{lang_id}")
    for w in words:
        old_word = w["id"]
        w["relations"] = [{**r, "target_word_id": mapping.get(r["target_word_id"], r["target_word_id"])} for r in w.get("relations", [])]
        w.update(id=mapping[old_word], language_id=lang_id)
        atomic.write_json(paths.word_file(world_id, lang_id, w["id"]), w)
        atomic._retrying(lambda: paths.word_file(world_id, lang_id, old_word).unlink(missing_ok=True))
    changes.bump(paths.document_file(world_id, lang_id))
    _history_follows(world_id, "document", old, lang_id, paths.document_file(world_id, old).exists())
    for was, now in mapping.items():
        if was != now:
            _history_follows(world_id, "word", was, now, was in taken)
    return {"kind": "document", "doc_kind": "language", "id": lang_id, "title": data.get("title", ""), "as_copy": True,
            "notes": ["Its id (or one of its words' ids) was taken meanwhile, so it came back as a copy under new ids.",
                      f"With its {len(words)} words."], "word_ids": mapping}


def _restore_word(world_id: str, folder: Path, record: dict) -> dict:
    from app.lexicon import new_word_id
    from app.models import Word
    from app.storage import lexicon
    old, lang = record["id"], record.get("language_id", "")
    if not paths.document_file(world_id, lang).is_file():
        raise TrashError("Its language isn't in this world now. Restore the language first (it may be in the trash too).")
    taken = {w.id for w in lexicon.all_words(world_id)}
    word_id, as_copy = old, False
    if old in taken:
        as_copy = True
        word_id = new_word_id(record.get("title") or "word")
        while word_id in taken:
            word_id = new_word_id(record.get("title") or "word")
    rel = f"languages/{lang}/words/{old}.json"
    _take_back(folder, paths.world_dir(world_id), rel, f"languages/{lang}/words/{word_id}.json")
    path = paths.word_file(world_id, lang, word_id)
    data = _rewrite(path, id=word_id) if as_copy else json.loads(path.read_text(encoding="utf-8"))
    word = Word.model_validate(data)
    lexicon._remember(world_id, path, word.model_copy(deep=True))
    changes.bump(path)
    if as_copy:
        _history_follows(world_id, "word", old, word_id)
    notes = ["Its id was taken meanwhile, so it came back as a copy under a new id."] if as_copy else []
    return {"kind": "word", "id": word_id, "title": word.spelling, "language_id": lang, "as_copy": as_copy,
            "notes": notes, "word_ids": {old: word_id}}


def _history_follows(world_id: str, kind: str, old_id: str, new_id: str, old_in_use: bool = True) -> None:
    """An item back under a new id keeps its version history (B4): a copy of it
    while the old id is in use, the history itself when it's free."""
    from app.storage import history
    try:
        history.follow(world_id, kind, old_id, new_id, old_in_use)
    except OSError as error:
        log.warning("Couldn't move the history of %s %s to %s: %s", kind, old_id, new_id, error)


# --- re-adding what the delete took out of other items ---

def _readd(world_id: str, fragments: list[dict], item_id: str, word_ids: dict | None) -> tuple[int, list[str]]:
    restored, missed = 0, []
    for fragment in fragments:
        try:
            ok, why = _readd_one(world_id, fragment, item_id, word_ids or {})
        except Exception as error:  # reported, never silent
            ok, why = False, f"couldn't be put back ({error})"
        if ok:
            restored += 1
        elif why:
            missed.append(f"{fragment.get('where', 'Something')}: {why}")
    return restored, missed


def _readd_one(world_id: str, f: dict, item_id: str, word_ids: dict) -> tuple[bool, str]:
    from app.models import Link, WordRelation
    from app.storage import cards, docs, lexicon
    from app.storage.worlds import NotFound
    kind = f.get("type")
    if kind in ("card_link", "card_field"):
        with cards.card_lock(world_id, f["holder"]):
            try:
                holder = cards.get_card(world_id, f["holder"])
            except NotFound:
                return False, "that card is gone"
            if kind == "card_link":
                link = Link(**{**f["link"], "target_card_id": item_id})
                if any(l.target_card_id == link.target_card_id and l.relation == link.relation for l in holder.links):
                    return True, ""
                holder.links.append(link)
            else:
                current = holder.fields.get(f["field"], "")
                if current == item_id:
                    return True, ""
                if current not in ("", None):
                    return False, "it now holds another card, so it was left as it is"
                holder.fields[f["field"]] = item_id
            cards.save_card(world_id, holder)
            return True, ""
    if kind == "word_link":
        target = word_ids.get(f["relation"]["target_word_id"], f["relation"]["target_word_id"])
        with lexicon.word_lock(world_id, f["holder"]):
            try:
                holder = lexicon.get_word(world_id, f["language"], f["holder"])
            except NotFound:
                return False, "that word is gone"
            if any(r.type == f["relation"]["type"] and r.target_word_id == target for r in holder.relations):
                return True, ""
            holder.relations.append(WordRelation(type=f["relation"]["type"], target_word_id=target))
            lexicon.save_word(world_id, holder)
            return True, ""
    if kind == "map_item":
        from app.storage import maps as map_store
        return map_store.relink_card(world_id, f, item_id)
    if kind in ("timeline_entry", "timeline_overlay", "timeline_dismissal", "scene_role", "scene_present", "canvas_item"):
        outcome = {"ok": False, "why": "the place it was in is gone"}

        def change(data):
            ok, why = _readd_doc(kind, data, f, item_id)
            outcome.update(ok=ok, why=why)
            if not ok:
                raise _NoChange()
        try:
            docs.edit_data(world_id, f["doc"], change)
        except _NoChange:
            pass
        except NotFound:
            return False, "that document is gone"
        return outcome["ok"], outcome["why"]
    return False, "a change of a kind this version doesn't know"


class _NoChange(Exception):
    """Leaves the document untouched (edit_data writes nothing when the change raises)."""


def _readd_doc(kind: str, data: dict, f: dict, item_id: str) -> tuple[bool, str]:
    from app.plans import MAX_PRESENT
    if kind == "timeline_entry":
        entry = next((e for e in data.get("entries", []) if e.get("id") == f["entry"]), None)
        if entry is None:
            return False, "that entry is gone"
        if entry.get(f["key"]) == item_id:
            return True, ""
        if entry.get(f["key"]):
            return False, "it now names another card, so it was left as it is"
        entry[f["key"]] = item_id
        return True, ""
    if kind == "timeline_overlay":
        followed = data.setdefault("overlay_cards", [])
        if any(o.get("card_id") == item_id for o in followed):
            return True, ""
        if len(followed) >= 8:
            return False, "that timeline already follows 8 cards"
        followed.insert(min(f.get("index", len(followed)), len(followed)), {**f["overlay"], "card_id": item_id})
        return True, ""
    if kind == "timeline_dismissal":
        dismissed = data.setdefault("overlay_dismissed", [])
        key = "|".join(item_id if part == f.get("old_id", item_id) else part for part in f["key"].split("|"))
        if key not in dismissed:
            dismissed.insert(min(f.get("index", len(dismissed)), len(dismissed)), key)
        return True, ""
    if kind in ("scene_role", "scene_present"):
        scene = next((s for c in data.get("chapters", []) for s in c.get("scenes", []) if s.get("id") == f["scene"]), None)
        if scene is None:
            return False, "that scene is gone"
        if kind == "scene_role":
            if scene.get(f["role"]) == item_id:
                return True, ""
            if scene.get(f["role"]):
                return False, f"it now has another {'point of view' if f['role'] == 'pov' else 'place'}, so it was left as it is"
            scene[f["role"]] = item_id
            return True, ""
        present = scene.setdefault("cards", [])
        if item_id in present:
            return True, ""
        if len(present) >= MAX_PRESENT:
            return False, f"that scene already has {MAX_PRESENT} cards present"
        present.insert(min(f.get("index", len(present)), len(present)), item_id)
        return True, ""
    # canvas_item
    items = data.setdefault("items", [])
    if any(i.get("card_id") == item_id for i in items):
        return True, ""
    if len(items) >= 1000:
        return False, "that canvas already holds 1,000 cards and notes"
    item = {**f["item"], "card_id": item_id}
    if any(i.get("id") == item["id"] for i in items):
        item["id"] = uuid.uuid4().hex[:10]
    items.insert(min(f.get("index", len(items)), len(items)), item)
    return True, ""


# --- worlds ---

def delete_world(world_id: str) -> str:
    """The whole world folder into data/trash/<entry>/world/."""
    from app.storage import worlds
    world = worlds.get_world(world_id)
    entry = open_entry(None, "world", world_id, world.name)
    _rename(paths.world_dir(world_id), entry.folder / "world")
    entry.record["files"].append("world")
    return entry.close([])


def restore_world(name: str) -> dict:
    with _lock:
        return _restore_world(name)


def _restore_world(name: str) -> dict:
    from app.models import new_id
    folder, record = _entry(None, name)
    _not_restored_yet(record)
    if record.get("kind") != "world":
        raise TrashError("That isn't a world.")
    world_id, as_copy = record["id"], False
    if paths.world_dir(world_id).exists():
        as_copy = True
        world_id = new_id(record.get("title") or "world")
        while paths.world_dir(world_id).exists():
            world_id = new_id(record.get("title") or "world")
    _rename(folder / "world", paths.world_dir(world_id))
    if as_copy:
        _rewrite(paths.world_file(world_id), id=world_id)
    changes.bump(paths.world_file(world_id))
    from app.storage.restore import _reset_indexes
    _reset_indexes()
    notes = ["Its id was taken meanwhile, so it came back as a copy under a new id."] if as_copy else []
    result = {"kind": "world", "id": world_id, "title": record.get("title", ""), "as_copy": as_copy, "notes": notes,
              "restored": 0, "missed": []}
    _finish(folder, record, result)
    return result
