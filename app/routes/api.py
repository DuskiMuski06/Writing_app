"""JSON API over the same storage layer the HTML pages use.

Kept separate from the templates so a different frontend (SPA, desktop shell) can
be added later without extracting logic out of view code.
"""

from typing import Any

from fastapi import APIRouter, Body, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app import appearances, canvases, card_templates, doc_kinds, documents, filters, mentions, relations, search, tags as tag_rules, timelines, world_calendar
from app.models import (Calendar, Card, CardImage, CardType, Document, FieldDef, Folder, RelationType, Row, World,
                        WorldSummary, check_color, check_style)
from app.routes.images import read_upload
from app.storage import cards as card_store
from app.storage import docs as doc_store
from app.storage import folders as folder_store
from app.storage import images as image_store
from app.storage import snapshot
from app.storage import types as type_store
from app.storage import worlds as world_store
from app.storage.worlds import NotFound
from app.validation import clean_body, media_refs_allowed, validate_card_patch, validate_fields

router = APIRouter(prefix="/api", tags=["api"])


class WorldCreate(BaseModel):
    name: str
    description: str = ""


class WorldUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    style: str | None = None
    # The language chapters are written in by default (spellcheck): a BCP 47 tag, "" for the browser's.
    manuscript_language: str | None = Field(default=None, max_length=35, pattern=r"^[A-Za-z0-9-]*$")

    @field_validator("style")
    @classmethod
    def _known_style(cls, value: str | None) -> str | None:
        return value if value is None else check_style(value)


class FieldIn(FieldDef):
    # Omit for a new field. Pass an existing field's key to keep (and update) that field.
    key: str = ""


class CardTypeIn(BaseModel):
    name: str
    icon: str = ""
    tone: int = Field(default=0, ge=0, le=6)
    color: str | None = None   # "#rrggbb"; wins over tone when set
    description: str = ""
    fields: list[FieldIn] = Field(default_factory=list)
    parent: str = ""   # another top-level type's id, for a subtype

    @field_validator("color")
    @classmethod
    def _hex_color(cls, value: str | None) -> str | None:
        return check_color(value)

    def draft(self) -> CardType:
        return CardType(
            id="",
            **self.model_dump(exclude={"fields"}),
            fields=[FieldDef.model_validate(f.model_dump()) for f in self.fields],
        )


class CardCreate(BaseModel):
    type: str
    title: str
    fields: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    body: list[dict[str, Any]] = Field(default_factory=list)
    use_template: bool = True  # the type's template for new cards, if it has one (spec 14)

    @model_validator(mode="before")
    @classmethod
    def _no_sections(cls, data: Any) -> Any:
        # Card schema 3: `sections` became `body`. Refused rather than ignored, so a
        # client still sending it never makes a card silently without its text.
        if isinstance(data, dict) and "sections" in data:
            raise ValueError("`sections` became `body` (rows of blocks); send `body`.")
        return data


# Keys a PATCH may change; anything else is rejected rather than silently ignored.
# (`sections` became `body` in card schema 3: a client still sending it is refused,
# so it can't overwrite a body of blocks it doesn't know about.)
PATCHABLE = {"folder_id", "title", "type", "body", "aliases", "tags", "visible", "track_mentions", "fields",
             "properties", "custom_properties", "property_columns"}

MAX_RELATION = 60


class FolderIn(BaseModel):
    name: str = "New folder"


class DocumentCreate(BaseModel):
    kind: str
    title: str
    folder_id: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


# Keys a document PATCH may change.
DOC_PATCHABLE = {"title", "folder_id", "data"}


class LinkIn(BaseModel):
    target_card_id: str
    relation: str = ""


def _card_type_or_400(world: World, type_id: str) -> CardType:
    card_type = world.card_type(type_id)
    if card_type is None:
        raise HTTPException(400, f"unknown card type {type_id!r}")
    return card_type


def _validate_or_422(world: World, card_type: CardType, raw: dict[str, Any]) -> dict[str, Any]:
    # Partial: a new card may leave required fields for later; they're enforced
    # when that field itself is edited.
    values, errors = validate_fields(
        card_type, raw, card_index=card_store.card_index(world.id), partial=True, calendar=world.calendar, world=world
    )
    if errors:
        raise HTTPException(422, {"errors": {f"fields.{k}": v for k, v in errors.items()}})
    return values


@router.get("/worlds", response_model=list[WorldSummary])
async def list_worlds():
    return world_store.list_worlds()


@router.post("/worlds", response_model=World, status_code=201)
async def create_world(payload: WorldCreate):
    return world_store.create_world(payload.name, payload.description)


@router.get("/worlds/{world_id}", response_model=World)
async def get_world(world_id: str):
    return world_store.get_world(world_id)


@router.get("/worlds/{world_id}/workspace")
async def workspace_payload(world_id: str):
    """The world as the workspace sees it (types with resolved tones, folders)."""
    return documents.world_payload(world_store.get_world(world_id))


@router.patch("/worlds/{world_id}", response_model=World)
async def update_world(world_id: str, payload: WorldUpdate):
    return world_store.update_world(world_id, payload.name, payload.description, payload.style,
                                    manuscript_language=payload.manuscript_language)


@router.delete("/worlds/{world_id}")
def delete_world(world_id: str):
    """Moves the world to the trash; the entry's name lets it be restored."""
    return {"trash": world_store.delete_world(world_id)}


@router.get("/worlds/{world_id}/card-types", response_model=list[CardType])
async def get_card_types(world_id: str):
    return world_store.get_world(world_id).card_types


@router.post("/worlds/{world_id}/card-types", response_model=CardType, status_code=201)
async def create_card_type(world_id: str, payload: CardTypeIn):
    try:
        return type_store.save_card_type(world_id, payload.draft())
    except type_store.InvalidCardType as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.put("/worlds/{world_id}/card-types/{type_id}", response_model=CardType)
