"""Restore and recover (B2): worlds and single items back from a backup.

Sources: a backup zip (storage/backups.py), a migration's old folder copy
(`worlds-<stamp>/`), or a zip uploaded from elsewhere (another computer). Every
zip is treated as untrusted, ours included, since its folder is the user's:
- names must be ones this app writes: `manifest.json`, or `worlds/<world>/…` whose
  every segment is letters, digits, `.`, `_` or `-` (no `..`, no absolute paths,
  no drive letters, no backslashes, no Windows device names such as CON or LPT1);
- no symlinks, no encrypted entries;
- at most MAX_ENTRIES files, MAX_MEMBER bytes each and MAX_TOTAL in all once
  expanded, and no file expanding more than MAX_RATIO times (zip bombs); reads are
  capped too, whatever the header claims;
- a manifest is required, every file must be listed in it, and each file read is
  checked against its size and SHA-256.
Then every file of a world is checked against the app's own models (world.json,
cards, documents with their kind's data, words, a map's overlays and library
terrains, every chunk of every map region) or its file-name rules (pictures,
language files). Anything else is refused and named.

Restoring a world:
- **as a new world** (the default): nothing existing is touched; the copy gets a
  new id and the name "<name> (restored <backup's date>)";
- **replacing** a world with the same id: the user must type that world's name.
A pre-restore backup of every world is taken first, under the backups lock (no
other backup can run meanwhile). If it's missing a file of a world about to be
replaced, nothing is replaced. The world is extracted and checked in a staging
folder (`data/restoring/<job>/`, on the same drive). The swap is two renames: the
live folder aside, the staged one in. If the second fails, the first is undone,
so the original is never left half-replaced. While a replace runs, requests for
that world get 503 "being restored" (the gate below, used by main.py). A swap
interrupted by a crash is put back at the next start (`recover_interrupted`).

Recovering an item: a card, a document (a language with its words and files, a
map with its folder) or a word from a backup, browsed and
previewed read-only, comes back into the current world as a copy ("Restored:
<title>", a new id, pictures and language files included), or with its original
id when that id is free. References from other items aren't re-created; the
item's own links to things that don't exist here are left out and listed.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import stat as stat_module
import threading
import time
import uuid
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app import doc_kinds, map_format, maps
from app.lexicon import new_word_id
from app.models import Card, ChapterText, Document, Word, World, new_id, utcnow
from app.storage import atomic, backups, changes, docsnapshot, history, paths, snapshot

log = logging.getLogger("worldbuilder.restore")

MAX_UPLOAD = 1 << 30        # 1 GiB uploaded
MAX_ENTRIES = 50_000        # files in a zip
MAX_MEMBER = 64 << 20       # 64 MiB expanded, per file (the app's own files are at most 10 MB)
MAX_TOTAL = 2 << 30         # 2 GiB expanded in all
MAX_RATIO = 200             # expanded / compressed, per file
GATE_WAIT = 15              # s a replace waits for requests already running in that world

_SEGMENT = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
_DEVICE = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.IGNORECASE)
_CARD = re.compile(r"^cards/([^/]+)\.json$")
_DOC = re.compile(r"^documents/([^/]+)\.json$")
_IMAGE = re.compile(r"^images/([^/]+)/([^/]+)$")
_WORD = re.compile(r"^languages/([^/]+)/words/([^/]+)\.json$")
_LANG_FILE = re.compile(r"^languages/([^/]+)/files/([^/]+)$")
_HISTORY = re.compile(r"^history/(card|document|word|world)/([^/]+)/([^/]+)$")  # B4
_MAP_FILE = re.compile(r"^maps/([^/]+)/(overlays\.json|ground/([^/]+)|political/([^/]+)/([^/]+))$")  # a map's own files
_MAP_PICTURE = re.compile(r"^map_library/(patterns|stamps|pin_icons)/([^/]+)$")  # an uploaded pattern, stamp or pin icon
_CHAPTER_TEXT = re.compile(r"^manuscript/([^/]+)/([^/]+)\.json$")  # a chapter's written text (manuscript)
_CHAPTER_HISTORY = re.compile(r"^history/chapter/([^/]+)/([^/]+)/([^/]+)$")
_UPLOAD = re.compile(r"^upload-([0-9a-f]{16})$")


class RestoreError(Exception):
    status = 422


class SourceNotFound(RestoreError):
    status = 404


def restoring_dir() -> Path:
    return paths.worlds_dir().parent / "restoring"


# --- the gate: a world being replaced answers "restoring" ---

_gate = threading.Condition()
_closed: set[str] = set()
_busy: Counter = Counter()


def enter(world_id: str) -> bool:
    """A request for this world starts; False while it's being replaced."""
    with _gate:
        if world_id in _closed:
            return False
        _busy[world_id] += 1
        return True


def leave(world_id: str) -> None:
    with _gate:
        _busy[world_id] -= 1
        if _busy[world_id] <= 0:
            del _busy[world_id]
        _gate.notify_all()


