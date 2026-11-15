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
- POST   /maps/{id}/stamps                   place and take away stamps, a few at a time
- POST   /maps/{id}/rivers                   draw and take away rivers, the same way
- POST   /maps/{id}/layers                   put, remove and order overlay layers
- POST   /maps/{id}/parent                   nest the map under another (or under none)
- POST   /maps/{id}/terrains                 add a terrain to the map's table
- POST   /maps/{id}/resize
- GET, POST /map-library/terrains            the world's terrains; a new one of its own
- PATCH, DELETE /map-library/terrains/{id}
- PUT, DELETE /map-library/terrains/{id}/pattern
- GET, POST /map-library/stamps              the world's stamps; an uploaded one
- PATCH, DELETE /map-library/stamps/{id}
- GET    /map-library/stamps/{id}/picture
- GET, POST /map-library/pin-icons           the built-in pin shapes and the world's uploaded icons
- PATCH, DELETE /map-library/pin-icons/{id}
- GET    /map-library/pin-icons/{id}/picture
- GET, PUT /map-library/travel               the world's units of distance and modes of travel

Region files and chunk packs are binary (application/octet-stream); the rest is JSON.
"""

from typing import Any

from fastapi import APIRouter, Body, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response

from app import map_format, map_library, maps
from app.models import Document
from app.storage import docs as doc_store
from app.storage import images as image_store
from app.storage import map_library as library_store
from app.storage import maps as map_store
from app.storage import trash as trash_store
from app.storage import worlds as world_store
from app.uploads import read_upload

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
    library = library_store.terrains(world_id)
    return JSONResponse({
        "document": doc.model_dump(mode="json"),
        "regions": map_store.region_list(world_id, map_id),
        "terrains": library["terrains"],
        "shore": library["shore"],
        "foam": library["foam"],
        "sea": library["sea"],
        "river": library["river"],
        "depth_step": library["depth_step"],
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


@router.post("/maps/{map_id}/stamps")
def patch_stamps(world_id: str, map_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"add": [stamp instances], "remove": [ids]}. Answers the overlays' new revision."""
    try:
        return map_store.patch_stamps(world_id, map_id, payload.get("add", []), payload.get("remove", []))
    except maps.InvalidOverlays as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.post("/maps/{map_id}/rivers")
def patch_rivers(world_id: str, map_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"add": [rivers], "remove": [ids]}. Answers the overlays' new revision."""
    try:
        return map_store.patch_rivers(world_id, map_id, payload.get("add", []), payload.get("remove", []))
    except maps.InvalidOverlays as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.post("/maps/{map_id}/layers")
def patch_layers(world_id: str, map_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"put": [layers], "remove": [ids], "order": [ids]}. A layer put replaces
    the one with its id, or is added; `order` (optional) lists every layer left.
    Answers the overlays' new revision and the number of layers."""
    try:
        return map_store.patch_layers(world_id, map_id, payload.get("put", []), payload.get("remove", []), payload.get("order"))
    except maps.InvalidOverlays as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.post("/maps/{map_id}/parent", response_model=Document)
def set_parent(world_id: str, map_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"parent_map_id": id or ""}. Answers the map."""
    parent = payload.get("parent_map_id", "")
    if not isinstance(parent, str):
        raise HTTPException(422, {"errors": {"parent_map_id": "The parent must be a map's id, or empty."}})
    try:
        return map_store.set_parent(world_id, map_id, parent)
    except map_store.MapError as exc:
        raise HTTPException(422, {"errors": {"parent_map_id": str(exc)}})


@router.post("/maps/{map_id}/terrains", response_model=Document)
def use_terrain(world_id: str, map_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"terrain": id}. The terrain joins the map's table (if it isn't in it
    already), so cells can hold its number. Answers the map."""
    try:
        return library_store.use_terrain(world_id, map_id, str(payload.get("terrain") or ""))
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})


# --- the world's library ---

def _in_use(exc: library_store.InUse, what: str) -> HTTPException:
    names = ", ".join(exc.titles[:5]) + (" and more" if len(exc.titles) > 5 else "")
    return HTTPException(409, {"message": f"That {what} is used on {names}, so it can't be deleted.", "maps": exc.titles})


@router.get("/map-library/terrains")
def list_terrains(world_id: str):
    world_store.get_world(world_id)
    return JSONResponse(library_store.terrains(world_id))


