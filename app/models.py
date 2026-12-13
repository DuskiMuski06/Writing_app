import re
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app import schema_upgrade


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
    WORLD_DATE = "world_date"  # a date in the world's own calendar (app/world_calendar.py)
    CARD_REFS = "card_refs"    # several cards, a list of ids (app/cardrefs.py reads both kinds)


class FieldDef(BaseModel):
    key: str
    label: str
    kind: FieldKind = FieldKind.TEXT
    required: bool = False
    help: str = ""
    options: list[str] = Field(default_factory=list)
    # An option's colour: a tone key "tone-1"…"tone-6" (follows the style) or
    # "#rrggbb". Options without one show a neutral chip.
    option_colors: dict[str, str] = Field(default_factory=dict)
    # For card_ref and card_refs: the types it may point at ([] = any). A parent
    # type includes its subtypes (cardrefs.expand_types).
    ref_types: list[str] = Field(default_factory=list)


HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def check_color(value: str | None) -> str | None:
    """A custom type colour: None (or empty) for none, else "#rrggbb", stored lower case."""
    if value is None or value == "":
        return None
    if not HEX_COLOR.match(value):
        raise ValueError("colour must be # followed by six hex digits")
    return value.lower()


class CardType(BaseModel):
    id: str
    name: str
    icon: str = ""
    # Which quick-pick tone (--tone-1 … --tone-6, one set per style in theme.css)
    # marks this type; 0 picks one from the id.
    tone: int = Field(default=0, ge=0, le=schema_upgrade.TONE_COUNT)
    # Any colour instead, "#rrggbb" in lower case. When set it wins over the tone;
    # picking a tone or Auto clears it. The app derives readable variants for
    # display (js/tones.js) and never changes the stored value.
    color: str | None = None
    description: str = ""
    fields: list[FieldDef] = Field(default_factory=list)
    # The id of another top-level type when this is a subtype (one level only).
    parent: str = ""

    # Schema-1 types (a hex colour, no tone) are upgraded with their world
    # (schema_upgrade.upgrade_world), never here: a new type built with a custom
    # colour and the default tone would look the same and lose its colour.

    @field_validator("color")
    @classmethod
    def _hex_color(cls, value: str | None) -> str | None:
        return check_color(value)

    @property
    def resolved_tone(self) -> int:
        return self.tone or schema_upgrade.default_tone(self.id)

    def field(self, key: str) -> FieldDef | None:
        return next((f for f in self.fields if f.key == key), None)


class Link(BaseModel):
    target_card_id: str
    # A relation type's id ("located-in"), one of its inverse readings ("child-of",
    # read backwards), or free text for a one-off relation. See app/relations.py.
    relation: str


class RelationType(BaseModel):
    """How a named relation between two cards reads, from either end."""
    id: str
    label: str
    # How it reads from the other card's side ("contains" for "located in"). Blank
    # shows the label with a reversed arrow instead. Unused when symmetric.
    inverse: str = ""
    # Reads the same both ways ("ally of"): drawn without an arrow, stored once.
    symmetric: bool = False


class StatusLabel(BaseModel):
    """A label the user made for this world (§25, P5), put on canvas tiles, notes and
    checklists. None are built in."""
    id: str
    name: str = Field(min_length=1, max_length=40)
    tone: int = Field(default=0, ge=0, le=6)  # 0: no colour; 1–6: --tone-1…6


class CardImage(BaseModel):
    id: str
    # Relative to the card's image folder, so moving the data directory never breaks it.
    file: str
    original_name: str = ""
    caption: str = ""
    width: int = 0
    height: int = 0
    added_at: str = Field(default_factory=utcnow)

    @property
    def thumb_file(self) -> str:
        return f"{self.id}.thumb.webp"


class Section(BaseModel):
    """A card section before schema 3 (now a text block), and the shape the
    dictionary's words still use. Kept for reading old data."""
    id: str = Field(default_factory=schema_upgrade.new_section_id)
    heading: str = ""
    body: str = ""  # plain text; newlines are kept, markup is never interpreted


BLOCK_KINDS = ("text", "media", "stats", "note", "conversation", "embed")


class Block(BaseModel):
    """One block of a card's body. `data` depends on `kind` (validation.clean_body
    checks it on every write). A kind this version doesn't know is kept as it is,
    extra keys included, and drawn as "Unknown block"."""
    model_config = ConfigDict(extra="allow")

    id: str = Field(default_factory=schema_upgrade.new_section_id)
    kind: str = "text"
    title: str = ""
    show_title: bool = True
    title_size: int = 2  # 1-3, heading levels 1-3 of the body
    collapsed: bool = False
    data: dict[str, Any] = Field(default_factory=dict)


