"""Backups (storage/backups.py): a verified zip of every world. Round trip,
damage caught, the keeping policy, no needless automatic backups, edits during a
backup, locked files named, the backups folder and second location left out or
copied to, what can be deleted, and the migration's backup. Placeholder strings
only, in throwaway folders."""

import hashlib
import io
import json
import os
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from blocks import text_row
from conftest import build_font, build_png

from app import __version__, map_format, migrations
from app.storage import atomic, backups, changes, maps as map_store, paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def seed(client, world):
    """Cards (one with a picture), a timeline, a language with an icon, a font and
    a word, plus a stray .tmp file and a trash folder that must stay out."""
    ids = []
    for n in range(3):
        card = client.post(api(world, "/cards"), json={"type": "character", "title": f"Card {n}",
                                                      "body": [text_row("One", f"placeholder {n}")]}).json()
        ids.append(card["id"])
    up = client.post(api(world, f"/cards/{ids[0]}/images"), files={"file": ("p.png", build_png(), "image/png")}, data={"as_hero": "true"})
    assert up.status_code == 201, up.text
    client.post(api(world, "/documents"), json={"kind": "timeline", "title": "Timeline"})
    lang = client.post(api(world, "/languages"), data={"name": "Testlang", "script": "font"}, files={
        "icon": ("i.png", build_png(), "image/png"), "font": ("f.ttf", build_font(), "font/ttf")}).json()
    client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "zub"})
    world_dir = paths.world_dir(world["id"])
    (world_dir / "cards" / "stray.json.0123456789ab.tmp").write_text("half", encoding="utf-8")
    (world_dir / "trash" / "x").mkdir(parents=True)
    (world_dir / "trash" / "x" / "record.json").write_text("{}", encoding="utf-8")
    return ids


def paint_map(world_id, title="Map 01", card_id=""):
    """A 128 x 128 map with ground and political chunks (one political keyframe
    too), a pin and a stamp in its overlays, and a terrain library; the document."""
    doc = map_store.create_map(world_id, title, 128, 128)
    ground = map_format.ground_raw(bytes([1]) * map_format.CELLS, bytes([200]) * map_format.CELLS)
    political = bytes([3]) * map_format.RAW_SIZE
    map_store.save_chunks(world_id, doc.id, map_format.write_chunk_pack(
        map_format.GROUND, [(0, 0, map_format.pack_chunk(ground)), (1, 1, map_format.pack_chunk(ground))]))
    map_store.save_chunks(world_id, doc.id, map_format.write_chunk_pack(
        map_format.POLITICAL, [(1, 0, map_format.pack_chunk(political))]))
    keyframe = paths.map_layer_dir(world_id, doc.id, "political", "kf-0001")
    atomic.write_bytes(keyframe / "r.0.0.bin", map_format.write_region(map_format.POLITICAL, {0: map_format.pack_chunk(political)}))
    map_store.save_overlays(world_id, doc.id, {"layers": [{"id": "layer-0001", "name": "Layer 01", "pins": [
        {"id": "pin-0001", "x": 10.4, "y": 20.6, "card_id": card_id}]}], "stamps": [{"id": "stamp-0001", "stamp": "stamp-a", "x": 1, "y": 2}]})
    atomic.write_bytes(paths.map_terrains_file(world_id), json.dumps({"terrains": [
        {"id": "terrain-a", "name": "Terrain A", "ramp": ["#112233", "#445566", "#778899"]}]}).encode())
    return doc


def live_files(world_dir):
    out = {}
    for path in world_dir.rglob("*"):
        rel = path.relative_to(world_dir).as_posix()
        if path.is_file() and not rel.endswith(".tmp") and not rel.startswith("trash/"):
            out[rel] = path.read_bytes()
    return out


def zipped(record):
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def wait(job, limit=60):
    end = time.monotonic() + limit
    while job.state in ("queued", "running"):
        assert time.monotonic() < end, "the backup job never finished"
        time.sleep(0.05)
    return job