def _close(world_id: str) -> None:
    with _gate:
        _closed.add(world_id)
        if not _gate.wait_for(lambda: _busy[world_id] <= 0, timeout=GATE_WAIT):
            _closed.discard(world_id)
            _gate.notify_all()
            raise RestoreError("That world is still busy with other requests; nothing was replaced. Try again in a moment.")


def _open(world_id: str) -> None:
    with _gate:
        _closed.discard(world_id)
        _gate.notify_all()


def restoring(world_id: str) -> bool:
    with _gate:
        return world_id in _closed


# --- sources ---

def _check_name(name: str) -> str | None:
    """Why a zip entry's name isn't one this app could have written, or None."""
    if not name or "\\" in name or name.startswith("/") or ":" in name or "\0" in name:
        return "an absolute or Windows-style path"
    parts = name.rstrip("/").split("/")
    if name == "manifest.json":
        return None
    if parts[0] != "worlds" or len(parts) < 2:
        return "outside the worlds folder"
    for part in parts:
        if part in (".", "..") or not _SEGMENT.match(part):
            return "a name with characters or parts the app never writes"
        if part.endswith((".", " ")) or _DEVICE.match(part):
            return "a Windows device name or a name Windows can't hold"
    return None


@dataclass
class Source:
    """Where files come back from. `name` is what the API calls it."""
    name: str
    label: str
    created: str

    def world_ids(self) -> list[str]:
        raise NotImplementedError

    def files(self, world_id: str) -> list[str]:
        raise NotImplementedError

    def read(self, world_id: str, rel: str) -> bytes:
        raise NotImplementedError

    def close(self) -> None:
        pass


class ZipSource(Source):
    def __init__(self, name: str, path: Path, label: str):
        try:
            self.zip = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as error:
            raise RestoreError(f"That file isn't a readable zip ({error}).")
        try:
            self._check()
        except Exception:
            self.zip.close()
            raise
        super().__init__(name, label, self.manifest.get("created", ""))

    def _check(self) -> None:
        infos = self.zip.infolist()
        problems = []
        if len(infos) > MAX_ENTRIES:
            raise RestoreError(f"The zip holds {len(infos):,} files; at most {MAX_ENTRIES:,} are accepted.")
        total = 0
        for info in infos:
            why = _check_name(info.filename)
            if why:
                problems.append(f"{info.filename!r}: {why}")
                continue
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat_module.S_IFLNK:
                problems.append(f"{info.filename}: a symbolic link")
            if info.flag_bits & 0x1:
                problems.append(f"{info.filename}: encrypted")
            if info.file_size > MAX_MEMBER:
                problems.append(f"{info.filename}: {info.file_size:,} bytes expanded, over the {MAX_MEMBER:,} accepted per file")
            if info.compress_size and info.file_size / info.compress_size > MAX_RATIO and info.file_size > 1 << 20:
                problems.append(f"{info.filename}: expands {info.file_size // max(info.compress_size, 1):,} times (a zip bomb?)")
            total += info.file_size
        if total > MAX_TOTAL:
            problems.append(f"The files expand to {total:,} bytes; at most {MAX_TOTAL:,} are accepted.")
        if problems:
            raise RestoreError("This zip can't be restored: " + "; ".join(problems[:8]) + ("…" if len(problems) > 8 else ""))
        try:
            manifest = json.loads(self._read_member("manifest.json"))
        except KeyError:
            raise RestoreError("This zip has no manifest.json, so it isn't a backup made by this app.")
        except ValueError:
            raise RestoreError("This zip's manifest.json can't be read.")
        if not isinstance(manifest, dict) or manifest.get("format") != backups.FORMAT or not isinstance(manifest.get("files"), list):
            raise RestoreError("This zip's manifest isn't one this version of the app understands.")
        self.manifest = manifest
        self.listed = {f.get("path"): f for f in manifest["files"] if isinstance(f, dict)}
        self.members = {i.filename: i for i in infos if not i.is_dir()}
        unlisted = sorted(set(self.members) - set(self.listed) - {"manifest.json"})
        if unlisted:
            raise RestoreError("This zip holds files its manifest doesn't list: " + ", ".join(unlisted[:5]))

    def _read_member(self, arc: str) -> bytes:
        info = self.zip.getinfo(arc)
        with self.zip.open(info) as handle:
            data = handle.read(MAX_MEMBER + 1)
        if len(data) > MAX_MEMBER:
            raise RestoreError(f"{arc} expands past {MAX_MEMBER:,} bytes.")
        return data

    def world_ids(self) -> list[str]:
        return sorted({p.split("/")[1] for p in self.listed if p and p.startswith("worlds/") and p.count("/") >= 2})

    def files(self, world_id: str) -> list[str]:
        prefix = f"worlds/{world_id}/"
        return sorted(p[len(prefix):] for p in self.listed if p and p.startswith(prefix))

    def read(self, world_id: str, rel: str) -> bytes:
        arc = f"worlds/{world_id}/{rel}"
        listed = self.listed.get(arc)
        if not listed or arc not in self.members:
            raise RestoreError(f"{arc} is listed but not in the zip.")
        try:
            data = self._read_member(arc)
        except (zipfile.BadZipFile, OSError, RuntimeError) as error:
            raise RestoreError(f"{arc} can't be read ({error}).")
        if len(data) != listed.get("size") or hashlib.sha256(data).hexdigest() != listed.get("sha256"):
            raise RestoreError(f"{arc} doesn't match its checksum.")
        return data

    def world_entry(self, world_id: str) -> dict:
        return next((w for w in self.manifest.get("worlds", []) if w.get("id") == world_id), {})

    def close(self) -> None:
        self.zip.close()


