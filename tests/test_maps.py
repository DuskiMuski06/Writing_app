"""Painted maps on the server (app/maps.py, app/storage/maps.py, app/routes/maps.py):
creating one, the manifest rules, saving chunks into region files, damaged chunks,
atomic writes, overlays, resizing (with crash recovery), the trash, and the terrain
library. Generated neutral names only, in throwaway folders; maps are small."""

import json
import os
import struct

import pytest

from app import map_format as mf
from app import maps
from app.map_format import CELLS, CHUNK, GROUND, POLITICAL, RAW_SIZE
from app.storage import atomic, history, paths, trash
from app.storage import maps as map_store

ELEV = 128    # a new map's default_elevation
PAINTED = 200  # the elevation the helpers give a painted cell


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


# --- helpers ---

def make_map(client, world, width=64, height=64, title="Map 01"):
    answer = client.post(api(world, "/maps"), json={"title": title, "width": width, "height": height})
    assert answer.status_code == 201, answer.text
    return answer.json()


def ground_chunk(cells, elevation=PAINTED):
    """A ground chunk: `cells` is {(local x, local y): terrain}."""
    terrain, height = bytearray(CELLS), bytearray([ELEV]) * CELLS
    for (x, y), value in cells.items():
        terrain[y * CHUNK + x] = value
        height[y * CHUNK + x] = elevation
    return mf.ground_raw(bytes(terrain), bytes(height))


def political_chunk(cells):
    raw = bytearray(RAW_SIZE)
    for (x, y), value in cells.items():
        struct.pack_into("<H", raw, 2 * (y * CHUNK + x), value)
    return bytes(raw)


def pack(kind, chunks):
    """A chunk pack from {(cx, cy): raw or None (make it absent)}."""
    return mf.write_chunk_pack(kind, [(cx, cy, mf.pack_chunk(raw) if raw else b"") for (cx, cy), raw in chunks.items()])


def put(client, world, map_id, body, **params):
    return client.put(api(world, f"/maps/{map_id}/chunks"), content=body, params=params,
                      headers={"content-type": "application/octet-stream"})


def put_chunks(client, world, map_id, kind, chunks, **params):
    answer = put(client, world, map_id, pack(kind, chunks), **params)
    assert answer.status_code == 200, answer.text
    return answer.json()