# --- round trip ---

def test_a_painted_map_is_backed_up_whole_with_its_regions_stored(client, world):
    seed(client, world)
    doc = paint_map(world["id"])
    resize = paths.maps_dir(world["id"]) / f"{doc.id}.resize"  # leftovers of a resize that must stay out
    atomic.write_bytes(resize / "ground" / "r.0.0.bin", b"x")
    atomic.write_bytes(paths.maps_dir(world["id"]) / f"{doc.id}.old" / "overlays.json", b"{}")
    atomic.write_bytes(paths.map_dir(world["id"], doc.id) / "resize.json", b"{}")
    record = backups.create("manual")
    assert record["status"] == "verified" and record["worlds"][0]["maps"] == 1

    path = backups.backups_dir() / record["name"]
    content = zipped(record)
    prefix = f"worlds/{world['id']}/"
    mine = {k[len(prefix):]: v for k, v in content.items() if k.startswith(prefix + "maps/") or k.startswith(prefix + "map_library/")}
    expected = {k: v for k, v in live_files(paths.world_dir(world["id"])).items()
                if (k.startswith("maps/") or k.startswith("map_library/")) and ".resize/" not in k and ".old/" not in k and not k.endswith("/resize.json")}
    assert mine == expected and len([k for k in mine if k.endswith(".bin")]) == 3
    assert f"maps/{doc.id}/political/kf-0001/r.0.0.bin" in mine and "map_library/terrains.json" in mine
    assert not [k for k in content if ".resize" in k or ".old/" in k or k.endswith("/resize.json")]
    with zipfile.ZipFile(path) as archive:
        kinds = {i.filename: i.compress_type for i in archive.infolist() if i.filename.endswith((".bin", ".json"))}
    assert all(kind == zipfile.ZIP_STORED for name, kind in kinds.items() if name.endswith(".bin"))
    assert any(kind == zipfile.ZIP_DEFLATED for name, kind in kinds.items() if name.endswith("overlays.json"))
    assert backups.verify_file(path) == []


def test_a_backup_holds_every_world_byte_for_byte_and_verifies(client, world):
    seed(client, world)
    other = client.post("/api/worlds", json={"name": "Other"}).json()
    record = backups.create("manual", "  first   try ")
    assert record["name"].startswith("backup-") and record["name"].endswith("-manual.zip")
    assert record["status"] == "verified" and record["label"] == "first try" and record["verified_now"]

    content = zipped(record)
    manifest = json.loads(content.pop("manifest.json"))
    assert manifest["format"] == 1 and manifest["app_version"] == __version__ and manifest["kind"] == "manual"
    assert manifest["missing"] == [] and datetime.fromisoformat(manifest["created"]).tzinfo is not None
    counts = {w["id"]: w for w in manifest["worlds"]}
    assert counts[world["id"]]["cards"] == 3 and counts[world["id"]]["words"] == 1
    assert counts[world["id"]]["documents"] == 2 and counts[world["id"]]["name"] == "Testworld"
    assert counts[other["id"]]["cards"] == 0 and all(w["consistent"] for w in manifest["worlds"])

    for w in (world, other):
        expected = live_files(paths.world_dir(w["id"]))
        got = {k[len(f"worlds/{w['id']}/"):]: v for k, v in content.items() if k.startswith(f"worlds/{w['id']}/")}
        assert got == expected  # every file, byte for byte; nothing else
    assert not [k for k in content if k.endswith(".tmp") or "/trash/" in k]
    assert any(k.endswith(".png") for k in content) and any(k.endswith(".ttf") for k in content)
    listed = {f["path"]: f for f in manifest["files"]}
    assert set(listed) == set(content)
    assert all(hashlib.sha256(content[p]).hexdigest() == f["sha256"] and len(content[p]) == f["size"] for p, f in listed.items())
    assert backups.verify_file(backups.backups_dir() / record["name"]) == []
    assert not list(backups.backups_dir().glob("*.tmp"))


