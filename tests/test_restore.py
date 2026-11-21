"""Restore and recover (storage/restore.py): worlds back from a backup as new worlds
or replacing one, from a folder copy or an uploaded zip, every untrusted-zip rule,
a failed swap leaving the original intact, the gate, and single items back as
copies or with their ids. Placeholder strings only, in throwaway folders."""

import io
import json
import os
import shutil
import stat
import time
import zipfile

import pytest
from blocks import block_ids, body_of
from conftest import build_png
from test_backups import live_files, paint_map, seed

from app.models import Card, Document, Word
from app.storage import atomic, backups, maps as map_store, paths, restore


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def run(name, choices):
    """A restore through the job, as the dialog does; the finished job."""
    job = restore.start(name, [restore.Choice(**c) for c in choices])
    end = time.monotonic() + 60
    while job.state == "running":
        assert time.monotonic() < end, "the restore never finished"
        time.sleep(0.05)
    return job


def zip_bytes(entries: dict, manifest=True, listed=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        files = []
        for name, data in entries.items():
            if name.startswith("raw:"):  # written exactly as given (zipfile would turn a backslash into "/")
                info = zipfile.ZipInfo("placeholder")
                info.filename = name = name[4:]
                archive.writestr(info, data)
            else:
                archive.writestr(name, data)
            import hashlib
            files.append({"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        if manifest:
            archive.writestr("manifest.json", json.dumps({"format": 1, "created": "2026-10-01T09:00:00+02:00", "kind": "manual",
                                                          "worlds": [], "files": listed if listed is not None else files}))
    return out.getvalue()


def upload(client, data, filename="mine.zip"):
    return client.post("/api/backups/upload", files={"file": (filename, data, "application/zip")})


# --- whole worlds ---

def test_restore_as_a_new_world_touches_nothing_existing(client, world):
    seed(client, world)
    record = backups.create("manual")
    before = live_files(paths.world_dir(world["id"]))
    contents = client.get(f"/api/backups/{record['name']}/contents").json()
    entry = contents["worlds"][0]
    assert entry["id"] == world["id"] and entry["cards"] == 3 and entry["current"]["name"] == "Testworld"

    job = run(record["name"], [{"world": world["id"], "mode": "new"}])
    assert job.state == "done", job.error
    report = job.report
    assert report["pre_restore"].endswith("-pre-restore.zip")
    result = report["worlds"][0]
    assert result["ok"] and result["world_id"] != world["id"] and result["cards"] == 3
    assert result["name"].startswith("Testworld (restored 20") and result["name"].endswith(")")

    assert live_files(paths.world_dir(world["id"])) == before  # the original untouched
    restored = live_files(paths.world_dir(result["world_id"]))
    assert set(restored) == set(before)
    assert all(restored[k] == before[k] for k in before if k != "world.json")  # every other file byte for byte
    data = json.loads(restored["world.json"])
    assert data["id"] == result["world_id"] and data["name"] == result["name"]
    names = [w["name"] for w in client.get("/api/worlds").json()]
    assert result["name"] in names and "Testworld" in names
    card = client.get(api({"id": result["world_id"]}, "/documents")).json()
    assert sum(1 for d in card if d["kind"] == "card") == 3  # the app reads it


def test_replace_needs_the_name_typed_and_brings_the_backup_back(client, world):
    ids = seed(client, world)
    record = backups.create("manual")
    backed_up = live_files(paths.world_dir(world["id"]))
    client.patch(api(world, f"/cards/{ids[0]}"), json={"title": "Changed since"})  # the world changed since
    client.post(api(world, "/cards"), json={"type": "character", "title": "New since"})
    changed = live_files(paths.world_dir(world["id"]))

    wrong = client.post(f"/api/backups/{record['name']}/restore", json={"choices": [{"world": world["id"], "mode": "replace", "confirm": "testworld"}]})
    assert wrong.status_code == 422 and wrong.json()["detail"] == "To replace “Testworld”, type its name exactly."
    assert live_files(paths.world_dir(world["id"])) == changed

    job = run(record["name"], [{"world": world["id"], "mode": "replace", "confirm": "Testworld"}])
    assert job.state == "done" and job.report["worlds"][0]["ok"], job.error or job.report
    now = live_files(paths.world_dir(world["id"]))
    assert now == backed_up  # exactly the backup's copy
    with zipfile.ZipFile(backups.backups_dir() / job.report["pre_restore"]) as archive:  # the lost changes are in the safety backup
        pre = {n[len(f"worlds/{world['id']}/"):]: archive.read(n) for n in archive.namelist() if n.startswith(f"worlds/{world['id']}/")}
    assert pre == changed
    assert client.get(api(world, f"/cards/{ids[0]}")).json()["card"]["title"] == "Card 0"  # the app sees it at once
    assert not any(d["title"] == "New since" for d in client.get(api(world, "/documents")).json())
    assert not list(restore.restoring_dir().glob("job-*"))  # staging cleared


def test_a_whole_backup_with_two_worlds(client, world):
    seed(client, world)
    other = client.post("/api/worlds", json={"name": "Other"}).json()
    record = backups.create("manual")
    job = run(record["name"], [{"world": world["id"], "mode": "new"}, {"world": other["id"], "mode": "replace", "confirm": "Other"}])
    assert job.state == "done" and [w["ok"] for w in job.report["worlds"]] == [True, True]
    assert len(client.get("/api/worlds").json()) == 3


def test_restore_from_a_migration_folder_copy(client, world, data_dir):
    seed(client, world)
    folder = backups.backups_dir() / "worlds-20261001-210130"
    shutil.copytree(data_dir / world["id"], folder / world["id"], ignore=shutil.ignore_patterns("*.tmp", "trash"))
    job = run("worlds-20261001-210130", [{"world": world["id"], "mode": "new"}])
    assert job.state == "done" and job.report["worlds"][0]["ok"], job.error or job.report
    assert job.report["worlds"][0]["name"] == "Testworld (restored 2026-10-01 21:01)"
    assert folder.is_dir()  # the copy itself untouched


# --- uploads and untrusted zips ---

def test_a_downloaded_zip_uploaded_again_restores(client, world):
    seed(client, world)
    record = backups.create("manual")
    data = client.get(f"/api/backups/{record['name']}/download").content
    answer = upload(client, data)
    assert answer.status_code == 200, answer.text
    name = answer.json()["name"]
    assert answer.json()["contents"]["worlds"][0]["cards"] == 3
    job = run(name, [{"world": world["id"], "mode": "new"}])
    assert job.state == "done" and job.report["worlds"][0]["ok"]
    assert not (restore.restoring_dir() / f"{name}.zip").exists()  # the upload is let go after


@pytest.mark.parametrize("entries, reason", [
    ({"worlds/w/../../evil.json": b"{}"}, "a name with characters or parts"),
    ({"../evil.json": b"{}"}, "outside the worlds folder"),
    ({"/abs/evil.json": b"{}"}, "an absolute or Windows-style path"),
    ({"C:/evil.json": b"{}"}, "an absolute or Windows-style path"),
    ({"raw:worlds\\..\\..\\evil.json": b"{}"}, "a name with characters or parts"),  # read back as worlds/../../evil.json
    ({"worlds/w/cards/CON.json": b"{}"}, "a Windows device name"),
    ({"worlds/w/cards/lpt1": b"{}"}, "a Windows device name"),
    ({"worlds/w/cards/a.json.": b"{}"}, "a Windows device name or a name Windows can't hold"),
    ({"notes.txt": b"x"}, "outside the worlds folder"),
])
def test_zip_slip_and_odd_names_are_refused(client, data_dir, entries, reason):
    answer = upload(client, zip_bytes(entries))
    assert answer.status_code == 422
    assert reason in answer.json()["detail"]["errors"]["file"]
    assert not (data_dir.parent / "evil.json").exists() and not (data_dir / "evil.json").exists()
    assert not list(restore.restoring_dir().glob("upload-*")) if restore.restoring_dir().exists() else True


def test_symlinks_encryption_and_limits_are_refused(client, monkeypatch):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        info = zipfile.ZipInfo("worlds/w/cards/link.json")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "../../outside")
        archive.writestr("manifest.json", json.dumps({"format": 1, "files": []}))
    assert "a symbolic link" in upload(client, out.getvalue()).json()["detail"]["errors"]["file"]

    monkeypatch.setattr(restore, "MAX_ENTRIES", 3)
    many = zip_bytes({f"worlds/w/cards/c{n}.json": b"{}" for n in range(5)})
    assert "at most 3 are accepted" in upload(client, many).json()["detail"]["errors"]["file"]
    monkeypatch.setattr(restore, "MAX_ENTRIES", 50_000)

    monkeypatch.setattr(restore, "MAX_TOTAL", 1000)
    big = zip_bytes({"worlds/w/cards/a.json": b"x" * 2000})
    assert "at most 1,000 are accepted" in upload(client, big).json()["detail"]["errors"]["file"]
    monkeypatch.setattr(restore, "MAX_TOTAL", 2 << 30)

    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("worlds/w/cards/a.json", b"\0" * (8 << 20))
        archive.writestr("manifest.json", json.dumps({"format": 1, "files": []}))
    assert "a zip bomb?" in upload(client, bomb.getvalue()).json()["detail"]["errors"]["file"]

    monkeypatch.setattr(restore, "MAX_UPLOAD", 100)
    assert "the most accepted" in upload(client, zip_bytes({"worlds/w/world.json": b"x" * 500})).json()["detail"]["errors"]["file"]


def test_corrupted_and_unlisted_zips_are_refused(client, world):
    assert "isn't a readable zip" in upload(client, b"PK\x03\x04 not really a zip").json()["detail"]["errors"]["file"]
    assert "no manifest.json" in upload(client, zip_bytes({"worlds/w/world.json": b"{}"}, manifest=False)).json()["detail"]["errors"]["file"]
    unlisted = zip_bytes({"worlds/w/world.json": b"{}"}, listed=[])
    assert "doesn't list" in upload(client, unlisted).json()["detail"]["errors"]["file"]
    assert list(restore.restoring_dir().glob("upload-*")) == []


def test_a_file_that_fails_its_checksum_or_model_is_named_and_nothing_swapped(client, world):
    seed(client, world)
    record = backups.create("manual")
    content = {}
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        content = {n: archive.read(n) for n in archive.namelist()}
    card = next(n for n in content if "/cards/" in n)
    bad = dict(content)
    bad[card] = content[card] + b" "  # checksum no longer matches
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for n, d in bad.items():
            archive.writestr(n, d)
    name = upload(client, out.getvalue()).json()["name"]
    before = live_files(paths.world_dir(world["id"]))
    job = run(name, [{"world": world["id"], "mode": "replace", "confirm": "Testworld"}])
    result = job.report["worlds"][0]
    assert not result["ok"] and result["problems"] == [f"{card} doesn't match its checksum."]
    assert live_files(paths.world_dir(world["id"])) == before

    # A file that passes its checksum but not the app's model.
    manifest = json.loads(content["manifest.json"])
    import hashlib
    broken = json.dumps({"id": "x", "title": 5}).encode()
    for f in manifest["files"]:
        if f["path"] == card:
            f.update(size=len(broken), sha256=hashlib.sha256(broken).hexdigest())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for n, d in content.items():
            archive.writestr(n, broken if n == card else json.dumps(manifest).encode() if n == "manifest.json" else d)
    name = upload(client, out.getvalue()).json()["name"]
    job = run(name, [{"world": world["id"], "mode": "new"}])
    result = job.report["worlds"][0]
    assert not result["ok"] and result["problems"][0].startswith(f"{card} doesn't fit the app's format")
    assert len(client.get("/api/worlds").json()) == 1


# --- painted maps ---

def with_changes(record, changes):
    """The backup's zip with files replaced or added (path inside the world ->
    bytes), listed in the manifest as they are."""
    import hashlib
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        content = {n: archive.read(n) for n in archive.namelist()}
    prefix = f"worlds/{record['worlds'][0]['id']}/"
    for rel, data in changes.items():
        content[prefix + rel] = data
    manifest = json.loads(content["manifest.json"])
    manifest["files"] = [{"path": n, "size": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in content.items() if n != "manifest.json"]
    content["manifest.json"] = json.dumps(manifest).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for n, d in content.items():
            archive.writestr(n, d)
    return out.getvalue()


def refusal(client, world, record, rel, data):
    """The problems a restore finds when `rel` holds `data` instead."""
    name = upload(client, with_changes(record, {rel: data})).json()["name"]
    job = run(name, [{"world": world["id"], "mode": "new"}])
    result = job.report["worlds"][0]
    assert not result["ok"]
    return result["problems"]


def test_a_painted_map_restores_identical_and_counted(client, world):
    seed(client, world)
    doc = paint_map(world["id"])
    record = backups.create("manual")
    before = live_files(paths.world_dir(world["id"]))
    contents = client.get(f"/api/backups/{record['name']}/contents").json()
    assert contents["worlds"][0]["maps"] == 1 and contents["worlds"][0]["current"]["maps"] == 1
    job = run(record["name"], [{"world": world["id"], "mode": "new"}])
    assert job.state == "done", job.error
    result = job.report["worlds"][0]
    assert result["ok"] and result["maps"] == 1
    restored = live_files(paths.world_dir(result["world_id"]))
    assert {k: v for k, v in restored.items() if k != "world.json"} == {k: v for k, v in before.items() if k != "world.json"}
    assert any(k.startswith(f"maps/{doc.id}/ground/") and k.endswith(".bin") for k in restored)


def test_map_files_the_app_never_writes_or_that_are_damaged_are_refused_by_name(client, world):
    doc = paint_map(world["id"])
    record = backups.create("manual")
    base = f"maps/{doc.id}"
    ground = (paths.map_dir(world["id"], doc.id) / "ground" / "r.0.0.bin").read_bytes()
    political = (paths.map_dir(world["id"], doc.id) / "political" / "base" / "r.0.0.bin").read_bytes()

    flipped = bytearray(ground)
    flipped[-1] ^= 0xFF  # a byte of the last chunk's payload: its checksum fails
    problems = refusal(client, world, record, f"{base}/ground/r.0.0.bin", bytes(flipped))
    assert len(problems) == 1 and f"{base}/ground/r.0.0.bin doesn't fit the app's format" in problems[0] and "chunk" in problems[0]

    problems = refusal(client, world, record, f"{base}/ground/r.0.0.bin", political)  # a political file in the ground folder
    assert "isn't a ground region" in problems[0]
    problems = refusal(client, world, record, f"{base}/political/kf-0001/r.0.0.bin", ground)
    assert "isn't a political region" in problems[0]
    for name in ("r.x.y.bin", "r.99.0.bin", "r.0.64.bin", "notes.txt"):
        problems = refusal(client, world, record, f"{base}/ground/{name}", ground)
        assert len(problems) == 1 and f"{base}/ground/{name} doesn't fit" in problems[0]
    problems = refusal(client, world, record, f"{base}/political/Bad.Id/r.0.0.bin", ground)
    assert problems and "Bad.Id" in problems[0]
    problems = refusal(client, world, record, f"{base}/extra.dat", b"x")
    assert "not a file the app keeps in a world" in problems[0] and f"{base}/extra.dat" in problems[0]
    problems = refusal(client, world, record, f"{base}/overlays.json", json.dumps({"layers": [{"id": "A b"}]}).encode())
    assert f"{base}/overlays.json doesn't fit" in problems[0] and "layers.0.id" in problems[0]
    problems = refusal(client, world, record, f"{base}/overlays.json", b"not json")
    assert f"{base}/overlays.json doesn't fit" in problems[0]
    terrains = json.dumps({"terrains": [{"id": "terrain-a", "name": "Terrain A", "ramp": ["#112233"]}]}).encode()
    problems = refusal(client, world, record, "map_library/terrains.json", terrains)
    assert "map_library/terrains.json doesn't fit" in problems[0]
    assert len(client.get("/api/worlds").json()) == 1  # nothing was restored


def test_recover_a_map_as_a_copy_with_its_folder(client, world):
    seed(client, world)
    doc = paint_map(world["id"])
    record = backups.create("manual")
    listing = client.get(f"/api/backups/{record['name']}/worlds/{world['id']}/items", params={"target": world["id"]}).json()["items"]
    assert any(i["id"] == doc.id and i["doc_kind"] == "map" and i["exists"] for i in listing)

    copy = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "document", "id": doc.id, "mode": "copy"}).json()
    assert copy["id"] != doc.id and copy["title"] == "Restored: Map 01" and copy["doc_kind"] == "map"
    old, new = paths.map_dir(world["id"], doc.id), paths.map_dir(world["id"], copy["id"])

    def files(folder):
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert files(new) == files(old) and len(files(new)) == 4  # three region files and the overlays
    assert map_store.get_map(world["id"], copy["id"]).data["width"] == 128
    taken = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "document", "id": doc.id, "mode": "original"})
    assert taken.status_code == 422 and "restore it as a copy" in taken.json()["detail"]

    client.delete(api(world, f"/documents/{doc.id}"))
    shutil.rmtree(old, ignore_errors=True)
    back = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "document", "id": doc.id, "mode": "original"}).json()
    assert back["id"] == doc.id and files(old) == files(new)


