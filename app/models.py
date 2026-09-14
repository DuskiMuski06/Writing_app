import re
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(value: str, max_length: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:max_length].strip("-") or "untitled"


def new_id(name: str) -> str:
    # Slug-based so the data directory stays browsable and hand-editable. The id is
    # frozen at creation, so a later rename leaves the filename showing the old title.
    return f"{slugify(name)}-{uuid.uuid4().hex[:6]}"


class FieldKind(str, Enum):
    TEXT = "text"
    LONGTEXT = "longtext"
    NUMBER = "number"
    SELECT = "select"
    MULTISELECT = "multiselect"
    DATE = "date"
    BOOLEAN = "boolean"
    CARD_REF = "card_ref"


class FieldDef(BaseModel):
    key: str
    label: str
    kind: FieldKind = FieldKind.TEXT
    required: bool = False
    help: str = ""
    options: list[str] = Field(default_factory=list)
    ref_types: list[str] = Field(default_factory=list)


class CardType(BaseModel):
    id: str
    name: str
    icon: str = ""
    # CSS colour for badges and accents; blank derives a stable colour from the id.
    color: str = ""
    description: str = ""
    fields: list[FieldDef] = Field(default_factory=list)

    def field(self, key: str) -> FieldDef | None:
        return next((f for f in self.fields if f.key == key), None)


class Link(BaseModel):
    target_card_id: str
    relation: str


class Card(BaseModel):
    id: str
    type: str
    title: str
    description: str = ""
    fields: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)


class World(BaseModel):
    id: str
    name: str
    description: str = ""
    card_types: list[CardType] = Field(default_factory=list)
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

    def card_type(self, type_id: str) -> CardType | None:
        return next((t for t in self.card_types if t.id == type_id), None)


class WorldSummary(BaseModel):
    id: str
    name: str
    description: str = ""
    card_count: int = 0
    updated_at: str = ""