def paint(client, world, map_id, cells, kind=GROUND):
    """Paint single cells {(x, y): value} (one save, every chunk they touch)."""
    grouped = {}
    for (x, y), value in cells.items():
        grouped.setdefault((x // CHUNK, y // CHUNK), {})[(x % CHUNK, y % CHUNK)] = value
    make = ground_chunk if kind == GROUND else political_chunk
    return put_chunks(client, world, map_id, kind, {key: make(local) for key, local in grouped.items()})


def layer_chunks(world, map_id, rel="ground"):
    """Every present chunk of a layer on disk, {(cx, cy): raw}; none may be damaged."""
    folder = paths.map_dir(world["id"], map_id) / rel
    found = {}
    if folder.is_dir():
        for entry in folder.iterdir():
            match = paths.REGION_FILE.match(entry.name)
            if match:
                rx, ry = int(match.group(1)), int(match.group(2))
                region = mf.read_region(entry.read_bytes())
                assert not region.corrupt
                for index, payload in region.chunks.items():
                    found[(rx * 8 + index % 8, ry * 8 + index // 8)] = mf.unpack_chunk(payload)
    return found


def cells_of(world, map_id, kind=GROUND, rel="ground"):
    """Every cell that isn't the default, {(x, y): value}, over the whole padded layer.
    A ground value is (terrain, elevation); a political one is the territory number."""
    cells = {}
    for (cx, cy), raw in layer_chunks(world, map_id, rel).items():
        for y in range(CHUNK):
            for x in range(CHUNK):
                at = y * CHUNK + x
                if kind == GROUND:
                    value = (raw[at], raw[CELLS + at])
                    if value != (0, ELEV):
                        cells[(cx * CHUNK + x, cy * CHUNK + y)] = value
                else:
                    value = struct.unpack_from("<H", raw, 2 * at)[0]
                    if value:
                        cells[(cx * CHUNK + x, cy * CHUNK + y)] = value
    return cells


def painted_value(terrain):
    return (terrain, PAINTED)


def moved(cells, dx, dy, width, height):
    return {(x + dx, y + dy): v for (x, y), v in cells.items() if 0 <= x + dx < width and 0 <= y + dy < height}


def tree(world, map_id):
    """The map's folder as {relative path: bytes}."""
    root = paths.map_dir(world["id"], map_id)
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()} if root.exists() else {}


def doc_of(client, world, map_id):
    return client.get(api(world, f"/documents/{map_id}")).json()


def region_path(world, map_id, rx=0, ry=0, layer="ground"):
    return paths.region_file(world["id"], map_id, layer, rx, ry)


def damage(path, index):
    """Flip one byte inside chunk `index`'s stored payload."""
    data = bytearray(path.read_bytes())
    offset, length, _crc = struct.unpack_from("<III", data, 10 + 12 * index)
    assert length > 0
    data[offset + length // 2] ^= 0xFF
    path.write_bytes(bytes(data))


def detail(answer):
    return answer.json()["detail"]


# --- 1. create ---

def test_a_map_is_created_with_the_asked_size_and_a_seed(client, world):
    doc = make_map(client, world, 200, 130, "Map 01")
    assert doc["kind"] == "map" and doc["title"] == "Map 01"
    assert doc["data"]["width"] == 200 and doc["data"]["height"] == 130
    assert isinstance(doc["data"]["seed"], int) and 0 <= doc["data"]["seed"] < 2 ** 32
    assert doc["data"]["default_elevation"] == ELEV
    assert not paths.map_dir(world["id"], doc["id"]).exists()  # no files until something is painted
    listed = client.get(api(world, "/documents")).json()
    assert [d for d in listed if d["id"] == doc["id"]][0]["kind"] == "map"
    assert doc_of(client, world, doc["id"])["data"]["width"] == 200


def test_a_map_without_a_size_gets_the_default(client, world):
    answer = client.post(api(world, "/maps"), json={"title": "Map 01"})
    assert answer.status_code == 201
    assert answer.json()["data"]["width"] == maps.DEFAULT_SIDE == answer.json()["data"]["height"]


@pytest.mark.parametrize("bad", [63, 4097, "x", True, 100.5, None, 0, -64])
@pytest.mark.parametrize("key", ["width", "height"])
def test_a_bad_size_is_refused(client, world, key, bad):
    body = {"title": "Map 01", "width": 64, "height": 64, key: bad}
    answer = client.post(api(world, "/maps"), json=body)
    assert answer.status_code == 422 and key in detail(answer)["errors"]
    assert client.get(api(world, "/documents")).json() == []


def test_an_empty_title_and_an_unknown_folder_are_refused(client, world):
    for title in ("", "   "):
        answer = client.post(api(world, "/maps"), json={"title": title, "width": 64, "height": 64})
        assert answer.status_code == 422 and "title" in detail(answer)["errors"]
    answer = client.post(api(world, "/maps"), json={"title": "Map 01", "folder_id": "no-such-folder"})
    assert answer.status_code == 422 and "folder_id" in detail(answer)["errors"]
    assert client.get(api(world, "/documents")).json() == []


def test_the_generic_create_gives_the_default_size_and_drops_managed_keys(client, world):
    answer = client.post(api(world, "/documents"), json={
        "kind": "map", "title": "Map 02", "data": {"width": 100, "height": 100, "seed": 5, "grid": True}})
    assert answer.status_code == 201, answer.text
    data = answer.json()["data"]
    assert data["width"] == maps.DEFAULT_SIDE and data["height"] == maps.DEFAULT_SIDE
    assert data["seed"] == 0 and data["grid"] is True  # seed is managed too; grid is not
    assert any(d["id"] == answer.json()["id"] for d in client.get(api(world, "/documents")).json())


# --- 2. the manifest ---

def test_the_generic_patch_changes_title_view_grid_and_sea_level(client, world):
    doc = make_map(client, world)
    answer = client.patch(api(world, f"/documents/{doc['id']}"), json={
        "title": "Map 02", "data": {"view": {"x": 10, "y": 20, "zoom": 3.4}, "grid": True, "sea_level": 40}})
    assert answer.status_code == 200, answer.text
    got = answer.json()
    assert got["title"] == "Map 02" and got["data"]["grid"] is True and got["data"]["sea_level"] == 40
    assert got["data"]["view"] == {"x": 10, "y": 20, "zoom": 3}  # snapped to an allowed zoom
    assert got["data"]["width"] == 64  # untouched
    answer = client.patch(api(world, f"/documents/{doc['id']}"), json={"data": {"view": {"x": 1, "y": 1, "zoom": 0.3}}})
    assert answer.json()["data"]["view"]["zoom"] == 0.25
    for zoom in maps.ZOOMS:
        answer = client.patch(api(world, f"/documents/{doc['id']}"), json={"data": {"view": {"x": 0, "y": 0, "zoom": zoom}}})
        assert answer.json()["data"]["view"]["zoom"] == zoom


def test_a_sea_level_out_of_range_is_refused(client, world):
    doc = make_map(client, world)
    answer = client.patch(api(world, f"/documents/{doc['id']}"), json={"data": {"sea_level": 300}})
    assert answer.status_code == 422
    assert doc_of(client, world, doc["id"])["data"]["sea_level"] == 0


@pytest.mark.parametrize("key", sorted(maps.MANAGED))
def test_every_managed_key_is_refused(client, world, key):
    doc = make_map(client, world)
    value = {"width": 100, "height": 100, "seed": 1, "terrains": ["terrain-a"], "territories": [], "parent_map_id": "map-02", "keyframes": []}[key]
    answer = client.patch(api(world, f"/documents/{doc['id']}"), json={"data": {key: value, "grid": True}})
    assert answer.status_code == 422 and f"data.{key}" in detail(answer)["errors"]
    assert doc_of(client, world, doc["id"])["data"] == doc["data"]  # nothing of the patch went in


def test_a_map_cannot_be_duplicated(client, world):
    doc = make_map(client, world)
    paint(client, world, doc["id"], {(1, 1): 1})
    answer = client.post(api(world, f"/documents/{doc['id']}/duplicate"))
    assert answer.status_code == 422 and "errors" in detail(answer)
    assert [d["id"] for d in client.get(api(world, "/documents")).json()] == [doc["id"]]


def test_saving_a_map_keeps_no_history(client, world):
    def kept(doc_id):
        folder = history.item_dir(world["id"], "document", doc_id)
        return sorted(p.name for p in folder.glob("*.json")) if folder.is_dir() else []

    # The control: another kind of document does keep the version it replaces.
    other = client.post(api(world, "/documents"), json={"kind": "canvas", "title": "Board 01"}).json()
    for n in range(3):
        client.patch(api(world, f"/documents/{other['id']}"), json={"title": f"Board {n + 2:02d}"})
    assert kept(other["id"])

    doc = make_map(client, world)
    for n in range(4):
        assert client.patch(api(world, f"/documents/{doc['id']}"), json={"title": f"Map {n + 2:02d}", "data": {"grid": n % 2 == 0}}).status_code == 200
    assert kept(doc["id"]) == []
    assert doc_of(client, world, doc["id"])["revision"] > 4


# --- 3. chunks round trip ---

def test_saved_chunks_come_back_from_the_region_endpoint(client, world):
    doc = make_map(client, world, 512, 512)
    one, two = ground_chunk({(1, 2): 3, (60, 61): 4}), ground_chunk({(0, 0): 9})
    answer = put_chunks(client, world, doc["id"], GROUND, {(1, 0): one, (2, 3): two})
    assert answer == {"layer": "ground", "keyframe": "base", "chunks": 2, "regions": [[0, 0]]}

    got = client.get(api(world, f"/maps/{doc['id']}/regions/ground/0/0"))
    assert got.status_code == 200 and got.headers["content-type"] == "application/octet-stream"
    assert got.headers["cache-control"] == "no-store"
    assert got.content == region_path(world, doc["id"]).read_bytes()
    region = mf.read_region(got.content)
    assert region.kind == GROUND and not region.corrupt
    assert {i: mf.unpack_chunk(p) for i, p in region.chunks.items()} == {1: one, 3 * 8 + 2: two}

    opened = client.get(api(world, f"/maps/{doc['id']}")).json()
    assert opened["regions"] == {"ground": [[0, 0]], "political": [], "keyframes": {}}
    assert opened["document"]["id"] == doc["id"] and opened["zooms"] == list(maps.ZOOMS)


def test_a_second_save_in_the_same_region_keeps_the_first(client, world):
    doc = make_map(client, world, 128, 128)
    one, two, newer = ground_chunk({(1, 1): 1}), ground_chunk({(2, 2): 2}), ground_chunk({(3, 3): 3})
    put_chunks(client, world, doc["id"], GROUND, {(1, 0): one})
    put_chunks(client, world, doc["id"], GROUND, {(0, 1): two})
    assert layer_chunks(world, doc["id"]) == {(1, 0): one, (0, 1): two}
    put_chunks(client, world, doc["id"], GROUND, {(1, 0): newer})  # replacing one chunk keeps the other
    assert layer_chunks(world, doc["id"]) == {(1, 0): newer, (0, 1): two}


def test_an_empty_payload_makes_a_chunk_absent_again(client, world):
    doc = make_map(client, world, 128, 128)
    one, two = ground_chunk({(1, 1): 1}), ground_chunk({(2, 2): 2})
    put_chunks(client, world, doc["id"], GROUND, {(0, 0): one, (1, 0): two})
    put_chunks(client, world, doc["id"], GROUND, {(0, 0): None})
    assert layer_chunks(world, doc["id"]) == {(1, 0): two}
    put_chunks(client, world, doc["id"], GROUND, {(1, 0): None})
    assert layer_chunks(world, doc["id"]) == {}
    assert region_path(world, doc["id"]).exists()  # the file stays, with nothing in it
    assert mf.read_region(region_path(world, doc["id"]).read_bytes()).chunks == {}


def test_political_chunks_go_to_the_base_folder(client, world):
    doc = make_map(client, world, 128, 128)
    raw = political_chunk({(4, 5): 7, (63, 63): 65535})
    answer = put_chunks(client, world, doc["id"], POLITICAL, {(1, 1): raw})
    assert answer["layer"] == "political"
    path = paths.map_dir(world["id"], doc["id"]) / "political" / "base" / "r.0.0.bin"
    assert path.is_file() and not (paths.map_dir(world["id"], doc["id"]) / "ground").exists()
    assert layer_chunks(world, doc["id"], "political/base") == {(1, 1): raw}
    got = client.get(api(world, f"/maps/{doc['id']}/regions/political/0/0"))
    assert got.status_code == 200 and mf.read_region(got.content).kind == POLITICAL
    assert client.get(api(world, f"/maps/{doc['id']}")).json()["regions"] == {"ground": [], "political": [[0, 0]], "keyframes": {}}


def test_chunks_in_different_regions_rewrite_only_their_own_files(client, world):
    doc = make_map(client, world, 600, 64)  # 10 chunks across: regions 0 and 1
    mid = doc["id"]
    answer = put_chunks(client, world, mid, GROUND, {(0, 0): ground_chunk({(1, 1): 1}), (9, 0): ground_chunk({(2, 2): 2})})
    assert answer["regions"] == [[0, 0], [1, 0]]
    first, second = region_path(world, mid, 0, 0), region_path(world, mid, 1, 0)
    first_bytes, first_stamp = first.read_bytes(), first.stat().st_mtime_ns
    second_bytes = second.read_bytes()

    answer = put_chunks(client, world, mid, GROUND, {(8, 0): ground_chunk({(3, 3): 3})})
    assert answer["regions"] == [[1, 0]]
    assert first.read_bytes() == first_bytes and first.stat().st_mtime_ns == first_stamp
    assert second.read_bytes() != second_bytes
    assert sorted(layer_chunks(world, mid)) == [(0, 0), (8, 0), (9, 0)]
    assert client.get(api(world, f"/maps/{mid}")).json()["regions"]["ground"] == [[0, 0], [1, 0]]


# --- 4. absent chunks ---

def test_a_chunk_never_saved_is_absent_and_reads_as_the_default(client, world):
    doc = make_map(client, world, 128, 128)
    assert client.get(api(world, f"/maps/{doc['id']}/regions/ground/0/0")).status_code == 404  # no file yet
    put_chunks(client, world, doc["id"], GROUND, {(0, 0): ground_chunk({(1, 1): 5})})
    region = mf.read_region(client.get(api(world, f"/maps/{doc['id']}/regions/ground/0/0")).content)
    assert set(region.chunks) == {0} and region.corrupt == []
    assert 5 not in region.chunks  # absent: not in the table
    default = mf.default_raw(GROUND, doc["data"]["default_elevation"])
    terrain, elevation = mf.split_ground(default)
    assert terrain == bytes(CELLS) and elevation == bytes([doc["data"]["default_elevation"]]) * CELLS
    assert mf.default_raw(POLITICAL) == bytes(RAW_SIZE)
    assert mf.is_default(GROUND, default, ELEV)


# --- 5. refusals that write nothing ---

@pytest.mark.parametrize("body", [b"", b"not a chunk pack at all", b"WMCH", b"WMRG" + bytes(40)])
def test_a_body_that_is_not_a_chunk_pack_is_refused(client, world, body):
    doc = make_map(client, world)
    answer = put(client, world, doc["id"], body)
    assert answer.status_code == 422 and "body" in detail(answer)["errors"]
    assert tree(world, doc["id"]) == {}


def test_a_chunk_outside_the_map_is_refused_and_nothing_is_written(client, world):
    doc = make_map(client, world, 64, 64)
    inside = ground_chunk({(1, 1): 1})
    answer = put(client, world, doc["id"], pack(GROUND, {(0, 0): inside, (1, 0): inside}))
    assert answer.status_code == 422 and "outside" in detail(answer)["errors"]["body"]
    assert not paths.map_dir(world["id"], doc["id"]).exists()  # not even the chunk that was inside
    answer = put(client, world, doc["id"], pack(GROUND, {(64, 0): inside}))  # beyond any map
    assert answer.status_code == 422 and tree(world, doc["id"]) == {}
    # a map 100 cells across has two chunk columns, no third
    wide = make_map(client, world, 100, 64, "Map 02")
    assert put(client, world, wide["id"], pack(GROUND, {(1, 0): inside})).status_code == 200
    assert put(client, world, wide["id"], pack(GROUND, {(2, 0): inside})).status_code == 422


def test_a_pack_that_is_corrupt_or_lies_is_refused(client, world):
    doc = make_map(client, world)
    good = mf.pack_chunk(ground_chunk({(1, 1): 1}))
    for body in (
        mf.write_chunk_pack(GROUND, [(0, 0, good[:-3])]),             # a cut stream
        mf.write_chunk_pack(GROUND, [(0, 0, good), (0, 0, good)]),    # the same chunk twice
        mf.write_chunk_pack(GROUND, [(0, 0, good)]) + b"x",           # trailing bytes
        mf.write_chunk_pack(GROUND, [(0, 0, good)])[:-5],             # cut short
    ):
        assert put(client, world, doc["id"], body).status_code == 422
    assert tree(world, doc["id"]) == {}


def test_a_body_over_the_size_limit_is_refused(client, world, monkeypatch):
    import app.routes.maps as routes
    doc = make_map(client, world)
    body = pack(GROUND, {(0, 0): ground_chunk({(x, x): x % 250 + 1 for x in range(CHUNK)})})
    monkeypatch.setattr(routes, "MAX_PACK", 50)
    assert len(body) > 50
    answer = put(client, world, doc["id"], body)
    assert answer.status_code == 413
    assert tree(world, doc["id"]) == {}
    monkeypatch.setattr(routes, "MAX_PACK", len(body))
    assert put(client, world, doc["id"], body).status_code == 200


def test_an_unknown_map_is_not_found_everywhere(client, world):
    body = pack(GROUND, {(0, 0): ground_chunk({(1, 1): 1})})
    assert client.get(api(world, "/maps/map-99")).status_code == 404
    assert client.get(api(world, "/maps/map-99/regions/ground/0/0")).status_code == 404
    assert put(client, world, "map-99", body).status_code == 404
    assert client.get(api(world, "/maps/map-99/overlays")).status_code == 404
    assert client.put(api(world, "/maps/map-99/overlays"), json={"overlays": {}}).status_code == 404
    assert client.post(api(world, "/maps/map-99/resize"), json={"width": 100, "height": 100}).status_code == 404
    assert not paths.maps_dir(world["id"]).exists()


def test_a_document_of_another_kind_is_not_a_map(client, world):
    other = client.post(api(world, "/documents"), json={"kind": "canvas", "title": "Board 01"}).json()
    body = pack(GROUND, {(0, 0): ground_chunk({(1, 1): 1})})
    assert client.get(api(world, f"/maps/{other['id']}")).status_code == 404
    assert client.get(api(world, f"/maps/{other['id']}/regions/ground/0/0")).status_code == 404
    assert put(client, world, other["id"], body).status_code == 404
    assert client.get(api(world, f"/maps/{other['id']}/overlays")).status_code == 404
    assert client.put(api(world, f"/maps/{other['id']}/overlays"), json={"overlays": {}}).status_code == 404
    assert client.post(api(world, f"/maps/{other['id']}/resize"), json={"width": 100, "height": 100}).status_code == 404
    assert not paths.map_dir(world["id"], other["id"]).exists()


def test_bad_region_addresses_are_refused_and_nothing_is_read(client, world, monkeypatch):
    doc = make_map(client, world)
    paint(client, world, doc["id"], {(1, 1): 1})
    reads = []
    real = atomic.read_bytes
    monkeypatch.setattr(atomic, "read_bytes", lambda path: (reads.append(path), real(path))[1])
    base = f"/maps/{doc['id']}/regions"
    for address, wanted in (("bogus/0/0", 400), ("ground/64/0", 400), ("ground/0/99", 400), ("ground/-1/0", 400),
                            ("ground/x/0", 422), ("ground/0/1.5", 422), ("ground%2F..%2F..%2F/0/0", (400, 404)),
                            ("political/0/0", 404), ("ground/1/1", 404)):
        answer = client.get(api(world, f"{base}/{address}"))
        assert answer.status_code in (wanted if isinstance(wanted, tuple) else (wanted,)), (address, answer.status_code)
    # only the two addresses inside the map were looked up, and only one of them has a file
    root = paths.map_dir(world["id"], doc["id"])
    assert all(root in p.parents for p in reads)
    assert client.get(api(world, f"{base}/ground/0/0")).status_code == 200


# --- 6. damaged chunks ---

def damaged_map(client, world):
    """A 512 x 512 map whose region 0.0 holds chunks (0,0), (3,2) and (5,1), the
    middle one (index 19) with a flipped byte."""
    doc = make_map(client, world, 512, 512)
    raws = {(0, 0): ground_chunk({(1, 1): 1}), (3, 2): ground_chunk({(2, 2): 2}), (5, 1): ground_chunk({(3, 3): 3})}
    put_chunks(client, world, doc["id"], GROUND, raws)
    damage(region_path(world, doc["id"]), 2 * 8 + 3)
    return doc["id"], raws


def test_a_damaged_chunk_is_still_served_and_the_reader_finds_it(client, world):
    mid, _raws = damaged_map(client, world)
    on_disk = region_path(world, mid).read_bytes()
    got = client.get(api(world, f"/maps/{mid}/regions/ground/0/0"))
    assert got.status_code == 200 and got.content == on_disk
    region = mf.read_region(got.content)
    assert region.corrupt == [19] and sorted(region.chunks) == [0, 1 * 8 + 5]


def test_a_save_beside_a_damaged_chunk_is_refused_and_changes_nothing(client, world):
    mid, raws = damaged_map(client, world)
    before = region_path(world, mid).read_bytes()
    answer = put(client, world, mid, pack(GROUND, {(0, 0): ground_chunk({(9, 9): 9})}))
    assert answer.status_code == 409
    assert detail(answer)["damaged"] == {"layer": "ground", "chunks": [[3, 2]], "regions": []}
    assert region_path(world, mid).read_bytes() == before

    answer = put(client, world, mid, pack(GROUND, {(0, 0): ground_chunk({(9, 9): 9})}), overwrite_damaged=1)
    assert answer.status_code == 200
    now = layer_chunks(world, mid)
    assert now == {(0, 0): ground_chunk({(9, 9): 9}), (5, 1): raws[(5, 1)]}  # the damaged chunk is absent now
    assert mf.read_region(region_path(world, mid).read_bytes()).corrupt == []


def test_a_save_that_replaces_the_damaged_chunk_itself_needs_no_flag(client, world):
    mid, raws = damaged_map(client, world)
    new = ground_chunk({(7, 7): 7})
    put_chunks(client, world, mid, GROUND, {(3, 2): new})
    assert layer_chunks(world, mid) == {(0, 0): raws[(0, 0)], (3, 2): new, (5, 1): raws[(5, 1)]}


def test_removing_the_damaged_chunk_needs_no_flag_either(client, world):
    mid, raws = damaged_map(client, world)
    put_chunks(client, world, mid, GROUND, {(3, 2): None})
    assert layer_chunks(world, mid) == {(0, 0): raws[(0, 0)], (5, 1): raws[(5, 1)]}


def test_damage_in_one_region_does_not_stop_a_save_in_another(client, world):
    doc = make_map(client, world, 600, 64)
    mid = doc["id"]
    put_chunks(client, world, mid, GROUND, {(0, 0): ground_chunk({(1, 1): 1}), (9, 0): ground_chunk({(2, 2): 2})})
    damage(region_path(world, mid, 0, 0), 0)
    put_chunks(client, world, mid, GROUND, {(9, 0): ground_chunk({(3, 3): 3})})  # region 1.0 only
    answer = put(client, world, mid, pack(GROUND, {(9, 0): ground_chunk({(4, 4): 4}), (1, 0): ground_chunk({(5, 5): 5})}))
    assert answer.status_code == 409 and detail(answer)["damaged"]["chunks"] == [[0, 0]]
    second = mf.read_region(region_path(world, mid, 1, 0).read_bytes())  # nothing of the refused save went in
    assert mf.unpack_chunk(second.chunks[1]) == ground_chunk({(3, 3): 3})
    assert mf.read_region(region_path(world, mid, 0, 0).read_bytes()).corrupt == [0]


def test_a_region_with_a_broken_header_is_reported_as_a_damaged_region(client, world):
    doc = make_map(client, world, 128, 128)
    mid = doc["id"]
    put_chunks(client, world, mid, GROUND, {(0, 0): ground_chunk({(1, 1): 1})})
    path = region_path(world, mid)
    path.write_bytes(b"this is not a region file")
    got = client.get(api(world, f"/maps/{mid}/regions/ground/0/0"))
    assert got.status_code == 200 and got.content == path.read_bytes()
    answer = put(client, world, mid, pack(GROUND, {(1, 0): ground_chunk({(2, 2): 2})}))
    assert answer.status_code == 409
    assert detail(answer)["damaged"] == {"layer": "ground", "chunks": [], "regions": [[0, 0]]}
    assert path.read_bytes() == b"this is not a region file"
    assert put(client, world, mid, pack(GROUND, {(1, 0): ground_chunk({(2, 2): 2})}), overwrite_damaged=1).status_code == 200
    assert layer_chunks(world, mid) == {(1, 0): ground_chunk({(2, 2): 2})}


def test_a_region_file_of_the_wrong_layer_is_reported_as_damaged(client, world):
    doc = make_map(client, world, 128, 128)
    mid = doc["id"]
    put_chunks(client, world, mid, POLITICAL, {(0, 0): political_chunk({(1, 1): 5})})
    ground = region_path(world, mid)
    ground.parent.mkdir(parents=True)
    ground.write_bytes(region_path(world, mid, layer="political").read_bytes())  # a political file in the ground folder
    answer = put(client, world, mid, pack(GROUND, {(0, 0): ground_chunk({(1, 1): 1})}))
    assert answer.status_code == 409 and detail(answer)["damaged"]["regions"] == [[0, 0]]


# --- 7. atomic writes ---

@pytest.mark.parametrize("how", ["replace", "fsync"])
def test_a_failed_write_leaves_the_old_region_and_no_temp_file(client, world, monkeypatch, how):
    doc = make_map(client, world, 128, 128)
    mid = doc["id"]
    put_chunks(client, world, mid, GROUND, {(0, 0): ground_chunk({(1, 1): 1})})
    path = region_path(world, mid)
    before = path.read_bytes()
    real_replace = os.replace

    def refuse_regions(src, dst):
        if str(dst).endswith(".bin"):
            raise OSError(28, "No space left on device")
        return real_replace(src, dst)

    def broken(_fd):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(atomic.os, "replace" if how == "replace" else "fsync", refuse_regions if how == "replace" else broken)

    body = pack(GROUND, {(1, 0): ground_chunk({(2, 2): 2})})
    with pytest.raises(OSError, match="No space"):
        map_store.save_chunks(world["id"], mid, body)
    assert path.read_bytes() == before
    assert not list(paths.map_dir(world["id"], mid).rglob("*.tmp"))
    assert sorted(p.name for p in path.parent.iterdir()) == ["r.0.0.bin"]


def test_a_failed_first_write_leaves_no_region_file(client, world, monkeypatch):
    doc = make_map(client, world)
    real_replace = os.replace

    def refuse_regions(src, dst):
        if str(dst).endswith(".bin"):
            raise OSError(28, "No space left on device")
        return real_replace(src, dst)
    monkeypatch.setattr(atomic.os, "replace", refuse_regions)
    with pytest.raises(OSError, match="No space"):
        map_store.save_chunks(world["id"], doc["id"], pack(GROUND, {(0, 0): ground_chunk({(1, 1): 1})}))
    root = paths.map_dir(world["id"], doc["id"])
    assert not [p for p in root.rglob("*") if p.is_file()]


# --- 8. overlays ---

def overlay_body(revision=None):
    body = {"overlays": {
        "layers": [
            {"id": "layer-01", "name": "Layer 01", "pins": [
                {"id": "pin-0001", "x": 10.5, "y": 20, "color": "#AABBCC", "icon": "icon-a"},
                {"id": "pin-0002", "x": 30, "y": 40, "card_id": "card-a"}]},
            {"id": "layer-02", "name": "Layer 02", "visible": False, "opacity": 0.5, "pins": [
                {"id": "pin-0001", "x": 1, "y": 2}]},  # the same pin id in another layer is fine
        ],
        "stamps": [{"id": "stamp-01", "stamp": "stamp-a", "x": 3, "y": 4, "flip": True},
                   {"id": "stamp-02", "stamp": "stamp-b", "x": 5, "y": 6}],
    }}
    if revision is not None:
        body["base_revision"] = revision
    return body


def test_a_new_map_has_empty_overlays_at_revision_zero(client, world):
    doc = make_map(client, world)
    got = client.get(api(world, f"/maps/{doc['id']}/overlays"))
    assert got.status_code == 200 and got.json() == {"revision": 0, "layers": [], "stamps": [], "rivers": []}
    assert not paths.map_overlays_file(world["id"], doc["id"]).exists()


def test_overlays_round_trip_and_bump_the_revision(client, world):
    doc = make_map(client, world)
    url = api(world, f"/maps/{doc['id']}/overlays")
    saved = client.put(url, json=overlay_body(0))
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data["revision"] == 1
    assert [layer["id"] for layer in data["layers"]] == ["layer-01", "layer-02"]
    assert data["layers"][0]["pins"][0]["color"] == "#aabbcc"
    assert data["layers"][1]["visible"] is False and data["layers"][1]["opacity"] == 0.5
    assert [s["id"] for s in data["stamps"]] == ["stamp-01", "stamp-02"] and data["stamps"][0]["flip"] is True
    assert client.get(url).json() == data
    again = client.put(url, json=overlay_body(1)).json()
    assert again["revision"] == 2
    unchecked = client.put(url, json=overlay_body()).json()  # no base_revision: no check
    assert unchecked["revision"] == 3


def test_a_stale_revision_is_refused_with_the_current_overlays(client, world):
    doc = make_map(client, world)
    url = api(world, f"/maps/{doc['id']}/overlays")
    first = client.put(url, json=overlay_body(0)).json()
    on_disk = paths.map_overlays_file(world["id"], doc["id"]).read_bytes()
    stale = client.put(url, json={"overlays": {"layers": [], "stamps": []}, "base_revision": 0})
    assert stale.status_code == 409
    assert detail(stale)["overlays"] == first
    assert paths.map_overlays_file(world["id"], doc["id"]).read_bytes() == on_disk
    assert client.put(url, json={"overlays": {}, "base_revision": True}).status_code == 422
    assert client.put(url, json={"overlays": {}, "base_revision": "1"}).status_code == 422


def test_invalid_overlays_are_refused_and_leave_the_file_alone(client, world):
    doc = make_map(client, world)
    url = api(world, f"/maps/{doc['id']}/overlays")
    client.put(url, json=overlay_body(0))
    path = paths.map_overlays_file(world["id"], doc["id"])
    before = path.read_bytes()

    def layers(pins=(), stamps=()):
        return {"layers": [{"id": "layer-01", "pins": list(pins)}], "stamps": list(stamps)}
    bad = {
        "duplicate pins": layers(pins=[{"id": "pin-0001", "x": 1, "y": 1}, {"id": "pin-0001", "x": 2, "y": 2}]),
        "duplicate stamps": layers(stamps=[{"id": "stamp-01", "stamp": "stamp-a", "x": 1, "y": 1}] * 2),
        "duplicate layers": {"layers": [{"id": "layer-01"}, {"id": "layer-01"}]},
        "bad colour": layers(pins=[{"id": "pin-0001", "x": 1, "y": 1, "color": "red"}]),
        "bad pin id": layers(pins=[{"id": "Pin 1", "x": 1, "y": 1}]),
        "bad stamp id": layers(stamps=[{"id": "../x", "stamp": "stamp-a", "x": 1, "y": 1}]),
        "no stamp": layers(stamps=[{"id": "stamp-01", "stamp": "", "x": 1, "y": 1}]),
        "pin off the scale": layers(pins=[{"id": "pin-0001", "x": -1, "y": 1}]),
        "opacity": {"layers": [{"id": "layer-01", "opacity": 2}]},
        "not an object": [1, 2],
    }
    for name, overlays in bad.items():
        answer = client.put(url, json={"overlays": overlays})
        assert answer.status_code == 422 and detail(answer)["errors"], name
        assert path.read_bytes() == before, name
    assert client.put(url, content=b"{}", headers={"content-type": "application/json"}).status_code == 422  # no "overlays"


def test_the_overlays_file_has_one_line_per_pin_and_stamp_and_is_json(client, world):
    doc = make_map(client, world)
    saved = client.put(api(world, f"/maps/{doc['id']}/overlays"), json=overlay_body(0)).json()
    text = paths.map_overlays_file(world["id"], doc["id"]).read_text(encoding="utf-8")
    assert json.loads(text) == saved and text.endswith("\n")
    lines = text.splitlines()
    for marker in ('"pin-0002"', '"stamp-01"', '"stamp-02"'):
        holders = [line for line in lines if marker in line]
        assert len(holders) == 1, marker
    assert len([line for line in lines if '"pin-0001"' in line]) == 2  # one in each layer
    one = next(line for line in lines if '"pin-0002"' in line)
    assert '"pin-0001"' not in one and '"stamp-01"' not in one and "{" in one and "}" in one


# --- 9. resize ---

def test_the_anchors_place_the_old_picture():
    assert [maps.anchor_offset("nw", 64, 100, a) for a in (0, 1)] == [0, 0]
    assert [maps.anchor_offset("se", 64, 100, a) for a in (0, 1)] == [36, 36]
    assert [maps.anchor_offset("c", 64, 100, a) for a in (0, 1)] == [18, 18]
    assert [maps.anchor_offset("n", 64, 100, a) for a in (0, 1)] == [18, 0]
    assert [maps.anchor_offset("e", 64, 100, a) for a in (0, 1)] == [36, 18]
    assert [maps.anchor_offset("c", 200, 130, a) for a in (0, 1)] == [-35, -35]
    assert [maps.anchor_offset("se", 200, 130, a) for a in (0, 1)] == [-70, -70]
    with pytest.raises(ValueError):
        maps.anchor_offset("x", 64, 100, 0)


PATTERN = {(0, 0): 1, (63, 63): 2, (10, 20): 3, (40, 5): 4, (0, 63): 5, (63, 0): 6}


@pytest.mark.parametrize("anchor", ["nw", "c", "se", "n"])
def test_extending_moves_painted_cells_by_the_anchor(client, world, anchor):
    doc = make_map(client, world, 64, 64)
    mid = doc["id"]
    paint(client, world, mid, PATTERN)
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 100, "height": 90, "anchor": anchor})
    assert answer.status_code == 200, answer.text
    assert answer.json()["data"]["width"] == 100 and answer.json()["data"]["height"] == 90
    dx, dy = maps.anchor_offset(anchor, 64, 100, 0), maps.anchor_offset(anchor, 64, 90, 1)
    want = {key: painted_value(v) for key, v in moved(PATTERN, dx, dy, 100, 90).items()}
    assert len(want) == len(PATTERN)  # an extension loses nothing
    assert cells_of(world, mid) == want
    assert doc_of(client, world, mid)["data"]["width"] == 100


def test_a_size_that_is_not_a_multiple_of_a_chunk_works_and_pads_with_the_default(client, world):
    doc = make_map(client, world, 200, 130)
    mid = doc["id"]
    inside = {(0, 0): 1, (129, 0): 2, (0, 129): 3, (100, 65): 4, (129, 129): 5, (64, 64): 6}
    paint(client, world, mid, inside)
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 130, "height": 200})  # nothing is cut
    assert answer.status_code == 200 and (answer.json()["data"]["width"], answer.json()["data"]["height"]) == (130, 200)
    cells = cells_of(world, mid)
    assert cells == {key: painted_value(v) for key, v in inside.items()}
    assert all(x < 130 and y < 200 for x, y in cells)  # the padded part of the last chunks is the default
    assert max(x // CHUNK for x, _ in cells) < maps.chunks_across(130)
    for (cx, cy), raw in layer_chunks(world, mid).items():
        assert cx < 3 and cy < 4 and raw != mf.default_raw(GROUND, ELEV)


CROP = {(0, 0): 1, (199, 129): 2, (190, 5): 3, (5, 125): 4, (100, 65): 5, (129, 64): 6, (130, 64): 7, (64, 0): 8}


@pytest.mark.parametrize("anchor", maps.ANCHORS)
def test_a_crop_that_cuts_painted_cells_needs_a_confirm(client, world, anchor):
    doc = make_map(client, world, 200, 130)
    mid = doc["id"]
    paint(client, world, mid, CROP)
    dx, dy = maps.anchor_offset(anchor, 200, 130, 0), maps.anchor_offset(anchor, 130, 200, 1)
    want = {key: painted_value(v) for key, v in moved(CROP, dx, dy, 130, 200).items()}
    lost = len(CROP) - len(want)
    assert lost > 0
    files, manifest = tree(world, mid), doc_of(client, world, mid)

    refused = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 130, "height": 200, "anchor": anchor})
    assert refused.status_code == 409
    assert detail(refused)["lost"] == {"cells": lost, "territory": 0, "pins": 0, "stamps": 0, "rivers": 0, "regions": 0, "paths": 0, "labels": 0}
    assert tree(world, mid) == files and doc_of(client, world, mid) == manifest

    done = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 130, "height": 200, "anchor": anchor, "confirm": True})
    assert done.status_code == 200, done.text
    assert (done.json()["data"]["width"], done.json()["data"]["height"]) == (130, 200)
    cells = cells_of(world, mid)
    assert cells == want and all(x < 130 and y < 200 for x, y in cells)


