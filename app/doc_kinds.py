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
    view: ViewBox | None = None


KINDS: dict[str, type[BaseModel]] = {
    "tree": TreeData,
    "timeline": TimelineData,
}

# Data keys that only their own endpoints may change (a whole-list PATCH would let
# one window overwrite entries another window just added).
MANAGED: dict[str, set[str]] = {
    "timeline": {"entries"},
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
