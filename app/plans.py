"""Story plans: chapters and scenes, checked and changed one at a time.

A plan document (doc_kinds.PlanData) holds an ordered list of chapters, each with
an ordered list of scenes, plus the plan's own list of status labels. Chapter and
scene numbers ("Chapter 3", "3.2") come from that order and are never stored.

A scene names cards in three roles: `pov` (one card), `place` (one card) and
`cards` (the cards present). Like timeline entries, chapters and scenes change
through their own endpoints (app/routes/plans.py), each a locked
read-change-check-save of the whole document, so two windows editing different
scenes never overwrite each other.

Card ids that no longer exist (a file edited or removed by hand) are kept as
stored, ignored by everything that reads plans, and listed by `unknown_refs`.
A write may keep such an id where it already was, but never add a new one.
"""

from typing import Any, Iterator

from app import timelines
from app.models import World
from app.schema_upgrade import new_section_id, normalize_newlines
from app.textmatch import fold

MAX_CHAPTERS = 500
MAX_SCENES = 3_000  # per plan, across its chapters
MAX_PRESENT = 40    # cards present in one scene
MAX_TITLE = 200
MAX_NOTE = 20_000
MAX_STATUS = 40
MAX_STATUSES = 20
DEFAULT_STATUSES = ["Idea", "Outlined", "Drafted", "Revised", "Done"]

CHAPTER_KEYS = {"title", "note"}
SCENE_KEYS = {"title", "note", "status", "pov", "place", "cards", "start", "end"}
ROLES = ("pov", "place", "cards")


def _line(value: Any) -> str:
    return " ".join(str(value or "").split())


def _note(value: Any, errors: dict[str, str]) -> str:
    note = normalize_newlines(str(value or "")).strip()
    if len(note) > MAX_NOTE:
        errors["note"] = f"Notes can be at most {MAX_NOTE:,} characters."
    return note


def _title(value: Any, errors: dict[str, str]) -> str:
    title = _line(value)
    if len(title) > MAX_TITLE:
        errors["title"] = f"Titles can be at most {MAX_TITLE} characters."
    return title


def _unknown_keys(raw: dict[str, Any], allowed: set[str], what: str, errors: dict[str, str]) -> None:
    for key in sorted(set(raw) - allowed):
        errors[key] = f"{key!r} isn't part of a {what}."


# --- chapters ---