@router.post("/map-library/terrains", status_code=201)
def create_terrain(world_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"name", "ramp": 3 to 6 colours, "priority", "is_water", "outline"}."""
    try:
        return JSONResponse(library_store.create_terrain(world_id, payload), status_code=201)
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.patch("/map-library/terrains/{terrain_id}")
def update_terrain(world_id: str, terrain_id: str, payload: dict[str, Any] = Body(...)):
    try:
        return JSONResponse(library_store.update_terrain(world_id, terrain_id, payload))
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.delete("/map-library/terrains/{terrain_id}", status_code=204)
def delete_terrain(world_id: str, terrain_id: str):
    try:
        library_store.delete_terrain(world_id, terrain_id)
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})
    except library_store.InUse as exc:
        raise _in_use(exc, "terrain")
    return Response(status_code=204)


@router.put("/map-library/terrains/{terrain_id}/pattern")
async def set_pattern(world_id: str, terrain_id: str, file: UploadFile = File(...)):
    """A PNG of up to 32 x 32 pixels, repeated over the terrain."""
    data = await read_upload(file, map_library.MAX_PICTURE_BYTES)
    try:
        return JSONResponse(await run_in_threadpool(library_store.set_pattern, world_id, terrain_id, data))
    except image_store.InvalidImage as exc:
        raise HTTPException(422, {"errors": {"file": str(exc)}})
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.delete("/map-library/terrains/{terrain_id}/pattern")
def clear_pattern(world_id: str, terrain_id: str):
    try:
        return JSONResponse(library_store.set_pattern(world_id, terrain_id, None))
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.get("/map-library/stamps")
def list_stamps(world_id: str):
    world_store.get_world(world_id)
    return JSONResponse(library_store.stamps(world_id))


@router.post("/map-library/stamps", status_code=201)
async def add_stamp(world_id: str, file: UploadFile = File(...), name: str = Form("")):
    """A PNG of up to 128 x 128 pixels; one of its pixels is one cell on a map."""
    data = await read_upload(file, map_library.MAX_PICTURE_BYTES)
    try:
        stamp = await run_in_threadpool(library_store.add_stamp, world_id, name or (file.filename or "").rsplit(".", 1)[0], data)
    except image_store.InvalidImage as exc:
        raise HTTPException(422, {"errors": {"file": str(exc)}})
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})
    return JSONResponse(stamp, status_code=201)


@router.patch("/map-library/stamps/{stamp_id}")
def rename_stamp(world_id: str, stamp_id: str, payload: dict[str, Any] = Body(...)):
    try:
        return JSONResponse(library_store.rename_stamp(world_id, stamp_id, payload.get("name", "")))
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.delete("/map-library/stamps/{stamp_id}", status_code=204)
def delete_stamp(world_id: str, stamp_id: str):
    try:
        library_store.delete_stamp(world_id, stamp_id)
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})
    except library_store.InUse as exc:
        raise _in_use(exc, "stamp")
    return Response(status_code=204)


@router.get("/map-library/stamps/{stamp_id}/picture")
def stamp_picture(world_id: str, stamp_id: str):
    # A stamp's picture never changes under its id, but the id can be deleted: not cached for long.
    return FileResponse(library_store.stamp_picture(world_id, stamp_id), media_type="image/png",
                        headers={"Cache-Control": "no-cache"})


@router.get("/map-library/pin-icons")
def list_pin_icons(world_id: str):
    world_store.get_world(world_id)
    return JSONResponse(library_store.pin_icons(world_id))


@router.post("/map-library/pin-icons", status_code=201)
async def add_pin_icon(world_id: str, file: UploadFile = File(...), name: str = Form("")):
    """A PNG of up to 32 x 32 pixels, to mark a pin with."""
    data = await read_upload(file, map_library.MAX_PICTURE_BYTES)
    try:
        icon = await run_in_threadpool(library_store.add_pin_icon, world_id, name or (file.filename or "").rsplit(".", 1)[0], data)
    except image_store.InvalidImage as exc:
        raise HTTPException(422, {"errors": {"file": str(exc)}})
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})
    return JSONResponse(icon, status_code=201)


@router.patch("/map-library/pin-icons/{icon_id}")
def rename_pin_icon(world_id: str, icon_id: str, payload: dict[str, Any] = Body(...)):
    try:
        return JSONResponse(library_store.rename_pin_icon(world_id, icon_id, payload.get("name", "")))
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.delete("/map-library/pin-icons/{icon_id}", status_code=204)
def delete_pin_icon(world_id: str, icon_id: str):
    try:
        library_store.delete_pin_icon(world_id, icon_id)
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})
    except library_store.InUse as exc:
        raise _in_use(exc, "pin icon")
    return Response(status_code=204)


@router.get("/map-library/pin-icons/{icon_id}/picture")
def pin_icon_picture(world_id: str, icon_id: str):
    return FileResponse(library_store.pin_icon_picture(world_id, icon_id), media_type="image/png",
                        headers={"Cache-Control": "no-cache"})


@router.get("/map-library/travel")
def get_travel(world_id: str):
    world_store.get_world(world_id)
    return JSONResponse(library_store.travel(world_id))


@router.put("/map-library/travel")
def put_travel(world_id: str, payload: dict[str, Any] = Body(...)):
    """Body: {"units": [...], "modes": [...]}, replacing both."""
    try:
        return JSONResponse(library_store.save_travel(world_id, payload))
    except map_library.LibraryError as exc:
        raise HTTPException(422, {"errors": exc.errors})