def test_damage_is_caught_by_verify(client, world):
    seed(client, world)
    record = backups.create("manual")
    path = backups.backups_dir() / record["name"]
    content = zipped(record)
    victim = next(k for k in content if k.endswith(".json") and "/cards/" in k)
    tampered = io.BytesIO()
    with zipfile.ZipFile(tampered, "w") as archive:
        for name, data in content.items():
            archive.writestr(name, data + b" " if name == victim else data)
    path.write_bytes(tampered.getvalue())

    answer = client.post(f"/api/backups/{record['name']}/verify").json()
    assert answer["ok"] is False and answer["problems"] == [f"{victim} doesn't match its checksum"]
    assert client.get("/api/backups").json()["backups"][0]["verify"]["ok"] is False  # shown in the list

    path.write_bytes(path.read_bytes()[: len(path.read_bytes()) // 2])  # cut short
    assert backups.verify(record["name"])["problems"][0].startswith("The zip can't be opened")


def test_a_backup_that_fails_verification_is_not_kept(client, world, monkeypatch):
    seed(client, world)
    monkeypatch.setattr(backups, "verify_file", lambda path: ["worlds/x doesn't match its checksum"])
    with pytest.raises(backups.BackupError, match="didn't verify"):
        backups.create("manual")
    assert list(backups.backups_dir().iterdir()) == []  # neither the zip nor its temp file


# --- the keeping policy ---

def _fake(name_kind, when, status="verified"):
    return {"name": f"backup-{when:%Y%m%d-%H%M%S}-{name_kind}.zip", "kind": name_kind, "created": when.isoformat(timespec="seconds"),
            "status": status, "folder": False}


def test_keeping_policy_over_eight_months():
    now = datetime(2026, 10, 15, 12, 0).astimezone()
    records = [_fake("automatic", now - timedelta(hours=6 * i)) for i in range(4 * 245)]  # every 6 h for 8 months
    protected = [_fake(kind, now - timedelta(days=240 + n)) for n, kind in enumerate(("manual", "pre-restore", "pre-migration"))]
    gone = set(backups.to_prune(records + protected, now))
    kept = [r for r in records if r["name"] not in gone]

    assert not gone & {r["name"] for r in protected}  # never deleted automatically
    ages = [now - datetime.fromisoformat(r["created"]) for r in kept]
    assert sum(a <= timedelta(days=3) for a in ages) == 13  # every one from the last 3 days (0, 6, …, 72 h)
    daily = [r for r, a in zip(kept, ages) if timedelta(days=3) < a <= timedelta(days=30)]
    days = [datetime.fromisoformat(r["created"]).date() for r in daily]
    assert len(days) == len(set(days)) and 26 <= len(days) <= 28  # one a day
    for r in daily:  # the newest of its day
        same_day = [x for x in records if datetime.fromisoformat(x["created"]).date() == datetime.fromisoformat(r["created"]).date()]
        assert r["created"] == max(x["created"] for x in same_day if now - datetime.fromisoformat(x["created"]) > timedelta(days=3))
    weekly = [r for r, a in zip(kept, ages) if timedelta(days=30) < a <= timedelta(days=183)]
    weeks = [datetime.fromisoformat(r["created"]).isocalendar()[:2] for r in weekly]
    assert len(weeks) == len(set(weeks)) and 21 <= len(weeks) <= 23  # one a week
    assert all(a <= timedelta(days=183) for a in ages)  # nothing older than 6 months
    assert len(kept) == 13 + len(daily) + len(weekly)


def test_a_bucket_keeps_a_sound_backup_over_a_damaged_newer_one():
    now = datetime(2026, 10, 15, 12, 0).astimezone()
    day = now - timedelta(days=10)
    sound = _fake("automatic", day.replace(hour=1))
    damaged = _fake("automatic", day.replace(hour=20), status="incomplete")
    assert backups.to_prune([sound, damaged], now) == [damaged["name"]]


def test_prune_deletes_only_old_automatic_zips(client, world, monkeypatch):
    seed(client, world)
    made = [backups.create(kind) for kind in ("automatic", "manual", "pre-restore", "pre-migration")]
    old = datetime.now().astimezone() + timedelta(days=400)  # as if 400 days later
    gone = backups.prune(old)
    assert gone == [made[0]["name"]]
    assert sorted(p.name for p in backups.backups_dir().iterdir()) == sorted(r["name"] for r in made[1:])


# --- automatic backups ---

def test_an_unchanged_world_gets_no_new_automatic_backup(client, world):
    ids = seed(client, world)
    first = wait(backups.run_automatic())
    assert first.state == "done" and first.record["kind"] == "automatic"
    assert backups.auto_state["last"] == first.record["created"]

    assert backups.run_automatic() is None
    assert backups.auto_state["skipped"] == "Nothing changed since the last automatic backup."
    assert len(list(backups.backups_dir().glob("*-automatic.zip"))) == 1

    client.patch(api(world, f"/cards/{ids[1]}"), json={"title": "Changed"})
    second = wait(backups.run_automatic())
    assert second.state == "done" and len(list(backups.backups_dir().glob("*-automatic.zip"))) == 2


def test_the_scheduler_runs_at_launch_without_holding_startup(data_dir, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    paths.world_dir("w-1").mkdir()
    atomic.write_json(paths.world_file("w-1"), {"id": "w-1", "name": "W"})
    monkeypatch.setenv("WORLDBUILDER_AUTOBACKUP", "1")
    started = time.monotonic()
    with TestClient(app) as test_client:
        assert time.monotonic() - started < 5
        end = time.monotonic() + 30
        while not list(backups.backups_dir().glob("*-automatic.zip")):
            assert time.monotonic() < end, "no automatic backup at launch"
            time.sleep(0.05)
        assert test_client.get("/api/backups").json()["automatic"]["enabled"] is True
    backups.stop_scheduler()


# --- edits during a backup ---

def test_writes_during_a_backup_never_give_a_torn_copy(client, world):
    ids = seed(client, world)
    path = paths.card_file(world["id"], ids[2])
    base = json.loads(path.read_text(encoding="utf-8"))
    stop = threading.Event()

    def write():
        n = 0
        while not stop.is_set():
            n += 1
            atomic.write_json(path, {**base, "title": f"placeholder {n}", "schema_version": 3, "body": [text_row("h", "x" * (n % 5000), id="s")]})

    writer = threading.Thread(target=write)
    writer.start()
    try:
        records = [backups.create("manual") for _ in range(3)]
    finally:
        stop.set()
        writer.join()
    for record in records:
        assert record["status"] in ("verified", "taken during edits")
        content = zipped(record)
        for name, data in content.items():
            if name.endswith(".json"):
                json.loads(data)  # every file whole
        assert backups.verify_file(backups.backups_dir() / record["name"]) == []


def test_a_world_that_keeps_changing_is_marked_taken_during_edits(client, world, monkeypatch):
    seed(client, world)
    counter = iter(range(10_000))
    monkeypatch.setattr(changes, "generation", lambda world_id: next(counter))  # "a write" between every two looks
    record = backups.create("manual")
    assert record["status"] == "taken during edits"
    entry = next(w for w in json.loads(zipped(record)["manifest.json"])["worlds"] if w["id"] == world["id"])
    assert entry["consistent"] is False and entry["tries"] == backups.TRIES
    assert backups.verify_file(backups.backups_dir() / record["name"]) == []


def test_a_world_changed_once_is_copied_again(client, world, monkeypatch):
    seed(client, world)
    real = changes.generation
    calls = {"n": 0}

    def once(world_id):
        calls["n"] += 1
        return real(world_id) + (1 if calls["n"] == 2 else 0)  # changed during the first copy only
    monkeypatch.setattr(changes, "generation", once)
    record = backups.create("manual")
    entry = next(w for w in json.loads(zipped(record)["manifest.json"])["worlds"] if w["id"] == world["id"])
    assert record["status"] == "verified" and entry["consistent"] and entry["tries"] == 2


# --- files that can't be read ---

def test_a_locked_file_is_named_and_the_backup_marked_incomplete(client, world, monkeypatch):
    ids = seed(client, world)
    locked = paths.card_file(world["id"], ids[1])
    real = atomic.read_bytes

    def read(path):
        if Path(path) == locked:  # the backup passes plain path strings
            raise PermissionError(13, "Permission denied")
        return real(path)
    monkeypatch.setattr(atomic, "read_bytes", read)
    record = backups.create("manual")
    assert record["status"] == "incomplete"
    rel = f"worlds/{world['id']}/cards/{ids[1]}.json"
    assert record["missing"] == [{"path": rel, "error": "Locked by another program (OneDrive or a virus scanner?) and couldn't be read in time."}]
    content = zipped(record)
    assert rel not in content and f"worlds/{world['id']}/cards/{ids[0]}.json" in content
    assert backups.verify_file(backups.backups_dir() / record["name"]) == []  # what's there is sound


@pytest.mark.skipif(os.name != "nt", reason="byte-range locks as Windows programs hold them")
def test_a_file_really_locked_past_the_retry_is_named(client, world):
    import msvcrt
    ids = seed(client, world)
    locked = paths.card_file(world["id"], ids[1])
    ready, release = threading.Event(), threading.Event()

    def hold():
        with open(locked, "r+b") as handle:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, max(1, locked.stat().st_size))
            ready.set()
            release.wait(10)
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, max(1, locked.stat().st_size))

    holder = threading.Thread(target=hold)
    holder.start()
    ready.wait(5)
    try:
        started = time.monotonic()
        record = backups.create("manual")
        took = time.monotonic() - started
    finally:
        release.set()
        holder.join()
    assert record["status"] == "incomplete" and record["missing"][0]["path"].endswith(f"/cards/{ids[1]}.json")
    assert took < 10  # the bounded retry, not a hang


# --- what's left out, and the second location ---

def test_a_backups_folder_inside_the_data_folder_is_never_copied(client, world, monkeypatch, data_dir):
    seed(client, world)
    inside = data_dir / world["id"] / "backups-here"
    monkeypatch.setattr(backups, "backups_dir", lambda: inside)
    first = backups.create("manual")
    second = backups.create("manual")
    assert not [k for k in zipped(second) if "backups-here" in k]  # the first zip isn't inside the second
    assert first["name"] != second["name"]
    top = data_dir / "backups-at-top"
    monkeypatch.setattr(backups, "backups_dir", lambda: top)
    backups.create("manual")
    assert all(d.name != "backups-at-top" for d in backups.world_dirs())


def test_second_location_is_checked_copied_to_and_its_failure_only_warns(client, world, tmp_path, data_dir, monkeypatch):
    seed(client, world)
    outside = tmp_path / "elsewhere"
    assert backups.check_location("relative/path")[1].startswith("Give the full path")
    assert backups.check_location(str(outside))[1] == "That folder doesn't exist."
    outside.mkdir()
    (outside / "a-file").write_text("x", encoding="utf-8")
    assert backups.check_location(str(outside / "a-file"))[1] == "That's a file, not a folder."
    assert backups.check_location(str(data_dir / world["id"]))[1] == "Choose a folder outside the worlds folder."
    assert backups.check_location(str(outside)) == (outside, "")

    answer = client.put("/api/backups/settings", json={"second_location": str(data_dir)})
    assert answer.status_code == 422 and answer.json()["detail"]["errors"]["second_location"] == "Choose a folder outside the worlds folder."
    assert client.put("/api/backups/settings", json={"second_location": str(outside)}).json()["second_location"] == {"path": str(outside), "problem": ""}
    assert json.loads((data_dir.parent / "settings.json").read_text(encoding="utf-8")) == {"second_location": str(outside)}

    record = backups.create("manual")
    assert (outside / record["name"]).read_bytes() == (backups.backups_dir() / record["name"]).read_bytes()
    assert record["copy_warning"] == "" and not list(outside.glob("*.tmp"))

    # Read-only (the copy refused) and missing: warnings; the backup itself is kept and sound.
    real_copy = backups.shutil.copyfile
    monkeypatch.setattr(backups.shutil, "copyfile", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "Access is denied")))
    refused = backups.create("manual")
    assert "copying it to" in refused["copy_warning"] and refused["status"] == "verified"
    monkeypatch.setattr(backups.shutil, "copyfile", real_copy)  # never monkeypatch.undo(): it would undo the data folder too
    for f in outside.iterdir():
        f.unlink()
    outside.rmdir()
    gone = backups.create("manual")
    assert "That folder doesn't exist." in gone["copy_warning"]
    assert backups.verify_file(backups.backups_dir() / gone["name"]) == []
    listed = client.get("/api/backups").json()
    assert listed["second_location"]["problem"] == "That folder doesn't exist."
    assert next(b for b in listed["backups"] if b["name"] == gone["name"])["copy_warning"] == gone["copy_warning"]


