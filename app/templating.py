from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.card_types import KIND_LABELS, TONE_NAMES, TONES, TYPE_ICONS
from app.models import Card, CardType, FieldDef, FieldKind
from app.schema_upgrade import default_tone
from app.validation import is_empty

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

# Short, scannable values worth surfacing on a card tile; prose stays on the detail page.
_SUMMARY_KINDS = {FieldKind.SELECT, FieldKind.CARD_REF, FieldKind.CARD_REFS, FieldKind.NUMBER, FieldKind.DATE, FieldKind.TEXT}


def type_tone(card_type: CardType | str | None) -> int:
    """1..6, picking one of the --tone-N variables in theme.css."""
    if isinstance(card_type, CardType):
        return card_type.resolved_tone
    return default_tone(card_type or "")


def type_color(card_type: CardType | str | None) -> str:
    """CSS for a type's colour: its custom hex, else its tone variable."""
    if isinstance(card_type, CardType) and card_type.color:
        return card_type.color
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
    TONES=TONES,
    TONE_NAMES=TONE_NAMES,
    TYPE_ICONS=TYPE_ICONS,
    KIND_LABELS=KIND_LABELS,
    type_color=type_color,
    filled_fields=filled_fields,
    summary_fields=summary_fields,
)
