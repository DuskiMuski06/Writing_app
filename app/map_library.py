"""The map library: the terrains and stamps maps are painted with.

Built-in ones are the app's own data (app/map_data/*.json), the same in every
world and never written into one, so their colours can be tuned without
touching anybody's files. A world's own terrains and stamps are in its
map_library/ folder (storage/map_library.py). No colour is in the code.
"""

import json
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app import maps
from app.models import check_color

DATA = Path(__file__).resolve().parent / "map_data"
MAX_PICTURE_BYTES = 1024 * 1024   # an uploaded pattern or stamp; they are tiny pictures
TERRAIN_FIELDS = ("name", "ramp", "priority", "is_water", "keep_above_water", "outline")


class LibraryError(ValueError):
    """A change the library can't take; `errors` names each field, in words for the person."""

    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(errors.values()))
        self.errors = errors


@lru_cache(maxsize=1)
def builtin_terrains() -> dict[str, Any]:
    """{"shore", "foam", "sea", "river", "depth_step", "terrains": […]}: the
    terrains every world has; the two colours a shoreline is drawn in; the sea's
    colours from shallow to deep, a band every `depth_step` levels below the sea
    level; and the colour rivers are drawn in."""
    raw = json.loads((DATA / "terrains.json").read_text(encoding="utf-8"))
    terrains = [maps.Terrain.model_validate(t).model_dump(mode="json") for t in raw["terrains"]]
    if len({t["id"] for t in terrains}) != len(terrains):
        raise ValueError("two built-in terrains have the same id")
    sea = [check_color(c) for c in raw["sea"]]
    if not 1 <= len(sea) <= 8 or not all(sea):
        raise ValueError("the sea needs 1 to 8 colours")
    step = raw["depth_step"]
    if isinstance(step, bool) or not isinstance(step, int) or not 1 <= step <= 64:
        raise ValueError("depth_step must be a whole number from 1 to 64")
    return {"shore": check_color(raw["shore"]), "foam": check_color(raw["foam"]), "sea": sea,
            "river": check_color(raw["river"]), "depth_step": step, "terrains": terrains}


@lru_cache(maxsize=1)
def builtin_stamps() -> list[dict[str, Any]]:
    """The stamps every world has. Each is drawn in its data: `rows` of letters,
    one a pixel, `palette` giving each letter's colour and "." meaning clear."""
    raw = json.loads((DATA / "stamps.json").read_text(encoding="utf-8"))
    stamps = []
    for stamp in raw["stamps"]:
        rows, palette = stamp["rows"], {k: check_color(v) for k, v in stamp["palette"].items()}
        width = len(rows[0])
        if not (1 <= width <= maps.MAX_STAMP_SIDE and 1 <= len(rows) <= maps.MAX_STAMP_SIDE):
            raise ValueError(f"built-in stamp {stamp['id']}: its size is out of range")
        if any(len(row) != width for row in rows):
            raise ValueError(f"built-in stamp {stamp['id']}: its rows differ in length")
        if any(ch != "." and ch not in palette for row in rows for ch in row):
            raise ValueError(f"built-in stamp {stamp['id']}: a letter has no colour")
        stamps.append({"id": maps._id(stamp["id"], "a stamp's id", allow_empty=False), "name": stamp["name"],
                       "group": stamp["group"], "builtin": True, "width": width, "height": len(rows),
                       "palette": palette, "rows": rows})
    if len({s["id"] for s in stamps}) != len(stamps):
        raise ValueError("two built-in stamps have the same id")
    return stamps


def builtin_terrain_ids() -> frozenset[str]:
    return frozenset(t["id"] for t in builtin_terrains()["terrains"])


def builtin_stamp_ids() -> frozenset[str]:
    return frozenset(s["id"] for s in builtin_stamps())


def clean_terrain(payload: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """One of a world's own terrains with the payload's fields laid over it,
    checked. Only the fields a person edits are taken; raises LibraryError."""
    if not isinstance(payload, dict):
        raise LibraryError({"terrain": "A terrain must be an object."})
    merged = {**current, **{key: payload[key] for key in TERRAIN_FIELDS if key in payload}}
    if isinstance(merged.get("name"), str):
        merged["name"] = " ".join(merged["name"].split())
    try:
        return maps.Terrain.model_validate(merged).model_dump(mode="json")
    except ValidationError as exc:
        words = {
            "name": "A terrain needs a name of up to 80 characters.",
            "ramp": "A terrain needs 3 to 6 colours, each # followed by six hex digits.",
            "priority": "The blend priority must be a whole number from 0 to 1000.",
            "outline": "The outline colour must be # followed by six hex digits, or empty.",
            "is_water": "Whether it is water must be yes or no.",
            "keep_above_water": "Whether it stays above water must be yes or no.",
        }
        raise LibraryError({str(error["loc"][0]): words.get(str(error["loc"][0]), error["msg"]) for error in exc.errors()})


def clean_name(name: Any, what: str) -> str:
    name = " ".join(str(name or "").split())
    if not name or len(name) > 80:
        raise LibraryError({"name": f"A {what} needs a name of up to 80 characters."})
    return name


def clean_travel(payload: Any) -> dict[str, Any]:
    """The world's own units and modes of travel, checked as a whole; raises
    LibraryError. A unit or mode without an id is given one; ids are unique, and a
    mode's unit is a built-in unit or one of the units."""
    from pydantic import ValidationError
    from app.models import new_id, slugify
    if not isinstance(payload, dict):
        raise LibraryError({"travel": "Travel must be an object."})
    raw = {key: payload.get(key, []) for key in ("units", "modes")}
    for key in raw:
        if not isinstance(raw[key], list) or not all(isinstance(item, dict) for item in raw[key]):
            raise LibraryError({key: f"The {key} must be a list."})
        taken = {item.get("id") for item in raw[key]}
        fresh = []
        for item in raw[key]:
            item = dict(item)
            if isinstance(item.get("name"), str):
                item["name"] = " ".join(item["name"].split())
            if not item.get("id") and isinstance(item.get("name"), str) and item["name"]:
                # A unit's id is what a map's scale and a mode name it by: at most 20 characters.
                make = (lambda name: f"{slugify(name, 12)}-{uuid.uuid4().hex[:6]}") if key == "units" else new_id
                item["id"] = make(item["name"])
                while item["id"] in taken:
                    item["id"] = make(item["name"])
                taken.add(item["id"])
            fresh.append(item)
        raw[key] = fresh
    try:
        travel = maps.Travel.model_validate(raw)
    except ValidationError as exc:
        raise LibraryError({".".join(str(part) for part in error["loc"]): error["msg"] for error in exc.errors()[:20]})
    errors: dict[str, str] = {}
    if len({u.id for u in travel.units}) != len(travel.units):
        errors["units"] = "Two units have the same id."
    if len({m.id for m in travel.modes}) != len(travel.modes):
        errors["modes"] = "Two modes have the same id."
    known = set(maps.builtin_unit_ids()) | {u.id for u in travel.units}
    for index, mode in enumerate(travel.modes):
        if mode.unit not in known:
            errors[f"modes.{index}.unit"] = "A mode's unit must be a built-in unit or one of this world's units."
    if errors:
        raise LibraryError(errors)
    return travel.model_dump(mode="json")


def builtin_units() -> list[dict[str, Any]]:
    return [{"id": unit_id, "name": name, "km": km} for unit_id, name, km in maps.BUILTIN_UNITS]
