"""The trash (storage/trash.py): every kind of delete goes to the trash and comes
back exactly, with what it took out of other items put back unless a newer edit
is in the way; ids taken meanwhile; purging after 60 days; and nothing in the
trash ever showing as live. Placeholder strings only, in throwaway folders."""

import json
import zipfile
from datetime import datetime, timedelta

from blocks import text_row
from conftest import build_font, build_png
from test_backups import seed

from app.storage import atomic, backups, paths, trash


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def bare(doc):
    """A document's or card's content, without what every save changes."""
    return {k: v for k, v in doc.items() if k not in ("revision", "updated_at")}


def everything_naming(client, world, card_id):
    """A world whose other items name one card in every way a delete sweeps, the
    card first wherever order counts (so it must go back in its place)."""
    other = client.post(api(world, "/cards"), json={"type": "character", "title": "Holder"}).json()
    client.post(api(world, f"/cards/{other['id']}/links"), json={"target_card_id": card_id, "relation": "ally-of"})
    world_types = client.get(api(world, "/card-types")).json()
    character = next(t for t in world_types if t["id"] == "character")
    fields = list(character["fields"])  # each property sent back whole (options and all)
    fields.append({"label": "Leader", "kind": "card_ref"})
    answer = client.put(api(world, "/card-types/character"), json={"name": character["name"], "icon": character["icon"], "fields": fields})
    assert answer.status_code == 200, answer.text
    leader = next(f["key"] for f in answer.json()["fields"] if f["label"] == "Leader")
    assert client.patch(api(world, f"/cards/{other['id']}"), json={"fields": {leader: card_id}}).status_code == 200

    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "History"}).json()
    entry = client.post(api(world, f"/documents/{timeline['id']}/entries"),
                        json={"title": "Event", "card_id": card_id, "place_id": card_id, "start": {"era": "year", "year": 3}}).json()["entry_id"]
    answer = client.patch(api(world, f"/documents/{timeline['id']}"), json={"data": {
        "overlay_cards": [{"card_id": card_id, "birth": "", "death": ""}, {"card_id": other["id"], "birth": "", "death": ""}],
        "overlay_dismissed": [f"before-birth|{card_id}|entry:{entry}", "two-places|someone-else|x|y"]}})
    assert answer.status_code == 200, answer.text
    plan = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Plan"}).json()
    chapter = client.post(api(world, f"/documents/{plan['id']}/chapters"), json={"title": "One"}).json()["chapter_id"]
    client.post(api(world, f"/documents/{plan['id']}/scenes"), json={"chapter_id": chapter, "title": "A", "pov": card_id, "place": card_id,
                                                                    "cards": [card_id, other["id"]]})
    canvas = client.post(api(world, "/documents"), json={"kind": "canvas", "title": "Board"}).json()
    client.post(api(world, f"/documents/{canvas['id']}/items"), json={"cards": [{"card_id": card_id, "x": 30, "y": 40},
                                                                              {"card_id": other["id"], "x": 1, "y": 2}]})
    return {"other": other["id"], "leader": leader, "timeline": timeline["id"], "plan": plan["id"], "canvas": canvas["id"]}


def snapshot_of(client, world, ids, card_id):
    out = {"other": bare(client.get(api(world, f"/cards/{ids['other']}")).json()["card"])}
    for key in ("timeline", "plan", "canvas"):
        out[key] = client.get(api(world, f"/documents/{ids[key]}")).json()["data"]
    return out


# --- every kind, there and back ---

