"""Version history (storage/history.py): when an earlier version is kept, how
many are kept, restoring one for each kind of item, and history going where its
item goes (backups, restores, the trash). Placeholder strings only, in throwaway
folders."""

import json
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from test_restore import run

from blocks import body_of, text_row
from app.storage import atomic, backups, history, paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


@pytest.fixture
def clock(monkeypatch):
    """History's clock, moved on by hand."""
    now = {"t": time.time()}
    monkeypatch.setattr(history, "_clock", lambda: now["t"])

    def advance(seconds):
        now["t"] += seconds
    advance.now = lambda: now["t"]
    return advance


def versions(world, kind, item_id):
    folder = history.item_dir(world["id"], kind, item_id)
    return sorted(p.name for p in folder.glob("*.json")) if folder.is_dir() else []


def card(client, world, title="Card", body="placeholder"):
    return client.post(api(world, "/cards"), json={"type": "character", "title": title,
                                                   "body": [text_row("One", body)]}).json()


def patch(client, world, card_id, **changes):
    answer = client.patch(api(world, f"/cards/{card_id}"), json=changes)
    assert answer.status_code == 200, answer.text
    return answer.json()


def text_field(client, world):
    character = next(t for t in client.get(api(world, "/card-types")).json() if t["id"] == "character")
    return next(f["key"] for f in character["fields"] if f["kind"] == "text")


# --- when a version is kept ---

def test_the_first_save_keeps_what_it_replaces_then_saves_coalesce_for_five_minutes(client, world, clock):
    c = card(client, world)
    before = paths.card_file(world["id"], c["id"]).read_bytes()
    patch(client, world, c["id"], title="Second")
    kept = versions(world, "card", c["id"])
    assert len(kept) == 1 and kept[0].endswith("-r1.json")
    assert (history.item_dir(world["id"], "card", c["id"]) / kept[0]).read_bytes() == before  # exactly as it was
    for n in range(5):
        clock(30)
        patch(client, world, c["id"], title=f"Typing {n}")
    assert len(versions(world, "card", c["id"])) == 1  # 2.5 minutes of saves: nothing more
    clock(150)
    patch(client, world, c["id"], title="Later")
    assert len(versions(world, "card", c["id"])) == 2  # the newest kept was 5 minutes old


def test_the_first_save_since_the_server_started_keeps_a_version_even_soon_after_another(client, world, clock):
    c = card(client, world)
    patch(client, world, c["id"], title="Second")
    clock(10)
    history.reset()  # the server started again
    patch(client, world, c["id"], title="Third")
    assert len(versions(world, "card", c["id"])) == 2


def test_a_save_that_changes_nothing_but_times_keeps_nothing_and_world_touches_never_count(client, world, clock):
    c = card(client, world)
    for n in range(5):
        clock(400)
        patch(client, world, c["id"], title=f"Title {n}")  # each touches world.json's time
    assert versions(world, "world", "world") == []
    clock(400)
    assert client.patch(api(world), json={"name": "Renamed"}).status_code == 200
    assert len(versions(world, "world", "world")) == 1
    old = json.loads((history.item_dir(world["id"], "world", "world") / versions(world, "world", "world")[0]).read_text(encoding="utf-8"))
    assert old["name"] == "Testworld"


@pytest.mark.parametrize("change", ["section deleted", "field cleared", "200 characters", "30 percent"])
def test_a_save_removing_content_keeps_the_version_at_once(client, world, clock, change):
    key = text_field(client, world)
    c = card(client, world, body="placeholder " * 100)
    patch(client, world, c["id"], fields={key: "value"}, body=[text_row("One", "placeholder " * 100),
                                                                    text_row("Two", "short")])
    assert len(versions(world, "card", c["id"])) == 1  # the first save
    clock(5)
    if change == "section deleted":
        patch(client, world, c["id"], body=[text_row("One", "placeholder " * 100)])
    elif change == "field cleared":
        patch(client, world, c["id"], fields={key: ""})
    elif change == "200 characters":
        patch(client, world, c["id"], body=[text_row("One", "placeholder " * 82), text_row("Two", "short")])
    else:
        patch(client, world, c["id"], title="C")  # small card text: "Card" → "C" isn't 30%, so cut the body instead
        patch(client, world, c["id"], body=[text_row("One", "placeholder " * 60), text_row("Two", "short")])
    assert len(versions(world, "card", c["id"])) == 2


