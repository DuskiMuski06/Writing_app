from collections import Counter

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import FormData

from app.documents import list_documents, world_payload
from app.models import Card, CardType, FieldKind, World
from app.routes.images import ERROR_MESSAGES as IMAGE_ERRORS
from app.storage import cards as card_store
from app.storage import worlds as world_store
from app.storage.worlds import NotFound
from app.templating import templates
from app.validation import is_empty, parse_tags, validate_fields

router = APIRouter()

FIELD_PREFIX = "f_"


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _raw_fields(form: FormData, card_type: CardType) -> dict:
    raw: dict = {}
    for field in card_type.fields:
        name = FIELD_PREFIX + field.key
        if field.kind is FieldKind.MULTISELECT:
            raw[field.key] = form.getlist(name)
        else:
            raw[field.key] = form.get(name)
    return raw


def _ref_choices(world_id: str, card_type: CardType, exclude_id: str = "") -> dict[str, list[Card]]:
    """Candidate targets for each card_ref field, filtered by that field's ref_types."""
    if not any(f.kind is FieldKind.CARD_REF for f in card_type.fields):
        return {}
    everything = card_store.all_cards(world_id)
    choices: dict[str, list[Card]] = {}
    for field in card_type.fields:
        if field.kind is not FieldKind.CARD_REF:
            continue
        choices[field.key] = [
            c
            for c in everything
            if c.id != exclude_id and (not field.ref_types or c.type in field.ref_types)
        ]
    return choices


def _type_map(world: World) -> dict[str, CardType]:
    return {t.id: t for t in world.card_types}


def _card_type_or_404(world: World, card: Card) -> CardType:
    card_type = world.card_type(card.type)
    if card_type is None:
        raise NotFound(f"card type {card.type!r} is no longer defined in this world")
    return card_type


def _form_response(
    request: Request,
    world: World,
    card: Card,
    card_type: CardType,
    errors: dict | None = None,
    status_code: int = 200,
):
    """The shared create/edit form; an empty card.id means "new"."""
    return templates.TemplateResponse(
        request,
        "card_form.html",
        {
            "world": world,
            "card": card,
            "card_type": card_type,
            "is_new": not card.id,
            "errors": errors or {},
            "ref_choices": _ref_choices(world.id, card_type, exclude_id=card.id),
        },
        status_code=status_code,
    )


def _workspace_response(request: Request, world: World | None, open_card: str = ""):
    context: dict = {"world": world, "bootstrap": {
        "world": world_payload(world) if world else None,
        "worlds": [w.model_dump(mode="json") for w in world_store.list_worlds()],
        "documents": list_documents(world.id) if world else [],
        "open": open_card,
    }}
    return templates.TemplateResponse(request, "workspace.html", context)


@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    worlds = world_store.list_worlds()  # most recently updated first
    if worlds:
        return _redirect(f"/worlds/{worlds[0].id}")
    return _workspace_response(request, None)


@router.post("/worlds")
async def create_world(name: str = Form(""), description: str = Form("")):
    world = world_store.create_world(name, description)
    return _redirect(f"/worlds/{world.id}")


@router.post("/worlds/{world_id}/edit")
async def edit_world(world_id: str, name: str = Form(""), description: str = Form("")):
    world_store.update_world(world_id, name, description)
    return _redirect(f"/worlds/{world_id}")


@router.post("/worlds/{world_id}/delete")
async def delete_world(world_id: str):
    world_store.delete_world(world_id)
    return _redirect("/")


@router.get("/worlds/{world_id}", response_class=HTMLResponse)
async def workspace(request: Request, world_id: str, open: str = Query("")):
    return _workspace_response(request, world_store.get_world(world_id), open)


@router.get("/worlds/{world_id}/classic", response_class=HTMLResponse)
async def world_view(
    request: Request,
    world_id: str,
    type_id: str = Query("", alias="type"),
    tag: str = Query(""),
    q: str = Query(""),
):
    world = world_store.get_world(world_id)
    everything = card_store.all_cards(world_id)
    context = {
        "world": world,
        "cards": card_store.list_cards(world_id, type_id or None, tag or None, q or None),
        "cards_by_id": {c.id: c for c in everything},
        "type_map": _type_map(world),
        "type_counts": Counter(c.type for c in everything),
        "active_type": type_id,
        "active_tag": tag,
        "query": q,
        "tags": card_store.all_tags(world_id),
        "total": len(everything),
    }
    # htmx swaps just the grid; a normal navigation gets the whole page.
    template = "partials/card_grid.html" if request.headers.get("hx-request") else "world_view.html"
    return templates.TemplateResponse(request, template, context)