# --- safety around the swap ---

def test_a_replace_that_fails_half_way_leaves_the_original(client, world, monkeypatch):
    seed(client, world)
    record = backups.create("manual")
    client.patch(api(world, "/"), json={})
    before = live_files(paths.world_dir(world["id"]))
    real = os.rename
    calls = []

    def flaky(src, dst):
        calls.append((str(src), str(dst)))
        if "staged-" in str(src):  # the staged world refuses to go in
            raise PermissionError(13, "Access is denied")
        return real(src, dst)
    monkeypatch.setattr(restore.os, "rename", flaky)
    monkeypatch.setattr(atomic, "_RETRY_BUDGET", 0.05)
    job = run(record["name"], [{"world": world["id"], "mode": "replace", "confirm": "Testworld"}])
    result = job.report["worlds"][0]
    assert not result["ok"] and "the world is as it was" in result["problems"][0]
    assert live_files(paths.world_dir(world["id"])) == before
    assert any("replaced-" in dst for _, dst in calls) and any("replaced-" in src for src, _ in calls)  # aside, then back
    assert client.get(api(world, "/documents")).status_code == 200  # the gate opened again


def test_an_interrupted_replace_is_put_back_at_start(client, world):
    seed(client, world)
    before = live_files(paths.world_dir(world["id"]))
    aside = restore.restoring_dir() / "job-0123456789ab" / f"replaced-{world['id']}"
    aside.parent.mkdir(parents=True)
    os.rename(paths.world_dir(world["id"]), aside)  # as a crash between the two renames would leave it
    assert restore.recover_interrupted() == [world["id"]]
    assert live_files(paths.world_dir(world["id"])) == before


