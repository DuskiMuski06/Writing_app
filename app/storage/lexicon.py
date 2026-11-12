"""Dictionary storage: words, and the files a language owns (icon, font).

A language is a saved document (storage/docs.py, kind "language"). Its words are
one JSON file each in data/worlds/<w>/languages/<language>/words/, so editing one
word never conflicts with the language's settings or with other words. Uploaded
files sit in .../<language>/files/ under generated names.

Word ids are unique across the world, so a link stores only the target's id.
Links, lists and detection all need every word, so reads go through an index that
re-reads a file only when its modified time or size changed (or when this process
wrote it). Locking follows cards: one lock per word for read-modify-write, the
language's document lock for anything that adds or removes words, and never two
word locks at once.
"""

import os
import shutil
import threading
import uuid
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app import doc_kinds, fonts, lexicon
from app.models import Document, Word, WordRelation, new_id, utcnow
from app.storage import docs, docsnapshot, history, images, paths, worlds
from app.storage.atomic import read_json, write_bytes, write_json
from app.storage.worlds import NotFound
from app.validation import MAX_DEFINITION, MAX_WORD_RELATIONS, clean_spelling


class WordConflict(Exception):
    """A write was based on an older revision than the one on disk."""

    def __init__(self, current: Word):
        super().__init__(f"word {current.id!r} has changed since the revision being edited")
        self.current = current


class InvalidRelation(ValueError):
    pass


class InvalidLanguage(ValueError):
    """Creating a language failed its checks; `errors` is {field: message}."""

    def __init__(self, errors: dict[str, str]):
        super().__init__("invalid language")
        self.errors = errors


_locks: defaultdict[tuple[str, str], threading.Lock] = defaultdict(threading.Lock)
_locks_guard = threading.Lock()


@contextmanager
def word_lock(world_id: str, word_id: str):
    with _locks_guard:
        lock = _locks[(world_id, word_id)]
    with lock:
        yield


# --- the index ---

# world id -> {file path: ((mtime_ns, size), Word)}. Callers must not mutate the
# Words it hands out; every change re-reads the file under the word's lock.
_index: dict[str, dict[str, tuple[tuple[int, int], Word]]] = {}
_index_guard = threading.Lock()
# world id -> a number that changes whenever any word does (for search's index).
_versions: dict[str, int] = {}


def _bump(world_id: str) -> None:
    _versions[world_id] = _versions.get(world_id, 0) + 1


def words_version(world_id: str) -> int:
    """Changes whenever a word is added, changed or removed, by the app or by hand."""
    all_words(world_id)
    return _versions.get(world_id, 0)


def _remember(world_id: str, path: Path, word: Word | None) -> None:
    # Our own writes go straight in. A file's time can repeat within the clock's
    # resolution, so two quick same-size saves would otherwise look unchanged.
    with _index_guard:
        known = _index.setdefault(world_id, {})
        _bump(world_id)
        if word is None:
            known.pop(str(path), None)
        else:
            stat = path.stat()
            known[str(path)] = ((stat.st_mtime_ns, stat.st_size), word)


def all_words(world_id: str) -> list[Word]:
    """Every word of every language in the world."""
    root = paths.languages_dir(world_id)
    words: list[Word] = []
    with _index_guard:
        known = _index.setdefault(world_id, {})
        seen: set[str] = set()
        for language in (os.scandir(root) if root.is_dir() else []):
            try:
                # A language whose document is gone was deleted part-way; its words
                # no longer count (and its folder goes on the next delete attempt).
                if not language.is_dir() or not paths.document_file(world_id, language.name).is_file():
                    continue
            except paths.InvalidId:
                continue
            folder = Path(language.path) / "words"
            for entry in (os.scandir(folder) if folder.is_dir() else []):
                if not entry.name.endswith(".json"):
                    continue
                stat = entry.stat()
                key = (stat.st_mtime_ns, stat.st_size)
                cached = known.get(entry.path)
                if cached and cached[0] == key:
                    word = cached[1]
                else:
                    data = read_json(Path(entry.path))
                    if data is None:
                        continue
                    word = Word.model_validate(data)
                    known[entry.path] = (key, word)
                    _bump(world_id)
                seen.add(entry.path)
                words.append(word)
        for gone in set(known) - seen:
            del known[gone]
            _bump(world_id)
    return words


def language_words(world_id: str, language_id: str) -> list[Word]:
    return [w for w in all_words(world_id) if w.language_id == language_id]


def word_count(world_id: str, language_id: str) -> int:
    return len(language_words(world_id, language_id))


