"""F3 (B): GET /cards/{id} and GET /documents served from the card snapshot.

On the synthetic world (tests/synthetic_world.py, 2,000 cards), the cached
answers must equal the old uncached ones (every card file read) before and after
every kind of write, and after files are changed by hand. Writes must never read
from the cache, and a cold build is done once however many requests wait for it.
Placeholder text only.
"""
import json
import os
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import documents, search
from app.storage import cards as card_store
from app.storage import changes, docsnapshot, paths, snapshot
from tests.blocks import text_row
from tests.conftest import build_png

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    """The synthetic world, built once for this module (about 30 s)."""
    from tests import synthetic_world
    data = tmp_path_factory.mktemp("big") / "data" / "worlds"
    old = paths.DATA_DIR
    world_id = synthetic_world.build(data)
    snapshot.reset()
    docsnapshot.reset()
    changes.reset()
    search.reset()
    from app.main import app
    with TestClient(app) as client:
        yield client, world_id, data
    paths.DATA_DIR = old
    snapshot.reset()
    docsnapshot.reset()
    search.reset()


def same(client, w, card_ids):
    """The cached answers equal the uncached ones, for the list and these cards."""
    listed = client.get(f"/api/worlds/{w}/documents").json()
    assert listed == documents.list_documents(w, cached=False)
    for card_id in card_ids:
        got = client.get(f"/api/worlds/{w}/cards/{card_id}").json()
        assert got == documents.card_payload(w, card_id, cached=False), card_id
    return listed


def related_pair(w):
    cards = card_store.all_cards(w)
    holder = next(c for c in cards if c.links)
    return holder, holder.links[0].target_card_id


def test_cached_reads_equal_uncached_through_every_kind_of_write(big):
    client, w, data = big
    base = f"/api/worlds/{w}"
    holder, target = related_pair(w)
    timeline = next(d for d in client.get(f"{base}/documents").json() if d["kind"] == "timeline")
    language = next(d for d in client.get(f"{base}/documents").json() if d["kind"] == "language")
    watch = [holder.id, target]
    same(client, w, watch)

    # Card edit.
    client.patch(f"{base}/cards/{holder.id}", json={"title": "Renamed holder", "body": [text_row("", "x")]})
    same(client, w, watch)
    # Create, then link to it, unlink, delete.
    new = client.post(f"{base}/cards", json={"type": "character", "title": "Newcomer"}).json()
    watch.append(new["id"])
    same(client, w, watch)
    client.post(f"{base}/cards/{holder.id}/links", json={"target_card_id": new["id"], "relation": "ally-of"})
    same(client, w, watch)  # the newcomer's backlinks gain the holder
    client.request("DELETE", f"{base}/cards/{holder.id}/links", json={"target_card_id": new["id"], "relation": "ally-of"})
    same(client, w, watch)
    # Image upload, hero change, image delete.
    image = client.post(f"{base}/cards/{new['id']}/images", files={"file": ("p.png", build_png(), "image/png")}).json()
    same(client, w, watch)
    client.put(f"{base}/cards/{new['id']}/hero", json={"image_id": image["id"]})
    listed = same(client, w, watch)
    assert next(d for d in listed if d["id"] == new["id"])["thumb"]
    client.put(f"{base}/cards/{new['id']}/hero", json={"image_id": ""})
    client.delete(f"{base}/cards/{new['id']}/images/{image['id']}")
    same(client, w, watch)
    # Folder move.
    folder = client.post(f"{base}/folders", json={"name": "Moved here"}).json()
    client.patch(f"{base}/cards/{new['id']}", json={"folder_id": folder["id"]})
    same(client, w, watch)
    # Card type edit.
    character = next(t for t in client.get(f"{base}/card-types").json() if t["id"] == "character")
    client.put(f"{base}/card-types/character", json={**character, "name": "Persona"})
    same(client, w, watch)
    # Timeline entry about a watched card: its "On timelines" changes.
    entry = client.post(f"{base}/documents/{timeline['id']}/entries", json={"card_id": new["id"]}).json()["entry_id"]
    payload = same(client, w, watch)
    assert client.get(f"{base}/cards/{new['id']}").json()["timelines"][0]["entry_id"] == entry
    client.delete(f"{base}/documents/{timeline['id']}/entries/{entry}")
    same(client, w, watch)
    # Language and word changes: the language's word count in the list.
    client.post(f"{base}/languages/{language['id']}/words", json={"spelling": "freshword"})
    listed = same(client, w, watch)
    client.patch(f"{base}/documents/{language['id']}", json={"title": "Renamed language"})
    same(client, w, watch)
    # Tag manager (many cards at once).
    tag = next(c for c in card_store.all_cards(w) if c.tags).tags[0]
    client.post(f"{base}/tags/apply", json={"changes": {tag: "Retagged"}})
    same(client, w, watch)
    # Deleting a card that others link to sweeps their links.
    client.delete(f"{base}/cards/{target}")
    watch.remove(target)
    same(client, w, watch)
    assert payload is not None


