"""Keyframes and territories of a map's political layer (app/maps.py, app/storage/maps.py,
app/routes/maps.py, app/export.py). Generated neutral names only."""

import io
import json
import zipfile
from pathlib import Path

import pytest

from app import map_format as mf
from app import maps
from app.map_format import POLITICAL
from app.storage import paths
from tests.test_maps import (api, cells_of, detail, doc_of, layer_chunks, make_map, pack,
                             political_chunk, put, put_chunks, tree)

CASES = json.loads((Path(__file__).parent / "fixtures" / "keyframe_cases.json").read_text(encoding="utf-8"))


# --- the shared case table ---

@pytest.mark.parametrize("case", CASES["order"], ids=lambda c: c["name"])
def test_keyframe_order_cases(case):
    keyframes = [{"id": k["id"], "date": {"at": k["at"]}} for k in case["keyframes"]]
    got = maps.keyframe_order(keyframes, lambda date: date["at"])
    assert [k["id"] for k in got] == case["expect"]


@pytest.mark.parametrize("case", CASES["source"], ids=lambda c: c["name"])
def test_chunk_source_cases(case):
    holds = case["holds"]
    for query in case["queries"]:
        got = maps.chunk_source(case["ordered"], lambda kf, chunk: chunk in holds.get(kf, []), query["chunk"], query["upto"])
        assert got == query["expect"], query


# --- helpers ---

@pytest.fixture
def era(client, world):
    answer = client.put(api(world, "/calendar"), json={"eras": [{"name": "Era A", "short": "EA", "length": None, "counts": "up"}], "months": []})
    assert answer.status_code == 200, answer.text
    return answer.json()["eras"][0]["id"]


def date(era, year):
    return {"era": era, "year": year}


def add_kf(client, world, mid, era, year, **extra):
    return client.post(api(world, f"/maps/{mid}/keyframes"), json={"date": date(era, year), **extra})


def new_kf(client, world, mid, era, year):
    before = {k["id"] for k in doc_of(client, world, mid)["data"]["keyframes"]}
    answer = add_kf(client, world, mid, era, year)
    assert answer.status_code == 201, answer.text
    [new] = {k["id"] for k in answer.json()["data"]["keyframes"]} - before
    return new


def kf_chunks(world, mid, kf):
    return layer_chunks(world, mid, f"political/{kf}")


def kf_dir(world, mid, kf):
    return paths.map_dir(world["id"], mid) / "political" / kf


def card(client, world, title="Card 0001"):
    answer = client.post(api(world, "/cards"), json={"type": "character", "title": title})
    assert answer.status_code in (200, 201), answer.text
    return answer.json()["id"]


# --- adding ---

def test_adding_a_keyframe_stores_its_cleaned_date(client, world, era):
    mid = make_map(client, world)["id"]
    answer = add_kf(client, world, mid, era, 5)
    assert answer.status_code == 201
    [kf] = answer.json()["data"]["keyframes"]
    assert kf["id"] and kf["date"] == date(era, 5)
    assert doc_of(client, world, mid)["data"]["keyframes"] == [kf]


def test_a_keyframe_without_a_date_is_refused(client, world, era):
    mid = make_map(client, world)["id"]
    assert client.post(api(world, f"/maps/{mid}/keyframes"), json={}).status_code == 422
    assert client.post(api(world, f"/maps/{mid}/keyframes"), json={"date": {}}).status_code == 422
    assert doc_of(client, world, mid)["data"]["keyframes"] == []


def test_a_date_outside_the_calendar_is_refused(client, world, era):
    mid = make_map(client, world)["id"]
    assert client.post(api(world, f"/maps/{mid}/keyframes"), json={"date": {"era": "no-such-era", "year": 1}}).status_code == 422
    assert add_kf(client, world, mid, era, 0).status_code == 422


def test_a_second_keyframe_at_the_same_date_is_refused(client, world, era):
    mid = make_map(client, world)["id"]
    assert add_kf(client, world, mid, era, 5).status_code == 201
    assert add_kf(client, world, mid, era, 5).status_code == 422
    assert len(doc_of(client, world, mid)["data"]["keyframes"]) == 1


def test_a_keyframe_can_be_added_back_under_its_own_id(client, world, era):
    mid = make_map(client, world)["id"]
    answer = add_kf(client, world, mid, era, 5, id="kf-back")
    assert answer.status_code == 201
    assert [k["id"] for k in answer.json()["data"]["keyframes"]] == ["kf-back"]


def test_an_id_already_present_is_refused(client, world, era):
    mid = make_map(client, world)["id"]
    add_kf(client, world, mid, era, 5, id="kf-back")
    assert add_kf(client, world, mid, era, 6, id="kf-back").status_code == 422


