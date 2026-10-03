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


KINDS: dict[str, type[BaseModel]] = {
    "tree": TreeData,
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