def test_only_a_confirm_of_true_counts(client, world):
    doc = make_map(client, world, 128, 128)
    paint(client, world, doc["id"], {(100, 100): 1})
    for confirm in ("yes", 1, "true", None):
        answer = client.post(api(world, f"/maps/{doc['id']}/resize"), json={"width": 64, "height": 64, "confirm": confirm})
        assert answer.status_code == 409
    assert doc_of(client, world, doc["id"])["data"]["width"] == 128


def test_a_crop_that_cuts_nothing_needs_no_confirm(client, world):
    doc = make_map(client, world, 128, 128)
    mid = doc["id"]
    paint(client, world, mid, {(3, 3): 1, (60, 60): 2})
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 64, "height": 64, "anchor": "nw"})
    assert answer.status_code == 200 and answer.json()["data"]["width"] == 64
    assert cells_of(world, mid) == {(3, 3): painted_value(1), (60, 60): painted_value(2)}
    assert layer_chunks(world, mid).keys() == {(0, 0)}


def test_a_cropped_away_chunk_leaves_no_file_behind(client, world):
    doc = make_map(client, world, 600, 64)
    mid = doc["id"]
    paint(client, world, mid, {(3, 3): 1, (580, 3): 2})
    assert sorted(p.name for p in region_path(world, mid).parent.iterdir()) == ["r.0.0.bin", "r.1.0.bin"]
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 100, "height": 64, "confirm": True})
    assert answer.status_code == 200
    assert sorted(p.name for p in region_path(world, mid).parent.iterdir()) == ["r.0.0.bin"]
    assert client.get(api(world, f"/maps/{mid}")).json()["regions"]["ground"] == [[0, 0]]