def test_a_card_and_everything_naming_it_come_back_exactly(client, world, data_dir):
    card_ids = seed(client, world)
    card_id = card_ids[0]  # it has a picture
    ids = everything_naming(client, world, card_id)
    before_card = bare(client.get(api(world, f"/cards/{card_id}")).json()["card"])
    before = snapshot_of(client, world, ids, card_id)
    pictures = sorted(p.name for p in paths.card_images_dir(world["id"], card_id).iterdir())

    answer = client.delete(api(world, f"/cards/{card_id}"))
    assert answer.status_code == 200
    entry = answer.json()["trash"]
    gone = snapshot_of(client, world, ids, card_id)
    assert gone["other"]["links"] == [] and gone["other"]["fields"][ids["leader"]] == ""
    assert gone["plan"] != before["plan"] and gone["canvas"]["items"] != before["canvas"]["items"]
    assert not paths.card_file(world["id"], card_id).exists() and not paths.card_images_dir(world["id"], card_id).exists()
    record = json.loads((trash.world_trash(world["id"]) / entry / "record.json").read_text(encoding="utf-8"))
    assert record["complete"] and record["kind"] == "card" and record["title"] == "Card 0"
    assert sorted(f["type"] for f in record["fragments"]) == sorted(
        ["card_link", "card_field", "timeline_entry", "timeline_entry", "timeline_overlay", "timeline_dismissal",
         "scene_role", "scene_role", "scene_present", "canvas_item"])
    listed = client.get(api(world, "/trash")).json()["items"]
    assert [(i["entry"], i["kind"], i["title"], i["fragments"]) for i in listed] == [(entry, "card", "Card 0", 10)]
    assert listed[0]["purge_at"] > listed[0]["deleted_at"]

    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result == {**result, "kind": "card", "id": card_id, "title": "Card 0", "as_copy": False, "restored": 10, "missed": []}
    assert bare(client.get(api(world, f"/cards/{card_id}")).json()["card"]) == before_card
    assert sorted(p.name for p in paths.card_images_dir(world["id"], card_id).iterdir()) == pictures
    after = snapshot_of(client, world, ids, card_id)
    assert after["other"]["links"] == before["other"]["links"] and after["other"]["fields"] == before["other"]["fields"]
    for key in ("timeline", "plan", "canvas"):
        assert after[key] == before[key], key  # every fragment back in its place, order included
    assert client.get(api(world, "/trash")).json()["items"] == []


def test_newer_edits_are_never_overwritten_and_what_wasnt_put_back_is_said(client, world):
    card_ids = seed(client, world)
    card_id = card_ids[0]
    ids = everything_naming(client, world, card_id)
    entry = client.delete(api(world, f"/cards/{card_id}")).json()["trash"]
    # Meanwhile: the Leader now names another card, the scene has another point of view, the canvas is deleted.
    client.patch(api(world, f"/cards/{ids['other']}"), json={"fields": {ids["leader"]: card_ids[1]}})
    plan = client.get(api(world, f"/documents/{ids['plan']}")).json()
    scene = plan["data"]["chapters"][0]["scenes"][0]
    client.patch(api(world, f"/documents/{ids['plan']}/scenes/{scene['id']}"), json={"pov": card_ids[2]})
    client.delete(api(world, f"/documents/{ids['canvas']}"))

    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert sorted(result["missed"]) == sorted([
        "“Holder”'s Leader: it now holds another card, so it was left as it is",
        "Scene 1.1 in “Plan”'s point of view: it now has another point of view, so it was left as it is",
        "Its place on the canvas “Board”: that document is gone",
    ])
    assert result["restored"] == 7
    other = client.get(api(world, f"/cards/{ids['other']}")).json()["card"]
    assert other["fields"][ids["leader"]] == card_ids[1] and other["links"][0]["target_card_id"] == card_id
    scene = client.get(api(world, f"/documents/{ids['plan']}")).json()["data"]["chapters"][0]["scenes"][0]
    assert scene["pov"] == card_ids[2] and scene["place"] == card_id and scene["cards"][0] == card_id  # back in its place


def test_a_card_whose_id_was_taken_comes_back_as_a_copy(client, world):
    card_ids = seed(client, world)
    other = client.post(api(world, "/cards"), json={"type": "character", "title": "Holder"}).json()
    client.post(api(world, f"/cards/{other['id']}/links"), json={"target_card_id": card_ids[1], "relation": "ally-of"})
    entry = client.delete(api(world, f"/cards/{card_ids[1]}")).json()["trash"]
    atomic.write_json(paths.card_file(world["id"], card_ids[1]), {"id": card_ids[1], "type": "character", "title": "Squatter"})
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["as_copy"] and result["id"] != card_ids[1] and "came back as a copy under a new id" in result["notes"][0]
    assert client.get(api(world, f"/cards/{result['id']}")).json()["card"]["title"] == "Card 1"
    assert client.get(api(world, f"/cards/{card_ids[1]}")).json()["card"]["title"] == "Squatter"
    links = client.get(api(world, f"/cards/{other['id']}")).json()["card"]["links"]
    assert [l["target_card_id"] for l in links] == [result["id"]]  # the link points at the copy