def test_an_id_of_base_is_refused(client, world, era):
    mid = make_map(client, world)["id"]
    assert add_kf(client, world, mid, era, 5, id="base").status_code == 422


# --- moving ---

def test_a_keyframes_date_can_move(client, world, era):
    mid = make_map(client, world)["id"]
    kf = new_kf(client, world, mid, era, 5)
    answer = client.patch(api(world, f"/maps/{mid}/keyframes/{kf}"), json={"date": date(era, 9)})
    assert answer.status_code == 200
    assert answer.json()["data"]["keyframes"] == [{"id": kf, "date": date(era, 9)}]


def test_a_keyframe_can_not_move_onto_another_keyframes_date(client, world, era):
    mid = make_map(client, world)["id"]
    new_kf(client, world, mid, era, 5)
    kf = new_kf(client, world, mid, era, 6)
    assert client.patch(api(world, f"/maps/{mid}/keyframes/{kf}"), json={"date": date(era, 5)}).status_code == 422
    assert client.patch(api(world, f"/maps/{mid}/keyframes/{kf}"), json={"date": date(era, 6)}).status_code == 200  # its own date is fine


def test_moving_an_unknown_keyframe_is_404(client, world, era):
    mid = make_map(client, world)["id"]
    assert client.patch(api(world, f"/maps/{mid}/keyframes/kf-none"), json={"date": date(era, 9)}).status_code == 404


# --- deleting ---

def test_deleting_a_keyframe_removes_it_and_its_folder(client, world, era):
    mid = make_map(client, world)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(1, 1): 1})}, keyframe=kf)
    assert kf_dir(world, mid, kf).is_dir()
    answer = client.delete(api(world, f"/maps/{mid}/keyframes/{kf}"))
    assert answer.status_code == 200 and answer.json()["data"]["keyframes"] == []
    assert not kf_dir(world, mid, kf).exists()


def test_deleting_an_unknown_keyframe_is_404(client, world, era):
    mid = make_map(client, world)["id"]
    assert client.delete(api(world, f"/maps/{mid}/keyframes/kf-none")).status_code == 404


# --- the generic document patch ---

def test_the_document_patch_does_not_change_keyframes(client, world, era):
    mid = make_map(client, world)["id"]
    new_kf(client, world, mid, era, 5)
    before = doc_of(client, world, mid)["data"]
    answer = client.patch(api(world, f"/documents/{mid}"), json={"data": {"keyframes": [], "grid": True}})
    assert answer.status_code == 422 and "data.keyframes" in detail(answer)["errors"]
    assert doc_of(client, world, mid)["data"] == before


def test_positions_from_and_date_can_be_set_through_the_document_patch(client, world, era):
    mid = make_map(client, world)["id"]
    kf = new_kf(client, world, mid, era, 5)
    answer = client.patch(api(world, f"/documents/{mid}"), json={"data": {"positions_from": kf, "date": date(era, 3)}})
    assert answer.status_code == 200, answer.text
    data = doc_of(client, world, mid)["data"]
    assert data["positions_from"] == kf and data["date"] == date(era, 3)


# --- chunks at a keyframe ---

def test_political_chunks_saved_at_a_keyframe_go_in_its_folder_and_leave_the_base(client, world, era):
    mid = make_map(client, world)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(1, 1): 7})}, keyframe=kf)
    assert cells_of(world, mid, POLITICAL, f"political/{kf}") == {(1, 1): 7}
    assert layer_chunks(world, mid, "political/base") == {}


def test_a_keyframes_region_is_served_with_the_keyframe_parameter(client, world, era):
    mid = make_map(client, world, 256, 256)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(2, 3): political_chunk({(1, 1): 7})}, keyframe=kf)
    answer = client.get(api(world, f"/maps/{mid}/regions/political/0/0"), params={"keyframe": kf})
    assert answer.status_code == 200
    assert 3 * 8 + 2 in mf.read_region(answer.content).chunks
    base = client.get(api(world, f"/maps/{mid}/regions/political/0/0"))
    assert base.status_code == 404 or 3 * 8 + 2 not in mf.read_region(base.content).chunks


def test_the_map_lists_keyframe_regions(client, world, era):
    mid = make_map(client, world, 128, 128)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(1, 1): 7})}, keyframe=kf)
    regions = client.get(api(world, f"/maps/{mid}")).json()["regions"]
    assert regions["keyframes"] == {kf: [[0, 0]]}


def test_a_ground_pack_with_a_keyframe_is_refused(client, world, era):
    mid = make_map(client, world)["id"]
    kf = new_kf(client, world, mid, era, 5)
    answer = put(client, world, mid, pack(mf.GROUND, {(0, 0): None}), keyframe=kf)
    assert answer.status_code == 422