def trashed(client, world):
    return client.get(api(world, "/trash")).json()["items"]


def test_a_confirmed_crop_keeps_the_map_as_it_was_in_the_trash(client, world):
    doc = make_map(client, world, 200, 130, "Map 01")
    mid = doc["id"]
    paint(client, world, mid, CROP)
    files, cells, manifest = tree(world, mid), cells_of(world, mid), doc_of(client, world, mid)
    assert client.post(api(world, f"/maps/{mid}/resize"), json={"width": 130, "height": 200}).status_code == 409
    assert trashed(client, world) == []   # a refused resize keeps nothing

    done = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 130, "height": 200, "confirm": True})
    assert done.status_code == 200 and folders(world) == [mid]
    [entry] = trashed(client, world)
    assert entry["kind"] == "document" and entry["doc_kind"] == "map" and entry["id"] == mid and entry["complete"]
    assert entry["title"] == "Map 01 (before it was cut down)"

    # It comes back as a copy: the cut map keeps the id. The copy is the map as it was.
    result = client.post(api(world, f"/trash/{entry['entry']}/restore")).json()
    copy_id = result["id"]
    assert result["as_copy"] is True and copy_id != mid and result["doc_kind"] == "map" and result["title"] == "Map 01"
    assert tree(world, copy_id) == files and cells_of(world, copy_id) == cells
    copy = doc_of(client, world, copy_id)
    assert (copy["data"]["width"], copy["data"]["height"]) == (200, 130) and copy["data"]["seed"] == manifest["data"]["seed"]
    assert (doc_of(client, world, mid)["data"]["width"], doc_of(client, world, mid)["data"]["height"]) == (130, 200)
    assert trashed(client, world) == []


def test_a_resize_that_cuts_nothing_off_puts_nothing_in_the_trash(client, world):
    doc = make_map(client, world, 128, 128)
    mid = doc["id"]
    paint(client, world, mid, {(3, 3): 1, (60, 60): 2})
    for size in ({"width": 64, "height": 64}, {"width": 300, "height": 200, "anchor": "se"}, {"width": 300, "height": 200, "confirm": True}):
        assert client.post(api(world, f"/maps/{mid}/resize"), json=size).status_code == 200
    assert trashed(client, world) == [] and folders(world) == [mid]


