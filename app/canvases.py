"""Canvases: cards and notes placed freely on a 2D board.

A canvas document (doc_kinds.CanvasData) holds its own items, one per card, each
with an (x, y) position in canvas units (px at 100% zoom). Positions belong to the
canvas, not the card: the same card can sit in different places on different
canvases, and moving it never touches the card's own file. Items change through
their own endpoints, so two windows moving different cards never overwrite each
other.

A note (P2) is an item with no card and its own text, in the same list: it moves,
stacks and comes off the canvas like a card. An item that names a card no longer
in the world is still a card's item, never a note. Clearing a note's text keeps
the note, empty, where it is; only a removal takes it off.

Since §25 every item has a type (doc_kinds.CANVAS_ITEM_TYPES), implied for cards
and notes. An item can be locked: it isn't moved, its text isn't edited and it
isn't taken off until it's unlocked (a card deleted from the world still goes).
The order of `items` is the drawing order, which `reorder` changes; `insert_items`
puts back or pastes whole items, keeping their ids and places where it can, for
Undo, Redo, Paste and Duplicate.
"""

import math
from typing import Any

from app.doc_kinds import MAX_COORD
from app.schema_upgrade import new_section_id

MAX_ITEMS = 1000
MAX_BATCH = 200  # cards added, moved or removed in one request
MAX_NOTE = 5000  # characters; a longer note is refused, never cut


def item_type(item: dict[str, Any]) -> str:
    """"card", "note", or a later kind that writes its own `type`."""
    return item.get("type") or ("card" if item.get("card_id") else "note")


def is_note(item: dict[str, Any]) -> bool:
    return item_type(item) == "note"


def is_locked(item: dict[str, Any]) -> bool:
    return bool(item.get("locked"))


