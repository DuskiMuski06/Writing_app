"""Runtime validation of a card's custom fields against its CardType.

Card types are user-editable data, so the shape of `card.fields` is not known until
runtime. This walks the type's FieldDef list instead of relying on a static model.
"""

from typing import Any

from app.models import CardType, FieldDef, FieldKind

_TRUTHY = {"on", "true", "yes", "1"}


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

    return str(value).strip()


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value is False


def validate_fields(
    card_type: CardType,
    raw: dict[str, Any],
    existing: dict[str, Any] | None = None,
    card_index: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Return (cleaned values, {field_key: error message})."""
    cleaned: dict[str, Any] = {}
    errors: dict[str, str] = {}

    for field in card_type.fields:
        value = _coerce(field, raw.get(field.key))

        if field.required and _is_empty(value):
            errors[field.key] = f"{field.label} is required."
        elif field.kind is FieldKind.NUMBER and isinstance(value, str) and value:
            errors[field.key] = f"{field.label} must be a number."
        elif field.kind is FieldKind.SELECT and value and value not in field.options:
            errors[field.key] = f"{value!r} is not a valid option for {field.label}."
        elif field.kind is FieldKind.MULTISELECT:
            unknown = [v for v in value if v not in field.options]
            if unknown:
                errors[field.key] = f"Not valid options for {field.label}: {', '.join(unknown)}."
        elif field.kind is FieldKind.CARD_REF and value and card_index is not None:
            target_type = card_index.get(value)
            if target_type is None:
                errors[field.key] = f"{field.label} points at a card that no longer exists."
            elif field.ref_types and target_type not in field.ref_types:
                errors[field.key] = (
                    f"{field.label} must link to: {', '.join(field.ref_types)}."
                )

        cleaned[field.key] = value

    # Values whose field was removed from the type are carried through rather than
    # dropped, so editing a card never silently destroys prose written under an
    # older version of its type.
    if existing:
        defined = {f.key for f in card_type.fields}
        for key, value in existing.items():
            if key not in defined:
                cleaned[key] = value

    return cleaned, errors