def find_word(world_id: str, word_id: str) -> Word | None:
    return next((w for w in all_words(world_id) if w.id == word_id), None)


def language_titles(world_id: str) -> dict[str, str]:
    return {d.id: d.title for d in docs.all_docs(world_id) if d.kind == "language"}


# --- languages ---

def get_language(world_id: str, language_id: str) -> Document:
    doc = docs.get_doc(world_id, language_id)
    if doc.kind != "language":
        raise NotFound(f"language {language_id!r} not found")
    return doc


def _new_file_id() -> str:
    return uuid.uuid4().hex[:12]


def _write_icon(world_id: str, language_id: str, data: bytes, name: str, prepared=None) -> dict[str, Any]:
    """Check (unless `prepared` says it was) and write an icon's files; returns its
    record. Raises InvalidImage before anything is written."""
    extension, upright, thumb = prepared or images.prepare_image(data)
    file_id = _new_file_id()
    record = {"id": file_id, "file": f"{file_id}.{extension}", "thumb_file": f"{file_id}.thumb.webp",
              "width": upright.width, "height": upright.height, "original_name": name[:200]}
    write_bytes(paths.language_file(world_id, language_id, record["file"]), data)
    write_bytes(paths.language_file(world_id, language_id, record["thumb_file"]), thumb)
    return record


def _write_font(world_id: str, language_id: str, data: bytes, name: str, info=None) -> dict[str, Any]:
    """Check (unless `info` says it was) and write a font and its cached character
    list; returns its record. Raises fonts.InvalidFont before anything is written."""
    info = info or fonts.inspect_font(data, name)
    file_id = _new_file_id()
    record = {"id": file_id, "file": f"{file_id}.{info['format']}", "format": info["format"], "size": len(data),
              "original_name": name[:200], "family_name": info["family_name"],
              "glyph_count": info["glyph_count"], "char_count": info["char_count"]}
    write_json(paths.language_file(world_id, language_id, f"{file_id}.chars.json"), {"blocks": info["chars"]})
    write_bytes(paths.language_file(world_id, language_id, record["file"]), data)
    return record


def _icon_files(record: dict[str, Any] | None) -> list[str]:
    return [record["file"], record["thumb_file"]] if record else []


def _font_files(record: dict[str, Any] | None) -> list[str]:
    return [record["file"], f"{record['id']}.chars.json"] if record else []


def _remove_files(world_id: str, language_id: str, names: list[str]) -> None:
    for name in names:
        paths.language_file(world_id, language_id, name).unlink(missing_ok=True)


def create_language(
    world_id: str, title: str, script: str, folder_id: str = "",
    icon: tuple[bytes, str] | None = None, font: tuple[bytes, str] | None = None,
) -> Document:
    """Check the name, script, icon and font together, so the form can show every
    problem at once, and write nothing unless all of them pass."""
    errors: dict[str, str] = {}
    try:
        title = docs.clean_title(title)
    except docs.InvalidTitle as exc:
        errors["name"] = str(exc)
    if folder_id and not any(f.id == folder_id for f in worlds.get_world(world_id).folders):
        errors["folder_id"] = "That folder doesn't exist."
    if script not in lexicon.SCRIPTS:
        errors["script"] = "Unknown script."
    elif script == "font" and font is None:
        errors["script"] = "Choose a font file to upload."
    prepared = info = None
    if icon is not None:
        try:
            prepared = images.prepare_image(icon[0])
        except images.InvalidImage as exc:
            errors["icon"] = str(exc)
    if font is not None:
        try:
            info = fonts.inspect_font(font[0], font[1])
        except fonts.InvalidFont as exc:
            errors["font"] = str(exc)
    if errors:
        raise InvalidLanguage(errors)

    doc_id = new_id(title)
    try:
        data = {"script": script}
        if icon is not None:
            data["icon"] = _write_icon(world_id, doc_id, *icon, prepared=prepared)
        if font is not None:
            data["font"] = _write_font(world_id, doc_id, *font, info=info)
        doc = Document(id=doc_id, kind="language", title=title, folder_id=folder_id,
                       data=doc_kinds.clean_data("language", data))
        docs.save_doc(world_id, doc)
    except Exception:
        shutil.rmtree(paths.language_dir(world_id, doc_id), ignore_errors=True)
        raise
    worlds.touch(world_id)
    return doc


