"""Story plans' API: chapters, scenes and the status list, changed one at a time.

A plan's title, folder and view settings change through the generic document
PATCH (routes/api.py), which refuses `chapters` and `statuses`: those go through
the endpoints here. Each is a locked read-change-check-save of the whole plan
(storage/docs.edit_data); a refused change leaves the file untouched. Every
answer carries the whole plan as `document`, for store.setDocument, plus
`problems`: card ids the plan names that don't exist (plans.unknown_refs).
"""

import os
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from app import plans
from app.models import Document
from app.storage import docs as doc_store
from app.storage import manuscript, paths, trash
from app.storage import worlds as world_store

router = APIRouter(prefix="/api/worlds/{world_id}/documents/{doc_id}", tags=["plans"])


def _plan_or_404(world_id: str, doc_id: str) -> Document:
    doc = doc_store.get_doc(world_id, doc_id)
    if doc.kind != "plan":
        raise HTTPException(404, "That document isn't a story plan.")
    return doc


def _card_ids(world_id: str) -> set[str]:
    """The world's card ids, from the folder listing: one directory read, never
    the card cache (writes don't read it) and never every file."""
    try:
        with os.scandir(paths.cards_dir(world_id)) as entries:
            return {e.name[:-5] for e in entries if e.name.endswith(".json") and e.is_file()}
    except FileNotFoundError:
        return set()


def _answer(world_id: str, doc: Document, card_ids: set[str] | None = None, **extra: Any) -> dict[str, Any]:
    ids = _card_ids(world_id) if card_ids is None else card_ids
    return {"document": doc.model_dump(mode="json"), "problems": plans.unknown_refs(doc.data, ids), **extra}


def _index(payload: dict[str, Any], key: str = "index") -> Any:
    index = payload.get(key)
    if index is not None and (isinstance(index, bool) or not isinstance(index, int)):
        raise HTTPException(422, {"errors": {key: f"{key} must be an integer."}})
    return index


def _chapter_at(data: dict[str, Any], chapter_id: str) -> int:
    at = plans.find_chapter(data, chapter_id)
    if at is None:
        raise HTTPException(404, "That chapter isn't in this plan.")
    return at


def _scene_at(data: dict[str, Any], scene_id: str) -> tuple[int, int]:
    found = plans.find_scene(data, scene_id)
    if found is None:
        raise HTTPException(404, "That scene isn't in this plan.")
    return found


def _chapters(data: dict[str, Any]) -> list[dict[str, Any]]:
    """A copy of the chapter list whose scene lists can be changed safely."""
    return [{**chapter, "scenes": list(chapter.get("scenes", []))} for chapter in data.get("chapters", [])]


def _room_for_scenes(data: dict[str, Any], adding: int = 1) -> None:
    if plans.scene_count(data) + adding > plans.MAX_SCENES:
        raise HTTPException(422, {"errors": {"chapters": f"A plan holds at most {plans.MAX_SCENES:,} scenes."}})


# --- chapters ---