def test_documents_each_kind(client, world):
    seed(client, world)
    made = {}
    for kind in ("plan", "timeline", "canvas", "tree", "filter"):
        doc = client.post(api(world, "/documents"), json={"kind": kind, "title": f"A {kind}"}).json()
        made[kind] = client.get(api(world, f"/documents/{doc['id']}")).json()
    plan = made["plan"]["id"]
    client.post(api(world, f"/documents/{plan}/chapters"), json={"title": "Kept"})
    made["plan"] = client.get(api(world, f"/documents/{plan}")).json()
    for kind, doc in made.items():
        entry = client.delete(api(world, f"/documents/{doc['id']}")).json()["trash"]
        assert client.get(api(world, f"/documents/{doc['id']}")).status_code == 404
        item = next(i for i in client.get(api(world, "/trash")).json()["items"] if i["entry"] == entry)
        assert item["kind"] == "document" and item["doc_kind"] == kind
        result = client.post(api(world, f"/trash/{entry}/restore")).json()
        assert result["doc_kind"] == kind and result["id"] == doc["id"] and not result["as_copy"]
        assert client.get(api(world, f"/documents/{doc['id']}")).json() == doc  # byte for byte as it was


def test_a_word_and_its_links(client, world):
    lang = client.post(api(world, "/languages"), data={"name": "Testlang", "script": "vellum"}).json()
    other = client.post(api(world, "/languages"), data={"name": "Otherlang", "script": "vellum"}).json()
    zub = client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "zub"}).json()["word"]
    plok = client.post(api(world, f"/languages/{other['id']}/words"), json={"spelling": "plok"}).json()["word"]
    client.post(api(world, f"/languages/{other['id']}/words/{plok['id']}/relations"), json={"type": "derived_from", "target_word_id": zub["id"]})
    answer = client.delete(api(world, f"/languages/{lang['id']}/words/{zub['id']}")).json()
    assert answer["changed"] == [plok["id"]] and answer["trash"]
    assert client.get(api(world, f"/languages/{other['id']}/words/{plok['id']}")).json()["word"]["relations"] == []
    result = client.post(api(world, f"/trash/{answer['trash']}/restore")).json()
    assert result["kind"] == "word" and result["id"] == zub["id"] and result["restored"] == 1
    assert client.get(api(world, f"/languages/{other['id']}/words/{plok['id']}")).json()["word"]["relations"] == [
        {"type": "derived_from", "target_word_id": zub["id"]}]
    assert client.get(api(world, f"/languages/{lang['id']}/words/{zub['id']}")).json()["word"]["spelling"] == "zub"

    # A word whose language is gone can't come back until the language does.
    entry = client.delete(api(world, f"/languages/{lang['id']}/words/{zub['id']}")).json()["trash"]
    lang_entry = client.delete(api(world, f"/documents/{lang['id']}")).json()["trash"]
    refused = client.post(api(world, f"/trash/{entry}/restore"))
    assert refused.status_code == 422 and "Restore the language first" in refused.json()["detail"]
    client.post(api(world, f"/trash/{lang_entry}/restore"))
    assert client.post(api(world, f"/trash/{entry}/restore")).status_code == 200