class Row(BaseModel):
    """1-3 blocks side by side; `widths` are their shares of the row (sum 1)."""
    model_config = ConfigDict(extra="allow")

    id: str = Field(default_factory=schema_upgrade.new_section_id)
    blocks: list[Block] = Field(default_factory=list)
    widths: list[float] = Field(default_factory=list)


class CustomProperty(BaseModel):
    """A labelled value on a single card, outside its type's fields. Typed like a
    type's field (schema 3); older ones load as text with their string value."""
    id: str = Field(default_factory=schema_upgrade.new_section_id)
    label: str = ""
    kind: FieldKind = FieldKind.TEXT
    options: list[str] = Field(default_factory=list)
    option_colors: dict[str, str] = Field(default_factory=dict)
    ref_types: list[str] = Field(default_factory=list)
    value: Any = ""

    def as_field(self) -> FieldDef:
        """The FieldDef this property is validated and read as (key c:<id>)."""
        return FieldDef(key=f"c:{self.id}", label=self.label or "Property", kind=self.kind,
                        options=self.options, option_colors=self.option_colors, ref_types=self.ref_types)


class Card(BaseModel):
    id: str
    type: str
    title: str
    # Rows of blocks (schema 3; was `sections`, each now a row with one text block).
    body: list[Row] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    visible: bool = True
    # Find mentions of this card (its title and aliases in other text, tags naming
    # it). Off for cards named with common words. Older files lack the key: on.
    track_mentions: bool = True
    # Values for the type's fields, by key. Values of fields since removed from the
    # type are kept (see validation.validate_fields).
    fields: dict[str, Any] = Field(default_factory=dict)
    # Which field keys are shown as property rows, in order.
    properties: list[str] = Field(default_factory=list)
    custom_properties: list[CustomProperty] = Field(default_factory=list)
    # Which of the two property columns a row sits in, by row key ("f:<field key>"
    # or "c:<custom id>"): 0 or 1, missing = 0.
    property_columns: dict[str, int] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
    images: list[CardImage] = Field(default_factory=list)
    # Id of one of `images`, not a separate file: changing the hero never re-uploads.
    hero_image: str = ""
    folder_id: str = ""
    # Bumped on every save; a write based on an older revision is refused, so two
    # editors can't silently overwrite each other.
    revision: int = 0
    schema_version: int = schema_upgrade.CARD_SCHEMA
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data: Any) -> Any:
        return schema_upgrade.upgrade_card(data)

    def image(self, image_id: str) -> CardImage | None:
        return next((i for i in self.images if i.id == image_id), None)

    @property
    def hero(self) -> CardImage | None:
        return self.image(self.hero_image) if self.hero_image else None

    def blocks(self) -> list[Block]:
        """Every block in reading order: row by row, left to right."""
        return [block for row in self.body for block in row.blocks]


class Document(BaseModel):
    """A saved document other than a card: a relation tree (later timelines and
    canvases). The envelope is shared; `data` is checked per kind (app/doc_kinds.py)."""
    id: str
    kind: str
    title: str
    folder_id: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    revision: int = 0
    schema_version: int = 1
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)


# --- dictionary words (app/lexicon.py, app/storage/lexicon.py) ---
# Every key has a default, so a word file written by an older version still loads.

class SubSense(BaseModel):
    id: str = Field(default_factory=schema_upgrade.new_section_id)
    definition: str = ""
    example: str = ""


class Sense(BaseModel):
    id: str = Field(default_factory=schema_upgrade.new_section_id)
    definition: str = ""
    example: str = ""
    subsenses: list[SubSense] = Field(default_factory=list)  # one level deep only


class WordSection(BaseModel):
    """A free, titled block of text on a word (e.g. Origin, Notes)."""
    id: str = Field(default_factory=schema_upgrade.new_section_id)
    heading: str = ""
    body: str = ""


class WordRelation(BaseModel):
    """A link stored on the word that holds it; the other end's reading (its
    inverse) is derived when the target is shown, never stored twice."""
    type: str
    target_word_id: str


