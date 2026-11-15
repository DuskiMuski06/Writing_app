"""Maps' places by card: which pins, regions and paths link to a card, and every
label and named place on every map (for search).

The index is per world, like appearances' (app/appearances.py): a map's
overlays.json is read again only when its modified time and size change (the
app's writes and hand edits alike), and the map list (titles, deletions) when the
documents' stamps change. A file written within the last couple of seconds is
always read again, since a file's time can repeat within the clock's resolution.
Read-only: it takes no locks on files. A map whose overlays can't be read has no
places here.

Each place is {"map_id", "map_title", "layer_id", "layer_name", "kind", "item_id",
"name", "x", "y"}: `kind` is "pin", "region", "path" or "label" (a label's name is
its text), and x, y are a pin's or label's point, or the middle of a region's or
a path's bounding box.
"""

import threading
import time
from typing import Any

from app import maps
from app.storage import atomic, changes, docsnapshot, paths

KINDS = ("pin", "region", "path", "label")
_FIELDS = {"pin": "pins", "region": "regions", "path": "paths", "label": "labels"}
_FRESH_NS = 2_000_000_000


def _centre(item: dict[str, Any]) -> tuple[float, float]:
    if "points" in item:
        xs, ys = [p[0] for p in item["points"]], [p[1] for p in item["points"]]
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return item["x"], item["y"]


def _read(world_id: str, map_id: str) -> list[dict[str, Any]]:
    """Every place on the map in order (layer, then kind, then item), with the
    card each links to (internal: `card_id`)."""
    try:
        overlays = maps.clean_overlays(atomic.read_json(paths.map_overlays_file(world_id, map_id)) or {})
    except (maps.InvalidOverlays, ValueError, OSError):
        return []
    found = []
    for layer in overlays["layers"]:
        for kind in KINDS:
            for item in layer[_FIELDS[kind]]:
                x, y = _centre(item)
                found.append({"layer_id": layer["id"], "layer_name": layer["name"], "kind": kind, "item_id": item["id"],
                              "name": item["text"] if kind == "label" else item["name"], "x": x, "y": y,
                              "card_id": item.get("card_id", "")})
    return found


class WorldMapIndex:
    def __init__(self, world_id: str):
        self.world_id = world_id
        self.maps: dict[str, tuple[Any, list[dict[str, Any]]]] = {}   # map id -> (stamp, places)
        self.titles: dict[str, str] = {}
        self.places: list[dict[str, Any]] = []
        self.by_card: dict[str, list[dict[str, Any]]] = {}
        self.key: Any = None
        self.version = 0   # counts the times the places may have changed

    def refresh(self) -> None:
        w = self.world_id
        documents = sorted((d for d in docsnapshot.docs(w) if d.kind == "map"), key=lambda d: (d.title.casefold(), d.id))
        now = time.time_ns()
        stamps = {d.id: changes.stamp(paths.map_overlays_file(w, d.id)) for d in documents}
        titles = {d.id: d.title for d in documents}
        key = (tuple((d.id, d.title) for d in documents), tuple(stamps.values()))
        if key == self.key and not any(s and now - s[0] < _FRESH_NS for s in stamps.values()):
            return
        self.version += 1
        kept: dict[str, tuple[Any, list[dict[str, Any]]]] = {}
        for d in documents:
            old, stamp = self.maps.get(d.id), stamps[d.id]
            if old and old[0] == stamp and not (stamp and now - stamp[0] < _FRESH_NS):
                kept[d.id] = old
            else:
                kept[d.id] = (stamp, _read(w, d.id) if stamp else [])
        self.maps, self.titles = kept, titles
        self.places, self.by_card = [], {}
        for d in documents:
            for place in kept[d.id][1]:
                full = {"map_id": d.id, "map_title": d.title, **{k: v for k, v in place.items() if k != "card_id"}}
                self.places.append(full)
                if place["card_id"] and place["kind"] != "label":
                    self.by_card.setdefault(place["card_id"], []).append(full)
        self.key = key


_indexes: dict[str, WorldMapIndex] = {}
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def index_for(world_id: str) -> WorldMapIndex:
    """The world's map index, brought up to date; concurrent callers wait for one
    refresh."""
    with _guard:
        index = _indexes.setdefault(world_id, WorldMapIndex(world_id))
        lock = _locks.setdefault(world_id, threading.Lock())
    with lock:
        index.refresh()
    return index


def for_card(world_id: str, card_id: str) -> list[dict[str, Any]]:
    """The pins, regions and paths that link to the card, by map title, layer,
    kind (pin, region, path) and item order."""
    return list(index_for(world_id).by_card.get(card_id, []))


def version(world_id: str) -> int:
    """Changes whenever the places on any map may have (search keys on it)."""
    return index_for(world_id).version


def places(world_id: str) -> list[dict[str, Any]]:
    """Every label and every pin, region and path on every map, in the same
    order (search lists the named ones)."""
    return index_for(world_id).places


def reset() -> None:
    with _guard:
        _indexes.clear()
        _locks.clear()
