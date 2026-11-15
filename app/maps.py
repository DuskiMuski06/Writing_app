"""Painted maps: what a map's files may hold, and the arithmetic of its size.

A map is a document of kind "map". Its `data` is the manifest (MapData): the
size in cells, the tables that give meaning to the numbers painted in its cells,
and where it was left. The cells themselves are in region files
(app/map_format.py) and the things placed on top are in overlays.json
(Overlays), both in the map's own folder (storage/maps.py). Each world's
terrains are in map_library/terrains.json (TerrainLibrary).

Fields are added phase by phase with defaults, so a map saved before a field
existed reads as it always did.
"""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.map_format import CHUNK
from app.models import check_color

MIN_SIDE, MAX_SIDE = 64, 4096     # cells
DEFAULT_SIDE = 512
# Whole numbers at 100% and above, so every cell is a whole number of screen
# pixels; below 100% the picture is shrunk by halves.
ZOOMS = (0.125, 0.25, 0.5, 1, 2, 3, 4, 6, 8, 12, 16)
ANCHORS = ("nw", "n", "ne", "w", "c", "e", "sw", "s", "se")
LIGHTS = ("n", "ne", "e", "se", "s", "sw", "w", "nw")
MAX_TERRAINS = 255        # a cell's terrain is one byte; 0 means unpainted
MAX_TERRITORY = 65535     # a cell's territory is two bytes; 0 means none
MAX_STAMPS = 100_000
MAX_STAMP_SIDE = 128      # cells: the largest a stamp's picture can be
MAX_PINS = 10_000         # in one overlay layer
MAX_LAYERS = 64
MAX_RIVERS = 5000
MAX_RIVER_POINTS = 20_000
MAX_RIVER_WIDTH = 8       # cells
SHADE_BANDS = (0, 2, 3, 4, 5)   # 0: no hillshade
MAX_CONTOUR = 64          # levels between contour lines; 0: none

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,80}$")


def _id(value: str, what: str, allow_empty: bool = True) -> str:
    value = str(value or "")
    if value == "" and allow_empty:
        return value
    if not _ID.match(value):
        raise ValueError(f"{what} isn't a valid id")
    return value


def _color(value: str | None) -> str:
    return check_color(value) or ""


MAX_PATTERN_SIDE = 32     # px: the largest a terrain's pattern can be
LIBRARY_PICTURE = re.compile(r"^[a-f0-9]{12}\.png$")   # only names the app itself gives an upload


def _library_picture(value: str) -> str:
    value = str(value or "")
    if value and not LIBRARY_PICTURE.match(value):
        raise ValueError("not a picture the app stored")
    return value


class MapView(BaseModel):
    """Where a map was left: the cell at the middle of the view, and the zoom."""
    x: float = Field(default=0, ge=-MAX_SIDE, le=2 * MAX_SIDE)
    y: float = Field(default=0, ge=-MAX_SIDE, le=2 * MAX_SIDE)
    zoom: float = 1

    @field_validator("zoom")
    @classmethod
    def _a_step(cls, value: float) -> float:
        return min(ZOOMS, key=lambda z: abs(z - value))


class Territory(BaseModel):
    """What a number painted on the political layer stands for."""
    model_config = ConfigDict(extra="ignore")

    id: int = Field(ge=1, le=MAX_TERRITORY)
    card_id: str = ""
    color: str = ""

    @field_validator("card_id")
    @classmethod
    def _card(cls, value: str) -> str:
        return _id(value, "card_id")

    @field_validator("color", mode="before")
    @classmethod
    def _hex(cls, value: Any) -> str:
        return _color(value)


class MapData(BaseModel):
    """A map's manifest: the `data` of a document of kind "map"."""
    model_config = ConfigDict(extra="ignore")

    width: int = Field(default=DEFAULT_SIDE, ge=MIN_SIDE, le=MAX_SIDE)    # cells
    height: int = Field(default=DEFAULT_SIDE, ge=MIN_SIDE, le=MAX_SIDE)
    # What a cell reads as where nothing was ever painted (an absent chunk).
    default_elevation: int = Field(default=128, ge=0, le=255)
    sea_level: int = Field(default=0, ge=0, le=255)     # 0: nothing is below it
    light: Literal["n", "ne", "e", "se", "s", "sw", "w", "nw"] = "nw"
    # Hillshade: how many steps of light and shadow slopes are drawn in (0: none).
    shade_bands: int = Field(default=3, ge=0, le=5)
    contour_every: int = Field(default=0, ge=0, le=MAX_CONTOUR)   # a line every n levels; 0: none
    seed: int = Field(default=0, ge=0, le=0xFFFFFFFF)   # varies the texture from map to map
    # A cell's terrain byte n (1 to 255) is terrains[n - 1], an id in the world's
    # terrain library. Entries are only ever added, so painted cells keep their meaning.
    terrains: list[str] = Field(default_factory=list, max_length=MAX_TERRAINS)
    territories: list[Territory] = Field(default_factory=list, max_length=MAX_TERRITORY)
    parent_map_id: str = ""
    view: MapView | None = None
    grid: bool = False   # cell lines when zoomed far in

    @field_validator("shade_bands")
    @classmethod
    def _bands(cls, value: int) -> int:
        if value not in SHADE_BANDS:
            raise ValueError("shade_bands must be 0 (none) or 2 to 5")
        return value

    @field_validator("contour_every")
    @classmethod
    def _contours(cls, value: int) -> int:
        if value == 1:
            raise ValueError("contour_every must be 0 (none) or 2 to 64")
        return value

    @field_validator("terrains")
    @classmethod
    def _terrain_ids(cls, value: list[str]) -> list[str]:
        return [_id(v, "a terrain", allow_empty=False) for v in value]

    @field_validator("parent_map_id")
    @classmethod
    def _parent(cls, value: str) -> str:
        return _id(value, "parent_map_id")