def test_small_edits_and_additions_within_five_minutes_keep_nothing(client, world, clock):
    c = card(client, world, body="placeholder " * 100)
    patch(client, world, c["id"], title="Second")
    for body in ("placeholder " * 100 + "more", "placeholder " * 99 + "placehold", "placeholder " * 120):
        clock(20)
        patch(client, world, c["id"], body=[text_row("One", body)])
    assert len(versions(world, "card", c["id"])) == 1


def test_sweeps_and_bulk_operations_keep_the_version_first(client, world, clock):
    target = card(client, world, title="Target")
    holder = card(client, world, title="Holder")
    client.post(api(world, f"/cards/{holder['id']}/links"), json={"target_card_id": target["id"], "relation": "ally-of"})
    patch(client, world, holder["id"], tags=["red"])
    assert len(versions(world, "card", holder["id"])) == 1
    clock(5)
    client.delete(api(world, f"/cards/{target['id']}"))  # a sweep takes the link out
    kept = versions(world, "card", holder["id"])
    assert len(kept) == 2
    newest = json.loads((history.item_dir(world["id"], "card", holder["id"]) / kept[-1]).read_text(encoding="utf-8"))
    assert [l["target_card_id"] for l in newest["links"]] == [target["id"]]  # the link, kept before it went
    clock(5)
    assert client.post(api(world, "/tags/apply"), json={"changes": {"red": "blue"}}).status_code == 200  # bulk
    assert len(versions(world, "card", holder["id"])) == 3


# --- how many are kept ---

