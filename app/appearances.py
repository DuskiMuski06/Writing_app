"""Appearances: where a card appears in story plans, and on timelines.

A card appears in a scene when it's the scene's point of view (`pov`), its place
(`place`, shown as the setting), or among the cards present (`present`). One card
can hold several roles in one scene. Plans are read in telling order (chapters
and scenes as stored); story time is the order of scenes' start dates in the
world's calendar, telling order breaking ties, with undated scenes left out.

The index is per world, like search's and mentions' (search.WorldIndex,
mentions.WorldMentions): plan and timeline files are read again only when the
documents folder's stamps change (the app's writes and hand edits alike), and
story-time positions when world.json changes (its calendar). Card ids a plan
names that no longer exist are ignored. Read-only: it takes no locks on files.
"""

import threading
from dataclasses import dataclass, field
from typing import Any

from app import plans, world_calendar
from app.storage import changes, docs as doc_store, paths, snapshot, worlds

ROLES = ("pov", "present", "place")  # the order roles are listed in
ROLE_OF = {"pov": "pov", "cards": "present", "place": "place"}


@dataclass(slots=True)
class Appearance:
    scene_id: str
    chapter_id: str
    c: int                       # chapter index, 0-based (telling order)
    s: int                       # scene index in its chapter
    title: str
    roles: list[str]
    start: dict | None
    end: dict | None
    at: float | None = None      # story-time position of the start, None if undated or unplaceable


@dataclass(slots=True)
class PlanIndex:
    doc_id: str
    title: str
    chapters: list[tuple[str, str]]               # (id, label) in order
    scene_count: int
    by_card: dict[str, list[Appearance]] = field(default_factory=dict)


def _plan_index(doc) -> PlanIndex:
    data = doc.data
    chapters = [(ch.get("id", ""), plans.chapter_label(ch, c)) for c, ch in enumerate(data.get("chapters", []))]
    index = PlanIndex(doc.id, doc.title, chapters, plans.scene_count(data))
    for c, chapter, s, scene in plans.scenes(data):
        roles: dict[str, list[str]] = {}
        for key, card_id in plans.scene_cards(scene):
            role = ROLE_OF[key]
            if role not in roles.setdefault(card_id, []):
                roles[card_id].append(role)
        for card_id, held in roles.items():
            index.by_card.setdefault(card_id, []).append(Appearance(
                scene.get("id", ""), chapter.get("id", ""), c, s, scene.get("title") or "",
                sorted(held, key=ROLES.index), scene.get("start"), scene.get("end")))
    return index


class WorldAppearances:
    def __init__(self, world_id: str):
        self.world_id = world_id
        self.docs_key: Any = None
        self.world_key: Any = None
        self.files: dict[str, tuple[Any, Any]] = {}   # file name -> (stamp, PlanIndex or timeline doc)
        self.plans: list[PlanIndex] = []
        self.timelines: list[Any] = []

    def refresh(self) -> None:
        w = self.world_id
        docs_key = changes.folder_stamp(paths.documents_dir(w))
        world_key = changes.stamp(paths.world_file(w))
        if docs_key == self.docs_key and world_key == self.world_key:
            return
        if docs_key != self.docs_key:
            files: dict[str, tuple[Any, Any]] = {}
            for name, mtime, size in docs_key:
                old = self.files.get(name)
                if old and old[0] == (mtime, size):
                    files[name] = old
                    continue
                try:
                    doc = doc_store.get_doc(w, name[:-5])
                except Exception:  # unreadable or vanished meanwhile: skipped, as all_docs skips it
                    continue
                if doc.kind == "plan":
                    files[name] = ((mtime, size), _plan_index(doc))
                elif doc.kind == "timeline":
                    files[name] = ((mtime, size), doc)
            self.files = files
        calendar = worlds.get_world(w).calendar
        self.plans = sorted((v for _, v in self.files.values() if isinstance(v, PlanIndex)), key=lambda p: (p.title.casefold(), p.doc_id))
        self.timelines = sorted((v for _, v in self.files.values() if not isinstance(v, PlanIndex)), key=lambda d: (d.title.casefold(), d.id))
        for plan in self.plans:
            for found in plan.by_card.values():
                for item in found:
                    item.at = world_calendar.position(calendar, item.start) if item.start else None
        self.docs_key, self.world_key = docs_key, world_key

    # --- answers ---

    def cards_in(self, plan_id: str | None = None) -> set[str]:
        """Card ids appearing in a plan (or in any plan, with None)."""
        found: set[str] = set()
        for plan in self.plans:
            if plan_id is None or plan.doc_id == plan_id:
                found.update(plan.by_card)
        return found

    def plan_ids(self) -> set[str]:
        return {plan.doc_id for plan in self.plans}

    def for_card(self, card_id: str) -> dict[str, Any]:
        out_plans = []
        for plan in self.plans:
            found = plan.by_card.get(card_id)
            if not found:
                continue
            labels = dict(plan.chapters)

            def ref(item: Appearance) -> dict[str, Any]:
                return {"scene_id": item.scene_id, "chapter_id": item.chapter_id, "chapter": item.c, "scene": item.s,
                        "number": f"{item.c + 1}.{item.s + 1}", "title": item.title, "chapter_label": labels.get(item.chapter_id, ""),
                        "roles": item.roles, "start": item.start, "end": item.end}

            presence: list[dict[str, Any] | None] = [None] * len(plan.chapters)
            for item in found:
                cell = presence[item.c] or {"roles": [], "scenes": 0}
                cell["scenes"] += 1
                cell["roles"] = sorted(set(cell["roles"]) | set(item.roles), key=ROLES.index)
                presence[item.c] = cell
            dated = sorted((i for i in found if i.at is not None), key=lambda i: (i.at, i.c, i.s))
            out_plans.append({
                "doc_id": plan.doc_id, "title": plan.title,
                "chapter_count": len(plan.chapters), "scene_count": plan.scene_count,
                "chapters": [{"id": cid, "label": label} for cid, label in plan.chapters],
                "count": len(found), "chapters_with": sum(1 for cell in presence if cell),
                "scenes": [ref(i) for i in found],
                "presence": presence,
                "first": ref(found[0]), "last": ref(found[-1]),
                "first_story": ref(dated[0]) if dated else None, "last_story": ref(dated[-1]) if dated else None,
                "undated": len(found) - len(dated),
            })
        timelines = []
        for doc in self.timelines:
            for entry in doc.data.get("entries", []):
                roles = [r for r, key in (("about", "card_id"), ("place", "place_id")) if entry.get(key) == card_id]
                if roles:
                    timelines.append({"doc_id": doc.id, "doc_title": doc.title, "entry_id": entry.get("id", ""),
                                      "title": entry.get("title", ""), "roles": roles,
                                      "start": entry.get("start"), "end": entry.get("end")})
        return {"card_id": card_id, "plans": out_plans, "timelines": timelines}


_indexes: dict[str, WorldAppearances] = {}
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def index_for(world_id: str) -> WorldAppearances:
    """The world's appearance index, brought up to date; concurrent callers wait
    for one refresh."""
    with _guard:
        index = _indexes.setdefault(world_id, WorldAppearances(world_id))
        lock = _locks.setdefault(world_id, threading.Lock())
    with lock:
        index.refresh()
    return index


def for_card(world_id: str, card_id: str) -> dict[str, Any] | None:
    """GET /cards/{id}/appearances; None when there's no such card."""
    if snapshot.get(world_id, card_id) is None:
        return None
    return index_for(world_id).for_card(card_id)


def reset() -> None:
    with _guard:
        _indexes.clear()
        _locks.clear()
