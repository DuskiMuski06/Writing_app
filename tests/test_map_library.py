"""The map library on the server (app/map_library.py, app/storage/map_library.py,
the /map-library endpoints, a map's terrain table, placed stamps, restore rules
and backups). Neutral names only; pictures are made in memory with Pillow."""

import io
import json
import os

import pytest
from PIL import Image

from app import map_library, maps
from app.storage import atomic, backups, paths, restore

BUILTIN_TERRAINS = ["grassland", "forest", "jungle", "desert", "steppe", "tundra", "snow", "swamp", "rock",
                    "mountains", "sand", "farmland", "shallow-water", "lake"]
HEX = "0123456789abcdef"


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def detail(answer):
    return answer.json()["detail"]


def errors(answer):
    assert answer.status_code == 422, answer.text
    return detail(answer)["errors"]


# --- helpers ---

def png(width=4, height=4, color=(10, 20, 30, 255), pixels=None):
    image = Image.new("RGBA", (width, height), color)
    if pixels:
        for xy, value in pixels.items():
            image.putpixel(xy, value)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def as_format(fmt, width=4, height=4):
    out = io.BytesIO()
    Image.new("RGB", (width, height), (1, 2, 3)).save(out, fmt)
    return out.getvalue()


def make_map(client, world, title="Map 01"):
    answer = client.post(api(world, "/maps"), json={"title": title})
    assert answer.status_code == 201, answer.text
    return answer.json()


def terrain_body(name="Terrain A", **over):
    return {"name": name, "ramp": ["#112233", "#445566", "#778899"], "priority": 5, "is_water": False,
            "outline": "#000000", **over}


def make_terrain(client, world, **over):
    answer = client.post(api(world, "/map-library/terrains"), json=terrain_body(**over))
    assert answer.status_code == 201, answer.text
    return answer.json()


def listed(client, world, key="terrains"):
    return client.get(api(world, f"/map-library/{key}")).json()[key]


def own_terrains(client, world):
    return [t for t in listed(client, world) if not t["builtin"]]


def put_pattern(client, world, terrain_id, data, name="p.png", kind="image/png"):
    return client.put(api(world, f"/map-library/terrains/{terrain_id}/pattern"), files={"file": (name, data, kind)})


def upload_stamp(client, world, data=None, name=None, filename="stamp-01.png"):
    return client.post(api(world, "/map-library/stamps"), files={"file": (filename, png(5, 3) if data is None else data, "image/png")},
                       data={} if name is None else {"name": name})


def library_dir(world):
    return paths.map_library_dir(world["id"])


def files_in(world, folder):
    path = library_dir(world) / folder
    return sorted(p.name for p in path.iterdir()) if path.exists() else []


def use(client, world, map_id, terrain_id):
    return client.post(api(world, f"/maps/{map_id}/terrains"), json={"terrain": terrain_id})


def place(client, world, map_id, add=(), remove=()):
    return client.post(api(world, f"/maps/{map_id}/stamps"), json={"add": list(add), "remove": list(remove)})


def instance(name="s1", stamp="peak-01", x=1, y=2):
    return {"id": name, "stamp": stamp, "x": x, "y": y}


# --- 1. the built-in library ---

def test_the_built_in_terrains_are_the_fourteen_with_their_colours(client, world):
    library = client.get(api(world, "/map-library/terrains")).json()
    ids = [t["id"] for t in library["terrains"]]
    assert ids == BUILTIN_TERRAINS
    for terrain in library["terrains"]:
        assert terrain["builtin"] is True
        assert 3 <= len(terrain["ramp"]) <= 6
        assert all(len(c) == 7 and c[0] == "#" and all(ch in HEX for ch in c[1:]) for c in terrain["ramp"])
        assert isinstance(terrain["priority"], int)
        assert terrain["is_water"] is (terrain["id"] in ("shallow-water", "lake"))
    for key in ("shore", "foam"):
        assert len(library[key]) == 7 and library[key][0] == "#" and all(ch in HEX for ch in library[key][1:])


def test_the_built_in_stamps_are_well_formed(client, world):
    stamps = listed(client, world, "stamps")
    assert stamps and all(s["builtin"] is True for s in stamps)
    for stamp in stamps:
        assert stamp["id"] and stamp["name"] and stamp["group"]
        assert stamp["height"] == len(stamp["rows"]) and stamp["width"] == len(stamp["rows"][0])
        assert all(len(row) == stamp["width"] for row in stamp["rows"])
        assert all(ch == "." or ch in stamp["palette"] for row in stamp["rows"] for ch in row)
    assert len({s["id"] for s in stamps}) == len(stamps)


def test_the_built_in_stamps_cover_the_kinds_a_map_needs(client, world):
    stamps = listed(client, world, "stamps")
    groups = {s["group"] for s in stamps}
    assert {"Mountains", "Hills", "Trees", "Settlements", "Structures", "Bridges"} <= groups
    settlements = [s for s in stamps if s["group"] == "Settlements"]
    assert len({(s["width"], s["height"]) for s in settlements}) >= 3  # at least three sizes
    names = " ".join(s["name"].lower() for s in stamps)
    for word in ("ruin", "tower"):
        assert word in names