async def replace_card_type(world_id: str, type_id: str, payload: CardTypeIn):
    """Full replacement: existing fields not listed (by key) are removed from the type."""
    try:
        return type_store.save_card_type(world_id, payload.draft(), type_id)
    except type_store.InvalidCardType as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.delete("/worlds/{world_id}/card-types/{type_id}", status_code=204)
async def delete_card_type(world_id: str, type_id: str):
    try:
        type_store.delete_card_type(world_id, type_id)
    except type_store.TypeInUse as exc:
        raise HTTPException(409, str(exc))


@router.post("/worlds/{world_id}/folders", response_model=Folder, status_code=201)
async def create_folder(world_id: str, payload: FolderIn):
    try:
        return folder_store.create_folder(world_id, payload.name)
    except folder_store.InvalidFolderName as exc:
        raise HTTPException(422, {"errors": {"name": str(exc)}})


@router.patch("/worlds/{world_id}/folders/{folder_id}", response_model=Folder)
async def rename_folder(world_id: str, folder_id: str, payload: FolderIn):
    try:
        return folder_store.rename_folder(world_id, folder_id, payload.name)
    except folder_store.InvalidFolderName as exc:
        raise HTTPException(422, {"errors": {"name": str(exc)}})


@router.delete("/worlds/{world_id}/folders/{folder_id}")
async def delete_folder(world_id: str, folder_id: str):
    """Delete a folder; its cards move to the top level (their ids are returned)."""
    return {"moved": folder_store.delete_folder(world_id, folder_id)}


@router.get("/worlds/{world_id}/relation-types", response_model=list[RelationType])
async def get_relation_types(world_id: str):
    return world_store.get_world(world_id).relation_types


@router.put("/worlds/{world_id}/relation-types", response_model=list[RelationType])
async def replace_relation_types(world_id: str, payload: list[dict[str, Any]] = Body(...)):
    """Replace the world's relation types. Send existing types with their `id`."""
    world = world_store.get_world(world_id)
    try:
        cleaned = relations.clean_relation_types(world, payload)
    except relations.InvalidRelationTypes as exc:
        raise HTTPException(422, {"errors": exc.errors})
    return world_store.set_relation_types(world_id, cleaned).relation_types


@router.get("/worlds/{world_id}/status-labels")
async def get_status_labels(world_id: str):
    return [label.model_dump(mode="json") for label in world_store.get_world(world_id).status_labels]


@router.put("/worlds/{world_id}/status-labels")
async def replace_status_labels(world_id: str, payload: Any = Body(...)):
    """Replace the world's status labels (§25, P5): [{id?, name, tone}]. Send
    existing labels with their `id` so the items wearing them keep them."""
    world = world_store.get_world(world_id)
    labels, errors = canvases.clean_status_labels(world, payload)
    if errors:
        raise HTTPException(422, {"errors": errors})
    return [label.model_dump(mode="json") for label in world_store.set_status_labels(world_id, labels).status_labels]


@router.get("/worlds/{world_id}/calendar", response_model=Calendar)
async def get_calendar(world_id: str):
    return world_store.get_world(world_id).calendar


@router.put("/worlds/{world_id}/calendar", response_model=Calendar)
async def replace_calendar(world_id: str, payload: dict[str, Any] = Body(...)):
    """Replace the world's calendar. Send existing eras with their `id` so their
    dates stay attached. Dates that no longer fit are kept and reported on the
    calendar page; this endpoint doesn't refuse the change."""
    world = world_store.get_world(world_id)
    try:
        calendar = world_calendar.clean_calendar(world, payload)
    except world_calendar.InvalidCalendar as exc:
        raise HTTPException(422, {"errors": exc.errors})
    return world_store.set_calendar(world_id, calendar).calendar


@router.get("/worlds/{world_id}/relations")
def relation_graph(world_id: str, mentions_layer: int = Query(0, alias="mentions"), dates: int = Query(0)):
    """Every relationship between cards (links and card-reference fields), as edges.

    Each edge points the way its type reads (`source` located in `target`); `owner`
    is the card that stores it. `relation_types` lists the world's types plus any
    one-off relations in use (`registered: false`).

    With `?mentions=1`, also `mentions`: one entry per (mentioning card, mentioned
    card) with `text` (times its text names the card) and `tag` (tags on it that
    name the card), kept apart (app/mentions.py).

    With `?dates=1`, also `dates`: card id -> where its first World date falls on
    the world's time line (relations.date_positions), for ordering siblings in the
    family layout. Cards come from the snapshot,
    off the event loop (a plain def), as for the card and document GETs.
    """
    world = world_store.get_world(world_id)
    cards = snapshot.cards(world_id)
    result = relations.graph(world, cards)
    if dates:
        result["dates"] = relations.date_positions(world, cards)
    if mentions_layer:
        result["mentions"] = [
            {"source": source, "target": target, "text": counts["text"], "tag": counts["tag"]}
            for (source, target), counts in sorted(mentions.index_for(world_id).pair_counts().items())
        ]
    return JSONResponse(result)


@router.get("/worlds/{world_id}/documents")
def list_documents(world_id: str):
    """Every openable document in the world, as small summaries for the sidebar.
    Already plain JSON values, so they skip FastAPI's encoder (2,000 summaries)."""
    world_store.get_world(world_id)
    return JSONResponse(documents.list_documents(world_id))


def _folder_or_422(world: World, folder_id: str) -> None:
    if folder_id != "" and not any(f.id == folder_id for f in world.folders):
        raise HTTPException(422, {"errors": {"folder_id": "That folder doesn't exist."}})


