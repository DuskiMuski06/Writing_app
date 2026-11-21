"""Changing properties beyond one card (spec 1, 2 and 5): a type's field renamed or
given another kind (its values converted on every card of the type, app/convert.py),
a select's options added, coloured, renamed or removed (every card using one
follows), and a card's own property turned into a field of its type.

Each operation can be asked first with `dry_run` (what it would change: how many
cards, how many values would be lost or kept only in part) and returns, once done,
an `undo` record: the type as it was and, per card changed, the values it replaced
and the revision it saved. `undo()` puts them back on every card not saved again
since, and says which were left as they are. Nothing is ever dropped without the
count having been shown first (the client asks with dry_run and confirms).
"""

import re
from typing import Any

from app import cardrefs, convert, validation
from app.models import Card, CardType, FieldDef, FieldKind, World, slugify
from app.storage import cards as card_store
from app.storage import history, worlds
from app.storage.worlds import NotFound


class PropertyError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


CHOICE = (FieldKind.SELECT, FieldKind.MULTISELECT)


def _type_and_field(world: World, type_id: str, key: str) -> tuple[CardType, FieldDef]:
    card_type = world.card_type(type_id)
    if card_type is None:
        raise NotFound(f"card type {type_id!r} not found")
    field = card_type.field(key)
    if field is None:
        raise NotFound(f"{card_type.name} has no field {key!r}")
    return card_type, field


def _cards_of(world_id: str, type_id: str) -> list[Card]:
    return [c for c in card_store.all_cards(world_id) if c.type == type_id]


def _replace_type(world_id: str, world: World, new_type: CardType) -> None:
    worlds.set_card_types(world_id, [new_type if t.id == new_type.id else t for t in world.card_types])


def _save_values(world_id: str, card_ids: list[str], apply) -> dict[str, dict[str, Any]]:
    """Run apply(card) -> {key: old value} | None on each card under its lock, save
    the changed ones (keeping the version they replace), and return the undo record."""
    undo: dict[str, dict[str, Any]] = {}
    with history.forced("property change"):
        for card_id in card_ids:
            with card_store.card_lock(world_id, card_id):
                card = card_store.get_card(world_id, card_id)
                before = apply(card)
                if before is None:
                    continue
                saved = card_store.save_card(world_id, card)
                undo[card_id] = {**before, "revision": saved.revision}
    return undo


# --- a type's field: label, kind, options, ref types ---

def seed_options(values: list[Any]) -> list[str]:
    """The distinct one-line texts among `values`, in first-seen order, as options."""
    seen: list[str] = []
    for value in values:
        if isinstance(value, str) and value and value == value.strip() and "\n" not in value \
                and len(value) <= validation.MAX_OPTION and value not in seen:
            seen.append(value)
    return seen[: validation.MAX_OPTIONS]


