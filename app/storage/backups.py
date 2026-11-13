"""Backups: one verified zip holding every world.

A backup is `data/backups/backup-<date>-<time>-<kind>.zip` (beside the data
folder, like the migration's folder copies), holding `worlds/<world id>/…` and a
`manifest.json`: the app version, when, which kind, an optional label, each
world's counts, and every file's size and SHA-256.

Safety rules, in the order a backup meets them:
- **What's copied:** every file of every world, except `.tmp` files, a map's
  resize leftovers (`maps/<id>.resize`, `maps/<id>.old`, `maps/<id>/resize.json`),
  a world's `trash/` (never live data), symlinks and junctions, and the backups folder and
  the second location wherever they are (even inside the data folder).
- **A consistent copy:** each file is read under its reading turn (atomic.py), so
  no half-written save is copied. A world is copied again (up to TRIES times) if
  the app wrote to it, or any of its files changed, while it was being read;
  after that the backup is marked "taken during edits" and says which worlds.
- **Nothing skipped silently:** a file that can't be read in time (OneDrive or a
  virus scanner holding it past the writer's retry) is named in the manifest, and
  the backup is marked "incomplete".
- **Verified before it counts:** the zip is written to a temp file, read back,
  and every file's checksum compared with the manifest. Only then is it renamed
  into place; a zip that fails is deleted and the error reported.
- **Kept:** automatic backups follow the retention policy (`prune`). Manual,
  pre-restore and pre-migration backups are never deleted automatically, and the
  migration's old folder copies (`worlds-<stamp>/`) are listed read-only.
- **A second location** (optional, `data/settings.json`) gets a copy of each new
  backup; a copy that fails is a warning, not a failed backup. Nothing there is
  ever deleted by the app.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from app import __version__
from app.storage import atomic, changes, paths

log = logging.getLogger("worldbuilder.backups")

FORMAT = 1
KINDS = ("automatic", "manual", "pre-restore", "pre-migration")
PROTECTED = ("manual", "pre-restore", "pre-migration")  # never deleted automatically
TRIES = 3                      # copies of a world before "taken during edits"
AUTO_EVERY = 6 * 3600          # s between automatic checks while the app runs
KEEP_ALL = timedelta(days=3)   # every automatic backup this recent is kept,
KEEP_DAILY = timedelta(days=30)   # then the newest of each day,
KEEP_WEEKLY = timedelta(days=183)  # then the newest of each week; older ones go
MAX_LABEL = 80
WORLD_SKIP = {"trash"}         # folders at a world's top level that are never copied
RESIZE_FOLDERS = (".resize", ".old")   # beside a map's folder, while a resize runs (storage/maps.py)
RESIZE_MARKER = "resize.json"          # inside a map's folder, the same
STORED = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ttf", ".otf", ".woff", ".woff2", ".bin"}  # already compressed (.bin: map regions)

_NAME = re.compile(r"^backup-(\d{8})-(\d{6})(?:-(\d+))?-(automatic|manual|pre-restore|pre-migration)\.zip$")
_FOLDER = re.compile(r"^worlds-(\d{8})-(\d{6})$")


class BackupError(Exception):
    status = 422


class BackupNotFound(BackupError):
    status = 404


class BackupRefused(BackupError):
    status = 409


# --- where things are ---

def backups_dir() -> Path:
    return paths.worlds_dir().parent / "backups"


def settings_file() -> Path:
    return paths.worlds_dir().parent / "settings.json"


def read_settings() -> dict:
    try:
        data = atomic.read_json(settings_file())
    except (OSError, ValueError):
        data = None
    return data if isinstance(data, dict) else {}


def second_location() -> Path | None:
    raw = read_settings().get("second_location") or ""
    return Path(raw) if raw else None


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def check_location(raw: str) -> tuple[Path | None, str]:
    """The second location as a path, or the reason it can't be used."""
    raw = (raw or "").strip()
    if not raw:
        return None, ""
    path = Path(raw)
    if not path.is_absolute():
        return None, "Give the full path of a folder, starting with a drive letter."
    if not path.exists():
        return None, "That folder doesn't exist."
    if not path.is_dir():
        return None, "That's a file, not a folder."
    if _inside(path, paths.worlds_dir()):
        return None, "Choose a folder outside the worlds folder."
    if _inside(path, backups_dir()):
        return None, "That's the backups folder itself. Choose a folder somewhere else, ideally outside OneDrive."
    probe = path / f".worldbuilder-write-check-{uuid.uuid4().hex[:8]}.tmp"
    try:
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return None, "The app can't write to that folder."
    return path, ""


