"""What each kind of saved document (other than cards) may hold in its `data`.

A Document's envelope (title, folder, revision) is the same for every kind; only
`data` differs, and it's checked here against the kind's model. Unknown keys are
dropped, so a client can't stash arbitrary data in a file. New kinds (timeline,
canvas) register their model in KINDS.
"""

from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError, model_serializer, model_validator

from app import lexicon, maps
from app.filters import FilterSpec


class ViewBox(BaseModel):
    x: float = 0
    y: float = 0
    k: float = Field(default=1, ge=0.05, le=10)


class TreeData(BaseModel):
    """A saved relation tree: the settings of the relations view, by name."""
    model_config = ConfigDict(extra="ignore")

    mode: Literal["tree", "graph", "outline", "family", "hierarchy"] = "graph"
    focus: str = ""  # centre (tree) or selected (graph) card id; "" = the whole world
    depth: int = Field(default=2, ge=1, le=3)
    hidden_relations: list[str] = Field(default_factory=list)
    hidden_types: list[str] = Field(default_factory=list)
    fields: bool = True  # show relations that come from card-reference fields
    view: ViewBox | None = None
    # Added with the graph's F6 options. Every default draws a tree saved before
    # them exactly as it was: size_by_degree None (never set) means off.
    size_by_degree: bool | None = None  # node size grows with connections
    show_isolated: bool = False         # cards with no relations, in a tray at the edge
    mentions: bool = False              # the mentions layer (app/mentions.py)
    group: str = ""                     # the connected group shown (its smallest card id); "" = all
    tags: list[str] = Field(default_factory=list)  # only cards with any of these tags; [] = all
    scope_filter: str = ""              # only cards a saved filter matches (a "filter" document id)
    # Added with the planning layouts (§24). Missing keys draw as the defaults, so
    # every tree saved before them opens as it did.
    family_parent: str = ""             # the relation read as parent -> child; "" = parent-of
    family_partner: str = ""            # the relation read as partners; "" = partner-of
    family_up: int = Field(default=2, ge=1, le=6)    # generations above the centre card
    family_down: int = Field(default=2, ge=1, le=6)  # and below
    outline_of: Literal["", "family", "hierarchy"] = ""  # the Outline lists this layout's cards too
    hierarchy_relation: str = ""        # the one-way relation read as "inside"; "" = member-of
    hierarchy_flip: bool = False        # read it the other way (its source stands above)
    hierarchy_collapsed: list[str] = Field(default_factory=list)  # cards whose branch is folded


class AxisView(BaseModel):
    """Where a timeline's axis was left: x = screen offset of the time line's 0, in
    px; k = px per year (sequence timelines: px per step)."""
    x: float = 0
    k: float = Field(default=1, gt=0, le=10_000_000)


class TimelineEntry(BaseModel):
    """One event on a timeline. Checked in full by timelines.clean_entry."""
    model_config = ConfigDict(extra="ignore")

    id: str
    title: str = ""
    card_id: str = ""  # the card it's about, if any
    start: dict[str, Any] | None = None  # world dates (world_calendar); None = undated
    end: dict[str, Any] | None = None    # with an end, the entry is a span
    note: str = ""
    lane: str = ""     # entries sharing a lane are drawn on the same row
    place_id: str = ""  # the card where it happens, if any (added in S4; older entries read as "")


class OverlayCard(BaseModel):
    """A card a timeline's overlays follow, and which of its World date fields
    are its birth and (optionally) its death ("" = none chosen)."""
    model_config = ConfigDict(extra="ignore")

    card_id: str
    birth: str = ""
    death: str = ""


class TimelineData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # "dated" places entries by date; "sequence" keeps them in the order of
    # `entries`, evenly spaced, for stories where exact dates don't matter.
    mode: Literal["dated", "sequence"] = "dated"
    entries: list[TimelineEntry] = Field(default_factory=list, max_length=2000)
    # World date field keys whose values on cards are shown automatically.
    card_dates: list[str] = Field(default_factory=list)
    layout: Literal["axis", "list"] = "axis"
    axis: AxisView | None = None
    # Show only entries about this card and cards within `focus_depth` relation
    # steps of it ("" = everything).
    focus: str = ""
    focus_depth: int = Field(default=1, ge=0, le=2)
    # Story plans whose dated scenes show as a read-only lane (S4); [] = none.
    scene_plans: list[str] = Field(default_factory=list, max_length=20)
    # Overlays (S5), all off by default so older timelines draw as they did: the
    # cards followed (at most 8), lifespans with ages, where each card is, the
    # assumption that a card stays where it was last known, the date cursor (a
    # world date; None = no cursor), the checks, and the flags dismissed as "not
    # a conflict" (stable keys, see static/js/overlays.js).
    overlay_cards: list[OverlayCard] = Field(default_factory=list, max_length=8)
    overlay_ages: bool = False
    overlay_locations: bool = False
    overlay_assume: bool = False
    overlay_cursor: dict[str, Any] | None = None
    overlay_checks: bool = False
    overlay_dismissed: list[str] = Field(default_factory=list, max_length=1000)


