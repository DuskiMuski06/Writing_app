"""The manuscript (M1): the written text of story-plan chapters.

One file per chapter, <world>/manuscript/<plan id>/<chapter id>.json (models.
ChapterText), never inside the plan: saving the plan never rewrites text, and a
long chapter never slows the planner. A chapter has text when its file exists;
nothing is added to plan files. Text is kept exactly as sent.

Saves go through the hardened writer (storage/atomic.py) under a lock per
chapter, with a revision: a save based on an older revision is refused with the
current text (TextConflict), never applied over it. Text over MAX_TEXT characters
is refused, never cut. Version history (storage/history.py, kind "chapter", id
"<plan id>/<chapter id>") keeps earlier versions under the usual rules; text set
aside after a conflict, and the state before a bulk edit, are kept as labelled
versions (history.keep).

Text whose chapter is gone (its plan restored to an older version, or the plan
itself gone) is an orphan: listed by `orphans`, never deleted by the app.
"""

import threading
from collections import defaultdict
from contextlib import contextmanager
from typing import Any

from app.manuscript_format import count_words
from app import plans
from app.models import ChapterText, Document, utcnow
from app.schema_upgrade import new_section_id
from app.storage import atomic, docs, history, paths
from app.storage.worlds import NotFound

MAX_TEXT = 1_000_000   # characters in one chapter
SET_ASIDE = "Your text, set aside after a change in another window"
REPLACED = "Replaced by a save from another window"


class ManuscriptError(Exception):
    status = 422


class TextTooLong(ManuscriptError):
    status = 413


class TextConflict(ManuscriptError):
    """The chapter was saved since the revision this save was based on."""
    status = 409

    def __init__(self, current: dict):
        super().__init__("This chapter was changed since (in another window, or another device).")
        self.current = current


_locks: defaultdict[tuple[str, str, str], threading.RLock] = defaultdict(threading.RLock)
_locks_guard = threading.Lock()


@contextmanager
def chapter_lock(world_id: str, plan_id: str, chapter_id: str):
    with _locks_guard:
        lock = _locks[(world_id, plan_id, chapter_id)]
    with lock:
        yield


def key(plan_id: str, chapter_id: str) -> str:
    """The chapter's id in version history."""
    return f"{plan_id}/{chapter_id}"


def words(text: str) -> int:
    return count_words(text)


def _plan(world_id: str, plan_id: str) -> Document:
    doc = docs.get_doc(world_id, plan_id)
    if doc.kind != "plan":
        raise NotFound("That document isn't a story plan.")
    return doc


def _chapter_in(doc: Document, chapter_id: str) -> dict | None:
    at = plans.find_chapter(doc.data, chapter_id)
    return doc.data["chapters"][at] if at is not None else None


def get(world_id: str, plan_id: str, chapter_id: str) -> ChapterText | None:
    data = atomic.read_json(paths.chapter_text_file(world_id, plan_id, chapter_id))
    return ChapterText.model_validate(data) if data is not None else None


def read(world_id: str, plan_id: str, chapter_id: str) -> dict[str, Any]:
    """The chapter's text for the editor: an empty one (revision 0) when there's
    none yet. The plan and chapter must exist."""
    if _chapter_in(_plan(world_id, plan_id), chapter_id) is None:
        raise NotFound("That chapter isn't in this plan.")
    current = get(world_id, plan_id, chapter_id)
    data = (current or ChapterText(plan_id=plan_id, chapter_id=chapter_id, smart_punctuation=True)).model_dump(mode="json")
    return {**data, "exists": current is not None, "words": words(data["text"])}


def _check_text(text: Any) -> str:
    if not isinstance(text, str):
        raise ManuscriptError("The text must be a string.")
    if len(text) > MAX_TEXT:
        raise TextTooLong(f"A chapter can hold at most {MAX_TEXT:,} characters; this one has {len(text):,}. "
                          "Nothing was saved, and the text is still on the page.")
    return text