@router.post("/worlds/{world_id}/documents", response_model=Document, status_code=201)
async def create_document(world_id: str, payload: DocumentCreate):
    """Create a saved document (not a card): `kind` is one of doc_kinds.KINDS."""
    world = world_store.get_world(world_id)
    if payload.kind not in doc_kinds.KINDS:
        raise HTTPException(422, {"errors": {"kind": f"Unknown document kind {payload.kind!r}."}})
    _folder_or_422(world, payload.folder_id)
    # Managed data (timeline entries) starts empty and grows through its own endpoints.
    data = {k: v for k, v in payload.data.items() if k not in doc_kinds.MANAGED.get(payload.kind, set())}
    try:
        return doc_store.create_doc(world_id, payload.kind, payload.title, data, payload.folder_id)
    except doc_store.InvalidTitle as exc:
        raise HTTPException(422, {"errors": {"title": str(exc)}})
    except doc_kinds.InvalidDocumentData as exc:
        raise HTTPException(422, {"errors": exc.errors})


@router.get("/worlds/{world_id}/documents/{doc_id}", response_model=Document)
async def get_document(world_id: str, doc_id: str):
    return doc_store.get_doc(world_id, doc_id)


@router.patch("/worlds/{world_id}/documents/{doc_id}", response_model=Document)
async def update_document(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Change a document's title, folder or data. `data` merges key by key.

    As with cards, `base_revision` makes a stale write fail with 409, carrying the
    current document.
    """
    base_revision = payload.pop("base_revision", None)
    if base_revision is not None and (isinstance(base_revision, bool) or not isinstance(base_revision, int)):
        raise HTTPException(422, {"errors": {"base_revision": "base_revision must be an integer."}})
    unknown = sorted(set(payload) - DOC_PATCHABLE)
    if unknown:
        raise HTTPException(422, {"errors": {key: f"{key!r} can't be changed here." for key in unknown}})
    if "data" in payload and not isinstance(payload["data"], dict):
        raise HTTPException(422, {"errors": {"data": "data must be an object."}})
    world = world_store.get_world(world_id)
    managed = doc_kinds.MANAGED.get(doc_store.get_doc(world_id, doc_id).kind, set()) & set(payload.get("data") or {})
    if managed:
        raise HTTPException(422, {"errors": {f"data.{key}": f"Change {key} through their own endpoints." for key in managed}})
    if "folder_id" in payload:
        payload["folder_id"] = str(payload["folder_id"] or "")
        _folder_or_422(world, payload["folder_id"])
    try:
        return doc_store.patch_doc(world_id, doc_id, payload, base_revision)
    except doc_store.DocumentConflict as exc:
        raise HTTPException(409, {
            "message": "This document was saved somewhere else since you started editing.",
            "document": exc.current.model_dump(mode="json"),
        })
    except doc_store.InvalidTitle as exc:
        raise HTTPException(422, {"errors": {"title": str(exc)}})
    except doc_kinds.InvalidDocumentData as exc:
        raise HTTPException(422, {"errors": exc.errors})


# --- timeline entries: changed one at a time, each returning the whole timeline ---

def _timeline_or_404(world_id: str, doc_id: str) -> Document:
    doc = doc_store.get_doc(world_id, doc_id)
    if doc.kind != "timeline":
        raise HTTPException(404, "That document isn't a timeline.")
    return doc


def _card_titles(world_id: str) -> dict[str, str]:
    return {card.id: card.title for card in card_store.all_cards(world_id)}


def _entry_index(data: dict[str, Any], entry_id: str) -> int:
    for index, entry in enumerate(data.get("entries", [])):
        if entry.get("id") == entry_id:
            return index
    raise HTTPException(404, "That entry isn't on this timeline.")


@router.post("/worlds/{world_id}/documents/{doc_id}/entries", status_code=201)
async def add_entry(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Add an entry; `index` places it (sequence order), default last. Returns
    {document, entry_id}."""
    world = world_store.get_world(world_id)
    _timeline_or_404(world_id, doc_id)
    index = payload.pop("index", None)
    entry, errors = timelines.clean_entry(world, _card_titles(world_id), payload)
    if errors:
        raise HTTPException(422, {"errors": errors})

    def add(data):
        entries = list(data.get("entries", []))
        at = index if isinstance(index, int) and 0 <= index <= len(entries) else len(entries)
        entries.insert(at, entry)
        data["entries"] = entries

    doc, _ = doc_store.edit_data(world_id, doc_id, add)
    return {"document": doc.model_dump(mode="json"), "entry_id": entry["id"]}


@router.patch("/worlds/{world_id}/documents/{doc_id}/entries/{entry_id}")
async def update_entry(world_id: str, doc_id: str, entry_id: str, payload: dict[str, Any] = Body(...)):
    world = world_store.get_world(world_id)
    _timeline_or_404(world_id, doc_id)
    titles = _card_titles(world_id)

    def change(data):
        entries = list(data.get("entries", []))
        at = _entry_index(data, entry_id)
        entry, errors = timelines.clean_entry(world, titles, payload, entries[at])
        if errors:
            raise HTTPException(422, {"errors": errors})  # nothing is saved
        entries[at] = entry
        data["entries"] = entries

    doc, _ = doc_store.edit_data(world_id, doc_id, change)
    return {"document": doc.model_dump(mode="json"), "entry_id": entry_id}


@router.delete("/worlds/{world_id}/documents/{doc_id}/entries/{entry_id}")
async def delete_entry(world_id: str, doc_id: str, entry_id: str):
    _timeline_or_404(world_id, doc_id)

    def remove(data):
        at = _entry_index(data, entry_id)
        data["entries"] = data["entries"][:at] + data["entries"][at + 1:]
        # Dismissed overlay flags (S5) that named this entry go with it.
        data["overlay_dismissed"] = [k for k in data.get("overlay_dismissed", []) if f"entry:{entry_id}" not in k.split("|")]

    doc, _ = doc_store.edit_data(world_id, doc_id, remove)
    return {"document": doc.model_dump(mode="json")}


@router.post("/worlds/{world_id}/documents/{doc_id}/entries/{entry_id}/move")
async def move_entry(world_id: str, doc_id: str, entry_id: str, payload: dict[str, Any] = Body(...)):
    """Move an entry to `index` in the timeline's order (sequence timelines)."""
    _timeline_or_404(world_id, doc_id)
    index = payload.get("index")
    if not isinstance(index, int) or isinstance(index, bool):
        raise HTTPException(422, {"errors": {"index": "index must be an integer."}})

    def move(data):
        entries = list(data.get("entries", []))
        entry = entries.pop(_entry_index(data, entry_id))
        entries.insert(max(0, min(index, len(entries))), entry)
        data["entries"] = entries

    doc, _ = doc_store.edit_data(world_id, doc_id, move)
    return {"document": doc.model_dump(mode="json"), "entry_id": entry_id}


@router.get("/worlds/{world_id}/documents/{doc_id}/card-dates")
def timeline_card_dates(world_id: str, doc_id: str):
    """The cards' World date values this timeline shows (its `card_dates` fields),
    plus every World date field the world has, for choosing them. A plain `def`
    (threadpool) reading the card snapshot; the timeline itself is read from its file."""
    world = world_store.get_world(world_id)
    doc = _timeline_or_404(world_id, doc_id)
    keys = doc.data.get("card_dates", [])
    return {
        "fields": [{"key": k, "label": v} for k, v in timelines.date_field_keys(world).items()],
        "items": timelines.card_dates(world, snapshot.cards(world_id), keys),
    }


# --- canvas items: added, moved and removed in batches, each returning the whole canvas ---

def _canvas_or_404(world_id: str, doc_id: str) -> Document:
    doc = doc_store.get_doc(world_id, doc_id)
    if doc.kind != "canvas":
        raise HTTPException(404, "That document isn't a canvas.")
    return doc


def _batch_or_422(payload: dict[str, Any], key: str, limit: int = canvases.MAX_BATCH) -> list[Any]:
    try:
        return canvases.batch(payload, key, limit)
    except ValueError as exc:
        raise HTTPException(422, {"errors": {key: str(exc)}})


@router.post("/worlds/{world_id}/documents/{doc_id}/items", status_code=201)
async def add_canvas_items(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Place cards: {cards: [{card_id, x, y}]}. Cards already on the canvas are
    skipped. Returns {document, item_ids, skipped}."""
    _canvas_or_404(world_id, doc_id)
    cards = _batch_or_422(payload, "cards")
    card_ids = {card.id for card in card_store.all_cards(world_id)}

    def add(data):
        added, skipped, errors = canvases.add_cards(data, cards, card_ids)
        if errors:
            raise HTTPException(422, {"errors": errors})  # nothing is saved
        return added, skipped

    doc, (added, skipped) = doc_store.edit_data(world_id, doc_id, add)
    return {"document": doc.model_dump(mode="json"), "item_ids": added, "skipped": skipped}


@router.post("/worlds/{world_id}/documents/{doc_id}/notes", status_code=201)
async def add_canvas_notes(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Put notes on a canvas: {notes: [{text, x, y}]}, with their `id` on an Undo.
    Returns {document, item_ids}."""
    _canvas_or_404(world_id, doc_id)
    raw_notes = _batch_or_422(payload, "notes")

    def add(data):
        added, errors = canvases.add_notes(data, raw_notes)
        if errors:
            raise HTTPException(422, {"errors": errors})  # nothing is saved
        return added

    doc, added = doc_store.edit_data(world_id, doc_id, add)
    return {"document": doc.model_dump(mode="json"), "item_ids": added}


@router.patch("/worlds/{world_id}/documents/{doc_id}/notes/{item_id}")
async def edit_canvas_note(world_id: str, doc_id: str, item_id: str, payload: dict[str, Any] = Body(...)):
    """A note's text: {text}. Over the limit it's refused and nothing changes; empty
    is allowed, and the note stays where it is. Returns {document}."""
    doc = _canvas_or_404(world_id, doc_id)
    text, problem = canvases.clean_note(payload.get("text"))
    if problem:
        raise HTTPException(422, {"errors": {"text": problem}})
    fmt: Any = canvases.KEEP_FORMAT
    if "format" in payload:  # P5: {bold, italic, lines} over the plain text, or null
        try:
            fmt = None if payload["format"] is None else doc_kinds.NoteFormat.model_validate(payload["format"]).model_dump(mode="json")
        except ValidationError:
            raise HTTPException(422, {"errors": {"format": "That formatting can't be read."}})
    current = next((i for i in doc.data.get("items", []) if i["id"] == item_id and canvases.is_note(i)), None)
    if current is not None and current.get("text", "") == text and fmt is canvases.KEEP_FORMAT:
        return {"document": doc.model_dump(mode="json")}  # as it is: nothing to write

    def change(data):
        note = next((i for i in data.get("items", []) if i["id"] == item_id and canvases.is_note(i)), None)
        if note is not None and canvases.is_locked(note):
            raise HTTPException(409, "That note is locked. Unlock it to change its text.")
        if not canvases.set_note_text(data, item_id, text, fmt):
            raise HTTPException(404, "That note isn't on this canvas now.")

    doc, _ = doc_store.edit_data(world_id, doc_id, change)
    return {"document": doc.model_dump(mode="json")}


@router.post("/worlds/{world_id}/documents/{doc_id}/items/move")
async def move_canvas_items(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Move items: {moves: [{id, x, y}], front}. With `front` (true unless it's
    false) they're also brought to the front. Locked items stay where they are."""
    _canvas_or_404(world_id, doc_id)
    moves = _batch_or_422(payload, "moves")
    front = payload.get("front", True)
    if not isinstance(front, bool):
        raise HTTPException(422, {"errors": {"front": "front must be true or false."}})

    def move(data):
        errors = canvases.move_items(data, moves, front)
        if errors:
            raise HTTPException(422, {"errors": errors})

    doc, _ = doc_store.edit_data(world_id, doc_id, move)
    return {"document": doc.model_dump(mode="json")}


@router.post("/worlds/{world_id}/documents/{doc_id}/items/remove")
async def remove_canvas_items(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Take items off the canvas (the cards stay): {ids: [...]}. Returns
    {document, removed, locked}: what came off, so the client can offer Undo, and
    the ids that stayed because they're locked."""
    _canvas_or_404(world_id, doc_id)
    ids = _batch_or_422(payload, "ids")

    def remove(data):
        locked = [item["id"] for item in data.get("items", []) if item["id"] in ids and canvases.is_locked(item)]
        return canvases.remove_items(data, ids), locked

    doc, (removed, locked) = doc_store.edit_data(world_id, doc_id, remove)
    return {"document": doc.model_dump(mode="json"), "removed": removed, "locked": locked}


@router.post("/worlds/{world_id}/documents/{doc_id}/items/insert", status_code=201)
async def insert_canvas_items(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Put whole items back or paste copies (§25): {items: [{card_id | text, x, y,
    id?, locked?, index?}]}. Returns {document, item_ids, skipped, missing}: the new
    ids in the order given, cards already on the canvas, cards not in the world."""
    _canvas_or_404(world_id, doc_id)
    raw = _batch_or_422(payload, "items", canvases.MAX_ITEMS)
    card_ids = {card.id for card in card_store.all_cards(world_id)}

    def insert(data):
        added, skipped, missing, errors = canvases.insert_items(data, raw, card_ids)
        if errors:
            raise HTTPException(422, {"errors": errors})  # nothing is saved
        return added, skipped, missing

    doc, (added, skipped, missing) = doc_store.edit_data(world_id, doc_id, insert)
    return {"document": doc.model_dump(mode="json"), "item_ids": added, "skipped": skipped, "missing": missing}


@router.patch("/worlds/{world_id}/documents/{doc_id}/items/{item_id}")
async def edit_canvas_item(world_id: str, doc_id: str, item_id: str, payload: dict[str, Any] = Body(...)):
    """Change an item's own fields (§25): {fields: {…}} (canvases.edit_item).
    Returns {document, before}: what they were, for Undo. 404 when the item is
    gone, 409 when it's locked."""
    _canvas_or_404(world_id, doc_id)

    def change(data):
        before, errors = canvases.edit_item(data, item_id, payload.get("fields"))
        if errors.get("locked"):
            raise HTTPException(409, errors["locked"])
        if errors:
            raise HTTPException(422, {"errors": errors})
        if before is None:
            raise HTTPException(404, "That item isn't on this canvas now.")
        return before

    doc, before = doc_store.edit_data(world_id, doc_id, change)
    return {"document": doc.model_dump(mode="json"), "before": before}


@router.post("/worlds/{world_id}/documents/{doc_id}/items/lock")
async def lock_canvas_items(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """Lock or unlock items: {ids, locked}. Returns {document, changed}."""
    _canvas_or_404(world_id, doc_id)
    ids = _batch_or_422(payload, "ids", canvases.MAX_ITEMS)
    locked = payload.get("locked")
    if not isinstance(locked, bool):
        raise HTTPException(422, {"errors": {"locked": "locked must be true or false."}})
    doc, changed = doc_store.edit_data(world_id, doc_id, lambda data: canvases.set_locked(data, ids, locked))
    return {"document": doc.model_dump(mode="json"), "changed": changed}


@router.post("/worlds/{world_id}/documents/{doc_id}/items/order")
async def order_canvas_items(world_id: str, doc_id: str, payload: dict[str, Any] = Body(...)):
    """The drawing order: {order: [ids]}, drawn in that order in the places they
    hold now (canvases.reorder). Returns {document}."""
    _canvas_or_404(world_id, doc_id)
    order = _batch_or_422(payload, "order", canvases.MAX_ITEMS)

    def change(data):
        errors = canvases.reorder(data, order)
        if errors:
            raise HTTPException(422, {"errors": errors})

    doc, _ = doc_store.edit_data(world_id, doc_id, change)
    return {"document": doc.model_dump(mode="json")}


def _filter_results(world_id: str, spec: filters.FilterSpec, sort: str = "") -> dict[str, Any]:
    if sort:
        if sort not in filters.SORTS:
            raise HTTPException(422, {"errors": {"sort": "Unknown sort."}})
        spec = spec.model_copy(update={"sort": sort})
    world = world_store.get_world(world_id)
    referenced = mentions.index_for(world_id).referenced() if spec.references != "any" else None
    appearing = None
    if spec.plans != "any":
        index = appearances.index_for(world_id)
        appearing = {"any": index.cards_in(), "plans": index.plan_ids(),
                     "in": index.cards_in(spec.plan_id) if spec.plan_id else set()}
    return filters.result_rows(world_id, filters.run(world, snapshot.cards(world_id), spec, referenced=referenced, appearing=appearing))


@router.get("/worlds/{world_id}/documents/{doc_id}/results")
def saved_filter_results(world_id: str, doc_id: str, sort: str = Query("")):
    """The cards a saved filter matches: {total, rows, problems}."""
    doc = doc_store.get_doc(world_id, doc_id)
    if doc.kind != "filter":
        raise HTTPException(404, "not a saved filter")
    return _filter_results(world_id, filters.FilterSpec.model_validate(doc.data), sort)


@router.post("/worlds/{world_id}/filter")
def run_filter(world_id: str, payload: dict[str, Any] = Body(...)):
    """Run a filter that isn't saved (the filter pane's live preview). Same
    predicate as a saved filter's results."""
    try:
        spec = doc_kinds.clean_data("filter", payload.get("spec") or {})
    except doc_kinds.InvalidDocumentData as exc:
        raise HTTPException(422, {"errors": {key.replace("data.", "spec.", 1): msg for key, msg in exc.errors.items()}})
    return _filter_results(world_id, filters.FilterSpec.model_validate(spec), str(payload.get("sort") or ""))


@router.post("/worlds/{world_id}/documents/{doc_id}/duplicate", response_model=Document, status_code=201)
def duplicate_document(world_id: str, doc_id: str, copy_text: bool = False):
    """`copy_text`: a plan's chapters' written text is copied too."""
    try:
        return doc_store.duplicate_doc(world_id, doc_id, copy_text=copy_text)
    except doc_store.NotDuplicable as exc:
        raise HTTPException(422, {"errors": {"kind": str(exc)}})


@router.delete("/worlds/{world_id}/documents/{doc_id}")
def delete_document(world_id: str, doc_id: str):
    """Moves the document to the trash (a language with its words and files)."""
    return {"trash": doc_store.delete_doc(world_id, doc_id)}


@router.get("/worlds/{world_id}/cards", response_model=list[Card])
async def list_cards(
    world_id: str,
    type_id: str = Query("", alias="type"),
    tag: str = Query(""),
    q: str = Query(""),
):
    world_store.get_world(world_id)
    return card_store.list_cards(world_id, type_id or None, tag or None, q or None)


@router.post("/worlds/{world_id}/cards", response_model=Card, status_code=201)
async def create_card(world_id: str, payload: CardCreate):
    world = world_store.get_world(world_id)
    card_type = _card_type_or_400(world, payload.type)
    values = _validate_or_422(world, card_type, payload.fields)
    tags, error = tag_rules.clean_tags(payload.tags, (), lambda: card_store.known_tags(world_id))
    if error:
        raise HTTPException(422, {"errors": {"tags": error}})
    body, error = clean_body(payload.body, set())  # a new card holds no pictures yet
    if error:
        raise HTTPException(422, {"errors": {"body": error}})
    card = card_store.create_card(
        world_id, card_type.id, payload.title, values, tags, [Row.model_validate(r) for r in body]
    )
    # Spec 14: a type with exactly one template marked "Use for new cards" starts its cards with it.
    template = card_templates.default_for(world, card_type.id) if payload.use_template else None
    if template:
        card = _apply_template(world_id, world, card, template, None, replace_blank=True)
    return card


@router.get("/worlds/{world_id}/cards/{card_id}")
def get_card(world_id: str, card_id: str):
    """A plain `def` (run in the threadpool, as is the document list), so a
    cold read of a large world never holds up other requests."""
    return JSONResponse(documents.card_payload(world_id, card_id))


@router.get("/worlds/{world_id}/cards/{card_id}/mentions")
def card_mentions(world_id: str, card_id: str):
    """Where other text names this card, and which tags refer to it (app/mentions.py):
    {card_id, tagged: [rows], text: [groups of rows by source], counts {text, tag,
    text_sources}}. Kept out of the card payload so opening a card never waits for it."""
    card = card_store.get_card(world_id, card_id)
    result = mentions.index_for(world_id).for_card(card_id)
    result["track_mentions"] = card.track_mentions
    return JSONResponse(result)


@router.get("/worlds/{world_id}/cards/{card_id}/appearances")
def card_appearances(world_id: str, card_id: str):
    """Where the card appears in story plans (scenes by role, per plan, in telling
    order, with first and last in telling order and in story time) and the
    timeline entries about it or placed at it (app/appearances.py)."""
    world_store.get_world(world_id)
    found = appearances.for_card(world_id, card_id)
    if found is None:
        raise HTTPException(404, "card not found")
    return JSONResponse(found)


@router.patch("/worlds/{world_id}/cards/{card_id}", response_model=Card)
async def update_card(world_id: str, card_id: str, payload: dict[str, Any] = Body(...)):
    """Change some of a card's attributes; keys left out are untouched.

    Send `base_revision` (the revision the edit started from) to have the write
    refused with 409 if someone saved the card in the meantime. The 409 body
    carries the current card so the client can show or merge it.
    """
    base_revision = payload.pop("base_revision", None)
    if base_revision is not None and (isinstance(base_revision, bool) or not isinstance(base_revision, int)):
        raise HTTPException(422, {"errors": {"base_revision": "base_revision must be an integer."}})
    unknown = sorted(set(payload) - PATCHABLE)
    if unknown:
        raise HTTPException(422, {"errors": {key: f"{key!r} can't be changed here." for key in unknown}})

    world = world_store.get_world(world_id)
    card = card_store.get_card(world_id, card_id)
    card_type = _card_type_or_400(world, card.type)
    if "type" in payload:
        new_type = world.card_type(str(payload["type"]))
        if new_type is None:
            raise HTTPException(422, {"errors": {"type": "That card type doesn't exist in this world."}})
        card_type = new_type  # the rest of the patch is checked against the new type
    index = card_store.card_index(world_id) if "fields" in payload or "custom_properties" in payload else None
    changes, errors = validate_card_patch(
        payload, card_type, card.fields, index, world.calendar,
        existing_tags=card.tags, known_tags=lambda: card_store.known_tags(world_id),
        world=world, image_ids=media_refs_allowed(card),
    )
    if errors:
        raise HTTPException(422, {"errors": errors})
    if "folder_id" in payload:
        folder_id = payload["folder_id"]
        if folder_id != "" and not any(f.id == folder_id for f in world.folders):
            raise HTTPException(422, {"errors": {"folder_id": "That folder doesn't exist."}})
        changes["folder_id"] = folder_id
    if "type" in payload:
        changes["type"] = card_type.id
        # Only the new type's fields show as rows. Values of the old type's fields
        # stay stored, so switching back brings them back.
        shown = changes.get("properties", card.properties)
        changes["properties"] = [key for key in shown if card_type.field(key) is not None]
    try:
        return card_store.patch_card(world_id, card_id, changes, base_revision)
    except card_store.RevisionConflict as exc:
        raise HTTPException(409, {
            "message": "This card was saved somewhere else since you started editing.",
            "card": exc.current.model_dump(mode="json"),
        })


# --- templates (spec 14): the user's own structure, saved from a card ---

def _template_or_404(world: World, template_id: str):
    template = next((t for t in world.templates if t.id == template_id), None)
    if template is None:
        raise HTTPException(404, "That template isn't in this world.")
    return template


def _apply_template(world_id: str, world: World, card: Card, template, base_revision, replace_blank: bool = False) -> Card:
    card_type = _card_type_or_400(world, card.type)
    patch = card_templates.patch_for(card, template, world, replace_blank=replace_blank)
    changes, errors = validate_card_patch(patch, card_type, card.fields, card_store.card_index(world_id), world.calendar,
                                          existing_tags=card.tags, world=world, image_ids=media_refs_allowed(card))
    if errors:
        raise HTTPException(422, {"errors": errors})
    try:
        return card_store.patch_card(world_id, card.id, changes, base_revision)
    except card_store.RevisionConflict as exc:
        raise HTTPException(409, {"message": "This card was saved somewhere else since you started editing.",
                                  "card": exc.current.model_dump(mode="json")})


@router.post("/worlds/{world_id}/templates", status_code=201)
async def save_template(world_id: str, payload: dict[str, Any] = Body(...)):
    """Save a card's structure as a template: {card_id, name, type_id ("" any type)}.
    Returns {template, skipped (blocks of unknown kinds left out), world}."""
    world = world_store.get_world(world_id)
    card = card_store.get_card(world_id, str(payload.get("card_id") or ""))
    try:
        name = card_templates.clean_name(payload.get("name"))
        type_id = card_templates.clean_type(world, payload.get("type_id"))
    except card_templates.TemplateError as exc:
        raise HTTPException(422, {"errors": exc.errors})
    if len(world.templates) >= card_templates.MAX_TEMPLATES:
        raise HTTPException(422, {"errors": {"name": f"A world can have at most {card_templates.MAX_TEMPLATES} templates."}})
    template, skipped = card_templates.from_card(card, name, type_id)
    world = world_store.edit_templates(world_id, lambda templates: templates.append(template))
    return {"template": template.model_dump(mode="json"), "skipped": skipped, "world": documents.world_payload(world)}


@router.patch("/worlds/{world_id}/templates/{template_id}")
async def update_template(world_id: str, template_id: str, payload: dict[str, Any] = Body(...)):
    """Rename it, or mark it for new cards of its type ({name}, {use_for_new}): one
    template a type at most, so marking one unmarks the others of that type."""
    world = world_store.get_world(world_id)
    _template_or_404(world, template_id)
    try:
        name = card_templates.clean_name(payload["name"]) if "name" in payload else None
    except card_templates.TemplateError as exc:
        raise HTTPException(422, {"errors": exc.errors})

    def change(templates):
        mine = next(t for t in templates if t.id == template_id)
        if name is not None:
            mine.name = name
        if "use_for_new" in payload:
            mine.use_for_new = bool(payload["use_for_new"]) and bool(mine.type_id)
            if mine.use_for_new:
                for other in templates:
                    if other is not mine and other.type_id == mine.type_id:
                        other.use_for_new = False
    world = world_store.edit_templates(world_id, change)
    return {"world": documents.world_payload(world)}


@router.delete("/worlds/{world_id}/templates/{template_id}")
async def delete_template(world_id: str, template_id: str):
    world = world_store.get_world(world_id)
    _template_or_404(world, template_id)
    world = world_store.edit_templates(world_id, lambda templates: templates.__setitem__(slice(None), [t for t in templates if t.id != template_id]))
    return {"world": documents.world_payload(world)}


@router.post("/worlds/{world_id}/cards/{card_id}/apply-template")
async def apply_template(world_id: str, card_id: str, payload: dict[str, Any] = Body(...)):
    """Add a template's properties and rows to a card, after its own; nothing is
    removed. {template_id, base_revision}. Returns {card, undo}: `undo` is the
    patch that puts the card back as it was (one step)."""
    world = world_store.get_world(world_id)
    template = _template_or_404(world, str(payload.get("template_id") or ""))
    card = card_store.get_card(world_id, card_id)
    undo = card_templates.undo_of(card)
    saved = _apply_template(world_id, world, card, template, payload.get("base_revision"))
    return {"card": saved.model_dump(mode="json"), "undo": undo}


@router.get("/worlds/{world_id}/search")
def search_world(
    world_id: str,
    q: str = Query("", max_length=300),
    kinds: str = Query(""),
    type_id: str = Query("", alias="type"),
    tag: str = Query(""),
    folder: str = Query(""),
    limit: int = Query(search.DEFAULT_LIMIT, ge=1, le=search.MAX_LIMIT),
):
    """Global search: {hits, total}. `kinds` is a comma list of card, word, event,
    scene, chapter, doc. A plain `def`, so FastAPI runs it in its threadpool: building a cold index
    never holds up other requests."""
    world_store.get_world(world_id)
    wanted = [k for k in kinds.split(",") if k]
    unknown = [k for k in wanted if k not in search.KINDS]
    if unknown:
        raise HTTPException(422, {"errors": {"kinds": f"Unknown kind: {', '.join(unknown)}."}})
    return search.search(world_id, q, wanted or None, type_id, tag, folder, limit)


@router.get("/worlds/{world_id}/tags")
def list_tags(world_id: str):
    """Every tag in use with its card count, spellings that differ only by case
    or accents grouped together (see app/tags.py). A plain `def` (threadpool)
    reading the card snapshot."""
    world_store.get_world(world_id)
    return {"tags": tag_rules.groups(card.tags for card in snapshot.cards(world_id))}


def _retag_payload(result: dict[str, Any]) -> dict[str, Any]:
    return {**result, "changed": [card.model_dump(mode="json") for card in result["changed"]]}


@router.post("/worlds/{world_id}/tags/apply")
async def apply_tags(world_id: str, payload: dict[str, Any] = Body(...)):
    """The tag manager: `changes` maps exact spellings to a new spelling (rename,
    merge, tidy) or null (delete). Card by card; see card_store.retag."""
    world_store.get_world(world_id)
    changes, errors = tag_rules.clean_changes(payload.get("changes"))
    if errors:
        raise HTTPException(422, {"errors": errors})
    return _retag_payload(card_store.retag(world_id, changes))


@router.post("/worlds/{world_id}/tags/undo")
async def undo_tags(world_id: str, payload: dict[str, Any] = Body(...)):
    """Put back what /tags/apply changed, on cards whose tags haven't moved since."""
    world_store.get_world(world_id)
    raw = payload.get("undo")
    entries = []
    if isinstance(raw, list):
        for item in raw:
            if (isinstance(item, dict) and isinstance(item.get("card_id"), str)
                    and all(isinstance(item.get(k), list) and all(isinstance(t, str) for t in item[k])
                            for k in ("before", "after"))):
                entries.append(item)
    if not entries or len(entries) != len(raw):
        raise HTTPException(422, {"errors": {"undo": "Nothing to undo."}})
    return _retag_payload(card_store.restore_tags(world_id, entries))


@router.post("/worlds/{world_id}/cards/{card_id}/links", response_model=Card)
async def add_link(world_id: str, card_id: str, payload: LinkIn):
    """Link this card to another one with a named relation (ally-of, member-of, …)."""
    card_store.get_card(world_id, card_id)
    relation = " ".join(payload.relation.split())
    if len(relation) > MAX_RELATION:
        raise HTTPException(422, {"errors": {"relation": f"Relations can be at most {MAX_RELATION} characters."}})
    if payload.target_card_id == card_id:
        raise HTTPException(422, {"errors": {"target_card_id": "A card can't link to itself."}})
    try:
        card_store.get_card(world_id, payload.target_card_id)
    except NotFound:
        raise HTTPException(422, {"errors": {"target_card_id": "That card no longer exists."}})
    return card_store.add_link(world_id, card_id, payload.target_card_id, relation)


@router.delete("/worlds/{world_id}/cards/{card_id}/links", response_model=Card)
async def remove_link(world_id: str, card_id: str, payload: LinkIn = Body(...)):
    return card_store.remove_link(world_id, card_id, payload.target_card_id, payload.relation)


@router.post("/worlds/{world_id}/cards/{card_id}/duplicate", response_model=Card, status_code=201)
async def duplicate_card(world_id: str, card_id: str):
    return card_store.duplicate_card(world_id, card_id)


@router.delete("/worlds/{world_id}/cards/{card_id}")
def delete_card(world_id: str, card_id: str):
    """Moves the card to the trash, recording what it takes out of other items."""
    return {"trash": card_store.delete_card(world_id, card_id)}


class ImageUpdate(BaseModel):
    caption: str


class ImageOrder(BaseModel):
    ids: list[str]  # every image of the card, in the new order


class HeroUpdate(BaseModel):
    image_id: str  # empty clears the hero; the image stays attached


@router.post("/worlds/{world_id}/cards/{card_id}/images", response_model=CardImage, status_code=201)
async def upload_image(
    world_id: str, card_id: str, file: UploadFile = File(...), as_hero: bool = Form(False)
):
    try:
        return image_store.add_image(
            world_id, card_id, await read_upload(file), file.filename or "", as_hero
        )
    except image_store.InvalidImage as exc:
        raise HTTPException(422, str(exc))


class ImageCopy(BaseModel):
    from_card_id: str
    image_id: str
    from_world_id: str = ""  # "" = this world


@router.post("/worlds/{world_id}/cards/{card_id}/images/copy")
async def copy_image(world_id: str, card_id: str, payload: ImageCopy):
    """Another card's picture onto this one, as a file of its own (or the identical
    one this card already holds). {image, copied}."""
    image, copied = image_store.copy_image(world_id, card_id, payload.from_world_id or world_id,
                                           payload.from_card_id, payload.image_id)
    return {"image": image.model_dump(mode="json"), "copied": copied}


@router.get("/worlds/{world_id}/images")
async def world_images(world_id: str):
    """Every card's pictures, for the asset browser."""
    world_store.get_world(world_id)
    return {"cards": image_store.world_images(world_id)}


@router.patch("/worlds/{world_id}/cards/{card_id}/images/{image_id}", response_model=Card)
async def update_image(world_id: str, card_id: str, image_id: str, payload: ImageUpdate):
    try:
        return image_store.set_caption(world_id, card_id, image_id, payload.caption)
    except image_store.CaptionTooLong as exc:
        raise HTTPException(422, {"errors": {"caption": str(exc)}})


@router.put("/worlds/{world_id}/cards/{card_id}/images/order", response_model=Card)
async def order_images(world_id: str, card_id: str, payload: ImageOrder):
    try:
        return image_store.set_order(world_id, card_id, payload.ids)
    except image_store.OrderOutOfDate as exc:
        raise HTTPException(409, {"message": str(exc), "card": exc.card.model_dump(mode="json")})


@router.delete("/worlds/{world_id}/cards/{card_id}/images/{image_id}")
async def delete_image(world_id: str, card_id: str, image_id: str):
    """To the trash, with Undo; `trash` names the entry that brings it back."""
    card, entry = image_store.delete_image(world_id, card_id, image_id)
    return {"card": card.model_dump(mode="json"), "trash": entry}


@router.put("/worlds/{world_id}/cards/{card_id}/hero", response_model=Card)
async def set_hero(world_id: str, card_id: str, payload: HeroUpdate):
    return image_store.set_hero(world_id, card_id, payload.image_id)