MAX_COORD = 1_000_000  # canvas units (px at 100%); far beyond any real board


class CanvasView(BaseModel):
    """Where a canvas was left: the screen offset of the board's origin, in px, and
    the zoom (1 = 100%)."""
    x: float = 0
    y: float = 0
    k: float = Field(default=1, ge=0.1, le=3)


# The kinds of item a canvas holds (§25). A card's item and a note have always been
# told apart by `card_id`, so their `type` is implied and never written; the other
# kinds write theirs. A kind is refused until its phase builds it.
CANVAS_ITEM_TYPES = ("card", "note", "connector", "frame", "checklist", "stroke")
CANVAS_LATER_TYPES: tuple[str, ...] = ()  # every kind is built (P6 the last)
SHAPE_TOOLS = ("rect", "ellipse", "line", "arrow")  # two points: where the drag began and ended
MAX_CANVAS_ITEMS = 1000    # everything but strokes (cards, notes, frames, checklists, connectors)
MAX_CANVAS_STROKES = 3000  # pen lines and shapes, counted apart (the user's choice, §25)
MAX_STROKE_POINTS = 1000   # after simplification
MAX_CANVAS_SIZE = 20_000   # canvas units, for a frame's or note's width and height

# Which fields each kind uses beyond id, x, y and locked. The others are reset to
# their defaults, and only values other than the default are written, so a canvas
# of cards and notes saves as it always did.
CANVAS_FIELDS: dict[str, frozenset[str]] = {
    "card": frozenset({"card_id", "tone", "size", "labels"}),
    "note": frozenset({"card_id", "text", "tone", "w", "h", "labels", "format"}),
    "connector": frozenset({"from_id", "to_id", "from_x", "from_y", "to_x", "to_y", "label", "arrow", "shape", "dashed", "tone"}),
    "frame": frozenset({"title", "w", "h", "folded", "tone"}),
    "checklist": frozenset({"title", "lines", "w", "tone", "labels"}),
    "stroke": frozenset({"tool", "points", "w", "h", "width", "tone", "dashed"}),
}


class ChecklistLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: str = Field(default="", max_length=500)
    done: bool = False


class NoteFormat(BaseModel):
    """A note's formatting (P5), over its plain `text`, which search, mentions and
    export read as before: spans of bold or italics by character offsets, and the
    kind of each line ("" plain, "h" heading, "b" bullet)."""
    model_config = ConfigDict(extra="ignore")

    bold: list[tuple[int, int]] = Field(default_factory=list, max_length=500)
    italic: list[tuple[int, int]] = Field(default_factory=list, max_length=500)
    lines: list[Literal["", "h", "b"]] = Field(default_factory=list, max_length=2000)

    @model_serializer(mode="wrap")
    def _only_what_is_set(self, handler):
        return {k: v for k, v in handler(self).items() if v}


def fit_format(text: str, fmt: "NoteFormat | None") -> "NoteFormat | None":
    """A note's formatting fitted to its text (offsets count characters, as Python
    does: the client counts code points too): spans inside the text, sorted and
    merged, a kind for each line at most, and None when nothing is formatted."""
    if fmt is None:
        return None
    n = len(text)

    def spans(raw: list[tuple[int, int]]) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for a, b in sorted((max(0, min(a, n)), max(0, min(b, n))) for a, b in raw):
            if a >= b:
                continue
            if out and a <= out[-1][1]:
                out[-1] = (out[-1][0], max(out[-1][1], b))
            else:
                out.append((a, b))
        return out

    lines = list(fmt.lines[:text.count("\n") + 1])
    while lines and not lines[-1]:
        lines.pop()  # plain lines at the end needn't be written
    bold, italic = spans(fmt.bold), spans(fmt.italic)
    if not bold and not italic and not lines:
        return None
    return NoteFormat(bold=bold, italic=italic, lines=lines)


