"""The dictionary's API: languages (creation and their files), words, links between
words, "Paste a list", and the index that detection reads.

A language's name, folder and settings change through the generic document PATCH
(routes/api.py); deleting it goes through the generic document DELETE, which
removes its words and files too (storage/lexicon.delete_language).
"""

from typing import Any

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app import fonts, lexicon
from app.models import Document, Word
from app.storage import images as image_store
from app.storage import lexicon as store
from app.storage import worlds as world_store
from app.uploads import MAX_FONT_BYTES, MAX_IMAGE_BYTES, read_upload
from app.validation import MAX_PASTE_CHARS, MAX_PASTE_LINES, WORD_PATCHABLE, validate_word_patch

router = APIRouter(tags=["dictionary"])


def _base(world_id: str, language_id: str = "") -> str:
    return f"/api/worlds/{world_id}" + (f"/languages/{language_id}" if language_id else "")


# --- languages ---

@router.post("/api/worlds/{world_id}/languages", response_model=Document, status_code=201)
async def create_language(
    world_id: str,
    name: str = Form(""),
    script: str = Form("none"),
    folder_id: str = Form(""),
    icon: UploadFile | None = File(None),
    font: UploadFile | None = File(None),
):
    """One request for the whole create form, so a bad font or icon is reported
    with every other problem and nothing is created until all of them pass."""
    world_store.get_world(world_id)
    # A form posts an empty part when no file was chosen.
    icon_file = (await read_upload(icon, MAX_IMAGE_BYTES), icon.filename) if icon and icon.filename else None
    font_file = (await read_upload(font, MAX_FONT_BYTES), font.filename) if font and font.filename else None
    try:
        return store.create_language(world_id, name, script, folder_id, icon_file, font_file)
    except store.InvalidLanguage as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.post("/api/worlds/{world_id}/languages/{language_id}/icon", response_model=Document)
async def upload_icon(world_id: str, language_id: str, file: UploadFile = File(...)):
    try:
        return store.set_icon(world_id, language_id, await read_upload(file, MAX_IMAGE_BYTES), file.filename or "")
    except image_store.InvalidImage as exc:
        raise HTTPException(422, {"errors": {"icon": str(exc)}, "code": exc.code})


@router.delete("/api/worlds/{world_id}/languages/{language_id}/icon", response_model=Document)
async def remove_icon(world_id: str, language_id: str):
    return store.remove_icon(world_id, language_id)


@router.post("/api/worlds/{world_id}/languages/{language_id}/font", response_model=Document)
async def upload_font(world_id: str, language_id: str, file: UploadFile = File(...)):
    try:
        return store.set_font(world_id, language_id, await read_upload(file, MAX_FONT_BYTES), file.filename or "")
    except fonts.InvalidFont as exc:
        raise HTTPException(422, {"errors": {"font": str(exc)}, "code": exc.code})


@router.delete("/api/worlds/{world_id}/languages/{language_id}/font", response_model=Document)
async def remove_font(world_id: str, language_id: str):
    return store.remove_font(world_id, language_id)


@router.get("/api/worlds/{world_id}/languages/{language_id}/font/chars")
async def font_chars(world_id: str, language_id: str):
    return store.font_chars(world_id, language_id)


@router.get("/worlds/{world_id}/languages/{language_id}/files/{filename}")
async def serve_language_file(world_id: str, language_id: str, filename: str):
    path, media_type = store.file_for(world_id, language_id, filename)
    # File names are never reused, so a URL's bytes never change. nosniff keeps the
    # browser from treating an uploaded file as anything but its declared type.
    return FileResponse(path, media_type=media_type, headers={
        "Cache-Control": "private, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
        "Cross-Origin-Resource-Policy": "same-origin",
    })


# --- words ---

@router.get("/api/worlds/{world_id}/languages/{language_id}/words")
async def list_words(world_id: str, language_id: str):
    """Every word in the language as a light row; the client sorts (Intl.Collator)."""
    store.get_language(world_id, language_id)
    return [lexicon.summary(w) for w in store.language_words(world_id, language_id)]


@router.get("/api/worlds/{world_id}/words")
async def all_words(world_id: str):
    """Every word in every language, for the link picker."""
    world_store.get_world(world_id)
    titles = store.language_titles(world_id)
    return [lexicon.light(w, titles.get(w.language_id, "")) for w in store.all_words(world_id)]


@router.get("/api/worlds/{world_id}/lexicon")
async def detection_index(world_id: str):
    world_store.get_world(world_id)
    return store.detection_index(world_id)


