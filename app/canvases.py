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

from pydantic import ValidationError

from app.doc_kinds import (CANVAS_FIELDS, CANVAS_ITEM_TYPES, CANVAS_LATER_TYPES, MAX_CANVAS_ITEMS, MAX_CANVAS_STROKES,
                           MAX_COORD, CanvasItem)
from app.schema_upgrade import new_section_id

MAX_ITEMS = MAX_CANVAS_ITEMS        # everything but strokes
MAX_STROKES = MAX_CANVAS_STROKES
MAX_BATCH = 200  # cards added, moved or removed in one request
MAX_NOTE = 5000  # characters; a longer note is refused, never cut


def item_type(item: dict[str, Any]) -> str:
    """"card", "note", or a later kind that writes its own `type`."""
    return item.get("type") or ("card" if item.get("card_id") else "note")


def is_note(item: dict[str, Any]) -> bool:
    return item_type(item) == "note"


def is_locked(item: dict[str, Any]) -> bool:
    return bool(item.get("locked"))


def limit_problem(items: list[dict[str, Any]]) -> str:
    """What's over a canvas's limits, or "": 1,000 cards, notes, frames, checklists
    and connectors together, and 3,000 strokes apart (§25)."""
    strokes = sum(1 for item in items if item_type(item) == "stroke")
    if len(items) - strokes > MAX_ITEMS:
        return f"A canvas holds at most {MAX_ITEMS:,} cards and notes (frames, checklists and connectors count too; strokes don't)."
    if strokes > MAX_STROKES:
        return f"A canvas holds at most {MAX_STROKES:,} pen strokes and shapes."
    return ""