class CanvasItem(BaseModel):
    """One thing on a canvas: a card placed on it, a note (an item with no card,
    holding its own text), a connector, a frame, a checklist or a pen stroke (§25).
    Checked in full by canvases.check_canvas; see CANVAS_FIELDS for who uses what."""
    model_config = ConfigDict(extra="ignore")

    id: str
    type: str = ""        # read as "card" with a card_id, else "note"
    card_id: str = ""
    text: str = ""
    x: int = Field(default=0, ge=-MAX_COORD, le=MAX_COORD)
    y: int = Field(default=0, ge=-MAX_COORD, le=MAX_COORD)
    locked: bool = False  # a locked item isn't moved, edited or taken off
    tone: int = Field(default=0, ge=0, le=6)          # 0: the default look; 1–6: --tone-1…6
    size: Literal["", "small", "large"] = ""          # a card's tile ("" medium, as always)
    labels: list[str] = Field(default_factory=list, max_length=12)  # the world's status labels (P5)
    w: int = Field(default=0, ge=0, le=MAX_CANVAS_SIZE)  # 0: as drawn (a note's own width)
    h: int = Field(default=0, ge=0, le=MAX_CANVAS_SIZE)
    format: NoteFormat | None = None
    # connector: each end an item, or a point when its id is ""
    from_id: str = ""
    to_id: str = ""
    from_x: int = Field(default=0, ge=-MAX_COORD, le=MAX_COORD)
    from_y: int = Field(default=0, ge=-MAX_COORD, le=MAX_COORD)
    to_x: int = Field(default=0, ge=-MAX_COORD, le=MAX_COORD)
    to_y: int = Field(default=0, ge=-MAX_COORD, le=MAX_COORD)
    label: str = Field(default="", max_length=200)
    arrow: Literal["none", "end", "both"] = "end"
    shape: Literal["straight", "curved", "elbow"] = "straight"
    dashed: bool = False
    # frame and checklist
    title: str = Field(default="", max_length=200)
    folded: bool = False
    lines: list[ChecklistLine] = Field(default_factory=list, max_length=100)
    # stroke: points relative to (x, y)
    tool: Literal["pen", "highlighter", "rect", "ellipse", "line", "arrow"] = "pen"
    points: list[tuple[int, int]] = Field(default_factory=list, max_length=MAX_STROKE_POINTS)
    width: int = Field(default=3, ge=1, le=40)

    @model_validator(mode="after")
    def _known_type(self):
        if self.type in ("", "card", "note"):
            self.type = "card" if self.card_id else "note"
        elif self.type in CANVAS_LATER_TYPES:
            raise ValueError(f"Canvas items of type “{self.type}” can't be saved yet.")
        elif self.type not in CANVAS_ITEM_TYPES:
            raise ValueError("Unknown kind of canvas item.")
        mine = CANVAS_FIELDS[self.type]
        for name, field in type(self).model_fields.items():
            if name in ("id", "type", "x", "y", "locked") or name in mine:
                continue
            default = field.get_default(call_default_factory=True)
            if getattr(self, name) != default:
                setattr(self, name, default)
        if self.type == "connector" and self.from_id and self.from_id == self.to_id:
            raise ValueError("A connector can't join an item to itself.")
        if self.type == "frame" and (self.w < 40 or self.h < 40):
            raise ValueError("A frame is at least 40 units wide and high.")
        if self.type == "note":
            self.format = fit_format(self.text, self.format)
        if self.type == "stroke":
            self._fit_stroke()
        return self

    def _fit_stroke(self) -> None:
        """A pen line has 1 to 1,000 points, a shape exactly 2; the points are moved so
        the smallest x and y are 0 (x and y moving the other way), and w and h are
        their extent, so the stroke's box is (x, y, w, h)."""
        if self.tool in SHAPE_TOOLS:
            if len(self.points) != 2:
                raise ValueError("A shape has two points: where it starts and where it ends.")
        elif not self.points:
            raise ValueError("A pen stroke needs at least one point.")
        mx = min(p[0] for p in self.points)
        my = min(p[1] for p in self.points)
        if mx or my:
            self.points = [(px - mx, py - my) for px, py in self.points]
            self.x = max(-MAX_COORD, min(MAX_COORD, self.x + mx))
            self.y = max(-MAX_COORD, min(MAX_COORD, self.y + my))
        self.w = min(MAX_CANVAS_SIZE, max(p[0] for p in self.points))
        self.h = min(MAX_CANVAS_SIZE, max(p[1] for p in self.points))

    @model_serializer(mode="wrap")
    def _only_what_it_needs(self, handler):
        data = handler(self)
        fields = type(self).model_fields
        out = {"id": data["id"]}
        if self.type in ("card", "note"):
            out["card_id"] = data["card_id"]
            if self.type == "note":
                out["text"] = data["text"]
        else:
            out["type"] = self.type
        out["x"], out["y"] = data["x"], data["y"]
        if self.locked:
            out["locked"] = True
        for name in sorted(CANVAS_FIELDS[self.type] - {"card_id", "text"}):
            if getattr(self, name) != fields[name].get_default(call_default_factory=True):
                out[name] = data[name]
        return out