def test_reading_the_library_writes_nothing_into_the_world(client, world):
    client.get(api(world, "/map-library/terrains"))
    client.get(api(world, "/map-library/stamps"))
    doc = make_map(client, world)
    client.get(api(world, f"/maps/{doc['id']}"))
    assert not library_dir(world).exists()


# --- 2. a world's own terrains ---

def test_a_terrain_is_created_and_listed_after_the_built_in_ones(client, world):
    made = make_terrain(client, world, priority=7, is_water=True)
    assert made["id"] not in BUILTIN_TERRAINS and made["builtin"] is False
    assert made["name"] == "Terrain A" and made["priority"] == 7 and made["is_water"] is True and made["outline"] == "#000000"
    terrains = listed(client, world)
    assert [t["id"] for t in terrains[:14]] == BUILTIN_TERRAINS and terrains[14] == made and len(terrains) == 15
    on_disk = json.loads(paths.map_terrains_file(world["id"]).read_text(encoding="utf-8"))["terrains"]
    assert [t["id"] for t in on_disk] == [made["id"]]


def test_two_terrains_with_the_same_name_get_different_ids(client, world):
    first, second = make_terrain(client, world), make_terrain(client, world)
    assert first["id"] != second["id"]


@pytest.mark.parametrize("over, field", [
    ({"name": ""}, "name"),
    ({"name": "x" * 81}, "name"),
    ({"ramp": ["#112233", "#445566"]}, "ramp"),
    ({"ramp": ["#112233"] * 7}, "ramp"),
    ({"ramp": ["#112233", "#445566", "red"]}, "ramp"),
    ({"priority": -1}, "priority"),
    ({"priority": 1001}, "priority"),
    ({"priority": "x"}, "priority"),
    ({"outline": "blue"}, "outline"),
])
def test_a_bad_terrain_is_refused_in_words_and_nothing_is_written(client, world, over, field):
    found = errors(client.post(api(world, "/map-library/terrains"), json=terrain_body(**over)))
    assert field in found and found[field].endswith(".") and " " in found[field]
    assert not library_dir(world).exists() and own_terrains(client, world) == []


def test_a_patch_changes_only_the_fields_sent(client, world):
    made = make_terrain(client, world)
    answer = client.patch(api(world, f"/map-library/terrains/{made['id']}"), json={"name": "Terrain B", "priority": 9})
    assert answer.status_code == 200
    assert answer.json() == {**made, "name": "Terrain B", "priority": 9}
    assert own_terrains(client, world) == [answer.json()]


def test_a_patch_ignores_fields_a_person_cannot_set(client, world):
    made = make_terrain(client, world)
    answer = client.patch(api(world, f"/map-library/terrains/{made['id']}"),
                          json={"id": "other", "pattern": "0123456789ab.png", "builtin": True, "name": "Terrain B"})
    assert answer.status_code == 200
    body = answer.json()
    assert body["id"] == made["id"] and body["builtin"] is False and "pattern" not in body and body["name"] == "Terrain B"
    stored = json.loads(paths.map_terrains_file(world["id"]).read_text(encoding="utf-8"))["terrains"][0]
    assert stored["id"] == made["id"] and stored["pattern"] == ""


def test_a_bad_patch_is_refused_and_changes_nothing(client, world):
    made = make_terrain(client, world)
    answer = client.patch(api(world, f"/map-library/terrains/{made['id']}"), json={"name": "Terrain B", "priority": 5000})
    assert "priority" in errors(answer)
    assert own_terrains(client, world) == [made]


def test_built_in_terrains_cannot_be_changed(client, world):
    url = api(world, "/map-library/terrains/grassland")
    for answer in (client.patch(url, json={"name": "Terrain B"}), client.delete(url), put_pattern(client, world, "grassland", png())):
        found = errors(answer)
        assert "built-in terrains can't be changed" in " ".join(found.values()).lower()
    assert not library_dir(world).exists()


def test_an_unknown_terrain_is_not_found(client, world):
    url = api(world, "/map-library/terrains/nothing")
    assert client.patch(url, json={"name": "Terrain B"}).status_code == 404
    assert client.delete(url).status_code == 404
    assert put_pattern(client, world, "nothing", png()).status_code == 404
    assert client.delete(url + "/pattern").status_code == 404


def test_a_pattern_is_stored_and_comes_back_as_its_pixels(client, world):
    made = make_terrain(client, world)
    picture = Image.new("RGBA", (4, 4))
    values = {}
    for y in range(4):
        for x in range(4):
            values[(x, y)] = (x * 40, y * 50, 7 * (x + y), 255)
            picture.putpixel((x, y), values[(x, y)])
    out = io.BytesIO()
    picture.save(out, "PNG")
    answer = put_pattern(client, world, made["id"], out.getvalue())
    assert answer.status_code == 200, answer.text
    pattern = answer.json()["pattern"]
    assert pattern["width"] == 4 and pattern["height"] == 4
    assert pattern["pixels"] == [f"#{r:02x}{g:02x}{b:02x}" for y in range(4) for x in range(4) for r, g, b, _ in [values[(x, y)]]]
    assert len(pattern["pixels"]) == 16
    assert own_terrains(client, world)[0]["pattern"] == pattern
    name = pattern["file"]
    assert len(name) == 16 and name.endswith(".png") and all(ch in HEX for ch in name[:12])
    assert files_in(world, "patterns") == [name]