def test_a_crop_stopped_after_the_swap_still_keeps_the_old_map_when_it_is_finished(client, world, monkeypatch):
    doc = make_map(client, world, 200, 130, "Map 01")
    mid = doc["id"]
    paint(client, world, mid, CROP)
    files = tree(world, mid)
    real = map_store._finish_resize
    monkeypatch.setattr(map_store, "_finish_resize", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the power went")))
    with pytest.raises(RuntimeError, match="power"):
        map_store.resize(world["id"], mid, 130, 200, "nw", confirm=True)
    monkeypatch.setattr(map_store, "_finish_resize", real)
    assert folders(world) == [mid, f"{mid}.old"] and trashed(client, world) == []

    assert map_store.recover_interrupted() == [f"{world['id']}/{mid}: finished a resize"]
    [entry] = trashed(client, world)
    kept = trash.world_trash(world["id"]) / entry["entry"] / "maps" / mid
    assert {p.relative_to(kept).as_posix(): p.read_bytes() for p in kept.rglob("*") if p.is_file()} == files
    assert folders(world) == [mid] and doc_of(client, world, mid)["data"]["width"] == 130


def test_a_crop_stopped_after_the_old_map_went_to_the_trash_is_finished_from_its_marker(client, world, monkeypatch):
    doc = make_map(client, world, 200, 130)
    mid = doc["id"]
    paint(client, world, mid, CROP)
    real = map_store._set_size
    monkeypatch.setattr(map_store, "_set_size", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the power went")))
    with pytest.raises(RuntimeError, match="power"):
        map_store.resize(world["id"], mid, 130, 200, "nw", confirm=True)
    monkeypatch.setattr(map_store, "_set_size", real)
    # the old files are in the trash already; only the marker says the size is still to be saved
    assert folders(world) == [mid] and len(trashed(client, world)) == 1
    assert doc_of(client, world, mid)["data"]["width"] == 200

    assert map_store.recover_interrupted() == [f"{world['id']}/{mid}: finished a resize"]
    data = doc_of(client, world, mid)["data"]
    assert (data["width"], data["height"]) == (130, 200) and len(trashed(client, world)) == 1
    assert not (paths.map_dir(world["id"], mid) / "resize.json").exists()
    assert map_store.recover_interrupted() == []


def test_pins_and_stamps_are_shifted_and_the_ones_outside_are_lost(client, world):
    doc = make_map(client, world, 128, 128)
    mid = doc["id"]
    paint(client, world, mid, {(3, 3): 1})
    layers = [{"id": "layer-01", "pins": [{"id": "pin-0001", "x": 10.5, "y": 10.5}, {"id": "pin-0002", "x": 100, "y": 100}]},
              {"id": "layer-02", "pins": [{"id": "pin-0003", "x": 70, "y": 5}]}]
    stamps = [{"id": "stamp-01", "stamp": "stamp-a", "x": 5, "y": 5}, {"id": "stamp-02", "stamp": "stamp-a", "x": 70, "y": 70},
              {"id": "stamp-03", "stamp": "stamp-b", "x": 127, "y": 0}]
    assert client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"layers": layers, "stamps": stamps}}).status_code == 200
    files, manifest = tree(world, mid), doc_of(client, world, mid)

    refused = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 64, "height": 64})
    assert refused.status_code == 409 and detail(refused)["lost"] == {"cells": 0, "territory": 0, "pins": 2, "stamps": 2, "rivers": 0, "regions": 0, "paths": 0, "labels": 0}
    assert tree(world, mid) == files and doc_of(client, world, mid) == manifest

    done = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 64, "height": 64, "confirm": True})
    assert done.status_code == 200
    got = client.get(api(world, f"/maps/{mid}/overlays")).json()
    assert [[p["id"] for p in layer["pins"]] for layer in got["layers"]] == [["pin-0001"], []]
    assert [s["id"] for s in got["stamps"]] == ["stamp-01"] and got["revision"] == 2
    assert got["layers"][0]["pins"][0]["x"] == 10.5


def test_extending_shifts_pins_and_stamps_with_the_picture(client, world):
    doc = make_map(client, world, 64, 64)
    mid = doc["id"]
    layers = [{"id": "layer-01", "pins": [{"id": "pin-0001", "x": 10.5, "y": 20}]}]
    stamps = [{"id": "stamp-01", "stamp": "stamp-a", "x": 5, "y": 6, "flip": True}]
    client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"layers": layers, "stamps": stamps}})
    assert client.post(api(world, f"/maps/{mid}/resize"), json={"width": 128, "height": 100, "anchor": "se"}).status_code == 200
    got = client.get(api(world, f"/maps/{mid}/overlays")).json()
    assert (got["layers"][0]["pins"][0]["x"], got["layers"][0]["pins"][0]["y"]) == (74.5, 56)
    assert (got["stamps"][0]["x"], got["stamps"][0]["y"], got["stamps"][0]["flip"]) == (69, 42, True)
    assert got["revision"] == 2
    assert paths.map_overlays_file(world["id"], mid).read_text(encoding="utf-8").count("\n") > 3  # still written line by line


def test_a_stamp_straddling_the_edge_survives_an_extension(client, world):
    doc = make_map(client, world, 64, 64)
    mid = doc["id"]
    stamps = [{"id": "stamp-01", "stamp": "stamp-a", "x": -3, "y": 5}]
    client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"stamps": stamps}})
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 100, "height": 100, "anchor": "nw"})
    assert answer.status_code == 200
    assert [s["id"] for s in client.get(api(world, f"/maps/{mid}/overlays")).json()["stamps"]] == ["stamp-01"]


def test_the_political_layer_is_resized_too(client, world):
    doc = make_map(client, world, 64, 64)
    mid = doc["id"]
    pattern = {(1, 2): 500, (63, 63): 65535, (0, 0): 1}
    paint(client, world, mid, pattern, kind=POLITICAL)
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 128, "height": 96, "anchor": "se"})
    assert answer.status_code == 200
    assert cells_of(world, mid, POLITICAL, "political/base") == moved(pattern, 64, 32, 128, 96)
    assert cells_of(world, mid) == {} and not (paths.map_dir(world["id"], mid) / "ground").exists()

    # cutting painted territory is counted apart from ground cells
    refused = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 128, "height": 64, "anchor": "nw"})
    assert refused.status_code == 409 and detail(refused)["lost"] == {"cells": 0, "territory": 1, "pins": 0, "stamps": 0, "rivers": 0, "regions": 0, "paths": 0, "labels": 0}
    done = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 128, "height": 64, "anchor": "nw", "confirm": True})
    assert done.status_code == 200
    assert cells_of(world, mid, POLITICAL, "political/base") == {(64, 32): 1, (65, 34): 500}


def test_both_layers_move_together(client, world):
    doc = make_map(client, world, 64, 64)
    mid = doc["id"]
    paint(client, world, mid, {(5, 5): 3})
    paint(client, world, mid, {(5, 5): 9}, kind=POLITICAL)
    assert client.post(api(world, f"/maps/{mid}/resize"), json={"width": 90, "height": 90, "anchor": "c"}).status_code == 200
    assert cells_of(world, mid) == {(18, 18): painted_value(3)}  # (90 - 64) // 2 = 13 cells of margin
    assert cells_of(world, mid, POLITICAL, "political/base") == {(18, 18): 9}


def test_a_map_with_nothing_painted_only_changes_size(client, world):
    doc = make_map(client, world, 64, 64)
    answer = client.post(api(world, f"/maps/{doc['id']}/resize"), json={"width": 300, "height": 80, "anchor": "c"})
    assert answer.status_code == 200 and (answer.json()["data"]["width"], answer.json()["data"]["height"]) == (300, 80)
    assert not paths.map_dir(world["id"], doc["id"]).exists()
    # a map with only overlays still resizes
    layers = [{"id": "layer-01", "pins": [{"id": "pin-0001", "x": 5, "y": 5}]}]
    client.put(api(world, f"/maps/{doc['id']}/overlays"), json={"overlays": {"layers": layers}})
    assert client.post(api(world, f"/maps/{doc['id']}/resize"), json={"width": 400, "height": 80, "anchor": "se"}).status_code == 200
    pin = client.get(api(world, f"/maps/{doc['id']}/overlays")).json()["layers"][0]["pins"][0]
    assert (pin["x"], pin["y"]) == (105, 5)


def test_the_same_size_is_a_no_op(client, world):
    doc = make_map(client, world, 128, 64)
    paint(client, world, doc["id"], {(3, 3): 1})
    files, manifest = tree(world, doc["id"]), doc_of(client, world, doc["id"])
    answer = client.post(api(world, f"/maps/{doc['id']}/resize"), json={"width": 128, "height": 64, "anchor": "se"})
    assert answer.status_code == 200 and answer.json() == manifest
    assert tree(world, doc["id"]) == files and doc_of(client, world, doc["id"]) == manifest


@pytest.mark.parametrize("body", [
    {"width": 63, "height": 64}, {"width": 64, "height": 4097}, {"width": "x", "height": 64}, {"width": True, "height": 64},
    {"width": 64.5, "height": 64}, {"height": 64}, {"width": 64}, {"width": 100, "height": 100, "anchor": "x"},
    {"width": 100, "height": 100, "anchor": "NW"}, {"width": None, "height": None},
])
def test_bad_sizes_and_anchors_are_refused(client, world, body):
    doc = make_map(client, world, 64, 64)
    paint(client, world, doc["id"], {(3, 3): 1})
    files, manifest = tree(world, doc["id"]), doc_of(client, world, doc["id"])
    answer = client.post(api(world, f"/maps/{doc['id']}/resize"), json=body)
    assert answer.status_code == 422 and "size" in detail(answer)["errors"]
    assert tree(world, doc["id"]) == files and doc_of(client, world, doc["id"]) == manifest


def test_resize_refuses_when_a_chunk_is_damaged_and_changes_nothing(client, world):
    mid, _raws = damaged_map(client, world)
    files, manifest = tree(world, mid), doc_of(client, world, mid)
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 200, "height": 200})
    assert answer.status_code == 409 and detail(answer)["damaged"] == {"layer": "ground", "chunks": [[3, 2]], "regions": []}
    assert tree(world, mid) == files and doc_of(client, world, mid) == manifest
    assert sorted(p.name for p in paths.maps_dir(world["id"]).iterdir()) == [mid]
    # confirming doesn't get past damage either
    assert client.post(api(world, f"/maps/{mid}/resize"), json={"width": 64, "height": 64, "confirm": True}).status_code == 409


def test_resize_refuses_a_region_that_cannot_be_read(client, world):
    doc = make_map(client, world, 128, 128)
    paint(client, world, doc["id"], {(3, 3): 1})
    region_path(world, doc["id"]).write_bytes(b"not a region")
    answer = client.post(api(world, f"/maps/{doc['id']}/resize"), json={"width": 200, "height": 128})
    assert answer.status_code == 409 and detail(answer)["damaged"]["regions"] == [[0, 0]]
    assert doc_of(client, world, doc["id"])["data"]["width"] == 128


# --- 10. resize crash recovery ---

def resized_pair(client, world):
    """A painted 64 x 64 map; returns its id and what the folder holds."""
    doc = make_map(client, world, 64, 64)
    paint(client, world, doc["id"], PATTERN)
    return doc["id"]


def folders(world):
    return sorted(p.name for p in paths.maps_dir(world["id"]).iterdir())


def test_a_normal_resize_leaves_no_old_staging_or_marker(client, world):
    mid = resized_pair(client, world)
    assert client.post(api(world, f"/maps/{mid}/resize"), json={"width": 100, "height": 90, "anchor": "c"}).status_code == 200
    assert folders(world) == [mid]
    assert not (paths.map_dir(world["id"], mid) / "resize.json").exists()
    assert not list(paths.map_dir(world["id"], mid).rglob("*.tmp"))


def test_a_leftover_staging_folder_is_dropped_and_the_map_is_as_it_was(client, world):
    mid = resized_pair(client, world)
    files, manifest = tree(world, mid), doc_of(client, world, mid)
    staged = paths.maps_dir(world["id"]) / f"{mid}.resize"
    (staged / "ground").mkdir(parents=True)
    (staged / "ground" / "r.0.0.bin").write_bytes(b"half a file")
    done = map_store.recover_interrupted()
    assert done == [f"{world['id']}/{mid}: dropped an unfinished resize"]
    assert folders(world) == [mid] and tree(world, mid) == files and doc_of(client, world, mid) == manifest
    assert map_store.recover_interrupted() == []


def test_an_old_folder_with_no_map_folder_is_put_back(client, world):
    mid = resized_pair(client, world)
    files, manifest = tree(world, mid), doc_of(client, world, mid)
    root = paths.maps_dir(world["id"])
    os.rename(root / mid, root / f"{mid}.old")  # stopped between the two renames
    staged = root / f"{mid}.resize"
    (staged / "ground").mkdir(parents=True)
    (staged / "resize.json").write_text('{"width": 100, "height": 90}', encoding="utf-8")
    done = map_store.recover_interrupted()
    assert done and "put the map's files back" in done[0]
    assert folders(world) == [mid] and tree(world, mid) == files and doc_of(client, world, mid) == manifest