def set_location(raw: str) -> Path | None:
    path, error = check_location(raw)
    if error:
        raise BackupError(error)
    settings = read_settings()
    settings["second_location"] = str(path) if path else ""
    atomic.write_json(settings_file(), settings)
    return path


# --- what's copied ---

def _key(path) -> str:
    """A path as compared here: absolute and case-folded, without asking the disk."""
    return os.path.normcase(os.path.abspath(path))


def _excluded() -> list[str]:
    """The backups folder and the second location, worked out once per backup:
    as given and as resolved (a link or a differently spelled path), each ending
    with a separator so that a folder never matches a sibling that shares its
    name's start."""
    folders = [backups_dir()]
    location = second_location()
    if location:
        folders.append(location)
    out: set[str] = set()
    for folder in folders:
        out.add(_key(folder))
        try:
            out.add(_key(folder.resolve()))
        except OSError:
            pass
    return sorted(form.rstrip("\\/") + os.sep for form in out)


def _is_excluded(key: str, excluded: list[str]) -> bool:
    key = key.rstrip("\\/") + os.sep
    return any(key.startswith(folder) for folder in excluded)


def _is_link(entry) -> bool:
    return entry.is_symlink() or bool(getattr(entry, "is_junction", lambda: False)())


@dataclass(frozen=True)
class _Entry:
    path: str       # absolute
    rel: str        # relative to the world, with "/"
    size: int
    mtime_ns: int


def _scan(world_dir: Path, excluded: list[str] | None = None) -> list[_Entry]:
    """Every file a backup copies from one world, in a stable order, with its size
    and time. os.scandir carries both on Windows, so a whole world is listed with
    one call per folder, not several per file."""
    excluded = _excluded() if excluded is None else excluded
    found: list[_Entry] = []

    def walk(folder: str, rel: str) -> None:
        try:
            with os.scandir(folder) as listing:
                entries = sorted(listing, key=lambda e: e.name)
        except FileNotFoundError:
            return  # removed while being listed
        for entry in entries:
            if _is_link(entry):
                continue
            if entry.is_dir(follow_symlinks=False):
                if (not rel and entry.name in WORLD_SKIP) or _is_excluded(_key(entry.path), excluded):
                    continue
                if rel == "maps/" and entry.name.endswith(RESIZE_FOLDERS):
                    continue  # a resize's working copy: the map's own folder is the real one
                walk(entry.path, f"{rel}{entry.name}/")
            elif entry.is_file(follow_symlinks=False) and not entry.name.endswith(".tmp"):
                if entry.name == RESIZE_MARKER and rel.startswith("maps/") and rel.count("/") == 2:
                    continue
                try:
                    stat = entry.stat(follow_symlinks=False)
                except OSError:
                    continue  # removed since it was listed
                found.append(_Entry(entry.path, f"{rel}{entry.name}", stat.st_size, stat.st_mtime_ns))

    walk(str(world_dir), "")
    return found


def world_files(world_dir: Path, excluded: list[str] | None = None) -> list[Path]:
    """Every file a backup copies from one world, in a stable order."""
    return [Path(e.path) for e in _scan(world_dir, excluded)]


def world_dirs(excluded: list[str] | None = None) -> list[Path]:
    root = paths.worlds_dir()
    if not root.is_dir():
        return []
    excluded = _excluded() if excluded is None else excluded
    with os.scandir(root) as listing:
        return sorted(Path(e.path) for e in listing
                      if e.is_dir(follow_symlinks=False) and not _is_link(e) and not _is_excluded(_key(e.path), excluded))