def test_a_clear_pixel_takes_the_middle_colour_of_the_ramp(client, world):
    made = make_terrain(client, world, ramp=["#111111", "#222222", "#333333", "#444444"])  # middle: index 2
    clear = png(2, 2, color=(200, 0, 0, 255), pixels={(0, 0): (200, 0, 0, 127), (1, 1): (200, 0, 0, 128)})
    pixels = put_pattern(client, world, made["id"], clear).json()["pattern"]["pixels"]
    assert pixels == ["#333333", "#c80000", "#c80000", "#c80000"]


def test_replacing_a_pattern_removes_the_old_file(client, world):
    made = make_terrain(client, world)
    first = put_pattern(client, world, made["id"], png()).json()["pattern"]["file"]
    second = put_pattern(client, world, made["id"], png(color=(1, 1, 1, 255))).json()["pattern"]["file"]
    assert first != second and files_in(world, "patterns") == [second]


def test_clearing_a_pattern_removes_the_file_and_the_field(client, world):
    made = make_terrain(client, world)
    put_pattern(client, world, made["id"], png())
    answer = client.delete(api(world, f"/map-library/terrains/{made['id']}/pattern"))
    assert answer.status_code == 200 and "pattern" not in answer.json()
    assert files_in(world, "patterns") == [] and "pattern" not in own_terrains(client, world)[0]


@pytest.mark.parametrize("make, words", [
    (lambda: png(33, 4), ("33", "4", "32")),
    (lambda: as_format("JPEG"), ("PNG",)),
    (lambda: as_format("GIF"), ("PNG",)),
    (lambda: os.urandom(300), ("readable",)),
    (lambda: png(4, 4) + b"\0" * (1024 * 1024 + 1), ("1024 KB",)),
])
def test_a_pattern_that_is_not_a_small_png_is_refused_and_nothing_is_stored(client, world, make, words):
    made = make_terrain(client, world)
    found = errors(put_pattern(client, world, made["id"], make()))
    assert all(word in found["file"] for word in words)
    assert files_in(world, "patterns") == [] and "pattern" not in own_terrains(client, world)[0]


def test_an_unused_terrain_is_deleted_with_its_pattern_file(client, world):
    made = make_terrain(client, world)
    put_pattern(client, world, made["id"], png())
    assert client.delete(api(world, f"/map-library/terrains/{made['id']}")).status_code == 204
    assert own_terrains(client, world) == [] and files_in(world, "patterns") == []


def test_a_terrain_a_map_uses_cannot_be_deleted(client, world):
    made = make_terrain(client, world)
    first, second = make_map(client, world, "Map 01"), make_map(client, world, "Map 02")
    use(client, world, first["id"], made["id"])
    use(client, world, second["id"], made["id"])
    answer = client.delete(api(world, f"/map-library/terrains/{made['id']}"))
    assert answer.status_code == 409
    assert sorted(detail(answer)["maps"]) == ["Map 01", "Map 02"] and "Map 01" in detail(answer)["message"]
    assert own_terrains(client, world) == [made]


# --- 3. a map's terrain table ---

def test_terrains_join_a_maps_table_in_order_and_adding_again_changes_nothing(client, world):
    made = make_terrain(client, world)
    doc = make_map(client, world)
    first = use(client, world, doc["id"], "grassland")
    assert first.status_code == 200 and first.json()["data"]["terrains"] == ["grassland"]
    second = use(client, world, doc["id"], made["id"])
    assert second.json()["data"]["terrains"] == ["grassland", made["id"]]
    again = use(client, world, doc["id"], "grassland")
    assert again.status_code == 200 and again.json()["data"]["terrains"] == ["grassland", made["id"]]
    assert again.json()["revision"] == second.json()["revision"] and again.json()["updated_at"] == second.json()["updated_at"]


def test_an_unknown_terrain_cannot_join_a_maps_table(client, world):
    doc = make_map(client, world)
    for body in ({"terrain": "nothing"}, {"terrain": ""}, {}):
        assert "terrain" in errors(client.post(api(world, f"/maps/{doc['id']}/terrains"), json=body))
    assert client.get(api(world, f"/documents/{doc['id']}")).json()["data"]["terrains"] == []


def test_a_map_takes_no_more_than_255_terrains(client, world):
    atomic.write_json(paths.map_terrains_file(world["id"]), {"terrains": [
        {"id": f"terrain-{n:03d}", "name": f"Terrain {n}", "ramp": ["#112233", "#445566", "#778899"]} for n in range(255)]})
    doc = make_map(client, world)
    for n in range(255):
        assert use(client, world, doc["id"], f"terrain-{n:03d}").status_code == 200
    found = errors(use(client, world, doc["id"], "grassland"))
    assert "255" in found["terrain"]
    assert len(client.get(api(world, f"/documents/{doc['id']}")).json()["data"]["terrains"]) == 255