def check_canvas(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Rules beyond the model (doc_kinds.CHECKS): the limits by kind; and a
    connector's end naming an item that isn't on the canvas (taken off by a card's
    deletion, or in another window) is let go where it is, never left dangling."""
    items = data.get("items", [])
    problem = limit_problem(items)
    if problem:
        return data, {"data.items": problem}
    ids = {item["id"] for item in items}
    fixed = []
    for item in items:
        if item_type(item) == "connector":
            for end in ("from", "to"):
                if item.get(f"{end}_id") and item[f"{end}_id"] not in ids:
                    item = {k: v for k, v in item.items() if k != f"{end}_id"}  # "" is the default, never written
        fixed.append(item)
    data["items"] = fixed
    return data, {}


def attached(items: list[dict[str, Any]], ids: set[str]) -> list[dict[str, Any]]:
    """The connectors with an end on one of `ids`."""
    return [i for i in items if item_type(i) == "connector" and (i.get("from_id") in ids or i.get("to_id") in ids)]


def let_go(connector: dict[str, Any], gone: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """A connector whose end item is going: that end stays as a point where the
    item was (near its top-left corner's middle: the server doesn't know its size)."""
    out = dict(connector)
    for end in ("from", "to"):
        item = gone.get(out.get(f"{end}_id", ""))
        if item:
            out.update({f"{end}_id": "", f"{end}_x": item.get("x", 0) + 80, f"{end}_y": item.get("y", 0) + 24})
    return out


def notes(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The notes with something written in them, in reading order: top to bottom,
    then left to right. For search, mentions and export; an emptied note holds nothing."""
    written = [item for item in data.get("items", []) if is_note(item) and item.get("text", "").strip()]
    return sorted(written, key=lambda item: (item["y"], item["x"]))


def checklists(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The checklists with a title or a line, in reading order, for search and export."""
    written = [item for item in data.get("items", []) if item_type(item) == "checklist"
               and (item.get("title", "").strip() or any(line.get("text", "").strip() for line in item.get("lines", [])))]
    return sorted(written, key=lambda item: (item["y"], item["x"]))


def checklist_text(item: dict[str, Any]) -> str:
    return "\n".join(line.get("text", "") for line in item.get("lines", []) if line.get("text", "").strip())


MAX_LABELS = 40


def clean_status_labels(world: Any, raw: Any) -> tuple[list[Any], dict[str, str]]:
    """The world's status labels as sent: [{id?, name, tone}]. Ids are kept for
    labels that exist, so items keep theirs; a new one gets a fresh id. Names are
    unique (ignoring case). Returns (labels, errors)."""
    from app.models import StatusLabel, new_id
    errors: dict[str, str] = {}
    if not isinstance(raw, list):
        return [], {"labels": "Send a list of labels."}
    if len(raw) > MAX_LABELS:
        return [], {"labels": f"A world can have at most {MAX_LABELS} status labels."}
    existing = {label.id for label in world.status_labels}
    seen: set[str] = set()
    out = []
    for index, item in enumerate(raw):
        item = item if isinstance(item, dict) else {}
        name = " ".join(str(item.get("name") or "").split())
        if not name:
            errors[f"labels.{index}.name"] = "A label needs a name."
            continue
        if len(name) > 40:
            errors[f"labels.{index}.name"] = "Label names can be at most 40 characters."
            continue
        if name.casefold() in seen:
            errors[f"labels.{index}.name"] = f"There's already a label called “{name}”."
            continue
        seen.add(name.casefold())
        tone = item.get("tone", 0)
        if not isinstance(tone, int) or isinstance(tone, bool) or not 0 <= tone <= 6:
            errors[f"labels.{index}.tone"] = "A label's colour is 0 (none) to 6."
            continue
        given = str(item.get("id") or "")
        out.append(StatusLabel(id=given if given in existing else new_id(name), name=name, tone=tone))
    return out, errors


def frames(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The frames with a title, in reading order, for search."""
    named = [item for item in data.get("items", []) if item_type(item) == "frame" and item.get("title", "").strip()]
    return sorted(named, key=lambda item: (item["y"], item["x"]))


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
    if not errors and limit_problem(items):
        errors["cards"] = limit_problem(items)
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
        note = {"id": item_id, "card_id": "", "text": text, "x": position[0], "y": position[1]}
        if raw.get("format") is not None:  # P5: written with its formatting
            try:
                note = CanvasItem.model_validate({**note, "format": raw["format"]}).model_dump(mode="json")
            except ValidationError:
                errors[f"notes.{index}.format"] = "That formatting can't be read."
                continue
        items.append(note)
        added.append(item_id)
    if not errors and limit_problem(items):
        errors["notes"] = limit_problem(items)
    if not errors:
        data["items"] = items
    return added, errors


def _built(raw: dict[str, Any], kind: str, position: tuple[int, int]) -> tuple[dict[str, Any] | None, str]:
    """An item of `kind` from what was sent: only that kind's fields, checked by the model."""
    item = {k: raw[k] for k in CANVAS_FIELDS[kind] | {"locked"} if k in raw}
    item.update({"id": "pending", "type": kind, "x": position[0], "y": position[1]})
    try:
        return CanvasItem.model_validate(item).model_dump(mode="json"), ""
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        return None, f"{where}: {first['msg']}" if where else first["msg"].removeprefix("Value error, ")


def insert_items(data: dict[str, Any], raw_items: list[Any], card_ids: set[str]) -> tuple[list[str], list[str], list[str], dict[str, str]]:
    """Put whole items on the canvas (in `data`, in place): Undo and Redo bring
    back what was there, Paste and Duplicate bring copies, and new connectors (and
    later frames, checklists and strokes) are made here. Each is {card_id, x, y} for
    a card, {text, x, y} for a note (empty is allowed: it's a copy, not a new note
    being written), or {type, x, y, …} with that kind's fields, with optional `id`
    (kept if it's free), `locked`, and `index`, the place in the drawing order it
    goes back to (on top without one). A card already on the canvas is skipped, and
    so is one that isn't in the world (deleted, or copied from another world).
    Returns (the new items' ids in the order given, skipped card ids, missing card
    ids, errors); with errors nothing is changed."""
    items = list(data.get("items", []))
    taken = {item["id"] for item in items}
    present = {item["card_id"] for item in items if item.get("card_id")}
    placed: list[tuple[int | None, int, dict[str, Any]]] = []
    added: list[str | None] = []
    renamed: dict[str, str] = {}
    skipped, missing, errors = [], [], {}
    for index, raw in enumerate(raw_items):
        added.append(None)
        if not isinstance(raw, dict):
            errors[f"items.{index}"] = "Each item must be an object."
            continue
        kind = raw.get("type") or ("card" if raw.get("card_id") else "note")
        if kind not in CANVAS_ITEM_TYPES or kind in CANVAS_LATER_TYPES:
            errors[f"items.{index}.type"] = f"Items of type “{kind}” can't be put on a canvas yet." if kind in CANVAS_LATER_TYPES else "Unknown kind of canvas item."
            continue
        position, problems = clean_position({"x": raw.get("x", 0), "y": raw.get("y", 0)} if kind == "connector" else raw)
        errors.update({f"items.{index}.{k}": v for k, v in problems.items()})
        at = raw.get("index")
        if at is not None and (isinstance(at, bool) or not isinstance(at, int) or at < 0):
            errors[f"items.{index}.index"] = "index must be a whole number, 0 or more."
        if not isinstance(raw.get("locked", False), bool):
            errors[f"items.{index}.locked"] = "locked must be true or false."
        if any(key.startswith(f"items.{index}.") for key in errors):
            continue
        if kind == "card":
            card_id = raw.get("card_id")
            if not isinstance(card_id, str):
                errors[f"items.{index}.card_id"] = "card_id must be text."
                continue
            if card_id not in card_ids:
                missing.append(card_id)
                continue
            if card_id in present:
                skipped.append(card_id)
                continue
            present.add(card_id)
        if kind == "note":
            text, problem = clean_note(raw.get("text", ""))
            if problem:
                errors[f"items.{index}.text"] = problem
                continue
            raw = {**raw, "text": text}
        item, problem = _built(raw, kind, position)
        if problem:
            errors[f"items.{index}"] = problem
            continue
        wanted = raw.get("id")
        item["id"] = wanted if isinstance(wanted, str) and wanted and wanted not in taken else new_section_id()
        if isinstance(wanted, str) and wanted and wanted != item["id"]:
            renamed[wanted] = item["id"]
        taken.add(item["id"])
        added[-1] = item["id"]
        placed.append((at, index, item))
    if errors:
        return [], [], [], errors
    # Connectors sent with the items they join follow those items' new ids.
    for _, _, item in placed:
        for end in ("from_id", "to_id"):
            if item.get(end) in renamed:
                item[end] = renamed[item[end]]
    # Those with a place go back to it, lowest first, so each lands where it was
    # among the others; the rest go on top in the order given.
    for at, _, item in sorted((p for p in placed if p[0] is not None), key=lambda p: (p[0], p[1])):
        items.insert(min(at, len(items)), item)
    items.extend(item for at, _, item in placed if at is None)
    problem = limit_problem(items)
    if problem:
        return [], [], [], {"items": problem}
    data["items"] = items
    return [i for i in added if i], skipped, missing, {}


def edit_item(data: dict[str, Any], item_id: str, fields: Any) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """Change some of an item's own fields (in `data`, in place): a connector's
    label, direction, look and ends, a frame's title, size or fold, a tone, a card
    tile's size, a checklist's lines… (CANVAS_FIELDS; never a card's card_id or a
    note's text, which has its own endpoint). Returns (what those fields were
    before, for Undo; errors). None with no errors: the item isn't on the canvas."""
    if not isinstance(fields, dict) or not fields:
        return None, {"fields": "fields must be a non-empty object."}
    items = list(data.get("items", []))
    index = next((n for n, item in enumerate(items) if item["id"] == item_id), None)
    if index is None:
        return None, {}
    item = items[index]
    kind = item_type(item)
    allowed = CANVAS_FIELDS[kind] - {"card_id", "text"}
    unknown = sorted(set(fields) - allowed)
    if unknown:
        return None, {f"fields.{unknown[0]}": f"A {kind} has no “{unknown[0]}” to change here."}
    if is_locked(item):
        return None, {"locked": "That item is locked. Unlock it to change it."}
    defaults = {name: f.get_default(call_default_factory=True) for name, f in CanvasItem.model_fields.items()}
    before = {k: item.get(k, defaults[k]) for k in fields}
    try:
        changed = CanvasItem.model_validate({**item, **fields, "type": kind}).model_dump(mode="json")
    except ValidationError as exc:
        first = exc.errors()[0]
        return None, {"fields." + ".".join(str(part) for part in first["loc"]): first["msg"].removeprefix("Value error, ")}
    for end in ("from_id", "to_id"):
        if fields.get(end) and fields[end] not in {i["id"] for i in items}:
            return None, {f"fields.{end}": "That item isn't on this canvas."}
    items[index] = changed
    data["items"] = items
    return before, {}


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


KEEP_FORMAT = object()


def set_note_text(data: dict[str, Any], item_id: str, text: str, fmt: Any = KEEP_FORMAT) -> bool:
    """Change a note's text (in `data`, in place), keeping its place, and its
    formatting (P5) when one is sent (None for none); without one, the formatting
    it had is fitted to the new text. False when there's no such note: it was
    removed in another window, or the item is a card's."""
    items = list(data.get("items", []))
    for index, item in enumerate(items):
        if item["id"] == item_id and is_note(item):
            changed = {**item, "text": text}
            if fmt is not KEEP_FORMAT:
                changed.pop("format", None)
                if fmt is not None:
                    changed["format"] = fmt
            items[index] = CanvasItem.model_validate(changed).model_dump(mode="json")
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
    (for Undo), in drawing order. Unknown ids are ignored, and locked items stay.
    The connectors joined to what goes, go with it (and come back with its Undo);
    a locked one stays, its end let go where the item was."""
    items = data.get("items", [])
    wanted = {i for i in ids if isinstance(i, str)} - {item["id"] for item in items if is_locked(item)}
    gone = {item["id"]: item for item in items if item["id"] in wanted}
    wanted |= {c["id"] for c in attached(items, set(gone)) if not is_locked(c)}
    kept = [let_go(item, gone) if item_type(item) == "connector" and item["id"] not in wanted else item
            for item in items if item["id"] not in wanted]
    data["items"] = kept
    return [item for item in items if item["id"] in wanted]