def test_a_large_language_with_files_and_links_comes_back_whole(client, world, data_dir):
    lang = client.post(api(world, "/languages"), data={"name": "Biglang", "script": "font"}, files={
        "icon": ("i.png", build_png(), "image/png"), "font": ("f.ttf", build_font(), "font/ttf")}).json()
    other = client.post(api(world, "/languages"), data={"name": "Otherlang", "script": "vellum"}).json()
    lines = "\n".join(f"word{n} = placeholder {n}" for n in range(300))
    assert client.post(api(world, f"/languages/{lang['id']}/words/import"), json={"text": lines, "dry_run": False}).status_code == 200
    words = client.get(api(world, f"/languages/{lang['id']}/words")).json()
    words = words if isinstance(words, list) else words["words"]
    assert len(words) == 300
    first, second = words[0]["id"], words[1]["id"]
    client.post(api(world, f"/languages/{lang['id']}/words/{first}/relations"), json={"type": "related_to", "target_word_id": second})
    outsider = client.post(api(world, f"/languages/{other['id']}/words"), json={"spelling": "plok"}).json()["word"]
    client.post(api(world, f"/languages/{other['id']}/words/{outsider['id']}/relations"), json={"type": "derived_from", "target_word_id": first})
    folder = paths.language_dir(world["id"], lang["id"])
    before = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    doc_before = client.get(api(world, f"/documents/{lang['id']}")).json()

    entry = client.delete(api(world, f"/documents/{lang['id']}")).json()["trash"]
    assert not folder.exists() and client.get(api(world, "/words")).json() == [] or all(
        w["language_id"] != lang["id"] for w in client.get(api(world, "/words")).json())
    item = next(i for i in client.get(api(world, "/trash")).json()["items"] if i["entry"] == entry)
    assert item["doc_kind"] == "language" and item["words"] == 300 and item["fragments"] == 1

    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["id"] == lang["id"] and not result["as_copy"] and result["restored"] == 1 and "With its 300 words." in result["notes"]
    assert {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before  # every word and file
    assert client.get(api(world, f"/documents/{lang['id']}")).json() == doc_before
    assert client.get(api(world, f"/languages/{other['id']}/words/{outsider['id']}")).json()["word"]["relations"] == [
        {"type": "derived_from", "target_word_id": first}]


def test_a_whole_world_and_one_whose_id_was_taken(client, world, data_dir):
    seed(client, world)
    before = sorted(p.relative_to(data_dir / world["id"]).as_posix() for p in (data_dir / world["id"]).rglob("*") if p.is_file())
    entry = client.delete(api(world)).json()["trash"]
    assert client.get("/api/worlds").json() == [] and not (data_dir / world["id"]).exists()
    listed = client.get(api({"id": "anything"}, "/trash")).json()["worlds"]
    assert [(w["entry"], w["kind"], w["title"]) for w in listed] == [(entry, "world", "Testworld")]
    result = client.post(f"/api/trash/worlds/{entry}/restore").json()
    assert result["id"] == world["id"] and not result["as_copy"]
    after = sorted(p.relative_to(data_dir / world["id"]).as_posix() for p in (data_dir / world["id"]).rglob("*") if p.is_file())
    assert after == before and [w["name"] for w in client.get("/api/worlds").json()] == ["Testworld"]

    entry = client.delete(api(world)).json()["trash"]
    (data_dir / world["id"]).mkdir()  # the id taken meanwhile (ids are random, so it's forced)
    result = client.post(f"/api/trash/worlds/{entry}/restore").json()
    assert result["as_copy"] and result["id"] != world["id"]
    assert json.loads((data_dir / result["id"] / "world.json").read_text(encoding="utf-8"))["id"] == result["id"]


# --- never live ---

def test_nothing_in_the_trash_shows_anywhere(client, world, data_dir):
    card_ids = seed(client, world)
    plan = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Plan"}).json()
    client.patch(api(world, f"/cards/{card_ids[2]}"), json={"body": [text_row("", "Card 0 placeholder")]})
    client.delete(api(world, f"/cards/{card_ids[0]}"))
    client.delete(api(world, f"/documents/{plan['id']}"))
    lang = next(d for d in client.get(api(world, "/documents")).json() if d["kind"] == "language")
    client.delete(api(world, f"/documents/{lang['id']}"))

    ids = {d["id"] for d in client.get(api(world, "/documents")).json()}
    assert not ids & {card_ids[0], plan["id"], lang["id"]}
    hits = client.get(api(world, "/search"), params={"q": "card 0"}).json()["hits"]
    assert not [h for h in hits if h["id"] == card_ids[0]]
    assert client.get(api(world, f"/cards/{card_ids[0]}")).status_code == 404
    assert client.get(api(world, f"/cards/{card_ids[0]}/mentions")).status_code == 404
    named = client.get(api(world, f"/cards/{card_ids[1]}/mentions")).json()  # a live card's sources leave the trashed one out
    assert card_ids[0] not in json.dumps(named)
    rows = client.post(api(world, "/filter"), json={"spec": {}}).json()["rows"]
    assert card_ids[0] not in {r["id"] for r in rows}
    relations = client.get(api(world, "/relations")).json()
    assert card_ids[0] not in {e["source"] for e in relations["edges"]} | {e["target"] for e in relations["edges"]}
    assert client.get(api(world, "/words")).json() == []
    record = backups.create("manual")
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        names = archive.namelist()
    assert not [n for n in names if "/trash/" in n]
    assert f"worlds/{world['id']}/cards/{card_ids[0]}.json" not in names
    from app import migrations
    assert not [p for _, p in migrations.pending() if "trash" in p.parts]


# --- removing for good ---

def test_purge_after_sixty_days_and_its_log(client, world, data_dir):
    card_ids = seed(client, world)
    old = client.delete(api(world, f"/cards/{card_ids[0]}")).json()["trash"]
    recent = client.delete(api(world, f"/cards/{card_ids[1]}")).json()["trash"]
    record_path = trash.world_trash(world["id"]) / old / "record.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["deleted_at"] = (datetime.now().astimezone() - timedelta(days=61)).isoformat(timespec="seconds")
    atomic.write_json(record_path, record)
    purged = trash.purge()
    assert [p["title"] for p in purged] == ["Card 0"]
    left = client.get(api(world, "/trash")).json()
    assert [i["entry"] for i in left["items"]] == [recent]
    assert left["purged"][0]["title"] == "Card 0" and left["purged"][0]["kind"] == "card"
    assert trash.purge() == []  # nothing more until it's 60 days old


def test_delete_forever_and_empty(client, world):
    card_ids = seed(client, world)
    a = client.delete(api(world, f"/cards/{card_ids[0]}")).json()["trash"]
    client.delete(api(world, f"/cards/{card_ids[1]}"))
    assert client.delete(api(world, f"/trash/{a}")).status_code == 204
    assert client.post(api(world, f"/trash/{a}/restore")).status_code == 404
    assert client.delete(api(world, "/trash")).json() == {"removed": 1}
    assert client.get(api(world, "/trash")).json()["items"] == []
    assert client.post(api(world, "/trash/../../x/restore")).status_code in (404, 405)


def test_an_interrupted_delete_still_restores_its_files_and_says_so(client, world):
    card_ids = seed(client, world)
    entry = trash.open_entry(world["id"], "card", card_ids[2], "Card 2")
    entry.move_in(f"cards/{card_ids[2]}.json")  # a crash before close()
    result = client.post(api(world, f"/trash/{entry.name}/restore")).json()
    assert result["id"] == card_ids[2] and any("interrupted" in n for n in result["notes"])
    assert client.get(api(world, f"/cards/{card_ids[2]}")).json()["card"]["title"] == "Card 2"


def test_a_language_whose_id_was_taken_comes_back_as_a_copy_with_everything_in_its_folder(client, world, data_dir):
    lang = client.post(api(world, "/languages"), data={"name": "Copylang", "script": "font"}, files={
        "font": ("f.ttf", build_font(), "font/ttf")}).json()
    first = client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "zub"}).json()["word"]["id"]
    second = client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "plok"}).json()["word"]["id"]
    client.post(api(world, f"/languages/{lang['id']}/words/{first}/relations"), json={"type": "related_to", "target_word_id": second})
    folder = paths.language_dir(world["id"], lang["id"])
    (folder / "extra.bin").write_bytes(b"placeholder")  # something this version doesn't know of: it must come along too
    files_before = {p.relative_to(folder / "files").as_posix(): p.read_bytes() for p in (folder / "files").rglob("*") if p.is_file()}

    entry = client.delete(api(world, f"/documents/{lang['id']}")).json()["trash"]
    folder.mkdir(parents=True)  # the id taken meanwhile (ids are random, so it's forced)
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["as_copy"] and result["id"] != lang["id"] and result["missed"] == []
    copy = paths.language_dir(world["id"], result["id"])
    words = client.get(api(world, f"/languages/{result['id']}/words")).json()
    words = words if isinstance(words, list) else words["words"]
    assert sorted(w["spelling"] for w in words) == ["plok", "zub"] and not {w["id"] for w in words} & {first, second}
    new_first = next(w["id"] for w in words if w["spelling"] == "zub")
    new_second = next(w["id"] for w in words if w["spelling"] == "plok")
    assert client.get(api(world, f"/languages/{result['id']}/words/{new_first}")).json()["word"]["relations"] == [
        {"type": "related_to", "target_word_id": new_second}]
    assert sorted(p.name for p in (copy / "words").iterdir()) == sorted([f"{new_first}.json", f"{new_second}.json"])
    assert {p.relative_to(copy / "files").as_posix(): p.read_bytes() for p in (copy / "files").rglob("*") if p.is_file()} == files_before
    assert (copy / "extra.bin").read_bytes() == b"placeholder"
    assert not (trash.world_trash(world["id"]) / entry).exists() and list(folder.iterdir()) == []


