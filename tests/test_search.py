"""F3: global search (app/search.py, GET /search). Placeholder strings only."""
import json
import os
import time

from app import search
from app.storage import cards as card_store


def make(client, world, title, type_="character", **extra):
    response = client.post(f"/api/worlds/{world['id']}/cards", json={"type": type_, "title": title, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def find(client, world, q, **params):
    response = client.get(f"/api/worlds/{world['id']}/search", params={"q": q, **params})
    assert response.status_code == 200, response.text
    return response.json()


def titles(result):
    return [hit["title"] for hit in result["hits"]]


def age(world, card, stamp):
    stored = card_store.get_card(world["id"], card["id"])
    stored.updated_at = stamp
    card_store.save_card(world["id"], stored, bump=False)


def test_ranking_tiers(client, world):
    # One card per tier, made so that recency would put them in the opposite order.
    body = make(client, world, "Zeta", sections=[{"heading": "", "body": "the varn spoke"}])
    heading = make(client, world, "Eta", sections=[{"heading": "Varn notes", "body": "x"}])
    tag = make(client, world, "Theta", tags=["Varn"])
    sub = make(client, world, "Kovarnis")
    alias = make(client, world, "Iota")
    client.patch(f"/api/worlds/{world['id']}/cards/{alias['id']}", json={"aliases": ["Varnhold"]})
    word = make(client, world, "Old Varnwall")
    prefix = make(client, world, "Varnish Gate")
    exact = make(client, world, "Varn")
    for n, card in enumerate([exact, prefix, word, alias, sub, tag, heading, body]):
        age(world, card, f"2020-01-0{n + 1}T00:00:00+00:00")
    result = find(client, world, "varn")
    assert titles(result) == ["Varn", "Varnish Gate", "Old Varnwall", "Iota", "Kovarnis", "Theta", "Eta", "Zeta"]
    assert [h["tier"] for h in result["hits"]] == search.TIER_NAMES
    assert [h["field"] for h in result["hits"]][3:] == ["Alias", "Title", "Tag", "Varn notes", "Section"]


def test_recency_breaks_ties_and_every_term_must_match(client, world):
    a = make(client, world, "Red Tower")
    b = make(client, world, "Red Gate")
    age(world, a, "2020-01-01T00:00:00+00:00")
    age(world, b, "2021-01-01T00:00:00+00:00")
    assert titles(find(client, world, "red")) == ["Red Gate", "Red Tower"]
    assert titles(find(client, world, "red tow")) == ["Red Tower"]
    assert titles(find(client, world, "tow red")) == ["Red Tower"]  # terms in any order
    assert titles(find(client, world, "red blue")) == []


def test_case_accents_and_terms_across_fields(client, world):
    make(client, world, "Mágic Ward", sections=[{"heading": "Lore", "body": "Spun from ÉTHER threads."}])
    assert titles(find(client, world, "MAGIC")) == ["Mágic Ward"]
    hit = find(client, world, "ether magic")["hits"][0]  # one term in the title, one in a section
    assert hit["field"] == "Lore"
    snip = hit["snippet"]
    s, e = snip["ranges"][0]
    assert snip["text"][s:e] == "ÉTHER"
    assert hit["title_ranges"] == [[0, 5]]


def test_type_name_and_tag_filter(client, world):
    make(client, world, "Harbour", "place", tags=["Coast"])
    make(client, world, "Sailor", tags=["Coast"])
    assert titles(find(client, world, "place")) == ["Harbour"]  # the type's name is searchable
    assert sorted(titles(find(client, world, "#coast"))) == ["Harbour", "Sailor"]
    assert titles(find(client, world, "#coast sail")) == ["Sailor"]
    assert titles(find(client, world, "", tag="Coast", type="place")) == ["Harbour"]
    assert find(client, world, "")["hits"] == []


def test_words_events_and_documents(client, world):
    w = world["id"]
    language = client.post(f"/api/worlds/{w}/languages", data={"name": "Testlang", "script": "none"}).json()
    client.post(f"/api/worlds/{w}/languages/{language['id']}/words", json={
        "spelling": "zubrak", "part_of_speech": "noun", "senses": [{"definition": "a river stone", "example": "the zubrak sank"}]})
    timeline = client.post(f"/api/worlds/{w}/documents", json={"kind": "timeline", "title": "River history"}).json()
    client.post(f"/api/worlds/{w}/documents/{timeline['id']}/entries", json={"title": "Flood", "note": "The river stone moved."})
    client.post(f"/api/worlds/{w}/documents", json={"kind": "canvas", "title": "River board"})
    hits = find(client, world, "river")["hits"]
    by_kind = {h["kind"]: h for h in hits}
    assert set(by_kind) == {"word", "event", "doc"}
    assert by_kind["word"]["subtitle"] == "Testlang · noun" and by_kind["word"]["language_id"] == language["id"]
    assert by_kind["event"]["title"] == "Flood" and by_kind["event"]["subtitle"] == "River history"
    assert by_kind["event"]["doc_id"] == timeline["id"] and by_kind["event"]["field"] == "Note"
    assert {h["title"] for h in hits if h["kind"] == "doc"} == {"River history", "River board"}
    assert titles(find(client, world, "testlang")) == ["Testlang", "zubrak"]  # language name finds its words
    assert {h["kind"] for h in find(client, world, "river", kinds="word,event")["hits"]} == {"word", "event"}
    assert client.get(f"/api/worlds/{w}/search", params={"q": "x", "kinds": "nope"}).status_code == 422


def test_folder_subtitle_and_limits(client, world):
    w = world["id"]
    folder = client.post(f"/api/worlds/{w}/folders", json={"name": "Shelf"}).json()
    card = make(client, world, "Lamp")
    client.patch(f"/api/worlds/{w}/cards/{card['id']}", json={"folder_id": folder["id"]})
    assert find(client, world, "lamp")["hits"][0]["subtitle"] == "Character · Shelf"
    assert titles(find(client, world, "lamp", folder=folder["id"])) == ["Lamp"]
    for n in range(45):
        make(client, world, f"Bulk {n}")
    result = find(client, world, "bulk")
    assert len(result["hits"]) == 40 and result["total"] == 45
    assert len(find(client, world, "bulk", limit=100)["hits"]) == 45
    assert client.get(f"/api/worlds/{w}/search", params={"q": "bulk", "limit": 101}).status_code == 422


def test_every_write_route_is_visible_to_the_next_query(client, world, data_dir):
    w = world["id"]
    q = lambda text, **p: titles(find(client, world, text, **p))  # noqa: E731
    assert q("anything") == []  # build the index first, so every step below must invalidate it

    card = make(client, world, "Quill")
    assert q("quill") == ["Quill"]
    client.patch(f"/api/worlds/{w}/cards/{card['id']}", json={"title": "Feather"})
    assert q("quill") == [] and q("feather") == ["Feather"]
    client.patch(f"/api/worlds/{w}/cards/{card['id']}", json={"aliases": ["Plume"], "tags": ["Ink"],
                                                             "sections": [{"heading": "", "body": "inkwell"}]})
    assert q("plume") == q("#ink") == q("inkwell") == ["Feather"]
    client.patch(f"/api/worlds/{w}/cards/{card['id']}", json={"fields": {"role": "scribe"}})
    assert q("scribe") == ["Feather"]
    copy = client.post(f"/api/worlds/{w}/cards/{card['id']}/duplicate").json()
    assert q("feather") == ["Copy of Feather", "Feather"] or sorted(q("feather")) == ["Copy of Feather", "Feather"]
    client.delete(f"/api/worlds/{w}/cards/{copy['id']}")
    assert q("feather") == ["Feather"]
    client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"Ink": "Pigment"}})
    assert q("#pigment") == ["Feather"]

    # Card type renamed: its name is searchable.
    types = client.get(f"/api/worlds/{w}/card-types").json()
    character = next(t for t in types if t["id"] == "character")
    client.put(f"/api/worlds/{w}/card-types/character", json={**character, "name": "Persona"})
    assert q("persona") == ["Feather"]
    # Folder renamed: shows in the subtitle.
    folder = client.post(f"/api/worlds/{w}/folders", json={"name": "Box"}).json()
    client.patch(f"/api/worlds/{w}/cards/{card['id']}", json={"folder_id": folder["id"]})
    client.patch(f"/api/worlds/{w}/folders/{folder['id']}", json={"name": "Crate"})
    assert find(client, world, "feather")["hits"][0]["subtitle"] == "Persona · Crate"

    # Documents: create, rename, delete.
    doc = client.post(f"/api/worlds/{w}/documents", json={"kind": "tree", "title": "Lineage"}).json()
    assert q("lineage") == ["Lineage"]
    client.patch(f"/api/worlds/{w}/documents/{doc['id']}", json={"title": "Ancestry"})
    assert q("lineage") == [] and q("ancestry") == ["Ancestry"]
    client.delete(f"/api/worlds/{w}/documents/{doc['id']}")
    assert q("ancestry") == []

    # Timeline entries: add, change, delete.
    timeline = client.post(f"/api/worlds/{w}/documents", json={"kind": "timeline", "title": "Ages"}).json()
    entry = client.post(f"/api/worlds/{w}/documents/{timeline['id']}/entries", json={"title": "Eclipse"}).json()["entry_id"]
    assert q("eclipse", kinds="event") == ["Eclipse"]
    client.patch(f"/api/worlds/{w}/documents/{timeline['id']}/entries/{entry}", json={"note": "shadowfall"})
    assert q("shadowfall") == ["Eclipse"]
    client.delete(f"/api/worlds/{w}/documents/{timeline['id']}/entries/{entry}")
    assert q("eclipse") == []

    # Languages and words: create, rename, change, import, delete.
    language = client.post(f"/api/worlds/{w}/languages", data={"name": "Wordtongue", "script": "none"}).json()
    base = f"/api/worlds/{w}/languages/{language['id']}/words"
    word = client.post(base, json={"spelling": "glim"}).json()["word"]
    assert q("glim") == ["glim"]
    client.patch(f"{base}/{word['id']}", json={"senses": [{"definition": "a faint light"}]})
    assert q("faint") == ["glim"]
    client.post(f"{base}/import", json={"text": "brask = a cold wind", "dry_run": False})
    assert q("brask") == ["brask"]
    client.patch(f"/api/worlds/{w}/documents/{language['id']}", json={"title": "Newtongue"})
    assert find(client, world, "glim")["hits"][0]["subtitle"] == "Newtongue"
    client.delete(f"{base}/{word['id']}")
    assert q("glim") == []

    # And a card file edited by hand (not through the app) shows on the very next query.
    path = data_dir / w / "cards" / f"{card['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["title"] = "Handwritten"
    path.write_text(json.dumps(data), encoding="utf-8")
    later = time.time() + 5
    os.utime(path, (later, later))
    assert q("handwritten") == ["Handwritten"]


