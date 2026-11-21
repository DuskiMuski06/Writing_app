"""Pages for managing a world's card types, relation types and calendar."""

import json

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import FormData

from app import relations, world_calendar
from app.card_types import BUILTIN_CARD_TYPES, TONES
from app.schema_upgrade import GREGORIAN_CALENDAR
from app.models import HEX_COLOR, CardType, FieldDef, FieldKind, World
from app.storage import cards as card_store
from app.storage import types as type_store
from app.storage import worlds as world_store
from app.storage.worlds import NotFound
from app.templating import templates

router = APIRouter()


_BUILTIN_IDS = {t.id for t in BUILTIN_CARD_TYPES}
_BUILTIN_PARENT_ERROR = "A built-in type can't be a subtype."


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


def _typed_color(form: FormData) -> str:
    """The hex typed for a custom colour, or "" when a tone (or Auto) is picked."""
    return str(form.get("color", "")).strip() if form.get("tone") == "custom" else ""


def _color_error(form: FormData) -> str:
    typed = _typed_color(form)
    if form.get("tone") == "custom" and not HEX_COLOR.match(typed):
        return "Enter the colour as # and six hex digits (0–9, a–f)."
    return ""


def _draft_from_form(form: FormData, stored: CardType | None = None) -> CardType:
    # Each field row posts under its own prefix, with "rows" giving the order. Parallel
    # getlist() calls can't be used: unchecked checkboxes send nothing and would shift
    # every later row's values.
    # What the form doesn't post (a type's parent, an option's colour) is kept from
    # the stored type, so saving the form never clears what it doesn't show.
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
                option_colors=_option_colors(form, prefix, stored.field(key) if stored and key else None),
                ref_types=[str(r) for r in form.getlist(prefix + "ref_types")],
            )
        )
    return CardType(
        id="",
        name=str(form.get("name", "")),
        icon=str(form.get("icon", "")),
        tone=_tone(form.get("tone")),
        # A custom colour replaces the tone; picking a tone or Auto clears it.
        color=_typed_color(form) if not _color_error(form) else None,
        description=str(form.get("description", "")),
        fields=fields,
        parent=str(form.get("parent", "")) if "parent" in form else (stored.parent if stored else ""),
    )


def _option_colors(form: FormData, prefix: str, stored: FieldDef | None) -> dict[str, str]:
    raw = form.get(prefix + "option_colors")
    if raw is None:
        return dict(stored.option_colors) if stored else {}
    try:
        value = json.loads(str(raw) or "{}")
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}


def _form_response(
    request: Request,
    world: World,
    card_type: CardType,
    stored: CardType | None,
    errors: dict | None = None,
    status_code: int = 200,
    typed_color: str = "",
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
            "is_builtin": stored is not None and stored.id in _BUILTIN_IDS,
            "has_subtypes": stored is not None and any(t.parent == stored.id for t in world.card_types),
            "parent_choices": [t for t in world.card_types if not t.parent and (stored is None or t.id != stored.id)],
            # A custom colour that didn't validate, shown again for fixing.
            "typed_color": typed_color,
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
            "calendar_example": _example_date(world),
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


# --- calendar ---

def _example_date(world: World) -> str:
    """A sample date in the world's calendar, to show what dates look like."""
    calendar = world.calendar
    if not calendar.eras:
        return ""
    era = calendar.eras[-1]
    date = {"era": era.id, "year": min(340, era.length or 340)}
    if calendar.months:
        month = min(3, len(calendar.months))
        date.update(month=month, day=min(12, calendar.months[month - 1].days))
    return world_calendar.format_date(calendar, date)


def _calendar_rows(form: FormData) -> dict:
    eras = []
    for row in form.getlist("era_rows"):
        p = f"era-{row}-"
        item = {key: str(form.get(p + key, "")) for key in ("id", "name", "short", "length", "counts")}
        if item["id"] or item["name"].strip() or item["short"].strip() or item["length"].strip():
            eras.append(item)  # a row added and left blank is dropped
    months = []
    for row in form.getlist("month_rows"):
        p = f"month-{row}-"
        item = {"name": str(form.get(p + "name", "")), "days": str(form.get(p + "days", ""))}
        if item["name"].strip() or item["days"].strip():
            months.append(item)
    return {"eras": eras, "months": months}


def _calendar_response(request: Request, world: World, calendar: dict, errors: dict | None = None,
                       broken: list[str] | None = None, note: str = "", status_code: int = 200):
    return templates.TemplateResponse(
        request,
        "calendar_form.html",
        {
            "world": world,
            "calendar": calendar,
            "usage": world_calendar.usage(world, card_store.all_cards(world.id)),
            "errors": errors or {},
            "broken": broken or [],
            "note": note,
        },
        status_code=status_code,
    )


@router.get("/worlds/{world_id}/calendar", response_class=HTMLResponse)
async def calendar_form(request: Request, world_id: str):
    world = world_store.get_world(world_id)
    return _calendar_response(request, world, world.calendar.model_dump(mode="json"))


@router.post("/worlds/{world_id}/calendar")
async def save_calendar(request: Request, world_id: str):
    world = world_store.get_world(world_id)
    form = await request.form()
    if form.get("preset") == "gregorian":
        # Fill the form only; nothing is saved until the user presses Save.
        return _calendar_response(request, world, GREGORIAN_CALENDAR,
                                  note="Gregorian calendar loaded. Check it, then save.")
    rows = _calendar_rows(form)
    try:
        calendar = world_calendar.clean_calendar(world, rows)
    except world_calendar.InvalidCalendar as exc:
        return _calendar_response(request, world, rows, exc.errors, status_code=422)
    broken = world_calendar.broken_dates(calendar, world, card_store.all_cards(world_id))
    if broken and not form.get("confirm"):
        # Saving would leave some dates outside the calendar: say which, and ask.
        return _calendar_response(request, world, calendar.model_dump(mode="json"), broken=broken, status_code=409)
    world_store.set_calendar(world_id, calendar)
    return RedirectResponse(f"/worlds/{world_id}/types?saved=calendar#calendar", status_code=303)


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
    form = await request.form()
    if error := _color_error(form):
        return _form_response(request, world, _draft_from_form(form), None, {"color": error}, 422, _typed_color(form))
    try:
        card_type = type_store.save_card_type(world_id, _draft_from_form(form))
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
    form = await request.form()
    if error := _color_error(form):
        return _form_response(request, world, _draft_from_form(form, stored), stored, {"color": error}, 422, _typed_color(form))
    draft = _draft_from_form(form, stored)
    if type_id in _BUILTIN_IDS and draft.parent:
        return _form_response(request, world, draft, stored, {"parent": _BUILTIN_PARENT_ERROR}, 422)
    try:
        type_store.save_card_type(world_id, draft, type_id)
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