def check_map(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Rules beyond the model's types (doc_kinds.CHECKS)."""
    errors: dict[str, str] = {}
    ids = [t["id"] for t in data.get("territories", [])]
    if len(ids) != len(set(ids)):
        errors["data.territories"] = "Two territories have the same number."
    return data, errors


# Only their own endpoints change these: the size goes with the region files
# (resize), the tables with what's painted, the parent with a check for loops.
MANAGED = {"width", "height", "seed", "terrains", "territories", "parent_map_id"}


def chunks_across(cells: int) -> int:
    """How many chunks hold this many cells (maps are stored padded to whole chunks)."""
    return -(-cells // CHUNK)


def clean_side(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not MIN_SIDE <= value <= MAX_SIDE:
        raise ValueError(f"The {what} must be a whole number from {MIN_SIDE} to {MAX_SIDE} cells.")
    return value


def anchor_offset(anchor: str, old: int, new: int, axis: int) -> int:
    """Where the old picture's first cell lands in the new size, along one axis
    (0 = across, 1 = down), for one of the nine anchors. Negative when cropping."""
    if anchor not in ANCHORS:
        raise ValueError("Unknown anchor.")
    letters = anchor if anchor != "c" else ""
    near, far = ("w", "e") if axis == 0 else ("n", "s")
    if near in letters:
        return 0
    if far in letters:
        return new - old
    return (new - old) // 2


# --- overlays.json ---

class StampInstance(BaseModel):
    """One stamp placed on the map: a library stamp, with its top-left cell."""
    model_config = ConfigDict(extra="ignore")

    id: str
    stamp: str
    x: int = Field(ge=-MAX_SIDE, le=2 * MAX_SIDE)
    y: int = Field(ge=-MAX_SIDE, le=2 * MAX_SIDE)
    flip: bool = False

    @field_validator("id", "stamp")
    @classmethod
    def _ids(cls, value: str) -> str:
        return _id(value, "a stamp's id", allow_empty=False)


class Pin(BaseModel):
    """A marker at a point (in cells; fractions allowed), linked to a card or to
    another map, or to nothing."""
    model_config = ConfigDict(extra="ignore")

    id: str
    x: float = Field(ge=0, le=MAX_SIDE)
    y: float = Field(ge=0, le=MAX_SIDE)
    icon: str = ""
    color: str = ""
    card_id: str = ""
    map_id: str = ""

    @field_validator("id")
    @classmethod
    def _own(cls, value: str) -> str:
        return _id(value, "a pin's id", allow_empty=False)

    @field_validator("icon", "card_id", "map_id")
    @classmethod
    def _refs(cls, value: str) -> str:
        return _id(value, "a pin's link")

    @field_validator("color", mode="before")
    @classmethod
    def _hex(cls, value: Any) -> str:
        return _color(value)


class River(BaseModel):
    """A river: a line through cells (their whole-number places), drawn `width`
    cells wide over the ground and under the stamps."""
    model_config = ConfigDict(extra="ignore")

    id: str
    points: list[tuple[int, int]] = Field(min_length=1, max_length=MAX_RIVER_POINTS)
    width: int = Field(default=1, ge=1, le=MAX_RIVER_WIDTH)

    @field_validator("id")
    @classmethod
    def _own(cls, value: str) -> str:
        return _id(value, "a river's id", allow_empty=False)

    @field_validator("points")
    @classmethod
    def _places(cls, value: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if any(not (-MAX_SIDE <= c <= 2 * MAX_SIDE) for point in value for c in point):
            raise ValueError("a river's point is too far outside the map")
        return value


class OverlayLayer(BaseModel):
    """A layer of things placed over the painted map. Later layers are drawn on top."""
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str = Field(default="", max_length=120)
    visible: bool = True
    locked: bool = False
    opacity: float = Field(default=1, ge=0, le=1)
    pins: list[Pin] = Field(default_factory=list, max_length=MAX_PINS)

    @field_validator("id")
    @classmethod
    def _own(cls, value: str) -> str:
        return _id(value, "a layer's id", allow_empty=False)


class Overlays(BaseModel):
    model_config = ConfigDict(extra="ignore")

    revision: int = Field(default=0, ge=0)   # a stale save is refused against it
    layers: list[OverlayLayer] = Field(default_factory=list, max_length=MAX_LAYERS)
    stamps: list[StampInstance] = Field(default_factory=list, max_length=MAX_STAMPS)
    rivers: list[River] = Field(default_factory=list, max_length=MAX_RIVERS)


class InvalidOverlays(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__("invalid overlays")
        self.errors = errors


def clean_overlays(data: Any) -> dict[str, Any]:
    """The overlays with defaults filled in; raises InvalidOverlays. Ids must be
    unique among layers, among stamps, and among a layer's pins."""
    from pydantic import ValidationError
    if not isinstance(data, dict):
        raise InvalidOverlays({"overlays": "The overlays must be an object."})
    try:
        overlays = Overlays.model_validate(data)
    except ValidationError as exc:
        raise InvalidOverlays({
            ".".join(str(part) for part in error["loc"]): error["msg"] for error in exc.errors()[:20]
        })
    errors: dict[str, str] = {}
    if len({layer.id for layer in overlays.layers}) != len(overlays.layers):
        errors["layers"] = "Two layers have the same id."
    if len({stamp.id for stamp in overlays.stamps}) != len(overlays.stamps):
        errors["stamps"] = "Two stamps have the same id."
    if len({river.id for river in overlays.rivers}) != len(overlays.rivers):
        errors["rivers"] = "Two rivers have the same id."
    for index, layer in enumerate(overlays.layers):
        if len({pin.id for pin in layer.pins}) != len(layer.pins):
            errors[f"layers.{index}.pins"] = "Two pins have the same id."
    if errors:
        raise InvalidOverlays(errors)
    return overlays.model_dump(mode="json")


# --- map_library/terrains.json ---

class Terrain(BaseModel):
    """One terrain of a world's library. `ramp` is its colours from dark to light."""
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str = Field(min_length=1, max_length=80)
    ramp: list[str] = Field(min_length=3, max_length=6)
    priority: int = Field(default=0, ge=0, le=1000)   # the higher one's edge is drawn over the lower
    is_water: bool = False
    # Land that stays dry below the sea level (a polder, a low plain): the sea
    # doesn't cover it. Only for land; water terrains ignore it.
    keep_above_water: bool = False
    outline: str = ""   # "" = none: the edge is a mix of both terrains instead
    # An uploaded picture repeated over the terrain instead of the ramp's texture
    # (map_library/patterns/<file>); the ramp still colours its edges.
    pattern: str = ""

    @field_validator("id")
    @classmethod
    def _own(cls, value: str) -> str:
        return _id(value, "a terrain's id", allow_empty=False)

    @field_validator("pattern")
    @classmethod
    def _picture(cls, value: str) -> str:
        return _library_picture(value)

    @field_validator("ramp")
    @classmethod
    def _colors(cls, value: list[str]) -> list[str]:
        cleaned = [check_color(v) for v in value]
        if not all(cleaned):
            raise ValueError("every colour must be # followed by six hex digits")
        return cleaned

    @field_validator("outline", mode="before")
    @classmethod
    def _hex(cls, value: Any) -> str:
        return _color(value)


class TerrainLibrary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    terrains: list[Terrain] = Field(default_factory=list, max_length=2000)


# --- map_library/stamps.json ---

class Stamp(BaseModel):
    """One of a world's own stamps: an uploaded picture, one of its pixels a cell
    (map_library/stamps/<file>). The built-in stamps are the app's own data."""
    model_config = ConfigDict(extra="ignore")

    id: str
    name: str = Field(min_length=1, max_length=80)
    file: str
    width: int = Field(ge=1, le=MAX_STAMP_SIDE)
    height: int = Field(ge=1, le=MAX_STAMP_SIDE)

    @field_validator("id")
    @classmethod
    def _own(cls, value: str) -> str:
        return _id(value, "a stamp's id", allow_empty=False)

    @field_validator("file")
    @classmethod
    def _picture(cls, value: str) -> str:
        if not value:
            raise ValueError("a stamp needs its picture")
        return _library_picture(value)


class StampLibrary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    stamps: list[Stamp] = Field(default_factory=list, max_length=2000)