def test_the_terrain_table_of_an_unknown_map_is_not_found(client, world):
    assert use(client, world, "no-such-map", "grassland").status_code == 404


def test_the_generic_patch_still_refuses_the_terrain_table(client, world):
    doc = make_map(client, world)
    answer = client.patch(api(world, f"/documents/{doc['id']}"), json={"data": {"terrains": ["grassland"]}})
    assert answer.status_code == 422 and "data.terrains" in detail(answer)["errors"]


# --- 4. a world's own stamps ---

def test_a_stamp_is_uploaded_listed_after_the_built_in_ones_and_served_back(client, world):
    data = png(5, 3)
    answer = upload_stamp(client, world, data, name="Stamp 01")
    assert answer.status_code == 201, answer.text
    stamp = answer.json()
    assert stamp["name"] == "Stamp 01" and stamp["width"] == 5 and stamp["height"] == 3 and stamp["builtin"] is False and stamp["id"]
    stamps = listed(client, world, "stamps")
    assert stamps[-1] == stamp and all(s["builtin"] for s in stamps[:-1])
    picture = client.get(api(world, f"/map-library/stamps/{stamp['id']}/picture"))
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/png" and picture.content == data
    assert len(files_in(world, "stamps")) == 1


def test_a_stamps_name_defaults_to_its_file_name(client, world):
    stamp = upload_stamp(client, world, filename="Stamp 02.png").json()
    assert stamp["name"] == "Stamp 02"


@pytest.mark.parametrize("data, filename, name", [
    (png(129, 3), "s.png", "Stamp 01"),
    (as_format("JPEG"), "s.png", "Stamp 01"),
    (os.urandom(300), "s.png", "Stamp 01"),
    (png(5, 3), "", ""),
])
def test_a_bad_stamp_is_refused_and_nothing_is_stored(client, world, data, filename, name):
    answer = client.post(api(world, "/map-library/stamps"), files={"file": (filename, data, "image/png")}, data={"name": name})
    assert answer.status_code == 422, answer.text
    assert files_in(world, "stamps") == [] and [s for s in listed(client, world, "stamps") if not s["builtin"]] == []
    assert not paths.map_stamps_file(world["id"]).exists()


def test_a_stamp_is_renamed(client, world):
    stamp = upload_stamp(client, world, name="Stamp 01").json()
    answer = client.patch(api(world, f"/map-library/stamps/{stamp['id']}"), json={"name": "Stamp 02"})
    assert answer.status_code == 200 and answer.json() == {**stamp, "name": "Stamp 02"}
    assert listed(client, world, "stamps")[-1]["name"] == "Stamp 02"
    assert "name" in errors(client.patch(api(world, f"/map-library/stamps/{stamp['id']}"), json={"name": " "}))


def test_built_in_stamps_cannot_be_renamed_or_deleted(client, world):
    url = api(world, "/map-library/stamps/" + listed(client, world, "stamps")[0]["id"])
    for answer in (client.patch(url, json={"name": "Stamp 01"}), client.delete(url)):
        assert "built-in stamps can't be changed" in " ".join(errors(answer).values()).lower()


def test_an_unknown_stamp_is_not_found(client, world):
    url = api(world, "/map-library/stamps/nothing")
    assert client.patch(url, json={"name": "Stamp 01"}).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get(url + "/picture").status_code == 404


def test_an_unused_stamp_is_deleted_with_its_file(client, world):
    stamp = upload_stamp(client, world).json()
    assert client.delete(api(world, f"/map-library/stamps/{stamp['id']}")).status_code == 204
    assert [s for s in listed(client, world, "stamps") if not s["builtin"]] == [] and files_in(world, "stamps") == []


def test_a_stamp_placed_on_a_map_cannot_be_deleted(client, world):
    stamp = upload_stamp(client, world).json()
    doc = make_map(client, world)
    assert place(client, world, doc["id"], [instance(stamp=stamp["id"])]).status_code == 200
    answer = client.delete(api(world, f"/map-library/stamps/{stamp['id']}"))
    assert answer.status_code == 409 and detail(answer)["maps"] == ["Map 01"] and "Map 01" in detail(answer)["message"]
    assert len(files_in(world, "stamps")) == 1 and listed(client, world, "stamps")[-1]["id"] == stamp["id"]


# --- 5. placing stamps ---

def overlays(client, world, map_id):
    return client.get(api(world, f"/maps/{map_id}/overlays")).json()


def test_stamps_are_placed_on_a_map_without_an_overlays_file(client, world):
    doc = make_map(client, world)
    answer = place(client, world, doc["id"], [instance("s1"), instance("s2", x=5)])
    assert answer.status_code == 200 and answer.json() == {"revision": 1, "stamps": 2}
    got = overlays(client, world, doc["id"])
    assert got["revision"] == 1 and [s["id"] for s in got["stamps"]] == ["s1", "s2"]