def _fingerprint(entries: list[_Entry]) -> str:
    """Changes when any file is added, removed or rewritten (size or time)."""
    digest = hashlib.sha256()
    for e in entries:
        digest.update(f"{e.rel}\0{e.size}\0{e.mtime_ns}\n".encode())
    return digest.hexdigest()


def fingerprints() -> dict[str, str]:
    excluded = _excluded()
    return {d.name: _fingerprint(_scan(d, excluded)) for d in world_dirs(excluded)}


def _counts(world_dir: Path) -> dict:
    def jsons(folder: Path) -> int:
        return sum(1 for p in folder.glob("*.json")) if folder.is_dir() else 0
    maps_dir = world_dir / "maps"
    # A map has a folder once something is painted or placed; a resize's leftovers
    # (`<id>.resize`, `<id>.old`) aren't maps. Counting folders reads no document.
    maps = sum(1 for p in maps_dir.iterdir() if p.is_dir() and not p.name.endswith(RESIZE_FOLDERS)) if maps_dir.is_dir() else 0
    words = sum(jsons(lang / "words") for lang in (world_dir / "languages").glob("*")) if (world_dir / "languages").is_dir() else 0
    name = world_dir.name
    try:
        data = json.loads((world_dir / "world.json").read_text(encoding="utf-8"))
        name = str(data.get("name") or name)
    except (OSError, ValueError):
        pass
    return {"id": world_dir.name, "name": name, "cards": jsons(world_dir / "cards"),
            "documents": jsons(world_dir / "documents"), "words": words, "maps": maps}


# --- copying one world consistently ---

@dataclass
class _Copy:
    files: list[tuple[str, bytes, str, float]] = field(default_factory=list)  # (relative path, data, sha256, mtime)
    missing: list[dict] = field(default_factory=list)
    consistent: bool = True
    tries: int = 0
    fingerprint: str = ""


def _copy_world(world_dir: Path, progress=None, listed: list[_Entry] | None = None,
                excluded: list[str] | None = None) -> _Copy:
    """One world, read until a whole pass saw no change. `listed` is a listing
    already made (the first pass uses it): if anything changed since, the
    fingerprints differ and the world is simply read again."""
    world = world_dir.name
    excluded = _excluded() if excluded is None else excluded
    copy = _Copy()
    for attempt in range(1, TRIES + 1):
        copy = _Copy(tries=attempt)
        generation = changes.generation(world)
        if listed is None or attempt > 1:
            listed = _scan(world_dir, excluded)
        before = _fingerprint(listed)
        vanished = False
        for entry in listed:
            try:
                data = atomic.read_bytes(entry.path)
            except FileNotFoundError:
                vanished = True  # removed while being copied: try the world again
                continue
            except OSError as error:
                copy.missing.append({"path": f"worlds/{world}/{entry.rel}", "error": _reason(error)})
                continue
            copy.files.append((entry.rel, data, hashlib.sha256(data).hexdigest(), entry.mtime_ns / 1e9))
            if progress:
                progress(1)
        copy.fingerprint = _fingerprint(_scan(world_dir, excluded))
        copy.consistent = not vanished and generation == changes.generation(world) and before == copy.fingerprint
        if copy.consistent:
            return copy
        log.info("World %s changed while it was copied (try %d of %d)", world, attempt, TRIES)
    return copy


def _reason(error: OSError) -> str:
    if isinstance(error, PermissionError):
        return "Locked by another program (OneDrive or a virus scanner?) and couldn't be read in time."
    return f"Couldn't be read: {error.strerror or error}"


# --- the zip ---

def _new_name(kind: str, when: datetime) -> str:
    stem = f"backup-{when:%Y%m%d-%H%M%S}"
    folder = backups_dir()
    name, n = f"{stem}-{kind}.zip", 1
    while (folder / name).exists():
        n += 1
        name = f"{stem}-{n}-{kind}.zip"
    return name