def test_no_safety_backup_no_restore(client, world, monkeypatch):
    seed(client, world)
    record = backups.create("manual")
    before = live_files(paths.world_dir(world["id"]))
    monkeypatch.setattr(backups, "create", lambda kind, label="": (_ for _ in ()).throw(backups.BackupError("disk full")))
    job = run(record["name"], [{"world": world["id"], "mode": "replace", "confirm": "Testworld"}])
    assert job.state == "failed" and job.error.startswith("Nothing was restored: the safety backup before it couldn't be made.")
    assert live_files(paths.world_dir(world["id"])) == before


def test_a_safety_backup_missing_files_of_the_world_stops_a_replace(client, world, monkeypatch):
    seed(client, world)
    record = backups.create("manual")
    before = live_files(paths.world_dir(world["id"]))
    real = backups.create
    monkeypatch.setattr(backups, "create", lambda kind, label="": {**real(kind, label), "missing": [{"path": f"worlds/{world['id']}/cards/x.json"}]})
    job = run(record["name"], [{"world": world["id"], "mode": "replace", "confirm": "Testworld"}])
    assert job.state == "failed" and "Nothing was replaced: the safety backup couldn't read" in job.error
    assert live_files(paths.world_dir(world["id"])) == before


def test_the_gate_answers_restoring_and_waits_for_running_requests(client, world):
    assert restore.enter(world["id"])  # a request already running
    import threading
    closed = threading.Event()
    waiter = threading.Thread(target=lambda: (restore._close(world["id"]), closed.set()))
    waiter.start()
    time.sleep(0.2)
    assert not closed.is_set()  # waits for it
    restore.leave(world["id"])
    waiter.join(5)
    assert closed.is_set()
    answer = client.get(api(world, "/documents"))
    assert answer.status_code == 503 and answer.json()["detail"] == "This world is being restored from a backup. Try again in a moment."
    assert client.get("/api/worlds").status_code == 200  # other requests carry on
    page = client.get(f"/worlds/{world['id']}")
    assert page.status_code == 503 and "being restored" in page.text
    restore._open(world["id"])
    assert client.get(api(world, "/documents")).status_code == 200