def test_adding_a_stamp_with_a_placed_id_replaces_it_and_removing_takes_it_away(client, world):
    doc = make_map(client, world)
    place(client, world, doc["id"], [instance("s1"), instance("s2")])
    answer = place(client, world, doc["id"], [instance("s1", x=40, y=41)])
    assert answer.json() == {"revision": 2, "stamps": 2}
    moved = {s["id"]: s for s in overlays(client, world, doc["id"])["stamps"]}
    assert moved["s1"]["x"] == 40 and moved["s1"]["y"] == 41
    answer = place(client, world, doc["id"], remove=["s2", "not-there"])
    assert answer.status_code == 200 and answer.json() == {"revision": 3, "stamps": 1}
    assert [s["id"] for s in overlays(client, world, doc["id"])["stamps"]] == ["s1"]


def test_placing_stamps_keeps_the_pins_and_layers(client, world):
    doc = make_map(client, world)
    body = {"overlays": {"layers": [{"id": "layer-a", "name": "Layer A", "pins": [{"id": "pin-a", "x": 3, "y": 4}]}]}, "base_revision": 0}
    saved = client.put(api(world, f"/maps/{doc['id']}/overlays"), json=body)
    assert saved.status_code == 200, saved.text
    before = overlays(client, world, doc["id"])
    place(client, world, doc["id"], [instance("s1")])
    after = overlays(client, world, doc["id"])
    assert after["layers"] == before["layers"] and len(after["layers"][0]["pins"]) == 1
    assert after["revision"] == before["revision"] + 1 and [s["id"] for s in after["stamps"]] == ["s1"]


@pytest.mark.parametrize("body", [
    {"add": "s1"},
    {"add": {"id": "s1"}},
    {"add": [{"stamp": "peak-01", "x": 1, "y": 1}]},
    {"add": [instance("s1"), instance("s1", x=9)]},
    {"add": [instance("s1", x=100000)]},
    {"remove": "s1"},
    {"remove": [1]},
])
def test_bad_stamp_changes_are_refused_and_change_nothing(client, world, body):
    doc = make_map(client, world)
    place(client, world, doc["id"], [instance("keep")])
    answer = client.post(api(world, f"/maps/{doc['id']}/stamps"), json=body)
    assert answer.status_code == 422 and errors(answer)
    got = overlays(client, world, doc["id"])
    assert got["revision"] == 1 and [s["id"] for s in got["stamps"]] == ["keep"]


def test_placing_stamps_on_an_unknown_map_is_not_found(client, world):
    assert place(client, world, "no-such-map", [instance()]).status_code == 404


def test_a_map_holds_only_so_many_stamps(client, world, monkeypatch):
    monkeypatch.setattr(maps, "MAX_STAMPS", 3)
    doc = make_map(client, world)
    assert place(client, world, doc["id"], [instance(f"s{n}") for n in range(3)]).status_code == 200
    found = errors(place(client, world, doc["id"], [instance("s9")]))
    assert "3" in found["stamps"]
    assert len(overlays(client, world, doc["id"])["stamps"]) == 3
    assert place(client, world, doc["id"], [instance("s0", x=7)]).status_code == 200  # replacing is not growing


# --- 6. restore rules ---

STAMPS_FILE = json.dumps({"stamps": [{"id": "stamp-a", "name": "Stamp 01", "file": "0123456789ab.png", "width": 5, "height": 3}]}).encode()


def test_restore_accepts_a_valid_stamp_list_and_refuses_an_invalid_one():
    restore._check_file("map_library/stamps.json", STAMPS_FILE)
    for bad in (b"not json", json.dumps({"stamps": [{"id": "stamp-a", "name": "Stamp 01", "file": "x.exe", "width": 5, "height": 3}]}).encode(),
                json.dumps({"stamps": [{"id": "stamp-a", "name": "Stamp 01", "file": "0123456789ab.png", "width": 500, "height": 3}]}).encode()):
        with pytest.raises(ValueError):
            restore._check_file("map_library/stamps.json", bad)


@pytest.mark.parametrize("rel", ["map_library/patterns/0123456789ab.png", "map_library/stamps/0123456789ab.png"])
def test_restore_accepts_the_pictures_the_app_names(rel):
    restore._check_file(rel, b"anything")


@pytest.mark.parametrize("rel", [
    "map_library/stamps/evil.exe",
    "map_library/other/0123456789ab.png",
    "map_library/patterns/../x.png",
])
def test_restore_refuses_other_names_in_the_library(rel):
    with pytest.raises(Exception):
        restore._check_file(rel, b"anything")


# --- 7. backups ---

def test_a_backup_holds_the_libraries_files(client, world):
    made = make_terrain(client, world)
    name = put_pattern(client, world, made["id"], png()).json()["pattern"]["file"]
    stamp = upload_stamp(client, world).json()
    record = backups.create("manual")
    assert record["status"] == "verified"
    import zipfile
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as archive:
        inside = {n[len(f"worlds/{world['id']}/"):] for n in archive.namelist() if n.startswith(f"worlds/{world['id']}/map_library/")}
    stamp_file = files_in(world, "stamps")[0]
    assert inside == {"map_library/terrains.json", "map_library/stamps.json", f"map_library/patterns/{name}", f"map_library/stamps/{stamp_file}"}
    assert stamp["id"]