def test_hand_edits_show_on_the_very_next_request(big):
    client, w, data = big
    base = f"/api/worlds/{w}"
    card = card_store.all_cards(w)[5]
    client.get(f"{base}/documents")
    client.get(f"{base}/cards/{card.id}")  # both warm
    path = data / w / "cards" / f"{card.id}.json"

    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["title"] = "Edited by hand"
    path.write_text(json.dumps(raw), encoding="utf-8")
    later = time.time() + 5
    os.utime(path, (later, later))
    assert client.get(f"{base}/cards/{card.id}").json()["card"]["title"] == "Edited by hand"
    assert next(d for d in client.get(f"{base}/documents").json() if d["id"] == card.id)["title"] == "Edited by hand"
    assert [h["title"] for h in client.get(f"{base}/search", params={"q": "edited by hand"}).json()["hits"]] == ["Edited by hand"]

    # A file added by hand, and one removed by hand.
    copy = dict(raw, id="handmade-000001", title="Handmade")
    (data / w / "cards" / "handmade-000001.json").write_text(json.dumps(copy), encoding="utf-8")
    assert any(d["id"] == "handmade-000001" for d in client.get(f"{base}/documents").json())
    path.unlink()
    assert not any(d["id"] == card.id for d in client.get(f"{base}/documents").json())
    same(client, w, ["handmade-000001"])


def test_writes_never_read_from_the_cache(big, monkeypatch):
    client, w, data = big
    base = f"/api/worlds/{w}"

    def refuse(*args, **kwargs):
        raise AssertionError("a write read from the snapshot")

    for name in ("cards", "get", "version"):
        monkeypatch.setattr(snapshot, name, refuse)
    holder, target = related_pair(w)
    assert client.patch(f"{base}/cards/{holder.id}", json={"title": "Write only"}).status_code == 200
    assert client.post(f"{base}/cards/{target}/links", json={"target_card_id": holder.id, "relation": "related-to"}).status_code == 200
    new = client.post(f"{base}/cards", json={"type": "place", "title": "Write only too"}).json()
    assert client.post(f"{base}/cards/{new['id']}/images", files={"file": ("p.png", build_png(), "image/png")}).status_code == 201
    assert client.post(f"{base}/tags/apply", json={"changes": {"Retagged": "Again"}}).status_code == 200
    assert client.delete(f"{base}/cards/{new['id']}").status_code == 200  # moved to the trash (B3)


def test_a_cold_build_is_done_once_however_many_wait(big, monkeypatch):
    client, w, data = big
    snapshot.reset()
    docsnapshot.reset()
    reads = []
    real = snapshot.read_json
    monkeypatch.setattr(snapshot, "read_json", lambda path: reads.append(path) or real(path))
    threads = [threading.Thread(target=snapshot.cards, args=(w,)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    files = len(list((data / w / "cards").glob("*.json")))
    assert len(reads) == files  # one build, not eight


def test_a_save_during_a_sweep_is_not_undone(big, monkeypatch):
    """A sweep that read a card's old file before a save lands must not put the
    old copy back over the one the save recorded."""
    client, w, data = big
    card = card_store.all_cards(w)[3]
    snapshot.reset()
    docsnapshot.reset()
    real = snapshot.read_json
    saved = threading.Event()

    def slow_read(path):
        result = real(path)
        if str(path).endswith(f"{card.id}.json") and not saved.is_set():
            fresh = card_store.get_card(w, card.id)
            fresh.title = "Saved meanwhile"
            card_store.save_card(w, fresh)  # lands while the sweep is reading
            saved.set()
        return result

    monkeypatch.setattr(snapshot, "read_json", slow_read)
    snapshot.cards(w)
    assert snapshot.get(w, card.id).title == "Saved meanwhile"
