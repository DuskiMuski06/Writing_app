"""Property changes beyond one card (app/storage/props.py), and the world's option
lists offered when a new select copies an existing one (spec 5)."""
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import JSONResponse

from app import cardrefs
from app.models import FieldKind
from app.storage import props, snapshot
from app.storage import cards as card_store
from app.storage import worlds as world_store

router = APIRouter(prefix="/api/worlds/{world_id}", tags=["properties"])


def _run(fn, *args, **kwargs) -> JSONResponse:
    try:
        result = fn(*args, **kwargs)
    except props.PropertyError as exc:
        raise HTTPException(exc.status, {"message": str(exc)})
    if not kwargs.get("dry_run") and "undo" in result:
        result["cards_changed"] = [card_store.get_card(args[0], cid).model_dump(mode="json")
                                   for cid in result["undo"]["cards"]][:200]
    return JSONResponse(result)


@router.post("/card-types/{type_id}/fields/{key}/change")
def change_field(world_id: str, type_id: str, key: str, payload: dict[str, Any] = Body(...)):
    """Rename a type's field or change its kind, options or ref types; every card's
    value is converted. `dry_run` answers how many cards and values it touches and
    how many values can't be converted (`lost`) or keep only part (`confirm`)."""
    change = {k: payload[k] for k in ("label", "kind", "options", "option_colors", "ref_types") if k in payload}
    return _run(props.change_field, world_id, type_id, key, change, dry_run=bool(payload.get("dry_run")))


@router.post("/card-types/{type_id}/fields/{key}/options")
def option_op(world_id: str, type_id: str, key: str, payload: dict[str, Any] = Body(...)):
    """add, color, rename or remove one option of a type's select field."""
    return _run(props.option_op, world_id, type_id, key, str(payload.get("op", "")), str(payload.get("option", "")),
                to=str(payload.get("to", "")), color=str(payload.get("color", "") or ""),
                dry_run=bool(payload.get("dry_run")))


@router.post("/cards/{card_id}/custom/{prop_id}/to-type")
def custom_to_type(world_id: str, card_id: str, prop_id: str, payload: dict[str, Any] = Body(default={})):
    """The card's own property becomes a field of its type (spec 1, "Add to card type")."""
    return _run(props.custom_to_type, world_id, card_id, prop_id, dry_run=bool(payload.get("dry_run")))


@router.post("/properties/undo")
def undo(world_id: str, payload: dict[str, Any] = Body(...)):
    world_store.get_world(world_id)
    try:
        result = props.undo(world_id, payload.get("undo"))
    except props.PropertyError as exc:
        raise HTTPException(exc.status, {"message": str(exc)})
    cards = payload.get("undo", {}).get("cards", {})
    result["cards_changed"] = [c.model_dump(mode="json") for c in (snapshot.get(world_id, cid) for cid in cards) if c]
    return JSONResponse(result)


@router.get("/option-lists")
def option_lists(world_id: str):
    """Every select list in the world, for a new select to copy: type fields first
    (by type), then cards' own select properties (one per distinct list)."""
    world = world_store.get_world(world_id)
    lists, seen = [], set()
    for card_type in world.card_types:
        for field in card_type.fields:
            if field.kind in (FieldKind.SELECT, FieldKind.MULTISELECT) and field.options:
                lists.append({"label": field.label, "source": card_type.name, "options": field.options,
                              "option_colors": field.option_colors})
                seen.add(tuple(field.options))
    for card in snapshot.cards(world_id):
        for prop in card.custom_properties:
            if prop.kind in (FieldKind.SELECT, FieldKind.MULTISELECT) and prop.options and tuple(prop.options) not in seen:
                seen.add(tuple(prop.options))
                lists.append({"label": prop.label or "Property", "source": card.title, "options": prop.options,
                              "option_colors": prop.option_colors})
    return JSONResponse({"lists": lists})