def test_files_that_cant_go_back_are_named_and_kept(client, world):
    card_ids = seed(client, world)
    entry = client.delete(api(world, f"/cards/{card_ids[0]}")).json()["trash"]
    stray = trash.world_trash(world["id"]) / entry / "stray" / "note.txt"
    stray.parent.mkdir()
    stray.write_bytes(b"placeholder")
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["id"] == card_ids[0] and client.get(api(world, f"/cards/{card_ids[0]}")).status_code == 200
    assert result["missed"] == ["These files couldn't go back and are still in the trash: stray/note.txt"]
    assert stray.read_bytes() == b"placeholder"
    item = next(i for i in client.get(api(world, "/trash")).json()["items"] if i["entry"] == entry)
    assert item["left"] == ["stray/note.txt"]
    again = client.post(api(world, f"/trash/{entry}/restore"))
    assert again.status_code == 422 and "restored already" in again.json()["detail"]
    assert client.get(api(world, f"/cards/{card_ids[0]}")).json()["card"]["title"] == "Card 0"  # untouched by the refusal
    assert client.delete(api(world, f"/trash/{entry}")).status_code == 204


def test_two_restores_of_one_entry_at_once_put_it_back_once(client, world):
    import threading
    card_ids = seed(client, world)
    entry = client.delete(api(world, f"/cards/{card_ids[0]}")).json()["trash"]
    outcomes, start = [], threading.Barrier(2)

    def go():
        start.wait()
        try:
            outcomes.append(trash.restore(world["id"], entry)["as_copy"])
        except trash.TrashNotFound:
            outcomes.append("gone")
    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes, key=str) == [False, "gone"]
    titles = [d["title"] for d in client.get(api(world, "/documents")).json() if d["kind"] == "card"]
    assert titles.count("Card 0") == 1