# --- recovering single items ---

def test_recover_a_card_as_a_copy_and_with_its_original_id(client, world):
    ids = seed(client, world)
    client.post(api(world, f"/cards/{ids[0]}/links"), json={"target_card_id": ids[1], "relation": "ally-of"})
    folder = client.post(api(world, "/folders"), json={"name": "Folder"}).json()
    client.patch(api(world, f"/cards/{ids[0]}"), json={"folder_id": folder["id"]})
    record = backups.create("manual")
    listing = client.get(f"/api/backups/{record['name']}/worlds/{world['id']}/items", params={"target": world["id"]}).json()["items"]
    cards = [i for i in listing if i["kind"] == "card"]
    assert {c["title"] for c in cards} == {"Card 0", "Card 1", "Card 2"} and all(c["exists"] for c in cards)
    detail = client.get(f"/api/backups/{record['name']}/worlds/{world['id']}/items/card/{ids[0]}").json()
    assert detail["item"]["title"] == "Card 0" and body_of(detail["item"])[0][1] == "placeholder 0"

    copy = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "card", "id": ids[0], "mode": "copy"}).json()
    assert copy["title"] == "Restored: Card 0" and copy["id"] != ids[0]
    restored = client.get(api(world, f"/cards/{copy['id']}")).json()["card"]
    original = client.get(api(world, f"/cards/{ids[0]}")).json()["card"]
    assert body_of(restored) == body_of(original) and block_ids(restored) == block_ids(original) and restored["hero_image"] == original["hero_image"]
    assert restored["links"] == original["links"] and restored["folder_id"] == folder["id"]
    picture = restored["images"][0]["file"]  # hero_image is the picture's id; its file has its own name
    assert restored["images"] == original["images"]
    assert paths.image_file(world["id"], copy["id"], picture).read_bytes() == paths.image_file(world["id"], ids[0], picture).read_bytes()
    thumbs = sorted(p.name for p in paths.card_images_dir(world["id"], copy["id"]).iterdir())
    assert thumbs == sorted(p.name for p in paths.card_images_dir(world["id"], ids[0]).iterdir())  # the thumbnail too
    assert "References to it from other items aren't put back" in copy["notes"][0]

    taken = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "card", "id": ids[1], "mode": "original"})
    assert taken.status_code == 422 and "restore it as a copy" in taken.json()["detail"]
    client.delete(api(world, f"/cards/{ids[1]}"))
    client.delete(api(world, f"/folders/{folder['id']}"))
    back = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "card", "id": ids[1], "mode": "original"}).json()
    assert back["id"] == ids[1] and back["title"] == "Card 1"
    assert client.get(api(world, f"/cards/{ids[1]}")).json()["card"]["title"] == "Card 1"
    # Card 0's link to Card 1 isn't re-created on Card 0 (it was swept); Card 0's copy from the backup kept it.
    gone = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "card", "id": ids[0], "mode": "copy"}).json()
    assert client.get(api(world, f"/cards/{gone['id']}")).json()["card"]["folder_id"] == ""
    assert any("isn't in this world, so it's at the top level" in n for n in gone["notes"])