def test_a_swapped_resize_is_finished_at_the_next_start(client, world, monkeypatch):
    mid = resized_pair(client, world)
    paint_before = cells_of(world, mid)
    real = map_store._finish_resize

    def crash(*_args, **_kwargs):
        raise RuntimeError("the power went")
    monkeypatch.setattr(map_store, "_finish_resize", crash)
    with pytest.raises(RuntimeError, match="power"):
        map_store.resize(world["id"], mid, 100, 90, "se")
    monkeypatch.setattr(map_store, "_finish_resize", real)

    # stopped after the two renames: the new files are in place, the old ones beside them
    assert folders(world) == [mid, f"{mid}.old"]
    assert (paths.map_dir(world["id"], mid) / "resize.json").is_file()
    assert doc_of(client, world, mid)["data"]["width"] == 64  # the manifest still has the old size

    done = map_store.recover_interrupted()
    assert done == [f"{world['id']}/{mid}: finished a resize"]
    data = doc_of(client, world, mid)["data"]
    assert (data["width"], data["height"]) == (100, 90)
    assert folders(world) == [mid] and not (paths.map_dir(world["id"], mid) / "resize.json").exists()
    assert cells_of(world, mid) == {key: v for key, v in moved(paint_before, 36, 26, 100, 90).items()}
    assert map_store.recover_interrupted() == []


def test_the_next_resize_settles_an_interrupted_one_first(client, world, monkeypatch):
    mid = resized_pair(client, world)
    real = map_store._finish_resize
    monkeypatch.setattr(map_store, "_finish_resize", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stopped")))
    with pytest.raises(RuntimeError):
        map_store.resize(world["id"], mid, 100, 90, "nw")
    monkeypatch.setattr(map_store, "_finish_resize", real)
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 100, "height": 90})  # what the first one asked
    assert answer.status_code == 200 and folders(world) == [mid]
    assert cells_of(world, mid) == {key: painted_value(v) for key, v in PATTERN.items()}


def test_an_old_folder_with_no_marker_is_just_removed(client, world):
    mid = resized_pair(client, world)
    files, manifest = tree(world, mid), doc_of(client, world, mid)
    old = paths.maps_dir(world["id"]) / f"{mid}.old"
    (old / "ground").mkdir(parents=True)
    (old / "ground" / "r.0.0.bin").write_bytes(b"leftover")
    done = map_store.recover_interrupted()
    assert done == [f"{world['id']}/{mid}: removed a resize's leftovers"]
    assert folders(world) == [mid] and tree(world, mid) == files and doc_of(client, world, mid) == manifest


def test_recovery_with_nothing_to_do_does_nothing(client, world):
    mid = resized_pair(client, world)
    files = tree(world, mid)
    assert map_store.recover_interrupted() == []
    assert tree(world, mid) == files


# --- 11. the trash ---

def test_deleting_a_map_takes_its_files_and_restoring_brings_them_back(client, world):
    doc = make_map(client, world, 128, 128)
    mid = doc["id"]
    paint(client, world, mid, {(3, 3): 1, (100, 100): 2})
    paint(client, world, mid, {(5, 5): 7}, kind=POLITICAL)
    client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"stamps": [{"id": "stamp-01", "stamp": "stamp-a", "x": 1, "y": 1}]}})
    files, manifest = tree(world, mid), doc_of(client, world, mid)
    assert files and "ground/r.0.0.bin" in files and "overlays.json" in files

    answer = client.delete(api(world, f"/documents/{mid}"))
    assert answer.status_code == 200
    entry = answer.json()["trash"]
    assert not paths.document_file(world["id"], mid).exists() and not paths.map_dir(world["id"], mid).exists()
    assert client.get(api(world, f"/maps/{mid}")).status_code == 404
    assert mid not in [d["id"] for d in client.get(api(world, "/documents")).json()]
    kept = trash.world_trash(world["id"]) / entry
    assert [p.name for p in kept.rglob("r.0.0.bin")] == ["r.0.0.bin", "r.0.0.bin"]  # ground and political, in the one entry

    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["id"] == mid and result["as_copy"] is False and result["doc_kind"] == "map"
    assert tree(world, mid) == files
    assert {k: v for k, v in doc_of(client, world, mid).items() if k != "updated_at"} == {k: v for k, v in manifest.items() if k != "updated_at"}
    assert client.get(api(world, f"/maps/{mid}")).json()["regions"] == {"ground": [[0, 0]], "political": [[0, 0]], "keyframes": {}}


def test_a_map_whose_id_was_taken_meanwhile_comes_back_as_a_copy(client, world):
    doc = make_map(client, world, 128, 128, "Map 01")
    mid = doc["id"]
    paint(client, world, mid, {(3, 3): 1, (100, 100): 2})
    files = tree(world, mid)
    original = paths.document_file(world["id"], mid).read_bytes()
    entry = client.delete(api(world, f"/documents/{mid}")).json()["trash"]

    atomic.write_bytes(paths.document_file(world["id"], mid), original)  # a new map document took the same id
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["as_copy"] is True and result["id"] != mid and result["doc_kind"] == "map"
    copy_id = result["id"]
    assert tree(world, copy_id) == files
    assert client.get(api(world, f"/maps/{copy_id}")).json()["document"]["data"]["width"] == 128
    assert not paths.map_dir(world["id"], mid).exists()  # the taker has no files of its own
    assert doc_of(client, world, mid)["id"] == mid


def test_a_map_comes_back_beside_files_that_took_its_folder_name(client, world):
    doc = make_map(client, world, 64, 64)
    mid = doc["id"]
    paint(client, world, mid, {(3, 3): 1})
    entry = client.delete(api(world, f"/documents/{mid}")).json()["trash"]
    squatter = paths.map_dir(world["id"], mid) / "ground" / "r.0.0.bin"
    atomic.write_bytes(squatter, b"someone else's file")
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["id"] == mid and any("painted cells couldn't go back" in note for note in result["notes"])
    assert squatter.read_bytes() == b"someone else's file"


# --- 12. the terrain library ---

def test_a_world_without_terrains_of_its_own_has_only_the_built_in_ones(client, world):
    got = client.get(api(world, "/map-library/terrains"))
    assert got.status_code == 200
    library = got.json()
    assert set(library) == {"shore", "foam", "sea", "river", "depth_step", "terrains", "look"}
    assert set(library["look"]["times"]) == {"day", "night"} and library["look"]["sprites"]
    assert len(library["terrains"]) == 14 and all(t["builtin"] is True for t in library["terrains"])
    doc = make_map(client, world)
    opened = client.get(api(world, f"/maps/{doc['id']}")).json()
    assert opened["terrains"] == library["terrains"] and opened["shore"] == library["shore"] and opened["foam"] == library["foam"]
    assert client.get("/api/worlds/no-such-world/map-library/terrains").status_code == 404


def test_the_terrain_library_is_read_cleaned_and_sent_with_the_map(client, world):
    atomic.write_json(paths.map_terrains_file(world["id"]), {"terrains": [
        {"id": "terrain-a", "name": "Terrain A", "ramp": ["#112233", "#AABBCC", "#334455"], "priority": 2,
         "is_water": True, "outline": "#FFEEDD", "unknown": "dropped"},
        {"id": "terrain-b", "name": "Terrain B", "ramp": ["#000000", "#111111", "#222222", "#333333"]},
    ], "other": 1})
    want = [
        {"id": "terrain-a", "name": "Terrain A", "ramp": ["#112233", "#aabbcc", "#334455"], "priority": 2,
         "is_water": True, "keep_above_water": False, "outline": "#ffeedd", "builtin": False},
        {"id": "terrain-b", "name": "Terrain B", "ramp": ["#000000", "#111111", "#222222", "#333333"], "priority": 0,
         "is_water": False, "keep_above_water": False, "outline": "", "builtin": False},
    ]
    listed = client.get(api(world, "/map-library/terrains")).json()["terrains"]
    assert len(listed) == 16 and all(t["builtin"] for t in listed[:14])
    assert listed[14:] == want  # the world's own come after the built-in ones, cleaned
    doc = make_map(client, world)
    assert client.get(api(world, f"/maps/{doc['id']}")).json()["terrains"] == listed


# --- 13. elevation and water: rivers, shading, sea colours ---

def river(name="rv-1", points=((1, 1), (5, 5)), width=2):
    return {"id": name, "points": [list(p) for p in points], "width": width}


def draw(client, world, map_id, add=(), remove=()):
    return client.post(api(world, f"/maps/{map_id}/rivers"), json={"add": list(add), "remove": list(remove)})


def rivers_of(client, world, map_id):
    return client.get(api(world, f"/maps/{map_id}/overlays")).json()["rivers"]


def test_rivers_are_added_replaced_and_removed(client, world):
    mid = make_map(client, world)["id"]
    answer = draw(client, world, mid, [river("rv-1"), river("rv-2", width=3)])
    assert answer.status_code == 200 and answer.json() == {"revision": 1, "rivers": 2}
    got = client.get(api(world, f"/maps/{mid}/overlays")).json()
    assert got["revision"] == 1 and [r["id"] for r in got["rivers"]] == ["rv-1", "rv-2"]
    assert got["rivers"][0] == {"id": "rv-1", "points": [[1, 1], [5, 5]], "width": 2}
    answer = draw(client, world, mid, [river("rv-1", points=[(9, 9), (10, 12), (20, 20)], width=5)])
    assert answer.json() == {"revision": 2, "rivers": 2}
    by_id = {r["id"]: r for r in rivers_of(client, world, mid)}
    assert by_id["rv-1"]["points"] == [[9, 9], [10, 12], [20, 20]] and by_id["rv-1"]["width"] == 5
    assert draw(client, world, mid, remove=["rv-2"]).json() == {"revision": 3, "rivers": 1}
    assert [r["id"] for r in rivers_of(client, world, mid)] == ["rv-1"]
    assert draw(client, world, mid, remove=["rv-nothing"]).json() == {"revision": 4, "rivers": 1}
    assert [r["id"] for r in rivers_of(client, world, mid)] == ["rv-1"]


def test_drawing_rivers_keeps_stamps_and_pins(client, world):
    mid = make_map(client, world)["id"]
    body = {"layers": [{"id": "layer-01", "pins": [{"id": "pin-0001", "x": 3, "y": 4}]}],
            "stamps": [{"id": "stamp-01", "stamp": "stamp-a", "x": 1, "y": 1}]}
    assert client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": body}).status_code == 200
    draw(client, world, mid, [river()])
    got = client.get(api(world, f"/maps/{mid}/overlays")).json()
    assert len(got["layers"][0]["pins"]) == 1 and [s["id"] for s in got["stamps"]] == ["stamp-01"]
    assert [r["id"] for r in got["rivers"]] == ["rv-1"]


@pytest.mark.parametrize("body", [
    {"add": [river(width=0)]},
    {"add": [river(width=9)]},
    {"add": [river(points=[])]},
    {"add": [river(points=[(9000, 1)])]},
    {"add": [river(points=[(1, -4097)])]},
    {"add": [river("rv-9"), river("rv-9", width=3)]},
    {"add": [{"points": [[1, 1]], "width": 1}]},
    {"add": "rv-1"},
    {"add": {"id": "rv-1"}},
    {"remove": "rv-1"},
    {"remove": [1]},
])
def test_bad_river_changes_are_refused_and_change_nothing(client, world, body):
    mid = make_map(client, world)["id"]
    draw(client, world, mid, [river("keep")])
    answer = client.post(api(world, f"/maps/{mid}/rivers"), json=body)
    assert answer.status_code == 422 and detail(answer)["errors"]
    got = client.get(api(world, f"/maps/{mid}/overlays")).json()
    assert got["revision"] == 1 and [r["id"] for r in got["rivers"]] == ["keep"]