def _fake(folder, when: datetime, revision: int, size=10):
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{when:%Y%m%d-%H%M%S}-{when.microsecond // 1000:03d}-r{revision}.json"
    (folder / name).write_text(json.dumps({"id": "x", "pad": "p" * size}), encoding="utf-8")
    return name


def test_at_most_sixty_versions_and_older_than_thirty_days_one_a_day(client, world, clock):
    c = card(client, world)
    folder = history.item_dir(world["id"], "card", c["id"])
    now = datetime.fromtimestamp(clock.now(), timezone.utc)
    old_days = []
    for day in range(40, 34, -1):  # 6 old days, 3 versions each
        for hour in (1, 2, 3):
            old_days.append(_fake(folder, now - timedelta(days=day, hours=-hour), 1))
    recent = [_fake(folder, now - timedelta(hours=h), 2) for h in range(70, 0, -1)]  # 70 recent ones
    patch(client, world, c["id"], title="Second")  # a capture: retention runs
    kept = versions(world, "card", c["id"])
    assert len(kept) == 60
    assert sorted(kept)[-1].endswith("-r1.json") and not [k for k in kept if k in old_days[:-1]]
    assert set(sorted(recent)[-59:]) <= set(kept)  # the newest kept, the oldest went first


def test_old_versions_are_thinned_to_the_newest_of_each_day(client, world, clock):
    c = card(client, world)
    folder = history.item_dir(world["id"], "card", c["id"])
    now = datetime.fromtimestamp(clock.now(), timezone.utc).replace(hour=12)
    same_day = [_fake(folder, now - timedelta(days=45, hours=h), 1) for h in (1, 2, 3)]
    other_day = _fake(folder, now - timedelta(days=50), 1)
    recent = [_fake(folder, now - timedelta(days=2, hours=h), 1) for h in (1, 2, 3)]
    patch(client, world, c["id"], title="Second")
    kept = set(versions(world, "card", c["id"]))
    assert max(same_day) in kept and not (set(same_day) - {max(same_day)}) & kept  # one for that day: its newest
    assert other_day in kept and set(recent) <= kept  # recent ones untouched


def test_a_world_over_its_history_cap_loses_its_oldest_versions_first(client, world, clock, monkeypatch):
    monkeypatch.setattr(history, "WORLD_CAP", 20_000)
    a, b = card(client, world, title="A"), card(client, world, title="B")
    now = datetime.fromtimestamp(clock.now(), timezone.utc)
    oldest = _fake(history.item_dir(world["id"], "card", a["id"]), now - timedelta(days=3), 1, size=9000)
    middle = _fake(history.item_dir(world["id"], "card", b["id"]), now - timedelta(days=2), 1, size=9000)
    newest = _fake(history.item_dir(world["id"], "card", a["id"]), now - timedelta(days=1), 1, size=4000)
    patch(client, world, b["id"], title="B2")  # a capture: over the cap
    assert oldest not in versions(world, "card", a["id"])  # the oldest went: enough to be under 90% of the cap
    assert middle in versions(world, "card", b["id"]) and newest in versions(world, "card", a["id"])
    assert history.world_size(world["id"]) <= history.WORLD_CAP * history.WORLD_CAP_TO


# --- a capture that fails ---

def test_a_capture_that_fails_never_fails_the_save_and_the_data_dialog_says_so(client, world, monkeypatch):
    c = card(client, world)

    def broken(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(history, "_keep", broken)
    saved = patch(client, world, c["id"], title="Saved anyway")
    assert saved["title"] == "Saved anyway" and client.get(api(world, f"/cards/{c['id']}")).json()["card"]["title"] == "Saved anyway"
    shown = client.get("/api/backups").json()["history"]
    assert shown["count"] == 1 and "disk full" in shown["last"]["error"] and shown["last"]["id"] == c["id"]


# --- restoring a version ---

def _restore(client, world, kind, item_id, name, base):
    return client.post(api(world, f"/history/{kind}/{item_id}/{name}/restore"), json={"base_revision": base})


def test_restoring_a_card_brings_its_text_back_and_can_itself_be_undone(client, world, clock):
    key = text_field(client, world)
    c = card(client, world, title="First", body="placeholder one")
    patch(client, world, c["id"], fields={key: "value"})
    clock(400)
    now = patch(client, world, c["id"], title="Second", body=[text_row("Two", "placeholder two")])
    listed = client.get(api(world, f"/history/card/{c['id']}")).json()
    assert [v["revision"] for v in listed["versions"]] == [2, 1]
    oldest = listed["versions"][-1]
    shown = client.get(api(world, f"/history/card/{c['id']}/{oldest['name']}")).json()
    assert shown["version"]["title"] == "First" and shown["current"]["title"] == "Second"
    answer = _restore(client, world, "card", c["id"], oldest["name"], now["revision"])
    assert answer.status_code == 200, answer.text
    back = client.get(api(world, f"/cards/{c['id']}")).json()["card"]
    assert back["title"] == "First" and body_of(back)[0][1] == "placeholder one" and back["fields"].get(key, "") == ""
    assert back["revision"] == now["revision"] + 1
    kept = client.get(api(world, f"/history/card/{c['id']}")).json()["versions"]
    assert kept[0]["revision"] == now["revision"], [(k["name"], k["revision"]) for k in kept]  # the restore is undoable
    undo = _restore(client, world, "card", c["id"], kept[0]["name"], back["revision"])
    assert undo.status_code == 200 and client.get(api(world, f"/cards/{c['id']}")).json()["card"]["title"] == "Second"


def test_restoring_keeps_pictures_and_folder_as_now_and_drops_links_to_cards_gone(client, world, clock):
    from conftest import build_png
    c = card(client, world)
    other = card(client, world, title="Other")
    client.post(api(world, f"/cards/{c['id']}/links"), json={"target_card_id": other["id"], "relation": "ally-of"})
    clock(400)
    client.post(api(world, f"/cards/{c['id']}/images"), files={"file": ("p.png", build_png(), "image/png")}, data={"as_hero": "true"})
    client.delete(api(world, f"/cards/{other['id']}"))
    now = client.get(api(world, f"/cards/{c['id']}")).json()["card"]
    with_link = next(v for v in client.get(api(world, f"/history/card/{c['id']}")).json()["versions"]
                     if client.get(api(world, f"/history/card/{c['id']}/{v['name']}")).json()["version"]["links"])
    answer = _restore(client, world, "card", c["id"], with_link["name"], now["revision"]).json()
    assert answer["item"]["links"] == [] and any("no longer here" in n for n in answer["notes"])
    assert answer["item"]["images"] == now["images"] and answer["item"]["hero_image"] == now["hero_image"]


def test_a_restore_against_an_older_revision_is_refused_with_the_current_copy(client, world, clock):
    c = card(client, world)
    now = patch(client, world, c["id"], title="Second")
    name = versions(world, "card", c["id"])[0]
    answer = _restore(client, world, "card", c["id"], name, now["revision"] - 1)
    assert answer.status_code == 409 and answer.json()["current"]["title"] == "Second"
    assert client.get(api(world, f"/cards/{c['id']}")).json()["card"]["title"] == "Second"


def test_restoring_a_plan_with_its_scenes(client, world, clock):
    plan = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Plan"}).json()
    chapter = client.post(api(world, f"/documents/{plan['id']}/chapters"), json={"title": "One"}).json()["chapter_id"]
    client.post(api(world, f"/documents/{plan['id']}/scenes"), json={"chapter_id": chapter, "title": "A"})
    client.post(api(world, f"/documents/{plan['id']}/scenes"), json={"chapter_id": chapter, "title": "B"})
    before = client.get(api(world, f"/documents/{plan['id']}")).json()
    clock(400)
    scene = before["data"]["chapters"][0]["scenes"][0]["id"]
    gone = client.delete(api(world, f"/documents/{plan['id']}/scenes/{scene}"))
    assert gone.status_code in (200, 204), gone.text
    now = client.get(api(world, f"/documents/{plan['id']}")).json()
    assert len(now["data"]["chapters"][0]["scenes"]) == 1
    listed = client.get(api(world, f"/history/document/{plan['id']}")).json()["versions"]
    assert "1 scene removed" in client.get(api(world, f"/history/document/{plan['id']}")).json()["current"]["summary"]
    match = next(v for v in listed if v["revision"] == before["revision"])
    assert _restore(client, world, "document", plan["id"], match["name"], now["revision"]).status_code == 200
    back = client.get(api(world, f"/documents/{plan['id']}")).json()
    assert back["data"]["chapters"] == before["data"]["chapters"]


def test_restoring_a_plan_leaves_out_cards_deleted_since(client, world, clock):
    c = card(client, world, title="Pov")
    plan = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Plan"}).json()
    chapter = client.post(api(world, f"/documents/{plan['id']}/chapters"), json={"title": "One"}).json()["chapter_id"]
    client.post(api(world, f"/documents/{plan['id']}/scenes"), json={"chapter_id": chapter, "title": "A", "pov": c["id"]})
    clock(400)
    client.delete(api(world, f"/cards/{c['id']}"))  # the sweep keeps the plan's version with the pov
    now = client.get(api(world, f"/documents/{plan['id']}")).json()
    with_pov = next(v for v in client.get(api(world, f"/history/document/{plan['id']}")).json()["versions"]
                    if client.get(api(world, f"/history/document/{plan['id']}/{v['name']}")).json()["version"]["data"]["chapters"][0]["scenes"][0].get("pov"))
    answer = _restore(client, world, "document", plan["id"], with_pov["name"], now["revision"]).json()
    scene = client.get(api(world, f"/documents/{plan['id']}")).json()["data"]["chapters"][0]["scenes"][0]
    assert scene["pov"] == "" and scene["title"] == "A" and any("deleted since" in n for n in answer["notes"])


def test_restoring_a_word(client, world, clock):
    lang = client.post(api(world, "/languages"), data={"name": "Testlang", "script": "vellum"}).json()
    word = client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "zub", "pronunciation": "zz"}).json()["word"]
    url = api(world, f"/languages/{lang['id']}/words/{word['id']}")
    client.patch(url, json={"base_revision": word["revision"], "pronunciation": "qq"})
    clock(400)
    now = client.patch(url, json={"base_revision": word["revision"] + 1, "spelling": "plok"}).json()
    listed = client.get(api(world, f"/history/word/{word['id']}")).json()["versions"]
    first = next(v for v in listed if v["revision"] == word["revision"])
    assert _restore(client, world, "word", word["id"], first["name"], now["revision"]).status_code == 200
    back = client.get(url).json()["word"]
    assert (back["spelling"], back["pronunciation"]) == ("zub", "zz")


