"""Timeline entries: checking them, and finding dates for a timeline to show.

A timeline document (doc_kinds.TimelineData) holds its own entries. An entry is a
titled event with an optional start and end date in the world's calendar, an
optional link back to a card, a place (another card), a note and a lane.
Entries change one at a time
through their own endpoints, so two windows editing different entries never
overwrite each other.

A timeline can also show cards' World date fields (`card_dates`, by field key).
Those aren't copied into the timeline: they're read from the cards each time.
"""

from typing import Any

from app import world_calendar
from app.models import Card, FieldKind, World
from app.schema_upgrade import new_section_id, normalize_newlines

MAX_TITLE = 200
MAX_NOTE = 5_000
MAX_LANE = 60
ENTRY_KEYS = {"title", "card_id", "start", "end", "note", "lane", "place_id"}


def _line(value: Any) -> str:
    return " ".join(str(value or "").split())


def clean_entry(
    world: World,
    card_titles: dict[str, str],
    raw: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """(entry, {key: error}). `raw` may change only some keys of `existing`.

    An entry needs a title or a card; a new entry linked to a card copies the
    card's title, so it still reads the same if the card is later deleted.
    """
    errors: dict[str, str] = {}
    unknown = sorted(set(raw) - ENTRY_KEYS)
    for key in unknown:
        errors[key] = f"{key!r} isn't part of a timeline entry."
    entry = dict(existing or {"id": new_section_id(), "title": "", "card_id": "", "start": None,
                              "end": None, "note": "", "lane": "", "place_id": ""})

    if "card_id" in raw:
        card_id = str(raw["card_id"] or "")
        if card_id and card_id not in card_titles:
            errors["card_id"] = "That card doesn't exist."
        entry["card_id"] = card_id
    if "place_id" in raw:
        place_id = raw["place_id"] if raw["place_id"] is not None else ""
        if not isinstance(place_id, str):
            errors["place_id"] = "The place must be a card id."
            place_id = ""
        elif place_id and place_id not in card_titles and place_id != (existing or {}).get("place_id"):
            errors["place_id"] = "That card doesn't exist."
        entry["place_id"] = place_id
    if "title" in raw:
        entry["title"] = _line(raw["title"])
    if not entry["title"] and entry["card_id"] in card_titles:
        entry["title"] = card_titles[entry["card_id"]]
    if not entry["title"]:
        errors["title"] = "An entry needs a title or a card."
    elif len(entry["title"]) > MAX_TITLE:
        errors["title"] = f"Titles can be at most {MAX_TITLE} characters."

    clean_span(world, raw, entry, errors)

    if "note" in raw:
        entry["note"] = normalize_newlines(str(raw["note"] or "")).strip()
        if len(entry["note"]) > MAX_NOTE:
            errors["note"] = f"Notes can be at most {MAX_NOTE} characters."
    if "lane" in raw:
        entry["lane"] = _line(raw["lane"])
        if len(entry["lane"]) > MAX_LANE:
            errors["lane"] = f"Lane names can be at most {MAX_LANE} characters."
    return entry, errors


def clean_span(world: World, raw: dict[str, Any], item: dict[str, Any], errors: dict[str, str]) -> None:
    """Check `start` and `end` from `raw` into `item` (in place), adding to `errors`.
    Shared by timeline entries and plan scenes (app/plans.py), so both accept the
    same dates."""
    for key, label in (("start", "Start"), ("end", "End")):
        if key in raw:
            value, error = world_calendar.clean_date(world.calendar, raw[key], label)
            if error:
                errors[key] = error
            item[key] = value
    if item["end"] and not item["start"]:
        errors["end"] = "An end needs a start."
    elif item["end"] and "start" not in errors and "end" not in errors:
        start = world_calendar.position(world.calendar, item["start"])
        end = world_calendar.position(world.calendar, item["end"])
        if start is not None and end is not None and end < start:
            errors["end"] = "The end comes before the start."


def date_field_keys(world: World) -> dict[str, str]:
    """Every World date field in the world's card types: key -> label."""
    found: dict[str, str] = {}
    for card_type in world.card_types:
        for field in card_type.fields:
            if field.kind is FieldKind.WORLD_DATE:
                found.setdefault(field.key, field.label)
    return found


def card_dates(world: World, cards: list[Card], keys: list[str]) -> list[dict[str, Any]]:
    """The dates a timeline shows from cards: one item per card per chosen field."""
    wanted = set(keys)
    items = []
    for card in cards:
        for field, value in world_calendar.date_fields(world, card):
            if field.key in wanted:
                items.append({"card_id": card.id, "field": field.key, "label": field.label, "date": value})
    return items
