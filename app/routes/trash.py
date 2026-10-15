"""The trash (storage/trash.py): what's been deleted, put back or removed for good.

Plain functions, run in the threadpool: restoring moves files and rewrites the
items it puts references back into.
"""

from fastapi import APIRouter, HTTPException

from app.storage import trash
from app.storage.worlds import NotFound

router = APIRouter()


def _fail(error: Exception):
    status = getattr(error, "status", 404 if isinstance(error, NotFound) else 422)
    raise HTTPException(status_code=status, detail=str(error))


@router.get("/api/worlds/{world_id}/trash")
def list_trash(world_id: str):
    return {"items": trash.list_entries(world_id), "worlds": trash.list_worlds(),
            "purge_days": trash.PURGE_DAYS, "purged": trash.purged_log()[-20:][::-1]}


@router.get("/api/trash/worlds")
def list_deleted_worlds():
    """Deleted worlds only: what the start page offers when no world is left."""
    return {"items": [], "worlds": trash.list_worlds(), "purge_days": trash.PURGE_DAYS, "purged": trash.purged_log()[-20:][::-1]}


@router.post("/api/worlds/{world_id}/trash/{entry}/restore")
def restore(world_id: str, entry: str):
    try:
        return trash.restore(world_id, entry)
    except (trash.TrashError, NotFound) as error:
        _fail(error)


@router.delete("/api/worlds/{world_id}/trash/{entry}", status_code=204)
def delete_forever(world_id: str, entry: str):
    try:
        trash.delete_forever(world_id, entry)
    except trash.TrashError as error:
        _fail(error)


@router.delete("/api/worlds/{world_id}/trash")
def empty(world_id: str):
    return {"removed": trash.empty(world_id)}


@router.post("/api/trash/worlds/{entry}/restore")
def restore_world(entry: str):
    try:
        return trash.restore_world(entry)
    except trash.TrashError as error:
        _fail(error)


@router.delete("/api/trash/worlds/{entry}", status_code=204)
def delete_world_forever(entry: str):
    try:
        trash.delete_forever(None, entry)
    except trash.TrashError as error:
        _fail(error)
