"""Pages for managing a world's card types and relation types."""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import FormData

from app import relations
from app.card_types import TONES
from app.models import CardType, FieldDef, FieldKind, World
from app.storage import cards as card_store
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
        {
            "world": world,
            "counts": type_store.cards_per_type(world.id),
            "relation_counts": relations.usage(world, card_store.all_cards(world.id)),
            # Set after a save redirects here, so open workspace windows reload types.
            "saved": bool(request.query_params.get("saved")),
            "error": error,
        },
        status_code=status_code,
    )


def _relation_rows(form: FormData) -> list[dict]:
    rows = []
    for row in form.getlist("rows"):
        prefix = f"rel-{row}-"
        item = {
            "id": str(form.get(prefix + "id", "")),
            "label": str(form.get(prefix + "label", "")),
            "inverse": str(form.get(prefix + "inverse", "")),
            "symmetric": bool(form.get(prefix + "symmetric")),
        }
        if item["id"] or item["label"].strip() or item["inverse"].strip():
            rows.append(item)  # a row added and never filled in is dropped
    return rows


def _relations_response(request: Request, world: World, rows: list[dict], errors: dict | None = None,
                        status_code: int = 200):
    return templates.TemplateResponse(
        request,
        "relation_types_form.html",
        {
            "world": world,
            "rows": rows,
            "usage": relations.usage(world, card_store.all_cards(world.id)),
            "errors": errors or {},
        },
        status_code=status_code,
    )


@router.get("/worlds/{world_id}/relation-types", response_class=HTMLResponse)
async def relation_types_form(request: Request, world_id: str):
    world = world_store.get_world(world_id)
    rows = [r.model_dump(mode="json") for r in world.relation_types]
    return _relations_response(request, world, rows)


@router.post("/worlds/{world_id}/relation-types")
async def save_relation_types(request: Request, world_id: str):
    world = world_store.get_world(world_id)
    rows = _relation_rows(await request.form())
    try:
        cleaned = relations.clean_relation_types(world, rows)
    except relations.InvalidRelationTypes as exc:
        return _relations_response(request, world, rows, exc.errors, status_code=422)
    world_store.set_relation_types(world_id, cleaned)
    return RedirectResponse(f"/worlds/{world_id}/types?saved=relations#relation-types", status_code=303)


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
    return RedirectResponse(f"/worlds/{world_id}/types?saved=type#type-{card_type.id}", status_code=303)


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
    return RedirectResponse(f"/worlds/{world_id}/types?saved=type#type-{type_id}", status_code=303)


@router.post("/worlds/{world_id}/types/{type_id}/delete")
async def delete_type(request: Request, world_id: str, type_id: str):
    try:
        type_store.delete_card_type(world_id, type_id)
    except type_store.TypeInUse as exc:
        return _list_response(request, world_store.get_world(world_id), str(exc), status_code=409)
    return RedirectResponse(f"/worlds/{world_id}/types?saved=type", status_code=303)