def test_river_points_may_reach_the_documented_limits(client, world):
    mid = make_map(client, world)["id"]
    assert draw(client, world, mid, [river(points=[(-4096, 8192), (8192, -4096)], width=8)]).status_code == 200
    assert draw(client, world, mid, [river("rv-2", width=1)]).status_code == 200


def test_a_map_holds_only_so_many_rivers(client, world, monkeypatch):
    monkeypatch.setattr(maps, "MAX_RIVERS", 3)
    mid = make_map(client, world)["id"]
    assert draw(client, world, mid, [river(f"rv-{n}") for n in range(3)]).status_code == 200
    answer = draw(client, world, mid, [river("rv-9")])
    assert answer.status_code == 422 and "3" in detail(answer)["errors"]["rivers"]
    assert len(rivers_of(client, world, mid)) == 3
    assert draw(client, world, mid, [river("rv-0", width=4)]).status_code == 200   # replacing is not growing


def test_rivers_on_an_unknown_map_are_not_found(client, world):
    assert draw(client, world, "no-such-map", [river()]).status_code == 404


def test_stamps_still_go_through_the_shared_patch(client, world):
    mid = make_map(client, world)["id"]
    stamp = {"id": "stamp-01", "stamp": "stamp-a", "x": 2, "y": 3}
    answer = client.post(api(world, f"/maps/{mid}/stamps"), json={"add": [stamp]})
    assert answer.json() == {"revision": 1, "stamps": 1}
    answer = client.post(api(world, f"/maps/{mid}/stamps"), json={"remove": ["stamp-01"]})
    assert answer.json() == {"revision": 2, "stamps": 0}
    assert client.post(api(world, f"/maps/{mid}/stamps"), json={"add": 5}).status_code == 422


def test_a_river_is_moved_by_the_anchor_when_the_map_grows(client, world):
    mid = make_map(client, world, 64, 64)["id"]
    draw(client, world, mid, [river(points=[(5, 6), (10, 20)])])
    assert client.post(api(world, f"/maps/{mid}/resize"), json={"width": 128, "height": 100, "anchor": "se"}).status_code == 200
    got = rivers_of(client, world, mid)
    assert got == [{"id": "rv-1", "points": [[69, 42], [74, 56]], "width": 2}]


def test_a_crop_that_leaves_a_river_outside_needs_a_confirm(client, world):
    mid = make_map(client, world, 128, 128)["id"]
    draw(client, world, mid, [river("rv-in", points=[(5, 5), (10, 10)]), river("rv-out", points=[(100, 100), (110, 120)])])
    body = {"width": 64, "height": 64, "anchor": "nw"}
    refused = client.post(api(world, f"/maps/{mid}/resize"), json=body)
    assert refused.status_code == 409 and detail(refused)["lost"]["rivers"] == 1
    assert [r["id"] for r in rivers_of(client, world, mid)] == ["rv-in", "rv-out"]
    done = client.post(api(world, f"/maps/{mid}/resize"), json={**body, "confirm": True})
    assert done.status_code == 200, done.text
    assert [r["id"] for r in rivers_of(client, world, mid)] == ["rv-in"]


def test_a_river_partly_inside_is_kept_with_its_points_moved(client, world):
    mid = make_map(client, world, 128, 128)["id"]
    draw(client, world, mid, [river(points=[(70, 70), (100, 100)])])
    answer = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 64, "height": 64, "anchor": "se", "confirm": True})
    assert answer.status_code == 200, answer.text
    assert rivers_of(client, world, mid) == [{"id": "rv-1", "points": [[6, 6], [36, 36]], "width": 2}]
    mid2 = make_map(client, world, 128, 128, title="Map 02")["id"]
    draw(client, world, mid2, [river(points=[(60, 10), (100, 10)])])
    answer = client.post(api(world, f"/maps/{mid2}/resize"), json={"width": 64, "height": 64, "anchor": "nw", "confirm": True})
    assert answer.status_code == 200
    assert rivers_of(client, world, mid2)[0]["points"] == [[60, 10], [100, 10]]  # cut by drawing, not by resizing


def test_a_new_map_has_the_default_shading_and_contours(client, world):
    data = make_map(client, world)["data"]
    assert data["shade_bands"] == 3 and data["contour_every"] == 0 and data["sea_level"] == 0 and data["light"] == "nw"
    assert data["time_of_day"] == "day"


@pytest.mark.parametrize("key, good, bad", [
    ("shade_bands", [0, 2, 3, 4, 5], [1, 6, -1, "x"]),
    ("contour_every", [0, 2, 10, 64], [1, 65, -1, "x"]),
    ("sea_level", [0, 40, 255], [256, -1]),
    ("time_of_day", ["day", "night"], ["dusk", "", 1]),
])
def test_shading_contour_and_sea_values_are_checked(client, world, key, good, bad):
    doc = make_map(client, world)
    url = api(world, f"/documents/{doc['id']}")
    for value in good:
        answer = client.patch(url, json={"data": {key: value}})
        assert answer.status_code == 200, (value, answer.text)
        assert doc_of(client, world, doc["id"])["data"][key] == value
    keep = doc_of(client, world, doc["id"])["data"][key]
    for value in bad:
        assert client.patch(url, json={"data": {key: value}}).status_code == 422, value
    assert doc_of(client, world, doc["id"])["data"][key] == keep


def test_opening_a_map_sends_the_sea_the_river_and_the_depth_step(client, world):
    doc = make_map(client, world)
    opened = client.get(api(world, f"/maps/{doc['id']}")).json()
    assert isinstance(opened["sea"], list) and opened["sea"]
    assert all(isinstance(c, str) and len(c) == 7 and c[0] == "#" and int(c[1:], 16) >= 0 for c in opened["sea"])
    assert isinstance(opened["river"], str) and len(opened["river"]) == 7 and opened["river"][0] == "#"
    assert isinstance(opened["depth_step"], int) and opened["depth_step"] >= 1


# --- Phase 5: the linking layer (overlay items, layers endpoint, parent, resize) ---

def put_overlays(client, world, map_id, layers, **rest):
    answer = client.put(api(world, f"/maps/{map_id}/overlays"), json={"overlays": {"layers": layers, **rest}})
    assert answer.status_code == 200, answer.text
    return answer.json()


def overlays_of(client, world, map_id):
    return client.get(api(world, f"/maps/{map_id}/overlays")).json()


def post_layers(client, world, map_id, **body):
    return client.post(api(world, f"/maps/{map_id}/layers"), json=body)


SQUARE = [[10, 10], [20, 10], [20, 20], [10, 20]]


def test_old_layers_read_with_the_new_fields_defaulted(client, world):
    mid = make_map(client, world)["id"]
    put_overlays(client, world, mid, [{"id": "layer-a", "pins": [{"id": "pin-0001", "x": 1, "y": 2}]}])
    layer = overlays_of(client, world, mid)["layers"][0]
    assert layer["min_zoom"] == 0 and layer["max_zoom"] == 0
    assert layer["regions"] == [] and layer["paths"] == [] and layer["labels"] == []
    assert layer["pins"][0]["name"] == ""


def test_regions_paths_and_labels_are_kept_with_their_defaults(client, world):
    mid = make_map(client, world)["id"]
    put_overlays(client, world, mid, [{"id": "layer-a", "regions": [{"id": "region-1", "points": SQUARE}],
                                       "paths": [{"id": "path-1", "points": [[1, 1], [2, 2.5]]}],
                                       "labels": [{"id": "label-1", "x": 5, "y": 6, "text": "  Label 01  "}]}])
    layer = overlays_of(client, world, mid)["layers"][0]
    assert layer["regions"][0] == {"id": "region-1", "points": SQUARE, "name": "", "color": "", "card_id": "", "map_id": ""}
    assert layer["paths"][0]["width"] == 2 and layer["paths"][0]["style"] == "solid" and layer["paths"][0]["points"][1] == [2, 2.5]
    assert layer["labels"][0]["text"] == "Label 01" and layer["labels"][0]["size"] == "medium"


@pytest.mark.parametrize("layer", [
    {"id": "layer-a", "min_zoom": 5},
    {"id": "layer-a", "max_zoom": 0.3},
    {"id": "layer-a", "min_zoom": 4, "max_zoom": 2},
    {"id": "layer-a", "regions": [{"id": "r1", "points": SQUARE[:2]}]},
    {"id": "layer-a", "regions": [{"id": "r1", "points": [[0, 0], [1, 1], [5000, 2]]}]},
    {"id": "layer-a", "regions": [{"id": "r1", "points": [[0, 0], [1, 1], [-1, 2]]}]},
    {"id": "layer-a", "paths": [{"id": "p1", "points": [[1, 1]]}]},
    {"id": "layer-a", "paths": [{"id": "p1", "points": [[1, 1], [2, 2]], "width": 9}]},
    {"id": "layer-a", "paths": [{"id": "p1", "points": [[1, 1], [2, 2]], "width": 0}]},
    {"id": "layer-a", "paths": [{"id": "p1", "points": [[1, 1], [2, 2]], "style": "wavy"}]},
    {"id": "layer-a", "labels": [{"id": "l1", "x": 1, "y": 1, "text": "   "}]},
    {"id": "layer-a", "labels": [{"id": "l1", "x": 1, "y": 1, "text": "x" * 201}]},
    {"id": "layer-a", "labels": [{"id": "l1", "x": 1, "y": 1, "text": "A", "size": "huge"}]},
    {"id": "layer-a", "labels": [{"id": "l1", "x": 5000, "y": 1, "text": "A"}]},
    {"id": "layer-a", "pins": [{"id": "p1", "x": 1, "y": 1, "name": "x" * 121}]},
    {"id": "layer-a", "regions": [{"id": "r1", "points": SQUARE, "color": "red"}]},
])
def test_bad_overlay_items_and_zooms_are_refused(client, world, layer):
    mid = make_map(client, world)["id"]
    answer = client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"layers": [layer]}})
    assert answer.status_code == 422 and detail(answer)["errors"]


def test_zoom_limits_take_zoom_steps_or_zero(client, world):
    mid = make_map(client, world)["id"]
    put_overlays(client, world, mid, [{"id": "layer-a", "min_zoom": 0.5, "max_zoom": 8}, {"id": "layer-b", "min_zoom": 2, "max_zoom": 2}])
    got = overlays_of(client, world, mid)["layers"]
    assert (got[0]["min_zoom"], got[0]["max_zoom"]) == (0.5, 8) and (got[1]["min_zoom"], got[1]["max_zoom"]) == (2, 2)


def test_ids_are_unique_across_a_layers_items_but_may_repeat_between_layers(client, world):
    mid = make_map(client, world)["id"]
    clash = {"id": "layer-a", "pins": [{"id": "same", "x": 1, "y": 1}], "labels": [{"id": "same", "x": 1, "y": 1, "text": "A"}]}
    answer = client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"layers": [clash]}})
    assert answer.status_code == 422 and "layers.0" in detail(answer)["errors"]
    put_overlays(client, world, mid, [{"id": "layer-a", "pins": [{"id": "same", "x": 1, "y": 1}]},
                                      {"id": "layer-b", "labels": [{"id": "same", "x": 1, "y": 1, "text": "A"}]}])