# --- 7. elevation and water ---

def test_a_terrain_can_stay_above_water(client, world):
    made = make_terrain(client, world, keep_above_water=True)
    assert made["keep_above_water"] is True
    assert own_terrains(client, world) == [made]
    other = make_terrain(client, world, name="Terrain B")
    assert other["keep_above_water"] is False
    answer = client.patch(api(world, f"/map-library/terrains/{other['id']}"), json={"keep_above_water": True})
    assert answer.status_code == 200 and answer.json()["keep_above_water"] is True
    stored = json.loads(paths.map_terrains_file(world["id"]).read_text(encoding="utf-8"))["terrains"]
    assert [t["keep_above_water"] for t in stored] == [True, True]
    answer = client.patch(api(world, f"/map-library/terrains/{other['id']}"), json={"keep_above_water": False})
    assert answer.json()["keep_above_water"] is False


@pytest.mark.parametrize("value", ["x", [True], {"a": 1}, 5])
def test_keep_above_water_must_be_yes_or_no(client, world, value):
    assert "keep_above_water" in errors(client.post(api(world, "/map-library/terrains"), json=terrain_body(keep_above_water=value)))
    made = make_terrain(client, world)
    found = errors(client.patch(api(world, f"/map-library/terrains/{made['id']}"), json={"keep_above_water": value}))
    assert "keep_above_water" in found
    assert own_terrains(client, world) == [made]


def test_no_built_in_terrain_keeps_above_water(client, world):
    built = listed(client, world)[:14]
    assert len(built) == 14 and all(t["keep_above_water"] is False for t in built)


def test_the_built_in_sea_river_and_depth_step_are_well_formed(client, world):
    for source in (map_library.builtin_terrains(), client.get(api(world, "/map-library/terrains")).json()):
        assert 1 <= len(source["sea"]) <= 8
        for colour in [*source["sea"], source["river"]]:
            assert len(colour) == 7 and colour[0] == "#" and all(ch in HEX for ch in colour[1:])
        assert isinstance(source["depth_step"], int) and 1 <= source["depth_step"] <= 64


@pytest.mark.parametrize("over", [{"sea": []}, {"sea": ["#112233"] * 9}, {"sea": ["blue"]}, {"river": "blue"},
                                  {"depth_step": 0}, {"depth_step": 65}, {"depth_step": "3"}, {"depth_step": True}])
def test_bad_built_in_water_data_is_refused(over, monkeypatch, tmp_path):
    raw = json.loads((map_library.DATA / "terrains.json").read_text(encoding="utf-8"))
    (tmp_path / "terrains.json").write_text(json.dumps({**raw, **over}), encoding="utf-8")
    monkeypatch.setattr(map_library, "DATA", tmp_path)
    map_library.builtin_terrains.cache_clear()
    try:
        with pytest.raises(ValueError):
            map_library.builtin_terrains()
    finally:
        map_library.builtin_terrains.cache_clear()


# --- 8. Phase 5: pin icons and travel ---

SHAPES = ["dot", "square", "triangle", "diamond", "star", "flag", "ring", "cross"]
TRAVEL_URL = "/map-library/travel"


def upload_icon(client, world, data=None, name=None, filename="icon-01.png"):
    return client.post(api(world, "/map-library/pin-icons"), files={"file": (filename, png(16, 16) if data is None else data, "image/png")},
                       data={} if name is None else {"name": name})


def test_pin_icons_list_the_shapes_and_start_with_no_icons_of_their_own(client, world):
    got = client.get(api(world, "/map-library/pin-icons")).json()
    assert got == {"shapes": SHAPES, "icons": []}
    assert client.get("/api/worlds/nothing/map-library/pin-icons").status_code == 404


def test_a_pin_icon_is_uploaded_listed_renamed_and_served(client, world):
    answer = upload_icon(client, world, name="  Icon   01 ")
    assert answer.status_code == 201
    icon = answer.json()
    assert icon["name"] == "Icon 01" and (icon["width"], icon["height"]) == (16, 16) and icon["id"] not in SHAPES and "file" not in icon
    assert client.get(api(world, "/map-library/pin-icons")).json()["icons"] == [icon]
    assert files_in(world, "pin_icons") and len(files_in(world, "pin_icons")) == 1
    picture = client.get(api(world, f"/map-library/pin-icons/{icon['id']}/picture"))
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(picture.content)).size == (16, 16)
    renamed = client.patch(api(world, f"/map-library/pin-icons/{icon['id']}"), json={"name": "Icon 02"})
    assert renamed.status_code == 200 and renamed.json() == {**icon, "name": "Icon 02"}
    assert client.get(api(world, "/map-library/pin-icons")).json()["icons"][0]["name"] == "Icon 02"
    assert errors(client.patch(api(world, f"/map-library/pin-icons/{icon['id']}"), json={"name": " "}))["name"]
    assert client.patch(api(world, "/map-library/pin-icons/nothing"), json={"name": "A"}).status_code == 404


