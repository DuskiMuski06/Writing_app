"""The map index (app/map_index.py): which pins, regions and paths link to a card,
read from each map's overlays.json and kept fresh. Neutral names only."""

import json
import time

from app import map_index
from app.storage import paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def make_map(client, world, title="Map 01"):
    answer = client.post(api(world, "/maps"), json={"title": title})
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def make_card(client, world, title="Card 0001"):
    return client.post(api(world, "/cards"), json={"type": "character", "title": title}).json()["id"]


def save(client, world, map_id, layers):
    answer = client.put(api(world, f"/maps/{map_id}/overlays"), json={"overlays": {"layers": layers}})
    assert answer.status_code == 200, answer.text


def maps_of(client, world, card_id):
    return client.get(api(world, f"/cards/{card_id}")).json()["maps"]


def layer(layer_id, name, card, *, pins=(), regions=(), paths_=(), labels=()):
    return {"id": layer_id, "name": name,
            "pins": [{"id": i, "x": x, "y": y, "name": n, "card_id": card} for i, x, y, n in pins],
            "regions": [{"id": i, "points": pts, "name": n, "card_id": card} for i, pts, n in regions],
            "paths": [{"id": i, "points": pts, "name": n, "card_id": card} for i, pts, n in paths_],
            "labels": [{"id": i, "x": x, "y": y, "text": t, "color": ""} for i, x, y, t in labels]}


def test_a_card_with_nothing_on_a_map_has_an_empty_list(client, world):
    card = make_card(client, world)
    make_map(client, world)
    assert maps_of(client, world, card) == []
    assert map_index.for_card(world["id"], card) == []


def test_the_cards_places_are_listed_with_their_map_layer_and_position(client, world):
    card, other = make_card(client, world), make_card(client, world, "Card 0002")
    mid = make_map(client, world)
    save(client, world, mid, [layer("layer-a", "Layer A", card,
                                    pins=[("pin-1", 10.5, 20, "Pin A")],
                                    regions=[("region-1", [[0, 0], [10, 0], [10, 20]], "Region A")],
                                    paths_=[("path-1", [[2, 4], [8, 10]], "")],
                                    labels=[("label-1", 5, 5, "Label A")]),
                         layer("layer-b", "Layer B", other, pins=[("pin-2", 1, 1, "")])])
    assert maps_of(client, world, card) == [
        {"map_id": mid, "map_title": "Map 01", "layer_id": "layer-a", "layer_name": "Layer A", "kind": "pin",
         "item_id": "pin-1", "name": "Pin A", "x": 10.5, "y": 20},
        {"map_id": mid, "map_title": "Map 01", "layer_id": "layer-a", "layer_name": "Layer A", "kind": "region",
         "item_id": "region-1", "name": "Region A", "x": 5, "y": 10},
        {"map_id": mid, "map_title": "Map 01", "layer_id": "layer-a", "layer_name": "Layer A", "kind": "path",
         "item_id": "path-1", "name": "", "x": 5, "y": 7},
    ]
    assert [p["item_id"] for p in maps_of(client, world, other)] == ["pin-2"]


def test_places_are_ordered_by_map_title_then_layer_then_kind_then_item(client, world):
    card = make_card(client, world)
    second, first = make_map(client, world, "Map 02"), make_map(client, world, "Map 01")
    both = [layer("layer-a", "Layer A", card, pins=[("pin-a2", 1, 1, ""), ("pin-a1", 2, 2, "")],
                  regions=[("region-a", [[0, 0], [1, 0], [1, 1]], "")]),
            layer("layer-b", "Layer B", card, paths_=[("path-b", [[0, 0], [1, 1]], "")], pins=[("pin-b", 3, 3, "")])]
    save(client, world, second, both)
    save(client, world, first, [both[1], both[0]])
    got = [(p["map_title"], p["layer_id"], p["kind"], p["item_id"]) for p in maps_of(client, world, card)]
    assert got == [("Map 01", "layer-b", "pin", "pin-b"), ("Map 01", "layer-b", "path", "path-b"),
                   ("Map 01", "layer-a", "pin", "pin-a2"), ("Map 01", "layer-a", "pin", "pin-a1"), ("Map 01", "layer-a", "region", "region-a"),
                   ("Map 02", "layer-a", "pin", "pin-a2"), ("Map 02", "layer-a", "pin", "pin-a1"), ("Map 02", "layer-a", "region", "region-a"),
                   ("Map 02", "layer-b", "pin", "pin-b"), ("Map 02", "layer-b", "path", "path-b")]


