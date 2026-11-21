"""Templates (spec 14): structure the user saved from a card, applied to others.

A template keeps which of the type's fields show and in which column, the shapes
of the card's own properties (label, kind, options, colours, reference types) and
its rows of blocks with their kinds, titles, widths and settings. Content is
emptied: no text, pictures, stat values, conversation lines, captions or
embedded documents. A block of a kind this version doesn't know isn't kept (its
data can't be told apart from content), and the caller is told how many.

The app ships no templates and never writes text into one: every name and title
in a template is the user's own.

Applying adds, never removes: fields not shown yet, custom properties the card
doesn't have (by label and kind), and the template's rows after the card's own,
all with new ids. The result goes through the card patch's own validation.
"""

from typing import Any

from app import schema_upgrade
from app.models import Card, Template, TemplateProperty, World
from app.validation import _single_line

MAX_NAME = 80
MAX_TEMPLATES = 200


class TemplateError(ValueError):
    def __init__(self, errors: dict[str, str]):
        super().__init__(next(iter(errors.values())))
        self.errors = errors


def _new_id() -> str:
    return schema_upgrade.new_section_id()


def empty_data(kind: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """A block's data with its content taken out; None for a kind this version doesn't know."""
    data = data or {}
    if kind == "text":
        return {"body": ""}
    if kind == "note":
        return {"body": "", "tone": data.get("tone", "")}
    if kind == "stats":
        # Labels are the block's structure (like a heading); values are content.
        return {"rows": [{"id": _new_id(), "label": r.get("label", ""), "value": "", "max": r.get("max")}
                         for r in data.get("rows") or [] if isinstance(r, dict)], "tone": data.get("tone", "")}
    if kind == "conversation":
        return {"lines": []}
    if kind == "media":
        return {"images": [], "show_captions": data.get("show_captions", True) is not False}
    if kind == "embed":
        return {"doc_kind": data.get("doc_kind"), "doc_id": "", "view": None, "height": data.get("height")}
    return None


def body_structure(body: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """(rows with content emptied, how many blocks of unknown kinds were left out)."""
    rows, skipped = [], 0
    for row in body:
        blocks, widths = [], []
        for block, width in zip(row.get("blocks") or [], row.get("widths") or [1] * len(row.get("blocks") or [])):
            data = empty_data(block.get("kind", ""), block.get("data") or {})
            if data is None:
                skipped += 1
                continue
            blocks.append({"id": _new_id(), "kind": block["kind"], "title": block.get("title", ""),
                           "show_title": block.get("show_title", True), "title_size": block.get("title_size", 2),
                           "collapsed": block.get("collapsed", False), "data": data})
            widths.append(width)
        if blocks:
            total = sum(widths) or 1
            rows.append({"id": _new_id(), "blocks": blocks, "widths": [w / total for w in widths]})
    return rows, skipped


def from_card(card: Card, name: str, type_id: str) -> tuple[Template, int]:
    data = card.model_dump(mode="json")
    columns = data.get("property_columns") or {}
    body, skipped = body_structure(data.get("body") or [])
    template = Template(
        name=name, type_id=type_id,
        properties=[{"key": f"f:{key}", "column": columns.get(f"f:{key}", 0)} for key in card.properties],
        custom_properties=[TemplateProperty(label=p.label, kind=p.kind, options=list(p.options), option_colors=dict(p.option_colors),
                                            ref_types=list(p.ref_types), column=columns.get(f"c:{p.id}", 0))
                           for p in card.custom_properties],
        body=body,
    )
    return template, skipped


def clean_name(raw: Any) -> str:
    name = _single_line(raw)
    if not name:
        raise TemplateError({"name": "A template needs a name."})
    if len(name) > MAX_NAME:
        raise TemplateError({"name": f"Names can be at most {MAX_NAME} characters."})
    return name


def clean_type(world: World, raw: Any) -> str:
    type_id = str(raw or "")
    if type_id and world.card_type(type_id) is None:
        raise TemplateError({"type_id": "That card type doesn't exist in this world."})
    return type_id


def _is_blank_body(card: Card) -> bool:
    """Nothing written in it: no blocks, or only empty text blocks (a new card's)."""
    return all(b.kind == "text" and not str((b.data or {}).get("body") or "").strip() and not b.title.strip() for b in card.blocks())


def patch_for(card: Card, template: Template, world: World, replace_blank: bool = False) -> dict[str, Any]:
    """The card patch that applies `template` to `card`: only additions. With
    `replace_blank` (a card being created), a body with nothing written in it is
    replaced instead of added to."""
    card_type = world.card_type(card.type)
    fields = {f.key for f in card_type.fields} if card_type else set()
    properties = list(card.properties)
    columns = dict(card.property_columns)
    for item in template.properties:
        key = str(item.get("key", ""))
        if not key.startswith("f:") or key[2:] not in fields:
            continue
        if key[2:] not in properties:
            properties.append(key[2:])
            if item.get("column") == 1 and key not in columns:
                columns[key] = 1
    customs = [p.model_dump(mode="json") for p in card.custom_properties]
    have = {(p["label"].casefold(), p["kind"]) for p in customs}
    for shape in template.custom_properties:
        if (shape.label.casefold(), shape.kind.value) in have:
            continue
        new_id = _new_id()
        customs.append({"id": new_id, "label": shape.label, "kind": shape.kind.value, "options": list(shape.options),
                        "option_colors": dict(shape.option_colors), "ref_types": list(shape.ref_types), "value": None})
        have.add((shape.label.casefold(), shape.kind.value))
        if shape.column == 1:
            columns[f"c:{new_id}"] = 1
    rows, _ = body_structure([r.model_dump(mode="json") for r in template.body])  # fresh ids each time
    current = [r.model_dump(mode="json") for r in card.body]
    body = rows if replace_blank and _is_blank_body(card) else current + rows
    return {"properties": properties, "custom_properties": customs, "property_columns": columns, "body": body}


def undo_of(card: Card) -> dict[str, Any]:
    """What a card held before a template was applied: put back with one patch."""
    data = card.model_dump(mode="json")
    return {key: data[key] for key in ("properties", "custom_properties", "property_columns", "body")}


def default_for(world: World, type_id: str) -> Template | None:
    """The template new cards of this type start with: exactly one marked for it."""
    marked = [t for t in world.templates if t.type_id == type_id and t.use_for_new]
    return marked[0] if len(marked) == 1 else None