def save(world_id: str, plan_id: str, chapter_id: str, text: Any, base_revision: int,
         language: str | None = None, target: Any = ..., replacing: bool = False, drop_cap: bool | None = None, smart_punctuation: bool | None = None) -> ChapterText:
    """Save the chapter's text, based on `base_revision` (0 for a chapter with no
    text yet). `replacing` (keep mine, after a conflict): the text there now is
    kept in history, labelled, before it's replaced."""
    text = _check_text(text)
    if language is not None and (not isinstance(language, str) or len(language) > 35):
        raise ManuscriptError("The language must be a short language tag, like \"es\" or \"en-GB\".")
    if target is not ... and target is not None and (isinstance(target, bool) or not isinstance(target, int) or not 1 <= target <= 10_000_000):
        raise ManuscriptError("A word target is a whole number of words, at least 1.")
    with chapter_lock(world_id, plan_id, chapter_id):
        if _chapter_in(_plan(world_id, plan_id), chapter_id) is None:
            raise NotFound("That chapter isn't in this plan.")
        current = get(world_id, plan_id, chapter_id)
        revision = current.revision if current else 0
        if base_revision != revision:
            raise TextConflict((current or ChapterText(plan_id=plan_id, chapter_id=chapter_id)).model_dump(mode="json"))
        fresh = (current or ChapterText(plan_id=plan_id, chapter_id=chapter_id)).model_copy(deep=True)
        fresh.text = text
        fresh.note = ""
        if language is not None:
            fresh.language = language
        if target is not ...:
            fresh.target = target
        if drop_cap is not None:
            fresh.drop_cap = bool(drop_cap)
        # Off for chapters already written, on for new ones; a value that's given always wins.
        if smart_punctuation is not None:
            fresh.smart_punctuation = bool(smart_punctuation)
        elif current is None:
            fresh.smart_punctuation = True
        fresh.revision = revision + 1
        fresh.updated_at = utcnow()
        path, data = paths.chapter_text_file(world_id, plan_id, chapter_id), fresh.model_dump(mode="json")
        if replacing and current is not None:
            history.keep(world_id, "chapter", key(plan_id, chapter_id), current.model_dump(mode="json"), REPLACED)
        history.before_save(world_id, "chapter", key(plan_id, chapter_id), path, data)
        atomic.write_json(path, data)
    return fresh


def set_aside(world_id: str, plan_id: str, chapter_id: str, text: Any, note: str = SET_ASIDE) -> str:
    """Keep `text` in the chapter's history, labelled, without making it current
    (the losing side of a conflict). Returns the version's name."""
    text = _check_text(text)
    with chapter_lock(world_id, plan_id, chapter_id):
        current = get(world_id, plan_id, chapter_id) or ChapterText(plan_id=plan_id, chapter_id=chapter_id)
        copy = current.model_dump(mode="json")
        copy.update(text=text, updated_at=utcnow())
        return history.keep(world_id, "chapter", key(plan_id, chapter_id), copy, note[:200] or SET_ASIDE)


def snapshot(world_id: str, plan_id: str, chapter_id: str, note: str) -> str:
    """Keep the chapter as it is now in history, labelled (before a replace-all or
    another bulk edit). Returns the version's name."""
    with chapter_lock(world_id, plan_id, chapter_id):
        current = get(world_id, plan_id, chapter_id)
        if current is None:
            raise NotFound("This chapter has no text yet.")
        return history.keep(world_id, "chapter", key(plan_id, chapter_id), current.model_dump(mode="json"), note[:200])


def restore_version(world_id: str, plan_id: str, chapter_id: str, old: dict, base_revision: int | None) -> tuple[dict, list[str]]:
    """history.restore for a chapter: the old text, language and target saved as
    the newest, the current text kept first."""
    with chapter_lock(world_id, plan_id, chapter_id):
        current = get(world_id, plan_id, chapter_id)
        revision = current.revision if current else 0
        if base_revision is not None and base_revision != revision:
            raise history.VersionConflict((current.model_dump(mode="json") if current else {}))
        with history.forced("restore"):
            saved = save(world_id, plan_id, chapter_id, old.get("text", ""), revision,
                         language=old.get("language", ""), target=old.get("target"), drop_cap=bool(old.get("drop_cap", False)),
                         smart_punctuation=bool(old.get("smart_punctuation", False)))
    return saved.model_dump(mode="json"), []


def plan_summary(world_id: str, plan_id: str) -> dict[str, dict[str, Any]]:
    """Chapter id -> {words, characters, revision, updated_at, language, target}
    for every chapter of the plan that has text."""
    folder = paths.plan_manuscript_dir(world_id, plan_id)
    out: dict[str, dict[str, Any]] = {}
    if not folder.is_dir():
        return out
    for path in folder.glob("*.json"):
        data = atomic.read_json(path)
        if not isinstance(data, dict):
            continue
        text = data.get("text", "")
        out[path.stem] = {"words": words(text), "characters": len(text), "revision": data.get("revision", 0),
                          "updated_at": data.get("updated_at", ""), "language": data.get("language", ""),
                          "target": data.get("target")}
    return out


