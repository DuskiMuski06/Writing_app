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


# --- notes (P2): items with no card and their own text ---

def _note(client, url, text="placeholder note", x=10, y=20, **extra):
    answer = client.post(url + "/notes", json={"notes": [{"text": text, "x": x, "y": y, **extra}]})
    assert answer.status_code == 201, answer.text
    return answer.json()["item_ids"][0], answer.json()["document"]


def _items(client, url):
    return client.get(url).json()["data"]["items"]


def test_a_note_is_an_item_with_no_card_and_a_cards_item_saves_as_it_always_did(client, world):
    _, url, (varn, *_rest) = setup(client, world)
    client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 1, "y": 2}]})
    note, doc = _note(client, url, "Line one\r\nLine two  ", x=10.6, y=-20)
    card_item, note_item = doc["data"]["items"]
    assert set(card_item) == {"id", "card_id", "x", "y"} and card_item["card_id"] == varn  # no "text": as before
    assert note_item == {"id": note, "card_id": "", "text": "Line one\nLine two  ", "x": 11, "y": -20}  # as typed


def test_a_note_over_the_limit_is_refused_with_nothing_changed(client, world):
    _, url, _ = setup(client, world)
    note, _ = _note(client, url)
    exact = client.patch(f"{url}/notes/{note}", json={"text": "x" * 5000})
    assert exact.status_code == 200
    revision = client.get(url).json()["revision"]
    refused = client.patch(f"{url}/notes/{note}", json={"text": "y" * 5001})
    assert refused.status_code == 422 and "up to 5,000" in refused.json()["detail"]["errors"]["text"] and "5,001" in refused.json()["detail"]["errors"]["text"]
    now = client.get(url).json()
    assert now["data"]["items"][0]["text"] == "x" * 5000 and now["revision"] == revision  # never cut, nothing written
    new = client.post(url + "/notes", json={"notes": [{"text": "y" * 5001, "x": 0, "y": 0}]})
    assert new.status_code == 422 and len(_items(client, url)) == 1


def test_a_new_note_needs_text_but_an_undo_can_bring_back_an_empty_one(client, world):
    _, url, _ = setup(client, world)
    for blank in ("", "   \n "):
        assert client.post(url + "/notes", json={"notes": [{"text": blank, "x": 0, "y": 0}]}).status_code == 422
    assert _items(client, url) == []
    back = client.post(url + "/notes", json={"notes": [{"id": "kept-id", "text": "", "x": 3, "y": 4}]})
    assert back.status_code == 201 and back.json()["item_ids"] == ["kept-id"]


def test_clearing_a_notes_text_keeps_the_note_and_its_place_and_can_be_undone(client, world):
    from app.storage import history
    _, url, (varn, *_rest) = setup(client, world)
    client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 1, "y": 2}]})
    note, doc = _note(client, url, "words to keep", x=100, y=200)
    other, _ = _note(client, url, "another", x=5, y=5)
    order = [i["id"] for i in _items(client, url)]

    cleared = client.patch(f"{url}/notes/{note}", json={"text": ""})
    assert cleared.status_code == 200
    items = _items(client, url)
    assert [i["id"] for i in items] == order  # still there, in its place in the drawing order
    kept = next(i for i in items if i["id"] == note)
    assert kept["text"] == "" and (kept["x"], kept["y"]) == (100, 200) and kept["card_id"] == ""

    world_id = world["id"]
    canvas_id = url.rsplit("/", 1)[1]
    versions = client.get(f"/api/worlds/{world_id}/history/document/{canvas_id}").json()["versions"]
    assert any(any(i.get("text") == "words to keep" for i in client.get(f"/api/worlds/{world_id}/history/document/{canvas_id}/{v['name']}").json()["version"]["data"]["items"]) for v in versions)

    undone = client.patch(f"{url}/notes/{note}", json={"text": "words to keep"})  # what Undo sends
    assert next(i for i in undone.json()["document"]["data"]["items"] if i["id"] == note)["text"] == "words to keep"


def test_notes_move_and_come_off_like_cards_and_undo_keeps_their_id(client, world):
    _, url, _ = setup(client, world)
    note, _ = _note(client, url, "placeholder", x=1, y=1)
    client.post(url + "/items/move", json={"moves": [{"id": note, "x": 50, "y": 60}]})
    assert (_items(client, url)[0]["x"], _items(client, url)[0]["y"]) == (50, 60)
    removed = client.post(url + "/items/remove", json={"ids": [note]}).json()["removed"]
    assert _items(client, url) == [] and removed[0]["text"] == "placeholder"
    item = removed[0]
    back = client.post(url + "/notes", json={"notes": [{"id": item["id"], "text": item["text"], "x": item["x"], "y": item["y"]}]})
    assert back.json()["item_ids"] == [note] and _items(client, url)[0]["text"] == "placeholder"


