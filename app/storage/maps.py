"""A map's files: its region files (the painted cells) and overlays.json.

The map itself is a document of kind "map" (storage/docs.py): its manifest is the
document's data, and everything here lives in <world>/maps/<map id>/, which
goes to the trash and comes back with the document.

- Saving painted cells rewrites only the region files that hold a changed chunk,
  each written whole and atomically. Chunks arrive already compressed and are
  stored as they came, after checking that each one inflates to a chunk.
- A chunk whose stored checksum doesn't match is damaged: it's left out when the
  file is read, and the file it's in is never rewritten until the caller says to
  (`overwrite_damaged`), so a save can't silently finish the damage.
- Resizing builds the whole map again in a folder beside it and swaps the two;
  a swap a crash stopped half-way is finished or undone at the next start
  (recover_interrupted). A resize that cuts off anything painted or placed puts
  the map as it was into the trash first, since it can't be undone.

One lock per map (the document's) covers every change here, with the manifest.
"""

import json
import os
import secrets
import shutil
from array import array
from collections import defaultdict
from pathlib import Path
from typing import Any

from app import doc_kinds, map_format, maps, world_calendar
from app.map_format import CELLS, CHUNK, GROUND, POLITICAL, REGION_SIDE
from app.models import Document
from app.storage import atomic, docs, paths, worlds
from app.storage.worlds import NotFound

LAYER_KINDS = {"ground": GROUND, "political": POLITICAL}
KIND_LAYERS = {kind: layer for layer, kind in LAYER_KINDS.items()}
_RESIZING, _OLD, _MARKER = ".resize", ".old", "resize.json"


class MapError(ValueError):
    """A request the map can't take, in words for the person."""


class Damaged(Exception):
    """Region files touched by a change hold damaged chunks (or can't be read at
    all). Nothing was written."""

    def __init__(self, layer: str, chunks: list[list[int]], regions: list[list[int]]):
        super().__init__("damaged map chunks")
        self.layer, self.chunks, self.regions = layer, chunks, regions


class CropsContent(Exception):
    """A resize would cut off painted cells or placed things, and wasn't confirmed."""

    def __init__(self, lost: dict[str, int]):
        super().__init__("the resize cuts off content")
        self.lost = lost


class OverlaysConflict(Exception):
    def __init__(self, current: dict[str, Any]):
        super().__init__("the overlays have changed since the revision being edited")
        self.current = current


def get_map(world_id: str, map_id: str) -> Document:
    doc = docs.get_doc(world_id, map_id)
    if doc.kind != "map":
        raise NotFound(f"map {map_id!r} not found")
    return doc


def create_map(world_id: str, title: str, width: int, height: int, folder_id: str = "") -> Document:
    """A new, unpainted map. It has no files of its own until something is painted."""
    data = {"width": maps.clean_side(width, "width"), "height": maps.clean_side(height, "height"),
            "seed": secrets.randbits(32)}
    return docs.create_doc(world_id, "map", title, data, folder_id)


# --- region files ---

def region_list(world_id: str, map_id: str, keyframes: list[str] = ()) -> dict[str, Any]:
    """Which region files each layer has: {"ground": [[rx, ry], …], "political":
    […] (the base), "keyframes": {keyframe id: […]}} for the keyframes named."""
    found: dict[str, Any] = {}
    for layer in paths.MAP_LAYERS:
        found[layer] = sorted(_regions_in(paths.map_layer_dir(world_id, map_id, layer)))
    found["keyframes"] = {k: sorted(_regions_in(paths.map_layer_dir(world_id, map_id, "political", k))) for k in keyframes}
    return found


def _regions_in(folder: Path) -> list[list[int]]:
    if not folder.is_dir():
        return []
    regions = []
    with os.scandir(folder) as entries:
        for entry in entries:
            match = paths.REGION_FILE.match(entry.name)
            if match and entry.is_file():
                regions.append([int(match.group(1)), int(match.group(2))])
    return regions


def region_bytes(world_id: str, map_id: str, layer: str, rx: int, ry: int, keyframe: str = "base") -> bytes:
    """A region file as it is on disk; the reader checks each chunk (map/format.js)."""
    try:
        return atomic.read_bytes(paths.region_file(world_id, map_id, layer, rx, ry, keyframe))
    except FileNotFoundError:
        raise NotFound(f"map region {rx}.{ry} not found")


def _read_region(path: Path, kind: int) -> map_format.Region | None:
    """The region at `path`, None if there's no file. A file that isn't a region of
    this kind and shape raises FormatError."""
    try:
        data = atomic.read_bytes(path)
    except FileNotFoundError:
        return None
    region = map_format.read_region(data)
    if region.kind != kind or region.side != REGION_SIDE:
        raise map_format.FormatError("This region file doesn't belong to this layer.")
    return region