def _replace_file(world_id: str, language_id: str, key: str, record: dict[str, Any] | None,
                  files_of) -> Document:
    """Point the language at a new (already written) file record, or at none, then
    delete the old files. On failure the new files go and the old stay."""
    try:
        with docs.doc_lock(world_id, language_id):
            doc = get_language(world_id, language_id)
            old = doc.data.get(key)
            data = {**doc.data, key: record}
            if key == "font" and record is None and data["script"] == "font":
                data["script"] = "none"  # the font map stays, ready for another font
            doc.data = doc_kinds.clean_data("language", data)
            doc = docs.save_doc(world_id, doc)
    except Exception:
        _remove_files(world_id, language_id, files_of(record))
        raise
    # Files go after the JSON no longer names them, as with card images.
    _remove_files(world_id, language_id, files_of(old))
    worlds.touch(world_id)
    return doc


def set_icon(world_id: str, language_id: str, data: bytes, name: str) -> Document:
    get_language(world_id, language_id)
    return _replace_file(world_id, language_id, "icon", _write_icon(world_id, language_id, data, name), _icon_files)


def remove_icon(world_id: str, language_id: str) -> Document:
    return _replace_file(world_id, language_id, "icon", None, _icon_files)


def set_font(world_id: str, language_id: str, data: bytes, name: str) -> Document:
    get_language(world_id, language_id)
    return _replace_file(world_id, language_id, "font", _write_font(world_id, language_id, data, name), _font_files)


def remove_font(world_id: str, language_id: str) -> Document:
    return _replace_file(world_id, language_id, "font", None, _font_files)


def font_chars(world_id: str, language_id: str) -> dict[str, Any]:
    """The uploaded font's characters, grouped by Unicode block (cached at upload)."""
    font = get_language(world_id, language_id).data.get("font")
    if not font:
        raise NotFound("this language has no font")
    data = read_json(paths.language_file(world_id, language_id, f"{font['id']}.chars.json"))
    return {"font_id": font["id"], "blocks": (data or {}).get("blocks", [])}


MEDIA_TYPES = {**images.MEDIA_TYPES, **fonts.MEDIA_TYPES}


def file_for(world_id: str, language_id: str, filename: str) -> tuple[Path, str]:
    """(path, media type) of a file the language currently uses, for serving."""
    data = get_language(world_id, language_id).data
    if filename not in _icon_files(data.get("icon")) + _font_files(data.get("font"))[:1]:
        raise NotFound(f"file {filename!r} not found")
    path = paths.language_file(world_id, language_id, filename)
    if not path.is_file():
        raise NotFound(f"file {filename!r} is missing")
    extension = "webp" if filename.endswith(".thumb.webp") else filename.rsplit(".", 1)[1]
    return path, MEDIA_TYPES[extension]


def delete_language(world_id: str, language_id: str) -> str:
    """The language, its words and files into the trash, and every link into it
    from other languages taken out (recorded, so a restore can put them back).
    The document goes first: from then on nothing can be added, and if this stops
    part-way, the rest is treated as gone (all_words skips it). Returns the trash
    entry's name."""
    from app.storage import trash  # trash restores through this module
    with docs.doc_lock(world_id, language_id):
        language = get_language(world_id, language_id)
        ids = {w.id for w in language_words(world_id, language_id)}
        entry = trash.open_entry(world_id, "document", language_id, language.title, doc_kind="language", words=len(ids))
        entry.move_in(f"documents/{language_id}.json")
        docsnapshot.forget(world_id, language_id)
        entry.move_in(f"languages/{language_id}")
    removed: list[dict] = []
    with history.forced("sweep"):
        _sweep_links(world_id, ids, removed)
    worlds.touch(world_id)
    return entry.close(removed)


# --- words ---

def get_word(world_id: str, language_id: str, word_id: str) -> Word:
    data = read_json(paths.word_file(world_id, language_id, word_id))
    if data is None or data.get("language_id") != language_id:
        raise NotFound(f"word {word_id!r} not found")
    return Word.model_validate(data)


def save_word(world_id: str, word: Word) -> Word:
    word.revision += 1
    word.updated_at = utcnow()
    path, data = paths.word_file(world_id, word.language_id, word.id), word.model_dump(mode="json")
    history.before_save(world_id, "word", word.id, path, data)  # the version being replaced, if it's kept
    write_json(path, data)
    _remember(world_id, path, word.model_copy(deep=True))
    return word


def _create(world_id: str, language_id: str, fields: dict[str, Any], taken: set[str] | None = None) -> Word:
    """The caller holds the language's lock. `taken` (the world's word ids) can be
    passed in by a caller creating many words; the new id is added to it."""
    taken = taken if taken is not None else {w.id for w in all_words(world_id)}
    word_id = lexicon.new_word_id(fields["spelling"])
    while word_id in taken:
        word_id = lexicon.new_word_id(fields["spelling"])
    taken.add(word_id)
    return save_word(world_id, Word(id=word_id, language_id=language_id, **fields))