def test_recover_into_another_world_leaves_out_links_to_missing_cards(client, world):
    ids = seed(client, world)
    client.post(api(world, f"/cards/{ids[0]}/links"), json={"target_card_id": ids[1], "relation": "ally-of"})
    other = client.post("/api/worlds", json={"name": "Other"}).json()
    record = backups.create("manual")
    copy = client.post(f"/api/worlds/{other['id']}/recover", json={"source": record["name"], "world": world["id"], "kind": "card", "id": ids[0], "mode": "copy"}).json()
    assert client.get(f"/api/worlds/{other['id']}/cards/{copy['id']}").json()["card"]["links"] == []
    assert any("1 of its links pointed to cards that aren't in this world" in n for n in copy["notes"])


def test_recover_documents_languages_and_words(client, world):
    seed(client, world)
    plan = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Plan"}).json()
    client.post(api(world, f"/documents/{plan['id']}/chapters"), json={"title": "One"})
    lang = next(d for d in client.get(api(world, "/documents")).json() if d["kind"] == "language")
    words = client.get(api(world, f"/languages/{lang['id']}/words")).json()
    zub = words[0] if isinstance(words, list) else words["words"][0]
    plok = client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "plok"}).json()["word"]
    client.post(api(world, f"/languages/{lang['id']}/words/{plok['id']}/relations"), json={"type": "related_to", "target_word_id": zub["id"]})
    record = backups.create("manual")

    plan_copy = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "document", "id": plan["id"], "mode": "copy"}).json()
    copied = client.get(api(world, f"/documents/{plan_copy['id']}")).json()
    assert copied["title"] == "Restored: Plan" and copied["data"]["chapters"][0]["title"] == "One"  # managed keys kept

    lang_copy = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "document", "id": lang["id"], "mode": "copy"}).json()
    assert lang_copy["title"] == "Restored: Testlang" and "With its 2 words." in lang_copy["notes"]
    copied_words = client.get(api(world, f"/languages/{lang_copy['id']}/words")).json()
    copied_words = copied_words if isinstance(copied_words, list) else copied_words["words"]
    assert sorted(w["spelling"] for w in copied_words) == ["plok", "zub"]
    assert not {w["id"] for w in copied_words} & {zub["id"], plok["id"]}  # new ids, world-unique
    new_plok = next(w for w in copied_words if w["spelling"] == "plok")
    full = client.get(api(world, f"/languages/{lang_copy['id']}/words/{new_plok['id']}")).json()["word"]
    assert [r["target_word_id"] for r in full["relations"]] == [next(w["id"] for w in copied_words if w["spelling"] == "zub")]  # remapped
    doc = client.get(api(world, f"/documents/{lang_copy['id']}")).json()
    icon = doc["data"]["icon"]["file"]
    assert paths.language_file(world["id"], lang_copy["id"], icon).read_bytes() == paths.language_file(world["id"], lang["id"], icon).read_bytes()

    word_copy = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "word", "id": plok["id"], "mode": "copy"}).json()
    assert word_copy["title"] == "Restored: plok" and any("links to other words were left out" in n for n in word_copy["notes"])
    client.delete(api(world, f"/languages/{lang['id']}/words/{zub['id']}"))
    back = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "word", "id": zub["id"], "mode": "original"}).json()
    assert back["id"] == zub["id"] and back["title"] == "zub"

    client.delete(api(world, f"/documents/{lang['id']}"))
    orphan = client.post(api(world, "/recover"), json={"source": record["name"], "world": world["id"], "kind": "word", "id": plok["id"], "mode": "copy"})
    assert orphan.status_code == 422 and "Its language isn't in this world now" in orphan.json()["detail"]