def test_an_unknown_keyframe_is_refused(client, world, era):
    mid = make_map(client, world)["id"]
    answer = put(client, world, mid, pack(POLITICAL, {(0, 0): political_chunk({(1, 1): 1})}), keyframe="kf-none")
    assert answer.status_code == 422
    assert layer_chunks(world, mid, "political/kf-none") == {}


def test_an_all_zero_chunk_at_a_keyframe_is_kept_as_present(client, world, era):
    mid = make_map(client, world, 128, 128)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(1, 0): political_chunk({})}, keyframe=kf)
    region = mf.read_region(paths.region_file(world["id"], mid, "political", 0, 0, kf).read_bytes())
    assert 1 in region.chunks


def test_an_empty_payload_removes_a_keyframe_chunk(client, world, era):
    mid = make_map(client, world, 128, 128)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(1, 0): political_chunk({})}, keyframe=kf)
    put_chunks(client, world, mid, POLITICAL, {(1, 0): None}, keyframe=kf)
    assert (1, 0) not in kf_chunks(world, mid, kf)


def test_a_chunk_saved_at_one_keyframe_leaves_the_other_alone(client, world, era):
    mid = make_map(client, world)["id"]
    k1, k2 = new_kf(client, world, mid, era, 5), new_kf(client, world, mid, era, 6)
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(2, 2): 3})}, keyframe=k2)
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(5, 5): 4})}, keyframe=k1)
    assert cells_of(world, mid, POLITICAL, f"political/{k2}") == {(2, 2): 3}
    assert cells_of(world, mid, POLITICAL, f"political/{k1}") == {(5, 5): 4}


# --- territories ---

def post_territory(client, world, mid, body):
    return client.post(api(world, f"/maps/{mid}/territories"), json=body)


def test_territories_get_the_next_number(client, world):
    mid = make_map(client, world)["id"]
    one, two = post_territory(client, world, mid, {}), post_territory(client, world, mid, {})
    assert one.status_code == 200 and one.json()["id"] == 1 and two.json()["id"] == 2
    assert [t["id"] for t in doc_of(client, world, mid)["data"]["territories"]] == [1, 2]


def test_a_territory_can_be_given_a_colour_and_a_card(client, world):
    mid = make_map(client, world)["id"]
    cid = card(client, world)
    post_territory(client, world, mid, {})
    answer = post_territory(client, world, mid, {"id": 1, "color": "#aabbcc", "card_id": cid})
    assert answer.status_code == 200
    [t] = doc_of(client, world, mid)["data"]["territories"]
    assert t["id"] == 1 and t["color"] == "#aabbcc" and t["card_id"] == cid


def test_an_unknown_territory_key_is_refused(client, world):
    mid = make_map(client, world)["id"]
    assert post_territory(client, world, mid, {"name": "x"}).status_code == 422


def test_a_bad_territory_colour_is_refused(client, world):
    mid = make_map(client, world)["id"]
    post_territory(client, world, mid, {})
    assert post_territory(client, world, mid, {"id": 1, "color": "red"}).status_code == 422
    assert doc_of(client, world, mid)["data"]["territories"][0]["color"] == ""


def test_an_unknown_territory_number_is_404(client, world):
    mid = make_map(client, world)["id"]
    assert post_territory(client, world, mid, {"id": 9, "color": "#aabbcc"}).status_code == 404


def test_a_territory_can_not_be_removed(client, world):
    mid = make_map(client, world)["id"]
    post_territory(client, world, mid, {})
    assert client.delete(api(world, f"/maps/{mid}/territories/1")).status_code in (404, 405)
    assert client.patch(api(world, f"/documents/{mid}"), json={"data": {"territories": []}}).status_code == 422
    assert len(doc_of(client, world, mid)["data"]["territories"]) == 1


# --- resize ---

def resize(client, world, mid, size, anchor, **extra):
    return client.post(api(world, f"/maps/{mid}/resize"), json={"width": size, "height": size, "anchor": anchor, **extra})


def test_extending_from_the_north_west_keeps_a_keyframes_chunks_in_place(client, world, era):
    mid = make_map(client, world, 128, 128)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(3, 4): 5}), (1, 1): political_chunk({})}, keyframe=kf)
    assert resize(client, world, mid, 200, "nw").status_code == 200
    assert set(kf_chunks(world, mid, kf)) == {(0, 0), (1, 1)}
    assert cells_of(world, mid, POLITICAL, f"political/{kf}") == {(3, 4): 5}