def test_restoring_world_settings_keeps_card_types_and_folders_in_use(client, world, clock):
    clock(400)
    client.patch(api(world), json={"name": "Renamed"})  # keeps "Testworld" settings
    folder = client.post(api(world, "/folders"), json={"name": "Shelf"}).json()["id"]
    c = card(client, world)
    patch(client, world, c["id"], folder_id=folder)
    name = next(v["name"] for v in client.get(api(world, "/history/world/world")).json()["versions"]
                if client.get(api(world, f"/history/world/world/{v['name']}")).json()["version"]["name"] == "Testworld")
    answer = _restore(client, world, "world", "world", name, None).json()
    after = client.get(api(world)).json()
    assert after["name"] == "Testworld" and folder in [f["id"] for f in after.get("folders", client.get(api(world, "/workspace")).json()["folders"])]
    assert any("Shelf" in n for n in answer["notes"])


# --- many saves at once ---

def test_concurrent_saves_keep_whole_versions_and_never_fail(client, world, clock):
    c = card(client, world)
    errors = []

    def save(n):
        for k in range(5):
            answer = client.patch(api(world, f"/cards/{c['id']}"), json={"body": [text_row("One", f"p{n}{k}" * (50 - k * 10))]})
            if answer.status_code != 200:
                errors.append(answer.text)
    threads = [threading.Thread(target=save, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and history.failures()["count"] == 0
    kept = versions(world, "card", c["id"])
    revisions = [json.loads((history.item_dir(world["id"], "card", c["id"]) / k).read_text(encoding="utf-8"))["revision"] for k in kept]
    assert kept and len(set(revisions)) == len(revisions)  # each version whole, none twice


# --- where history goes with its item ---

def test_history_survives_a_backup_and_a_restore(client, world, clock):
    c = card(client, world)
    patch(client, world, c["id"], title="Second")
    clock(400)
    patch(client, world, c["id"], title="Third")
    folder = history.item_dir(world["id"], "card", c["id"])
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    record = backups.create("manual")
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        assert {n for n in archive.namelist() if "/history/" in n} == {f"worlds/{world['id']}/history/card/{c['id']}/{n}" for n in before}
    job = run(record["name"], [{"world": world["id"], "mode": "new"}])
    assert job.state == "done", job.error
    copy = job.report["worlds"][0]["world_id"]
    restored = paths.world_dir(copy) / "history" / "card" / c["id"]
    assert {p.name: p.read_bytes() for p in restored.iterdir()} == before
    assert len(client.get(f"/api/worlds/{copy}/history/card/{c['id']}").json()["versions"]) == 2


def test_a_backup_with_a_broken_version_is_refused_by_name(client, world):
    from test_restore import zip_bytes, upload
    c = card(client, world)
    patch(client, world, c["id"], title="Second")
    record = backups.create("manual")
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        entries = {n: archive.read(n) for n in archive.namelist() if n != "manifest.json"}
    bad = f"worlds/{world['id']}/history/card/{c['id']}/20260101-000000-000-r1.json"
    entries[bad] = b'{"not": "a card"}'
    answer = upload(client, zip_bytes(entries))
    name = answer.json()["name"]
    job = run(name, [{"world": world["id"], "mode": "new"}])
    report = job.report["worlds"][0]
    assert not report["ok"] and any("history/card" in p for p in report["problems"])


def test_history_goes_when_its_item_leaves_the_trash_for_good(client, world, clock):
    c = card(client, world)
    patch(client, world, c["id"], title="Second")
    lang = client.post(api(world, "/languages"), data={"name": "Testlang", "script": "vellum"}).json()
    word = client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "zub"}).json()["word"]
    client.patch(api(world, f"/languages/{lang['id']}/words/{word['id']}"), json={"pronunciation": "zz"})
    assert versions(world, "card", c["id"]) and versions(world, "word", word["id"])
    entry = client.delete(api(world, f"/cards/{c['id']}")).json()["trash"]
    assert versions(world, "card", c["id"])  # in the trash: its history waits with it
    client.delete(api(world, f"/trash/{entry}"))
    assert not history.item_dir(world["id"], "card", c["id"]).exists()
    entry = client.delete(api(world, f"/documents/{lang['id']}")).json()["trash"]
    client.delete(api(world, f"/trash/{entry}"))
    assert not history.item_dir(world["id"], "word", word["id"]).exists()