def test_editing_a_note_removed_elsewhere_says_so_and_a_card_item_has_no_text_to_edit(client, world):
    _, url, (varn, *_rest) = setup(client, world)
    note, _ = _note(client, url)
    client.post(url + "/items/remove", json={"ids": [note]})
    assert client.patch(f"{url}/notes/{note}", json={"text": "more"}).status_code == 404
    added = client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}]}).json()
    assert client.patch(f"{url}/notes/{added['item_ids'][0]}", json={"text": "more"}).status_code == 404
    assert "text" not in _items(client, url)[0]


def test_notes_count_towards_the_limit_of_a_canvas(client, world):
    from app import canvases
    _, url, _ = setup(client, world)
    data = {"items": [{"id": f"i{n}", "card_id": "", "text": "x", "x": 0, "y": 0} for n in range(canvases.MAX_ITEMS)]}
    added, errors = canvases.add_notes(data, [{"text": "one too many", "x": 0, "y": 0}])
    assert "cards and notes" in errors["notes"] and len(data["items"]) == canvases.MAX_ITEMS  # nothing changed


def test_notes_stay_when_a_card_on_the_canvas_is_deleted_and_with_the_canvas_in_the_trash(client, world):
    _, url, (varn, *_rest) = setup(client, world)
    client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}]})
    _note(client, url, "stays here")
    entry = client.delete(api(world, f"/cards/{varn}")).json()["trash"]
    assert [i["text"] for i in _items(client, url)] == ["stays here"]
    client.post(api(world, f"/trash/{entry}/restore"))
    assert len(_items(client, url)) == 2  # the card's place came back, beside the note

    gone = client.delete(url).json()["trash"]
    assert client.get(url).status_code == 404
    client.post(api(world, f"/trash/{gone}/restore"))
    assert "stays here" in [i.get("text") for i in _items(client, url)]


def test_an_item_whose_card_is_missing_is_handled_exactly_as_before_now_that_notes_show(client, world, data_dir):
    """Its card isn't in the world (a file removed by hand). It stays a card's item:
    never taken for a note, never searched or exported, and kept in the file; the
    page goes on not drawing it (checked in Edge, p2_notes)."""
    import json
    from app import canvases, export, search
    canvas, url, (varn, *_rest) = setup(client, world)
    client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}]})
    _note(client, url, "a real note")
    path = data_dir / world["id"] / "documents" / f"{canvas['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    ghost = {"id": "ghost-item", "card_id": "no-such-card", "x": 7, "y": 8}
    data["data"]["items"].insert(1, ghost)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert canvases.is_note(ghost) is False

    items = _items(client, url)
    assert next(i for i in items if i["id"] == "ghost-item") == ghost  # read as it is, no text added
    assert [n["text"] for n in canvases.notes(client.get(url).json()["data"])] == ["a real note"]
    assert client.patch(f"{url}/notes/ghost-item", json={"text": "typed over it"}).status_code == 404

    # Moving or adding others leaves it alone; it can still be moved and removed by id.
    client.post(url + "/items/move", json={"moves": [{"id": items[0]["id"], "x": 9, "y": 9}]})
    assert next(i for i in _items(client, url) if i["id"] == "ghost-item") == ghost
    _note(client, url, "another note")
    assert next(i for i in _items(client, url) if i["id"] == "ghost-item") == ghost
    assert client.post(url + "/items/move", json={"moves": [{"id": "ghost-item", "x": 70, "y": 80}]}).status_code == 200
    assert next(i for i in _items(client, url) if i["id"] == "ghost-item")["x"] == 70

    hits = search.search(world["id"], "ghost", None)
    assert not [h for h in hits["hits"] if h["kind"] == "note"]
    spool, _, _ = export.world_zip([world["id"]])
    spool.seek(0)
    import zipfile
    with zipfile.ZipFile(spool) as archive:
        text = next(archive.read(n).decode("utf-8") for n in archive.namelist() if "/Canvases/" in n)
    assert "no-such-card" not in text and "Missing card" not in text and "Cards on it (1)" in text

    removed = client.post(url + "/items/remove", json={"ids": ["ghost-item"]}).json()["removed"]
    assert removed[0]["card_id"] == "no-such-card"