def _zip_time(mtime: float) -> tuple:
    stamp = datetime.fromtimestamp(max(mtime, 315532800))  # zip can't hold dates before 1980
    return stamp.timetuple()[:6]


def create(kind: str = "manual", label: str = "", progress=None) -> dict:
    """Make, verify and keep one backup of every world; return its record.
    Raises BackupError when it can't be made or doesn't verify."""
    if kind not in KINDS:
        raise BackupError(f"Unknown kind of backup: {kind}")
    label = " ".join((label or "").split())[:MAX_LABEL]
    folder = backups_dir()
    folder.mkdir(parents=True, exist_ok=True)
    when = datetime.now().astimezone()
    name = _new_name(kind, when)
    excluded = _excluded()
    dirs = world_dirs(excluded)
    listings = {d: _scan(d, excluded) for d in dirs}
    total = sum(len(entries) for entries in listings.values())
    done = [0]

    def step(n):
        done[0] += n
        if progress:
            progress(done[0], total)

    manifest = {
        "format": FORMAT, "app": "Worldbuilder", "app_version": __version__,
        "created": when.isoformat(timespec="seconds"), "kind": kind, "label": label,
        "worlds": [], "files": [], "missing": [], "fingerprints": {},
    }
    tmp = folder / f"{name}.{uuid.uuid4().hex[:12]}.tmp"
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for world_dir in dirs:
                copy = _copy_world(world_dir, step, listings[world_dir], excluded)
                for rel, data, digest, mtime in copy.files:
                    arc = f"worlds/{world_dir.name}/{rel}"
                    info = zipfile.ZipInfo(arc, date_time=_zip_time(mtime))
                    info.compress_type = zipfile.ZIP_STORED if Path(rel).suffix.lower() in STORED else zipfile.ZIP_DEFLATED
                    archive.writestr(info, data)
                    manifest["files"].append({"path": arc, "size": len(data), "sha256": digest})
                counts = _counts(world_dir)
                counts.update({"files": len(copy.files), "bytes": sum(len(f[1]) for f in copy.files),
                               "consistent": copy.consistent, "tries": copy.tries})
                manifest["worlds"].append(counts)
                manifest["missing"].extend(copy.missing)
                manifest["fingerprints"][world_dir.name] = copy.fingerprint
            manifest["status"] = _status(manifest)
            archive.writestr("manifest.json", json.dumps(manifest, indent=1, ensure_ascii=False))
        with open(tmp, "rb+") as handle:
            os.fsync(handle.fileno())
        problems = verify_file(tmp)
        if problems:
            raise BackupError("The backup didn't verify, so it wasn't kept: " + "; ".join(problems[:5]))
        atomic._retrying(lambda: os.replace(tmp, folder / name))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    record = _record(folder / name)
    record["verified_now"] = True
    _copy_to_second(folder / name, record)
    return record


def _status(manifest: dict) -> str:
    if manifest.get("missing"):
        return "incomplete"
    if any(not w.get("consistent", True) for w in manifest.get("worlds", [])):
        return "taken during edits"
    return "verified"


def verify_file(path: Path) -> list[str]:
    """Problems found reading the zip back: every file listed must be there, and
    nothing else, with its size and checksum. [] means it's sound."""
    problems: list[str] = []
    try:
        with zipfile.ZipFile(path) as archive:
            try:
                manifest = json.loads(archive.read("manifest.json"))
            except KeyError:
                return ["manifest.json is missing"]
            except ValueError:
                return ["manifest.json can't be read"]
            listed = {f["path"]: f for f in manifest.get("files", [])}
            present = {i.filename for i in archive.infolist() if not i.is_dir()} - {"manifest.json"}
            for missing in sorted(set(listed) - present):
                problems.append(f"{missing} is listed but not in the zip")
            for extra in sorted(present - set(listed)):
                problems.append(f"{extra} is in the zip but not listed")
            for arc in sorted(set(listed) & present):
                try:
                    data = archive.read(arc)
                except (zipfile.BadZipFile, OSError, RuntimeError) as error:
                    problems.append(f"{arc} can't be read ({error})")
                    continue
                if len(data) != listed[arc].get("size") or hashlib.sha256(data).hexdigest() != listed[arc].get("sha256"):
                    problems.append(f"{arc} doesn't match its checksum")
    except (zipfile.BadZipFile, OSError) as error:
        return [f"The zip can't be opened ({error})"]
    return problems