def test_a_card_back_from_the_trash_as_a_copy_gets_a_copy_of_its_history(client, world, data_dir):
    c = card(client, world)
    patch(client, world, c["id"], title="Second")
    kept = versions(world, "card", c["id"])
    entry = client.delete(api(world, f"/cards/{c['id']}")).json()["trash"]
    atomic.write_json(paths.card_file(world["id"], c["id"]), {"id": c["id"], "type": "character", "title": "Taken"})  # forced
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["as_copy"]
    assert versions(world, "card", result["id"]) == kept and versions(world, "card", c["id"]) == kept


# --- what a version says about a card's images (P1) ---

def _with_images(client, world, names=("a.png", "b.png", "c.png")):
    from conftest import build_png
    c = card(client, world)
    for name in names:
        client.post(api(world, f"/cards/{c['id']}/images"), files={"file": (name, build_png(), "image/png")})
    return client.get(api(world, f"/cards/{c['id']}")).json()["card"]


def _version_naming(client, world, card_id, test):
    for v in client.get(api(world, f"/history/card/{card_id}")).json()["versions"]:
        if test(client.get(api(world, f"/history/card/{card_id}/{v['name']}")).json()["version"]):
            return v["name"]
    raise AssertionError("no such version")


def test_restoring_brings_back_captions_order_and_hero_and_keeps_images_added_since(client, world, clock):
    from conftest import build_png
    c = _with_images(client, world)
    url = api(world, f"/cards/{c['id']}")
    a, b, d = [i["id"] for i in c["images"]]
    client.patch(f"{url}/images/{a}", json={"caption": "first words"})
    client.put(f"{url}/hero", json={"image_id": b})
    clock(400)
    patch(client, world, c["id"], title="Next")  # keeps the version with that caption and hero
    clock(400)
    client.patch(f"{url}/images/{a}", json={"caption": "later words"})
    client.put(f"{url}/images/order", json={"ids": [d, b, a]})
    client.put(f"{url}/hero", json={"image_id": d})
    client.post(f"{url}/images", files={"file": ("new.png", build_png(), "image/png")})
    now = client.get(url).json()["card"]
    added = now["images"][-1]["id"]

    name = _version_naming(client, world, c["id"], lambda v: v["images"] and v["images"][0]["caption"] == "first words" and v["hero_image"] == b)
    answer = client.post(api(world, f"/history/card/{c['id']}/{name}/restore"), json={"base_revision": now["revision"]}).json()
    item = answer["item"]
    assert [i["id"] for i in item["images"]] == [a, b, d, added]  # the version's order, then what's newer
    assert item["images"][0]["caption"] == "first words" and item["hero_image"] == b
    assert answer["notes"] == []
    assert client.get(f"/worlds/{world['id']}/cards/{c['id']}/images/{added}").status_code == 200


