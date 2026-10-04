"""What each kind of saved document (other than cards) may hold in its `data`.

A Document's envelope (title, folder, revision) is the same for every kind; only
`data` differs, and it's checked here against the kind's model. Unknown keys are
dropped, so a client can't stash arbitrary data in a file. New kinds (timeline,
canvas) register their model in KINDS.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ViewBox(BaseModel):
    x: float = 0
    y: float = 0
    k: float = Field(default=1, ge=0.05, le=10)


class TreeData(BaseModel):
    """A saved relation tree: the settings of the relations view, by name."""
    model_config = ConfigDict(extra="ignore")

    mode: Literal["tree", "graph", "outline"] = "graph"
    focus: str = ""  # centre (tree) or selected (graph) card id; "" = the whole world
    depth: int = Field(default=2, ge=1, le=3)
    hidden_relations: list[str] = Field(default_factory=list)
    hidden_types: list[str] = Field(default_factory=list)
    fields: bool = True  # show relations that come from card-reference fields
    view: ViewBox | None = None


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


MAX_COORD = 1_000_000  # canvas units (px at 100%); far beyond any real board


class CanvasView(BaseModel):
    """Where a canvas was left: the screen offset of the board's origin, in px, and
    the zoom (1 = 100%)."""
    x: float = 0
    y: float = 0
    k: float = Field(default=1, ge=0.1, le=3)


class CanvasItem(BaseModel):
    """A card placed on a canvas. Checked in full by canvases.clean_position."""
    model_config = ConfigDict(extra="ignore")

    id: str
    card_id: str
    x: int = Field(ge=-MAX_COORD, le=MAX_COORD)
    y: int = Field(ge=-MAX_COORD, le=MAX_COORD)


class CanvasData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Each card at most once; later items are drawn on top of earlier ones.
    items: list[CanvasItem] = Field(default_factory=list, max_length=1000)
    view: CanvasView | None = None
    show_relations: bool = True  # draw relation lines between the cards on it


KINDS: dict[str, type[BaseModel]] = {
    "tree": TreeData,
    "timeline": TimelineData,
    "canvas": CanvasData,
}

# Data keys that only their own endpoints may change (a whole-list PATCH would let
# one window overwrite entries another window just added).
MANAGED: dict[str, set[str]] = {
    "timeline": {"entries"},
    "canvas": {"items"},
}


class InvalidDocumentData(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__("invalid document data")
        self.errors = errors


def clean_data(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    """The kind's data with defaults filled in; raises InvalidDocumentData."""
    model = KINDS[kind]
    try:
        return model.model_validate(data).model_dump(mode="json")
    except ValidationError as exc:
        raise InvalidDocumentData({
            "data." + ".".join(str(part) for part in error["loc"]): error["msg"]
            for error in exc.errors()
        })