class CanvasData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Each card at most once; later items are drawn on top of earlier ones.
    # The limits by kind are checked in canvases.check_canvas.
    items: list[CanvasItem] = Field(default_factory=list, max_length=MAX_CANVAS_ITEMS + MAX_CANVAS_STROKES)
    view: CanvasView | None = None
    show_relations: bool = True  # draw relation lines between the cards on it
    # P4, saved per canvas, all off by default.
    snap_grid: bool = False
    snap_items: bool = False
    show_minimap: bool = False

    @model_serializer(mode="wrap")
    def _settings_only_when_on(self, handler):
        data = handler(self)  # a canvas with none of them on is written as it always was
        for key in ("snap_grid", "snap_items", "show_minimap"):
            if not data.get(key):
                data.pop(key, None)
        return data


class PlanScene(BaseModel):
    """One scene of a story plan. Checked in full by plans.clean_scene."""
    model_config = ConfigDict(extra="ignore")

    id: str
    title: str = ""
    note: str = ""
    status: str = ""   # one of the plan's statuses, or a removed one it kept
    pov: str = ""      # the point-of-view card, if any
    place: str = ""    # the card where it happens, if any
    cards: list[str] = Field(default_factory=list, max_length=40)  # cards present
    start: dict[str, Any] | None = None  # world dates, as on timeline entries
    end: dict[str, Any] | None = None