def test_restoring_brings_trashed_images_back_and_names_those_removed_for_good(client, world, clock):
    from app.storage import trash
    c = _with_images(client, world)
    url = api(world, f"/cards/{c['id']}")
    a, b, d = [i["id"] for i in c["images"]]
    client.patch(f"{url}/images/{a}", json={"caption": "kept words"})
    client.patch(f"{url}/images/{b}", json={"caption": "lost words"})
    clock(400)
    client.delete(f"{url}/images/{a}")  # keeps the version naming all three, whatever its age
    second = client.delete(f"{url}/images/{b}").json()["trash"]
    assert client.delete(api(world, f"/trash/{second}")).status_code == 204  # b is gone for good
    now = client.get(url).json()["card"]
    assert [i["id"] for i in now["images"]] == [d] and len(client.get(api(world, "/trash")).json()["items"]) == 1

    name = _version_naming(client, world, c["id"], lambda v: len(v["images"]) == 3)
    answer = client.post(api(world, f"/history/card/{c['id']}/{name}/restore"), json={"base_revision": now["revision"]}).json()
    assert [i["id"] for i in answer["item"]["images"]] == [a, d]
    assert answer["item"]["images"][0]["caption"] == "kept words"
    assert len(answer["notes"]) == 1 and "lost words" in answer["notes"][0] and "for good" in answer["notes"][0]
    assert client.get(f"/worlds/{world['id']}/cards/{c['id']}/images/{a}").status_code == 200  # the file is back
    assert client.get(api(world, "/trash")).json()["items"] == []  # and its entry gone
    assert trash.take_image_back(world["id"], c["id"], "no-such-image") is None