# --- the list, what can be deleted, the API ---

def test_folder_copies_are_listed_read_only_and_only_manual_zips_deleted(client, world, data_dir):
    seed(client, world)
    folder = backups.backups_dir() / "worlds-20261001-210130"
    (folder / "w-old" / "cards").mkdir(parents=True)
    (folder / "w-old" / "world.json").write_text(json.dumps({"id": "w-old", "name": "Old"}), encoding="utf-8")
    (folder / "w-old" / "cards" / "a.json").write_text("{}", encoding="utf-8")
    manual, automatic = backups.create("manual"), backups.create("automatic")

    rows = {r["name"]: r for r in client.get("/api/backups").json()["backups"]}
    old = rows["worlds-20261001-210130"]
    assert old["kind"] == "pre-migration" and old["folder"] and not old["deletable"] and old["status"] == "folder copy"
    assert old["worlds"] == [{"id": "w-old", "name": "Old", "cards": 1, "documents": 0, "words": 0, "maps": 0}]
    assert rows[manual["name"]]["deletable"] and not rows[automatic["name"]]["deletable"]

    assert client.delete(f"/api/backups/{automatic['name']}").status_code == 409
    assert client.delete("/api/backups/worlds-20261001-210130").status_code == 404
    assert client.delete("/api/backups/..%2Fsettings.json").status_code in (404, 405)
    assert client.delete(f"/api/backups/{manual['name']}").status_code == 204
    assert not (backups.backups_dir() / manual["name"]).exists() and folder.is_dir()