def test_with_no_world_left_the_deleted_ones_are_listed_on_their_own(client, world):
    entry = client.delete(api(world)).json()["trash"]
    assert client.get("/api/worlds").json() == []
    listed = client.get("/api/trash/worlds").json()
    assert listed["items"] == [] and [w["entry"] for w in listed["worlds"]] == [entry] and listed["purge_days"] == 60
    assert client.post(f"/api/trash/worlds/{entry}/restore").json()["id"] == world["id"]
    assert client.get("/api/trash/worlds").json()["worlds"] == []


def test_a_save_landing_after_its_world_was_deleted_never_brings_the_folder_back(client, world, data_dir):
    import pytest
    from app.storage import cards, lexicon
    card_ids = seed(client, world)
    card = cards.get_card(world["id"], card_ids[0])  # read just before the delete...
    lang = next(d for d in client.get(api(world, "/documents")).json() if d["kind"] == "language")
    word = lexicon.language_words(world["id"], lang["id"])[0]
    entry = client.delete(api(world)).json()["trash"]
    for late_save in (lambda: cards.save_card(world["id"], card), lambda: lexicon.save_word(world["id"], word)):
        with pytest.raises(atomic.WorldGone):
            late_save()  # ...saved just after it
    assert not (data_dir / world["id"]).exists()
    assert client.patch(api(world, f"/cards/{card_ids[0]}"), json={"title": "Late"}).status_code == 404
    assert client.post(f"/api/trash/worlds/{entry}/restore").json()["id"] == world["id"]  # the world as it was deleted
    assert client.get(api(world, f"/cards/{card_ids[0]}")).json()["card"]["title"] == "Card 0"


def test_saves_still_make_the_folders_a_live_world_needs(client, world, data_dir):
    import shutil
    card_ids = seed(client, world)
    shutil.rmtree(data_dir / world["id"] / "cards")  # a folder inside the world, not the world's own
    assert client.patch(api(world, f"/cards/{card_ids[1]}"), json={"title": "Placeholder"}).status_code in (200, 404)
    card = client.post(api(world, "/cards"), json={"type": "character", "title": "Fresh"}).json()
    assert (data_dir / world["id"] / "cards" / f"{card['id']}.json").is_file()
    picture = client.post(api(world, f"/cards/{card['id']}/images"), files={"file": ("p.png", build_png(), "image/png")})
    assert picture.status_code in (200, 201), picture.text
    assert (data_dir / world["id"] / "images" / card["id"]).is_dir()