class FolderSource(Source):
    """A migration's old folder copy: plain files, no checksums."""

    def __init__(self, name: str, path: Path, label: str, created: str):
        super().__init__(name, label, created)
        self.path = path

    def world_ids(self) -> list[str]:
        return sorted(p.name for p in self.path.iterdir() if p.is_dir() and _SEGMENT.match(p.name))

    def files(self, world_id: str) -> list[str]:
        return [e.rel for e in backups._scan(self.path / world_id, excluded=[])]

    def read(self, world_id: str, rel: str) -> bytes:
        return atomic.read_bytes(self.path / world_id / rel)


def open_source(name: str) -> Source:
    """A source by the name the API uses: a backup zip, a folder copy, or an upload."""
    for record in backups.list_backups():
        if record["name"] == name:
            label = f"the backup from {_human(record['created'])}"
            if record.get("folder"):
                return FolderSource(name, backups.backups_dir() / name, label, record["created"])
            return ZipSource(name, backups.backups_dir() / name, label)
    if _UPLOAD.match(name or ""):
        path = restoring_dir() / f"{name}.zip"
        if path.is_file():
            return ZipSource(name, path, "the uploaded file")
    raise SourceNotFound("That backup no longer exists.")


def _human(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return iso or "an unknown date"


# --- uploads ---

def save_upload(stream, filename: str) -> str:
    """Store an uploaded zip (capped at MAX_UPLOAD) and check it as untrusted; the
    upload's name, for open_source. A refused file is deleted at once."""
    folder = restoring_dir()
    folder.mkdir(parents=True, exist_ok=True)
    name = f"upload-{uuid.uuid4().hex[:16]}"
    path = folder / f"{name}.zip"
    total = 0
    try:
        with open(path, "wb") as out:
            while chunk := stream.read(1 << 20):
                total += len(chunk)
                if total > MAX_UPLOAD:
                    raise RestoreError(f"That file is over {MAX_UPLOAD // (1 << 20):,} MB, the most accepted.")
                out.write(chunk)
        open_source(name).close()  # every check, now
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return name


def forget_upload(name: str) -> None:
    if _UPLOAD.match(name or ""):
        (restoring_dir() / f"{name}.zip").unlink(missing_ok=True)


# --- checking a world's files ---

def _short(error: Exception) -> str:
    if isinstance(error, ValidationError):
        first = error.errors()[0]
        return f"{'.'.join(str(p) for p in first['loc']) or 'the file'}: {first['msg']}"
    return str(error)


def check_world(source: Source, world_id: str) -> tuple[dict[str, bytes], list[str]]:
    """Every file of one world, read (checksums checked) and checked against the
    app's models or file-name rules. Problems name each file refused."""
    files: dict[str, bytes] = {}
    problems: list[str] = []
    rels = source.files(world_id)
    if "world.json" not in rels:
        return {}, [f"worlds/{world_id}/world.json is missing"]
    for rel in rels:
        where = f"worlds/{world_id}/{rel}"
        try:
            data = source.read(world_id, rel)
        except (RestoreError, OSError) as error:
            problems.append(str(error) if isinstance(error, RestoreError) else f"{where} can't be read ({error})")
            continue
        try:
            _check_file(rel, data)
        except (ValidationError, ValueError, paths.InvalidId) as error:
            problems.append(f"{where} doesn't fit the app's format ({_short(error)})")
            continue
        files[rel] = data
    return files, problems


def _check_file(rel: str, data: bytes) -> None:
    if rel == "world.json":
        World.model_validate_json(data)
    elif m := _CARD.match(rel):
        card = Card.model_validate_json(data)
        if card.id != paths.check_id(m.group(1)):
            raise ValueError("its id isn't its file name")
    elif m := _DOC.match(rel):
        doc = Document.model_validate_json(data)
        if doc.id != paths.check_id(m.group(1)):
            raise ValueError("its id isn't its file name")
        if doc.kind in doc_kinds.KINDS:
            doc_kinds.KINDS[doc.kind].model_validate(doc.data)
    elif m := _IMAGE.match(rel):
        paths.image_file("w", paths.check_id(m.group(1)), m.group(2))  # the name rule only
    elif m := _WORD.match(rel):
        word = Word.model_validate_json(data)
        if word.id != paths.check_id(m.group(2)) or word.language_id != paths.check_id(m.group(1)):
            raise ValueError("its id or language isn't its folder and file name")
    elif m := _LANG_FILE.match(rel):
        paths.language_file("w", paths.check_id(m.group(1)), m.group(2))
    elif m := _MAP_FILE.match(rel):
        _check_map_file(m, data)
    elif rel == "map_library/terrains.json":
        maps.TerrainLibrary.model_validate_json(data)
    elif rel == "map_library/stamps.json":
        maps.StampLibrary.model_validate_json(data)
    elif rel == "map_library/pin_icons.json":
        maps.PinIconLibrary.model_validate_json(data)
    elif rel == "map_library/travel.json":
        _check_travel(data)
    elif m := _MAP_PICTURE.match(rel):
        paths.map_library_picture("w", m.group(1), m.group(2))  # the name rule only, as for card images
    elif m := _CHAPTER_TEXT.match(rel):
        text = ChapterText.model_validate_json(data)
        if text.plan_id != paths.check_id(m.group(1)) or text.chapter_id != paths.check_id(m.group(2)):
            raise ValueError("its plan or chapter isn't its folder and file name")
    elif m := _CHAPTER_HISTORY.match(rel):
        paths.check_id(m.group(1))
        paths.check_id(m.group(2))
        if not history.NAME.match(m.group(3)):
            raise ValueError("not a version's name")
        ChapterText.model_validate_json(data)
    elif m := _HISTORY.match(rel):
        # An earlier version (B4): its name, and the model of its kind.
        kind, item_id, name = m.groups()
        if not history.NAME.match(name) or (kind == "world") != (item_id == "world"):
            raise ValueError("not a version's name")
        paths.check_id(item_id)
        {"card": Card, "document": Document, "word": Word, "world": World}[kind].model_validate_json(data)
    else:
        raise ValueError("not a file the app keeps in a world")


def _check_travel(data: bytes) -> None:
    """travel.json against its model and the rules between its units and modes."""
    from app import map_library
    try:
        map_library.clean_travel(json.loads(data))
    except map_library.LibraryError as exc:
        raise ValueError("; ".join(exc.errors.values()))


def _check_map_file(m: re.Match, data: bytes) -> None:
    """overlays.json against its model; a region file by its name, its header, the
    layer its folder says, and every chunk (checksum, then inflating)."""
    paths.check_id(m.group(1))
    if m.group(2) == "overlays.json":
        try:
            maps.clean_overlays(json.loads(data))
        except maps.InvalidOverlays as error:
            raise ValueError("; ".join(f"{k}: {v}" for k, v in list(error.errors.items())[:3])) from None
        return
    if m.group(3) is not None:
        layer, name = "ground", m.group(3)
    else:
        layer, name = "political", m.group(5)
        paths.check_id(m.group(4))  # the keyframe
    match = paths.REGION_FILE.match(name)
    if not match or not all(0 <= int(n) < 64 for n in match.groups()):
        raise ValueError("not a region file name")
    try:
        region = map_format.read_region(data)
        if region.kind != {"ground": map_format.GROUND, "political": map_format.POLITICAL}[layer] or region.side != map_format.REGION_SIDE:
            raise map_format.FormatError(f"it isn't a {layer} region")
        if region.corrupt:
            raise map_format.FormatError(f"chunk {region.corrupt[0]} fails its checksum")
        for index, payload in region.chunks.items():
            try:
                map_format.unpack_chunk(payload)
            except map_format.FormatError:
                raise map_format.FormatError(f"chunk {index} isn't a valid block of cells") from None
    except map_format.FormatError as error:
        raise ValueError(str(error)) from None


def _map_ids(rels) -> int:
    return len({m.group(1) for r in rels if (m := _MAP_FILE.match(r))})


def _counts(files: dict[str, bytes]) -> dict:
    return {"cards": sum(1 for r in files if _CARD.match(r)), "documents": sum(1 for r in files if _DOC.match(r)),
            "words": sum(1 for r in files if _WORD.match(r)), "maps": _map_ids(files)}


def contents(name: str) -> dict:
    """The worlds a source holds, each beside the world of the same id now."""
    source = open_source(name)
    try:
        out = []
        for world_id in source.world_ids():
            entry = source.world_entry(world_id) if isinstance(source, ZipSource) else {}
            rels = source.files(world_id)
            counts = {"cards": sum(1 for r in rels if _CARD.match(r)), "documents": sum(1 for r in rels if _DOC.match(r)),
                      "words": sum(1 for r in rels if _WORD.match(r)), "maps": _map_ids(rels)}
            backup_name = entry.get("name") or _world_name(source, world_id)
            current = None
            live = paths.worlds_dir() / world_id
            if (live / "world.json").is_file():
                current = {"name": backups._counts(live)["name"], **{k: v for k, v in backups._counts(live).items() if k in ("cards", "documents", "words", "maps")},
                           "updated_at": (atomic.read_json(live / "world.json") or {}).get("updated_at", "")}
            out.append({"id": world_id, "name": backup_name, **counts, "consistent": entry.get("consistent", True), "current": current})
        return {"source": name, "label": source.label, "created": source.created, "worlds": out,
                "missing": source.manifest.get("missing", []) if isinstance(source, ZipSource) else []}
    finally:
        source.close()


def _world_name(source: Source, world_id: str) -> str:
    try:
        return str(json.loads(source.read(world_id, "world.json")).get("name") or world_id)
    except (RestoreError, OSError, ValueError):
        return world_id


# --- restoring worlds ---

@dataclass
class Choice:
    world: str
    mode: str          # "new" or "replace"
    confirm: str = ""  # the current world's name, typed, for "replace"


def _rename(src: Path, dst: Path) -> None:
    atomic._retrying(lambda: os.rename(src, dst))


def _reset_indexes() -> None:
    """Every in-memory view of the worlds forgets what it knew (after a swap)."""
    from app import appearances, map_index, mentions, search
    snapshot.reset()
    docsnapshot.reset()
    search.reset()
    mentions.reset()
    appearances.reset()
    map_index.reset()


def check_choices(source: Source, choices: list[Choice]) -> None:
    """The quick checks, answered before anything starts: the worlds are in the
    backup, and a world to be replaced exists and its name was typed exactly."""
    if not choices:
        raise RestoreError("Choose at least one world to restore.")
    available = set(source.world_ids())
    seen = set()
    for choice in choices:
        if choice.world not in available:
            raise RestoreError(f"The backup has no world {choice.world!r}.")
        if choice.world in seen:
            raise RestoreError("Choose each world once.")
        seen.add(choice.world)
        if choice.mode not in ("new", "replace"):
            raise RestoreError("Choose “as a new world” or “replace”.")
        if choice.mode == "replace":
            live = paths.worlds_dir() / paths.check_id(choice.world)
            if not (live / "world.json").is_file():
                raise RestoreError("There's no world of that id here to replace; restore it as a new world.")
            current_name = backups._counts(live)["name"]
            if choice.confirm != current_name:
                raise RestoreError(f"To replace “{current_name}”, type its name exactly.")


def restore(name: str, choices: list[Choice], progress=None) -> dict:
    """Restore worlds from a source. Runs under the backups lock (one data
    operation at a time). Returns the report; raises RestoreError when nothing
    could be started."""
    source = open_source(name)
    try:
        check_choices(source, choices)
        with backups._run:
            return _restore(source, choices, progress)
    finally:
        source.close()


def _restore(source: Source, choices: list[Choice], progress) -> dict:
    report: dict[str, Any] = {"source": source.name, "pre_restore": None, "worlds": []}
    replacing = {c.world for c in choices if c.mode == "replace"}
    if progress:
        progress("Taking a safety backup of every world first…")
    try:
        pre = backups.create("pre-restore", f"Before restoring from {source.label}")
    except backups.BackupError as error:
        raise RestoreError(f"Nothing was restored: the safety backup before it couldn't be made. {error}")
    report["pre_restore"] = pre["name"]
    lost = [m["path"] for m in pre["missing"] if m["path"].split("/")[1] in replacing]
    if lost:
        raise RestoreError("Nothing was replaced: the safety backup couldn't read " + ", ".join(lost[:5])
                           + ". Close whatever holds those files and try again.")
    job = restoring_dir() / f"job-{uuid.uuid4().hex[:12]}"
    job.mkdir(parents=True)
    try:
        for choice in choices:
            if progress:
                progress(f"Checking “{choice.world}” in the backup…")
            report["worlds"].append(_restore_world(source, choice, job))
    finally:
        shutil.rmtree(job, ignore_errors=True)
        if job.exists():
            log.warning("Couldn't clear the staging folder %s", job)
    return report


def _restore_world(source: Source, choice: Choice, job: Path) -> dict:
    result = {"source_world": choice.world, "mode": choice.mode, "ok": False, "problems": []}
    files, problems = check_world(source, choice.world)
    if problems:
        result["problems"] = problems
        result["name"] = _world_name(source, choice.world)
        return result
    world = World.model_validate_json(files["world.json"])
    staging = job / f"staged-{choice.world}"
    if choice.mode == "new":
        new_name = f"{world.name} (restored {_human(source.created)})"
        world_id = new_id(new_name)
        while (paths.worlds_dir() / world_id).exists():
            world_id = new_id(new_name)
        data = json.loads(files["world.json"])
        data.update(id=world_id, name=new_name, updated_at=utcnow())
        files["world.json"] = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    else:
        world_id = choice.world
    # Straight to disk: the staging folder isn't live (its rename is the swap).
    atomic.write_staged({staging / rel: data for rel, data in files.items()})
    live = paths.worlds_dir() / world_id
    if choice.mode == "new":
        try:
            _rename(staging, live)
        except OSError as error:
            result["problems"] = [f"Couldn't move the restored world into place ({error}); nothing changed."]
            result["name"] = world.name
            return result
    else:
        aside = job / f"replaced-{world_id}"
        _close(world_id)
        try:
            _rename(live, aside)
            try:
                _rename(staging, live)
            except OSError:
                _rename(aside, live)  # put the original back
                raise
        except OSError as error:
            result["problems"] = [f"Couldn't swap the world in ({error}); the world is as it was."]
            result["name"] = world.name
            return result
        finally:
            _open(world_id)
    changes.bump(live / "world.json")
    _reset_indexes()
    result.update(ok=True, world_id=world_id, name=json.loads(files["world.json"]).get("name", world_id), **_counts(files))
    return result


def recover_interrupted() -> list[str]:
    """At start: a replace that a crash stopped between its two renames left the
    original aside, with no live world. Put it back."""
    restored = []
    folder = restoring_dir()
    if not folder.is_dir():
        return restored
    for job in folder.glob("job-*"):
        for aside in job.glob("replaced-*"):
            world_id = aside.name[len("replaced-"):]
            live = paths.worlds_dir() / world_id
            if not live.exists():
                try:
                    _rename(aside, live)
                    restored.append(world_id)
                    log.warning("Put world %s back after an interrupted restore", world_id)
                except OSError as error:
                    log.error("World %s is still at %s after an interrupted restore: %s", world_id, aside, error)
    for upload in folder.glob("upload-*.zip"):
        if time.time() - upload.stat().st_mtime > 24 * 3600:
            upload.unlink(missing_ok=True)
    return restored


# --- jobs ---

@dataclass
class Job:
    id: str
    state: str = "running"   # running, done, failed
    step: str = ""
    report: dict | None = None
    error: str = ""

    def public(self) -> dict:
        return {"id": self.id, "state": self.state, "step": self.step, "report": self.report, "error": self.error}


_jobs: dict[str, Job] = {}


def start(name: str, choices: list[Choice]) -> Job:
    job = Job(id=uuid.uuid4().hex[:12], step="Waiting for any backup that's running…")
    _jobs[job.id] = job

    def run():
        def progress(step):
            job.step = step
        try:
            job.report = restore(name, choices, progress)
            job.state = "done"
            if _UPLOAD.match(name):
                forget_upload(name)
        except RestoreError as error:
            job.error, job.state = str(error), "failed"
        except Exception as error:  # reported, never silent
            log.exception("Restore failed")
            job.error, job.state = f"The restore failed: {error}", "failed"

    threading.Thread(target=run, name=f"restore-{job.id}", daemon=True).start()
    return job


def job(job_id: str) -> Job | None:
    return _jobs.get(job_id)


# --- recovering single items ---

_item_cache: dict[tuple[str, str], tuple[Any, list[dict]]] = {}


def items(name: str, world_id: str, target_world: str) -> list[dict]:
    """The cards, documents and words of one world in a source, with whether each
    still exists (by id) in the target world."""
    source = open_source(name)
    try:
        key = (name, world_id)
        stamp = source.created
        cached = _item_cache.get(key)
        if cached and cached[0] == stamp:
            found = cached[1]
        else:
            found = []
            languages = {}
            for rel in source.files(world_id):
                if m := _DOC.match(rel):
                    try:
                        doc = Document.model_validate_json(source.read(world_id, rel))
                    except (RestoreError, OSError, ValidationError, ValueError):
                        continue
                    if doc.kind == "language":
                        languages[doc.id] = doc.title
                    found.append({"kind": "document", "id": doc.id, "title": doc.title, "subtitle": doc.kind,
                                  "doc_kind": doc.kind, "updated_at": doc.updated_at})
            for rel in source.files(world_id):
                if m := _CARD.match(rel):
                    try:
                        card = Card.model_validate_json(source.read(world_id, rel))
                    except (RestoreError, OSError, ValidationError, ValueError):
                        continue
                    found.append({"kind": "card", "id": card.id, "title": card.title, "subtitle": card.type,
                                  "type": card.type, "updated_at": card.updated_at})
                elif m := _WORD.match(rel):
                    try:
                        word = Word.model_validate_json(source.read(world_id, rel))
                    except (RestoreError, OSError, ValidationError, ValueError):
                        continue
                    found.append({"kind": "word", "id": word.id, "title": word.spelling,
                                  "subtitle": languages.get(word.language_id, "a language"),
                                  "language_id": word.language_id, "updated_at": word.updated_at})
            _item_cache[key] = (stamp, found)
        out = []
        for item in found:
            out.append({**item, "exists": _exists(target_world, item)})
        return out
    finally:
        source.close()


def _exists(world_id: str, item: dict) -> bool:
    if item["kind"] == "card":
        return paths.card_file(world_id, item["id"]).is_file()
    if item["kind"] == "document":
        return paths.document_file(world_id, item["id"]).is_file()
    return paths.word_file(world_id, item["language_id"], item["id"]).is_file()


def item(name: str, world_id: str, kind: str, item_id: str) -> dict:
    """One item from a source, read-only, as stored (checksums and model checked)."""
    source = open_source(name)
    try:
        rel = _item_rel(source, world_id, kind, item_id)
        data = source.read(world_id, rel)
        _check_file(rel, data)
        return {"kind": kind, "item": json.loads(data)}
    except (ValidationError, ValueError) as error:
        raise RestoreError(f"That item in the backup doesn't fit the app's format ({_short(error)}).")
    finally:
        source.close()


def _item_rel(source: Source, world_id: str, kind: str, item_id: str) -> str:
    paths.check_id(item_id)
    if kind == "card":
        rel = f"cards/{item_id}.json"
    elif kind == "document":
        rel = f"documents/{item_id}.json"
    elif kind == "word":
        rel = next((r for r in source.files(world_id) if (m := _WORD.match(r)) and m.group(2) == item_id), "")
    else:
        raise RestoreError("Choose a card, a document or a word.")
    if rel not in source.files(world_id):
        raise SourceNotFound("That item isn't in the backup.")
    return rel


def recover(name: str, world_id: str, kind: str, item_id: str, target: str, mode: str) -> dict:
    """Put one item back into `target`: as a copy, or with its original id when that
    id is free. Returns {kind, id, title, notes} (notes: what was left out)."""
    from app.storage import cards as card_store, docs as doc_store, lexicon as word_store, worlds as world_store
    if mode not in ("copy", "original"):
        raise RestoreError("Choose “restore as copy” or “restore with its original id”.")
    target_world = world_store.get_world(target)
    source = open_source(name)
    try:
        rel = _item_rel(source, world_id, kind, item_id)
        data = source.read(world_id, rel)
        _check_file(rel, data)
        notes: list[str] = ["References to it from other items aren't put back; add them again where you need them."]
        folders = {f.id for f in target_world.folders}
        if kind == "card":
            card = Card.model_validate_json(data)
            if card.type not in {t.id for t in target_world.card_types}:
                notes.append("Its card type isn't in this world; choose another type for it.")
            return _recover_card(source, world_id, card, target, mode, folders, notes, card_store)
        if kind == "document":
            doc = Document.model_validate_json(data)
            if doc.kind == "language":
                return _recover_language(source, world_id, doc, target, mode, folders, notes, doc_store, word_store, world_store)
            if doc.kind == "map":
                return _recover_map(source, world_id, doc, target, mode, folders, notes, doc_store, world_store)
            return _recover_doc(doc, target, mode, folders, notes, doc_store, world_store)
        word = Word.model_validate_json(data)
        return _recover_word(word, target, mode, notes, word_store)
    except (ValidationError, ValueError) as error:
        raise RestoreError(f"That item in the backup doesn't fit the app's format ({_short(error)}).")
    finally:
        source.close()


def _restored_title(title: str) -> str:
    return f"Restored: {title}"


def _recover_card(source, world_id, card: Card, target, mode, folders, notes, card_store) -> dict:
    old_id = card.id
    if mode == "original":
        if paths.card_file(target, card.id).exists():
            raise RestoreError("A card with that id is in this world now; restore it as a copy.")
    else:
        card.id = new_id(card.title)
        while paths.card_file(target, card.id).exists():
            card.id = new_id(card.title)
        card.title = _restored_title(card.title)
    existing = {p.stem for p in paths.cards_dir(target).glob("*.json")} if paths.cards_dir(target).is_dir() else set()
    kept = [link for link in card.links if link.target_card_id in existing]
    if len(kept) != len(card.links):
        notes.append(f"{len(card.links) - len(kept)} of its links pointed to cards that aren't in this world and were left out.")
    card.links = kept
    if card.folder_id and card.folder_id not in folders:
        notes.append("Its folder isn't in this world, so it's at the top level.")
        card.folder_id = ""
    for rel in source.files(world_id):
        m = _IMAGE.match(rel)
        if m and m.group(1) == old_id:
            atomic.write_bytes(paths.image_file(target, card.id, m.group(2)), source.read(world_id, rel))
    card.revision = 0
    card.created_at = utcnow()
    with card_store.card_lock(target, card.id):
        card_store.save_card(target, card)
    _touch(target)
    return {"kind": "card", "id": card.id, "title": card.title, "notes": notes}


def _recover_doc(doc: Document, target, mode, folders, notes, doc_store, world_store) -> dict:
    if mode == "original":
        if paths.document_file(target, doc.id).exists():
            raise RestoreError("A document with that id is in this world now; restore it as a copy.")
    else:
        doc.id = new_id(doc.title)
        while paths.document_file(target, doc.id).exists():
            doc.id = new_id(doc.title)
        doc.title = _restored_title(doc.title)
    if doc.folder_id and doc.folder_id not in folders:
        notes.append("Its folder isn't in this world, so it's at the top level.")
        doc.folder_id = ""
    doc.revision = 0
    doc.created_at = utcnow()
    with doc_store.doc_lock(target, doc.id):
        doc_store.save_doc(target, doc)
    world_store.touch(target)
    return {"kind": "document", "doc_kind": doc.kind, "id": doc.id, "title": doc.title, "notes": notes}


def _recover_language(source, world_id, doc: Document, target, mode, folders, notes, doc_store, word_store, world_store) -> dict:
    old_id = doc.id
    words = [Word.model_validate_json(source.read(world_id, r)) for r in source.files(world_id)
             if (m := _WORD.match(r)) and m.group(1) == old_id]
    taken = {w.id for w in word_store.all_words(target)}
    if mode == "original":
        if paths.document_file(target, doc.id).exists():
            raise RestoreError("A language with that id is in this world now; restore it as a copy.")
        clash = [w.spelling for w in words if w.id in taken]
        if clash:
            raise RestoreError("Some of its words' ids are in use in this world now; restore it as a copy.")
        mapping = {w.id: w.id for w in words}
    else:
        doc.id = new_id(doc.title)
        while paths.document_file(target, doc.id).exists() or paths.language_dir(target, doc.id).exists():
            doc.id = new_id(doc.title)
        doc.title = _restored_title(doc.title)
        mapping = {}
        for w in words:
            fresh = new_word_id(w.spelling)
            while fresh in taken or fresh in mapping.values():
                fresh = new_word_id(w.spelling)
            mapping[w.id] = fresh
    if doc.folder_id and doc.folder_id not in folders:
        notes.append("Its folder isn't in this world, so it's at the top level.")
        doc.folder_id = ""
    dropped = 0
    for rel in source.files(world_id):
        m = _LANG_FILE.match(rel)
        if m and m.group(1) == old_id:
            atomic.write_bytes(paths.language_file(target, doc.id, m.group(2)), source.read(world_id, rel))
    for w in words:
        kept = [r for r in w.relations if r.target_word_id in mapping]
        dropped += len(w.relations) - len(kept)
        for r in kept:
            r.target_word_id = mapping[r.target_word_id]
        w.relations = kept
        w.id, w.language_id = mapping[w.id], doc.id
        w.revision = 0
        word_store.save_word(target, w)
    if dropped:
        notes.append(f"{dropped} links from its words to words in other languages were left out.")
    doc.revision = 0
    doc.created_at = utcnow()
    with doc_store.doc_lock(target, doc.id):
        doc_store.save_doc(target, doc)
    world_store.touch(target)
    notes.append(f"With its {len(words)} words.")
    return {"kind": "document", "doc_kind": doc.kind, "id": doc.id, "title": doc.title, "notes": notes}


def _recover_map(source, world_id, doc: Document, target, mode, folders, notes, doc_store, world_store) -> dict:
    """The map with its folder (painted cells and overlays), a file at a time: a
    full map is thousands of region files, none held longer than its own write."""
    old_id = doc.id
    prefix = f"maps/{old_id}/"
    rels = [r for r in source.files(world_id) if r.startswith(prefix) and _MAP_FILE.match(r)]
    if mode == "original":
        if paths.document_file(target, doc.id).exists() or paths.map_dir(target, doc.id).exists():
            raise RestoreError("A map with that id is in this world now; restore it as a copy.")
    else:
        doc.id = new_id(doc.title)
        while paths.document_file(target, doc.id).exists() or paths.map_dir(target, doc.id).exists():
            doc.id = new_id(doc.title)
        doc.title = _restored_title(doc.title)
    if doc.folder_id and doc.folder_id not in folders:
        notes.append("Its folder isn't in this world, so it's at the top level.")
        doc.folder_id = ""
    for rel in rels:
        data = source.read(world_id, rel)
        _check_file(rel, data)
        atomic.write_bytes(paths.map_dir(target, doc.id) / rel[len(prefix):], data)
    doc.revision = 0
    doc.created_at = utcnow()
    with doc_store.doc_lock(target, doc.id):
        doc_store.save_doc(target, doc)
    world_store.touch(target)
    notes.append(f"With its {len(rels)} files of painted cells and overlays.")
    notes.append("Its parent map and the maps its pins lead to are as they were; they aren't re-created.")
    return {"kind": "document", "doc_kind": doc.kind, "id": doc.id, "title": doc.title, "notes": notes}


def _recover_word(word: Word, target, mode, notes, word_store) -> dict:
    if not paths.document_file(target, word.language_id).is_file():
        raise RestoreError("Its language isn't in this world now. Restore the language (from the documents) first.")
    if mode == "original":
        if word.id in {w.id for w in word_store.all_words(target)}:
            raise RestoreError("A word with that id is in this world now; restore it as a copy.")
    else:
        taken = {w.id for w in word_store.all_words(target)}
        word.id = new_word_id(word.spelling)
        while word.id in taken:
            word.id = new_word_id(word.spelling)
        word.spelling = _restored_title(word.spelling)
    if word.relations:
        notes.append(f"Its {len(word.relations)} links to other words were left out.")
        word.relations = []
    word.revision = 0
    word.created_at = utcnow()
    with word_store.word_lock(target, word.id):
        word_store.save_word(target, word)
    return {"kind": "word", "id": word.id, "title": word.spelling, "language_id": word.language_id, "notes": notes}


def _touch(world_id: str) -> None:
    from app.storage import worlds as world_store
    world_store.touch(world_id)


def reset() -> None:
    """Forget jobs and caches (tests)."""
    _jobs.clear()
    _item_cache.clear()
    with _gate:
        _closed.clear()
        _busy.clear()