def test_extending_from_the_south_east_moves_a_keyframes_chunk_one_chunk(client, world, era):
    mid = make_map(client, world, 64, 64)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(3, 4): 5})}, keyframe=kf)
    assert resize(client, world, mid, 128, "se").status_code == 200
    assert set(kf_chunks(world, mid, kf)) == {(1, 1)}
    assert cells_of(world, mid, POLITICAL, f"political/{kf}") == {(64 + 3, 64 + 4): 5}


def test_a_crop_cutting_keyframe_only_territory_needs_a_confirm(client, world, era):
    mid = make_map(client, world, 128, 128)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(1, 1): political_chunk({(2, 2): 5})}, keyframe=kf)
    refused = resize(client, world, mid, 64, "nw")
    assert refused.status_code == 409 and detail(refused)["lost"]["territory"] == 1
    assert doc_of(client, world, mid)["data"]["width"] == 128
    done = resize(client, world, mid, 64, "nw", confirm=True)
    assert done.status_code == 200 and done.json()["data"]["width"] == 64
    assert cells_of(world, mid, POLITICAL, f"political/{kf}") == {}


# --- nested ---

def put_pin(client, world, mid, cid, n=1):
    body = {"put": [{"id": "layer-1", "name": "Layer 1", "pins": [{"id": f"pin-{n}", "x": 10, "y": 10, "name": "", "card_id": cid}]}]}
    answer = client.post(api(world, f"/maps/{mid}/layers"), json=body)
    assert answer.status_code in (200, 201), answer.text


def set_parent(client, world, mid, parent):
    answer = client.post(api(world, f"/maps/{mid}/parent"), json={"parent_map_id": parent})
    assert answer.status_code == 200, answer.text


def test_nested_lists_parents_and_places_under_the_map(client, world):
    top, child, grand, other, deep = (make_map(client, world, title=f"Map {n:02d}")["id"] for n in range(1, 6))
    set_parent(client, world, child, top)
    set_parent(client, world, grand, child)
    set_parent(client, world, deep, grand)
    cards = {name: card(client, world, f"Card {n:04d}") for n, name in enumerate(("top", "child", "grand", "other"), 1)}
    for mid, name in ((top, "top"), (child, "child"), (grand, "grand"), (other, "other")):
        put_pin(client, world, mid, cards[name])
    answer = client.get(api(world, f"/maps/{top}/nested"))
    assert answer.status_code == 200
    got = answer.json()
    assert got["parents"] == {top: "", child: top, grand: child, other: "", deep: grand}
    placed = {(p["map_id"], p["card_id"]) for p in got["places"]}
    assert (child, cards["child"]) in placed and (grand, cards["grand"]) in placed
    assert (top, cards["top"]) not in placed and (other, cards["other"]) not in placed
    assert all(p["kind"] in ("pin", "region") for p in got["places"])


def test_nested_of_an_unknown_map_is_404(client, world):
    assert client.get(api(world, "/maps/map-99/nested")).status_code == 404


# --- export ---

def test_the_export_lists_territories_and_keyframes(client, world, era):
    mid = make_map(client, world, title="Map 01")["id"]
    cid = card(client, world, "Card 0001")
    post_territory(client, world, mid, {})
    post_territory(client, world, mid, {})
    post_territory(client, world, mid, {"id": 1, "card_id": cid})
    add_kf(client, world, mid, era, 5)
    add_kf(client, world, mid, era, 9)
    answer = client.get("/api/export/markdown", params={"world": [world["id"]], "hidden": "true"})
    assert answer.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(answer.content))
    [name] = [n for n in archive.namelist() if n.endswith("Maps/Map 01.md")]
    text = archive.read(name).decode("utf-8")
    assert "## Territories\n\n- 1: [Card 0001](<../Cards/Card 0001.md>)\n- 2: (not linked)\n" in text
    section = text.split("## Keyframes\n\n", 1)[1]
    lines = [ln for ln in section.splitlines() if ln.startswith("- ")]
    assert len(lines) == 2 and "5" in lines[0] and "9" in lines[1]


# --- trash ---

def test_restoring_a_deleted_map_brings_its_keyframe_folder_back(client, world, era):
    mid = make_map(client, world, 128, 128)["id"]
    kf = new_kf(client, world, mid, era, 5)
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(1, 1): 7})}, keyframe=kf)
    files = tree(world, mid)
    entry = client.delete(api(world, f"/documents/{mid}")).json()["trash"]
    assert not paths.map_dir(world["id"], mid).exists()
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["id"] == mid
    assert tree(world, mid) == files
    assert cells_of(world, mid, POLITICAL, f"political/{kf}") == {(1, 1): 7}
    assert [k["id"] for k in doc_of(client, world, mid)["data"]["keyframes"]] == [kf]