# --- one image of a card (P1) ---

def _card_with_images(client, world, count=2):
    card = client.post(api(world, "/cards"), json={"type": "character", "title": "Holder"}).json()
    for n in range(count):
        client.post(api(world, f"/cards/{card['id']}/images"), files={"file": (f"p{n}.png", build_png(), "image/png")})
    return client.get(api(world, f"/cards/{card['id']}")).json()["card"]


def test_an_image_entry_uses_the_trash_retention_and_is_purged_with_the_rest(client, world):
    card = _card_with_images(client, world)
    image = card["images"][0]["id"]
    entry = client.delete(api(world, f"/cards/{card['id']}/images/{image}")).json()["trash"]
    listed = client.get(api(world, "/trash")).json()
    item = listed["items"][0]
    assert item["kind"] == "image" and item["entry"] == entry and listed["purge_days"] == trash.PURGE_DAYS
    assert datetime.fromisoformat(item["purge_at"]) - datetime.fromisoformat(item["deleted_at"]) == timedelta(days=trash.PURGE_DAYS)
    assert trash.purge() == []  # not yet

    path = trash.world_trash(world["id"]) / entry / "record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["deleted_at"] = (datetime.now().astimezone() - timedelta(days=trash.PURGE_DAYS + 1)).isoformat(timespec="seconds")
    atomic.write_json(path, record)
    assert [p["kind"] for p in trash.purge()] == ["image"]
    assert not (trash.world_trash(world["id"]) / entry).exists()
    assert client.get(api(world, "/trash")).json()["purged"][0]["kind"] == "image"


def test_an_images_card_must_be_back_before_the_image_can_be(client, world):
    card = _card_with_images(client, world)
    image = card["images"][0]["id"]
    entry = client.delete(api(world, f"/cards/{card['id']}/images/{image}")).json()["trash"]
    card_entry = client.delete(api(world, f"/cards/{card['id']}")).json()["trash"]

    refused = client.post(api(world, f"/trash/{entry}/restore"))
    assert refused.status_code == 422 and "Holder" in refused.json()["detail"] and "Restore the card first" in refused.json()["detail"]
    assert len(client.get(api(world, "/trash")).json()["items"]) == 2  # the entry stays

    client.post(api(world, f"/trash/{card_entry}/restore"))
    assert client.post(api(world, f"/trash/{entry}/restore")).status_code == 200
    assert [i["id"] for i in client.get(api(world, f"/cards/{card['id']}")).json()["card"]["images"]] == [i["id"] for i in card["images"]]


def test_an_image_deleted_for_good_is_gone_and_a_failed_delete_changes_nothing(client, world, monkeypatch):
    card = _card_with_images(client, world)
    first, second = [i["id"] for i in card["images"]]
    entry = client.delete(api(world, f"/cards/{card['id']}/images/{first}")).json()["trash"]
    assert client.delete(api(world, f"/trash/{entry}")).status_code == 204
    assert client.post(api(world, f"/trash/{entry}/restore")).status_code == 404

    from app.storage import images
    folder = paths.card_images_dir(world["id"], card["id"])
    files = sorted(p.name for p in folder.iterdir())
    real = images._save
    monkeypatch.setattr(images, "_save", lambda *a: (_ for _ in ()).throw(OSError("no room")))
    with __import__("pytest").raises(OSError):
        images.delete_image(world["id"], card["id"], second)
    monkeypatch.setattr(images, "_save", real)
    assert sorted(p.name for p in folder.iterdir()) == files
    assert client.get(api(world, "/trash")).json()["items"] == []
    assert [i["id"] for i in client.get(api(world, f"/cards/{card['id']}")).json()["card"]["images"]] == [second]


# --- a deleted card's places on maps ---

