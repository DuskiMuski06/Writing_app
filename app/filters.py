"""The filter engine: which cards a filter spec matches. The only place server-side
filter logic lives; saved filters (the "filter" document kind) and the unsaved
preview both call run().

A spec (FilterSpec, also a saved filter's `data`) combines, all ANDed:
  query           text in the title, aliases, tags, sections, text-like field
                  values and custom properties (folded: case and accents ignored)
  types           any of these card types
  tags, tag_mode  any or all of these tags (folded, like the sidebar)
  folder          "" any, NO_FOLDER, or a folder id
  visibility      all / visible / hidden
  relations       any / has / none (links and card-reference fields, either end)
  image           any / has / none (a card picture)
  references      any / has / none: named in other text or by a tag (app/mentions.py)
  plans, plan_id  any / none (appears in no scene of any plan) / in (appears in
                  the plan plan_id), from app/appearances.py
  updated_within  saved in the last N days
  conditions      up to 6 tests on the fields of the one chosen type

Ids that no longer exist (a deleted type, folder, field or tag) are ignored for
matching and reported in `problems`; they stay in the saved spec until the user
removes them. Unfinished conditions (no field, or no value yet) are skipped
quietly.

The sidebar filters on the client (static/js/sidebar.js). On what both offer
(types, tags, visibility, text in titles, aliases and tags) they agree; the
browser check f2_filters.py compares them.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import cardrefs, cardtext, relations, textmatch
from app.models import Card, CardType, FieldKind, World
from app.tags import fold
from app.validation import is_empty

NO_FOLDER = "none"  # folder ids are hex, so this can't be one
MAX_CONDITIONS = 6

OPS = {
    "contains": "contains",
    "equals": "is exactly",
    "is": "is",
    "is_any": "is any of",
    "is_not": "is not",
    "eq": "=",
    "lt": "<",
    "gt": ">",
    "is_type": "is a card of type",
    "empty": "is empty",
    "not_empty": "has a value",
}

# Which tests each kind of field offers (besides empty / not_empty, which all do).
KIND_OPS: dict[FieldKind, tuple[str, ...]] = {
    FieldKind.TEXT: ("contains", "equals"),
    FieldKind.LONGTEXT: ("contains", "equals"),
    FieldKind.SELECT: ("is", "is_any", "is_not"),
    FieldKind.MULTISELECT: ("is", "is_any", "is_not"),
    FieldKind.BOOLEAN: ("is",),
    FieldKind.NUMBER: ("eq", "lt", "gt"),
    FieldKind.CARD_REF: ("is", "is_type"),
    FieldKind.CARD_REFS: ("is", "is_type"),
    FieldKind.DATE: (),
    FieldKind.WORLD_DATE: (),
}
ANY_KIND = ("empty", "not_empty")

SORTS = ("title", "updated", "type", "created")


class Condition(BaseModel):
    model_config = ConfigDict(extra="ignore")

    field: str = Field(default="", max_length=80)
    op: str = ""
    value: str | float | bool | list[str] | None = None

    @field_validator("op")
    @classmethod
    def _known_op(cls, value: str) -> str:
        if value and value not in OPS:
            raise ValueError("Unknown test.")
        return value


class FilterSpec(BaseModel):
    """A filter, saved or not. Every key has a default, so older saved filters load."""
    model_config = ConfigDict(extra="ignore")

    query: str = Field(default="", max_length=200)
    types: list[str] = Field(default_factory=list, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=100)
    tag_mode: Literal["any", "all"] = "any"
    folder: str = Field(default="", max_length=80)
    visibility: Literal["all", "visible", "hidden"] = "all"
    relations: Literal["any", "has", "none"] = "any"
    image: Literal["any", "has", "none"] = "any"
    references: Literal["any", "has", "none"] = "any"
    plans: Literal["any", "none", "in"] = "any"
    plan_id: str = Field(default="", max_length=80)
    updated_within: int | None = Field(default=None, ge=1, le=36500)
    conditions: list[Condition] = Field(default_factory=list, max_length=MAX_CONDITIONS)
    sort: Literal["title", "updated", "type", "created"] = "title"


# --- text ---

def _text_value(value: Any) -> str:
    """Field values that are text to a reader. Card references (ids) and world
    dates (structures) aren't, so they aren't searched."""
    if isinstance(value, bool) or value is None or isinstance(value, dict):
        return ""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value if isinstance(v, (str, int, float)))
    return str(value)


def text_places(world: World, card: Card) -> list[tuple[str, str]]:
    """(where, text) for every place a text query looks, title first."""
    places: list[tuple[str, str]] = [("Title", card.title)]
    places += [("Alias", alias) for alias in card.aliases]
    places += [("Tag", tag) for tag in card.tags]
    places += cardtext.places(card)
    card_type = world.card_type(card.type)
    for key, value in card.fields.items():
        field = card_type.field(key) if card_type else None
        if field is not None and field.kind in (FieldKind.CARD_REF, FieldKind.CARD_REFS, FieldKind.WORLD_DATE):
            continue
        text = _text_value(value)
        if text:
            places.append((field.label if field else key, text))
    for prop in card.custom_properties:
        if prop.kind in (FieldKind.TEXT, FieldKind.LONGTEXT):
            places.append((prop.label or "Property", f"{prop.label} {prop.value}".strip()))
        elif cardrefs.is_ref(prop.kind) or prop.kind is FieldKind.WORLD_DATE:
            continue
        else:
            places.append((prop.label or "Property", f"{prop.label} {cardtext.value_text(prop.kind, prop.value)}".strip()))
    return places


# Each card's places with their folded text, kept while the snapshot hands out
# the same card object (snapshot.py replaces it when the card changes) and the
# world's field labels are unchanged.
_places: dict[tuple[str, str], tuple[Card, Any, list[tuple[str, str, str]]]] = {}


def _labels_key(world: World) -> Any:
    return tuple((t.id, tuple((f.key, f.label, f.kind) for f in t.fields)) for t in world.card_types)


def folded_places(world: World, card: Card, labels_key: Any = None) -> list[tuple[str, str, str]]:
    labels_key = labels_key if labels_key is not None else _labels_key(world)
    cached = _places.get((world.id, card.id))
    if cached and cached[0] is card and cached[1] == labels_key:
        return cached[2]
    places = [(where, text, fold(text)) for where, text in text_places(world, card)]
    _places[(world.id, card.id)] = (card, labels_key, places)
    return places


def text_match(world: World, card: Card, needle: str, labels_key: Any = None) -> dict[str, Any] | None:
    """None if the folded `needle` is nowhere on the card. Otherwise the title's
    highlight ranges (if it matched there) and a snippet from the first other
    place it matched (if any)."""
    title_ranges: list[list[int]] = []
    found_snippet = None
    hit = False
    for where, text, folded in folded_places(world, card, labels_key):
        if needle not in folded:
            continue
        if where == "Title":
            span = textmatch.find(text, needle)
            if span:
                hit = True
                title_ranges = [[textmatch.utf16(text, span[0]), textmatch.utf16(text, span[1])]]
            continue
        span = textmatch.find(text, needle)
        if span is None:
            continue
        hit = True
        found_snippet = {"where": where, **textmatch.snippet(text, *span)}
        break
    if not hit:
        return None
    return {"title_ranges": title_ranges, "snippet": found_snippet}


# --- conditions ---

def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _condition_ready(cond: Condition) -> bool:
    if not cond.field or not cond.op:
        return False
    if cond.op in ANY_KIND:
        return True
    if cond.value is None or cond.value == "" or cond.value == []:
        return False
    return True


def _test(cond: Condition, kind: FieldKind, value: Any, cards_by_id: dict[str, Card], world: World | None = None) -> bool:
    op, want = cond.op, cond.value
    if op == "empty":
        return is_empty(value)
    if op == "not_empty":
        return not is_empty(value)
    if kind in (FieldKind.TEXT, FieldKind.LONGTEXT):
        have = fold(str(value or ""))
        return fold(str(want)) in have if op == "contains" else have.strip() == fold(str(want)).strip()
    if kind is FieldKind.SELECT:
        if op == "is_any":
            return value in (want if isinstance(want, list) else [want])
        return (value == want) if op == "is" else (value != want)
    if kind is FieldKind.MULTISELECT:
        have = value if isinstance(value, list) else ([] if is_empty(value) else [value])
        if op == "is_any":
            return any(v in have for v in (want if isinstance(want, list) else [want]))
        return (want in have) if op == "is" else (want not in have)
    if kind is FieldKind.BOOLEAN:
        return bool(value) == bool(want)
    if kind is FieldKind.NUMBER:
        have, target = _number(value), _number(want)
        if have is None or target is None:
            return False
        return {"eq": have == target, "lt": have < target, "gt": have > target}[op]
    if cardrefs.is_ref(kind):
        held = cardrefs.ids(kind, value)
        if op == "is":
            return bool(want) and want in held
        for target in held:
            other = cards_by_id.get(target)
            if other is not None and cardrefs.is_of_type(world, other.type, want):
                return True
        return False
    return False


# --- running a spec ---

def _updated_at(card: Card) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(card.updated_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def problems_and_rules(world: World, cards: list[Card], spec: FilterSpec) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """What in the spec no longer exists (reported, then ignored), and the parts
    that are left to match with."""
    problems: list[dict[str, Any]] = []
    type_ids = {t.id for t in world.card_types}
    types = [t for t in spec.types if t in type_ids]
    for missing in [t for t in spec.types if t not in type_ids]:
        problems.append({"key": "types", "id": missing, "message": f"The card type “{missing}” no longer exists."})

    in_use = {fold(tag) for card in cards for tag in card.tags}
    tags = [fold(t) for t in spec.tags if fold(t) in in_use]
    for missing in [t for t in spec.tags if fold(t) not in in_use]:
        problems.append({"key": "tags", "id": missing, "message": f"No card has the tag #{missing}."})

    folder = spec.folder
    if folder and folder != NO_FOLDER and not any(f.id == folder for f in world.folders):
        problems.append({"key": "folder", "id": folder, "message": "That folder no longer exists."})
        folder = ""

    conditions: list[tuple[Condition, Any]] = []
    the_type: CardType | None = world.card_type(types[0]) if len(types) == 1 else None
    ready = [c for c in spec.conditions if _condition_ready(c)]
    if ready and the_type is None:
        problems.append({"key": "conditions", "id": "",
                         "message": "Property conditions apply only when exactly one card type is chosen."})
    elif the_type is not None:
        for index, cond in enumerate(spec.conditions):
            if not cond.field:
                continue
            field = the_type.field(cond.field)
            if field is None:
                problems.append({"key": "conditions", "id": cond.field, "index": index,
                                 "message": f"{the_type.name} no longer has the property “{cond.field}”."})
                continue
            if cond.op and cond.op not in KIND_OPS[field.kind] + ANY_KIND:
                problems.append({"key": "conditions", "id": cond.field, "index": index,
                                 "message": f"“{OPS[cond.op]}” doesn't apply to {field.label}."})
                continue
            if _condition_ready(cond):
                conditions.append((cond, field))
    rules = {"types": set(types), "tags": tags, "folder": folder, "conditions": conditions}
    return problems, rules


def run(world: World, cards: list[Card], spec: FilterSpec, now: datetime | None = None,
        referenced: set[str] | None = None, appearing: dict[str, set[str]] | None = None) -> dict[str, Any]:
    """{"matches": [(card, text match or None)], "problems": [...]}, sorted by spec.sort.
    `referenced` (the cards named in other text or by a tag) is needed when
    spec.references isn't "any"; `appearing` ({"any": cards in any plan, "in":
    cards in spec.plan_id, "plans": the plan ids}) when spec.plans isn't."""
    problems, rules = problems_and_rules(world, cards, spec)
    plan_rule = None
    if spec.plans == "none" and appearing is not None:
        plan_rule = (appearing["any"], False)
    elif spec.plans == "in" and appearing is not None:
        if spec.plan_id in appearing["plans"]:
            plan_rule = (appearing["in"], True)
        else:
            # A plan that no longer exists (or none chosen): left out, and said so.
            problems.append({"key": "plan_id", "id": spec.plan_id,
                             "message": "That story plan no longer exists." if spec.plan_id else "Choose a story plan."})
    needle = fold(spec.query.strip())
    labels_key = _labels_key(world) if needle else None
    cards_by_id = {card.id: card for card in cards}
    related: set[str] | None = None
    if spec.relations != "any":
        related = set()
        for edge in relations.graph(world, cards)["edges"]:
            related.update((edge["source"], edge["target"]))
    since = None
    if spec.updated_within:
        since = (now or datetime.now(timezone.utc)) - timedelta(days=spec.updated_within)

    matches: list[tuple[Card, dict[str, Any] | None]] = []
    for card in cards:
        if rules["types"] and card.type not in rules["types"]:
            continue
        if spec.visibility == "visible" and not card.visible:
            continue
        if spec.visibility == "hidden" and card.visible:
            continue
        if rules["tags"]:
            have = {fold(tag) for tag in card.tags}
            hits = [key in have for key in rules["tags"]]
            if not (all(hits) if spec.tag_mode == "all" else any(hits)):
                continue
        folder = rules["folder"]
        if folder == NO_FOLDER:
            if card.folder_id and any(f.id == card.folder_id for f in world.folders):
                continue
        elif folder and card.folder_id != folder:
            continue
        if related is not None and ((card.id in related) != (spec.relations == "has")):
            continue
        if spec.image != "any" and ((card.hero is not None) != (spec.image == "has")):
            continue
        if spec.references != "any" and referenced is not None and ((card.id in referenced) != (spec.references == "has")):
            continue
        if plan_rule is not None and ((card.id in plan_rule[0]) != plan_rule[1]):
            continue
        if since is not None:
            stamp = _updated_at(card)
            if stamp is None or stamp < since:
                continue
        if any(not _test(cond, field.kind, card.fields.get(field.key), cards_by_id, world) for cond, field in rules["conditions"]):
            continue
        found = None
        if needle:
            found = text_match(world, card, needle, labels_key)
            if found is None:
                continue
        matches.append((card, found))

    sort_matches(world, matches, spec.sort)
    return {"matches": matches, "problems": problems}


def sort_matches(world: World, matches: list[tuple[Card, Any]], sort: str) -> None:
    def title(item):
        return item[0].title.casefold()
    matches.sort(key=title)
    if sort == "updated":
        matches.sort(key=lambda item: item[0].updated_at, reverse=True)
    elif sort == "created":
        matches.sort(key=lambda item: item[0].created_at, reverse=True)
    elif sort == "type":
        names = {t.id: t.name.casefold() for t in world.card_types}
        matches.sort(key=lambda item: names.get(item[0].type, item[0].type))


def result_rows(world_id: str, result: dict[str, Any]) -> dict[str, Any]:
    """The JSON the filter pane shows."""
    rows = []
    for card, found in result["matches"]:
        hero = card.hero
        rows.append({
            "id": card.id,
            "title": card.title,
            "type": card.type,
            "tags": card.tags,
            "visible": card.visible,
            "updated_at": card.updated_at,
            "created_at": card.created_at,
            "thumb": f"/worlds/{world_id}/cards/{card.id}/images/{hero.id}?thumb=1" if hero else "",
            "title_ranges": found["title_ranges"] if found else [],
            "snippet": found["snippet"] if found else None,
        })
    return {"total": len(rows), "rows": rows, "problems": result["problems"]}