def test_unchanged_entries_are_reused(client, world):
    make(client, world, "Stable")
    other = make(client, world, "Mover")
    find(client, world, "stable")
    index = search.index_for(world["id"])
    stable = next(e for e in index.cards.values() if e.title == "Stable")
    client.patch(f"/api/worlds/{world['id']}/cards/{other['id']}", json={"title": "Moved"})
    find(client, world, "moved")
    assert next(e for e in index.cards.values() if e.title == "Stable") is stable


# --- notes on a canvas (P2) ---

def test_a_notes_text_is_found_named_by_its_first_line_and_opens_its_canvas(client, world):
    canvas = client.post(f"/api/worlds/{world['id']}/documents", json={"kind": "canvas", "title": "Board"}).json()
    url = f"/api/worlds/{world['id']}/documents/{canvas['id']}"
    item = client.post(url + "/notes", json={"notes": [{"text": "\nFirst line here\nthe zanthic word", "x": 0, "y": 0}]}).json()["item_ids"][0]
    found = find(client, world, "zanthic")
    hit = next(h for h in found["hits"] if h["kind"] == "note")
    assert hit["id"] == item and hit["title"] == "First line here" and hit["doc_id"] == canvas["id"]
    assert "Board" in hit["subtitle"]
    assert not [h for h in client.get(f"/api/worlds/{world['id']}/search", params={"q": "zanthic", "kinds": "card"}).json()["hits"]]

    client.patch(f"{url}/notes/{item}", json={"text": ""})  # an emptied note holds nothing to find
    assert not find(client, world, "zanthic")["hits"]