def save_chunks(world_id: str, map_id: str, body: bytes, overwrite_damaged: bool = False,
                keyframe: str = "base") -> dict[str, Any]:
    """Store the chunks of a chunk pack (map_format). An empty chunk makes that
    chunk absent again: in a keyframe, inherited from the one before (a chunk of
    no territory at all is sent as a real chunk of zeros). `keyframe` is "base"
    or the id of one of the map's keyframes, for political chunks only. Raises
    FormatError (not a chunk pack), MapError (a chunk outside the map, an unknown
    keyframe) or Damaged; in each case nothing was written."""
    kind, items = map_format.read_chunk_pack(body)
    layer = KIND_LAYERS[kind]
    with docs.doc_lock(world_id, map_id):
        doc = get_map(world_id, map_id)
        if keyframe != "base":
            if kind != POLITICAL:
                raise MapError("Only the political layer changes at keyframes.")
            if not any(k["id"] == keyframe for k in doc.data.get("keyframes", [])):
                raise MapError("That keyframe isn't on this map.")
        across, down = maps.chunks_across(doc.data["width"]), maps.chunks_across(doc.data["height"])
        by_region: dict[tuple[int, int], dict[int, bytes]] = defaultdict(dict)
        for cx, cy, payload in items:
            if cx >= across or cy >= down:
                raise MapError("A chunk in this save is outside the map.")
            rx, ry, index = map_format.region_of(cx, cy)
            by_region[(rx, ry)][index] = payload
        # Every touched file is read and checked before any is written.
        files: dict[Path, bytes] = {}
        bad_chunks: list[list[int]] = []
        bad_regions: list[list[int]] = []
        for (rx, ry), changed in sorted(by_region.items()):
            path = paths.region_file(world_id, map_id, layer, rx, ry, keyframe)
            chunks: dict[int, bytes] = {}
            try:
                region = _read_region(path, kind)
            except map_format.FormatError:
                region = None
                bad_regions.append([rx, ry])
            if region is not None:
                chunks = dict(region.chunks)
                bad_chunks += [[rx * REGION_SIDE + i % REGION_SIDE, ry * REGION_SIDE + i // REGION_SIDE]
                               for i in region.corrupt if i not in changed]
            for index, payload in changed.items():
                if payload:
                    chunks[index] = payload
                else:
                    chunks.pop(index, None)
            files[path] = map_format.write_region(kind, chunks)
        if (bad_chunks or bad_regions) and not overwrite_damaged:
            raise Damaged(layer, bad_chunks, bad_regions)
        for path, data in files.items():
            atomic.write_bytes(path, data)
    worlds.touch(world_id)
    return {"layer": layer, "keyframe": keyframe, "chunks": len(items), "regions": [list(key) for key in sorted(by_region)]}


# --- keyframes and territories (the political layer through time) ---

def _position(world_id: str):
    calendar = worlds.get_world(world_id).calendar
    return lambda date: world_calendar.position(calendar, date)


def _clean_keyframe_date(world_id: str, doc: Document, raw: Any, keyframe_id: str = "") -> dict[str, Any]:
    """A keyframe's date checked against the world's calendar and the map's other
    keyframes (two can't fall on one date)."""
    calendar = worlds.get_world(world_id).calendar
    date, error = world_calendar.clean_date(calendar, raw, "The keyframe's date")
    if error or date is None:
        raise MapError(error or "A keyframe needs a date.")
    at = world_calendar.position(calendar, date)
    for other in doc.data.get("keyframes", []):
        if other["id"] != keyframe_id and world_calendar.position(calendar, other["date"]) == at:
            raise MapError(f"There's already a keyframe at {world_calendar.format_date(calendar, other['date'])}.")
    return date


def _save_data(world_id: str, doc: Document, **changes: Any) -> Document:
    doc.data = doc_kinds.clean_data("map", {**doc.data, **changes})
    return docs.save_doc(world_id, doc)


def add_keyframe(world_id: str, map_id: str, date: Any, keyframe_id: str = "") -> Document:
    """A new keyframe at `date`, holding no chunks yet (everything inherited).
    `keyframe_id` brings one back under its own id (the map's undo of a delete);
    otherwise one is made."""
    with docs.doc_lock(world_id, map_id):
        doc = get_map(world_id, map_id)
        keyframes = list(doc.data.get("keyframes", []))
        if len(keyframes) >= maps.MAX_KEYFRAMES:
            raise MapError(f"A map can have at most {maps.MAX_KEYFRAMES} keyframes.")
        if keyframe_id:
            try:
                paths.check_id(keyframe_id)
                maps.Keyframe(id=keyframe_id, date={})
            except (paths.InvalidId, ValueError):
                raise MapError("That isn't a keyframe's id.")
            if any(k["id"] == keyframe_id for k in keyframes):
                raise MapError("That keyframe is already on this map.")
        else:
            taken = {k["id"] for k in keyframes}
            keyframe_id = "kf-" + secrets.token_hex(4)
            while keyframe_id in taken:
                keyframe_id = "kf-" + secrets.token_hex(4)
        date = _clean_keyframe_date(world_id, doc, date)
        # A folder a stopped delete left behind would be inherited unseen: it goes.
        shutil.rmtree(paths.map_layer_dir(world_id, map_id, "political", keyframe_id), ignore_errors=True)
        doc = _save_data(world_id, doc, keyframes=keyframes + [{"id": keyframe_id, "date": date}])
    worlds.touch(world_id)
    return doc


def move_keyframe(world_id: str, map_id: str, keyframe_id: str, date: Any) -> Document:
    """Give a keyframe another date. Its chunks stay its own; what it inherits
    and what inherits from it follow the new order."""
    with docs.doc_lock(world_id, map_id):
        doc = get_map(world_id, map_id)
        keyframes = [dict(k) for k in doc.data.get("keyframes", [])]
        found = next((k for k in keyframes if k["id"] == keyframe_id), None)
        if found is None:
            raise NotFound("keyframe not found")
        found["date"] = _clean_keyframe_date(world_id, doc, date, keyframe_id)
        doc = _save_data(world_id, doc, keyframes=keyframes)
    worlds.touch(world_id)
    return doc


def delete_keyframe(world_id: str, map_id: str, keyframe_id: str) -> Document:
    """Remove a keyframe and the chunks changed at it. The page asks first and
    keeps them for its own undo (add_keyframe with the id, then the chunks).
    The folder goes first: a crash before the manifest is saved leaves a
    keyframe with nothing changed at it, never chunks that no keyframe owns."""
    with docs.doc_lock(world_id, map_id):
        doc = get_map(world_id, map_id)
        keyframes = [k for k in doc.data.get("keyframes", []) if k["id"] != keyframe_id]
        if len(keyframes) == len(doc.data.get("keyframes", [])):
            raise NotFound("keyframe not found")
        folder = paths.map_layer_dir(world_id, map_id, "political", keyframe_id)
        if folder.exists():
            atomic._retrying(lambda: shutil.rmtree(folder))
        doc = _save_data(world_id, doc, keyframes=keyframes)
    worlds.touch(world_id)
    return doc


def put_territory(world_id: str, map_id: str, raw: Any) -> tuple[Document, int]:
    """Add a territory (no `id`: the next free number) or change one's card or
    colour. Territories are never taken away, so painted cells keep their meaning,
    as the terrain table's entries do. Returns the map and the territory's number."""
    if not isinstance(raw, dict):
        raise MapError("A territory must be an object.")
    unknown = set(raw) - {"id", "card_id", "color"}
    if unknown:
        raise MapError(f"{sorted(unknown)[0]!r} isn't part of a territory.")
    with docs.doc_lock(world_id, map_id):
        doc = get_map(world_id, map_id)
        table = [dict(t) for t in doc.data.get("territories", [])]
        number = raw.get("id")
        if number is None:
            number = max((t["id"] for t in table), default=0) + 1
            if number > maps.MAX_TERRITORY:
                raise MapError("This map has as many territories as it can hold.")
            entry = {"id": number, "card_id": "", "color": ""}
            table.append(entry)
        else:
            entry = next((t for t in table if t["id"] == number and not isinstance(number, bool)), None)
            if entry is None:
                raise NotFound("territory not found")
        for key in ("card_id", "color"):
            if key in raw:
                entry[key] = raw[key] if raw[key] is not None else ""
        try:
            maps.Territory.model_validate(entry)
        except ValueError:
            raise MapError("That isn't a card or a colour a territory can have.")
        doc = _save_data(world_id, doc, territories=table)
    worlds.touch(world_id)
    return doc, number


# --- overlays.json ---

def _pretty(value: Any, pad: str = "") -> str:
    """JSON with one line per item (a pin, a stamp), so a file of 20,000 stamps
    can still be read by hand and is half the size indent=2 would make it."""
    if isinstance(value, dict) and any(isinstance(v, list) for v in value.values()):
        inner = pad + "  "
        parts = [f"{inner}{json.dumps(key)}: {_pretty(v, inner)}" for key, v in value.items()]
        return "{\n" + ",\n".join(parts) + "\n" + pad + "}"
    if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
        inner = pad + "  "
        return "[\n" + ",\n".join(inner + _pretty(v, inner) for v in value) + "\n" + pad + "]"
    return json.dumps(value, ensure_ascii=False, separators=(", ", ": "))


def overlays_bytes(data: dict[str, Any]) -> bytes:
    return (_pretty(data) + "\n").encode("utf-8")


def get_overlays(world_id: str, map_id: str) -> dict[str, Any]:
    """The map's overlays, checked; a map with nothing placed has no file yet."""
    get_map(world_id, map_id)
    return maps.clean_overlays(atomic.read_json(paths.map_overlays_file(world_id, map_id)) or {})


def save_overlays(world_id: str, map_id: str, data: Any, base_revision: int | None = None) -> dict[str, Any]:
    """Replace the overlays. Raises maps.InvalidOverlays, or OverlaysConflict when
    `base_revision` isn't the revision on disk."""
    with docs.doc_lock(world_id, map_id):
        get_map(world_id, map_id)
        path = paths.map_overlays_file(world_id, map_id)
        current = atomic.read_json(path) or {}
        revision = current.get("revision", 0) if isinstance(current, dict) else 0
        if base_revision is not None and base_revision != revision:
            raise OverlaysConflict(maps.clean_overlays(current))
        cleaned = maps.clean_overlays(data)
        cleaned["revision"] = revision + 1
        atomic.write_bytes(path, overlays_bytes(cleaned))
    worlds.touch(world_id)
    return cleaned


def patch_stamps(world_id: str, map_id: str, add: Any, remove: Any) -> dict[str, Any]:
    """Place and take away stamps without sending the whole file: `add` is stamp
    instances (one with an id already placed replaces it), `remove` is ids (one
    that isn't there is passed over, so sending a change twice does no harm).
    Only what's added is checked; the rest is kept as the file has it. Raises
    maps.InvalidOverlays."""
    return _patch_items(world_id, map_id, "stamps", maps.StampInstance, maps.MAX_STAMPS, add, remove)


def patch_rivers(world_id: str, map_id: str, add: Any, remove: Any) -> dict[str, Any]:
    """Rivers, as patch_stamps does stamps."""
    return _patch_items(world_id, map_id, "rivers", maps.River, maps.MAX_RIVERS, add, remove)


def patch_layers(world_id: str, map_id: str, put: Any, remove: Any, order: Any = None) -> dict[str, Any]:
    """Change overlay layers without sending the whole file: `put` is whole layers
    (one with the id of a layer there replaces it, any other is added at the end),
    `remove` is ids (one that isn't there is passed over), and `order`, when given,
    lists every layer id left, in the order they are to be in. Stamps and rivers are
    kept as they are. Raises maps.InvalidOverlays."""
    from pydantic import ValidationError
    if not isinstance(put, list) or not isinstance(remove, list) or not all(isinstance(r, str) for r in remove):
        raise maps.InvalidOverlays({"layers": "put must be a list of layers and remove a list of ids."})
    if order is not None and (not isinstance(order, list) or not all(isinstance(o, str) for o in order)):
        raise maps.InvalidOverlays({"order": "The order must be a list of layer ids."})
    try:
        fresh = [maps.OverlayLayer.model_validate(layer).model_dump(mode="json") for layer in put]
    except ValidationError as exc:
        error = exc.errors()[0]
        raise maps.InvalidOverlays({"put": f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"})
    if len({layer["id"] for layer in fresh}) != len(fresh):
        raise maps.InvalidOverlays({"put": "Two layers have the same id."})
    for index, layer in enumerate(fresh):
        ids = [item["id"] for key in ("pins", "regions", "paths", "labels") for item in layer[key]]
        if len(set(ids)) != len(ids):
            raise maps.InvalidOverlays({"put": f"Two things on layer {index + 1} have the same id."})
    with docs.doc_lock(world_id, map_id):
        get_map(world_id, map_id)
        path = paths.map_overlays_file(world_id, map_id)
        current = atomic.read_json(path)
        if not isinstance(current, dict) or not isinstance(current.get("revision"), int)                 or not isinstance(current.get("layers"), list) or not isinstance(current.get("stamps"), list):
            current = maps.clean_overlays(current or {})   # no file yet, or one that isn't as the app writes it
        gone, new = set(remove), {layer["id"]: layer for layer in fresh}
        layers = []
        for layer in current["layers"]:
            if layer.get("id") in new:
                layers.append(new.pop(layer["id"]))   # replaced where it was
            elif layer.get("id") not in gone:
                layers.append(layer)
        layers += [layer for layer in fresh if layer["id"] in new]   # the rest are added at the end
        if order is not None:
            if sorted(order) != sorted(layer["id"] for layer in layers) or len(set(order)) != len(order):
                raise maps.InvalidOverlays({"order": "The order must list every layer once, and only those."})
            by_id = {layer["id"]: layer for layer in layers}
            layers = [by_id[layer_id] for layer_id in order]
        if len(layers) > maps.MAX_LAYERS:
            raise maps.InvalidOverlays({"layers": f"A map can hold {maps.MAX_LAYERS} layers at most."})
        current["layers"] = layers
        current["revision"] += 1
        atomic.write_bytes(path, overlays_bytes(current))
    worlds.touch(world_id)
    return {"revision": current["revision"], "layers": len(layers)}


_LINKED = (("pins", "Pin"), ("regions", "Region"), ("paths", "Path"))


def unlink_card(world_id: str, map_id: str, title: str, card_id: str) -> list[dict[str, Any]]:
    """A card was deleted: the map's pins, regions and paths that link to it keep
    their place but lose the link. Returns the trash's fragments, one for each,
    as the overlays stood just before. The rest of the file is kept as it is."""
    taken: list[dict[str, Any]] = []
    with docs.doc_lock(world_id, map_id):
        path = paths.map_overlays_file(world_id, map_id)
        current = atomic.read_json(path)
        if not isinstance(current, dict) or not isinstance(current.get("layers"), list):
            return taken
        for layer in current["layers"]:
            if not isinstance(layer, dict):
                continue
            for field, noun in _LINKED:
                for item in layer.get(field, []):
                    if isinstance(item, dict) and item.get("card_id") == card_id:
                        item["card_id"] = ""
                        taken.append({"type": "map_item", "doc": map_id, "layer": layer.get("id", ""), "kind": field,
                                      "item": item.get("id", ""),
                                      "where": f"{noun} “{item.get('name') or 'unnamed'}” on “{title}”"})
        if taken:
            current["revision"] = current.get("revision", 0) + 1 if isinstance(current.get("revision"), int) else 1
            atomic.write_bytes(path, overlays_bytes(current))
    return taken


def relink_card(world_id: str, f: dict[str, Any], card_id: str) -> tuple[bool, str]:
    """Put a deleted card's link back on the pin, region or path a fragment names
    (trash's re-adding), unless it now links another card."""
    with docs.doc_lock(world_id, f["doc"]):
        try:
            get_map(world_id, f["doc"])
        except NotFound:
            return False, "that map is gone"
        path = paths.map_overlays_file(world_id, f["doc"])
        current = atomic.read_json(path)
        layers = current.get("layers", []) if isinstance(current, dict) else []
        layer = next((l for l in layers if isinstance(l, dict) and l.get("id") == f["layer"]), None)
        item = next((i for i in (layer or {}).get(f["kind"], []) if isinstance(i, dict) and i.get("id") == f["item"]), None)
        if item is None:
            return False, "that place on the map is gone"
        if item.get("card_id") == card_id:
            return True, ""
        if item.get("card_id"):
            return False, "it now links another card, so it was left as it is"
        item["card_id"] = card_id
        current["revision"] = current["revision"] + 1 if isinstance(current.get("revision"), int) else 1
        atomic.write_bytes(path, overlays_bytes(current))
    worlds.touch(world_id)
    return True, ""


def set_parent(world_id: str, map_id: str, parent_id: str) -> Document:
    """Nest a map under another ("" makes it a top-level map). Raises MapError when
    the parent isn't a map of this world, is the map itself, or would make a loop."""
    parent_id = str(parent_id or "")
    with docs.doc_lock(world_id, map_id):
        doc = get_map(world_id, map_id)
        if parent_id:
            if parent_id == map_id:
                raise MapError("A map can't be inside itself.")
            try:
                get_map(world_id, parent_id)
            except (NotFound, paths.InvalidId):
                raise MapError("That isn't a map in this world.")
            seen, above = {map_id}, parent_id
            while above:   # walk up: a missing parent ends the chain
                if above in seen:
                    raise MapError("That would put a map inside itself, through the maps in between.")
                seen.add(above)
                try:
                    above = get_map(world_id, above).data.get("parent_map_id") or ""
                except NotFound:
                    break
        doc.data = doc_kinds.clean_data("map", {**doc.data, "parent_map_id": parent_id})
        doc = docs.save_doc(world_id, doc)
    worlds.touch(world_id)
    return doc


def _patch_items(world_id: str, map_id: str, field: str, model: Any, limit: int, add: Any, remove: Any) -> dict[str, Any]:
    from pydantic import ValidationError
    if not isinstance(add, list) or not isinstance(remove, list) or not all(isinstance(r, str) for r in remove):
        raise maps.InvalidOverlays({field: f"add must be a list of {field} and remove a list of ids."})
    try:
        fresh = [model.model_validate(item).model_dump(mode="json") for item in add]
    except ValidationError as exc:
        raise maps.InvalidOverlays({"add": exc.errors()[0]["msg"]})
    if len({s["id"] for s in fresh}) != len(fresh):
        raise maps.InvalidOverlays({"add": f"Two {field} have the same id."})
    with docs.doc_lock(world_id, map_id):
        get_map(world_id, map_id)
        path = paths.map_overlays_file(world_id, map_id)
        current = atomic.read_json(path)
        if not isinstance(current, dict) or not isinstance(current.get("revision"), int) \
                or not isinstance(current.get("stamps"), list) or not isinstance(current.get(field, []), list):
            current = maps.clean_overlays(current or {})   # no file yet, or one that isn't as the app writes it
        gone = set(remove) | {s["id"] for s in fresh}
        kept = [s for s in current.get(field, []) if not (isinstance(s, dict) and s.get("id") in gone)]
        if len(kept) + len(fresh) > limit:
            raise maps.InvalidOverlays({field: f"A map can hold {limit:,} {field} at most."})
        current[field] = kept + fresh
        current["revision"] += 1
        atomic.write_bytes(path, overlays_bytes(current))
    worlds.touch(world_id)
    return {"revision": current["revision"], field: len(current[field])}


# --- resize ---

class _Plane:
    """One value per cell for a whole layer, padded to whole chunks: `size` bytes
    a cell, rows of `across * CHUNK` cells."""

    def __init__(self, across: int, down: int, size: int, fill: int = 0):
        self.across, self.down, self.size = across, down, size
        self.row = across * CHUNK * size
        self.cells = bytearray(bytes([fill]) * (self.row * down * CHUNK)) if fill else bytearray(self.row * down * CHUNK)

    def put_chunk(self, cx: int, cy: int, raw: bytes) -> None:
        width = CHUNK * self.size
        start = cy * CHUNK * self.row + cx * width
        for r in range(CHUNK):
            at = start + r * self.row
            self.cells[at:at + width] = raw[r * width:(r + 1) * width]

    def chunk(self, cx: int, cy: int) -> bytes:
        width = CHUNK * self.size
        start = cy * CHUNK * self.row + cx * width
        return b"".join(self.cells[start + r * self.row:start + r * self.row + width] for r in range(CHUNK))

    def painted(self, x0: int, y0: int, x1: int, y1: int) -> int:
        """Cells that aren't 0 in the rectangle (x1 and y1 excluded)."""
        if x1 <= x0 or y1 <= y0:
            return 0
        count = 0
        for y in range(y0, y1):
            row = self.cells[y * self.row + x0 * self.size:y * self.row + x1 * self.size]
            count += (x1 - x0) - (row.count(0) if self.size == 1 else array("H", bytes(row)).count(0))
        return count

    def copy_from(self, other: "_Plane", dx: int, dy: int, width: int, height: int, old_width: int, old_height: int) -> None:
        """The other plane's picture, moved by (dx, dy) cells, wherever it lands
        inside this one's width x height."""
        x0, x1 = max(0, dx), min(width, old_width + dx)
        y0, y1 = max(0, dy), min(height, old_height + dy)
        if x1 <= x0:
            return
        for y in range(y0, y1):
            src = (y - dy) * other.row + (x0 - dx) * self.size
            dst = y * self.row + x0 * self.size
            self.cells[dst:dst + (x1 - x0) * self.size] = other.cells[src:src + (x1 - x0) * self.size]


def _load_layer(folder: Path, kind: int, planes: list[_Plane], layer: str, present: set | None = None) -> None:
    """Every chunk of a layer's region files into the planes (ground: terrain and
    elevation; political: one), adding each chunk's (cx, cy) to `present` if given.
    Damage is an error: a resize rewrites every file."""
    bad_chunks, bad_regions = [], []
    across, down = planes[0].across, planes[0].down
    for rx, ry in sorted(_regions_in(folder)):
        try:
            region = _read_region(folder / f"r.{rx}.{ry}.bin", kind)
        except map_format.FormatError:
            bad_regions.append([rx, ry])
            continue
        if region is None:
            continue
        bad_chunks += [[rx * REGION_SIDE + i % REGION_SIDE, ry * REGION_SIDE + i // REGION_SIDE] for i in region.corrupt]
        for index, payload in region.chunks.items():
            cx, cy = rx * REGION_SIDE + index % REGION_SIDE, ry * REGION_SIDE + index // REGION_SIDE
            if cx >= across or cy >= down:
                continue  # beyond the map: nothing shows it
            raw = map_format.unpack_chunk(payload)
            if present is not None:
                present.add((cx, cy))
            if kind == GROUND:
                planes[0].put_chunk(cx, cy, raw[:CELLS])
                planes[1].put_chunk(cx, cy, raw[CELLS:])
            else:
                planes[0].put_chunk(cx, cy, raw)
    if bad_chunks or bad_regions:
        raise Damaged(layer, bad_chunks, bad_regions)


def _region_files(folder: Path, kind: int, planes: list[_Plane], default: bytes) -> dict[Path, bytes]:
    """The planes as region files; chunks that read as an absent one are left out."""
    regions: dict[tuple[int, int], dict[int, bytes]] = defaultdict(dict)
    for cy in range(planes[0].down):
        for cx in range(planes[0].across):
            raw = b"".join(plane.chunk(cx, cy) for plane in planes)
            if raw != default:
                rx, ry, index = map_format.region_of(cx, cy)
                regions[(rx, ry)][index] = map_format.pack_chunk(raw)
    return {folder / f"r.{rx}.{ry}.bin": map_format.write_region(kind, chunks) for (rx, ry), chunks in regions.items()}


def _keyframe_files(folder: Path, resolved: _Plane, present: set, dx: int, dy: int,
                    width: int, height: int, old_w: int, old_h: int) -> dict[Path, bytes]:
    """A keyframe's region files after a resize. `resolved` is the political layer
    as it reads at this keyframe (the keyframes before it and this one laid over
    the base), `present` the chunks the keyframe held. A new chunk is the
    keyframe's when any of its cells came from one of them, and takes its cells
    from `resolved`, so it reads as before at this keyframe. (When the shift isn't
    a whole number of chunks, the cells such a chunk takes from inherited
    neighbours are fixed at what they were; a whole-chunk shift moves exactly.)"""
    after = _Plane(maps.chunks_across(width), maps.chunks_across(height), 2)
    after.copy_from(resolved, dx, dy, width, height, old_w, old_h)
    regions: dict[tuple[int, int], dict[int, bytes]] = defaultdict(dict)
    for cy in range(after.down):
        for cx in range(after.across):
            # This chunk's cells in the old picture's terms, inside the old map.
            x0, y0 = max(cx * CHUNK - dx, 0), max(cy * CHUNK - dy, 0)
            x1, y1 = min((cx + 1) * CHUNK - dx, old_w), min((cy + 1) * CHUNK - dy, old_h)
            if x1 <= x0 or y1 <= y0:
                continue
            if any((ox, oy) in present for oy in range(y0 // CHUNK, (y1 - 1) // CHUNK + 1)
                   for ox in range(x0 // CHUNK, (x1 - 1) // CHUNK + 1)):
                rx, ry, index = map_format.region_of(cx, cy)
                regions[(rx, ry)][index] = map_format.pack_chunk(after.chunk(cx, cy))
    return {folder / f"r.{rx}.{ry}.bin": map_format.write_region(POLITICAL, chunks) for (rx, ry), chunks in regions.items()}


def _meets(points: list[list[float]], width: int, height: int) -> bool:
    """Whether the points' bounding box meets the rectangle from (0, 0) to (width, height)."""
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return max(xs) >= 0 and min(xs) <= width and max(ys) >= 0 and min(ys) <= height


def resize(world_id: str, map_id: str, width: int, height: int, anchor: str = "nw", confirm: bool = False) -> Document:
    """Extend or crop the map; `anchor` says which part of the old picture stays
    put. Raises MapError, Damaged, or CropsContent when painted cells, pins or
    stamps would be cut off and `confirm` isn't set."""
    width, height = maps.clean_side(width, "width"), maps.clean_side(height, "height")
    if anchor not in maps.ANCHORS:
        raise MapError("Unknown anchor.")
    with docs.doc_lock(world_id, map_id):
        get_map(world_id, map_id)
        folder = paths.map_dir(world_id, map_id)
        _settle(world_id, map_id)   # a resize a crash stopped is finished or undone first
        doc = get_map(world_id, map_id)
        old_w, old_h = doc.data["width"], doc.data["height"]
        if (old_w, old_h) == (width, height):
            return doc
        if not folder.exists():   # nothing painted or placed yet: only the size changes
            doc = _set_size(world_id, doc, width, height)
            worlds.touch(world_id)
            return doc
        staged = folder.with_name(folder.name + _RESIZING)
        dx, dy = maps.anchor_offset(anchor, old_w, width, 0), maps.anchor_offset(anchor, old_h, height, 1)
        old_across, old_down = maps.chunks_across(old_w), maps.chunks_across(old_h)
        across, down = maps.chunks_across(width), maps.chunks_across(height)
        elevation = doc.data["default_elevation"]
        kept = (max(0, -dx), max(0, -dy), min(old_w, width - dx), min(old_h, height - dy))  # of the old picture
        lost = {"cells": 0, "territory": 0, "pins": 0, "stamps": 0, "rivers": 0, "regions": 0, "paths": 0, "labels": 0}
        files: dict[Path, bytes] = {}

        resolved = None   # the political layer as it reads at the keyframe being moved
        for layer, rel, kind in (("ground", "ground", GROUND), ("political", "political/base", POLITICAL)):
            if not _regions_in(folder / rel):
                continue
            sizes = [(1, 0), (1, elevation)] if kind == GROUND else [(2, 0)]
            before = [_Plane(old_across, old_down, size, fill) for size, fill in sizes]
            _load_layer(folder / rel, kind, before, layer)
            gone = before[0].painted(0, 0, old_w, old_h) - before[0].painted(*kept)
            lost["cells" if kind == GROUND else "territory"] += gone
            after = [_Plane(across, down, size, fill) for size, fill in sizes]
            for old, new in zip(before, after):
                new.copy_from(old, dx, dy, width, height, old_w, old_h)
            files.update(_region_files(staged / rel, kind, after, map_format.default_raw(kind, elevation)))
            if kind == POLITICAL:
                resolved = before[0]
            del before, after
        # Keyframes in the order they apply, each laid over what it inherits. A
        # folder no keyframe in the manifest names (a delete a crash stopped) is
        # read by nothing, and isn't carried over.
        for keyframe in maps.keyframe_order(doc.data.get("keyframes", []), _position(world_id)):
            rel = f"political/{keyframe['id']}"
            if not _regions_in(folder / rel):
                continue
            own, present = _Plane(old_across, old_down, 2), set()
            _load_layer(folder / rel, POLITICAL, [own], "political", present)
            lost["territory"] += own.painted(0, 0, old_w, old_h) - own.painted(*kept)
            if resolved is None:
                resolved = _Plane(old_across, old_down, 2)
            for cx, cy in present:
                resolved.put_chunk(cx, cy, own.chunk(cx, cy))
            del own
            files.update(_keyframe_files(staged / rel, resolved, present, dx, dy, width, height, old_w, old_h))

        overlays = atomic.read_json(folder / "overlays.json")
        if overlays is not None:
            overlays = maps.clean_overlays(overlays)
            for layer_ in overlays["layers"]:
                for key, count in (("pins", "pins"), ("labels", "labels")):
                    moved = [{**item, "x": item["x"] + dx, "y": item["y"] + dy} for item in layer_[key]]
                    layer_[key] = [item for item in moved if 0 <= item["x"] <= width and 0 <= item["y"] <= height]
                    lost[count] += len(moved) - len(layer_[key])
                for key in ("regions", "paths"):
                    moved = [{**item, "points": [[x + dx, y + dy] for x, y in item["points"]]} for item in layer_[key]]
                    # Dropped only when its whole bounding box is off the map; one partly off
                    # has its far points brought to the edge (a point can't lie outside 0 to 4096).
                    layer_[key] = [{**item, "points": [[min(max(x, 0), width), min(max(y, 0), height)] for x, y in item["points"]]}
                                   for item in moved if _meets(item["points"], width, height)]
                    lost[key] += len(moved) - len(layer_[key])
            moved = [{**stamp, "x": stamp["x"] + dx, "y": stamp["y"] + dy} for stamp in overlays["stamps"]]
            # A stamp is placed by its top-left cell and may hang over the top or left
            # edge: it's cut off only when even the largest stamp would be wholly outside.
            reach = -maps.MAX_STAMP_SIDE
            overlays["stamps"] = [stamp for stamp in moved if reach < stamp["x"] < width and reach < stamp["y"] < height]
            lost["stamps"] += len(moved) - len(overlays["stamps"])
            rivers = []
            for river in overlays["rivers"]:
                points = [[x + dx, y + dy] for x, y in river["points"]]
                # Kept while any of it is on the map; drawing cuts it at the edge.
                xs, ys = [x for x, _ in points], [y for _, y in points]
                if max(xs) + river["width"] > 0 and min(xs) - river["width"] < width \
                        and max(ys) + river["width"] > 0 and min(ys) - river["width"] < height:
                    rivers.append({**river, "points": points})
            lost["rivers"] += len(overlays["rivers"]) - len(rivers)
            overlays["rivers"] = rivers
            overlays["revision"] += 1
            files[staged / "overlays.json"] = overlays_bytes(overlays)

        cut = any(lost.values())
        if cut and not confirm:
            raise CropsContent(lost)

        # The new size goes in with the new files, so a swap that stops half-way
        # can be finished: these files are only right for that size. "trash": the
        # resize cuts something off, so the map as it was is kept in the trash.
        files[staged / _MARKER] = json.dumps({"width": width, "height": height, "trash": cut}).encode("utf-8")
        try:
            atomic.write_staged(files)
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise
        old = folder.with_name(folder.name + _OLD)
        atomic._retrying(lambda: os.rename(folder, old))
        atomic._retrying(lambda: os.rename(staged, folder))
        doc = _finish_resize(world_id, doc, width, height, cut)
    worlds.touch(world_id)
    return doc


def _old_to_trash(world_id: str, doc: Document, old: Path) -> None:
    """A resize that cuts something off can't be undone, so the map as it was goes
    to the trash: its document as it stood and its old files, as one entry.
    Restoring it brings a copy back under a new id, since the cut map keeps this one."""
    from app.storage import trash  # trash restores through docs, as docs deletes through it
    entry = trash.open_entry(world_id, "document", doc.id, f"{doc.title} (before it was cut down)", doc_kind="map")
    rel = f"documents/{doc.id}.json"
    atomic.write_json(entry.folder / rel, doc.model_dump(mode="json"))
    entry.record["files"].append(rel)
    (entry.folder / "maps").mkdir(parents=True, exist_ok=True)
    atomic._retrying(lambda: os.rename(old, entry.folder / "maps" / doc.id))
    entry.record["files"].append(f"maps/{doc.id}")
    entry.close([])


def _set_size(world_id: str, doc: Document, width: int, height: int) -> Document:
    doc.data = doc_kinds.clean_data("map", {**doc.data, "width": width, "height": height})
    return docs.save_doc(world_id, doc)


def _finish_resize(world_id: str, doc: Document, width: int, height: int, keep_old: bool = False) -> Document:
    """After the swap: the old files go (to the trash with the document as it
    still stands, when the resize cut something off), the manifest takes the new
    size, then the marker goes."""
    folder = paths.map_dir(world_id, doc.id)
    old = folder.with_name(folder.name + _OLD)
    if keep_old and old.exists():
        _old_to_trash(world_id, doc, old)
    doc = _set_size(world_id, doc, width, height)
    try:
        (folder / _MARKER).unlink()
    except FileNotFoundError:
        pass
    if old.exists():
        atomic._retrying(lambda: shutil.rmtree(old))
    return doc


def _settle(world_id: str, map_id: str) -> str:
    """Finish or undo a resize of this map that a crash stopped. Called under the
    map's lock. Returns what was done ("" = nothing to do)."""
    folder = paths.map_dir(world_id, map_id)
    staged, old = folder.with_name(folder.name + _RESIZING), folder.with_name(folder.name + _OLD)
    done = ""
    if old.exists() and not folder.exists():
        # Stopped between the two renames: the map is as it was.
        atomic._retrying(lambda: os.rename(old, folder))
        done = "put the map's files back"
    elif old.exists() or (folder / _MARKER).is_file():
        # Swapped, but not finished. (With no old folder, the old files had
        # already gone to the trash and only the new size was still to be saved.)
        marker = atomic.read_json(folder / _MARKER)
        try:
            if not isinstance(marker, dict):
                raise KeyError(_MARKER)
            _finish_resize(world_id, get_map(world_id, map_id), marker["width"], marker["height"], marker.get("trash") is True)
            done = "finished a resize"
        except (NotFound, KeyError, ValueError):
            shutil.rmtree(old, ignore_errors=True)   # nothing left to finish it for
            (folder / _MARKER).unlink(missing_ok=True)
            done = "removed a resize's leftovers"
    if staged.exists():
        shutil.rmtree(staged, ignore_errors=True)   # never swapped in: the map is as it was
        done = done or "dropped an unfinished resize"
    return done


def recover_interrupted() -> list[str]:
    """Resizes a crash stopped, in every world: one that hadn't swapped its folders
    yet is dropped (the map is as it was); one that had is finished. Returns what
    was done, for the log."""
    done: list[str] = []
    root = paths.worlds_dir()
    if not root.is_dir():
        return done
    for world in sorted(p for p in root.iterdir() if p.is_dir()):
        folder = world / "maps"
        if not folder.is_dir():
            continue
        names = {entry.name[:-len(suffix)] for entry in folder.iterdir()
                 for suffix in (_RESIZING, _OLD) if entry.name.endswith(suffix)}
        # A swap whose old files had already gone to the trash leaves only its marker.
        names |= {entry.name for entry in folder.iterdir() if (entry / _MARKER).is_file()}
        for map_id in sorted(names):
            try:
                with docs.doc_lock(world.name, map_id):
                    what = _settle(world.name, map_id)
            except (paths.InvalidId, OSError):
                continue
            if what:
                done.append(f"{world.name}/{map_id}: {what}")
    return done
