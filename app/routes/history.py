"""Version history (storage/history.py): an item's earlier versions, one of them
beside the item as it is now, and restoring one.

Plain functions, run in the threadpool: listing reads version files, and a
restore saves through the item's own save path.
"""

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import JSONResponse

from app.storage import cards, docs, history, lexicon, worlds
from app.storage.worlds import NotFound

router = APIRouter()


def _current(world_id: str, kind: str, item_id: str) -> dict | None:
    """The item as it is now, or None if it isn't here (deleted, in the trash)."""
    try:
        if kind == "card":
            return cards.get_card(world_id, item_id).model_dump(mode="json")
        if kind == "document":
            return docs.get_doc(world_id, item_id).model_dump(mode="json")
        if kind == "word":
            word = lexicon.find_word(world_id, item_id)
            return word.model_dump(mode="json") if word else None
        if kind == "world":
            return worlds.get_world(world_id).model_dump(mode="json")
    except NotFound:
        return None
    raise HTTPException(status_code=404, detail=f"There's no history of {kind!r}.")


def _fail(error: Exception):
    raise HTTPException(status_code=getattr(error, "status", 422), detail=str(error))


@router.get("/api/worlds/{world_id}/history/{kind}/{item_id}")
def list_versions(world_id: str, kind: str, item_id: str, item: bool = False):
    """The versions; with ?item=1 the item as it is now too (for showing "Now")."""
    worlds.get_world(world_id)
    try:
        current = _current(world_id, kind, item_id)
        listed = {**history.listing(world_id, kind, item_id, current), "exists": current is not None}
        return {**listed, "item": current} if item else listed
    except history.HistoryError as error:
        _fail(error)


@router.get("/api/worlds/{world_id}/history/{kind}/{item_id}/{name}")
def get_version(world_id: str, kind: str, item_id: str, name: str):
    worlds.get_world(world_id)
    try:
        return {"version": history.version(world_id, kind, item_id, name), "current": _current(world_id, kind, item_id)}
    except history.HistoryError as error:
        _fail(error)


@router.post("/api/worlds/{world_id}/history/{kind}/{item_id}/{name}/restore")
def restore_version(world_id: str, kind: str, item_id: str, name: str, body: dict = Body(default={})):
    worlds.get_world(world_id)
    base = body.get("base_revision")
    if base is not None and not isinstance(base, int):
        raise HTTPException(status_code=422, detail="base_revision must be a number.")
    try:
        item, notes = history.restore(world_id, kind, item_id, name, base)
    except history.VersionConflict as error:
        return JSONResponse({"detail": str(error), "current": error.current}, status_code=409)
    except history.HistoryError as error:
        _fail(error)
    return {"item": item, "notes": notes}
