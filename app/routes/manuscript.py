"""The manuscript's API (storage/manuscript.py): a chapter's written text, the
safety paths around it (setting text aside after a conflict, a snapshot before a
bulk edit), a plan's word counts, text without a chapter, and a chapter's
version history.

Plain functions, run in the threadpool: they read and write files. Registered
before routes/history.py, whose general /history/{kind}/{id}/{name} would
otherwise take /history/chapter/{plan}/{chapter}.
"""

from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import JSONResponse

from app.storage import history, manuscript, worlds

router = APIRouter(prefix="/api/worlds/{world_id}")


def _fail(error: Exception):
    raise HTTPException(status_code=getattr(error, "status", 422), detail=str(error))


def _revision(payload: dict[str, Any], key: str = "base_revision") -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise HTTPException(422, {"errors": {key: f"{key} must be a whole number (0 for a chapter with no text yet)."}})
    return value


@router.get("/documents/{plan_id}/chapters/{chapter_id}/text")
def get_text(world_id: str, plan_id: str, chapter_id: str):
    return manuscript.read(world_id, plan_id, chapter_id)


@router.put("/documents/{plan_id}/chapters/{chapter_id}/text")
def put_text(world_id: str, plan_id: str, chapter_id: str, payload: dict[str, Any] = Body(...)):
    """{text, base_revision, language?, target?, replacing?}. A save based on an
    older revision answers 409 {detail: {message, current}} and changes nothing.
    `replacing` (keep mine, after that): the text there now is kept in history
    first, labelled."""
    base = _revision(payload)
    try:
        saved = manuscript.save(world_id, plan_id, chapter_id, payload.get("text"), base,
                                language=payload.get("language"),
                                target=payload["target"] if "target" in payload else ...,
                                replacing=bool(payload.get("replacing")))
    except manuscript.TextConflict as error:
        # Inside `detail`, where the page's API helper keeps it (js/api.js).
        return JSONResponse({"detail": {"message": str(error), "current": error.current}}, status_code=409)
    except manuscript.ManuscriptError as error:
        _fail(error)
    data = saved.model_dump(mode="json")
    return {**data, "exists": True, "words": manuscript.words(data["text"])}


@router.post("/documents/{plan_id}/chapters/{chapter_id}/text/set-aside", status_code=201)
def set_aside(world_id: str, plan_id: str, chapter_id: str, payload: dict[str, Any] = Body(...)):
    """Keep {text} in the chapter's history, labelled, without making it current
    (the losing side of a conflict)."""
    worlds.get_world(world_id)
    try:
        name = manuscript.set_aside(world_id, plan_id, chapter_id, payload.get("text"),
                                    str(payload.get("note") or manuscript.SET_ASIDE))
    except manuscript.ManuscriptError as error:
        _fail(error)
    return {"version": name}


@router.post("/documents/{plan_id}/chapters/{chapter_id}/text/snapshot", status_code=201)
def snapshot(world_id: str, plan_id: str, chapter_id: str, payload: dict[str, Any] = Body(default={})):
    """Keep the chapter as it is now in history, labelled {note} (before a
    replace-all or another bulk edit)."""
    note = str(payload.get("note") or "Before a change to the whole chapter")
    return {"version": manuscript.snapshot(world_id, plan_id, chapter_id, note)}


@router.get("/documents/{plan_id}/manuscript")
def plan_text(world_id: str, plan_id: str):
    """Word counts and more for every chapter of the plan that has text."""
    manuscript._plan(world_id, plan_id)
    return {"chapters": manuscript.plan_summary(world_id, plan_id), "max_characters": manuscript.MAX_TEXT}


@router.get("/manuscript/orphans")
def orphans(world_id: str):
    """Text whose chapter is gone. Never deleted by the app."""
    worlds.get_world(world_id)
    return {"orphans": manuscript.orphans(world_id)}


@router.post("/manuscript/orphans/{plan_id}/{chapter_id}/attach")
def attach(world_id: str, plan_id: str, chapter_id: str, payload: dict[str, Any] = Body(...)):
    """Give {plan_id}'s orphaned text a new chapter at the end of payload's plan_id."""
    into = payload.get("plan_id")
    if not isinstance(into, str) or not into:
        raise HTTPException(422, {"errors": {"plan_id": "Choose the plan to give it a chapter in."}})
    try:
        doc, chapter = manuscript.attach_orphan(world_id, plan_id, chapter_id, into)
    except manuscript.ManuscriptError as error:
        _fail(error)
    return {"document": doc.model_dump(mode="json"), "chapter_id": chapter}


# --- a chapter's version history (history.py, kind "chapter") ---

def _current(world_id: str, plan_id: str, chapter_id: str) -> dict | None:
    current = manuscript.get(world_id, plan_id, chapter_id)
    return current.model_dump(mode="json") if current else None


@router.get("/history/chapter/{plan_id}/{chapter_id}")
def chapter_versions(world_id: str, plan_id: str, chapter_id: str, item: bool = False):
    worlds.get_world(world_id)
    current = _current(world_id, plan_id, chapter_id)
    listed = {**history.listing(world_id, "chapter", manuscript.key(plan_id, chapter_id), current), "exists": current is not None}
    return {**listed, "item": current} if item else listed


@router.get("/history/chapter/{plan_id}/{chapter_id}/{name}")
def chapter_version(world_id: str, plan_id: str, chapter_id: str, name: str):
    worlds.get_world(world_id)
    try:
        return {"version": history.version(world_id, "chapter", manuscript.key(plan_id, chapter_id), name),
                "current": _current(world_id, plan_id, chapter_id)}
    except history.HistoryError as error:
        _fail(error)


@router.post("/history/chapter/{plan_id}/{chapter_id}/{name}/restore")
def restore_chapter_version(world_id: str, plan_id: str, chapter_id: str, name: str, payload: dict[str, Any] = Body(default={})):
    worlds.get_world(world_id)
    base = payload.get("base_revision")
    if base is not None and (isinstance(base, bool) or not isinstance(base, int)):
        raise HTTPException(422, detail="base_revision must be a number.")
    try:
        item, notes = history.restore(world_id, "chapter", manuscript.key(plan_id, chapter_id), name, base)
    except history.VersionConflict as error:
        return JSONResponse({"detail": str(error), "current": error.current}, status_code=409)
    except (history.HistoryError, manuscript.ManuscriptError) as error:
        _fail(error)
    return {"item": item, "notes": notes}
