import zlib
from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.card_types import RELATION_SUGGESTIONS
from app.models import Card, CardType, FieldDef, FieldKind
from app.validation import is_empty

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

# Short, scannable values worth surfacing on a card tile; prose stays on the detail page.
_SUMMARY_KINDS = {FieldKind.SELECT, FieldKind.CARD_REF, FieldKind.NUMBER, FieldKind.DATE, FieldKind.TEXT}


def type_color(card_type: CardType | str | None) -> str:
    if isinstance(card_type, CardType):
        if card_type.color:
            return card_type.color
        seed = card_type.id
    else:
        seed = card_type or ""
    # crc32 rather than hash(): Python salts str hashes per process, which would
    # reshuffle custom-type colours on every restart.
    return f"hsl({zlib.crc32(seed.encode()) % 360} 55% 58%)"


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
    type_color=type_color,
    filled_fields=filled_fields,
    summary_fields=summary_fields,
)