# --- the list ---

_manifests: dict[str, tuple[tuple[int, int], dict | None]] = {}
_folders: dict[str, tuple[int, dict]] = {}
_verified: dict[str, dict] = {}       # name -> the last Verify result, while the app runs
_copy_warnings: dict[str, str] = {}   # name -> why the copy to the second location failed
_lock = threading.Lock()


def _when(date: str, clock: str) -> datetime:
    return datetime.strptime(date + clock, "%Y%m%d%H%M%S").astimezone()


def _record(path: Path) -> dict:
    match = _NAME.match(path.name)
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _manifests.get(path.name)
    if cached and cached[0] == stamp:
        manifest = cached[1]
    else:
        try:
            with zipfile.ZipFile(path) as archive:
                manifest = json.loads(archive.read("manifest.json"))
        except (zipfile.BadZipFile, KeyError, ValueError, OSError):
            manifest = None
        _manifests[path.name] = (stamp, manifest)
    kind = match.group(4)
    record = {
        "name": path.name, "kind": kind, "size": stat.st_size, "folder": False,
        "created": (manifest or {}).get("created") or _when(match.group(1), match.group(2)).isoformat(timespec="seconds"),
        "label": (manifest or {}).get("label", ""),
        "status": (manifest or {}).get("status") or "damaged",
        "worlds": [{k: w.get(k) for k in ("id", "name", "cards", "documents", "words", "maps", "consistent")}
                   for w in (manifest or {}).get("worlds", [])],
        "missing": (manifest or {}).get("missing", []),
        "app_version": (manifest or {}).get("app_version", ""),
        "deletable": kind == "manual",
        "verify": _verified.get(path.name),
        "copy_warning": _copy_warnings.get(path.name, ""),
    }
    if manifest is None:
        record["problem"] = "This file isn't a readable backup (no manifest)."
    return record


def _folder_record(path: Path) -> dict:
    """A pre-migration folder copy, listed read-only."""
    match = _FOLDER.match(path.name)
    stamp = path.stat().st_mtime_ns
    cached = _folders.get(path.name)
    if not cached or cached[0] != stamp:
        worlds, size = [], 0
        for world_dir in sorted(p for p in path.iterdir() if p.is_dir()):
            worlds.append(_counts(world_dir))
            size += sum(f.stat().st_size for f in world_dir.rglob("*") if f.is_file())
        cached = (stamp, {"worlds": worlds, "size": size})
        _folders[path.name] = cached
    return {
        "name": path.name, "kind": "pre-migration", "folder": True, "size": cached[1]["size"],
        "created": _when(match.group(1), match.group(2)).isoformat(timespec="seconds"),
        "label": "Folder copy made before a migration", "status": "folder copy",
        "worlds": cached[1]["worlds"], "missing": [], "app_version": "", "deletable": False,
        "verify": None, "copy_warning": "",
    }


def list_backups() -> list[dict]:
    folder = backups_dir()
    if not folder.is_dir():
        return []
    records = []
    with _lock:
        for path in folder.iterdir():
            if path.is_file() and _NAME.match(path.name):
                records.append(_record(path))
            elif path.is_dir() and _FOLDER.match(path.name):
                records.append(_folder_record(path))
    records.sort(key=lambda r: r["created"], reverse=True)
    return records


def backup_path(name: str) -> Path:
    """A backup zip by name: only names this app generates, so nothing outside the
    backups folder can be reached."""
    if not _NAME.match(name or ""):
        raise BackupNotFound("Unknown backup.")
    path = backups_dir() / name
    if not path.is_file():
        raise BackupNotFound("That backup no longer exists.")
    return path