def test_back_up_now_runs_in_the_background_and_downloads(client, world):
    seed(client, world)
    answer = client.post("/api/backups", json={"label": "before the big edit"})
    assert answer.status_code == 202 and answer.json()["joined"] is False
    job_id = answer.json()["job"]["id"]
    end = time.monotonic() + 30
    while (state := client.get(f"/api/backups/jobs/{job_id}").json())["state"] in ("queued", "running"):
        assert time.monotonic() < end
        time.sleep(0.05)
    assert state["state"] == "done" and state["record"]["label"] == "before the big edit" and state["total"] > 0
    name = state["record"]["name"]
    download = client.get(f"/api/backups/{name}/download")
    assert download.status_code == 200 and download.content == (backups.backups_dir() / name).read_bytes()
    assert download.headers["content-type"] == "application/zip"


def test_a_second_back_up_now_joins_the_one_waiting(client, world):
    seed(client, world)
    with backups._run:  # a backup is "running"
        first = client.post("/api/backups", json={"label": "a"}).json()
        second = client.post("/api/backups", json={"label": "b"}).json()
        assert second["joined"] is True and second["job"]["id"] == first["job"]["id"]
        assert client.get("/api/backups").json()["jobs"][0]["state"] == "queued"
    wait(backups.job(first["job"]["id"]))