def create_word(world_id: str, language_id: str, fields: dict[str, Any]) -> Word:
    """`fields` are already validated and include the spelling."""
    with docs.doc_lock(world_id, language_id):
        get_language(world_id, language_id)
        word = _create(world_id, language_id, fields)
    worlds.touch(world_id)
    return word


def patch_word(world_id: str, language_id: str, word_id: str, changes: dict[str, Any],
               base_revision: int | None = None) -> Word:
    with word_lock(world_id, word_id):
        word = get_word(world_id, language_id, word_id)
        if base_revision is not None and base_revision != word.revision:
            raise WordConflict(word)
        word = save_word(world_id, Word.model_validate({**word.model_dump(mode="json"), **changes}))
    worlds.touch(world_id)
    return word


def _sweep_links(world_id: str, target_ids: set[str], removed: list[dict] | None = None) -> list[str]:
    """Remove links pointing at deleted words. Each holder is re-read under its own
    lock, so an edit saved in between isn't overwritten. Returns the changed ids;
    what was taken is added to `removed` (the trash's fragments)."""
    changed = []
    for holder in all_words(world_id):
        if not any(r.target_word_id in target_ids for r in holder.relations):
            continue
        with word_lock(world_id, holder.id):
            try:
                fresh = get_word(world_id, holder.language_id, holder.id)
            except NotFound:
                continue
            kept = [r for r in fresh.relations if r.target_word_id not in target_ids]
            if len(kept) != len(fresh.relations):
                if removed is not None:
                    removed.extend({"type": "word_link", "holder": fresh.id, "language": fresh.language_id,
                                    "relation": r.model_dump(mode="json"), "where": f"A link on the word “{fresh.spelling}”"}
                                   for r in fresh.relations if r.target_word_id in target_ids)
                fresh.relations = kept
                save_word(world_id, fresh)
                changed.append(fresh.id)
    return changed


def delete_word(world_id: str, language_id: str, word_id: str) -> tuple[list[str], str]:
    """Move the word to the trash and take every link to it out of other words
    (recorded). Returns the ids of words that lost one, and the trash entry."""
    from app.storage import trash  # trash restores through this module
    with docs.doc_lock(world_id, language_id), word_lock(world_id, word_id):
        word = get_word(world_id, language_id, word_id)
        path = paths.word_file(world_id, language_id, word_id)
        entry = trash.open_entry(world_id, "word", word_id, word.spelling, language_id=language_id)
        entry.move_in(f"languages/{language_id}/words/{word_id}.json")
        _remember(world_id, path, None)
    removed: list[dict] = []
    with history.forced("sweep"):
        changed = _sweep_links(world_id, {word_id}, removed)
    worlds.touch(world_id)
    return changed, entry.close(removed)


def _holds(word: Word, kind: str, target_id: str) -> bool:
    return any(r.type == kind and r.target_word_id == target_id for r in word.relations)


def add_relation(world_id: str, language_id: str, word_id: str, kind: str, target_id: str) -> tuple[Word, bool]:
    """Link `word` to `target`. Returns (word, added): nothing is added when either
    word already says the same thing (for two-way types, from either end)."""
    if kind not in lexicon.RELATION_TYPES:
        raise InvalidRelation("Choose derived from, related to or opposite of.")
    if target_id == word_id:
        raise InvalidRelation("A word can't be linked to itself.")
    target = find_word(world_id, target_id)
    if target is None:
        raise InvalidRelation("That word no longer exists.")
    with word_lock(world_id, word_id):
        word = get_word(world_id, language_id, word_id)
        if _holds(word, kind, target_id) or (lexicon.RELATION_TYPES[kind]["symmetric"] and _holds(target, kind, word_id)):
            return word, False
        if len(word.relations) >= MAX_WORD_RELATIONS:
            raise InvalidRelation(f"A word can have at most {MAX_WORD_RELATIONS} links.")
        word.relations.append(WordRelation(type=kind, target_word_id=target_id))
        word = save_word(world_id, word)
    worlds.touch(world_id)
    return word, True


