"""The document snapshot (storage/docsnapshot.py), on small worlds.

The cached document list must equal the old uncached one (every document file
read) before and after every kind of write and after files are changed by hand;
writes never read from the cache; a save during a sweep isn't undone; a cold
build is done once however many requests wait. Also /tags and card-dates, which
now read the card snapshot. Placeholder text only.
"""
import json
import os
import threading
import time

import pytest

from app import documents
from app.storage import cards as card_store
from app.storage import docs as doc_store
from app.storage import docsnapshot, paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def same(client, world):
    """The cached list, the endpoint's answer and the file-reading list all agree."""
    listed = client.get(api(world, "/documents")).json()
    assert listed == documents.list_documents(world["id"], cached=False)
    assert documents.list_documents(world["id"], cached=True) == listed
    cached = [d.model_dump(mode="json") for d in docsnapshot.docs(world["id"])]
    assert cached == [d.model_dump(mode="json") for d in doc_store.all_docs(world["id"])]
    return listed


def make(client, world, kind="timeline", title="Doc A", **extra):
    response = client.post(api(world, "/documents"), json={"kind": kind, "title": title, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def write_by_hand(path, raw, ahead=5):
    path.write_text(json.dumps(raw), encoding="utf-8")
    later = time.time() + ahead
    os.utime(path, (later, later))


def test_cached_equals_uncached_through_every_kind_of_write(client, world):
    same(client, world)
    a = make(client, world, title="Doc A")
    same(client, world)
    b = make(client, world, kind="canvas", title="Doc B")
    same(client, world)
    client.patch(api(world, f"/documents/{a['id']}"), json={"title": "Doc C"})
    same(client, world)
    entry = client.post(api(world, f"/documents/{a['id']}/entries"), json={"title": "Entry"}).json()["entry_id"]
    same(client, world)
    client.delete(api(world, f"/documents/{a['id']}/entries/{entry}"))
    same(client, world)
    copy = client.post(api(world, f"/documents/{a['id']}/duplicate")).json()
    listed = same(client, world)
    assert copy["id"] in [d["id"] for d in listed]
    trashed = client.delete(api(world, f"/documents/{b['id']}")).json()["trash"]
    listed = same(client, world)
    assert b["id"] not in [d["id"] for d in listed]
    assert client.post(api(world, f"/trash/{trashed}/restore")).status_code == 200
    listed = same(client, world)
    assert b["id"] in [d["id"] for d in listed]
    language = client.post(api(world, "/languages"), data={"name": "Lang A", "script": "vellum"}).json()
    listed = same(client, world)
    assert language["id"] in [d["id"] for d in listed]
    assert client.delete(api(world, f"/documents/{language['id']}")).status_code == 200
    listed = same(client, world)
    assert language["id"] not in [d["id"] for d in listed]


def test_equal_titles_are_ordered_by_id_in_both_paths(client, world, data_dir):
    first = make(client, world, title="Same")
    raw = json.loads(paths.document_file(world["id"], first["id"]).read_text(encoding="utf-8"))
    for doc_id in ("zzz-same", "aaa-same"):
        write_by_hand(paths.document_file(world["id"], doc_id), {**raw, "id": doc_id})
    ids = [d.id for d in docsnapshot.docs(world["id"])]
    assert ids == sorted(ids) and ids == [d.id for d in doc_store.all_docs(world["id"])]


def test_hand_edits_show_on_the_very_next_request(client, world, data_dir):
    doc = make(client, world, title="Doc A")
    client.get(api(world, "/documents"))  # warm
    path = paths.document_file(world["id"], doc["id"])

    raw = json.loads(path.read_text(encoding="utf-8"))
    write_by_hand(path, {**raw, "title": "Edited by hand"})
    assert [d["title"] for d in client.get(api(world, "/documents")).json() if d["id"] == doc["id"]] == ["Edited by hand"]

    write_by_hand(paths.document_file(world["id"], "handmade-000001"), {**raw, "id": "handmade-000001", "title": "Handmade"})
    assert "handmade-000001" in [d["id"] for d in client.get(api(world, "/documents")).json()]
    same(client, world)

    path.unlink()
    assert doc["id"] not in [d["id"] for d in client.get(api(world, "/documents")).json()]
    same(client, world)


def test_a_non_json_file_and_a_subfolder_are_ignored(client, world, data_dir, monkeypatch):
    make(client, world, title="Doc A")
    folder = paths.documents_dir(world["id"])
    (folder / "notes.txt").write_text("not a document", encoding="utf-8")
    (folder / "strange.json").write_text(json.dumps({"id": "strange", "kind": "nonsense", "title": "X"}), encoding="utf-8")
    (folder / "maps").mkdir()
    (folder / "maps" / "inner.json").write_text(json.dumps({"id": "inner", "kind": "timeline", "title": "Inner"}), encoding="utf-8")
    opened = []
    real = docsnapshot.read_json
    monkeypatch.setattr(docsnapshot, "read_json", lambda path: opened.append(path.name if hasattr(path, "name") else str(path)) or real(path))
    assert [d.title for d in docsnapshot.docs(world["id"])] == ["Doc A"]
    assert "notes.txt" not in opened and "inner.json" not in opened
    opened.clear()
    docsnapshot.docs(world["id"])
    assert opened == []  # skipped files aren't re-read while their time and size stay put
    same(client, world)


def test_writes_never_read_from_the_doc_cache(client, world, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a write read from the document snapshot")

    a = make(client, world, title="Doc A")  # exists before the cache is made to refuse
    for name in ("docs", "get", "_sweep", "version"):
        monkeypatch.setattr(docsnapshot, name, refuse)
    base = api(world)
    assert client.post(base + "/documents", json={"kind": "canvas", "title": "Doc B"}).status_code == 201
    assert client.patch(base + f"/documents/{a['id']}", json={"title": "Doc C"}).status_code == 200
    entry = client.post(base + f"/documents/{a['id']}/entries", json={"title": "Entry"})
    assert entry.status_code == 201
    assert client.post(base + f"/documents/{a['id']}/duplicate").status_code == 201
    assert client.delete(base + f"/documents/{a['id']}").status_code == 200


def test_a_save_during_a_sweep_is_not_undone(client, world, monkeypatch):
    doc = make(client, world, title="Doc A")
    docsnapshot.reset()
    real = docsnapshot.read_json
    saved = threading.Event()

    def slow_read(path):
        result = real(path)
        if str(path).endswith(f"{doc['id']}.json") and not saved.is_set():
            fresh = doc_store.get_doc(world["id"], doc["id"])
            fresh.title = "Saved meanwhile"
            doc_store.save_doc(world["id"], fresh)  # lands while the sweep is reading
            saved.set()
        return result

    monkeypatch.setattr(docsnapshot, "read_json", slow_read)
    docsnapshot.docs(world["id"])
    assert docsnapshot.get(world["id"], doc["id"]).title == "Saved meanwhile"


def test_a_cold_build_is_done_once_however_many_wait(client, world, monkeypatch):
    for n in range(5):
        make(client, world, title=f"Doc {n}")
    docsnapshot.reset()
    reads = []
    real = docsnapshot.read_json
    monkeypatch.setattr(docsnapshot, "read_json", lambda path: reads.append(path) or real(path))
    threads = [threading.Thread(target=docsnapshot.docs, args=(world["id"],)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(reads) == len(list(paths.documents_dir(world["id"]).glob("*.json")))  # one build, not eight


def test_tags_and_card_dates_match_the_file_readers(client, world, data_dir):
    from app import tags as tag_rules, timelines
    from app.storage import worlds as world_store
    w = world["id"]
    hero = client.post(api(world, "/card-types"), json={"name": "Hero", "fields": [{"label": "Born", "kind": "world_date"}]}).json()
    key = hero["fields"][0]["key"]
    client.put(api(world, "/calendar"), json={"eras": [{"id": "year", "name": "First Age", "short": "FA", "length": 1200}],
                                              "months": [{"name": "Month", "days": 30}]})
    timeline = make(client, world, title="Doc A")
    url = api(world, f"/documents/{timeline['id']}")
    client.patch(url, json={"data": {"card_dates": [key]}})

    def check():
        old_tags = {"tags": tag_rules.groups(c.tags for c in card_store.all_cards(w))}
        assert client.get(api(world, "/tags")).json() == old_tags
        old_dates = {
            "fields": [{"key": k, "label": v} for k, v in timelines.date_field_keys(world_store.get_world(w)).items()],
            "items": timelines.card_dates(world_store.get_world(w), card_store.all_cards(w), [key]),
        }
        assert client.get(url + "/card-dates").json() == old_dates
        return old_tags, old_dates

    assert check()[0] == {"tags": []}
    one = client.post(api(world, "/cards"), json={"type": hero["id"], "title": "Card 0001", "tags": ["Alpha", "beta"],
                                                  "fields": {key: {"era": "year", "year": 5}}}).json()
    two = client.post(api(world, "/cards"), json={"type": hero["id"], "title": "Card 0002", "tags": ["alpha"]}).json()
    tags, dates = check()
    assert [g["count"] for g in tags["tags"]] == [2, 1] and len(dates["items"]) == 1
    client.patch(api(world, f"/cards/{two['id']}"), json={"tags": ["Gamma"], "fields": {key: {"era": "year", "year": 9}}})
    tags, dates = check()
    assert len(dates["items"]) == 2

    path = paths.card_file(w, one["id"])  # edited by hand
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["tags"] = ["Handmade"]
    raw["fields"] = {}
    write_by_hand(path, raw)
    tags, dates = check()
    assert "Handmade" in [g["tag"] for g in tags["tags"]] and len(dates["items"]) == 1
    assert client.get(api(world, "/tags")).status_code == 200
    assert client.get(url + "/card-dates").status_code == 200
    assert client.get(api(world, f"/documents/{hero['id']}/card-dates")).status_code in (404, 422)
