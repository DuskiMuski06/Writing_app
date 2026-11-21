"""A card's written text in reading order: the one source every reader uses (search,
mentions, filters, export, history, the caches). Its twin is static/js/cardtext.js;
tests/test_card_blocks.py runs both on the same cards.

Reading order is the body's rows top to bottom, each row's blocks left to right.
Per block:
  text          its title (when it has one), then its body
  note          its title, then its body
  conversation  its title, then each line as "speaker: text" (or just the text)
  stats         its title, then each row as "label: value" (or whichever is set)
  media         its title, then each caption
  embed         its title
  unknown kind  its title (its data isn't read: this version can't know its shape)

Each part says which block it came from (`block_id`) and which part of it (`slot`),
so a search hit or a mention can point at a block as it pointed at a section. The
label is what readers show as "where": the block's title, else the kind's name
("Section" for a text block, as sections were labelled).
"""

from typing import Any, Iterator, Mapping, NamedTuple

from app.models import Block, Card, FieldKind

KIND_LABELS = {"text": "Section", "note": "Note", "conversation": "Conversation", "stats": "Stats",
               "media": "Media", "embed": "Embed"}


class TextPart(NamedTuple):
    block_id: str
    slot: str        # "title", "body", "line:<id>", "stat:<id>", "caption:<image id>"
    kind: str        # the block's kind
    label: str       # where it is, for a reader: the block's title or the kind's name
    text: str
    heading: bool    # a block's title (search ranks these above body text)


def _str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def block_parts(block: Block, titles: Mapping[str, str] | None = None) -> Iterator[TextPart]:
    """The text parts of one block. `titles` (card id -> title) names card speakers
    in conversations; without it, a card speaker's line shows only its text."""
    kind = block.kind
    title = _str(block.title)
    label = title or KIND_LABELS.get(kind, "Block")
    if title:
        yield TextPart(block.id, "title", kind, label, title, True)
    data = block.data if isinstance(block.data, dict) else {}
    if kind in ("text", "note"):
        yield TextPart(block.id, "body", kind, label, _str(data.get("body")), False)
    elif kind == "conversation":
        for line in data.get("lines") or []:
            if not isinstance(line, dict):
                continue
            speaker = _str(line.get("speaker_name"))
            if not speaker and titles is not None and line.get("speaker_card_id"):
                speaker = titles.get(line["speaker_card_id"], "")
            text = _str(line.get("text"))
            yield TextPart(block.id, f"line:{line.get('id', '')}", kind, label,
                           f"{speaker}: {text}" if speaker and text else (speaker or text), False)
    elif kind == "stats":
        for row in data.get("rows") or []:
            if not isinstance(row, dict):
                continue
            name, value = _str(row.get("label")), _value_str(row.get("value"))
            yield TextPart(block.id, f"stat:{row.get('id', '')}", kind, label,
                           f"{name}: {value}" if name and value else (name or value), False)
    elif kind == "media":
        for image in data.get("images") or []:
            if isinstance(image, dict):
                yield TextPart(block.id, f"caption:{image.get('image_id', '')}", kind, label,
                               _str(image.get("caption")), False)


def _value_str(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value) if isinstance(value, (str, int, float)) else ""


def text_parts(card: Card, titles: Mapping[str, str] | None = None) -> list[TextPart]:
    """Every text part of the card's body, in reading order. Empty parts included
    (a reader that wants only text filters `if p.text`)."""
    return [part for block in card.blocks() for part in block_parts(block, titles)]


def places(card: Card, titles: Mapping[str, str] | None = None) -> list[tuple[str, str]]:
    """(label, text) per part: the shape search, mentions and filters read."""
    return [(p.label, p.text) for p in text_parts(card, titles)]


def card_text(card: Card, titles: Mapping[str, str] | None = None) -> str:
    """The body's text as one string, parts separated by blank lines."""
    return "\n\n".join(p.text for p in text_parts(card, titles) if p.text)


def value_text(kind: FieldKind | None, value: Any) -> str:
    """A property's value as text a reader searches: "" for card references (ids)
    and world dates (structures), which aren't text."""
    if kind in (FieldKind.CARD_REF, FieldKind.CARD_REFS, FieldKind.WORLD_DATE):
        return ""
    if isinstance(value, bool) or value is None or isinstance(value, dict):
        return ""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if isinstance(v, (str, int, float)))
    return str(value)
