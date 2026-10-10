"""Runtime validation of card data.

Card types are user-editable data, so the shape of `card.fields` is not known until
runtime. This walks the type's FieldDef list instead of relying on a static model.
Inline editing sends small partial updates, so each piece is validated on its own
(validate_card_patch) and one bad value never blocks saving the rest.
"""

import re
import unicodedata
from typing import Any, Callable, Iterable

from app import lexicon, tags as tag_rules, world_calendar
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
    existing_tags: Iterable[str] = (),
    known_tags: Callable[[], dict[str, str]] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Clean a partial card update. Returns (changes, {key: error}).

    Tags follow app/tags.py: those already on the card (`existing_tags`) are kept
    as stored; new ones are cleaned and take the world's spelling (`known_tags`).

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
        tags, error = tag_rules.clean_tags(patch["tags"], existing_tags, known_tags)
        if error:
            errors["tags"] = error
        else:
            changes["tags"] = tags

    if "visible" in patch:
        if isinstance(patch["visible"], bool):
            changes["visible"] = patch["visible"]
        else:
            errors["visible"] = "Visible must be true or false."

    if "track_mentions" in patch:
        if isinstance(patch["track_mentions"], bool):
            changes["track_mentions"] = patch["track_mentions"]
        else:
            errors["track_mentions"] = "Finding mentions must be on or off."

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


# --- dictionary: words, letter maps and fused pairs ---

MAX_SPELLING = 100
MAX_PRONUNCIATION = 100
MAX_PART_OF_SPEECH = 40
MAX_SENSES = 50
MAX_SUBSENSES = 20
MAX_DEFINITION = 2_000
MAX_EXAMPLE = 1_000
MAX_WORD_SECTIONS = 30
MAX_WORD_HEADING = 120
MAX_WORD_BODY = 20_000
MAX_WORD_RELATIONS = 100
MAX_MAP_ROWS = 200
MAX_SEQUENCE = 4
MAX_FONT_OUTPUT = 16
MAX_FUSED_PAIRS = 100
MAX_PASTE_LINES = 1_000
MAX_PASTE_CHARS = 200_000

WORD_PATCHABLE = {"spelling", "pronunciation", "part_of_speech", "senses", "sections"}


def clean_spelling(raw: Any) -> tuple[str, str | None]:
    spelling = lexicon.normalize_spelling(raw)
    if not spelling:
        return "", "A word needs a spelling."
    if len(spelling) > MAX_SPELLING:
        return "", f"Spellings can be at most {MAX_SPELLING} characters."
    return spelling, None


def _clean_text(raw: Any, limit: int, what: str) -> tuple[str, str | None]:
    text = _single_line(raw)
    if len(text) > limit:
        return "", f"{what} can be at most {limit:,} characters."
    return text, None


def _clean_senses(raw: Any) -> tuple[list[dict[str, Any]], str | None]:
    if not isinstance(raw, list) or len(raw) > MAX_SENSES:
        return [], f"A word can have at most {MAX_SENSES} senses."
    taken: set[str] = set()
    senses = []

    def entry(item: Any) -> tuple[dict[str, Any], str | None]:
        item = item if isinstance(item, dict) else {}
        definition, error = _clean_text(item.get("definition"), MAX_DEFINITION, "Definitions")
        example, example_error = _clean_text(item.get("example"), MAX_EXAMPLE, "Examples")
        return {"id": _item_id(item.get("id"), taken), "definition": definition, "example": example}, error or example_error

    for item in raw:
        sense, error = entry(item)
        if error:
            return [], error
        subs = item.get("subsenses", []) if isinstance(item, dict) else []
        if not isinstance(subs, list) or len(subs) > MAX_SUBSENSES:
            return [], f"A sense can have at most {MAX_SUBSENSES} sub-senses."
        sense["subsenses"] = []
        for sub in subs:
            # One level only: anything nested deeper is ignored, not stored.
            cleaned, error = entry(sub)
            if error:
                return [], error
            sense["subsenses"].append(cleaned)
        senses.append(sense)
    return senses, None