def verify(name: str) -> dict:
    path = backup_path(name)
    problems = verify_file(path)
    result = {"ok": not problems, "problems": problems, "checked": datetime.now().astimezone().isoformat(timespec="seconds")}
    _verified[name] = result
    return result


def delete(name: str) -> None:
    path = backup_path(name)
    if _NAME.match(name).group(4) != "manual":
        raise BackupRefused("Only manual backups can be deleted here. Automatic ones are cleared by the keeping policy; pre-restore and pre-migration ones are kept.")
    atomic._retrying(path.unlink)
    _manifests.pop(name, None)
    _verified.pop(name, None)


# --- the second location ---

def _copy_to_second(path: Path, record: dict) -> None:
    location = second_location()
    if not location:
        return
    _, error = check_location(str(location))
    try:
        if error:
            raise OSError(error)
        tmp = location / f"{path.name}.{uuid.uuid4().hex[:12]}.tmp"
        try:
            shutil.copyfile(path, tmp)
            if _file_sha(tmp) != _file_sha(path):
                raise OSError("the copy doesn't match the original")
            atomic._retrying(lambda: os.replace(tmp, location / path.name))
        finally:
            tmp.unlink(missing_ok=True)
        _copy_warnings.pop(path.name, None)
    except OSError as failure:
        message = f"The backup is fine, but copying it to {location} failed: {getattr(failure, 'strerror', None) or failure}"
        _copy_warnings[path.name] = message
        record["copy_warning"] = message
        log.warning(message)


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# --- keeping ---

def to_prune(records: list[dict], now: datetime) -> list[str]:
    """Automatic backups the policy no longer keeps: every one from the last 3
    days, then the newest of each day for 30 days, then the newest of each week
    for 6 months; older ones go. A bucket prefers a sound backup over an
    incomplete or damaged one. Other kinds are never returned."""
    autos = [r for r in records if r["kind"] == "automatic" and not r.get("folder")]
    keep: set[str] = set()
    buckets: dict[tuple, list[dict]] = {}
    for r in autos:
        created = datetime.fromisoformat(r["created"])
        age = now - created
        if age <= KEEP_ALL:
            keep.add(r["name"])
        elif age <= KEEP_DAILY:
            buckets.setdefault(("day", created.date()), []).append(r)
        elif age <= KEEP_WEEKLY:
            iso = created.isocalendar()
            buckets.setdefault(("week", iso[0], iso[1]), []).append(r)
    for members in buckets.values():
        best = max(members, key=lambda r: (r["status"] in ("verified", "taken during edits"), r["created"]))
        keep.add(best["name"])
    return sorted(r["name"] for r in autos if r["name"] not in keep)


def prune(now: datetime | None = None) -> list[str]:
    now = now or datetime.now().astimezone()
    gone = []
    for name in to_prune(list_backups(), now):
        try:
            atomic._retrying((backups_dir() / name).unlink)
            _manifests.pop(name, None)
            gone.append(name)
        except OSError as error:
            log.warning("Couldn't remove old automatic backup %s: %s", name, error)
    if gone:
        log.info("Removed %d old automatic backup(s) under the keeping policy", len(gone))
    return gone


# --- jobs: one backup at a time, off the request threads ---

@dataclass
class Job:
    id: str
    kind: str
    label: str
    state: str = "queued"       # queued, running, done, failed
    done: int = 0
    total: int = 0
    record: dict | None = None
    error: str = ""
    started: str = ""
    finished: str = ""

    def public(self) -> dict:
        return {"id": self.id, "kind": self.kind, "label": self.label, "state": self.state, "done": self.done,
                "total": self.total, "record": self.record, "error": self.error, "started": self.started,
                "finished": self.finished}


