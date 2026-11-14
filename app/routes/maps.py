"""Maps' API: the painted cells, the overlays and the size.

A map is a document, so its name, folder and view settings change through the
generic document PATCH (routes/api.py), it is listed with the other documents,
and deleting it is the document DELETE (to the trash, with its files). What a
document can't hold goes through the endpoints here:

- POST   /maps                               a new map of a given size
- GET    /maps/{id}                          all a view needs to open it, but the cells
- GET    /maps/{id}/regions/{layer}/{rx}/{ry}  one region file, as it is on disk
- PUT    /maps/{id}/chunks                   changed chunks (a chunk pack, map_format)
- GET, PUT /maps/{id}/overlays
- POST   /maps/{id}/resize
- GET    /map-library/terrains

Region files and chunk packs are binary (application/octet-stream); the rest is JSON.
"""

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from app import map_format, maps
from app.models import Document
from app.storage import docs as doc_store
from app.storage import maps as map_store
from app.storage import trash as trash_store
from app.storage import worlds as world_store

router = APIRouter(prefix="/api/worlds/{world_id}", tags=["maps"])

# A whole 4096-cell map in one pack, every chunk at its largest, and its framing.
MAX_PACK = map_format.MAX_PACK_ITEMS * (map_format.MAX_PAYLOAD + 8) + 12


def _damaged(exc: map_store.Damaged) -> HTTPException:
    return HTTPException(409, {
        "message": "Part of this map's saved picture is damaged, so nothing was changed.",
        "damaged": {"layer": exc.layer, "chunks": exc.chunks, "regions": exc.regions},
    })


@router.post("/maps", response_model=Document, status_code=201)
def create_map(world_id: str, payload: dict[str, Any] = Body(...)):
    world = world_store.get_world(world_id)
    folder_id = str(payload.get("folder_id") or "")
    if folder_id and not any(f.id == folder_id for f in world.folders):
        raise HTTPException(422, {"errors": {"folder_id": "That folder doesn't exist."}})
    errors = {}
    for key in ("width", "height"):
        try:
            maps.clean_side(payload.get(key, maps.DEFAULT_SIDE), key)
        except ValueError as exc:
            errors[key] = str(exc)
    if errors:
        raise HTTPException(422, {"errors": errors})
    try:
        return map_store.create_map(world_id, payload.get("title", ""), payload.get("width", maps.DEFAULT_SIDE),
                                    payload.get("height", maps.DEFAULT_SIDE), folder_id)
    except doc_store.InvalidTitle as exc:
        raise HTTPException(422, {"errors": {"title": str(exc)}})


@router.get("/maps/{map_id}")
def open_map(world_id: str, map_id: str):
    """The manifest, which region files exist, and the world's terrains."""
    doc = map_store.get_map(world_id, map_id)
    return JSONResponse({
        "document": doc.model_dump(mode="json"),
        "regions": map_store.region_list(world_id, map_id),
        "terrains": map_store.terrains(world_id)["terrains"],
        "zooms": list(maps.ZOOMS),
    })


@router.get("/maps/{map_id}/regions/{layer}/{rx}/{ry}")
def get_region(world_id: str, map_id: str, layer: str, rx: int, ry: int):
    map_store.get_map(world_id, map_id)
    data = map_store.region_bytes(world_id, map_id, layer, rx, ry)
    # Never cached: the same address holds different cells after every save.
    return Response(data, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@router.put("/maps/{map_id}/chunks")
async def save_chunks(world_id: str, map_id: str, request: Request, overwrite_damaged: bool = Query(False)):
    """Body: a chunk pack. Answers which region files were rewritten. 409 with
    `damaged` when a touched region file holds damaged chunks; sending it again
    with ?overwrite_damaged=1 writes anyway (those chunks become unpainted)."""
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_PACK:
        raise HTTPException(413, "That save is too large.")
    body = await request.body()
    if len(body) > MAX_PACK:
        raise HTTPException(413, "That save is too large.")
    try:
        return await run_in_threadpool(map_store.save_chunks, world_id, map_id, body, overwrite_damaged)
    except map_format.FormatError as exc:
        raise HTTPException(422, {"errors": {"body": str(exc)}})
    except map_store.MapError as exc:
        raise HTTPException(422, {"errors": {"body": str(exc)}})
    except map_store.Damaged as exc:
        raise _damaged(exc)


@router.get("/maps/{map_id}/overlays")
def get_overlays(world_id: str, map_id: str):
    try:
        return JSONResponse(map_store.get_overlays(world_id, map_id))
    except maps.InvalidOverlays as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.put("/maps/{map_id}/overlays")
def save_overlays(world_id: str, map_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"overlays": {...}, "base_revision": n}. A stale save is refused (409)
    with the overlays as they are now."""
    base = payload.get("base_revision")
    if base is not None and (isinstance(base, bool) or not isinstance(base, int)):
        raise HTTPException(422, {"errors": {"base_revision": "base_revision must be an integer."}})
    try:
        return JSONResponse(map_store.save_overlays(world_id, map_id, payload.get("overlays"), base))
    except maps.InvalidOverlays as exc:
        raise HTTPException(422, {"errors": exc.errors})
    except map_store.OverlaysConflict as exc:
        raise HTTPException(409, {
            "message": "This map's overlays were saved somewhere else since you started editing.",
            "overlays": exc.current,
        })


@router.post("/maps/{map_id}/resize", response_model=Document)
def resize_map(world_id: str, map_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"width", "height", "anchor", "confirm"}. `anchor` is the part of
    the picture that stays put: nw, n, ne, w, c, e, sw, s or se. A resize that
    would cut off painted cells, pins or stamps answers 409 with `lost` (how
    many of each) until it's sent with "confirm": true; the map as it was then
    goes to the trash (kept `keep_days` days), since a resize can't be undone."""
    try:
        return map_store.resize(world_id, map_id, payload.get("width"), payload.get("height"),
                                str(payload.get("anchor") or "nw"), payload.get("confirm") is True)
    except (map_store.MapError, ValueError) as exc:
        raise HTTPException(422, {"errors": {"size": str(exc)}})
    except map_store.CropsContent as exc:
        raise HTTPException(409, {"message": "That size cuts off part of what's on the map.", "lost": exc.lost,
                                  "keep_days": trash_store.PURGE_DAYS})
    except map_store.Damaged as exc:
        raise _damaged(exc)


@router.get("/map-library/terrains")
def list_terrains(world_id: str):
    world_store.get_world(world_id)
    return JSONResponse(map_store.terrains(world_id))