def notes(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The notes with something written in them, in reading order: top to bottom,
    then left to right. For search, mentions and export; an emptied note holds nothing."""
    written = [item for item in data.get("items", []) if is_note(item) and item.get("text", "").strip()]
    return sorted(written, key=lambda item: (item["y"], item["x"]))


def note_title(text: str, limit: int = 60) -> str:
    """A note's first line with something on it, to name it in lists."""
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    return line if len(line) <= limit else f"{line[:limit].rstrip()}…"


def clean_note(value: Any) -> tuple[str, str]:
    """(the text as typed, with \\r\\n read as \\n; the error, if it can't be saved)."""
    if not isinstance(value, str):
        return "", "A note's text must be text."
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_NOTE:
        return text, f"Notes can be up to {MAX_NOTE:,} characters, and this one has {len(text):,}. It wasn't saved."
    return text, ""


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


def batch(payload: dict[str, Any], key: str, limit: int = MAX_BATCH) -> list[Any]:
    """The list under `key`, checked for shape and size; raises ValueError."""
    items = payload.get(key)
    if not isinstance(items, list) or not items:
        raise ValueError(f"{key} must be a non-empty list.")
    if len(items) > limit:
        raise ValueError(f"At most {limit} at a time.")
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
        errors["cards"] = f"A canvas holds at most {MAX_ITEMS} cards and notes."
    if not errors:
        data["items"] = items
    return added, skipped, errors


def add_notes(data: dict[str, Any], raw_notes: list[Any]) -> tuple[list[str], dict[str, str]]:
    """Put notes on the canvas (in `data`, in place). Each is {text, x, y}, and an
    Undo also sends the `id` it had, which is kept if it's free. Only an Undo may
    bring back an empty note: a new one has something written in it. Returns (the
    items' ids, errors); with errors nothing is changed."""
    items = list(data.get("items", []))
    taken = {item["id"] for item in items}
    added, errors = [], {}
    for index, raw in enumerate(raw_notes):
        if not isinstance(raw, dict):
            errors[f"notes.{index}"] = "Each note must be an object."
            continue
        text, problem = clean_note(raw.get("text", ""))
        wanted = raw.get("id")
        if not problem and not text.strip() and not isinstance(wanted, str):
            problem = "A new note needs some text."
        if problem:
            errors[f"notes.{index}.text"] = problem
        position, problems = clean_position(raw)
        errors.update({f"notes.{index}.{k}": v for k, v in problems.items()})
        if problem or problems:
            continue
        item_id = wanted if isinstance(wanted, str) and wanted and wanted not in taken else new_section_id()
        taken.add(item_id)
        items.append({"id": item_id, "card_id": "", "text": text, "x": position[0], "y": position[1]})
        added.append(item_id)
    if not errors and len(items) > MAX_ITEMS:
        errors["notes"] = f"A canvas holds at most {MAX_ITEMS} cards and notes."
    if not errors:
        data["items"] = items
    return added, errors


def insert_items(data: dict[str, Any], raw_items: list[Any], card_ids: set[str]) -> tuple[list[str], list[str], list[str], dict[str, str]]:
    """Put whole items on the canvas (in `data`, in place): Undo and Redo bring
    back what was there, Paste and Duplicate bring copies. Each is
    {card_id, x, y} for a card or {text, x, y} for a note (empty is allowed: it's a
    copy, not a new note being written), with optional `id` (kept if it's free),
    `locked`, and `index`, the place in the drawing order it goes back to (on top
    without one). A card already on the canvas is skipped, and so is one that isn't
    in the world (deleted, or copied from another world). Returns (the new items'
    ids in the order given, skipped card ids, missing card ids, errors); with
    errors nothing is changed."""
    items = list(data.get("items", []))
    taken = {item["id"] for item in items}
    present = {item["card_id"] for item in items if item.get("card_id")}
    placed: list[tuple[int | None, int, dict[str, Any]]] = []
    added: list[str | None] = []
    skipped, missing, errors = [], [], {}
    for index, raw in enumerate(raw_items):
        added.append(None)
        if not isinstance(raw, dict):
            errors[f"items.{index}"] = "Each item must be an object."
            continue
        kind = raw.get("type") or ("card" if raw.get("card_id") else "note")
        if kind not in ("card", "note"):
            errors[f"items.{index}.type"] = "Only cards and notes can be put on a canvas for now."
            continue
        position, problems = clean_position(raw)
        errors.update({f"items.{index}.{k}": v for k, v in problems.items()})
        at = raw.get("index")
        if at is not None and (isinstance(at, bool) or not isinstance(at, int) or at < 0):
            errors[f"items.{index}.index"] = "index must be a whole number, 0 or more."
        locked = raw.get("locked", False)
        if not isinstance(locked, bool):
            errors[f"items.{index}.locked"] = "locked must be true or false."
        if kind == "card":
            card_id = raw.get("card_id")
            if not isinstance(card_id, str):
                errors[f"items.{index}.card_id"] = "card_id must be text."
                continue
            if problems or f"items.{index}.index" in errors or f"items.{index}.locked" in errors:
                continue
            if card_id not in card_ids:
                missing.append(card_id)
                continue
            if card_id in present:
                skipped.append(card_id)
                continue
            present.add(card_id)
            item = {"id": "", "card_id": card_id, "x": position[0], "y": position[1]}
        else:
            text, problem = clean_note(raw.get("text", ""))
            if problem:
                errors[f"items.{index}.text"] = problem
            if problem or problems or f"items.{index}.index" in errors or f"items.{index}.locked" in errors:
                continue
            item = {"id": "", "card_id": "", "text": text, "x": position[0], "y": position[1]}
        wanted = raw.get("id")
        item["id"] = wanted if isinstance(wanted, str) and wanted and wanted not in taken else new_section_id()
        taken.add(item["id"])
        if locked:
            item["locked"] = True
        added[-1] = item["id"]
        placed.append((at, index, item))
    if errors:
        return [], [], [], errors
    # Those with a place go back to it, lowest first, so each lands where it was
    # among the others; the rest go on top in the order given.
    for at, _, item in sorted((p for p in placed if p[0] is not None), key=lambda p: (p[0], p[1])):
        items.insert(min(at, len(items)), item)
    items.extend(item for at, _, item in placed if at is None)
    if len(items) > MAX_ITEMS:
        return [], [], [], {"items": f"A canvas holds at most {MAX_ITEMS} cards and notes."}
    data["items"] = items
    return [i for i in added if i], skipped, missing, {}


def set_locked(data: dict[str, Any], ids: list[Any], locked: bool) -> list[str]:
    """Lock or unlock items (in `data`, in place); returns the ids that changed.
    Unknown ids are ignored."""
    wanted = {i for i in ids if isinstance(i, str)}
    changed = []
    items = []
    for item in data.get("items", []):
        if item["id"] in wanted and is_locked(item) != locked:
            item = {**item, "locked": locked}
            changed.append(item["id"])
        items.append(item)
    data["items"] = items
    return changed


def reorder(data: dict[str, Any], order: list[Any]) -> dict[str, str]:
    """Change the drawing order (in `data`, in place): the items named in `order`
    are drawn in that order, in the places in the list that they hold now. Items
    not named (added in another window, or naming a card that's gone) keep their
    places; unknown ids are ignored. So the whole order a window knows can be sent
    to bring something to the front, and the order from before to undo it."""
    if not all(isinstance(i, str) for i in order) or len(set(order)) != len(order):
        return {"order": "order must list item ids, each once."}
    items = list(data.get("items", []))
    by_id = {item["id"]: item for item in items}
    named = [by_id[i] for i in order if i in by_id]
    listed = set(order)
    slots = [index for index, item in enumerate(items) if item["id"] in listed]
    for slot, item in zip(slots, named):
        items[slot] = item
    data["items"] = items
    return {}


def set_note_text(data: dict[str, Any], item_id: str, text: str) -> bool:
    """Change a note's text (in `data`, in place), keeping its place. False when
    there's no such note: it was removed in another window, or the item is a card's."""
    items = list(data.get("items", []))
    for index, item in enumerate(items):
        if item["id"] == item_id and is_note(item):
            items[index] = {**item, "text": text}
            data["items"] = items
            return True
    return False


def move_items(data: dict[str, Any], moves: list[Any], front: bool = True) -> dict[str, str]:
    """Move items (in `data`, in place) and, with `front`, bring them to the front,
    in the order given. Each of `moves` is {id, x, y}; ids no longer on the canvas
    (removed in another window) and locked items are left alone. Returns the
    errors; with errors nothing changes."""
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
    locked = {item["id"] for item in items if is_locked(item)}
    targets = {i: at for i, at in targets.items() if i not in locked}
    if not front:
        data["items"] = [{**item, "x": targets[item["id"]][0], "y": targets[item["id"]][1]} if item["id"] in targets else item for item in items]
        return {}
    by_id = {item["id"]: item for item in items}
    moved = [{**by_id[item_id], "x": x, "y": y} for item_id, (x, y) in targets.items() if item_id in by_id]
    data["items"] = [item for item in items if item["id"] not in targets] + moved
    return {}


def remove_items(data: dict[str, Any], ids: list[Any]) -> list[dict[str, Any]]:
    """Take items off the canvas (in `data`, in place); returns the removed items
    (for Undo). Unknown ids are ignored, and locked items stay."""
    wanted = {i for i in ids if isinstance(i, str)} - {item["id"] for item in data.get("items", []) if is_locked(item)}
    items = data.get("items", [])
    data["items"] = [item for item in items if item["id"] not in wanted]
    return [item for item in items if item["id"] in wanted]