# --- labels and named places on maps ---

def map_with_items(client, world, title="Map 01", card=""):
    mid = client.post(f"/api/worlds/{world['id']}/maps", json={"title": title}).json()["id"]
    layers = [{"id": "layer-a", "name": "Layer A",
               "pins": [{"id": "pin-1", "x": 10, "y": 20, "name": "Zanthic pin"}, {"id": "pin-2", "x": 1, "y": 1}],
               "regions": [{"id": "region-1", "points": [[0, 0], [10, 0], [10, 20]], "name": "Zanthic region", "card_id": card}],
               "paths": [{"id": "path-1", "points": [[2, 4], [8, 10]], "name": "Zanthic path"}, {"id": "path-2", "points": [[2, 4], [8, 10]]}],
               "labels": [{"id": "label-1", "x": 5, "y": 6, "text": "Zanthic label"}]}]
    answer = client.put(f"/api/worlds/{world['id']}/maps/{mid}/overlays", json={"overlays": {"layers": layers}})
    assert answer.status_code == 200, answer.text
    return mid


def test_labels_and_named_pins_regions_and_paths_are_found_and_unnamed_ones_are_not(client, world):
    mid = map_with_items(client, world)
    hits = [h for h in find(client, world, "zanthic")["hits"] if h["kind"] == "mapitem"]
    assert sorted((h["item_kind"], h["id"], h["title"]) for h in hits) == [
        ("label", "label-1", "Zanthic label"), ("path", "path-1", "Zanthic path"),
        ("pin", "pin-1", "Zanthic pin"), ("region", "region-1", "Zanthic region")]
    by_kind = {h["item_kind"]: h for h in hits}
    assert all(h["doc_id"] == mid and h["layer_id"] == "layer-a" for h in hits)
    assert by_kind["pin"]["subtitle"] == "Pin on “Map 01”" and by_kind["label"]["subtitle"] == "Label on “Map 01”"
    assert by_kind["region"]["subtitle"] == "Region on “Map 01”" and by_kind["path"]["subtitle"] == "Path on “Map 01”"
    assert (by_kind["pin"]["x"], by_kind["pin"]["y"]) == (10, 20) and (by_kind["label"]["x"], by_kind["label"]["y"]) == (5, 6)
    assert (by_kind["region"]["x"], by_kind["region"]["y"]) == (5, 10) and (by_kind["path"]["x"], by_kind["path"]["y"]) == (5, 7)
    assert "mapitem" in search.KINDS
    only = client.get(f"/api/worlds/{world['id']}/search", params={"q": "zanthic", "kinds": "mapitem"}).json()["hits"]
    assert len(only) == 4
    assert not [h for h in client.get(f"/api/worlds/{world['id']}/search", params={"q": "zanthic", "kinds": "card"}).json()["hits"]]


def test_search_notices_an_overlays_change_a_rename_and_a_deleted_map(client, world):
    mid = map_with_items(client, world)
    assert len([h for h in find(client, world, "zanthic")["hits"] if h["kind"] == "mapitem"]) == 4
    url = f"/api/worlds/{world['id']}/maps/{mid}"
    assert client.post(url + "/layers", json={"put": [{"id": "layer-a", "labels": [{"id": "label-1", "x": 5, "y": 6, "text": "Quorbic label"}]}]}).status_code == 200
    assert not [h for h in find(client, world, "zanthic")["hits"] if h["kind"] == "mapitem"]
    assert [h["title"] for h in find(client, world, "quorbic")["hits"]] == ["Quorbic label"]
    client.patch(f"/api/worlds/{world['id']}/documents/{mid}", json={"title": "Map 07"})
    assert find(client, world, "quorbic")["hits"][0]["subtitle"] == "Label on “Map 07”"
    client.delete(f"/api/worlds/{world['id']}/documents/{mid}")
    assert not [h for h in find(client, world, "quorbic")["hits"] if h["kind"] == "mapitem"]
