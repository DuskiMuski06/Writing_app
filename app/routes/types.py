"""Pages for managing a world's card types."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import FormData

from app.card_types import TONES
from app.models import CardType, FieldDef, FieldKind, World
from app.storage import types as type_store
from app.storage import worlds as world_store
from app.storage.worlds import NotFound
from app.templating import templates

router = APIRouter()


def _kind(value: object) -> FieldKind:
    try:
        return FieldKind(str(value))
    except ValueError:
        return FieldKind.TEXT


def _tone(value: object) -> int:
    try:
        tone = int(str(value))
    except ValueError:
        return 0
    return tone if tone in TONES else 0


def _draft_from_form(form: FormData) -> CardType:
    # Each field row posts under its own prefix, with "rows" giving the order. Parallel
    # getlist() calls can't be used: unchecked checkboxes send nothing and would shift
    # every later row's values.
    fields: list[FieldDef] = []
    for row in form.getlist("rows"):
        prefix = f"field-{row}-"
        label = str(form.get(prefix + "label", "")).strip()
        key = str(form.get(prefix + "key", "")).strip()
        if not label and not key:
            continue  # a row that was added and never filled in
        fields.append(
            FieldDef(
                key=key,
                label=label,
                kind=_kind(form.get(prefix + "kind")),
                required=bool(form.get(prefix + "required")),
                help=str(form.get(prefix + "help", "")),
                options=str(form.get(prefix + "options", "")).splitlines(),
                ref_types=[str(r) for r in form.getlist(prefix + "ref_types")],
            )
        )
    return CardType(
        id="",
        name=str(form.get("name", "")),
        icon=str(form.get("icon", "")),
        tone=_tone(form.get("tone")),
        description=str(form.get("description", "")),
        fields=fields,
    )


def _form_response(
    request: Request,
    world: World,
    card_type: CardType,
    stored: CardType | None,
    errors: dict | None = None,
    status_code: int = 200,
):
    counts = type_store.cards_per_type(world.id)
    return templates.TemplateResponse(
        request,
        "type_form.html",
        {
            "world": world,
            "card_type": card_type,
            "is_new": stored is None,
            # Only fields already saved are locked; re-rendered new rows stay editable.
            "locked_keys": {f.key for f in stored.fields} if stored else set(),
            "other_types": [t for t in world.card_types if stored is None or t.id != stored.id],
            "self_ref": type_store.SELF_REF if stored is None else stored.id,
            "card_count": counts.get(stored.id, 0) if stored else 0,
            "errors": errors or {},
        },
        status_code=status_code,
    )


def _list_response(request: Request, world: World, error: str = "", status_code: int = 200):
    return templates.TemplateResponse(
        request,
        "types_list.html",
        {"world": world, "counts": type_store.cards_per_type(world.id), "error": error},
        status_code=status_code,
    )


@router.get("/worlds/{world_id}/types", response_class=HTMLResponse)
async def types_index(request: Request, world_id: str):
    return _list_response(request, world_store.get_world(world_id))


@router.get("/worlds/{world_id}/types/new", response_class=HTMLResponse)
async def new_type_form(request: Request, world_id: str):
    world = world_store.get_world(world_id)
    draft = CardType(id="", name="", fields=[FieldDef(key="", label="")])
    return _form_response(request, world, draft, stored=None)


@router.post("/worlds/{world_id}/types")
async def create_type(request: Request, world_id: str):
    world = world_store.get_world(world_id)
    try:
        card_type = type_store.save_card_type(world_id, _draft_from_form(await request.form()))
    except type_store.InvalidCardType as exc:
        return _form_response(request, world, exc.card_type, None, exc.errors, status_code=422)
    return RedirectResponse(f"/worlds/{world_id}/types#type-{card_type.id}", status_code=303)


@router.get("/worlds/{world_id}/types/{type_id}", response_class=HTMLResponse)
async def edit_type_form(request: Request, world_id: str, type_id: str):
    world = world_store.get_world(world_id)
    stored = world.card_type(type_id)
    if stored is None:
        raise NotFound(f"card type {type_id!r} not found")
    return _form_response(request, world, stored, stored)


@router.post("/worlds/{world_id}/types/{type_id}")
async def save_type(request: Request, world_id: str, type_id: str):
    world = world_store.get_world(world_id)
    stored = world.card_type(type_id)
    if stored is None:
        raise NotFound(f"card type {type_id!r} not found")
    try:
        type_store.save_card_type(world_id, _draft_from_form(await request.form()), type_id)
    except type_store.InvalidCardType as exc:
        return _form_response(request, world, exc.card_type, stored, exc.errors, status_code=422)
    return RedirectResponse(f"/worlds/{world_id}/types#type-{type_id}", status_code=303)


@router.post("/worlds/{world_id}/types/{type_id}/delete")
async def delete_type(request: Request, world_id: str, type_id: str):
    try:
        type_store.delete_card_type(world_id, type_id)
    except type_store.TypeInUse as exc:
        return _list_response(request, world_store.get_world(world_id), str(exc), status_code=409)
    return RedirectResponse(f"/worlds/{world_id}/types", status_code=303)