# --- §25 P1: typed items, insert (Undo, Redo, Paste), lock, drawing order ---

def _ids(client, url):
    return [i["id"] for i in _items(client, url)]


def test_items_are_typed_but_a_canvas_of_cards_and_notes_is_written_exactly_as_before(client, world, data_dir):
    import json
    canvas, url, (varn, *_rest) = setup(client, world)
    client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 1, "y": 2}]})
    note, _ = _note(client, url, "placeholder")
    raw = json.loads((data_dir / world["id"] / "documents" / f"{canvas['id']}.json").read_text(encoding="utf-8"))
    card_item, note_item = raw["data"]["items"]
    assert set(card_item) == {"id", "card_id", "x", "y"}  # no type, no locked
    assert set(note_item) == {"id", "card_id", "text", "x", "y"}
    from app import canvases
    assert canvases.item_type(card_item) == "card" and canvases.item_type(note_item) == "note"
    assert canvases.item_type({"type": "frame"}) == "frame" and not canvases.is_note({"type": "frame"})

    # A malformed item is refused, by the model, so it can't sneak into a file (since P6 every kind is built: a stroke with no points is the case here).
    from app import doc_kinds
    import pytest
    with pytest.raises(doc_kinds.InvalidDocumentData):
        doc_kinds.clean_data("canvas", {"items": [{"id": "s", "type": "stroke", "x": 0, "y": 0}]})
    with pytest.raises(doc_kinds.InvalidDocumentData):
        doc_kinds.clean_data("canvas", {"items": [{"id": "s", "type": "nonsense", "x": 0, "y": 0}]})
    # An explicit "card" or "note" is read and not written back.
    cleaned = doc_kinds.clean_data("canvas", {"items": [{"id": "n", "type": "note", "text": "t", "x": 0, "y": 0}]})
    assert cleaned["items"] == [{"id": "n", "card_id": "", "text": "t", "x": 0, "y": 0}]


def test_insert_puts_items_back_with_their_ids_and_places_and_skips_what_cant_go(client, world):
    _, url, (varn, kalud, ost) = setup(client, world)
    ids = client.post(url + "/items", json={"cards": [{"card_id": c, "x": n, "y": n} for n, c in enumerate((varn, kalud, ost))]}).json()["item_ids"]
    note, _ = _note(client, url, "placeholder", x=9, y=9)
    before = _items(client, url)
    removed = client.post(url + "/items/remove", json={"ids": [ids[0], note]}).json()["removed"]
    # Undo sends each back with its place in the drawing order (0 and 3).
    index = {i["id"]: n for n, i in enumerate(before)}
    back = client.post(url + "/items/insert", json={"items": [{**i, "index": index[i["id"]]} for i in removed]})
    assert back.status_code == 201, back.text
    assert back.json()["item_ids"] == [ids[0], note]
    assert _items(client, url) == before  # the same ids, places and order

    # Paste: copies on top; an empty note is fine (a copy, not a new note being written);
    # a card already here is skipped, one not in the world is missing; a taken id gets a new one.
    pasted = client.post(url + "/items/insert", json={"items": [
        {"text": "", "x": 0, "y": 0}, {"id": note, "text": "copy", "x": 1, "y": 1, "locked": True},
        {"card_id": varn, "x": 0, "y": 0}, {"card_id": "other-world", "x": 0, "y": 0}]}).json()
    assert len(pasted["item_ids"]) == 2 and note not in pasted["item_ids"]
    assert pasted["skipped"] == [varn] and pasted["missing"] == ["other-world"]
    assert _items(client, url)[-1]["locked"] is True

    for bad in ([{"text": 5, "x": 0, "y": 0}], [{"text": "x", "x": "0", "y": 0}], [{"text": "x", "x": 0, "y": 0, "index": -1}],
                [{"text": "x", "x": 0, "y": 0, "locked": "yes"}], [{"type": "frame", "x": 0, "y": 0}], [{"text": "y" * 5001, "x": 0, "y": 0}], []):
        count = len(_items(client, url))
        assert client.post(url + "/items/insert", json={"items": bad}).status_code == 422, bad
        assert len(_items(client, url)) == count  # nothing added