def clean_chapter(raw: dict[str, Any], existing: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    """(chapter, {key: error}). `raw` may change only some keys of `existing`.
    A chapter's title is optional: untitled, it reads "Chapter n"."""
    errors: dict[str, str] = {}
    _unknown_keys(raw, CHAPTER_KEYS, "chapter", errors)
    chapter = dict(existing or {"id": new_section_id(), "title": "", "note": "", "scenes": []})
    if "title" in raw:
        chapter["title"] = _title(raw["title"], errors)
    if "note" in raw:
        chapter["note"] = _note(raw["note"], errors)
    return chapter, errors


# --- scenes ---

def clean_scene(
    world: World,
    card_ids: set[str],
    statuses: list[str],
    raw: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """(scene, {key: error}). `raw` may change only some keys of `existing`.

    A new scene starts with the plan's first status. A status must be one of the
    plan's, or the scene's own current one (a status removed from the list stays
    on its scenes until changed). Card ids must exist, except ids the scene
    already holds.
    """
    errors: dict[str, str] = {}
    _unknown_keys(raw, SCENE_KEYS, "scene", errors)
    scene = dict(existing or {
        "id": new_section_id(), "title": "", "note": "", "status": statuses[0] if statuses else "",
        "pov": "", "place": "", "cards": [], "start": None, "end": None,
    })
    before = existing or {}

    if "title" in raw:
        scene["title"] = _title(raw["title"], errors)
    if "note" in raw:
        scene["note"] = _note(raw["note"], errors)
    if "status" in raw:
        status = _line(raw["status"])
        if status not in statuses and status != before.get("status"):
            errors["status"] = "That status isn't in this plan's list."
        scene["status"] = status

    for role, label in (("pov", "point of view"), ("place", "place")):
        if role in raw:
            value = raw[role]
            if value is None:
                value = ""
            if not isinstance(value, str):
                errors[role] = f"The {label} must be a card id."
            elif value and value not in card_ids and value != before.get(role):
                errors[role] = "That card doesn't exist."
            scene[role] = value if isinstance(value, str) else ""

    if "cards" in raw:
        value = raw["cards"]
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            errors["cards"] = "Cards present must be a list of card ids."
        else:
            kept = set(before.get("cards") or [])
            present: list[str] = []
            for card_id in value:
                if card_id and card_id not in present:
                    present.append(card_id)
            missing = [c for c in present if c not in card_ids and c not in kept]
            if missing:
                errors["cards"] = "That card doesn't exist." if len(missing) == 1 else f"{len(missing)} of those cards don't exist."
            elif len(present) > MAX_PRESENT:
                errors["cards"] = f"A scene can list at most {MAX_PRESENT} cards present."
            scene["cards"] = present

    timelines.clean_span(world, raw, scene, errors)
    return scene, errors


# --- statuses ---

def clean_statuses(raw: Any) -> tuple[list[str], dict[str, str]]:
    """The plan's status labels, in order: 1-20 labels of 1-40 characters, no two
    the same ignoring case and accents."""
    if not isinstance(raw, list):
        return [], {"statuses": "Statuses must be a list."}
    errors: dict[str, str] = {}
    labels: list[str] = []
    seen: set[str] = set()
    for index, value in enumerate(raw):
        label = _line(value) if isinstance(value, str) else ""
        if not label:
            errors[f"statuses.{index}"] = "A status needs a name."
        elif len(label) > MAX_STATUS:
            errors[f"statuses.{index}"] = f"Statuses can be at most {MAX_STATUS} characters."
        elif fold(label) in seen:
            errors[f"statuses.{index}"] = "That status is already in the list."
        else:
            seen.add(fold(label))
        labels.append(label)
    if not raw:
        errors["statuses"] = "A plan needs at least one status."
    elif len(raw) > MAX_STATUSES:
        errors["statuses"] = f"At most {MAX_STATUSES} statuses."
    return labels, errors


def clean_renames(raw: Any, statuses: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """{old label: new label}: scenes with the old label take the new one. The new
    label must be in the new list."""
    if raw in (None, {}):
        return {}, {}
    if not isinstance(raw, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in raw.items()):
        return {}, {"renames": "Renames must map old status names to new ones."}
    renames = {_line(old): _line(new) for old, new in raw.items() if _line(old) and _line(old) != _line(new)}
    if any(new not in statuses for new in renames.values()):
        return {}, {"renames": "A status can only be renamed to one in the list."}
    return renames, {}


def apply_statuses(data: dict[str, Any], statuses: list[str], renames: dict[str, str]) -> int:
    """Set the plan's statuses and rename scenes' (in `data`, in place). Scenes
    whose status was removed keep it. Returns how many scenes were renamed."""
    renamed = 0
    if renames:
        chapters = []
        for chapter in data.get("chapters", []):
            scenes = []
            for scene in chapter.get("scenes", []):
                if scene.get("status") in renames:
                    scene = {**scene, "status": renames[scene["status"]]}
                    renamed += 1
                scenes.append(scene)
            chapters.append({**chapter, "scenes": scenes})
        data["chapters"] = chapters
    data["statuses"] = statuses
    return renamed


# --- reading a plan ---

def scenes(data: dict[str, Any]) -> Iterator[tuple[int, dict[str, Any], int, dict[str, Any]]]:
    """(chapter index, chapter, scene index, scene) in telling order, 0-based."""
    for c, chapter in enumerate(data.get("chapters", [])):
        for s, scene in enumerate(chapter.get("scenes", [])):
            yield c, chapter, s, scene


def scene_count(data: dict[str, Any]) -> int:
    return sum(len(chapter.get("scenes", [])) for chapter in data.get("chapters", []))


def find_chapter(data: dict[str, Any], chapter_id: str) -> int | None:
    for index, chapter in enumerate(data.get("chapters", [])):
        if chapter.get("id") == chapter_id:
            return index
    return None


def find_scene(data: dict[str, Any], scene_id: str) -> tuple[int, int] | None:
    """(chapter index, scene index), or None."""
    for c, _, s, scene in scenes(data):
        if scene.get("id") == scene_id:
            return c, s
    return None


def scene_cards(scene: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """(role, card id) for every card a scene names, in role order."""
    if scene.get("pov"):
        yield "pov", scene["pov"]
    if scene.get("place"):
        yield "place", scene["place"]
    for card_id in scene.get("cards") or []:
        if card_id:
            yield "cards", card_id


def chapter_label(chapter: dict[str, Any], index: int) -> str:
    """"Chapter 3: The road" or "Chapter 3" (index is 0-based), as the planner shows it."""
    return f"Chapter {index + 1}: {chapter['title']}" if chapter.get("title") else f"Chapter {index + 1}"


def scene_label(scene: dict[str, Any], chapter_index: int, scene_index: int) -> str:
    """"3.2 Arrival" or "3.2 Untitled scene"."""
    return f"{chapter_index + 1}.{scene_index + 1} {scene.get('title') or 'Untitled scene'}"


def writing(data: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every chapter and scene with its prose, in telling order, for search and
    mentions: {target: "chapter" | "scene", id, title, label, number, note}."""
    for c, chapter in enumerate(data.get("chapters", [])):
        yield {"target": "chapter", "id": chapter.get("id", ""), "title": chapter_label(chapter, c),
               "label": chapter_label(chapter, c), "number": str(c + 1), "note": chapter.get("note") or ""}
        for s, scene in enumerate(chapter.get("scenes", [])):
            yield {"target": "scene", "id": scene.get("id", ""), "title": scene.get("title") or "Untitled scene",
                   "label": scene_label(scene, c, s), "number": f"{c + 1}.{s + 1}", "note": scene.get("note") or ""}


def unknown_refs(data: dict[str, Any], card_ids: set[str]) -> list[dict[str, str]]:
    """Card ids a plan names that don't exist: [{chapter_id, scene_id, role, card_id}]."""
    return [
        {"chapter_id": chapter.get("id", ""), "scene_id": scene.get("id", ""), "role": role, "card_id": card_id}
        for _, chapter, _, scene in scenes(data)
        for role, card_id in scene_cards(scene) if card_id not in card_ids
    ]


# --- the card sweep ---

def names_card(data: dict[str, Any], card_id: str) -> bool:
    return any(c == card_id for _, _, _, scene in scenes(data) for _, c in scene_cards(scene))


def drop_card(data: dict[str, Any], card_id: str) -> None:
    """A card was deleted: take it out of every scene (in `data`, in place)."""
    def scrub(scene: dict[str, Any]) -> dict[str, Any]:
        return {
            **scene,
            "pov": "" if scene.get("pov") == card_id else scene.get("pov", ""),
            "place": "" if scene.get("place") == card_id else scene.get("place", ""),
            "cards": [c for c in scene.get("cards") or [] if c != card_id],
        }

    data["chapters"] = [
        {**chapter, "scenes": [scrub(scene) for scene in chapter.get("scenes", [])]}
        for chapter in data.get("chapters", [])
    ]


# --- changes, each made in place on a plan's data under its lock ---

def insert_at(items: list[Any], index: Any, item: Any) -> None:
    """Insert at `index` (an int, clamped), or at the end."""
    at = index if isinstance(index, int) and not isinstance(index, bool) else len(items)
    items.insert(max(0, min(at, len(items))), item)


def copy_scene(scene: dict[str, Any]) -> dict[str, Any]:
    return {**scene, "id": new_section_id(), "cards": list(scene.get("cards") or [])}


def check_plan(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """doc_kinds.CHECKS hook: limits across chapters, after the model's types."""
    errors = {}
    if scene_count(data) > MAX_SCENES:
        errors["data.chapters"] = f"A plan holds at most {MAX_SCENES:,} scenes."
    return data, errors