def test_an_older_version_with_no_images_key_leaves_the_images_as_they_are(client, world, clock):
    c = _with_images(client, world, ["a.png"])
    assert history._images_of_version(world["id"], c["id"], {}, __import__("app.models", fromlist=["Card"]).Card.model_validate(c), []) == (c["images"], c["hero_image"])


# --- notes on a canvas (P2) ---

def test_a_version_of_a_canvas_brings_its_notes_back(client, world, clock):
    canvas = client.post(api(world, "/documents"), json={"kind": "canvas", "title": "Board"}).json()
    url = api(world, f"/documents/{canvas['id']}")
    item = client.post(url + "/notes", json={"notes": [{"text": "first words", "x": 1, "y": 2}]}).json()["item_ids"][0]
    clock(400)
    client.post(url + "/items/remove", json={"ids": [item]})  # removing keeps the version, whatever its age
    now = client.get(url).json()
    assert now["data"]["items"] == []
    with_note = next(v for v in client.get(api(world, f"/history/document/{canvas['id']}")).json()["versions"]
                     if client.get(api(world, f"/history/document/{canvas['id']}/{v['name']}")).json()["version"]["data"]["items"])
    answer = client.post(api(world, f"/history/document/{canvas['id']}/{with_note['name']}/restore"), json={"base_revision": now["revision"]})
    assert answer.status_code == 200, answer.text
    assert [(i["text"], i["x"]) for i in answer.json()["item"]["data"]["items"]] == [("first words", 1)]


def test_summaries_read_schema_two_and_three_cards_alike():
    from app.schema_upgrade import upgrade_card
    old2 = {"id": "c1", "type": "character", "title": "T", "sections": [
        {"id": "s1", "heading": "One", "body": "zub"}, {"id": "s2", "heading": "", "body": "plok"}]}
    new2 = {**old2, "sections": [{"id": "s1", "heading": "One", "body": "vend"}, {"id": "s2", "heading": "", "body": "plok"}]}
    three = upgrade_card(old2)
    changed3 = upgrade_card(new2)
    same = history.summarise("card", old2, new2)
    assert same == "1 section changed."
    assert history.summarise("card", three, changed3) == same
    assert history.summarise("card", old2, changed3) == same
    assert history.summarise("card", old2, three) == "No visible change."
    widths = {**three, "body": [{**three["body"][0], "widths": [0.5]}, three["body"][1]]}
    assert history.summarise("card", three, widths) == "Layout changed."
    swapped = {**three, "body": [three["body"][1], three["body"][0]]}
    assert history.summarise("card", three, swapped) == "Sections reordered."
