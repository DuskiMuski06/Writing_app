def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def setup(client, world):
    canvas = client.post(api(world, "/documents"), json={
        "kind": "canvas", "title": "Politics",
        "data": {"items": [{"id": "x", "card_id": "sneaky", "x": 0, "y": 0}], "show_relations": False}}).json()
    cards = [client.post(api(world, "/cards"), json={"type": "place", "title": t}).json()["id"] for t in ("Varn", "Kalud", "Ost")]
    return canvas, api(world, f"/documents/{canvas['id']}"), cards


def test_canvas_starts_empty_and_items_only_change_through_their_endpoints(client, world):
    canvas, url, _ = setup(client, world)
    assert canvas["data"] == {"items": [], "view": None, "show_relations": False}
    assert client.patch(url, json={"data": {"items": []}}).status_code == 422
    # The view and the relations toggle are ordinary settings.
    changed = client.patch(url, json={"data": {"view": {"x": 10, "y": -5, "k": 2}, "show_relations": True}})
    assert changed.status_code == 200 and changed.json()["data"]["view"] == {"x": 10, "y": -5, "k": 2}
    assert client.patch(url, json={"data": {"view": {"x": 0, "y": 0, "k": 50}}}).status_code == 422
    listed = [d for d in client.get(api(world, "/documents")).json() if d["kind"] == "canvas"]
    assert [d["title"] for d in listed] == ["Politics"]


def test_add_cards(client, world):
    _, url, (varn, kalud, ost) = setup(client, world)
    added = client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 10.6, "y": -20}, {"card_id": kalud, "x": 300, "y": 0}]})
    assert added.status_code == 201, added.text
    body = added.json()
    items = body["document"]["data"]["items"]
    assert [(i["card_id"], i["x"], i["y"]) for i in items] == [(varn, 11, -20), (kalud, 300, 0)]  # rounded
    assert body["item_ids"] == [i["id"] for i in items] and body["skipped"] == []

    # A card already on the canvas is skipped, not doubled.
    again = client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}, {"card_id": ost, "x": 5, "y": 5}]}).json()
    assert again["skipped"] == [varn] and len(again["item_ids"]) == 1
    assert [i["card_id"] for i in again["document"]["data"]["items"]] == [varn, kalud, ost]

    # Bad cards or positions: nothing is added.
    for cards in ([{"card_id": "nope", "x": 0, "y": 0}], [{"card_id": varn, "x": "1", "y": 0}],
                  [{"card_id": varn, "x": True, "y": 0}], [{"card_id": varn, "x": 2e6, "y": 0}], "x", []):
        response = client.post(url + "/items", json={"cards": cards})
        assert response.status_code == 422, cards
    assert len(client.get(url).json()["data"]["items"]) == 3


def test_move_brings_to_front_and_remove_returns_items(client, world):
    _, url, (varn, kalud, ost) = setup(client, world)
    ids = client.post(url + "/items", json={"cards": [{"card_id": c, "x": 0, "y": 0} for c in (varn, kalud, ost)]}).json()["item_ids"]

    moved = client.post(url + "/items/move", json={"moves": [{"id": ids[0], "x": 50, "y": 60}, {"id": "gone", "x": 1, "y": 1}]})
    assert moved.status_code == 200, moved.text
    items = moved.json()["document"]["data"]["items"]
    assert [i["card_id"] for i in items] == [kalud, ost, varn]  # moved to the front (drawn last)
    assert (items[-1]["x"], items[-1]["y"]) == (50, 60)
    assert client.post(url + "/items/move", json={"moves": [{"id": ids[1], "x": None, "y": 0}]}).status_code == 422

    removed = client.post(url + "/items/remove", json={"ids": [ids[1], ids[2]]}).json()
    assert [i["card_id"] for i in removed["document"]["data"]["items"]] == [varn]
    assert sorted(i["card_id"] for i in removed["removed"]) == sorted([kalud, ost])
    # Undo: put them back where they were.
    back = client.post(url + "/items", json={"cards": [{k: i[k] for k in ("card_id", "x", "y")} for i in removed["removed"]]})
    assert len(back.json()["document"]["data"]["items"]) == 3


def test_deleting_a_card_takes_it_off_canvases(client, world):
    _, url, (varn, kalud, _) = setup(client, world)
    client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}, {"card_id": kalud, "x": 1, "y": 1}]})
    assert client.delete(api(world, f"/cards/{varn}")).status_code == 200  # moved to the trash (B3)
    assert [i["card_id"] for i in client.get(url).json()["data"]["items"]] == [kalud]


def test_item_endpoints_need_a_canvas(client, world):
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "History"}).json()
    response = client.post(api(world, f"/documents/{timeline['id']}/items"), json={"cards": [{"card_id": "a", "x": 0, "y": 0}]})
    assert response.status_code == 404