def test_insert_keeps_to_the_limit_of_a_canvas():
    from app import canvases
    data = {"items": [{"id": f"i{n}", "card_id": "", "text": "x", "x": 0, "y": 0} for n in range(canvases.MAX_ITEMS - 1)]}
    added, _, _, errors = canvases.insert_items(data, [{"text": "a", "x": 0, "y": 0}, {"text": "b", "x": 0, "y": 0}], set())
    assert errors and added == [] and len(data["items"]) == canvases.MAX_ITEMS - 1


def test_a_locked_item_isnt_moved_edited_or_taken_off_until_unlocked(client, world):
    _, url, (varn, kalud, _) = setup(client, world)
    ids = client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}, {"card_id": kalud, "x": 5, "y": 5}]}).json()["item_ids"]
    note, _ = _note(client, url, "placeholder")
    locked = client.post(url + "/items/lock", json={"ids": [ids[0], note, "gone"], "locked": True})
    assert locked.status_code == 200 and locked.json()["changed"] == [ids[0], note]
    assert client.post(url + "/items/lock", json={"ids": [ids[0]], "locked": True}).json()["changed"] == []
    assert client.post(url + "/items/lock", json={"ids": [ids[0]], "locked": "yes"}).status_code == 422

    client.post(url + "/items/move", json={"moves": [{"id": ids[0], "x": 50, "y": 50}, {"id": ids[1], "x": 60, "y": 60}]})
    by_id = {i["id"]: i for i in _items(client, url)}
    assert (by_id[ids[0]]["x"], by_id[ids[1]]["x"]) == (0, 60)  # the locked one stayed
    edit = client.patch(f"{url}/notes/{note}", json={"text": "changed"})
    assert edit.status_code == 409 and "locked" in edit.json()["detail"]
    assert next(i for i in _items(client, url) if i["id"] == note)["text"] == "placeholder"
    gone = client.post(url + "/items/remove", json={"ids": [ids[0], ids[1], note]}).json()
    assert [i["id"] for i in gone["removed"]] == [ids[1]] and sorted(gone["locked"]) == sorted([ids[0], note])

    client.post(url + "/items/lock", json={"ids": [ids[0], note], "locked": False})
    assert all("locked" not in i for i in _items(client, url))  # unlocked: written as before
    assert client.patch(f"{url}/notes/{note}", json={"text": "changed"}).status_code == 200
    # A card deleted from the world still comes off, locked or not.
    client.post(url + "/items/lock", json={"ids": [ids[0]], "locked": True})
    client.delete(api(world, f"/cards/{varn}"))
    assert ids[0] not in _ids(client, url)


def test_order_draws_the_named_items_in_their_own_places_and_moves_can_keep_the_order(client, world):
    _, url, (varn, kalud, ost) = setup(client, world)
    a, b, c = client.post(url + "/items", json={"cards": [{"card_id": x, "x": 0, "y": 0} for x in (varn, kalud, ost)]}).json()["item_ids"]
    d, _ = _note(client, url, "placeholder")
    assert client.post(url + "/items/order", json={"order": [b, c, d, a]}).status_code == 200  # a to the front
    assert _ids(client, url) == [b, c, d, a]
    # Only the named ones change places; an unknown id is ignored.
    client.post(url + "/items/order", json={"order": [a, "gone", b]})
    assert _ids(client, url) == [a, c, d, b]
    for bad in ([a, a], [1], "x", []):
        assert client.post(url + "/items/order", json={"order": bad}).status_code == 422, bad
    # A move that keeps the drawing order (front: false), and one that doesn't.
    client.post(url + "/items/move", json={"moves": [{"id": a, "x": 3, "y": 4}], "front": False})
    assert _ids(client, url) == [a, c, d, b] and _items(client, url)[0]["x"] == 3
    assert client.post(url + "/items/move", json={"moves": [{"id": a, "x": 3, "y": 4}], "front": "no"}).status_code == 422
    client.post(url + "/items/move", json={"moves": [{"id": a, "x": 5, "y": 5}]})
    assert _ids(client, url) == [c, d, b, a]


def test_new_endpoints_need_a_canvas(client, world):
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "History"}).json()
    base = api(world, f"/documents/{timeline['id']}/items")
    assert client.post(base + "/insert", json={"items": [{"text": "x", "x": 0, "y": 0}]}).status_code == 404
    assert client.post(base + "/lock", json={"ids": ["a"], "locked": True}).status_code == 404
    assert client.post(base + "/order", json={"order": ["a"]}).status_code == 404


# --- §25 P2: connectors ---

def _three(client, url, cards):
    return client.post(url + "/items", json={"cards": [{"card_id": c, "x": n * 300, "y": 0} for n, c in enumerate(cards)]}).json()["item_ids"]