@router.post("/api/worlds/{world_id}/languages/{language_id}/words", status_code=201)
async def create_word(world_id: str, language_id: str, payload: dict[str, Any] = Body(...)):
    unknown = sorted(set(payload) - WORD_PATCHABLE)
    if unknown:
        raise HTTPException(422, {"errors": {key: f"{key!r} can't be set here." for key in unknown}})
    fields, errors = validate_word_patch({"spelling": "", **payload})
    if errors:
        raise HTTPException(422, {"errors": errors})
    word = store.create_word(world_id, language_id, fields)
    return store.word_payload(world_id, word)


@router.get("/api/worlds/{world_id}/languages/{language_id}/words/{word_id}")
async def get_word(world_id: str, language_id: str, word_id: str):
    return store.word_payload(world_id, store.get_word(world_id, language_id, word_id))


@router.patch("/api/worlds/{world_id}/languages/{language_id}/words/{word_id}", response_model=Word)
async def update_word(world_id: str, language_id: str, word_id: str, payload: dict[str, Any] = Body(...)):
    """As with cards: `base_revision` makes a stale write fail with 409 carrying the
    current word, and a 422 names each refused key."""
    base_revision = payload.pop("base_revision", None)
    if base_revision is not None and (isinstance(base_revision, bool) or not isinstance(base_revision, int)):
        raise HTTPException(422, {"errors": {"base_revision": "base_revision must be an integer."}})
    unknown = sorted(set(payload) - WORD_PATCHABLE)
    if unknown:
        raise HTTPException(422, {"errors": {key: f"{key!r} can't be changed here." for key in unknown}})
    changes, errors = validate_word_patch(payload)
    if errors:
        raise HTTPException(422, {"errors": errors})
    try:
        return store.patch_word(world_id, language_id, word_id, changes, base_revision)
    except store.WordConflict as exc:
        raise HTTPException(409, {
            "message": "This word was saved somewhere else since you started editing.",
            "word": exc.current.model_dump(mode="json"),
        })


@router.delete("/api/worlds/{world_id}/languages/{language_id}/words/{word_id}")
async def delete_word(world_id: str, language_id: str, word_id: str):
    """Returns the words that lost a link to it (ids and their new copies), so open
    views, here and in other windows, can show them without the link."""
    changed, entry = store.delete_word(world_id, language_id, word_id)
    words = [w.model_dump(mode="json") for w in store.all_words(world_id) if w.id in set(changed)]
    return {"changed": changed, "words": words, "trash": entry}


def _relation_body(payload: dict[str, Any]) -> tuple[str, str]:
    kind, target = payload.get("type"), payload.get("target_word_id")
    if not isinstance(kind, str) or not isinstance(target, str) or not target:
        raise HTTPException(422, {"errors": {"relation": "Give a link type and a word."}})
    return kind, target


@router.post("/api/worlds/{world_id}/languages/{language_id}/words/{word_id}/relations")
async def add_relation(world_id: str, language_id: str, word_id: str, payload: dict[str, Any] = Body(...)):
    kind, target = _relation_body(payload)
    try:
        word, added = store.add_relation(world_id, language_id, word_id, kind, target)
    except store.InvalidRelation as exc:
        raise HTTPException(422, {"errors": {"relation": str(exc)}})
    return {"words": [word.model_dump(mode="json")] if added else [], "added": added}


@router.delete("/api/worlds/{world_id}/languages/{language_id}/words/{word_id}/relations")
async def remove_relation(world_id: str, language_id: str, word_id: str, payload: dict[str, Any] = Body(...)):
    kind, target = _relation_body(payload)
    changed = store.remove_relation(world_id, language_id, word_id, kind, target, bool(payload.get("incoming")))
    return {"words": [w.model_dump(mode="json") for w in changed]}


@router.post("/api/worlds/{world_id}/languages/{language_id}/words/import")
async def import_words(world_id: str, language_id: str, payload: dict[str, Any] = Body(...)):
    """"Paste a list". With dry_run (the default) nothing is written: the rows and
    counts are the preview. The import re-checks duplicates as it goes."""
    text = payload.get("text")
    if not isinstance(text, str):
        raise HTTPException(422, {"errors": {"text": "Paste some lines first."}})
    if len(text) > MAX_PASTE_CHARS:
        raise HTTPException(422, {"errors": {"text": f"That's too much to import at once (at most {MAX_PASTE_CHARS:,} characters)."}})
    if sum(1 for line in text.splitlines() if line.strip()) > MAX_PASTE_LINES:
        raise HTTPException(422, {"errors": {"text": f"Import at most {MAX_PASTE_LINES:,} lines at a time."}})
    return store.import_words(world_id, language_id, text, dry_run=payload.get("dry_run", True) is not False)