@router.post("/chapters", status_code=201)
def add_chapter(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Add a chapter: {title?, note?, index?} (default last). Returns
    {document, chapter_id, problems}."""
    _plan_or_404(world_id, doc_id)
    index = _index(payload)
    chapter, errors = plans.clean_chapter({k: v for k, v in payload.items() if k != "index"})
    if errors:
        raise HTTPException(422, {"errors": errors})

    def add(data):
        chapters = _chapters(data)
        if len(chapters) >= plans.MAX_CHAPTERS:
            raise HTTPException(422, {"errors": {"chapters": f"A plan holds at most {plans.MAX_CHAPTERS} chapters."}})
        plans.insert_at(chapters, index, chapter)
        data["chapters"] = chapters

    doc, _ = doc_store.edit_data(world_id, doc_id, add)
    return _answer(world_id, doc, chapter_id=chapter["id"])


@router.patch("/chapters/{chapter_id}")
def update_chapter(world_id: str, doc_id: str, chapter_id: str, payload: dict[str, Any] = Body(...)):
    _plan_or_404(world_id, doc_id)

    def change(data):
        chapters = _chapters(data)
        at = _chapter_at(data, chapter_id)
        chapter, errors = plans.clean_chapter(payload, chapters[at])
        if errors:
            raise HTTPException(422, {"errors": errors})  # nothing is saved
        chapters[at] = chapter
        data["chapters"] = chapters

    doc, _ = doc_store.edit_data(world_id, doc_id, change)
    return _answer(world_id, doc, chapter_id=chapter_id)


@router.delete("/chapters/{chapter_id}")
def delete_chapter(world_id: str, doc_id: str, chapter_id: str):
    """Delete a chapter and its scenes. Returns {document, removed, problems}.
    A chapter with written text (manuscript) goes to the trash with its text,
    so Undo brings both back: then also {trash, words}."""
    _plan_or_404(world_id, doc_id)
    if paths.chapter_text_file(world_id, doc_id, chapter_id).exists():
        doc, removed, entry, words = trash.delete_chapter(world_id, doc_id, chapter_id)
        return _answer(world_id, doc, removed=removed, trash=entry, words=words)

    def remove(data):
        chapters = _chapters(data)
        removed = chapters.pop(_chapter_at(data, chapter_id))
        data["chapters"] = chapters
        return removed

    doc, removed = doc_store.edit_data(world_id, doc_id, remove)
    return _answer(world_id, doc, removed=removed)


@router.post("/chapters/{chapter_id}/move")
def move_chapter(world_id: str, doc_id: str, chapter_id: str, payload: dict[str, Any] = Body(...)):
    """Move a chapter to `index` in the plan's order."""
    _plan_or_404(world_id, doc_id)
    index = _index(payload)
    if index is None:
        raise HTTPException(422, {"errors": {"index": "index must be an integer."}})

    def move(data):
        chapters = _chapters(data)
        chapter = chapters.pop(_chapter_at(data, chapter_id))
        plans.insert_at(chapters, index, chapter)
        data["chapters"] = chapters

    doc, _ = doc_store.edit_data(world_id, doc_id, move)
    return _answer(world_id, doc, chapter_id=chapter_id)


# --- scenes ---

@router.post("/scenes", status_code=201)
def add_scene(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Add a scene to a chapter: {chapter_id, index?, ...scene fields}. Returns
    {document, scene_id, problems}."""
    world = world_store.get_world(world_id)
    _plan_or_404(world_id, doc_id)
    chapter_id = payload.get("chapter_id")
    if not isinstance(chapter_id, str) or not chapter_id:
        raise HTTPException(422, {"errors": {"chapter_id": "A scene needs a chapter."}})
    index = _index(payload)
    fields = {k: v for k, v in payload.items() if k not in ("chapter_id", "index")}
    card_ids = _card_ids(world_id)

    def add(data):
        chapters = _chapters(data)
        at = _chapter_at(data, chapter_id)
        _room_for_scenes(data)
        scene, errors = plans.clean_scene(world, card_ids, data.get("statuses", []), fields)
        if errors:
            raise HTTPException(422, {"errors": errors})
        plans.insert_at(chapters[at]["scenes"], index, scene)
        data["chapters"] = chapters
        return scene["id"]

    doc, scene_id = doc_store.edit_data(world_id, doc_id, add)
    return _answer(world_id, doc, card_ids, scene_id=scene_id)


@router.patch("/scenes/{scene_id}")
def update_scene(world_id: str, doc_id: str, scene_id: str, payload: dict[str, Any] = Body(...)):
    world = world_store.get_world(world_id)
    _plan_or_404(world_id, doc_id)
    card_ids = _card_ids(world_id)

    def change(data):
        chapters = _chapters(data)
        c, s = _scene_at(data, scene_id)
        scene, errors = plans.clean_scene(world, card_ids, data.get("statuses", []), payload, chapters[c]["scenes"][s])
        if errors:
            raise HTTPException(422, {"errors": errors})  # nothing is saved
        chapters[c]["scenes"][s] = scene
        data["chapters"] = chapters

    doc, _ = doc_store.edit_data(world_id, doc_id, change)
    return _answer(world_id, doc, card_ids, scene_id=scene_id)


@router.delete("/scenes/{scene_id}")
def delete_scene(world_id: str, doc_id: str, scene_id: str):
    """Returns {document, removed, chapter_id, index, problems}."""
    _plan_or_404(world_id, doc_id)

    def remove(data):
        chapters = _chapters(data)
        c, s = _scene_at(data, scene_id)
        removed = chapters[c]["scenes"].pop(s)
        data["chapters"] = chapters
        return removed, chapters[c]["id"], s

    doc, (removed, chapter_id, index) = doc_store.edit_data(world_id, doc_id, remove)
    return _answer(world_id, doc, removed=removed, chapter_id=chapter_id, index=index)


@router.post("/scenes/{scene_id}/move")
def move_scene(world_id: str, doc_id: str, scene_id: str, payload: dict[str, Any] = Body(...)):
    """Move a scene to `index` in chapter `chapter_id` (default: its own chapter).
    The index counts the target chapter's scenes without the one moving."""
    _plan_or_404(world_id, doc_id)
    index = _index(payload)
    if index is None:
        raise HTTPException(422, {"errors": {"index": "index must be an integer."}})
    target = payload.get("chapter_id")
    if target is not None and not isinstance(target, str):
        raise HTTPException(422, {"errors": {"chapter_id": "chapter_id must be a chapter id."}})

    def move(data):
        chapters = _chapters(data)
        c, s = _scene_at(data, scene_id)
        to = _chapter_at(data, target) if target else c
        scene = chapters[c]["scenes"].pop(s)
        plans.insert_at(chapters[to]["scenes"], index, scene)
        data["chapters"] = chapters

    doc, _ = doc_store.edit_data(world_id, doc_id, move)
    return _answer(world_id, doc, scene_id=scene_id)


@router.post("/scenes/{scene_id}/duplicate", status_code=201)
def duplicate_scene(world_id: str, doc_id: str, scene_id: str):
    """Copy a scene, with every field, just after itself. Returns
    {document, scene_id (the copy), problems}."""
    _plan_or_404(world_id, doc_id)

    def copy(data):
        chapters = _chapters(data)
        c, s = _scene_at(data, scene_id)
        _room_for_scenes(data)
        duplicate = plans.copy_scene(chapters[c]["scenes"][s])
        chapters[c]["scenes"].insert(s + 1, duplicate)
        data["chapters"] = chapters
        return duplicate["id"]

    doc, copy_id = doc_store.edit_data(world_id, doc_id, copy)
    return _answer(world_id, doc, scene_id=copy_id)


# --- the status list ---

@router.put("/statuses")
def replace_statuses(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Replace the plan's status labels: {statuses: [...], renames?: {old: new}}.
    Scenes with a renamed status take the new name; scenes whose status was
    removed keep it. Returns {document, renamed (scene count), problems}."""
    _plan_or_404(world_id, doc_id)
    statuses, errors = plans.clean_statuses(payload.get("statuses"))
    renames, rename_errors = plans.clean_renames(payload.get("renames"), statuses) if not errors else ({}, {})
    errors.update(rename_errors)
    unknown = sorted(set(payload) - {"statuses", "renames"})
    errors.update({key: f"{key!r} can't be changed here." for key in unknown})
    if errors:
        raise HTTPException(422, {"errors": errors})
    doc, renamed = doc_store.edit_data(world_id, doc_id, lambda data: plans.apply_statuses(data, statuses, renames))
    return _answer(world_id, doc, renamed=renamed)