def test_a_connector_joins_two_items_and_saves_only_what_isnt_default(client, world, data_dir):
    import json
    canvas, url, cards = setup(client, world)
    a, b, c = _three(client, url, cards)
    made = client.post(url + "/items/insert", json={"items": [{"type": "connector", "from_id": a, "to_id": b}]})
    assert made.status_code == 201, made.text
    conn = made.json()["item_ids"][0]
    raw = json.loads((data_dir / world["id"] / "documents" / f"{canvas['id']}.json").read_text(encoding="utf-8"))
    saved = next(i for i in raw["data"]["items"] if i["id"] == conn)
    assert saved == {"id": conn, "type": "connector", "x": 0, "y": 0, "from_id": a, "to_id": b}
    # Edits: label, direction, look, colour; what it was comes back for Undo.
    edited = client.patch(f"{url}/items/{conn}", json={"fields": {"label": "placeholder label", "arrow": "both", "shape": "elbow", "dashed": True, "tone": 3}})
    assert edited.status_code == 200, edited.text
    assert edited.json()["before"] == {"label": "", "arrow": "end", "shape": "straight", "dashed": False, "tone": 0}
    # Reconnect and let go.
    assert client.patch(f"{url}/items/{conn}", json={"fields": {"to_id": c}}).status_code == 200
    assert client.patch(f"{url}/items/{conn}", json={"fields": {"from_id": "", "from_x": 5, "from_y": 6}}).status_code == 200
    item = next(i for i in _items(client, url) if i["id"] == conn)
    assert (item.get("from_id", ""), item["from_x"], item["to_id"]) == ("", 5, c)  # defaults aren't written
    for bad in ({"to_id": "nowhere"}, {"arrow": "sideways"}, {"tone": 9}, {"card_id": "x"}, {"title": "x"}, {}, "x", {"label": "x" * 201}):
        assert client.patch(f"{url}/items/{conn}", json={"fields": bad}).status_code == 422, bad
    assert client.patch(f"{url}/items/gone", json={"fields": {"label": "x"}}).status_code == 404
    # A connector can't join an item to itself.
    assert client.post(url + "/items/insert", json={"items": [{"type": "connector", "from_id": a, "to_id": a}]}).status_code == 422
    # Locked: no edits.
    client.post(url + "/items/lock", json={"ids": [conn], "locked": True})
    assert client.patch(f"{url}/items/{conn}", json={"fields": {"label": "x"}}).status_code == 409
    # Other kinds have their own fields: a card's tile size and tone, but not a label.
    assert client.patch(f"{url}/items/{a}", json={"fields": {"size": "large", "tone": 2}}).status_code == 200
    assert client.patch(f"{url}/items/{a}", json={"fields": {"label": "x"}}).status_code == 422


def test_taking_an_item_off_takes_its_connectors_and_undo_brings_them_back(client, world):
    _, url, cards = setup(client, world)
    a, b, c = _three(client, url, cards)
    ins = client.post(url + "/items/insert", json={"items": [
        {"type": "connector", "from_id": a, "to_id": b}, {"type": "connector", "from_id": b, "to_id": c}, {"type": "connector", "from_id": a, "to_id": c}]}).json()
    ab, bc, ac = ins["item_ids"]
    client.post(url + "/items/lock", json={"ids": [bc], "locked": True})
    before = _items(client, url)
    gone = client.post(url + "/items/remove", json={"ids": [b]}).json()
    assert sorted(i["id"] for i in gone["removed"]) == sorted([b, ab])  # the locked one stays...
    kept = next(i for i in _items(client, url) if i["id"] == bc)
    assert "from_id" not in kept and (kept["from_x"], kept["from_y"]) == (300 + 80, 24) and kept["to_id"] == c  # ...let go where b was
    index = {i["id"]: n for n, i in enumerate(before)}
    client.post(url + "/items/insert", json={"items": [{**i, "index": index[i["id"]]} for i in gone["removed"]]})
    assert {i["id"] for i in _items(client, url)} == {i["id"] for i in before}
    assert next(i for i in _items(client, url) if i["id"] == ab)["from_id"] == a