class PlanChapter(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    title: str = ""  # optional: an untitled chapter reads "Chapter n"
    note: str = ""
    scenes: list[PlanScene] = Field(default_factory=list)


def _default_statuses() -> list[str]:
    from app.plans import DEFAULT_STATUSES  # plans imports timelines, which imports models
    return list(DEFAULT_STATUSES)


class Ornament(BaseModel):
    """A plan's scene-break ornament: a picture already attached to a card, by reference.
    If the card or picture is gone, the text marker is used."""
    model_config = ConfigDict(extra="ignore")

    card_id: str = Field(min_length=1, max_length=200)
    image_id: str = Field(min_length=1, max_length=200)
    scale: int = Field(default=1, ge=1, le=4)  # whole numbers: it's pixel art


class PlanData(BaseModel):
    """A story plan: chapters of scenes in telling order. Numbers ("3.2") come
    from that order and are never stored."""
    model_config = ConfigDict(extra="ignore")

    statuses: list[str] = Field(default_factory=_default_statuses)
    chapters: list[PlanChapter] = Field(default_factory=list, max_length=500)
    # How the planner shows it (changed through the ordinary document PATCH).
    view: Literal["board", "outline", "matrix"] = "board"
    order: Literal["telling", "story"] = "telling"   # the outline's order: as told, or by date
    ornament: Ornament | None = None   # drawn for scene breaks instead of the text marker
    hidden_statuses: list[str] = Field(default_factory=list)  # the board's status filter; "" = statuses not in the list
    # The Matrix (cards by chapters): which cards (a type, a tag, a saved filter's
    # cards; "" = any), their order, and whether gaps are marked.
    matrix_type: str = Field(default="", max_length=80)
    matrix_tag: str = Field(default="", max_length=40)
    matrix_filter: str = Field(default="", max_length=80)
    matrix_sort: Literal["first", "count", "title"] = "first"
    matrix_gaps: bool = False
    # Whether the Matrix also shows where each card is written in the chapters'
    # text (manuscript, M5). Optional: older plans read it as on.
    matrix_written: bool = True

    @model_serializer(mode="wrap")
    def _without_unset_ornament(self, handler):
        # A plan with no ornament stores nothing new: its file stays as it was.
        data = handler(self)
        if data.get("ornament") is None:
            data.pop("ornament", None)
        return data


class GlyphRow(BaseModel):
    """Latin letters (1-4) drawn as one glyph slot of a built-in script."""
    model_config = ConfigDict(extra="ignore")

    seq: StrictStr
    slot: StrictInt


class FontRow(BaseModel):
    """Latin letters (1-4) written as `out`, text the uploaded font draws."""
    model_config = ConfigDict(extra="ignore")

    seq: StrictStr
    out: StrictStr


class LetterMaps(BaseModel):
    # One map per kind of script, so switching between a built-in script and a font
    # never loses either. Checked in full by validation.check_language_data.
    glyph: list[GlyphRow] = Field(default_factory=lambda: [GlyphRow(**r) for r in lexicon.default_glyph_map()])
    font: list[FontRow] = Field(default_factory=lambda: [FontRow(**r) for r in lexicon.default_font_map()])


class LanguageIcon(BaseModel):
    """An uploaded picture: the original and its 4:5 thumbnail, in the language's files."""
    id: str
    file: str
    thumb_file: str
    width: int = 0
    height: int = 0
    original_name: str = ""


class LanguageFont(BaseModel):
    """An uploaded font. Its character list is cached beside it (<id>.chars.json)."""
    id: str
    file: str
    format: Literal["ttf", "otf", "woff", "woff2"]
    size: int = 0
    original_name: str = ""
    family_name: str = ""
    glyph_count: int = 0
    char_count: int = 0


class LanguageData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    script: StrictStr = "none"  # a built-in script id, "none" (Latin letters only) or "font"
    letter_maps: LetterMaps = Field(default_factory=LetterMaps)
    # Adjacent glyph slots drawn as one fused unit (built-in scripts only).
    fused_pairs: list[tuple[StrictInt, StrictInt]] = Field(default_factory=list)
    detect: bool = False  # mark this language's words wherever the user writes
    icon: LanguageIcon | None = None
    font: LanguageFont | None = None


KINDS: dict[str, type[BaseModel]] = {
    "tree": TreeData,
    "timeline": TimelineData,
    "canvas": CanvasData,
    "language": LanguageData,
    # A saved filter: the spec itself (app/filters.py), run live when it's opened.
    "filter": FilterSpec,
    "plan": PlanData,
    # A painted map: the manifest (app/maps.py). Its cells and overlays are files of their own.
    "map": maps.MapData,
}

# Data keys that only their own endpoints may change (a whole-list PATCH would let
# one window overwrite entries another window just added; file references must
# only ever name files the upload endpoints wrote).
MANAGED: dict[str, set[str]] = {
    "timeline": {"entries"},
    "canvas": {"items"},
    "language": {"icon", "font"},
    # Renaming a status renames it on scenes too, so the list has its own endpoint.
    "plan": {"chapters", "statuses"},
    "map": maps.MANAGED,
}


def _check_language(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    from app.validation import check_language_data  # validation imports app.lexicon too
    return check_language_data(data)


def _check_canvas(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    from app.canvases import check_canvas  # canvases builds on this module
    return check_canvas(data)


def _check_plan(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    from app.plans import check_plan
    return check_plan(data)


# Rules beyond the model's types: (data) -> (cleaned data, {error key: message}).
CHECKS: dict[str, Callable[[dict[str, Any]], tuple[dict[str, Any], dict[str, str]]]] = {
    "language": _check_language,
    "plan": _check_plan,
    "map": maps.check_map,
    "canvas": _check_canvas,
}


class InvalidDocumentData(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__("invalid document data")
        self.errors = errors


def clean_data(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """The kind's data with defaults filled in; raises InvalidDocumentData."""
    model = KINDS[kind]
    try:
        cleaned = model.model_validate(data).model_dump(mode="json")
    except ValidationError as exc:
        raise InvalidDocumentData({
            "data." + ".".join(str(part) for part in error["loc"]): error["msg"]
            for error in exc.errors()
        })
    if kind in CHECKS:
        cleaned, errors = CHECKS[kind](cleaned)
        if errors:
            raise InvalidDocumentData(errors)
    return cleaned