def a_map_naming(client, world, card_id, other_id=""):
    mid = client.post(api(world, "/maps"), json={"title": "Map 01"}).json()["id"]
    layers = [{"id": "layer-a", "name": "Layer A",
               "pins": [{"id": "pin-1", "x": 1, "y": 2, "name": "Pin A", "card_id": card_id}, {"id": "pin-2", "x": 3, "y": 4, "card_id": other_id}],
               "regions": [{"id": "region-1", "points": [[0, 0], [5, 0], [5, 5]], "card_id": card_id}],
               "paths": [{"id": "path-1", "points": [[0, 0], [5, 5]], "name": "Path A", "card_id": card_id}],
               "labels": [{"id": "label-1", "x": 1, "y": 1, "text": "Label A"}]},
              {"id": "layer-b", "pins": [{"id": "pin-3", "x": 1, "y": 1, "card_id": card_id}]}]
    assert client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"layers": layers}}).status_code == 200
    return mid


def card_ids_on(client, world, mid):
    layers = client.get(api(world, f"/maps/{mid}/overlays")).json()["layers"]
    return {item["id"]: item["card_id"] for layer in layers for key in ("pins", "regions", "paths") for item in layer[key]}


def test_deleting_a_card_unlinks_its_map_items_and_restoring_it_links_them_again(client, world):
    card_id, other_id = seed(client, world)[:2]
    mid = a_map_naming(client, world, card_id, other_id)
    before = client.get(api(world, f"/maps/{mid}/overlays")).json()
    entry = client.delete(api(world, f"/cards/{card_id}")).json()["trash"]
    assert card_ids_on(client, world, mid) == {"pin-1": "", "pin-2": other_id, "pin-3": "", "region-1": "", "path-1": ""}
    after = client.get(api(world, f"/maps/{mid}/overlays")).json()
    assert after["revision"] == before["revision"] + 1 and after["layers"][0]["pins"][0]["name"] == "Pin A"
    record = json.loads((trash.world_trash(world["id"]) / entry / "record.json").read_text(encoding="utf-8"))
    fragments = [f for f in record["fragments"] if f["type"] == "map_item"]
    assert sorted((f["layer"], f["kind"], f["item"]) for f in fragments) == [
        ("layer-a", "paths", "path-1"), ("layer-a", "pins", "pin-1"), ("layer-a", "regions", "region-1"), ("layer-b", "pins", "pin-3")]
    assert all(f["doc"] == mid for f in fragments)
    assert sorted(f["where"] for f in fragments) == sorted([
        "Pin “Pin A” on “Map 01”", "Region “unnamed” on “Map 01”", "Path “Path A” on “Map 01”", "Pin “unnamed” on “Map 01”"])

    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["missed"] == []
    assert card_ids_on(client, world, mid) == {"pin-1": card_id, "pin-2": other_id, "pin-3": card_id, "region-1": card_id, "path-1": card_id}
    restored = client.get(api(world, f"/maps/{mid}/overlays")).json()
    assert {**restored, "revision": 0} == {**before, "revision": 0}


def test_a_map_item_that_now_links_another_card_or_is_gone_is_left_alone_and_said(client, world):
    card_id, other_id = seed(client, world)[:2]
    mid = a_map_naming(client, world, card_id, other_id)
    entry = client.delete(api(world, f"/cards/{card_id}")).json()["trash"]
    # Meanwhile: a pin links another card, a region is taken away, a layer is removed.
    url = api(world, f"/maps/{mid}")
    overlays = client.get(url + "/overlays").json()
    overlays["layers"][0]["pins"][0]["card_id"] = other_id
    overlays["layers"][0]["regions"] = []
    overlays["layers"] = overlays["layers"][:1]
    assert client.put(url + "/overlays", json={"overlays": overlays}).status_code == 200
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert sorted(result["missed"]) == sorted([
        "Pin “Pin A” on “Map 01”: it now links another card, so it was left as it is",
        "Region “unnamed” on “Map 01”: that place on the map is gone",
        "Pin “unnamed” on “Map 01”: that place on the map is gone"])
    assert result["restored"] == 1
    assert card_ids_on(client, world, mid) == {"pin-1": other_id, "pin-2": other_id, "path-1": card_id}


def test_a_map_deleted_meanwhile_is_said_to_be_gone(client, world):
    card_id = seed(client, world)[0]
    mid = a_map_naming(client, world, card_id)
    entry = client.delete(api(world, f"/cards/{card_id}")).json()["trash"]
    client.delete(api(world, f"/documents/{mid}"))
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["restored"] == 0 and len(result["missed"]) == 4 and all("that map is gone" in m or "document is gone" in m for m in result["missed"])