def test_a_failed_backup_is_reported(client, world, monkeypatch):
    seed(client, world)
    monkeypatch.setattr(backups, "verify_file", lambda path: ["worlds/x doesn't match its checksum"])
    job = wait(backups.start("manual")[0])
    assert job.state == "failed" and "didn't verify" in job.error


# --- the migration's backup ---

def test_the_migration_backs_up_first_and_refuses_without_a_backup(data_dir, monkeypatch):
    world_dir = data_dir / "w-1"
    (world_dir / "cards").mkdir(parents=True)
    old_world = {"id": "w-1", "name": "W", "card_types": []}
    (world_dir / "world.json").write_text(json.dumps(old_world), encoding="utf-8")
    old_card = {"id": "c-1", "type": "x", "title": "C", "description": "placeholder"}
    (world_dir / "cards" / "c-1.json").write_text(json.dumps(old_card), encoding="utf-8")
    before = {p: p.read_bytes() for p in world_dir.rglob("*.json")}

    real_create = backups.create
    monkeypatch.setattr(backups, "create", lambda kind: (_ for _ in ()).throw(backups.BackupError("disk full")))
    assert migrations.migrate() == []
    assert {p: p.read_bytes() for p in world_dir.rglob("*.json")} == before  # nothing migrated
    assert "couldn't be made: disk full" in backups.auto_state["failure"]

    monkeypatch.setattr(backups, "create", real_create)
    assert len(migrations.migrate()) == 2
    zips = list(backups.backups_dir().glob("*-pre-migration.zip"))
    assert len(zips) == 1 and backups.verify_file(zips[0]) == []