@router.get("/worlds/{world_id}/cards/new", response_class=HTMLResponse)
async def new_card_form(request: Request, world_id: str, type_id: str = Query("", alias="type")):
    world = world_store.get_world(world_id)
    if not world.card_types:
        return _redirect(f"/worlds/{world_id}/types/new")
    card_type = world.card_type(type_id) or world.card_types[0]
    return _form_response(request, world, Card(id="", type=card_type.id, title=""), card_type)


@router.post("/worlds/{world_id}/cards")
async def create_card(request: Request, world_id: str):
    world = world_store.get_world(world_id)
    form = await request.form()
    card_type = world.card_type(str(form.get("type", "")))
    if card_type is None:
        raise NotFound("unknown card type")

    title = str(form.get("title", ""))
    description = str(form.get("description", ""))
    tags = parse_tags(str(form.get("tags", "")))
    values, errors = validate_fields(
        card_type, _raw_fields(form, card_type), card_index=card_store.card_index(world_id)
    )
    if not title.strip():
        errors["title"] = "Title is required."

    if errors:
        draft = Card(id="", type=card_type.id, title=title, description=description,
                     fields=values, tags=tags)
        return _form_response(request, world, draft, card_type, errors, status_code=422)

    card = card_store.create_card(world_id, card_type.id, title, description, values, tags)
    return _redirect(f"/worlds/{world_id}/cards/{card.id}")


@router.get("/worlds/{world_id}/cards/{card_id}", response_class=HTMLResponse)
async def card_detail(request: Request, world_id: str, card_id: str, image_error: str = ""):
    world = world_store.get_world(world_id)
    card = card_store.get_card(world_id, card_id)
    card_type = _card_type_or_404(world, card)
    everything = card_store.all_cards(world_id)
    defined = {f.key for f in card_type.fields}
    return templates.TemplateResponse(
        request,
        "card_detail.html",
        {
            "world": world,
            "card": card,
            "card_type": card_type,
            "cards_by_id": {c.id: c for c in everything},
            "link_targets": [c for c in everything if c.id != card.id],
            "backlinks": card_store.backlinks(world_id, card.id),
            "image_error": IMAGE_ERRORS.get(image_error, ""),
            # Values kept from fields since removed from the type (see validate_fields).
            "orphan_fields": {
                k: v for k, v in card.fields.items() if k not in defined and not is_empty(v)
            },
        },
    )


@router.get("/worlds/{world_id}/cards/{card_id}/edit", response_class=HTMLResponse)
async def edit_card_form(request: Request, world_id: str, card_id: str):
    world = world_store.get_world(world_id)
    card = card_store.get_card(world_id, card_id)
    return _form_response(request, world, card, _card_type_or_404(world, card))


@router.post("/worlds/{world_id}/cards/{card_id}")
async def save_card(request: Request, world_id: str, card_id: str):
    world = world_store.get_world(world_id)
    card = card_store.get_card(world_id, card_id)
    card_type = _card_type_or_404(world, card)

    form = await request.form()
    title = str(form.get("title", ""))
    description = str(form.get("description", ""))
    tags = parse_tags(str(form.get("tags", "")))
    values, errors = validate_fields(
        card_type,
        _raw_fields(form, card_type),
        existing=card.fields,
        card_index=card_store.card_index(world_id),
    )
    if not title.strip():
        errors["title"] = "Title is required."

    if errors:
        card.title = title
        card.description = description
        card.fields = values
        card.tags = tags
        return _form_response(request, world, card, card_type, errors, status_code=422)

    card_store.update_card(world_id, card_id, title, description, values, tags)
    return _redirect(f"/worlds/{world_id}/cards/{card_id}")


@router.post("/worlds/{world_id}/cards/{card_id}/delete")
async def delete_card(world_id: str, card_id: str):
    card_store.delete_card(world_id, card_id)
    return _redirect(f"/worlds/{world_id}")


@router.post("/worlds/{world_id}/cards/{card_id}/links")
async def add_link(
    world_id: str,
    card_id: str,
    target_card_id: str = Form(""),
    relation: str = Form(""),
):
    if target_card_id:
        card_store.add_link(world_id, card_id, target_card_id, relation)
    return _redirect(f"/worlds/{world_id}/cards/{card_id}")


@router.post("/worlds/{world_id}/cards/{card_id}/links/delete")
async def remove_link(
    world_id: str,
    card_id: str,
    target_card_id: str = Form(""),
    relation: str = Form(""),
):
    card_store.remove_link(world_id, card_id, target_card_id, relation)
    return _redirect(f"/worlds/{world_id}/cards/{card_id}")