def orphans(world_id: str) -> list[dict[str, Any]]:
    """Text whose chapter is gone: its plan isn't in the world (or isn't a plan),
    or the plan no longer has that chapter. Never deleted by the app."""
    root = paths.manuscript_dir(world_id)
    found: list[dict[str, Any]] = []
    if not root.is_dir():
        return found
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        try:
            doc = _plan(world_id, folder.name)
            chapters = {c["id"] for c in doc.data.get("chapters", [])}
            plan_title, reason = doc.title, "Its chapter isn't in the plan any more."
        except (NotFound, paths.InvalidId):
            chapters, plan_title, reason = set(), "", "Its plan isn't in this world."
        for path in sorted(folder.glob("*.json")):
            if path.stem in chapters:
                continue
            data = atomic.read_json(path) or {}
            text = data.get("text", "") if isinstance(data, dict) else ""
            found.append({"plan_id": folder.name, "chapter_id": path.stem, "plan_title": plan_title, "reason": reason,
                          "words": words(text), "updated_at": data.get("updated_at", "") if isinstance(data, dict) else "",
                          "start": text[:200]})
    return found


def attach_orphan(world_id: str, plan_id: str, chapter_id: str, into_plan: str) -> tuple[Document, str]:
    """Give orphaned text a chapter again: a new, untitled chapter at the end of
    `into_plan`, holding it. Returns the plan and the chapter's id."""
    if not any(o["plan_id"] == plan_id and o["chapter_id"] == chapter_id for o in orphans(world_id)):
        raise NotFound("That text isn't listed as without a chapter.")
    target = _plan(world_id, into_plan)
    taken = {c["id"] for c in target.data.get("chapters", [])}
    source = paths.chapter_text_file(world_id, plan_id, chapter_id)
    there = paths.chapter_text_file(world_id, into_plan, chapter_id)
    # Its own id when it's free (in its own plan, the file there is this text itself).
    new_chapter = chapter_id if chapter_id not in taken and (there == source or not there.exists()) else new_section_id()
    with chapter_lock(world_id, plan_id, chapter_id), chapter_lock(world_id, into_plan, new_chapter):
        data = atomic.read_json(source)
        text = ChapterText.model_validate(data)
        text.plan_id, text.chapter_id, text.updated_at = into_plan, new_chapter, utcnow()

        def add(plan_data):
            chapters = list(plan_data.get("chapters", []))
            if len(chapters) >= plans.MAX_CHAPTERS:
                raise ManuscriptError(f"A plan holds at most {plans.MAX_CHAPTERS} chapters.")
            chapters.append({"id": new_chapter, "title": "", "note": "", "scenes": []})
            plan_data["chapters"] = chapters

        doc, _ = docs.edit_data(world_id, into_plan, add)
        # The text in its new place first, then the old file goes: never neither.
        destination = paths.chapter_text_file(world_id, into_plan, new_chapter)
        atomic.write_json(destination, text.model_dump(mode="json"))
        if destination != source:
            atomic._retrying(lambda: source.unlink())
    if (plan_id, chapter_id) != (into_plan, new_chapter):
        history.follow(world_id, "chapter", key(plan_id, chapter_id), key(into_plan, new_chapter), old_in_use=False)
    return doc, new_chapter


def copy_plan_text(world_id: str, source_plan: str, new_plan: str) -> int:
    """A duplicated plan's chapters get copies of their text (the ids are the same
    in the copy). Returns how many."""
    folder = paths.plan_manuscript_dir(world_id, source_plan)
    count = 0
    if not folder.is_dir():
        return count
    for path in folder.glob("*.json"):
        data = atomic.read_json(path)
        if not isinstance(data, dict):
            continue
        text = ChapterText.model_validate(data)
        copy = text.model_copy(update={"plan_id": new_plan, "revision": 1, "note": "",  # 1: it exists, as if saved once
                                       "created_at": utcnow(), "updated_at": utcnow()})
        atomic.write_json(paths.chapter_text_file(world_id, new_plan, text.chapter_id), copy.model_dump(mode="json"))
        count += 1
    return count


def retarget_plan(world_id: str, old_plan: str, new_plan: str) -> None:
    """The plan's text came back under a new plan id (trash restore as a copy):
    each file names its new plan."""
    folder = paths.plan_manuscript_dir(world_id, new_plan)
    for path in folder.glob("*.json") if folder.is_dir() else []:
        data = atomic.read_json(path)
        if isinstance(data, dict) and data.get("plan_id") == old_plan:
            data["plan_id"] = new_plan
            atomic.write_json(path, data)
