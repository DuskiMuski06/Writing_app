"""JSON API over the same storage layer the HTML pages use.

Kept separate from the templates so a different frontend (SPA, desktop shell) can
be added later without extracting logic out of view code.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.models import Card, CardType, World, WorldSummary
from app.storage import cards as card_store
from app.storage import worlds as world_store
from app.storage.worlds import NotFound
from app.validation import validate_fields

router = APIRouter(prefix="/api", tags=["api"])


class WorldCreate(BaseModel):
    name: str
    description: str = ""


class WorldUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


class CardCreate(BaseModel):
    type: str
    title: str
    description: str = ""
    fields: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)


class CardUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    fields: dict[str, Any] | None = None
    tags: list[str] | None = None


def _card_type_or_400(world: World, type_id: str) -> CardType:
    card_type = world.card_type(type_id)
    if card_type is None:
        raise HTTPException(400, f"unknown card type {type_id!r}")
    return card_type


def _validate_or_422(
    world_id: str, card_type: CardType, raw: dict[str, Any], existing: dict[str, Any] | None = None
) -> dict[str, Any]:
    values, errors = validate_fields(
        card_type, raw, existing=existing, card_index=card_store.card_index(world_id)
    )
    if errors:
        raise HTTPException(422, {"field_errors": errors})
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


@router.patch("/worlds/{world_id}", response_model=World)
async def update_world(world_id: str, payload: WorldUpdate):
    return world_store.update_world(world_id, payload.name, payload.description)


@router.delete("/worlds/{world_id}", status_code=204)
async def delete_world(world_id: str):
    world_store.delete_world(world_id)


@router.get("/worlds/{world_id}/card-types", response_model=list[CardType])
async def get_card_types(world_id: str):
    return world_store.get_world(world_id).card_types


@router.put("/worlds/{world_id}/card-types", response_model=list[CardType])
async def put_card_types(world_id: str, payload: list[CardType]):
    return world_store.set_card_types(world_id, payload).card_types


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
    values = _validate_or_422(world_id, card_type, payload.fields)
    return card_store.create_card(
        world_id, card_type.id, payload.title, payload.description, values, payload.tags
    )


@router.get("/worlds/{world_id}/cards/{card_id}")
async def get_card(world_id: str, card_id: str):
    card = card_store.get_card(world_id, card_id)
    return {
        "card": card.model_dump(mode="json"),
        "backlinks": [
            {"card_id": other.id, "title": other.title, "relation": relation}
            for other, relation in card_store.backlinks(world_id, card_id)
        ],
    }


@router.patch("/worlds/{world_id}/cards/{card_id}", response_model=Card)
async def update_card(world_id: str, card_id: str, payload: CardUpdate):
    world = world_store.get_world(world_id)
    card = card_store.get_card(world_id, card_id)
    card_type = _card_type_or_400(world, card.type)
    values = (
        _validate_or_422(world_id, card_type, payload.fields, existing=card.fields)
        if payload.fields is not None
        else None
    )
    return card_store.update_card(
        world_id, card_id, payload.title, payload.description, values, payload.tags
    )


@router.delete("/worlds/{world_id}/cards/{card_id}", status_code=204)
async def delete_card(world_id: str, card_id: str):
    card_store.delete_card(world_id, card_id)
