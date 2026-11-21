"""A world's own map library, on disk: <world>/map_library/.

- terrains.json   the world's own terrains (the built-in ones are the app's data)
- patterns/       a terrain's uploaded pattern, a PNG of up to 32 x 32 pixels
- stamps.json     the world's own stamps
- stamps/         each one's picture, a PNG of up to 128 x 128 pixels
- pin_icons.json  the world's own pin icons
- pin_icons/      each one's picture, a PNG of up to 32 x 32 pixels
- travel.json     the world's own units of distance and its modes of travel

Uploaded pictures are checked as card images are (header first, then a full
decode), must be PNG, and are stored under a name the app makes up. One lock
per world covers every change here.
"""

import threading
import uuid
from collections import defaultdict
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image

from app import doc_kinds, map_library, maps
from app.map_library import LibraryError
from app.models import Document, new_id
from app.storage import atomic, docs, images, paths, worlds
from app.storage.worlds import NotFound

_locks: defaultdict[str, threading.RLock] = defaultdict(threading.RLock)
_locks_guard = threading.Lock()


class InUse(Exception):
    """Maps still use what was to be deleted; `titles` are theirs."""

    def __init__(self, titles: list[str]):
        super().__init__("still in use")
        self.titles = titles


@contextmanager
def _lock(world_id: str):
    with _locks_guard:
        lock = _locks[world_id]
    with lock:
        yield


# --- pictures ---

def check_picture(data: bytes, max_side: int, what: str) -> tuple[int, int]:
    """An uploaded pattern or stamp: a readable PNG of at most max_side pixels
    each way. Returns (width, height); raises images.InvalidImage."""
    if len(data) > map_library.MAX_PICTURE_BYTES:
        raise images.InvalidImage("too_large", f"{what} must be {map_library.MAX_PICTURE_BYTES // 1024} KB or smaller.")
    fmt, image = images.inspect_image(data)
    if fmt != "PNG":
        raise images.InvalidImage("unsupported", f"{what} must be a PNG picture.")
    if image.width > max_side or image.height > max_side:
        raise images.InvalidImage(
            "too_many_pixels", f"{what} can be up to {max_side} × {max_side} pixels; this one is {image.width} × {image.height}.")
    return image.width, image.height


def _store_picture(world_id: str, folder: str, data: bytes) -> str:
    name = f"{uuid.uuid4().hex[:12]}.png"
    atomic.write_bytes(paths.map_library_picture(world_id, folder, name), data)
    return name


def _drop_picture(world_id: str, folder: str, name: str) -> None:
    if name:
        try:
            paths.map_library_picture(world_id, folder, name).unlink(missing_ok=True)
        except (OSError, paths.InvalidId):
            pass   # a leftover picture nothing names is harmless


@lru_cache(maxsize=256)
def _pattern_pixels(path: str, _changed: int, under: str) -> dict[str, Any] | None:
    """A pattern as the drawing uses it: its size and every pixel as "#rrggbb",
    row by row. A pixel more clear than not takes `under` (the ramp's middle)."""
    try:
        with Image.open(path) as picture:
            rgba = picture.convert("RGBA")
    except (OSError, ValueError):
        return None
    if rgba.width > maps.MAX_PATTERN_SIDE or rgba.height > maps.MAX_PATTERN_SIDE:
        return None
    raw = rgba.tobytes()
    pixels = [under if raw[i + 3] < 128 else f"#{raw[i]:02x}{raw[i + 1]:02x}{raw[i + 2]:02x}" for i in range(0, len(raw), 4)]
    return {"width": rgba.width, "height": rgba.height, "pixels": pixels}