_jobs: dict[str, Job] = {}
_run = threading.Lock()       # one backup at a time
_jobs_guard = threading.Lock()


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _run_job(job: Job) -> None:
    with _run:
        job.state, job.started = "running", _now()

        def progress(done, total):
            job.done, job.total = done, total

        try:
            job.record = create(job.kind, job.label, progress)
            job.state = "done"
            if job.kind == "automatic":
                auto_state.update(last=job.record["created"], failure="", checked=_now())
                prune()
        except Exception as error:  # reported, never silent
            job.error = str(error) if isinstance(error, BackupError) else f"The backup failed: {error}"
            job.state = "failed"
            log.exception("Backup failed")
            if job.kind == "automatic":
                auto_state.update(failure=job.error, checked=_now())
        finally:
            job.finished = _now()


def start(kind: str = "manual", label: str = "") -> tuple[Job, bool]:
    """Start a backup in the background. A manual one asked for while another is
    waiting or running joins it (returns it, and True)."""
    with _jobs_guard:
        if kind == "manual":
            for job in _jobs.values():
                if job.kind == "manual" and job.state in ("queued", "running"):
                    return job, True
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, label=" ".join((label or "").split())[:MAX_LABEL])
        _jobs[job.id] = job
    threading.Thread(target=_run_job, args=(job,), name=f"backup-{job.id}", daemon=True).start()
    return job, False


def job(job_id: str) -> Job | None:
    return _jobs.get(job_id)


def active_jobs() -> list[dict]:
    return [j.public() for j in _jobs.values() if j.state in ("queued", "running")]


# --- automatic backups ---

auto_state: dict = {"last": "", "failure": "", "checked": "", "skipped": "", "enabled": False}
_stop = threading.Event()


def changed_since_last_automatic() -> bool:
    """True unless the newest sound automatic backup matches every world now."""
    for record in list_backups():
        if record["kind"] != "automatic" or record["status"] not in ("verified", "taken during edits"):
            continue
        try:
            with zipfile.ZipFile(backups_dir() / record["name"]) as archive:
                saved = json.loads(archive.read("manifest.json")).get("fingerprints", {})
        except (zipfile.BadZipFile, KeyError, ValueError, OSError):
            continue
        return saved != fingerprints()
    return True


def run_automatic() -> Job | None:
    """One automatic backup if anything changed since the last one; None if not."""
    if not changed_since_last_automatic():
        auto_state.update(skipped="Nothing changed since the last automatic backup.", checked=_now())
        prune()
        return None
    auto_state["skipped"] = ""
    started, _ = start("automatic")
    return started


def note_failure(message: str) -> None:
    """A backup made outside a job (the migration's) failed: show it in the dialog."""
    auto_state.update(failure=message, checked=_now())


def _loop() -> None:
    while not _stop.is_set():
        try:
            from app.storage import trash  # the trash's 60 days are kept on the same schedule
            trash.purge()
        except Exception:
            log.exception("Purging the trash failed")
        try:
            pending = run_automatic()
            while pending and pending.state in ("queued", "running") and not _stop.is_set():
                time.sleep(0.5)
        except Exception:  # never let the loop die
            log.exception("Automatic backup check failed")
        _stop.wait(AUTO_EVERY)


def start_scheduler() -> None:
    """On launch (in the background, so startup isn't held up) and every 6 hours.
    WORLDBUILDER_AUTOBACKUP=0 turns it off (the tests do)."""
    if os.environ.get("WORLDBUILDER_AUTOBACKUP", "1") == "0":
        return
    auto_state["enabled"] = True
    _stop.clear()
    threading.Thread(target=_loop, name="automatic-backups", daemon=True).start()


def stop_scheduler() -> None:
    _stop.set()


def latest_automatic() -> str:
    for record in list_backups():
        if record["kind"] == "automatic":
            return record["created"]
    return ""


def reset() -> None:
    """Forget what's cached and remembered (tests)."""
    stop_scheduler()
    _manifests.clear()
    _folders.clear()
    _verified.clear()
    _copy_warnings.clear()
    _jobs.clear()
    auto_state.update(last="", failure="", checked="", skipped="", enabled=False)