def _clean_word_sections(raw: Any) -> tuple[list[dict[str, Any]], str | None]:
    if not isinstance(raw, list) or len(raw) > MAX_WORD_SECTIONS:
        return [], f"A word can have at most {MAX_WORD_SECTIONS} sections."
    taken: set[str] = set()
    sections = []
    for item in raw:
        item = item if isinstance(item, dict) else {}
        heading = _single_line(item.get("heading"))
        body = normalize_newlines(str(item.get("body") or ""))
        if len(heading) > MAX_WORD_HEADING:
            return [], f"Section headings can be at most {MAX_WORD_HEADING} characters."
        if len(body) > MAX_WORD_BODY:
            return [], f"Sections can be at most {MAX_WORD_BODY:,} characters."
        sections.append({"id": _item_id(item.get("id"), taken), "heading": heading, "body": body})
    return sections, None


def validate_word_patch(patch: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Clean a partial word update (or a new word's fields). Returns (changes,
    {key: error}); as with cards, one bad value doesn't hold back the others."""
    changes: dict[str, Any] = {}
    errors: dict[str, str] = {}
    cleaners = {
        "spelling": clean_spelling,
        "pronunciation": lambda raw: _clean_text(raw, MAX_PRONUNCIATION, "Pronunciations"),
        "part_of_speech": lambda raw: _clean_text(raw, MAX_PART_OF_SPEECH, "Parts of speech"),
        "senses": _clean_senses,
        "sections": _clean_word_sections,
    }
    for key, clean in cleaners.items():
        if key in patch:
            value, error = clean(patch[key])
            if error:
                errors[key] = error
            else:
                changes[key] = value
    return changes, errors


def _bad_sequence(seq: str) -> str | None:
    if not seq:
        return "Type the letters this row stands for."
    if len(seq) > MAX_SEQUENCE:
        return f"A row can match at most {MAX_SEQUENCE} letters."
    if any(c.isspace() or unicodedata.category(c) == "Cc" for c in seq):
        return "Spaces and control characters can't be mapped."
    return None


def check_language_data(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Rules for a language's settings beyond their types. Sequences are stored
    NFC and lower-case, since matching ignores case. Errors are keyed like the
    other document errors ("data.letter_maps.glyph.3.seq")."""
    errors: dict[str, str] = {}
    if data["script"] not in lexicon.SCRIPTS:
        errors["data.script"] = "Unknown script."
    elif data["script"] == "font" and not data.get("font"):
        errors["data.script"] = "Upload a font first."

    for kind in ("glyph", "font"):
        rows = data["letter_maps"][kind]
        if len(rows) > MAX_MAP_ROWS:
            errors[f"data.letter_maps.{kind}"] = f"A letter map can have at most {MAX_MAP_ROWS} rows."
            continue
        seen: set[str] = set()
        for index, row in enumerate(rows):
            key = f"data.letter_maps.{kind}.{index}"
            row["seq"] = unicodedata.normalize("NFC", row["seq"]).lower()
            problem = _bad_sequence(row["seq"])
            if problem is None and row["seq"] in seen:
                problem = f"“{row['seq']}” is already in the map."
            if problem:
                errors[f"{key}.seq"] = problem
            seen.add(row["seq"])
            if kind == "glyph" and not 0 <= row["slot"] < lexicon.SLOT_COUNT:
                errors[f"{key}.slot"] = f"Slots run from 0 to {lexicon.SLOT_COUNT - 1}."
            if kind == "font":
                out = row["out"]
                if not out:
                    errors[f"{key}.out"] = "Type what the font should draw."
                elif len(out) > MAX_FONT_OUTPUT:
                    errors[f"{key}.out"] = f"A row can produce at most {MAX_FONT_OUTPUT} characters."
                elif any(unicodedata.category(c) == "Cc" for c in out):
                    errors[f"{key}.out"] = "Control characters can't be drawn."

    pairs = data["fused_pairs"]
    if len(pairs) > MAX_FUSED_PAIRS:
        errors["data.fused_pairs"] = f"At most {MAX_FUSED_PAIRS} fused pairs."
    else:
        seen_pairs: set[tuple[int, int]] = set()
        for index, pair in enumerate(pairs):
            if not all(0 <= slot < lexicon.SLOT_COUNT for slot in pair):
                errors[f"data.fused_pairs.{index}"] = f"Slots run from 0 to {lexicon.SLOT_COUNT - 1}."
            elif tuple(pair) in seen_pairs:
                errors[f"data.fused_pairs.{index}"] = "That pair is already in the list."
            seen_pairs.add(tuple(pair))
    return data, errors
