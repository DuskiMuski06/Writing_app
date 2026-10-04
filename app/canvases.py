"""Canvases: cards placed freely on a 2D board.

A canvas document (doc_kinds.CanvasData) holds its own items, one per card, each
with an (x, y) position in canvas units (px at 100% zoom). Positions belong to the
canvas, not the card: the same card can sit in different places on different
canvases, and moving it never touches the card's own file. Items change through
their own endpoints, so two windows moving different cards never overwrite each
other.
"""

import math
from typing import Any

from app.doc_kinds import MAX_COORD
from app.schema_upgrade import new_section_id

MAX_ITEMS = 1000
MAX_BATCH = 200  # cards added, moved or removed in one request


def clean_position(raw: dict[str, Any]) -> tuple[tuple[int, int] | None, dict[str, str]]:
    """(x, y) rounded to whole canvas units, or the errors."""
    errors = {}
    values = []
    for key in ("x", "y"):
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            errors[key] = f"{key} must be a number."
        elif abs(value) > MAX_COORD:
            errors[key] = f"{key} is too far from the middle of the canvas."
        else:
            values.append(round(value))
    return (None, errors) if errors else ((values[0], values[1]), {})


def batch(payload: dict[str, Any], key: str) -> list[Any]:
    """The list under `key`, checked for shape and size; raises ValueError."""
    items = payload.get(key)
    if not isinstance(items, list) or not items:
        raise ValueError(f"{key} must be a non-empty list.")
    if len(items) > MAX_BATCH:
        raise ValueError(f"At most {MAX_BATCH} at a time.")
    return items


def add_cards(data: dict[str, Any], cards: list[Any], card_ids: set[str]) -> tuple[list[str], list[str], dict[str, str]]:
    """Place cards on the canvas (in `data`, in place). Each of `cards` is
    {card_id, x, y}. Cards already on the canvas are skipped (another window may
    have just added them). Returns (new item ids, skipped card ids, errors); with
    errors nothing is changed."""
    items = list(data.get("items", []))
    present = {item["card_id"] for item in items}
    added, skipped, errors = [], [], {}
    for index, raw in enumerate(cards):
        if not isinstance(raw, dict):
            errors[f"cards.{index}"] = "Each card must be an object."
            continue
        card_id = raw.get("card_id")
        if not isinstance(card_id, str) or card_id not in card_ids:
            errors[f"cards.{index}.card_id"] = "That card doesn't exist."
            continue
        position, problems = clean_position(raw)
        errors.update({f"cards.{index}.{k}": v for k, v in problems.items()})
        if problems:
            continue
        if card_id in present:
            skipped.append(card_id)
            continue
        present.add(card_id)
        item = {"id": new_section_id(), "card_id": card_id, "x": position[0], "y": position[1]}
        items.append(item)
        added.append(item["id"])
    if not errors and len(items) > MAX_ITEMS:
        errors["cards"] = f"A canvas holds at most {MAX_ITEMS} cards."
    if not errors:
        data["items"] = items
    return added, skipped, errors


def move_items(data: dict[str, Any], moves: list[Any]) -> dict[str, str]:
    """Move items (in `data`, in place) and bring them to the front, in the order
    given. Each of `moves` is {id, x, y}; ids no longer on the canvas (removed in
    another window) are ignored. Returns the errors; with errors nothing changes."""
    errors = {}
    targets = {}
    for index, raw in enumerate(moves):
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            errors[f"moves.{index}"] = "Each move needs an item id."
            continue
        position, problems = clean_position(raw)
        errors.update({f"moves.{index}.{k}": v for k, v in problems.items()})
        if position:
            targets[raw["id"]] = position
    if errors:
        return errors
    items = list(data.get("items", []))
    by_id = {item["id"]: item for item in items}
    moved = [{**by_id[item_id], "x": x, "y": y} for item_id, (x, y) in targets.items() if item_id in by_id]
    data["items"] = [item for item in items if item["id"] not in targets] + moved
    return {}


def remove_items(data: dict[str, Any], ids: list[Any]) -> list[dict[str, Any]]:
    """Take items off the canvas (in `data`, in place); returns the removed items
    (for Undo). Unknown ids are ignored."""
    wanted = {i for i in ids if isinstance(i, str)}
    items = data.get("items", [])
    data["items"] = [item for item in items if item["id"] not in wanted]
    return [item for item in items if item["id"] in wanted]