def test_labels_and_pins_without_a_card_link_are_not_on_a_cards_list(client, world):
    card = make_card(client, world)
    mid = make_map(client, world)
    save(client, world, mid, [layer("layer-a", "Layer A", "", pins=[("pin-1", 1, 1, "Pin A")], labels=[("label-1", 1, 1, "Label A")])])
    assert maps_of(client, world, card) == []


def test_the_list_follows_changes_to_overlays_titles_and_deletions(client, world):
    card = make_card(client, world)
    mid = make_map(client, world)
    save(client, world, mid, [layer("layer-a", "Layer A", card, pins=[("pin-1", 1, 1, "")])])
    assert len(maps_of(client, world, card)) == 1
    save(client, world, mid, [layer("layer-a", "Layer A", card, pins=[("pin-1", 1, 1, ""), ("pin-2", 2, 2, "")])])
    assert [p["item_id"] for p in maps_of(client, world, card)] == ["pin-1", "pin-2"]
    client.patch(api(world, f"/documents/{mid}"), json={"title": "Map 09"})
    assert {p["map_title"] for p in maps_of(client, world, card)} == {"Map 09"}
    assert client.post(api(world, f"/maps/{mid}/layers"), json={"remove": ["layer-a"]}).status_code == 200
    assert maps_of(client, world, card) == []
    save(client, world, mid, [layer("layer-a", "Layer A", card, pins=[("pin-1", 1, 1, "")])])
    assert client.delete(api(world, f"/documents/{mid}")).status_code in (200, 204)
    assert maps_of(client, world, card) == []


def test_a_hand_edit_of_the_overlays_file_is_noticed(client, world):
    card = make_card(client, world)
    mid = make_map(client, world)
    save(client, world, mid, [layer("layer-a", "Layer A", card, pins=[("pin-1", 1, 1, "")])])
    assert len(maps_of(client, world, card)) == 1
    time.sleep(2.1)   # past the window in which a file is always read again
    path = paths.map_overlays_file(world["id"], mid)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["layers"][0]["pins"][0]["card_id"] = ""
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    assert maps_of(client, world, card) == []


def test_a_map_whose_overlays_cannot_be_read_has_no_places_and_others_still_do(client, world):
    card = make_card(client, world)
    bad, good = make_map(client, world, "Map 01"), make_map(client, world, "Map 02")
    save(client, world, good, [layer("layer-a", "Layer A", card, pins=[("pin-1", 1, 1, "")])])
    paths.map_overlays_file(world["id"], bad).parent.mkdir(parents=True, exist_ok=True)
    paths.map_overlays_file(world["id"], bad).write_text("not json", encoding="utf-8")
    assert [p["map_title"] for p in maps_of(client, world, card)] == ["Map 02"]


def test_each_world_has_its_own_index_and_reset_forgets_it(client, world):
    card = make_card(client, world)
    mid = make_map(client, world)
    save(client, world, mid, [layer("layer-a", "Layer A", card, pins=[("pin-1", 1, 1, "")])])
    assert len(map_index.for_card(world["id"], card)) == 1
    other = client.post("/api/worlds", json={"name": "Otherworld"}).json()
    assert map_index.for_card(other["id"], card) == []
    map_index.reset()
    assert len(map_index.for_card(world["id"], card)) == 1