def _drop(world_id: str, holder: Word, kind: str, target_id: str) -> Word | None:
    with word_lock(world_id, holder.id):
        try:
            fresh = get_word(world_id, holder.language_id, holder.id)
        except NotFound:
            return None
        if not _holds(fresh, kind, target_id):
            return None
        fresh.relations = [r for r in fresh.relations if not (r.type == kind and r.target_word_id == target_id)]
        return save_word(world_id, fresh)


def remove_relation(world_id: str, language_id: str, word_id: str, kind: str, target_id: str,
                    incoming: bool = False) -> list[Word]:
    """Remove a link from either end. `incoming` means the link is held by the other
    word ("Derives" seen from here). Two-way types are removed wherever they're
    stored. Returns the words that changed."""
    word = get_word(world_id, language_id, word_id)
    other = find_word(world_id, target_id)
    holders = []
    if not incoming or lexicon.RELATION_TYPES.get(kind, {}).get("symmetric"):
        holders.append((word, target_id))
    if (incoming or lexicon.RELATION_TYPES.get(kind, {}).get("symmetric")) and other is not None:
        holders.append((other, word_id))
    changed = [w for w in (_drop(world_id, holder, kind, target) for holder, target in holders) if w]
    if changed:
        worlds.touch(world_id)
    return changed


def word_payload(world_id: str, word: Word) -> dict[str, Any]:
    """A word for its editor: the links it holds with their targets named, and the
    links other words hold to it (shown with their inverse reading)."""
    titles = language_titles(world_id)
    by_id = {w.id: w for w in all_words(world_id)}
    targets = {r.target_word_id: lexicon.light(by_id[r.target_word_id], titles.get(by_id[r.target_word_id].language_id, ""))
               for r in word.relations if r.target_word_id in by_id}
    incoming = [
        {"type": r.type, "word": lexicon.light(other, titles.get(other.language_id, ""))}
        for other in by_id.values() if other.id != word.id
        for r in other.relations if r.target_word_id == word.id
    ]
    return {"word": word.model_dump(mode="json"), "targets": targets, "incoming": incoming}


def import_words(world_id: str, language_id: str, text: str, dry_run: bool = True) -> dict[str, Any]:
    """"Paste a list": each line "word = meaning" becomes a word with one sense.
    Spellings already in the language (ignoring case), or earlier in the paste,
    are skipped. The preview and the import run the same code, and the import holds
    the language's lock, so a word added meanwhile in another window still counts."""
    with docs.doc_lock(world_id, language_id):
        get_language(world_id, language_id)
        existing = {lexicon.spelling_key(w.spelling) for w in language_words(world_id, language_id)}
        taken = {w.id for w in all_words(world_id)}
        rows, created = [], []
        for row in lexicon.parse_paste(text):
            status, message = "new", ""
            if row["error"]:
                status, message = "invalid", row["error"]
            else:
                _, problem = clean_spelling(row["spelling"])
                if problem:
                    status, message = "invalid", problem
                elif len(row["meaning"]) > MAX_DEFINITION:
                    status, message = "invalid", f"Meanings can be at most {MAX_DEFINITION:,} characters."
                elif lexicon.spelling_key(row["spelling"]) in existing:
                    status, message = "duplicate", "Already in this language."
            if status == "new":
                existing.add(lexicon.spelling_key(row["spelling"]))
                if not dry_run:
                    word = _create(world_id, language_id,
                                   {"spelling": row["spelling"], "senses": [{"definition": row["meaning"]}]}, taken)
                    created.append(word.id)
            rows.append({"line": row["line"], "spelling": row["spelling"], "meaning": row["meaning"],
                         "status": status, "message": message})
    if created:
        worlds.touch(world_id)
    counts = {key: sum(1 for r in rows if r["status"] == key) for key in ("new", "duplicate", "invalid")}
    return {"rows": rows, "counts": counts, "created": created}


def detection_index(world_id: str) -> dict[str, Any]:
    """What detection needs: the languages with "Detect in writing" on, and their
    words' spelling, pronunciation and first two senses."""
    languages = [d for d in docs.all_docs(world_id) if d.kind == "language" and d.data.get("detect")]
    on = {d.id for d in languages}
    return {
        "languages": [{"id": d.id, "title": d.title, "script": d.data["script"], "letter_maps": d.data["letter_maps"],
                       "fused_pairs": d.data["fused_pairs"], "font": d.data.get("font")} for d in languages],
        "words": [{"id": w.id, "language_id": w.language_id, "spelling": w.spelling, "pronunciation": w.pronunciation,
                   "part_of_speech": w.part_of_speech,
                   "glosses": [s.definition for s in w.senses if s.definition][:2]}
                  for w in all_words(world_id) if w.language_id in on],
    }