def test_pasted_connectors_follow_their_items_new_ids(client, world):
    _, url, cards = setup(client, world)
    note, _ = _note(client, url, "placeholder")
    other, _ = _note(client, url, "another")
    conn = client.post(url + "/items/insert", json={"items": [{"type": "connector", "from_id": note, "to_id": other}]}).json()["item_ids"][0]
    # A paste sends the copies with their old ids (taken, so they get new ones) and the connector naming them.
    pasted = client.post(url + "/items/insert", json={"items": [
        {"id": note, "text": "placeholder", "x": 30, "y": 30}, {"id": other, "text": "another", "x": 60, "y": 60},
        {"id": conn, "type": "connector", "from_id": note, "to_id": other}]}).json()
    new_note, new_other, new_conn = pasted["item_ids"]
    item = next(i for i in _items(client, url) if i["id"] == new_conn)
    assert (item["from_id"], item["to_id"]) == (new_note, new_other)


def test_deleting_a_card_lets_its_connectors_go_and_a_dangling_end_is_never_kept(client, world):
    from app import doc_kinds
    _, url, (varn, kalud, _) = setup(client, world)
    a, b = client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 100, "y": 50}, {"card_id": kalud, "x": 400, "y": 0}]}).json()["item_ids"]
    conn = client.post(url + "/items/insert", json={"items": [{"type": "connector", "from_id": a, "to_id": b}]}).json()["item_ids"][0]
    client.delete(api(world, f"/cards/{varn}"))
    item = next(i for i in _items(client, url) if i["id"] == conn)
    assert "from_id" not in item and (item["from_x"], item["from_y"]) == (180, 74) and item["to_id"] == b
    cleaned = doc_kinds.clean_data("canvas", {"items": [{"id": "c", "type": "connector", "from_id": "nowhere", "to_id": "also"}]})
    assert "from_id" not in cleaned["items"][0] and "to_id" not in cleaned["items"][0]


def test_strokes_have_their_own_limit():
    from app import canvases
    cards = [{"id": f"n{k}", "card_id": "", "text": "x", "x": 0, "y": 0} for k in range(canvases.MAX_ITEMS)]
    strokes = [{"id": f"s{k}", "type": "stroke", "x": 0, "y": 0} for k in range(canvases.MAX_STROKES)]
    assert canvases.limit_problem(cards + strokes) == ""
    assert "1,000" in canvases.limit_problem(cards + strokes + [{"id": "one", "card_id": "", "text": "", "x": 0, "y": 0}])
    assert "3,000" in canvases.limit_problem(cards + strokes + [{"id": "one", "type": "stroke"}])


# --- §25 P3: frames, colours and sizes ---

def test_a_frame_is_saved_with_its_title_size_fold_and_tone(client, world, data_dir):
    import json
    canvas, url, _ = setup(client, world)
    made = client.post(url + "/items/insert", json={"items": [{"type": "frame", "title": "Placeholder frame", "x": -10, "y": 5, "w": 400, "h": 300, "index": 0}]})
    assert made.status_code == 201, made.text
    frame = made.json()["item_ids"][0]
    assert _items(client, url)[0]["id"] == frame  # under everything
    for fields in ({"title": "Renamed placeholder"}, {"folded": True}, {"tone": 5}, {"w": 500, "h": 120}):
        assert client.patch(f"{url}/items/{frame}", json={"fields": fields}).status_code == 200, fields
    raw = json.loads((data_dir / world["id"] / "documents" / f"{canvas['id']}.json").read_text(encoding="utf-8"))
    saved = next(i for i in raw["data"]["items"] if i["id"] == frame)
    assert saved == {"id": frame, "type": "frame", "x": -10, "y": 5, "title": "Renamed placeholder", "folded": True, "tone": 5, "w": 500, "h": 120}
    for bad in ({"w": 10}, {"h": 0}, {"tone": 7}, {"label": "x"}, {"title": "x" * 201}):
        assert client.patch(f"{url}/items/{frame}", json={"fields": bad}).status_code == 422, bad


def test_notes_and_card_tiles_take_a_tone_and_a_size(client, world):
    _, url, (varn, *_rest) = setup(client, world)
    card = client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}]}).json()["item_ids"][0]
    note, _ = _note(client, url)
    assert client.patch(f"{url}/items/{note}", json={"fields": {"tone": 1, "w": 300, "h": 180}}).status_code == 200
    assert client.patch(f"{url}/items/{card}", json={"fields": {"size": "small", "tone": 6}}).status_code == 200
    assert client.patch(f"{url}/items/{card}", json={"fields": {"size": "huge"}}).status_code == 422
    assert client.patch(f"{url}/items/{note}", json={"fields": {"size": "large"}}).status_code == 422  # a note's size is its w and h
    items = {i["id"]: i for i in _items(client, url)}
    assert (items[note]["tone"], items[note]["w"], items[note]["h"]) == (1, 300, 180)
    assert (items[card]["size"], items[card]["tone"]) == ("small", 6)
    client.patch(f"{url}/items/{card}", json={"fields": {"size": "", "tone": 0}})
    assert set(next(i for i in _items(client, url) if i["id"] == card)) == {"id", "card_id", "x", "y"}  # back to as it always was