# --- a card's images (P1) ---

def _images_on_a_card(client, world):
    card = client.post(api(world, "/cards"), json={"type": "character", "title": "Holder"}).json()
    url = api(world, f"/cards/{card['id']}")
    for name in ("a.png", "b.png"):
        client.post(f"{url}/images", files={"file": (name, build_png(), "image/png")})
    a, b = [i["id"] for i in client.get(url).json()["card"]["images"]]
    client.patch(f"{url}/images/{a}", json={"caption": "placeholder caption"})
    client.put(f"{url}/images/order", json={"ids": [b, a]})
    return card, url, a, b


def test_a_world_restored_as_new_keeps_captions_order_and_files(client, world):
    card, url, a, b = _images_on_a_card(client, world)
    record = backups.create("manual", "images")
    job = run(record["name"], [{"world": world["id"], "mode": "new"}])
    made = job.report["worlds"][0]["world_id"]
    restored = client.get(f"/api/worlds/{made}/cards/{card['id']}").json()["card"]
    assert [i["id"] for i in restored["images"]] == [b, a] and restored["images"][1]["caption"] == "placeholder caption"
    assert client.get(f"/worlds/{made}/cards/{card['id']}/images/{a}?thumb=1").status_code == 200


def test_replacing_a_world_gives_the_backups_images_and_ends_its_current_trash(client, world):
    """A backup has no trash, so replacing a world leaves it with none. An image
    deleted after the backup is back on its card; one deleted before it is gone."""
    card, url, a, b = _images_on_a_card(client, world)
    before = client.delete(f"{url}/images/{b}").json()["trash"]
    record = backups.create("manual", "images")
    after = client.delete(f"{url}/images/{a}").json()["trash"]
    assert {i["entry"] for i in client.get(api(world, "/trash")).json()["items"]} == {before, after}

    job = run(record["name"], [{"world": world["id"], "mode": "replace", "confirm": "Testworld"}])
    assert job.report["worlds"][0]["ok"]
    now = client.get(url).json()["card"]
    assert [i["id"] for i in now["images"]] == [a] and now["images"][0]["caption"] == "placeholder caption"
    assert client.get(api(world, "/trash")).json()["items"] == []


def test_restore_checks_the_rivers_in_an_overlays_file():
    good = json.dumps({"rivers": [{"id": "rv-1", "points": [[1, 1], [5, 5]], "width": 2}]}).encode()
    bad = json.dumps({"rivers": [{"id": "rv-1", "points": [[1, 1], [5, 5]], "width": 9}]}).encode()
    restore._check_file("maps/map-01/overlays.json", good)
    with pytest.raises(ValueError):
        restore._check_file("maps/map-01/overlays.json", bad)
