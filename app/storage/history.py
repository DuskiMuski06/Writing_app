"""Version history (B4): earlier versions of cards, documents (every kind),
dictionary words and world.json, kept inside the world as readable JSON.

Layout: <world>/history/<kind>/<id>/<yyyymmdd>-<hhmmss>-<mmm>-r<revision>.json,
kind one of card, document, word, world (world.json's id is "world"). Each file
is the item exactly as it was on disk before a save replaced it; the time in its
name is when it was replaced (UTC), the revision the replaced version's.

Capture (`before_save`): each save path calls it under the item's lock, just
before the new version is written, and the version being replaced is kept when
- it's the item's first save since the server started,
- the newest kept version is EVERY seconds old or more,
- the save removes content: fewer list items (a section, sense, scene, link,
  tag…), fewer filled values (a field or a text cleared), or at least
  REMOVED_CHARS characters or REMOVED_SHARE of the text gone, or
- a restore, a sweep or a bulk operation is about to change it (`forced`).
A save that changes nothing but the revision and the times keeps nothing. A
capture that fails is logged and counted (the Data dialog says so), and the
save goes on: history never blocks or fails a save.

Retention, after each capture: at most MAX_VERSIONS versions an item; those
older than THIN_AFTER_DAYS thinned to the newest of each day; and at most
WORLD_CAP bytes of history in a world, the oldest versions (of any item)
removed first, down to WORLD_CAP_TO of it.

Restoring a version (`restore`) captures the current state first, so a restore
can itself be undone, then saves the old version through the normal save path.
"""

import json
import logging
import os
import re
import shutil
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app import cardrefs, schema_upgrade
from app.manuscript_format import count_words
from app.storage import atomic, paths

log = logging.getLogger("worldbuilder.history")

KINDS = ("card", "document", "word", "world", "chapter")  # a chapter's id is "<plan id>/<chapter id>"
EVERY = 5 * 60            # s
REMOVED_CHARS = 200
REMOVED_SHARE = 0.30
MAX_VERSIONS = 60
THIN_AFTER_DAYS = 30
WORLD_CAP = 200 * 1024 * 1024   # bytes of history per world
WORLD_CAP_TO = 0.9
VOLATILE = ("revision", "updated_at")
NAME = re.compile(r"^(\d{8})-(\d{6})-(\d{3})(?:-(\d{1,4}))?-r(\d{1,9})\.json$")

_clock = time.time  # tests move it on
_forced: ContextVar[str] = ContextVar("history_forced", default="")
_paused: ContextVar[bool] = ContextVar("history_paused", default=False)
_lock = threading.Lock()
_state: dict[tuple[str, str, str], dict[str, Any]] = {}
_sizes: dict[str, int] = {}
_world_locks: dict[str, threading.Lock] = {}
_summaries: dict[tuple[str, str], str] = {}
_SUMMARY_CACHE = 20000
_failures: dict[str, Any] = {"count": 0, "last": None}


class HistoryError(Exception):
    status = 422


class VersionNotFound(HistoryError):
    status = 404


class VersionConflict(HistoryError):
    """The item was saved since the revision the restore was asked against."""
    status = 409

    def __init__(self, current: dict):
        super().__init__("It was changed since you opened its history.")
        self.current = current


# --- where ---

def history_dir(world_id: str) -> Path:
    return paths.world_dir(world_id) / "history"


def item_dir(world_id: str, kind: str, item_id: str) -> Path:
    if kind not in KINDS:
        raise VersionNotFound(f"There's no history of {kind!r}.")
    if kind == "world" and item_id != "world":
        raise VersionNotFound("A world's own history is under the id \"world\".")
    if kind == "chapter":
        plan_id, _, chapter_id = str(item_id).partition("/")
        return history_dir(world_id) / "chapter" / paths.check_id(plan_id) / paths.check_id(chapter_id)
    return history_dir(world_id) / kind / paths.check_id(item_id)