def test_the_item_limits_are_the_specified_ones():
    fields = maps.OverlayLayer.model_fields
    limits = {name: next(m.max_length for m in fields[name].metadata if hasattr(m, "max_length")) for name in ("pins", "regions", "paths", "labels")}
    assert limits == {"pins": 10_000, "regions": 2000, "paths": 2000, "labels": 5000}
    assert next(m.max_length for m in maps.Region.model_fields["points"].metadata if hasattr(m, "max_length")) == 4000
    assert next(m.max_length for m in maps.MapPath.model_fields["points"].metadata if hasattr(m, "max_length")) == 20_000


def test_a_map_scale_goes_through_the_document_patch_and_is_checked(client, world):
    doc = make_map(client, world)
    url = api(world, f"/documents/{doc['id']}")
    assert doc["data"]["scale"] is None
    ok = client.patch(url, json={"data": {"scale": {"cells": 10, "distance": 25, "unit": "km"}}})
    assert ok.status_code == 200 and ok.json()["data"]["scale"] == {"cells": 10, "distance": 25, "unit": "km"}
    for bad in ({"cells": 0, "distance": 1, "unit": "km"}, {"cells": 1, "distance": -1, "unit": "km"},
                {"cells": 1, "distance": 1, "unit": ""}, {"cells": 1, "distance": 1, "unit": "x" * 21}, {"cells": 1, "distance": 1}):
        assert client.patch(url, json={"data": {"scale": bad}}).status_code == 422, bad
    assert client.patch(url, json={"data": {"scale": None}}).json()["data"]["scale"] is None


# --- the layers endpoint ---

def layer_ids(client, world, map_id):
    return [layer["id"] for layer in overlays_of(client, world, map_id)["layers"]]


def test_layers_are_put_replaced_removed_and_ordered_leaving_stamps_and_rivers(client, world):
    mid = make_map(client, world)["id"]
    put_overlays(client, world, mid, [{"id": "layer-a", "name": "Layer A"}],
                 stamps=[{"id": "stamp-01", "stamp": "stamp-a", "x": 1, "y": 1}],
                 rivers=[{"id": "river-01", "points": [[1, 1], [5, 5]]}])
    answer = post_layers(client, world, mid, put=[{"id": "layer-b", "name": "Layer B"}, {"id": "layer-c"}])
    assert answer.status_code == 200 and answer.json() == {"revision": 2, "layers": 3}
    assert layer_ids(client, world, mid) == ["layer-a", "layer-b", "layer-c"]
    # replaced where it was, whole
    answer = post_layers(client, world, mid, put=[{"id": "layer-a", "name": "Renamed", "labels": [{"id": "l1", "x": 1, "y": 1, "text": "Label 01"}]}])
    assert answer.json() == {"revision": 3, "layers": 3}
    got = overlays_of(client, world, mid)
    assert got["layers"][0]["name"] == "Renamed" and got["layers"][0]["labels"][0]["text"] == "Label 01"
    # remove (one that isn't there is passed over) and order
    answer = post_layers(client, world, mid, remove=["layer-b", "layer-nothing"], order=["layer-c", "layer-a"])
    assert answer.status_code == 200 and answer.json()["layers"] == 2
    got = overlays_of(client, world, mid)
    assert [l["id"] for l in got["layers"]] == ["layer-c", "layer-a"]
    assert [s["id"] for s in got["stamps"]] == ["stamp-01"] and [r["id"] for r in got["rivers"]] == ["river-01"]
    assert got["revision"] == 4


def test_the_layers_endpoint_works_on_a_map_with_no_overlays_yet(client, world):
    mid = make_map(client, world)["id"]
    assert post_layers(client, world, mid, put=[{"id": "layer-a"}]).json() == {"revision": 1, "layers": 1}
    assert overlays_of(client, world, mid)["stamps"] == []


@pytest.mark.parametrize("body, field", [
    ({"put": [{"id": "Bad Id"}]}, "put"),
    ({"put": [{"id": "layer-a"}, {"id": "layer-a"}]}, "put"),
    ({"put": [{"id": "layer-a", "pins": [{"id": "x", "x": 1, "y": 1}], "labels": [{"id": "x", "x": 1, "y": 1, "text": "A"}]}]}, "put"),
    ({"put": [{"id": "layer-a", "min_zoom": 5}]}, "put"),
    ({"put": "no"}, "layers"),
    ({"remove": [1]}, "layers"),
    ({"put": [{"id": "layer-b"}], "order": ["layer-a"]}, "order"),
    ({"put": [{"id": "layer-b"}], "order": ["layer-a", "layer-a", "layer-b"]}, "order"),
    ({"put": [{"id": "layer-b"}], "order": ["layer-a", "layer-b", "layer-c"]}, "order"),
    ({"remove": ["layer-a"], "order": ["layer-a"]}, "order"),
    ({"order": "layer-a"}, "order"),
])
def test_bad_layer_changes_are_refused_and_change_nothing(client, world, body, field):
    mid = make_map(client, world)["id"]
    put_overlays(client, world, mid, [{"id": "layer-a"}])
    before = overlays_of(client, world, mid)
    answer = post_layers(client, world, mid, **body)
    assert answer.status_code == 422 and field in detail(answer)["errors"]
    assert overlays_of(client, world, mid) == before


def test_a_map_holds_at_most_64_layers(client, world):
    mid = make_map(client, world)["id"]
    assert post_layers(client, world, mid, put=[{"id": f"layer-{n}"} for n in range(64)]).status_code == 200
    answer = post_layers(client, world, mid, put=[{"id": "layer-more"}])
    assert answer.status_code == 422 and "layers" in detail(answer)["errors"]
    assert len(layer_ids(client, world, mid)) == 64


def test_layers_of_an_unknown_map_are_not_found(client, world):
    assert post_layers(client, world, "nothing", put=[]).status_code == 404


# --- resize of regions, paths and labels ---

def test_resize_moves_regions_paths_and_labels_and_drops_the_ones_outside(client, world):
    mid = make_map(client, world, 128, 128)["id"]
    layers = [{"id": "layer-a",
               "regions": [{"id": "r-in", "points": [[70, 70], [90, 70], [90, 90]]},
                           {"id": "r-out", "points": [[0, 0], [10, 0], [10, 10]]},
                           {"id": "r-edge", "points": [[50, 50], [100, 50], [100, 100]]}],
               "paths": [{"id": "p-in", "points": [[80, 80], [100, 100]]}, {"id": "p-out", "points": [[1, 1], [5, 5]]}],
               "labels": [{"id": "l-in", "x": 80, "y": 80, "text": "Label 01"}, {"id": "l-out", "x": 5, "y": 5, "text": "Label 02"}]}]
    put_overlays(client, world, mid, layers)
    refused = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 64, "height": 64, "anchor": "se"})
    assert refused.status_code == 409
    assert detail(refused)["lost"] == {"cells": 0, "territory": 0, "pins": 0, "stamps": 0, "rivers": 0, "regions": 1, "paths": 1, "labels": 1}
    done = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 64, "height": 64, "anchor": "se", "confirm": True})
    assert done.status_code == 200
    layer = overlays_of(client, world, mid)["layers"][0]
    assert [r["id"] for r in layer["regions"]] == ["r-in", "r-edge"]
    assert layer["regions"][0]["points"] == [[6, 6], [26, 6], [26, 26]]
    # a region partly off the map keeps its place, its far points brought to the edge
    assert layer["regions"][1]["points"] == [[0, 0], [36, 0], [36, 36]]
    assert [p["id"] for p in layer["paths"]] == ["p-in"] and layer["paths"][0]["points"] == [[16, 16], [36, 36]]
    assert [l["id"] for l in layer["labels"]] == ["l-in"] and (layer["labels"][0]["x"], layer["labels"][0]["y"]) == (16, 16)


def test_extending_shifts_regions_paths_and_labels_and_loses_nothing(client, world):
    mid = make_map(client, world, 64, 64)["id"]
    put_overlays(client, world, mid, [{"id": "layer-a", "regions": [{"id": "r1", "points": SQUARE}],
                                       "paths": [{"id": "p1", "points": [[1, 2], [3, 4]]}],
                                       "labels": [{"id": "l1", "x": 5, "y": 6, "text": "Label 01"}]}])
    done = client.post(api(world, f"/maps/{mid}/resize"), json={"width": 128, "height": 128, "anchor": "se"})
    assert done.status_code == 200
    layer = overlays_of(client, world, mid)["layers"][0]
    assert layer["regions"][0]["points"] == [[x + 64, y + 64] for x, y in SQUARE]
    assert layer["paths"][0]["points"] == [[65, 66], [67, 68]] and layer["labels"][0]["x"] == 69


# --- nested maps ---

def set_parent(client, world, map_id, parent):
    return client.post(api(world, f"/maps/{map_id}/parent"), json={"parent_map_id": parent})


def test_a_map_is_nested_under_another_and_unnested(client, world):
    a, b = make_map(client, world, title="Map 01")["id"], make_map(client, world, title="Map 02")["id"]
    answer = set_parent(client, world, b, a)
    assert answer.status_code == 200 and answer.json()["data"]["parent_map_id"] == a
    assert doc_of(client, world, b)["data"]["parent_map_id"] == a
    answer = set_parent(client, world, b, "")
    assert answer.status_code == 200 and answer.json()["data"]["parent_map_id"] == ""


def test_the_generic_patch_still_refuses_to_set_the_parent(client, world):
    a, b = make_map(client, world, title="Map 01")["id"], make_map(client, world, title="Map 02")["id"]
    assert client.patch(api(world, f"/documents/{b}"), json={"data": {"parent_map_id": a}}).status_code == 422


def test_a_parent_must_be_another_map_of_the_world(client, world):
    a = make_map(client, world)["id"]
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "History"}).json()
    for bad, why in ((a, "inside itself"), (timeline["id"], "isn't a map"), ("nothing", "isn't a map"), ("Bad Id", "isn't a map")):
        answer = set_parent(client, world, a, bad)
        assert answer.status_code == 422 and why in detail(answer)["errors"]["parent_map_id"], bad
    assert doc_of(client, world, a)["data"]["parent_map_id"] == ""
    assert set_parent(client, world, "nothing", a).status_code == 404
    assert client.post(api(world, f"/maps/{a}/parent"), json={"parent_map_id": 5}).status_code == 422


def test_a_loop_of_two_or_three_maps_is_refused(client, world):
    a, b, c = (make_map(client, world, title=f"Map 0{n}")["id"] for n in (1, 2, 3))
    assert set_parent(client, world, b, a).status_code == 200
    answer = set_parent(client, world, a, b)
    assert answer.status_code == 422 and "inside itself" in detail(answer)["errors"]["parent_map_id"]
    assert set_parent(client, world, c, b).status_code == 200
    assert set_parent(client, world, a, c).status_code == 422
    assert doc_of(client, world, a)["data"]["parent_map_id"] == ""


def test_a_missing_parent_ends_the_chain_when_looking_for_a_loop(client, world):
    a, b, c = (make_map(client, world, title=f"Map 0{n}")["id"] for n in (1, 2, 3))
    set_parent(client, world, b, a)
    assert client.delete(api(world, f"/documents/{a}")).status_code in (200, 204)
    assert set_parent(client, world, c, b).status_code == 200    # b's parent is gone: the chain ends there
    assert set_parent(client, world, b, "").status_code == 200
