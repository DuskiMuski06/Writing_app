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


def test_entries_have_an_optional_place(client, world, data_dir):
    import json
    from app.storage import paths

    timeline, url = setup(client, world)
    varn = client.post(api(world, "/cards"), json={"type": "place", "title": "Varn"}).json()["id"]
    ada = client.post(api(world, "/cards"), json={"type": "character", "title": "Ada"}).json()["id"]
    added = client.post(url + "/entries", json={"title": "Founding", "card_id": ada, "place_id": varn, "start": {"era": "year", "year": 3}})
    assert added.status_code == 201
    entry = added.json()["document"]["data"]["entries"][0]
    assert entry["place_id"] == varn and entry["card_id"] == ada
    errors = client.post(url + "/entries", json={"title": "X", "place_id": "nope"}).json()["detail"]["errors"]
    assert errors == {"place_id": "That card doesn't exist."}
    assert client.post(url + "/entries", json={"title": "X", "place_id": 3}).json()["detail"]["errors"] == {"place_id": "The place must be a card id."}
    plain = client.post(url + "/entries", json={"title": "Plain"}).json()["document"]["data"]["entries"][1]
    assert plain["place_id"] == ""
    cleared = client.patch(url + f"/entries/{entry['id']}", json={"place_id": None}).json()["document"]["data"]["entries"][0]
    assert cleared["place_id"] == ""
    client.patch(url + f"/entries/{entry['id']}", json={"place_id": varn})

    # The card it's placed at lists it, told apart from entries about the card.
    on = client.get(api(world, f"/cards/{varn}")).json()["timelines"]
    assert [(t["title"], t["role"]) for t in on] == [("Founding", "place")]
    assert [(t["title"], t["role"]) for t in client.get(api(world, f"/cards/{ada}")).json()["timelines"]] == [("Founding", "about")]

    # Deleting the place: the entry stays, about the same card, with no place.
    client.delete(api(world, f"/cards/{varn}"))
    kept = client.get(url).json()["data"]["entries"][0]
    assert (kept["title"], kept["card_id"], kept["place_id"]) == ("Founding", ada, "")

    # An unknown place kept from a hand edit may stay; it can't be chosen anew.
    path = paths.document_file(world["id"], timeline["id"])
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["data"]["entries"][0]["place_id"] = "ghost"
    path.write_text(json.dumps(stored), encoding="utf-8")
    assert client.patch(url + f"/entries/{kept['id']}", json={"title": "Founding 2", "place_id": "ghost"}).status_code == 200
    assert client.patch(url + f"/entries/{plain['id']}", json={"place_id": "ghost"}).status_code == 422


def test_old_timelines_load_unchanged_and_choose_scene_plans(client, world, data_dir):
    import json
    from app.storage import paths

    old = {"mode": "dated", "entries": [{"id": "e1", "title": "Old", "card_id": "", "start": {"era": "year", "year": 4},
                                         "end": None, "note": "n", "lane": "L"}],
           "card_dates": [], "layout": "axis", "axis": {"x": 10, "k": 2}, "focus": "", "focus_depth": 1}
    path = paths.document_file(world["id"], "old-timeline-01")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"id": "old-timeline-01", "kind": "timeline", "title": "Old", "folder_id": "", "data": old,
                                "revision": 1, "schema_version": 1, "created_at": "2026-10-04T00:00:00+00:00",
                                "updated_at": "2026-10-04T00:00:00+00:00"}), encoding="utf-8")
    url = api(world, "/documents/old-timeline-01")
    assert client.get(url).json()["data"] == old  # read as stored: nothing added, nothing rewritten
    assert json.loads(path.read_text(encoding="utf-8"))["data"] == old
    # The first save fills in the new keys with their defaults; everything else stays.
    saved = client.patch(url, json={"data": {"layout": "list"}}).json()["data"]
    assert saved["scene_plans"] == [] and saved["entries"][0]["place_id"] == ""
    assert {k: v for k, v in saved["entries"][0].items() if k != "place_id"} == old["entries"][0]
    chosen = client.patch(url, json={"data": {"scene_plans": ["book-one", "book-two"]}})
    assert chosen.json()["data"]["scene_plans"] == ["book-one", "book-two"]
    assert client.patch(url, json={"data": {"scene_plans": [f"p{i}" for i in range(21)]}}).status_code == 422


def test_overlay_settings_and_their_cleanup(client, world):
    timeline, url = setup(client, world)
    data = client.get(url).json()["data"]
    assert (data["overlay_cards"], data["overlay_ages"], data["overlay_locations"], data["overlay_assume"],
            data["overlay_cursor"], data["overlay_checks"], data["overlay_dismissed"]) == ([], False, False, False, None, False, [])
    kira = client.post(api(world, "/cards"), json={"type": "character", "title": "Kira"}).json()["id"]
    doran = client.post(api(world, "/cards"), json={"type": "character", "title": "Doran"}).json()["id"]
    entry = client.post(url + "/entries", json={"card_id": kira, "start": {"era": "year", "year": 4}}).json()["entry_id"]
    other = client.post(url + "/entries", json={"title": "Other", "start": {"era": "year", "year": 5}}).json()["entry_id"]
    saved = client.patch(url, json={"data": {
        "overlay_cards": [{"card_id": kira, "birth": "born"}, {"card_id": doran}], "overlay_ages": True,
        "overlay_cursor": {"era": "year", "year": 4},
        "overlay_dismissed": [f"before-birth|{kira}|entry:{entry}", f"two-places|{doran}|entry:{other}|scene:p:s"]}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["overlay_cards"] == [{"card_id": kira, "birth": "born", "death": ""}, {"card_id": doran, "birth": "", "death": ""}]
    too_many = [{"card_id": f"c{i}"} for i in range(9)]
    assert client.patch(url, json={"data": {"overlay_cards": too_many}}).status_code == 422
    # Deleting an entry drops dismissals that name it.
    client.delete(url + f"/entries/{entry}")
    assert client.get(url).json()["data"]["overlay_dismissed"] == [f"two-places|{doran}|entry:{other}|scene:p:s"]
    # Deleting a card: no longer followed, and its dismissals go.
    client.delete(api(world, f"/cards/{doran}"))
    data = client.get(url).json()["data"]
    assert [o["card_id"] for o in data["overlay_cards"]] == [kira] and data["overlay_dismissed"] == []