def test_a_pin_icon_name_defaults_to_the_file_name(client, world):
    assert upload_icon(client, world, filename="Icon A.png").json()["name"] == "Icon A"


def test_pin_icons_must_be_small_pngs(client, world):
    assert upload_icon(client, world, png(33, 32)).status_code == 422
    assert upload_icon(client, world, png(32, 33)).status_code == 422
    assert upload_icon(client, world, png(32, 32)).status_code == 201
    assert "PNG" in errors(upload_icon(client, world, as_format("JPEG")))["file"]
    assert upload_icon(client, world, b"not a picture").status_code == 422
    big = png(8, 8) + b"\0" * (map_library.MAX_PICTURE_BYTES + 1)
    assert upload_icon(client, world, big).status_code == 422
    assert len(files_in(world, "pin_icons")) == 1   # only the good one was stored


def test_a_pin_icon_is_deleted_unless_a_pin_uses_it(client, world):
    mid = make_map(client, world)["id"]
    icon = upload_icon(client, world).json()
    other = upload_icon(client, world, name="Icon 02").json()
    layers = [{"id": "layer-a", "pins": [{"id": "pin-0001", "x": 1, "y": 1, "icon": icon["id"]}, {"id": "pin-0002", "x": 2, "y": 2, "icon": "star"}]}]
    assert client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"layers": layers}}).status_code == 200
    refused = client.delete(api(world, f"/map-library/pin-icons/{icon['id']}"))
    assert refused.status_code == 409 and detail(refused)["maps"] == ["Map 01"] and "Map 01" in detail(refused)["message"]
    assert len(files_in(world, "pin_icons")) == 2
    assert client.delete(api(world, f"/map-library/pin-icons/{other['id']}")).status_code == 204
    assert len(files_in(world, "pin_icons")) == 1
    assert client.get(api(world, f"/map-library/pin-icons/{other['id']}/picture")).status_code == 404
    layers[0]["pins"][0]["icon"] = ""
    assert client.put(api(world, f"/maps/{mid}/overlays"), json={"overlays": {"layers": layers}}).status_code == 200
    assert client.delete(api(world, f"/map-library/pin-icons/{icon['id']}")).status_code == 204
    assert files_in(world, "pin_icons") == [] and client.get(api(world, "/map-library/pin-icons")).json()["icons"] == []


def test_the_built_in_shapes_cannot_be_changed_and_no_icon_takes_a_shapes_name(client, world):
    for shape in ("star", "dot"):
        assert "Built-in" in errors(client.delete(api(world, f"/map-library/pin-icons/{shape}")))["icon"]
        assert errors(client.patch(api(world, f"/map-library/pin-icons/{shape}"), json={"name": "A"}))["icon"]
    assert upload_icon(client, world, name="star").json()["id"] not in SHAPES
    with pytest.raises(ValueError):
        maps.PinIconLibrary.model_validate({"icons": [{"id": "star", "name": "Icon", "file": "0123456789ab.png", "width": 5, "height": 5}]})


def test_a_world_holds_only_so_many_pin_icons(client, world, monkeypatch):
    from app.storage import map_library as library_store
    own = [{"id": f"icon-{n}", "name": "Icon", "file": "0123456789ab.png", "width": 5, "height": 5} for n in range(maps.MAX_PIN_ICONS)]
    library_store._save_pin_icons(world["id"], own)
    assert "most pin icons" in errors(upload_icon(client, world))["icon"]


def test_travel_is_empty_until_set(client, world):
    got = client.get(api(world, TRAVEL_URL)).json()
    assert got["units"] == [] and got["modes"] == []
    assert got["builtin_units"] == [{"id": "km", "name": "kilometres", "km": 1}, {"id": "mi", "name": "miles", "km": 1.609344},
                                    {"id": "m", "name": "metres", "km": 0.001}, {"id": "ft", "name": "feet", "km": 0.0003048}]


def test_travel_is_put_and_read_back(client, world):
    body = {"units": [{"id": "unit-a", "name": "Unit A", "km": 4.5}],
            "modes": [{"id": "mode-a", "name": "Mode A", "distance": 30, "unit": "unit-a", "per": "day"},
                      {"id": "mode-b", "name": "Mode B", "distance": 5, "unit": "mi", "per": "hour"}]}
    answer = client.put(api(world, TRAVEL_URL), json=body)
    assert answer.status_code == 200 and answer.json()["units"] == body["units"] and answer.json()["modes"] == body["modes"]
    assert client.get(api(world, TRAVEL_URL)).json() == answer.json()
    assert json.loads(paths.map_travel_file(world["id"]).read_text(encoding="utf-8")) == body
    cleared = client.put(api(world, TRAVEL_URL), json={"units": [], "modes": []}).json()
    assert cleared["units"] == [] and cleared["modes"] == []


def test_travel_entries_without_ids_are_given_some(client, world):
    got = client.put(api(world, TRAVEL_URL), json={"units": [{"name": "Unit A", "km": 2}],
                                                   "modes": [{"name": "Mode A", "distance": 3, "unit": "km"}]}).json()
    unit = got["units"][0]
    assert unit["id"] and len(unit["id"]) <= 20 and got["modes"][0]["id"] and got["modes"][0]["per"] == "day"