def test_named_frames_are_found_with_the_notes(client, world):
    _, url, _ = setup(client, world)
    client.post(url + "/items/insert", json={"items": [{"type": "frame", "title": "Zephyrine placeholder", "x": 0, "y": 0, "w": 200, "h": 200},
                                                       {"type": "frame", "title": "", "x": 0, "y": 0, "w": 200, "h": 200}]})
    hits = client.get(api(world, "/search"), params={"q": "zephyrine"}).json()["hits"]
    assert [(h["kind"], h["title"]) for h in hits] == [("frame", "Zephyrine placeholder")]
    assert hits[0]["subtitle"] == "Frame on the canvas “Politics”"
    assert client.get(api(world, "/search"), params={"q": "zephyrine", "kinds": "note"}).json()["total"] == 1
    assert client.get(api(world, "/search"), params={"q": "zephyrine", "kinds": "card"}).json()["total"] == 0


# --- P5: formatted notes, checklists, status labels (§25) ---

def test_a_note_keeps_plain_text_and_its_formatting_apart(client, world, data_dir):
    import json
    canvas, url, _ = setup(client, world)
    note, _ = _note(client, url)
    fmt = {"bold": [[0, 5]], "italic": [[6, 11]], "lines": ["h", "b"]}
    changed = client.patch(f"{url}/notes/{note}", json={"text": "Alpha beta\nplaceholder", "format": fmt})
    assert changed.status_code == 200, changed.text
    raw = json.loads((data_dir / world["id"] / "documents" / f"{canvas['id']}.json").read_text(encoding="utf-8"))
    saved = next(i for i in raw["data"]["items"] if i["id"] == note)
    assert saved["text"] == "Alpha beta\nplaceholder"  # search, mentions and export read this
    assert saved["format"] == {"bold": [[0, 5]], "italic": [[6, 11]], "lines": ["h", "b"]}
    # Text alone keeps the formatting, fitted to the new text.
    client.patch(f"{url}/notes/{note}", json={"text": "Alpha"})
    saved = next(i for i in _items(client, url) if i["id"] == note)
    assert saved["format"] == {"bold": [[0, 5]], "lines": ["h"]}
    # None takes it off: the note is written as before P5.
    client.patch(f"{url}/notes/{note}", json={"text": "Alpha", "format": None})
    assert "format" not in next(i for i in _items(client, url) if i["id"] == note)
    assert client.patch(f"{url}/notes/{note}", json={"text": "Alpha", "format": {"lines": ["x"]}}).status_code == 422
    hits = client.get(api(world, "/search"), params={"q": "alpha"}).json()["hits"]
    assert [h["kind"] for h in hits] == ["note"]


def test_a_checklist_is_saved_ticked_found_and_exported(client, world, data_dir):
    import io
    import zipfile
    _, url, _ = setup(client, world)
    made = client.post(url + "/items/insert", json={"items": [{"type": "checklist", "title": "Placeholder list", "x": 0, "y": 0,
                                                               "lines": [{"text": "Zorvath placeholder", "done": False}, {"text": "Second", "done": True}]}]})
    assert made.status_code == 201, made.text
    item = made.json()["item_ids"][0]
    assert client.patch(f"{url}/items/{item}", json={"fields": {"lines": [{"text": "Zorvath placeholder", "done": True}]}}).status_code == 200
    assert client.patch(f"{url}/items/{item}", json={"fields": {"lines": [{"text": "x" * 501}]}}).status_code == 422
    assert client.patch(f"{url}/items/{item}", json={"fields": {"text": "no"}}).status_code == 422
    saved = next(i for i in _items(client, url) if i["id"] == item)
    assert saved["lines"] == [{"text": "Zorvath placeholder", "done": True}] and saved["title"] == "Placeholder list"
    hits = client.get(api(world, "/search"), params={"q": "zorvath"}).json()["hits"]
    assert [(h["kind"], h["title"], h["subtitle"]) for h in hits] == [("checklist", "Placeholder list", "Checklist on the canvas “Politics”")]
    exported = client.get("/api/export/markdown", params={"world": [world["id"]]})
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as z:
        text = next(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith("Politics.md"))  # a canvas with only a checklist
    assert "## Checklists (1)" in text and "- [x] Zorvath placeholder" in text and "## Notes" not in text