def _with_pattern(world_id: str, terrain: dict[str, Any]) -> dict[str, Any]:
    """A terrain as the API gives it: `pattern` is its pixels, or absent."""
    out = {**terrain, "builtin": False}
    name = out.pop("pattern", "")
    if name:
        path = paths.map_library_picture(world_id, "patterns", name)
        try:
            pattern = _pattern_pixels(str(path), path.stat().st_mtime_ns, terrain["ramp"][len(terrain["ramp"]) // 2])
        except OSError:
            pattern = None
        if pattern:
            out["pattern"] = {"file": name, **pattern}
    return out


# --- terrains ---

def own_terrains(world_id: str) -> list[dict[str, Any]]:
    """The world's own terrains as its file has them, checked; [] when it has none."""
    data = atomic.read_json(paths.map_terrains_file(world_id))
    return maps.TerrainLibrary.model_validate(data or {}).model_dump(mode="json")["terrains"]


def _save_terrains(world_id: str, terrains: list[dict[str, Any]]) -> None:
    checked = maps.TerrainLibrary.model_validate({"terrains": terrains}).model_dump(mode="json")
    atomic.write_json(paths.map_terrains_file(world_id), checked)
    worlds.touch(world_id)


def terrains(world_id: str) -> dict[str, Any]:
    """Every terrain the world's maps can use: the built-in ones, then its own.
    A terrain of the world's own with a built-in one's id (a hand-edited file)
    is left out: the built-in one stands."""
    builtin = map_library.builtin_terrains()
    taken = map_library.builtin_terrain_ids()
    own = [_with_pattern(world_id, t) for t in own_terrains(world_id) if t["id"] not in taken]
    return {"shore": builtin["shore"], "foam": builtin["foam"], "sea": builtin["sea"],
            "river": builtin["river"], "depth_step": builtin["depth_step"],
            "terrains": [{**t, "builtin": True} for t in builtin["terrains"]] + own,
            "look": map_library.builtin_look()}


def _find(items: list[dict[str, Any]], item_id: str, what: str) -> dict[str, Any]:
    for item in items:
        if item["id"] == item_id:
            return item
    raise NotFound(f"{what} {item_id!r} not found")


def _own_terrain(world_id: str, terrain_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if terrain_id in map_library.builtin_terrain_ids():
        raise LibraryError({"terrain": "Built-in terrains can't be changed. Make a terrain of your own instead."})
    own = own_terrains(world_id)
    return own, _find(own, terrain_id, "terrain")


def create_terrain(world_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    worlds.get_world(world_id)
    with _lock(world_id):
        own = own_terrains(world_id)
        if len(own) >= 2000:
            raise LibraryError({"terrain": "This world already has the most terrains it can."})
        name = payload.get("name") if isinstance(payload, dict) else ""
        taken = {t["id"] for t in own} | map_library.builtin_terrain_ids()
        terrain_id = new_id(str(name or "terrain"))
        while terrain_id in taken:
            terrain_id = new_id(str(name or "terrain"))
        terrain = map_library.clean_terrain(payload, {"id": terrain_id})
        _save_terrains(world_id, own + [terrain])
    return _with_pattern(world_id, terrain)


def update_terrain(world_id: str, terrain_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    with _lock(world_id):
        own, current = _own_terrain(world_id, terrain_id)
        terrain = map_library.clean_terrain(payload, current)
        _save_terrains(world_id, [terrain if t["id"] == terrain_id else t for t in own])
    return _with_pattern(world_id, terrain)


def _maps_of(world_id: str) -> list[Document]:
    return [doc for doc in docs.all_docs(world_id) if doc.kind == "map"]


def delete_terrain(world_id: str, terrain_id: str) -> None:
    """Refused (InUse) while a map's terrain table names it: its painted cells
    would lose their meaning."""
    with _lock(world_id):
        own, current = _own_terrain(world_id, terrain_id)
        users = [doc.title for doc in _maps_of(world_id) if terrain_id in doc.data.get("terrains", [])]
        if users:
            raise InUse(users)
        _save_terrains(world_id, [t for t in own if t["id"] != terrain_id])
        _drop_picture(world_id, "patterns", current.get("pattern", ""))


def set_pattern(world_id: str, terrain_id: str, data: bytes | None) -> dict[str, Any]:
    """Give one of the world's own terrains a pattern (a PNG), or take it away (None)."""
    if data is not None:
        check_picture(data, maps.MAX_PATTERN_SIDE, "A pattern")
    with _lock(world_id):
        own, current = _own_terrain(world_id, terrain_id)
        old = current.get("pattern", "")
        terrain = {**current, "pattern": _store_picture(world_id, "patterns", data) if data is not None else ""}
        _save_terrains(world_id, [terrain if t["id"] == terrain_id else t for t in own])
        _drop_picture(world_id, "patterns", old)
    return _with_pattern(world_id, terrain)


def use_terrain(world_id: str, map_id: str, terrain_id: str) -> Document:
    """Add a terrain to a map's table, so cells can be painted with it. The
    table only ever grows: a cell's number keeps its meaning. Returns the map."""
    from app.storage import maps as map_store
    known = {t["id"] for t in terrains(world_id)["terrains"]}
    with docs.doc_lock(world_id, map_id):
        doc = map_store.get_map(world_id, map_id)
        table = list(doc.data.get("terrains", []))
        if terrain_id in table:
            return doc
        if terrain_id not in known:
            raise LibraryError({"terrain": "That terrain isn't in this world's library."})
        if len(table) >= maps.MAX_TERRAINS:
            raise LibraryError({"terrain": f"This map already uses {maps.MAX_TERRAINS} terrains, the most a map can."})
        doc.data = doc_kinds.clean_data("map", {**doc.data, "terrains": table + [terrain_id]})
        doc = docs.save_doc(world_id, doc)
    worlds.touch(world_id)
    return doc


# --- stamps ---

def own_stamps(world_id: str) -> list[dict[str, Any]]:
    data = atomic.read_json(paths.map_stamps_file(world_id))
    return maps.StampLibrary.model_validate(data or {}).model_dump(mode="json")["stamps"]


def _save_stamps(world_id: str, stamps_: list[dict[str, Any]]) -> None:
    checked = maps.StampLibrary.model_validate({"stamps": stamps_}).model_dump(mode="json")
    atomic.write_json(paths.map_stamps_file(world_id), checked)
    worlds.touch(world_id)


def stamps(world_id: str) -> dict[str, Any]:
    """Every stamp the world's maps can place: the built-in ones (drawn in their
    data), then its own (each a picture, fetched by its id)."""
    taken = map_library.builtin_stamp_ids()
    own = [{"id": s["id"], "name": s["name"], "group": "", "builtin": False, "width": s["width"], "height": s["height"]}
           for s in own_stamps(world_id) if s["id"] not in taken]
    return {"stamps": map_library.builtin_stamps() + own}


def _own_stamp(world_id: str, stamp_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if stamp_id in map_library.builtin_stamp_ids():
        raise LibraryError({"stamp": "Built-in stamps can't be changed. Upload a stamp of your own instead."})
    own = own_stamps(world_id)
    return own, _find(own, stamp_id, "stamp")


def add_stamp(world_id: str, name: str, data: bytes) -> dict[str, Any]:
    worlds.get_world(world_id)
    name = map_library.clean_name(name, "stamp")
    width, height = check_picture(data, maps.MAX_STAMP_SIDE, "A stamp")
    with _lock(world_id):
        own = own_stamps(world_id)
        if len(own) >= 2000:
            raise LibraryError({"stamp": "This world already has the most stamps it can."})
        taken = {s["id"] for s in own} | map_library.builtin_stamp_ids()
        stamp_id = new_id(name)
        while stamp_id in taken:
            stamp_id = new_id(name)
        stamp = {"id": stamp_id, "name": name, "file": _store_picture(world_id, "stamps", data), "width": width, "height": height}
        _save_stamps(world_id, own + [stamp])
    return {"id": stamp_id, "name": name, "group": "", "builtin": False, "width": width, "height": height}


def rename_stamp(world_id: str, stamp_id: str, name: str) -> dict[str, Any]:
    name = map_library.clean_name(name, "stamp")
    with _lock(world_id):
        own, current = _own_stamp(world_id, stamp_id)
        _save_stamps(world_id, [{**s, "name": name} if s["id"] == stamp_id else s for s in own])
    return {"id": stamp_id, "name": name, "group": "", "builtin": False, "width": current["width"], "height": current["height"]}


def delete_stamp(world_id: str, stamp_id: str) -> None:
    """Refused (InUse) while a map has it placed."""
    with _lock(world_id):
        own, current = _own_stamp(world_id, stamp_id)
        users = []
        for doc in _maps_of(world_id):
            overlays = atomic.read_json(paths.map_overlays_file(world_id, doc.id))
            placed = overlays.get("stamps", []) if isinstance(overlays, dict) else []
            if any(isinstance(s, dict) and s.get("stamp") == stamp_id for s in placed):
                users.append(doc.title)
        if users:
            raise InUse(users)
        _save_stamps(world_id, [s for s in own if s["id"] != stamp_id])
        _drop_picture(world_id, "stamps", current["file"])


def stamp_picture(world_id: str, stamp_id: str) -> Path:
    """The file of one of the world's own stamps, for serving."""
    stamp = _find(own_stamps(world_id), stamp_id, "stamp")
    path = paths.map_library_picture(world_id, "stamps", stamp["file"])
    if not path.is_file():
        raise NotFound(f"stamp picture {stamp['file']!r} is missing")
    return path



# --- pin icons ---

def own_pin_icons(world_id: str) -> list[dict[str, Any]]:
    data = atomic.read_json(paths.map_pin_icons_file(world_id))
    return maps.PinIconLibrary.model_validate(data or {}).model_dump(mode="json")["icons"]


def _save_pin_icons(world_id: str, icons: list[dict[str, Any]]) -> None:
    checked = maps.PinIconLibrary.model_validate({"icons": icons}).model_dump(mode="json")
    atomic.write_json(paths.map_pin_icons_file(world_id), checked)
    worlds.touch(world_id)


def _icon_view(icon: dict[str, Any]) -> dict[str, Any]:
    return {"id": icon["id"], "name": icon["name"], "width": icon["width"], "height": icon["height"]}


def pin_icons(world_id: str) -> dict[str, Any]:
    """What a pin can look like: the built-in shapes, then the world's own icons
    (each a picture, fetched by its id). An icon with a shape's id (a hand-edited
    file) is left out: the shape stands."""
    return {"shapes": list(maps.PIN_SHAPES),
            "icons": [_icon_view(i) for i in own_pin_icons(world_id) if i["id"] not in maps.PIN_SHAPES]}


def add_pin_icon(world_id: str, name: str, data: bytes) -> dict[str, Any]:
    worlds.get_world(world_id)
    name = map_library.clean_name(name, "icon")
    width, height = check_picture(data, maps.MAX_PIN_ICON_SIDE, "A pin icon")
    with _lock(world_id):
        own = own_pin_icons(world_id)
        if len(own) >= maps.MAX_PIN_ICONS:
            raise LibraryError({"icon": "This world already has the most pin icons it can."})
        taken = {i["id"] for i in own} | set(maps.PIN_SHAPES)
        icon_id = new_id(name)
        while icon_id in taken:
            icon_id = new_id(name)
        icon = {"id": icon_id, "name": name, "file": _store_picture(world_id, "pin_icons", data), "width": width, "height": height}
        _save_pin_icons(world_id, own + [icon])
    return _icon_view(icon)


def _own_pin_icon(world_id: str, icon_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    if icon_id in maps.PIN_SHAPES:
        raise LibraryError({"icon": "Built-in pin shapes can't be changed. Upload an icon of your own instead."})
    own = own_pin_icons(world_id)
    return own, _find(own, icon_id, "pin icon")


def rename_pin_icon(world_id: str, icon_id: str, name: str) -> dict[str, Any]:
    name = map_library.clean_name(name, "icon")
    with _lock(world_id):
        own, current = _own_pin_icon(world_id, icon_id)
        _save_pin_icons(world_id, [{**i, "name": name} if i["id"] == icon_id else i for i in own])
    return _icon_view({**current, "name": name})


def delete_pin_icon(world_id: str, icon_id: str) -> None:
    """Refused (InUse) while a pin on a map uses it."""
    with _lock(world_id):
        own, current = _own_pin_icon(world_id, icon_id)
        users = []
        for doc in _maps_of(world_id):
            overlays = atomic.read_json(paths.map_overlays_file(world_id, doc.id))
            layers = overlays.get("layers", []) if isinstance(overlays, dict) else []
            if any(isinstance(layer, dict) and any(isinstance(p, dict) and p.get("icon") == icon_id for p in layer.get("pins", []))
                   for layer in layers if isinstance(layer, dict)):
                users.append(doc.title)
        if users:
            raise InUse(users)
        _save_pin_icons(world_id, [i for i in own if i["id"] != icon_id])
        _drop_picture(world_id, "pin_icons", current["file"])


def pin_icon_picture(world_id: str, icon_id: str) -> Path:
    """The file of one of the world's own pin icons, for serving."""
    icon = _find(own_pin_icons(world_id), icon_id, "pin icon")
    path = paths.map_library_picture(world_id, "pin_icons", icon["file"])
    if not path.is_file():
        raise NotFound(f"pin icon picture {icon['file']!r} is missing")
    return path


# --- travel ---

def travel(world_id: str) -> dict[str, Any]:
    """The built-in units, and the world's own units and modes of travel (none
    until it makes some). A file that doesn't pass its checks reads as empty."""
    data = atomic.read_json(paths.map_travel_file(world_id))
    try:
        own = maps.Travel.model_validate(data or {}).model_dump(mode="json")
    except ValueError:
        own = {"units": [], "modes": []}
    return {"builtin_units": map_library.builtin_units(), **own}


def save_travel(world_id: str, payload: Any) -> dict[str, Any]:
    """Replace the world's units and modes; raises LibraryError."""
    worlds.get_world(world_id)
    checked = map_library.clean_travel(payload)
    with _lock(world_id):
        atomic.write_json(paths.map_travel_file(world_id), checked)
    worlds.touch(world_id)
    return {"builtin_units": map_library.builtin_units(), **checked}