# --- a card's images: what a backup holds and what it doesn't (P1) ---

def test_a_backup_holds_captions_and_order_but_never_an_images_trash_entry(client, world):
    card = client.post(api(world, "/cards"), json={"type": "character", "title": "Holder"}).json()
    url = api(world, f"/cards/{card['id']}")
    for name in ("a.png", "b.png", "c.png"):
        client.post(f"{url}/images", files={"file": (name, build_png(), "image/png")})
    a, b, c = [i["id"] for i in client.get(url).json()["card"]["images"]]
    client.patch(f"{url}/images/{a}", json={"caption": "placeholder caption"})
    client.put(f"{url}/images/order", json={"ids": [b, a, c]})
    client.delete(f"{url}/images/{c}")  # to the trash

    content = zipped(backups.create("manual", "images"))
    held = json.loads(content[f"worlds/{world['id']}/cards/{card['id']}.json"])
    assert [i["id"] for i in held["images"]] == [b, a] and held["images"][1]["caption"] == "placeholder caption"
    pictures = [k for k in content if f"/images/{card['id']}/" in k]
    assert len(pictures) == 4 and not [k for k in pictures if c in k]
    assert not [k for k in content if "/trash/" in k]  # trash entries of every kind stay out, as since B1


# --- notes on a canvas (P2) ---

def test_a_backup_holds_a_canvass_notes_and_their_positions(client, world):
    canvas = client.post(api(world, "/documents"), json={"kind": "canvas", "title": "Board"}).json()
    url = api(world, f"/documents/{canvas['id']}")
    client.post(url + "/notes", json={"notes": [{"text": "placeholder note", "x": 12, "y": 34}]})
    content = zipped(backups.create("manual", "notes"))
    held = json.loads(content[f"worlds/{world['id']}/documents/{canvas['id']}.json"])
    assert [(i["text"], i["x"], i["y"], i["card_id"]) for i in held["data"]["items"]] == [("placeholder note", 12, 34, "")]