def change_field(world_id: str, type_id: str, key: str, change: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
    """Rename a type's field and/or give it another kind (or options, colours, ref
    types). Values on every card of the type are converted by app/convert.py."""
    with worlds.world_lock(world_id):
        world = worlds.get_world(world_id)
        card_type, field = _type_and_field(world, type_id, key)
        new = field.model_copy(deep=True)
        if "label" in change:
            label = validation._single_line(change["label"])
            if not label:
                raise PropertyError("A property needs a name.")
            if len(label) > validation.MAX_PROPERTY_LABEL:
                raise PropertyError("That name is too long.")
            if any(f.key != key and f.label.lower() == label.lower() for f in card_type.fields):
                raise PropertyError(f"{card_type.name} already has a property called {label}.")
            new.label = label
        if "kind" in change:
            try:
                new.kind = FieldKind(change["kind"])
            except ValueError:
                raise PropertyError("That isn't a kind of property.")
        if "options" in change or "option_colors" in change:
            options, colors, error = validation.clean_options(change.get("options", new.options),
                                                              change.get("option_colors", new.option_colors))
            if error:
                raise PropertyError(error)
            new.options, new.option_colors = options, colors
        if new.kind not in CHOICE:
            new.options, new.option_colors = [], {}
        if "ref_types" in change:
            valid = {t.id for t in world.card_types}
            new.ref_types = [t for t in change["ref_types"] or [] if isinstance(t, str) and t in valid]
        if not cardrefs.is_ref(new.kind):
            new.ref_types = []
        cards = _cards_of(world_id, type_id)
        values = [c.fields.get(key) for c in cards if key in c.fields]
        if new.kind in CHOICE and field.kind in (FieldKind.TEXT, FieldKind.LONGTEXT) and "options" not in change:
            # Text made a select: its own values become the options, so none is lost.
            new.options = seed_options(values)
        counts = convert.tally(values, field.kind, new.kind, new.options, world.calendar)
        summary = {"cards": len(cards), "values": sum(1 for v in values if not convert.is_empty(v)), **counts,
                   "type": card_type.name}
        if dry_run:
            return summary

        new_type = card_type.model_copy(deep=True)
        new_type.fields = [new if f.key == key else f for f in card_type.fields]
        _replace_type(world_id, world, new_type)

    def apply(card: Card):
        if key not in card.fields or field.kind == new.kind:
            return None
        old = card.fields[key]
        outcome, value = convert.convert(old, field.kind, new.kind, new.options, world.calendar)
        card.fields[key] = convert.empty(new.kind) if outcome == "lost" else value
        return {"fields": {key: old}} if card.fields[key] != old else None

    undo = _save_values(world_id, [c.id for c in cards], apply)
    worlds.touch(world_id)
    return {**summary, "field": new.model_dump(mode="json"),
            "undo": {"type": card_type.model_dump(mode="json"), "cards": undo}}


# --- a select's options ---

def _rename_value(value: Any, old: str, to: str) -> Any:
    if isinstance(value, list):
        return list(dict.fromkeys(to if v == old else v for v in value))
    return to if value == old else value


def _drop_value(value: Any, option: str) -> Any:
    if isinstance(value, list):
        return [v for v in value if v != option]
    return "" if value == option else value


def option_op(world_id: str, type_id: str, key: str, op: str, option: str, to: str = "", color: str = "",
              dry_run: bool = False) -> dict[str, Any]:
    """add (with an optional colour), color, rename (every card using it follows) or
    remove (every card using it loses it: counted first) one option of a type's
    select or multiselect field."""
    with worlds.world_lock(world_id):
        world = worlds.get_world(world_id)
        card_type, field = _type_and_field(world, type_id, key)
        if field.kind not in CHOICE:
            raise PropertyError(f"{field.label} has no options.")
        option = validation._single_line(option)
        to = validation._single_line(to)
        options, colors = list(field.options), dict(field.option_colors)
        cards = _cards_of(world_id, type_id)
        using = [c for c in cards if option in (c.fields.get(key) if isinstance(c.fields.get(key), list) else [c.fields.get(key)])]
        if op == "add":
            if not option:
                raise PropertyError("An option needs some text.")
            if option in options:
                raise PropertyError(f"{field.label} already has the option {option}.")
            options.append(option)
            if color:
                colors[option] = color
        elif op == "color":
            if option not in options:
                raise PropertyError(f"{field.label} has no option {option}.")
            if color:
                colors[option] = color
            else:
                colors.pop(option, None)
        elif op == "rename":
            if option not in options:
                raise PropertyError(f"{field.label} has no option {option}.")
            if not to:
                raise PropertyError("An option needs some text.")
            if to != option and to in options:
                raise PropertyError(f"{field.label} already has the option {to}.")
            options = [to if o == option else o for o in options]
            if option in colors:
                colors[to] = colors.pop(option)
        elif op == "remove":
            if option not in options:
                raise PropertyError(f"{field.label} has no option {option}.")
            options.remove(option)
            colors.pop(option, None)
        else:
            raise PropertyError("Unknown option change.")
        options, colors, error = validation.clean_options(options, colors)
        if error:
            raise PropertyError(error)
        summary = {"cards_using": len(using), "type": card_type.name, "cards": len(cards)}
        if dry_run:
            return summary
        new_type = card_type.model_copy(deep=True)
        for f in new_type.fields:
            if f.key == key:
                f.options, f.option_colors = options, colors
        _replace_type(world_id, world, new_type)

    def apply(card: Card):
        if key not in card.fields:
            return None
        old = card.fields[key]
        if op == "rename":
            card.fields[key] = _rename_value(old, option, to)
        elif op == "remove":
            card.fields[key] = _drop_value(old, option)
        return {"fields": {key: old}} if card.fields[key] != old else None

    undo = _save_values(world_id, [c.id for c in using], apply) if op in ("rename", "remove") else {}
    worlds.touch(world_id)
    field_now = next(f for f in new_type.fields if f.key == key)
    return {**summary, "field": field_now.model_dump(mode="json"),
            "undo": {"type": card_type.model_dump(mode="json"), "cards": undo}}


# --- a card's own property becomes a field of its type ---

def _field_key(label: str, taken: set[str]) -> str:
    base = re.sub(r"-", "_", slugify(label, 30)) or "property"
    key, n = base, 2
    while key in taken:
        key, n = f"{base}_{n}", n + 1
    return key


def custom_to_type(world_id: str, card_id: str, prop_id: str, dry_run: bool = False) -> dict[str, Any]:
    """The custom property becomes a field of the card's type: shown on every card of
    the type (added to their property rows), its value kept on this card, in the
    same column. Other cards start with it empty."""
    with worlds.world_lock(world_id):
        world = worlds.get_world(world_id)
        card = card_store.get_card(world_id, card_id)
        card_type = world.card_type(card.type)
        if card_type is None:
            raise PropertyError("This card's type isn't in this world.")
        prop = next((p for p in card.custom_properties if p.id == prop_id), None)
        if prop is None:
            raise NotFound("That property isn't on this card now.")
        if not prop.label.strip():
            raise PropertyError("Give the property a name first.")
        if any(f.label.lower() == prop.label.strip().lower() for f in card_type.fields):
            raise PropertyError(f"{card_type.name} already has a property called {prop.label.strip()}.")
        others = [c for c in card_store.all_cards(world_id) if c.type == card_type.id and c.id != card_id]
        summary = {"type": card_type.name, "cards": len(others) + 1}
        if dry_run:
            return summary
        taken = {f.key for f in card_type.fields} | {k for c in [card, *others] for k in c.fields}
        key = _field_key(prop.label, taken)
        field = FieldDef(key=key, label=prop.label.strip(), kind=prop.kind, options=prop.options,
                         option_colors=prop.option_colors, ref_types=prop.ref_types if cardrefs.is_ref(prop.kind) else [])
        new_type = card_type.model_copy(deep=True)
        new_type.fields.append(field)
        _replace_type(world_id, world, new_type)

    def apply_source(c: Card):
        before = {"fields": {key: c.fields[key]} if key in c.fields else {}, "properties": list(c.properties),
                  "drop_fields": [] if key in c.fields else [key],
                  "custom_properties": [p.model_dump(mode="json") for p in c.custom_properties],
                  "property_columns": dict(c.property_columns)}
        current = next((p for p in c.custom_properties if p.id == prop_id), None)
        if current is None:
            return None
        c.fields[key] = current.value
        c.custom_properties = [p for p in c.custom_properties if p.id != prop_id]
        position = c.properties + [key]
        c.properties = position
        column = c.property_columns.pop(f"c:{prop_id}", None)
        if column:
            c.property_columns[f"f:{key}"] = column
        return before

    def apply_other(c: Card):
        if key in c.properties:
            return None
        before = {"properties": list(c.properties)}
        c.properties = c.properties + [key]
        return before

    undo = _save_values(world_id, [card_id], apply_source)
    undo.update(_save_values(world_id, [c.id for c in others], apply_other))
    worlds.touch(world_id)
    return {**summary, "key": key, "field": field.model_dump(mode="json"),
            "undo": {"type": card_type.model_dump(mode="json"), "cards": undo}}


# --- undo, for all three ---

UNDO_KEYS = {"fields", "properties", "custom_properties", "property_columns"}


def undo(world_id: str, record: dict[str, Any]) -> dict[str, Any]:
    """Put back what one of the operations above changed: the type as it was, and
    each card's replaced values where the card hasn't been saved since."""
    if not isinstance(record, dict) or not isinstance(record.get("cards"), dict):
        raise PropertyError("Nothing to undo.")
    try:
        old_type = CardType.model_validate(record["type"])
    except Exception:
        raise PropertyError("Nothing to undo.")
    with worlds.world_lock(world_id):
        world = worlds.get_world(world_id)
        if world.card_type(old_type.id) is not None:
            _replace_type(world_id, world, old_type)
    restored, skipped = [], []
    with history.forced("undo"):
        for card_id, change in record["cards"].items():
            if not isinstance(change, dict):
                continue
            try:
                with card_store.card_lock(world_id, card_id):
                    card = card_store.get_card(world_id, card_id)
                    if card.revision != change.get("revision"):
                        skipped.append(card.title)
                        continue
                    data = card.model_dump(mode="json")
                    for name in UNDO_KEYS & change.keys():
                        data[name] = {**data["fields"], **change[name]} if name == "fields" else change[name]
                    for gone in change.get("drop_fields") or []:  # keys the operation added
                        data["fields"].pop(gone, None)
                    card_store.save_card(world_id, Card.model_validate(data))
                    restored.append(card_id)
            except NotFound:
                continue
    worlds.touch(world_id)
    return {"restored": len(restored), "skipped": skipped}