def test_status_labels_belong_to_the_world_and_none_are_built_in(client, world):
    _, url, (varn, *_rest) = setup(client, world)
    assert client.get(api(world, "/status-labels")).json() == []
    saved = client.put(api(world, "/status-labels"), json=[{"name": "  Placeholder  one ", "tone": 2}, {"name": "Two", "tone": 0}])
    assert saved.status_code == 200, saved.text
    labels = saved.json()
    assert [(l["name"], l["tone"]) for l in labels] == [("Placeholder one", 2), ("Two", 0)]
    # Renamed with its id: the same label.
    again = client.put(api(world, "/status-labels"), json=[{"id": labels[0]["id"], "name": "Renamed", "tone": 3}]).json()
    assert again[0]["id"] == labels[0]["id"]
    for bad in ([{"name": ""}], [{"name": "a"}, {"name": "A"}], [{"name": "x", "tone": 9}], [{"name": "x" * 41}], {"name": "x"}):
        assert client.put(api(world, "/status-labels"), json=bad).status_code == 422, bad
    assert client.get(api(world, "/workspace")).json()["status_labels"] == again
    card = client.post(url + "/items", json={"cards": [{"card_id": varn, "x": 0, "y": 0}]}).json()["item_ids"][0]
    assert client.patch(f"{url}/items/{card}", json={"fields": {"labels": [again[0]["id"]]}}).status_code == 200
    assert next(i for i in _items(client, url) if i["id"] == card)["labels"] == [again[0]["id"]]


def test_a_new_note_may_come_with_its_formatting(client, world):
    _, url, _ = setup(client, world)
    made = client.post(url + "/notes", json={"notes": [{"text": "Placeholder", "x": 0, "y": 0, "format": {"italic": [[0, 4]]}}]})
    assert made.status_code == 201, made.text
    assert made.json()["document"]["data"]["items"][-1]["format"] == {"italic": [[0, 4]]}
    assert client.post(url + "/notes", json={"notes": [{"text": "x", "x": 0, "y": 0, "format": {"bold": "no"}}]}).status_code == 422


# --- P6: drawing (§25) ---

def test_a_stroke_is_saved_in_its_own_box(client, world, data_dir):
    import json
    canvas, url, _ = setup(client, world)
    made = client.post(url + "/items/insert", json={"items": [
        {"type": "stroke", "tool": "pen", "x": 100, "y": 100, "points": [[-10, 5], [20, -4], [30, 40]], "width": 4, "tone": 2},
        {"type": "stroke", "tool": "arrow", "x": 0, "y": 0, "points": [[50, 50], [0, 0]], "dashed": True},
    ]})
    assert made.status_code == 201, made.text
    pen, arrow = made.json()["item_ids"]
    raw = json.loads((data_dir / world["id"] / "documents" / f"{canvas['id']}.json").read_text(encoding="utf-8"))
    saved = {i["id"]: i for i in raw["data"]["items"]}
    # The smallest point is 0,0: the box is (x, y, w, h); a shape keeps its direction.
    assert saved[pen] == {"id": pen, "type": "stroke", "x": 90, "y": 96, "points": [[0, 9], [30, 0], [40, 44]], "w": 40, "h": 44, "width": 4, "tone": 2}
    assert saved[arrow] == {"id": arrow, "type": "stroke", "x": 0, "y": 0, "tool": "arrow", "points": [[50, 50], [0, 0]], "w": 50, "h": 50, "dashed": True}
    for bad in ({"tool": "rect", "points": [[0, 0]]}, {"tool": "pen", "points": []}, {"tool": "brush", "points": [[0, 0]]},
                {"tool": "pen", "points": [[0, 0]] * 1001}, {"tool": "pen", "points": [[0, 0]], "width": 41}):
        answer = client.post(url + "/items/insert", json={"items": [{"type": "stroke", "x": 0, "y": 0, **bad}]})
        assert answer.status_code == 422, bad
    # Strokes don't count among the 1,000 items, and aren't searched or exported.
    assert client.get(api(world, "/search"), params={"q": "stroke"}).json()["total"] == 0
    assert client.patch(f"{url}/items/{pen}", json={"fields": {"tone": 5, "dashed": True}}).status_code == 200
