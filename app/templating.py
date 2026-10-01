import zlib
from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.card_types import COLOR_SWATCHES, KIND_LABELS, RELATION_SUGGESTIONS
from app.models import Card, CardType, FieldDef, FieldKind
from app.validation import is_empty

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

# Short, scannable values worth surfacing on a card tile; prose stays on the detail page.
_SUMMARY_KINDS = {FieldKind.SELECT, FieldKind.CARD_REF, FieldKind.NUMBER, FieldKind.DATE, FieldKind.TEXT}


# Card types are told apart by the palette's three accents and their tints (the
# --tone-N variables in theme.css), never by new hues.
TONE_COUNT = 6
_BUILTIN_TONES = {"character": 1, "place": 2, "item": 3, "faction": 6}


def type_tone(card_type: CardType | str | None) -> int:
    """1..TONE_COUNT, picking one of the --tone-N variables in theme.css."""
    type_id = card_type.id if isinstance(card_type, CardType) else (card_type or "")
    tone = _BUILTIN_TONES.get(type_id)
    if tone is None:
        # crc32 rather than hash(): Python salts str hashes per process, which would
        # reshuffle custom-type tones on every restart.
        tone = zlib.crc32(type_id.encode()) % TONE_COUNT + 1
    return tone


def type_color(card_type: CardType | str | None) -> str:
    return f"var(--tone-{type_tone(card_type)})"


def filled_fields(card_type: CardType, card: Card) -> list[FieldDef]:
    return [f for f in card_type.fields if not is_empty(card.fields.get(f.key))]


def summary_fields(card_type: CardType | None, card: Card, limit: int = 2) -> list[FieldDef]:
    if card_type is None:
        return []
    return [f for f in filled_fields(card_type, card) if f.kind in _SUMMARY_KINDS][:limit]


templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
templates.env.globals.update(
    FieldKind=FieldKind,
    RELATION_SUGGESTIONS=RELATION_SUGGESTIONS,
    COLOR_SWATCHES=COLOR_SWATCHES,
    KIND_LABELS=KIND_LABELS,
    type_color=type_color,
    filled_fields=filled_fields,
    summary_fields=summary_fields,
)
