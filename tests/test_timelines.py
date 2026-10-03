def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def setup(client, world):
    client.put(api(world, "/calendar"), json={"eras": [
        {"id": "year", "name": "First Age", "short": "FA", "length": 1200},
        {"name": "Second Age", "short": "SA"}], "months": [{"name": "Thawmonth", "days": 30}]})
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "History",
                                                           "data": {"entries": [{"id": "x", "title": "sneaky"}]}}).json()
    return timeline, api(world, f"/documents/{timeline['id']}")


def test_timeline_starts_empty_and_entries_are_checked(client, world):
    timeline, url = setup(client, world)
    assert timeline["data"]["entries"] == [] and timeline["data"]["mode"] == "dated"
    card = client.post(api(world, "/cards"), json={"type": "place", "title": "Varn"}).json()

    added = client.post(url + "/entries", json={"card_id": card["id"], "start": {"era": "year", "year": "112"}})
    assert added.status_code == 201, added.text
    entry = added.json()["document"]["data"]["entries"][0]
    assert entry["title"] == "Varn" and entry["start"] == {"era": "year", "year": 112}  # title copied from the card

    span = client.post(url + "/entries", json={"title": "The Long War", "start": {"era": "second-age", "year": 3},
                                              "end": {"era": "second-age", "year": 40}, "lane": "Wars"})
    assert span.status_code == 201
    errors = client.post(url + "/entries", json={"title": "", "start": {"era": "year", "year": 1300}}).json()["detail"]["errors"]
    assert set(errors) == {"title", "start"}
    backwards = client.post(url + "/entries", json={"title": "X", "start": {"era": "second-age", "year": 9},
                                                   "end": {"era": "year", "year": 9}})
    assert backwards.json()["detail"]["errors"] == {"end": "The end comes before the start."}
    assert client.post(url + "/entries", json={"title": "X", "card_id": "nope"}).status_code == 422
    assert client.patch(url, json={"data": {"entries": []}}).status_code == 422  # only through the endpoints


def test_edit_move_delete_entries(client, world):
    timeline, url = setup(client, world)
    ids = [client.post(url + "/entries", json={"title": t}).json()["entry_id"] for t in ("A", "B", "C")]
    edited = client.patch(url + f"/entries/{ids[1]}", json={"title": "B2", "note": "line\r\nline"})
    assert edited.status_code == 200
    entries = edited.json()["document"]["data"]["entries"]
    assert entries[1]["title"] == "B2" and entries[1]["note"] == "line\nline" and entries[0]["title"] == "A"
    assert client.patch(url + f"/entries/{ids[1]}", json={"title": ""}).status_code == 422
    assert client.get(url).json()["data"]["entries"][1]["title"] == "B2"  # a refused edit changes nothing
    moved = client.post(url + f"/entries/{ids[2]}/move", json={"index": 0}).json()["document"]["data"]["entries"]
    assert [e["title"] for e in moved] == ["C", "A", "B2"]
    after = client.delete(url + f"/entries/{ids[0]}").json()["document"]["data"]["entries"]
    assert [e["title"] for e in after] == ["C", "B2"]
    assert client.delete(url + f"/entries/{ids[0]}").status_code == 404


def test_card_dates_and_card_links(client, world):
    timeline, url = setup(client, world)
    hero = client.post(api(world, "/card-types"), json={"name": "Hero", "fields": [{"label": "Born", "kind": "world_date"}]}).json()
    key = hero["fields"][0]["key"]
    ada = client.post(api(world, "/cards"), json={"type": hero["id"], "title": "Ada",
                                                  "fields": {key: {"era": "second-age", "year": 5}}}).json()
    client.patch(url, json={"data": {"card_dates": [key]}})
    dates = client.get(url + "/card-dates").json()
    assert dates["fields"] == [{"key": key, "label": "Born"}]
    assert dates["items"] == [{"card_id": ada["id"], "field": key, "label": "Born", "date": {"era": "second-age", "year": 5}}]

    client.post(url + "/entries", json={"card_id": ada["id"], "title": "Ada crowned"})
    on = client.get(api(world, f"/cards/{ada['id']}")).json()["timelines"]
    assert [(t["doc_title"], t["title"]) for t in on] == [("History", "Ada crowned")]
    client.delete(api(world, f"/cards/{ada['id']}"))
    entry = client.get(url).json()["data"]["entries"][0]
    assert entry["card_id"] == "" and entry["title"] == "Ada crowned"  # kept, unlinked