class Word(BaseModel):
    id: str
    language_id: str
    spelling: str
    pronunciation: str = ""
    part_of_speech: str = ""
    senses: list[Sense] = Field(default_factory=list)
    sections: list[WordSection] = Field(default_factory=list)
    relations: list[WordRelation] = Field(default_factory=list)
    revision: int = 0
    schema_version: int = 1
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)


class ChapterText(BaseModel):
    """The written text of one story-plan chapter (manuscript, M1). Kept in its own
    file, never inside the plan, so saving the plan never rewrites it and a long
    chapter never slows the planner. A chapter has text when this file exists."""
    format: int = 1
    plan_id: str
    chapter_id: str
    text: str = ""          # exactly as typed (Markdown-style), never altered
    revision: int = 0       # bumped on every save; a save based on an older one is refused
    language: str = ""      # BCP 47 tag for spellcheck; "" = the world's default
    target: int | None = Field(default=None, ge=1, le=10_000_000)  # an optional word target
    drop_cap: bool = False  # the first paragraph's first letter, in Reading mode and print
    smart_punctuation: bool = False  # curly quotes and dashes shown in Reading, print and export; a file from before has none. A chapter's first save turns it on
    note: str = ""          # only on copies kept in version history: why it was kept
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)


class Folder(BaseModel):
    """A named group of documents in the sidebar. One level deep."""
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:10])
    name: str = "New folder"


class Era(BaseModel):
    """A stretch of a world's history with its own year count ("Second Age")."""
    id: str
    name: str
    short: str = ""  # written after the year: "340 SA"
    # Years in the era; None only for the last one, which runs on.
    length: int | None = Field(default=None, ge=1)
    # "down" counts towards the era's end, like BC: year 1 is the last one.
    counts: Literal["up", "down"] = "up"


class Month(BaseModel):
    name: str
    days: int = Field(default=30, ge=1, le=1000)


class Calendar(BaseModel):
    """How a world counts time. Months are optional: without them dates are years."""
    eras: list[Era] = Field(default_factory=list)
    months: list[Month] = Field(default_factory=list)


def check_style(value: str) -> str:
    if value not in schema_upgrade.STYLES:
        raise ValueError(f"style must be one of: {', '.join(schema_upgrade.STYLES)}")
    return value


class World(BaseModel):
    id: str
    name: str
    description: str = ""
    card_types: list[CardType] = Field(default_factory=list)
    folders: list[Folder] = Field(default_factory=list)
    relation_types: list[RelationType] = Field(default_factory=list)
    calendar: Calendar = Field(default_factory=lambda: Calendar.model_validate(schema_upgrade.DEFAULT_CALENDAR))
    style: str = "classic"   # one of schema_upgrade.STYLES; new worlds get NEW_WORLD_STYLE
    # The language chapters are written in unless one says otherwise (spellcheck);
    # "" = the browser's own. Optional: older world files load unchanged.
    manuscript_language: str = ""
    templates: list[Template] = Field(default_factory=list)
    status_labels: list[StatusLabel] = Field(default_factory=list, max_length=40)  # §25: canvases' labels
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data: Any) -> Any:
        return schema_upgrade.upgrade_world(data)

    @field_validator("style")
    @classmethod
    def _known_style(cls, value: str) -> str:
        return check_style(value)

    def card_type(self, type_id: str) -> CardType | None:
        return next((t for t in self.card_types if t.id == type_id), None)


class TemplateProperty(BaseModel):
    """A custom property's shape in a template: never its value."""
    label: str = ""
    kind: FieldKind = FieldKind.TEXT
    options: list[str] = Field(default_factory=list)
    option_colors: dict[str, str] = Field(default_factory=dict)
    ref_types: list[str] = Field(default_factory=list)
    column: int = 0


class Template(BaseModel):
    """Structure the user saved from a card (spec 14): which fields show and where,
    custom properties' shapes, and rows of blocks with their content emptied. The
    app ships none, and never writes text into one."""
    id: str = Field(default_factory=schema_upgrade.new_section_id)
    name: str = ""
    type_id: str = ""  # "" = any type
    # [{"key": "f:<field key>", "column": 0 or 1}]
    properties: list[dict[str, Any]] = Field(default_factory=list)
    custom_properties: list[TemplateProperty] = Field(default_factory=list)
    body: list[Row] = Field(default_factory=list)
    use_for_new: bool = False


class WorldSummary(BaseModel):
    id: str
    name: str
    description: str = ""
    card_count: int = 0
    updated_at: str = ""
