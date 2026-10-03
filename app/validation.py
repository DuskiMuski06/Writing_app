"""Runtime validation of card data.

Card types are user-editable data, so the shape of `card.fields` is not known until
runtime. This walks the type's FieldDef list instead of relying on a static model.
Inline editing sends small partial updates, so each piece is validated on its own
(validate_card_patch) and one bad value never blocks saving the rest.
"""

import re
from typing import Any

from app import world_calendar
from app.models import Calendar, CardType, FieldDef, FieldKind
from app.schema_upgrade import new_section_id, normalize_newlines

_TRUTHY = {"on", "true", "yes", "1"}

# Limits keep a runaway paste or a malformed client from writing huge files.
MAX_TITLE = 300
MAX_HEADING = 300
MAX_BODY = 200_000
MAX_SECTIONS = 500
MAX_ALIAS = 120
MAX_ALIASES = 100
MAX_PROPERTY_LABEL = 120
MAX_PROPERTY_VALUE = 5_000
MAX_CUSTOM_PROPERTIES = 100

_ITEM_ID = re.compile(r"^[a-z0-9]{1,32}$")


def parse_tags(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return []
    parts = raw if isinstance(raw, list) else raw.split(",")
    seen: list[str] = []
    for part in parts:
        tag = str(part).strip()
        if tag and tag not in seen:
            seen.append(tag)
    return seen


def _coerce(field: FieldDef, value: Any) -> Any:
    if field.kind is FieldKind.MULTISELECT:
        if value is None:
            return []
        values = value if isinstance(value, list) else [value]
        return [str(v).strip() for v in values if str(v).strip()]

    if field.kind is FieldKind.BOOLEAN:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in _TRUTHY

    if field.kind is FieldKind.WORLD_DATE:
        return value or None  # checked against the calendar in validate_field

    if value is None:
        return None if field.kind is FieldKind.NUMBER else ""

    if field.kind is FieldKind.NUMBER:
        text = str(value).strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return text  # kept as-is so the error message can report it
        return int(number) if number.is_integer() else number

    if field.kind is FieldKind.LONGTEXT:
        return normalize_newlines(str(value)).strip()
    return str(value).strip()


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value is False


def validate_field(
    field: FieldDef, raw: Any, card_index: dict[str, str] | None = None, calendar: Calendar | None = None
) -> tuple[Any, str | None]:
    """(cleaned value, error message or None) for one field."""
    value = _coerce(field, raw)
    error = None
    if field.required and is_empty(value):
        error = f"{field.label} is required."
    elif field.kind is FieldKind.WORLD_DATE and value is not None:
        if calendar is None:
            error = f"{field.label} can't be checked without the world's calendar."
        else:
            value, error = world_calendar.clean_date(calendar, value, field.label)
    elif field.kind is FieldKind.NUMBER and isinstance(value, str) and value:
        error = f"{field.label} must be a number."
    elif field.kind is FieldKind.SELECT and value and value not in field.options:
        error = f"{value!r} is not a valid option for {field.label}."
    elif field.kind is FieldKind.MULTISELECT:
        unknown = [v for v in value if v not in field.options]
        if unknown:
            error = f"Not valid options for {field.label}: {', '.join(unknown)}."
    elif field.kind is FieldKind.CARD_REF and value and card_index is not None:
        target_type = card_index.get(value)
        if target_type is None:
            error = f"{field.label} points at a card that no longer exists."
        elif field.ref_types and target_type not in field.ref_types:
            error = f"{field.label} must link to: {', '.join(field.ref_types)}."
    elif field.kind in (FieldKind.TEXT, FieldKind.LONGTEXT) and len(value) > MAX_BODY:
        error = f"{field.label} is too long."
    return value, error


def validate_fields(
    card_type: CardType,
    raw: dict[str, Any],
    existing: dict[str, Any] | None = None,
    card_index: dict[str, str] | None = None,
    partial: bool = False,
    calendar: Calendar | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Return (cleaned values, {field_key: error message}).

    With partial=True only the keys present in `raw` are checked and returned, so
    an inline edit to one field doesn't fail because another required field is
    still empty. Keys the type doesn't define are rejected.
    """
    cleaned: dict[str, Any] = {}
    errors: dict[str, str] = {}

    if partial:
        for key in raw:
            if card_type.field(key) is None:
                errors[key] = f"{card_type.name} has no field {key!r}."
        fields = [f for f in card_type.fields if f.key in raw]
    else:
        fields = card_type.fields

    for field in fields:
        value, error = validate_field(field, raw.get(field.key), card_index, calendar)
        if error:
            errors[field.key] = error
        cleaned[field.key] = value

    # Values whose field was removed from the type are carried through rather than
    # dropped, so editing a card never silently destroys prose written under an
    # older version of its type.
    if existing and not partial:
        defined = {f.key for f in card_type.fields}
        for key, value in existing.items():
            if key not in defined:
                cleaned[key] = value

    return cleaned, errors


def _item_id(raw: Any, taken: set[str]) -> str:
    candidate = str(raw or "")
    if not _ITEM_ID.match(candidate) or candidate in taken:
        candidate = new_section_id()
    taken.add(candidate)
    return candidate


def _single_line(value: Any) -> str:
    return " ".join(normalize_newlines(str(value or "")).split("\n")).strip()


def clean_aliases(raw: Any) -> tuple[list[str], str | None]:
    if not isinstance(raw, list):
        return [], "Aliases must be a list."
    seen: dict[str, str] = {}
    for item in raw:
        alias = _single_line(item)
        if alias and alias.lower() not in seen:
            if len(alias) > MAX_ALIAS:
                return [], f"Aliases can be at most {MAX_ALIAS} characters."
            seen[alias.lower()] = alias
    if len(seen) > MAX_ALIASES:
        return [], f"A card can have at most {MAX_ALIASES} aliases."
    return list(seen.values()), None


def validate_card_patch(
    patch: dict[str, Any],
    card_type: CardType,
    existing_fields: dict[str, Any],
    card_index: dict[str, str] | None = None,
    calendar: Calendar | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Clean a partial card update. Returns (changes, {key: error}).

    Only keys present in `patch` are touched. Text is stored exactly as typed apart
    from line endings and surrounding whitespace on single-line values.
    """
    changes: dict[str, Any] = {}
    errors: dict[str, str] = {}

    if "title" in patch:
        title = _single_line(patch["title"])
        if not title:
            errors["title"] = "Title can't be empty."
        elif len(title) > MAX_TITLE:
            errors["title"] = f"Title can be at most {MAX_TITLE} characters."
        else:
            changes["title"] = title

    if "sections" in patch:
        raw = patch["sections"]
        if not isinstance(raw, list) or len(raw) > MAX_SECTIONS:
            errors["sections"] = f"Sections must be a list of at most {MAX_SECTIONS}."
        else:
            taken: set[str] = set()
            sections = []
            for item in raw:
                item = item if isinstance(item, dict) else {}
                heading = _single_line(item.get("heading"))
                body = normalize_newlines(str(item.get("body") or ""))
                if len(heading) > MAX_HEADING or len(body) > MAX_BODY:
                    errors["sections"] = "A section is too long to save."
                    break
                sections.append({"id": _item_id(item.get("id"), taken), "heading": heading, "body": body})
            else:
                changes["sections"] = sections

    if "aliases" in patch:
        aliases, error = clean_aliases(patch["aliases"])
        if error:
            errors["aliases"] = error
        else:
            changes["aliases"] = aliases

    if "tags" in patch:
        changes["tags"] = parse_tags(patch["tags"] if isinstance(patch["tags"], list) else [])

    if "visible" in patch:
        if isinstance(patch["visible"], bool):
            changes["visible"] = patch["visible"]
        else:
            errors["visible"] = "Visible must be true or false."

    if "fields" in patch:
        raw = patch["fields"]
        if not isinstance(raw, dict):
            errors["fields"] = "Fields must be an object."
        else:
            values, field_errors = validate_fields(card_type, raw, card_index=card_index, partial=True, calendar=calendar)
            errors.update({f"fields.{k}": v for k, v in field_errors.items()})
            if not field_errors:
                changes["fields"] = values

    if "properties" in patch:
        raw = patch["properties"]
        allowed = {f.key for f in card_type.fields} | set(existing_fields)
        if not isinstance(raw, list):
            errors["properties"] = "Properties must be a list."
        else:
            keys: list[str] = []
            for key in raw:
                if key not in allowed:
                    errors["properties"] = f"{card_type.name} has no field {key!r}."
                    break
                if key not in keys:
                    keys.append(key)
            else:
                changes["properties"] = keys

    if "custom_properties" in patch:
        raw = patch["custom_properties"]
        if not isinstance(raw, list) or len(raw) > MAX_CUSTOM_PROPERTIES:
            errors["custom_properties"] = f"At most {MAX_CUSTOM_PROPERTIES} custom properties."
        else:
            taken = set()
            props = []
            for item in raw:
                item = item if isinstance(item, dict) else {}
                label = _single_line(item.get("label"))
                value = normalize_newlines(str(item.get("value") or "")).strip()
                if len(label) > MAX_PROPERTY_LABEL or len(value) > MAX_PROPERTY_VALUE:
                    errors["custom_properties"] = "A property is too long to save."
                    break
                props.append({"id": _item_id(item.get("id"), taken), "label": label, "value": value})
            else:
                changes["custom_properties"] = props

    return changes, errors


def validate_card_type(card_type: CardType, others: list[CardType]) -> dict[str, str]:
    """Check a normalised type definition. Field errors are keyed "field-<index>"."""
    errors: dict[str, str] = {}

    if not card_type.name:
        errors["name"] = "Name is required."
    else:
        clash = next((t for t in others if t.name.lower() == card_type.name.lower()), None)
        if clash:
            errors["name"] = f"This world already has a {clash.name} type."

    labels: set[str] = set()
    for index, field in enumerate(card_type.fields):
        name = f"field-{index}"
        if not field.label:
            errors[name] = "Every field needs a label."
        elif field.label.lower() in labels:
            errors[name] = f"There is already a field called {field.label}."
        elif field.kind in (FieldKind.SELECT, FieldKind.MULTISELECT) and not field.options:
            errors[name] = f"{field.label} needs at least one option."
        labels.add(field.label.lower())

    return errors