def _stamp(name: str) -> float:
    m = NAME.match(name)
    if not m:
        return 0.0
    when = datetime.strptime(f"{m.group(1)}{m.group(2)}", "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    # Two in the same millisecond: the "-2" one is the later.
    return when.timestamp() + int(m.group(3)) / 1000 + int(m.group(4) or 1) * 1e-6


def _order(version: tuple) -> tuple[float, int]:
    """Oldest first: by when it was replaced, then by revision (two in one millisecond)."""
    m = NAME.match(Path(version[0]).name)
    return version[1], int(m.group(5)) if m else 0


def _versions(folder: Path) -> list[tuple[str, float, int]]:
    """(name, replaced at, size) of every version in an item's folder."""
    found = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if NAME.match(entry.name) and entry.is_file():
                    found.append((entry.name, _stamp(entry.name), entry.stat().st_size))
    except FileNotFoundError:
        pass
    return found


# --- capture ---

@contextmanager
def forced(reason: str):
    """Saves inside keep the version they replace, whatever its age (a restore, a
    sweep, a bulk operation)."""
    token = _forced.set(reason)
    try:
        yield
    finally:
        _forced.reset(token)


@contextmanager
def paused():
    """Saves inside keep nothing (tidying straight after a restore, which kept
    the version it replaced already)."""
    token = _paused.set(True)
    try:
        yield
    finally:
        _paused.reset(token)


def measure(value: Any) -> tuple[int, int, int]:
    """(list items, filled values, characters of text) anywhere in a version. The
    revision and the times never change these (a time keeps its length), so
    they need no skipping."""
    items = filled = chars = 0
    stack = [value]
    pop, extend = stack.pop, stack.extend
    while stack:
        v = pop()
        t = type(v)
        if t is str:
            if v:
                filled += 1
                chars += len(v)
        elif t is dict:
            extend(v.values())
        elif t is list:
            items += len(v)
            extend(v)
        elif v is not None and t is not bool:
            filled += 1
    return items, filled, chars


def removes_content(before: tuple[int, int, int], after: tuple[int, int, int]) -> bool:
    gone = before[2] - after[2]
    return (after[0] < before[0] or after[1] < before[1]
            or gone >= REMOVED_CHARS or (before[2] > 0 and gone >= REMOVED_SHARE * before[2]))


def _bare(data: Any) -> Any:
    return {k: v for k, v in data.items() if k not in VOLATILE} if isinstance(data, dict) else data


def before_save(world_id: str, kind: str, item_id: str, path: Path, new: dict) -> None:
    """Keep the version at `path` if the rules say so. Never raises."""
    if _paused.get():
        return
    try:
        _before_save(world_id, kind, item_id, path, new)
    except Exception as error:  # noqa: BLE001 - history must never fail a save
        _failed(world_id, kind, item_id, error)


def _before_save(world_id: str, kind: str, item_id: str, path: Path, new: dict) -> None:
    key = (world_id, kind, item_id)
    now = _clock()
    after = measure(new)
    bare = _bare(new) if kind == "world" else None
    with _lock:
        state = _state.get(key)
        first = state is None
        if first:
            state = _state[key] = {"measure": None, "newest": None, "bare": None}
        before, state["measure"] = state["measure"], after
        # world.json is saved with every card save (its time); only a real change counts.
        unchanged = bare is not None and state["bare"] == bare
        state["bare"] = bare
    if unchanged and not _forced.get():
        return
    reason = _forced.get()
    if not reason:
        if first:
            reason = "first"
        elif before is not None and removes_content(before, after):
            reason = "removed"
        else:
            newest = state["newest"]
            if newest is None:
                newest = state["newest"] = max((t for _, t, _ in _versions(item_dir(world_id, kind, item_id))), default=0.0)
            if now - newest < EVERY:
                return
            reason = "time"
    if not path.is_file():
        return  # a new item: nothing to keep yet
    previous_bytes = atomic.read_bytes(path)
    previous = json.loads(previous_bytes)
    if _bare(previous) == _bare(new):
        return  # nothing but the revision or the times
    _keep(world_id, kind, item_id, previous_bytes, previous.get("revision", 0) if isinstance(previous, dict) else 0, now)
    state["newest"] = now


def _name(now: float, revision: int, taken: set[str]) -> str:
    when = datetime.fromtimestamp(now, timezone.utc)
    base = f"{when:%Y%m%d-%H%M%S}-{when.microsecond // 1000:03d}"
    name, n = f"{base}-r{int(revision)}.json", 1
    while name in taken:
        n += 1
        name = f"{base}-{n}-r{int(revision)}.json"
    return name


def _keep(world_id: str, kind: str, item_id: str, data: bytes, revision: int, now: float) -> None:
    folder = item_dir(world_id, kind, item_id)
    versions = _versions(folder)
    name = _name(now, revision, {v[0] for v in versions})
    atomic.write_bytes(folder / name, data)
    _size_changed(world_id, len(data))
    versions.append((name, now, len(data)))
    _prune_item(world_id, folder, versions, now)
    _cap_world(world_id)


def keep(world_id: str, kind: str, item_id: str, data: dict, note: str) -> str:
    """Keep `data` as a version now, labelled with `note`, whatever the rules say
    (text set aside after a conflict, the state before a replace-all or a link
    update). Retention applies as for any version. Returns its name."""
    now = _clock()
    copy = {**data, "note": note}
    raw = json.dumps(copy, indent=2, ensure_ascii=False).encode("utf-8")
    folder = item_dir(world_id, kind, item_id)
    versions = _versions(folder)
    name = _name(now, int(copy.get("revision") or 0), {v[0] for v in versions})
    atomic.write_bytes(folder / name, raw)
    _size_changed(world_id, len(raw))
    versions.append((name, now, len(raw)))
    _prune_item(world_id, folder, versions, now)
    _cap_world(world_id)
    with _lock:
        state = _state.get((world_id, kind, item_id))
        if state is not None:
            state["newest"] = now
    return name


def _failed(world_id: str, kind: str, item_id: str, error: Exception) -> None:
    log.warning("Couldn't keep the earlier version of %s %s in %s: %s", kind, item_id, world_id, error)
    with _lock:
        _failures["count"] += 1
        _failures["last"] = {"world": world_id, "kind": kind, "id": item_id, "error": str(error) or type(error).__name__,
                             "when": datetime.now().astimezone().isoformat(timespec="seconds")}


def failures() -> dict[str, Any]:
    with _lock:
        return {"count": _failures["count"], "last": _failures["last"]}


# --- retention ---

def _world_lock(world_id: str) -> threading.Lock:
    with _lock:
        return _world_locks.setdefault(world_id, threading.Lock())


def _remove(world_id: str, path: Path, size: int) -> None:
    try:
        atomic._retrying(lambda: path.unlink(missing_ok=True))
    except OSError as error:
        log.warning("Couldn't remove the old version %s: %s", path, error)
        return
    _size_changed(world_id, -size)


def _prune_item(world_id: str, folder: Path, versions: list[tuple[str, float, int]], now: float) -> None:
    """Thin versions older than THIN_AFTER_DAYS to the newest of each day, then
    keep at most MAX_VERSIONS."""
    versions = sorted(versions, key=_order, reverse=True)
    kept, days = [], set()
    cutoff = now - THIN_AFTER_DAYS * 86400
    for name, when, size in versions:
        if when < cutoff:
            day = datetime.fromtimestamp(when, timezone.utc).date()
            if day in days:
                _remove(world_id, folder / name, size)
                continue
            days.add(day)
        kept.append((name, when, size))
    for name, _, size in kept[MAX_VERSIONS:]:
        _remove(world_id, folder / name, size)


def _all_versions(world_id: str) -> list[tuple[Path, float, int]]:
    out = []
    root = history_dir(world_id)
    for kind in KINDS:
        base = root / kind
        if not base.is_dir():
            continue
        with os.scandir(base) as items:
            for item in items:
                if not item.is_dir():
                    continue
                if kind != "chapter":
                    out.extend((Path(item.path) / name, when, size) for name, when, size in _versions(Path(item.path)))
                    continue
                with os.scandir(item.path) as chapters:  # history/chapter/<plan>/<chapter>/
                    for chapter in chapters:
                        if chapter.is_dir():
                            out.extend((Path(chapter.path) / name, when, size) for name, when, size in _versions(Path(chapter.path)))
    return out


def _size_changed(world_id: str, delta: int) -> None:
    with _lock:
        if world_id in _sizes:
            _sizes[world_id] += delta
            return
    total = sum(size for _, _, size in _all_versions(world_id))  # once a run: counted then kept up to date
    with _lock:
        _sizes.setdefault(world_id, total)


def world_size(world_id: str) -> int:
    _size_changed(world_id, 0)
    with _lock:
        return _sizes[world_id]


def _cap_world(world_id: str) -> None:
    if world_size(world_id) <= WORLD_CAP:
        return
    with _world_lock(world_id):
        versions = sorted(_all_versions(world_id), key=_order)
        total = sum(v[2] for v in versions)
        with _lock:
            _sizes[world_id] = total
        for path, _, size in versions:
            if total <= WORLD_CAP * WORLD_CAP_TO:
                break
            _remove(world_id, path, size)
            total -= size
        log.info("History of world %s over %d MB: oldest versions removed", world_id, WORLD_CAP // (1024 * 1024))


# --- items leaving for good, or changing id ---

def forget(world_id: str, kind: str, item_id: str) -> None:
    """An item removed from the trash for good: its history goes with it."""
    folder = item_dir(world_id, kind, item_id)
    if not folder.is_dir():
        return
    size = sum(v[2] for v in _versions(folder))
    atomic._retrying(lambda: shutil.rmtree(folder))
    _size_changed(world_id, -size)
    with _lock:
        _state.pop((world_id, kind, item_id), None)


def forget_plan_chapters(world_id: str, plan_id: str) -> None:
    """A plan removed for good: the history of its chapters' text goes too."""
    folder = history_dir(world_id) / "chapter" / paths.check_id(plan_id)
    if not folder.is_dir():
        return
    size = sum(p.stat().st_size for p in folder.rglob("*.json"))
    atomic._retrying(lambda: shutil.rmtree(folder))
    _size_changed(world_id, -size)
    with _lock:
        for key in [k for k in _state if k[0] == world_id and k[1] == "chapter" and k[2].startswith(f"{plan_id}/")]:
            _state.pop(key, None)


def follow_plan_chapters(world_id: str, old_plan: str, new_plan: str, old_in_use: bool) -> None:
    """A plan back under a new id: its chapters' text history follows (moved when
    the old id is free, copied while it's in use)."""
    old = history_dir(world_id) / "chapter" / paths.check_id(old_plan)
    new = history_dir(world_id) / "chapter" / paths.check_id(new_plan)
    if not old.is_dir() or new.exists():
        return
    if not old_in_use:
        new.parent.mkdir(parents=True, exist_ok=True)
        atomic._retrying(lambda: os.rename(old, new))
        return
    files = {new / p.relative_to(old): atomic.read_bytes(p) for p in old.rglob("*.json")}
    atomic.write_staged(files)
    _size_changed(world_id, sum(len(b) for b in files.values()))


def follow(world_id: str, kind: str, old_id: str, new_id: str, old_in_use: bool) -> None:
    """An item came back under a new id. Its history follows: copied if the old id
    is in use (by an item that may share that history), moved if it's free."""
    old, new = item_dir(world_id, kind, old_id), item_dir(world_id, kind, new_id)
    if not old.is_dir() or new.exists():
        return
    if not old_in_use:
        atomic._retrying(lambda: os.rename(old, new))
        return
    versions = _versions(old)
    atomic.write_staged({new / name: atomic.read_bytes(old / name) for name, _, _ in versions})
    _size_changed(world_id, sum(size for _, _, size in versions))


# --- reading ---

def _read(path: Path) -> dict:
    try:
        data = json.loads(atomic.read_bytes(path))
    except FileNotFoundError:
        raise VersionNotFound("That version isn't kept any more.") from None
    if not isinstance(data, dict):
        raise HistoryError("That version can't be read.")
    return data


def version(world_id: str, kind: str, item_id: str, name: str) -> dict:
    if not NAME.match(name or ""):
        raise VersionNotFound("That isn't a version.")
    return _read(item_dir(world_id, kind, item_id) / name)


LIST_BUDGET = 0.4  # s of summaries worked out per listing; the rest come with the next one


def listing(world_id: str, kind: str, item_id: str, current: dict | None) -> dict:
    """The versions, newest first, each with when it was saved and replaced, its
    revision and a one-line summary of what it changed from the version before
    it; and the current state's summary against the newest version.

    Summaries are remembered (versions never change). Those not known yet are
    worked out for at most LIST_BUDGET a call, so a long history of a large
    document lists at once; `pending` says how many are still to come, and the
    dialog asks again for them."""
    folder = item_dir(world_id, kind, item_id)
    versions = sorted(_versions(folder), key=_order, reverse=True)
    started = time.perf_counter()
    rows: list[dict] = []
    pending = 0
    loaded: dict[str, dict | None] = {}  # at most the two being compared
    for index, (name, when, size) in enumerate(versions):
        older = versions[index + 1][0] if index + 1 < len(versions) else None
        if older is None:
            summary = "The oldest version kept."
        else:
            key = (str(folder / older), str(folder / name))
            with _lock:
                summary = _summaries.get(key)
            if summary is None and time.perf_counter() - started < LIST_BUDGET:
                newer = loaded.pop(name) if name in loaded else _safe_read(folder / name)
                loaded.clear()
                older_data = loaded[older] = _safe_read(folder / older)
                summary = (_summary_between(kind, folder / older, older_data, folder / name, newer)
                           if newer is not None else "This version can't be read.")
            elif summary is None:
                pending += 1
        saved = _saved_at(folder / name, read=time.perf_counter() - started < LIST_BUDGET)
        if saved is None:
            pending += 1  # until then the dialog shows when it was replaced
        rows.append({
            "name": name, "replaced_at": datetime.fromtimestamp(when, timezone.utc).isoformat(timespec="seconds"),
            "saved_at": saved, "revision": int(NAME.match(name).group(5)), "size": size, "summary": summary,
            "note": _notes.get(str(folder / name), ""),
        })
    now_summary = ""
    if current is not None:
        newest = (loaded.get(versions[0][0]) or _safe_read(folder / versions[0][0])) if versions else None
        now_summary = summarise(kind, newest, current) if versions else "No earlier versions kept yet."
    return {"current": {"saved_at": (current or {}).get("updated_at", ""), "revision": (current or {}).get("revision", 0),
                        "summary": now_summary}, "versions": rows, "pending": pending}


_SAVED_AT = re.compile(rb'"updated_at":\s*"([^"]*)"')
_NOTE = re.compile(rb'"note":\s*("(?:[^"\\]|\\.)*")')
_saved_times: dict[str, str] = {}
_notes: dict[str, str] = {}   # a version's own label ("Your text, set aside…"), read with its time


def _saved_at(path: Path, read: bool = True) -> str | None:
    """When a version was saved: its own updated_at, the last key of every item,
    read from the end of the file (a version never changes, so it's remembered).
    None if it isn't known yet and `read` is false."""
    key = str(path)
    with _lock:
        known = _saved_times.get(key)
    if known is not None or not read:
        return known
    try:
        with open(path, "rb") as handle:
            handle.seek(max(0, os.fstat(handle.fileno()).st_size - 512))
            tail = handle.read()
        found = _SAVED_AT.findall(tail)
        value = found[-1].decode("utf-8") if found else ""
        noted = _NOTE.findall(tail)
        try:
            note = json.loads(noted[-1]) if noted else ""
        except ValueError:
            note = ""
    except OSError:
        return ""
    with _lock:
        if len(_saved_times) > _SUMMARY_CACHE:
            _saved_times.clear()
            _notes.clear()
        _saved_times[key] = value
        if note:
            _notes[key] = note
    return value


def _safe_read(path: Path) -> dict | None:
    try:
        return _read(path)
    except (HistoryError, ValueError, OSError):
        return None


def _summary_between(kind: str, older_path: Path | None, older: dict | None, newer_path: Path, newer: dict) -> str:
    if older_path is None:
        return "The oldest version kept."
    key = (str(older_path), str(newer_path))
    with _lock:
        cached = _summaries.get(key)
    if cached is not None:
        return cached
    if older is None:
        older = _safe_read(older_path)
    text = summarise(kind, older, newer) if older is not None else "Changes unknown: the version before can't be read."
    with _lock:
        if len(_summaries) > _SUMMARY_CACHE:
            _summaries.clear()
        _summaries[key] = text
    return text


# --- summaries: what changed between two versions, in a line ---

_NOUNS = {
    "card": [("title", "title"), ("type", "type"), ("body", "section"), ("fields", "property"),
             ("custom_properties", "own property"), ("properties", "property rows"), ("aliases", "aliases"),
             ("tags", "tags"), ("links", "link"), ("images", "picture"), ("hero_image", "main picture"),
             ("visible", "visibility"), ("track_mentions", "mention finding"), ("folder_id", "folder")],
    "word": [("spelling", "spelling"), ("pronunciation", "pronunciation"), ("part_of_speech", "part of speech"),
             ("senses", "sense"), ("sections", "section"), ("relations", "link")],
    "world": [("name", "name"), ("description", "description"), ("card_types", "card type"),
              ("relation_types", "relation type"), ("folders", "folder"), ("calendar", "calendar"), ("style", "style")],
    "document": [("title", "title"), ("folder_id", "folder")],
}
_DATA_NOUNS = {"chapters": "chapter", "scenes": "scene", "entries": "entry", "items": "item",
               "overlay_cards": "followed card", "lanes": "lane", "statuses": "status"}


def _plural(n: int, noun: str) -> str:
    if n == 1:
        return f"1 {noun}"
    if noun.endswith(("s", "x")):
        return f"{n} {noun}es"
    if noun.endswith("y") and not noun.endswith(("ay", "ey", "oy")):
        return f"{n} {noun[:-1]}ies"
    return f"{n} {noun}s"


def _by_id(values: list) -> dict | None:
    if not all(isinstance(v, dict) and "id" in v for v in values):
        return None
    return {v["id"]: v for v in values}


def _compare(old: Any, new: Any, noun: str, out: list[str]) -> None:
    if old == new:
        return
    if isinstance(old, list) and isinstance(new, list) and (old or new):
        a, b = _by_id(old), _by_id(new)
        if a is not None and b is not None:
            added = len(b.keys() - a.keys())
            removed = len(a.keys() - b.keys())
            changed = sum(1 for k in a.keys() & b.keys() if a[k] != b[k])
            moved = not added and not removed and not changed and [v["id"] for v in old] != [v["id"] for v in new]
            for n, verb in ((added, "added"), (removed, "removed"), (changed, "changed")):
                if n:
                    out.append(f"{_plural(n, noun)} {verb}")
            if moved:
                out.append(f"{noun}s reordered")
            return
        if all(isinstance(v, dict) for v in old + new):
            a_items = [json.dumps(v, sort_keys=True) for v in old]
            b_items = [json.dumps(v, sort_keys=True) for v in new]
            added = sum(1 for v in b_items if v not in a_items)
            removed = sum(1 for v in a_items if v not in b_items)
            for n, verb in ((added, "added"), (removed, "removed")):
                if n:
                    out.append(f"{_plural(n, noun)} {verb}")
            if not added and not removed:
                out.append(f"{noun}s reordered")
            return
    if isinstance(old, dict) and isinstance(new, dict) and noun in ("property",):
        keys = {k for k in old.keys() | new.keys() if old.get(k) not in ("", None, []) or new.get(k) not in ("", None, [])}
        changed = sum(1 for k in keys if old.get(k) != new.get(k))
        if changed:
            out.append(f"{_plural(changed, noun)} changed")
        return
    out.append(f"{noun} changed")


def _blocks_of(body: Any) -> list[dict]:
    return [b for row in body or [] if isinstance(row, dict) for b in row.get("blocks") or [] if isinstance(b, dict)]


def _layout_of(body: Any) -> list:
    return [[row.get("widths"), [b.get("id") for b in row.get("blocks") or [] if isinstance(b, dict)]]
            for row in body or [] if isinstance(row, dict)]


def _compare_body(old: Any, new: Any, noun: str, out: list[str]) -> None:
    """A card's body: its blocks in reading order, compared as sections were; then,
    when no block changed, a change in how the rows are laid out."""
    before = len(out)
    _compare(_blocks_of(old), _blocks_of(new), noun, out)
    if len(out) == before and _layout_of(old) != _layout_of(new):
        out.append("layout changed")


def _word_count(text: Any) -> int:
    return count_words(text)


def summarise(kind: str, old: dict | None, new: dict | None) -> str:
    if old is None or new is None:
        return ""
    if kind == "chapter":
        before, after = _word_count(old.get("text")), _word_count(new.get("text"))
        out = []
        if after > before:
            out.append(f"{after - before:,} words added")
        elif before > after:
            out.append(f"{before - after:,} words removed")
        elif old.get("text") != new.get("text"):
            out.append("text changed")
        if old.get("language", "") != new.get("language", ""):
            out.append("language changed")
        if old.get("target") != new.get("target"):
            out.append("word target changed")
        if bool(old.get("drop_cap")) != bool(new.get("drop_cap")):
            out.append("drop cap changed")
        if bool(old.get("smart_punctuation")) != bool(new.get("smart_punctuation")):
            out.append("smart punctuation changed")
        if not out:
            return "No visible change."
        text = ", ".join(out)
        return f"{text[0].upper()}{text[1:]} ({after:,} words)."
    out: list[str] = []
    if kind == "card":
        # Older versions on disk are schema-2 (sections); read both the same way.
        old, new = schema_upgrade.upgrade_card(old), schema_upgrade.upgrade_card(new)
    for key, noun in _NOUNS.get(kind, []):
        if kind == "card" and key == "body":
            _compare_body(old.get("body"), new.get("body"), noun, out)
            continue
        _compare(old.get(key), new.get(key), noun, out)
    if kind == "document":
        a, b = old.get("data") or {}, new.get("data") or {}
        if "chapters" in a or "chapters" in b:
            _compare([{k: v for k, v in c.items() if k != "scenes"} for c in a.get("chapters", [])],
                     [{k: v for k, v in c.items() if k != "scenes"} for c in b.get("chapters", [])], "chapter", out)
            _compare([s for c in a.get("chapters", []) for s in c.get("scenes", [])],
                     [s for c in b.get("chapters", []) for s in c.get("scenes", [])], "scene", out)
        other = False
        for key in sorted(a.keys() | b.keys()):
            if key == "chapters" or a.get(key) == b.get(key):
                continue
            if key in _DATA_NOUNS:
                _compare(a.get(key), b.get(key), _DATA_NOUNS[key], out)
            else:
                other = True
        if other:
            out.append("settings changed")
    if not out:
        return "No visible change."
    text = ", ".join(out)
    return text[0].upper() + text[1:] + "."


# --- restoring a version ---

def restore(world_id: str, kind: str, item_id: str, name: str, base_revision: int | None) -> tuple[dict, list[str]]:
    """Save the version `name` as the item's newest, keeping the current state
    first. Returns the item as saved now and notes on anything that couldn't
    come back as it was."""
    old = version(world_id, kind, item_id, name)
    if kind == "chapter":
        from app.storage import manuscript
        plan_id, _, chapter_id = item_id.partition("/")
        return manuscript.restore_version(world_id, plan_id, chapter_id, old, base_revision)
    if kind == "card":
        return _restore_card(world_id, item_id, old, base_revision)
    if kind == "word":
        return _restore_word(world_id, item_id, old, base_revision)
    if kind == "document":
        return _restore_doc(world_id, item_id, old, base_revision)
    return _restore_world(world_id, old)


def _images_of_version(world_id: str, card_id: str, old: dict, current: Any, notes: list[str]) -> tuple[list[dict], str]:
    """The images a restored card ends up with, and its hero. Image files aren't
    versioned, but what a version says about them is: its captions, order and hero
    come back for the images still here, and images deleted since come back from the
    trash. One that isn't there either is named in a note. Images added since the
    version stay, after the others: a restore never deletes a picture."""
    from app.storage import trash
    here = {i.id: i.model_dump(mode="json") for i in current.images}
    images: list[dict] = []
    gone: list[str] = []
    for then in old.get("images") or []:
        now = here.pop(then.get("id"), None)
        if now is None:
            now = trash.take_image_back(world_id, card_id, then.get("id", ""))
        if now is None:
            gone.append(then.get("caption") or then.get("original_name") or then.get("file") or "an image")
            continue
        images.append({**now, "caption": then.get("caption", "")})
    if gone:
        names = ", ".join(f"“{name}”" for name in gone)
        notes.append(f"Not brought back, because they were removed from the trash for good: {names}." if len(gone) > 1
                     else f"Not brought back, because it was removed from the trash for good: {names}.")
    images += here.values()
    hero = old.get("hero_image") or ""
    if not any(i["id"] == hero for i in images):
        hero = current.hero_image if any(i["id"] == current.hero_image for i in images) else ""
    return images, hero


def _restore_card(world_id: str, card_id: str, old: dict, base_revision: int | None) -> tuple[dict, list[str]]:
    from app.models import Card
    from app.storage import cards, trash, worlds
    notes: list[str] = []
    with trash._lock, cards.card_lock(world_id, card_id):  # the order a trash restore takes them
        current = cards.get_card(world_id, card_id)
        if base_revision is not None and base_revision != current.revision:
            raise VersionConflict(current.model_dump(mode="json"))
        world = worlds.get_world(world_id)
        live = {c.id for c in cards.all_cards(world_id)}
        data = dict(old)
        images, hero = _images_of_version(world_id, card_id, old, current, notes)
        # The folder is where the card is kept now.
        data.update(id=card_id, revision=current.revision, created_at=current.created_at,
                    images=images, hero_image=hero, folder_id=current.folder_id)
        if not world.card_type(data.get("type", "")):
            notes.append("Its type then isn't in this world now, so it keeps the type it has now.")
            data["type"] = current.type
        links = data.get("links") or []
        kept = [l for l in links if l.get("target_card_id") in live]
        if len(kept) != len(links):
            notes.append(f"{_plural(len(links) - len(kept), 'link')} to cards no longer here left out.")
            data["links"] = kept
        card_type = world.card_type(data["type"])
        note = "A property naming a card no longer here was left empty."

        def clean(kind: str, value: Any) -> Any:
            """The value with cards no longer here taken out, noting each."""
            named = cardrefs.ids(kind, value)
            if kind == "card_ref":
                if named and named[0] not in live:
                    notes.append(note)
                    return ""
                return value
            gone = [t for t in named if t not in live]
            if not gone:
                return value
            notes.extend(note for _ in gone)
            return [v for v in value if v not in gone] if isinstance(value, list) else []

        for field in card_type.fields if card_type else []:
            if field.kind.value in ("card_ref", "card_refs") and data.get("fields", {}).get(field.key):
                data["fields"] = {**data["fields"], field.key: clean(field.kind.value, data["fields"][field.key])}
        if any(isinstance(p, dict) and p.get("kind") in ("card_ref", "card_refs") for p in data.get("custom_properties") or []):
            data["custom_properties"] = [
                {**p, "value": clean(p["kind"], p.get("value"))} if isinstance(p, dict) and p.get("kind") in ("card_ref", "card_refs") else p
                for p in data["custom_properties"]]
        restored = Card.model_validate(data)
        with forced("restore"):
            saved = cards.save_card(world_id, restored)
    worlds.touch(world_id)
    return saved.model_dump(mode="json"), notes


def _restore_word(world_id: str, word_id: str, old: dict, base_revision: int | None) -> tuple[dict, list[str]]:
    from app.models import Word
    from app.storage import lexicon, worlds
    from app.storage.worlds import NotFound
    notes: list[str] = []
    found = lexicon.find_word(world_id, word_id)
    if found is None:
        raise NotFound("This word isn't in the dictionary now (it may be in the trash).")
    with lexicon.word_lock(world_id, word_id):
        current = lexicon.get_word(world_id, found.language_id, word_id)
        if base_revision is not None and base_revision != current.revision:
            raise VersionConflict(current.model_dump(mode="json"))
        live = {w.id for w in lexicon.all_words(world_id)}
        data = dict(old)
        data.update(id=word_id, language_id=current.language_id, revision=current.revision, created_at=current.created_at)
        relations = data.get("relations") or []
        kept = [r for r in relations if r.get("target_word_id") in live and r.get("target_word_id") != word_id]
        if len(kept) != len(relations):
            notes.append(f"{_plural(len(relations) - len(kept), 'link')} to words no longer here left out.")
            data["relations"] = kept
        with forced("restore"):
            saved = lexicon.save_word(world_id, Word.model_validate(data))
    worlds.touch(world_id)
    return saved.model_dump(mode="json"), notes


_CARD_ID = re.compile(r"^[a-z0-9][a-z0-9-]*-[0-9a-f]{6}$")


def _strings(value: Any):
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            yield v
        elif isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)


def _restore_doc(world_id: str, doc_id: str, old: dict, base_revision: int | None) -> tuple[dict, list[str]]:
    from app import doc_kinds
    from app.models import Document
    from app.storage import cards, docs, worlds
    notes: list[str] = []
    with docs.doc_lock(world_id, doc_id):
        current = docs.get_doc(world_id, doc_id)
        if base_revision is not None and base_revision != current.revision:
            raise VersionConflict(current.model_dump(mode="json"))
        if old.get("kind") != current.kind:
            raise HistoryError("That version is of another kind of document.")
        data = dict(old.get("data") or {})
        if current.kind == "language":
            # Fonts and icons aren't versioned: the files it has now stay.
            for key in ("font", "icon"):
                if key in current.data:
                    data[key] = current.data[key]
                else:
                    data.pop(key, None)
        doc = Document.model_validate({**current.model_dump(mode="json"), "title": old.get("title") or current.title,
                                       "data": doc_kinds.clean_data(current.kind, data)})
        with forced("restore"):
            saved = docs.save_doc(world_id, doc)
    # Cards named then and deleted since: taken out, as their delete did elsewhere.
    live = {c.id for c in cards.all_cards(world_id)}
    gone = {s for s in _strings(saved.data) if _CARD_ID.match(s) and s not in live}
    if gone:
        with paused():
            for card_id in gone:
                docs.sweep_card(world_id, card_id)
        saved = docs.get_doc(world_id, doc_id)
        if saved.revision != current.revision + 1:
            notes.append("Places that named cards deleted since were left empty.")
    worlds.touch(world_id)
    return saved.model_dump(mode="json"), notes


def _restore_world(world_id: str, old: dict) -> tuple[dict, list[str]]:
    from app.models import World
    from app.storage import cards, docs, worlds
    notes: list[str] = []
    with worlds.world_lock(world_id):
        current = worlds.get_world(world_id)
        restored = World.model_validate({**old, "id": world_id, "created_at": current.created_at})
        # Kept from now, because something uses them: a card type with cards, a
        # folder with items. (Links keep their text without their type.)
        used_types = {c.type for c in cards.all_cards(world_id)}
        have = {t.id for t in restored.card_types}
        for t in current.card_types:
            if t.id in used_types and t.id not in have:
                restored.card_types.append(t)
                notes.append(f"The card type “{t.name}” is kept: cards use it.")
        used_folders = {c.folder_id for c in cards.all_cards(world_id)} | {d.folder_id for d in docs.all_docs(world_id)}
        have = {f.id for f in restored.folders}
        for f in current.folders:
            if f.id in used_folders and f.id not in have:
                restored.folders.append(f)
                notes.append(f"The folder “{f.name}” is kept: it holds items.")
        from app.models import utcnow
        restored.updated_at = utcnow()
        with forced("restore"):
            saved = worlds._save(restored)
    return saved.model_dump(mode="json"), notes


def reset() -> None:
    """For tests: forget what this run has seen."""
    with _lock:
        _state.clear()
        _sizes.clear()
        _summaries.clear()
        _saved_times.clear()
        _notes.clear()
        _failures.update(count=0, last=None)