@pytest.mark.parametrize("body, field", [
    ({"units": [{"id": "km", "name": "Unit A", "km": 1}]}, "units.0.id"),
    ({"units": [{"id": "ft", "name": "Unit A", "km": 1}]}, "units.0.id"),
    ({"units": [{"id": "unit-a", "name": "Unit A", "km": 0}]}, "units.0.km"),
    ({"units": [{"id": "unit-a", "name": "", "km": 1}]}, "units.0.name"),
    ({"units": [{"id": "unit-a", "name": "x" * 41, "km": 1}]}, "units.0.name"),
    ({"units": [{"id": "unit-a", "name": "A", "km": 1}, {"id": "unit-a", "name": "B", "km": 2}]}, "units"),
    ({"units": [{"id": "x" * 21, "name": "A", "km": 1}]}, "units.0.id"),
    ({"modes": [{"id": "mode-a", "name": "A", "distance": 0, "unit": "km"}]}, "modes.0.distance"),
    ({"modes": [{"id": "mode-a", "name": "A", "distance": 1, "unit": "km", "per": "week"}]}, "modes.0.per"),
    ({"modes": [{"id": "mode-a", "name": "A", "distance": 1, "unit": "furlong"}]}, "modes.0.unit"),
    ({"modes": [{"id": "mode-a", "name": "A", "distance": 1, "unit": "km"}, {"id": "mode-a", "name": "B", "distance": 1, "unit": "km"}]}, "modes"),
    ({"modes": "no"}, "modes"),
    ({"units": ["no"]}, "units"),
])
def test_bad_travel_is_refused_with_field_errors_and_nothing_is_saved(client, world, body, field):
    assert field in errors(client.put(api(world, TRAVEL_URL), json=body))
    assert not paths.map_travel_file(world["id"]).exists()


def test_a_mode_may_use_a_built_in_unit_without_the_file_listing_it(client, world):
    for unit in ("km", "mi", "m", "ft"):
        assert client.put(api(world, TRAVEL_URL), json={"modes": [{"id": "mode-a", "name": "A", "distance": 1, "unit": unit}]}).status_code == 200


def test_travel_limits(client, world):
    units = [{"id": f"unit-{n}", "name": "A", "km": 1} for n in range(51)]
    assert "units" in errors(client.put(api(world, TRAVEL_URL), json={"units": units}))
    assert client.put(api(world, TRAVEL_URL), json={"units": units[:50]}).status_code == 200
    modes = [{"id": f"mode-{n}", "name": "A", "distance": 1, "unit": "km"} for n in range(101)]
    assert "modes" in errors(client.put(api(world, TRAVEL_URL), json={"modes": modes}))
    assert client.put(api(world, TRAVEL_URL), json={"modes": modes[:100]}).status_code == 200


# --- restore rules for the new files ---

ICONS_FILE = json.dumps({"icons": [{"id": "icon-a", "name": "Icon 01", "file": "0123456789ab.png", "width": 16, "height": 16}]}).encode()
TRAVEL_FILE = json.dumps({"units": [{"id": "unit-a", "name": "Unit A", "km": 2}],
                          "modes": [{"id": "mode-a", "name": "Mode A", "distance": 3, "unit": "unit-a", "per": "day"}]}).encode()


def test_restore_accepts_valid_pin_icon_and_travel_files_and_refuses_invalid_ones():
    restore._check_file("map_library/pin_icons.json", ICONS_FILE)
    restore._check_file("map_library/travel.json", TRAVEL_FILE)
    bad_icons = (b"not json",
                 json.dumps({"icons": [{"id": "icon-a", "name": "Icon 01", "file": "x.exe", "width": 5, "height": 5}]}).encode(),
                 json.dumps({"icons": [{"id": "icon-a", "name": "Icon 01", "file": "0123456789ab.png", "width": 33, "height": 5}]}).encode(),
                 json.dumps({"icons": [{"id": "star", "name": "Icon 01", "file": "0123456789ab.png", "width": 5, "height": 5}]}).encode())
    for bad in bad_icons:
        with pytest.raises(ValueError):
            restore._check_file("map_library/pin_icons.json", bad)
    bad_travel = (b"not json", b"[]",
                  json.dumps({"units": [{"id": "km", "name": "A", "km": 1}]}).encode(),
                  json.dumps({"modes": [{"id": "mode-a", "name": "A", "distance": 1, "unit": "nothing"}]}).encode(),
                  json.dumps({"units": [{"id": "unit-a", "name": "A", "km": -1}]}).encode())
    for bad in bad_travel:
        with pytest.raises(ValueError):
            restore._check_file("map_library/travel.json", bad)


def test_restore_accepts_a_pin_icon_picture_name_and_refuses_others():
    restore._check_file("map_library/pin_icons/0123456789ab.png", b"anything")
    for rel in ("map_library/pin_icons/evil.exe", "map_library/pin_icons/../x.png", "map_library/pin_icon/0123456789ab.png"):
        with pytest.raises(Exception):
            restore._check_file(rel, b"anything")
