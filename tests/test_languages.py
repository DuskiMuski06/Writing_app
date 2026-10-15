"""Languages: creation (one multipart request), settings through the document
PATCH, the icon, and deletion with everything it owns. Placeholder strings only."""

from conftest import build_font, build_png

from app.storage import paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def create(client, world, name="Testlang", script="vellum", files=None, **form):
    return client.post(api(world, "/languages"), data={"name": name, "script": script, **form}, files=files or {})


def test_create_seeds_both_letter_maps_and_lists_in_the_sidebar(client, world):
    response = create(client, world)
    assert response.status_code == 201, response.text
    doc = response.json()
    assert doc["kind"] == "language" and doc["title"] == "Testlang"
    data = doc["data"]
    assert data["script"] == "vellum" and data["detect"] is False and data["fused_pairs"] == []
    assert data["letter_maps"]["glyph"][:2] == [{"seq": "a", "slot": 0}, {"seq": "b", "slot": 1}]
    assert len(data["letter_maps"]["glyph"]) == 26 and data["letter_maps"]["glyph"][-1] == {"seq": "z", "slot": 25}
    assert data["letter_maps"]["font"][:2] == [{"seq": "a", "out": "a"}, {"seq": "b", "out": "b"}]
    assert data["icon"] is None and data["font"] is None

    summary = next(d for d in client.get(api(world, "/documents")).json() if d["kind"] == "language")
    assert summary == {**summary, "id": doc["id"], "title": "Testlang", "thumb": "", "word_count": 0}


def test_create_reports_every_problem_and_writes_nothing(client, world, data_dir):
    response = create(client, world, name=" ", script="klingon", folder_id="nope",
                      files={"icon": ("x.png", b"not a picture", "image/png"), "font": ("x.ttf", b"nope", "font/ttf")})
    assert response.status_code == 422
    errors = response.json()["detail"]["errors"]
    assert set(errors) == {"name", "script", "folder_id", "icon", "font"}
    assert not (data_dir / world["id"] / "languages").exists()
    assert not [d for d in client.get(api(world, "/documents")).json() if d["kind"] == "language"]

    # "font" as the script needs a font file.
    assert create(client, world, script="font").json()["detail"]["errors"] == {"script": "Choose a font file to upload."}


def test_create_with_icon_and_font(client, world):
    response = create(client, world, script="font", files={
        "icon": ("cover.png", build_png(), "image/png"),
        "font": ("Mine.woff2", build_font(flavor="woff2"), "font/woff2"),
    })
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["script"] == "font"
    assert data["icon"]["original_name"] == "cover.png" and data["icon"]["thumb_file"].endswith(".thumb.webp")
    assert data["font"]["format"] == "woff2" and data["font"]["original_name"] == "Mine.woff2"
    assert data["font"]["family_name"] == "Placeholder" and data["font"]["char_count"] == 4

    lang = response.json()["id"]
    thumb = client.get(f"/worlds/{world['id']}/languages/{lang}/files/{data['icon']['thumb_file']}")
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"
    summary = next(d for d in client.get(api(world, "/documents")).json() if d["kind"] == "language")
    assert summary["thumb"].endswith(data["icon"]["thumb_file"])


def test_settings_change_through_the_document_patch(client, world):
    lang = create(client, world).json()
    url = api(world, f"/documents/{lang['id']}")
    maps = {"glyph": [{"seq": "TH", "slot": 26}, {"seq": "a", "slot": 0}], "font": [{"seq": "ng", "out": ""}]}
    changed = client.patch(url, json={"base_revision": lang["revision"], "data": {
        "script": "dune", "letter_maps": maps, "fused_pairs": [[19, 7], [0, 0]], "detect": True}})
    assert changed.status_code == 200, changed.text
    data = changed.json()["data"]
    assert data["script"] == "dune" and data["detect"] is True
    assert data["letter_maps"]["glyph"][0] == {"seq": "th", "slot": 26}  # stored lower-case
    assert data["fused_pairs"] == [[19, 7], [0, 0]]

    # Switching to Latin letters only keeps both maps and the pairs.
    kept = client.patch(url, json={"data": {"script": "none"}}).json()["data"]
    assert kept["letter_maps"] == data["letter_maps"] and kept["fused_pairs"] == data["fused_pairs"]

    # A stale revision is refused with the current copy.
    stale = client.patch(url, json={"base_revision": lang["revision"], "data": {"detect": False}})
    assert stale.status_code == 409 and stale.json()["detail"]["document"]["data"]["script"] == "none"


def test_letter_map_and_pair_validation(client, world):
    lang = create(client, world).json()
    url = api(world, f"/documents/{lang['id']}")

    def errors(data):
        response = client.patch(url, json={"data": data})
        assert response.status_code == 422, response.text
        return response.json()["detail"]["errors"]

    glyph = [{"seq": "a", "slot": 0}, {"seq": "A", "slot": 1}, {"seq": "abcde", "slot": 2}, {"seq": "", "slot": 3},
             {"seq": "a b", "slot": 4}, {"seq": "q", "slot": 30}, {"seq": "r", "slot": -1}]
    found = errors({"letter_maps": {"glyph": glyph}})
    assert set(found) == {f"data.letter_maps.glyph.{i}.seq" for i in (1, 2, 3, 4)} | {
        "data.letter_maps.glyph.5.slot", "data.letter_maps.glyph.6.slot"}
    assert "already in the map" in found["data.letter_maps.glyph.1.seq"]  # duplicates ignore case

    found = errors({"letter_maps": {"font": [{"seq": "a", "out": ""}, {"seq": "b", "out": "x" * 17}, {"seq": "c", "out": "\x07"}]}})
    assert set(found) == {f"data.letter_maps.font.{i}.out" for i in range(3)}
    assert errors({"letter_maps": {"glyph": [{"seq": "a", "slot": "3"}]}})  # strict types
    assert errors({"letter_maps": {"glyph": [{"seq": "a", "slot": True}]}})
    assert errors({"letter_maps": {"glyph": [{"seq": f"{i}", "slot": 0} for i in range(201)]}}) == {
        "data.letter_maps.glyph": "A letter map can have at most 200 rows."}

    found = errors({"fused_pairs": [[1, 2], [1, 2], [0, 30], [3, True]]})
    assert "data.fused_pairs.3.1" in found
    found = errors({"fused_pairs": [[1, 2], [1, 2], [0, 30]]})
    assert set(found) == {"data.fused_pairs.1", "data.fused_pairs.2"}
    assert errors({"fused_pairs": [[0, 1]] * 101}) == {"data.fused_pairs": "At most 100 fused pairs."}

    assert errors({"script": "klingon"}) == {"data.script": "Unknown script."}
    assert errors({"script": "font"}) == {"data.script": "Upload a font first."}
    # File references only change through the upload endpoints.
    assert set(errors({"icon": {"id": "x", "file": "../../evil.png", "thumb_file": "x"}})) == {"data.icon"}
    assert set(errors({"font": None})) == {"data.font"}


def test_icon_replace_and_remove(client, world, data_dir):
    lang = create(client, world).json()
    base = api(world, f"/languages/{lang['id']}/icon")
    first = client.post(base, files={"file": ("a.png", build_png(), "image/png")}).json()["data"]["icon"]
    files = data_dir / world["id"] / "languages" / lang["id"] / "files"
    assert (files / first["file"]).is_file() and (files / first["thumb_file"]).is_file()

    second = client.post(base, files={"file": ("b.png", build_png(60), "image/png")}).json()["data"]["icon"]
    assert second["id"] != first["id"] and second["width"] == 60
    assert not (files / first["file"]).exists() and not (files / first["thumb_file"]).exists()
    old_url = f"/worlds/{world['id']}/languages/{lang['id']}/files/{first['file']}"
    assert client.get(old_url).status_code == 404

    bad = client.post(base, files={"file": ("c.png", b"nope", "image/png")})
    assert bad.status_code == 422 and set(bad.json()["detail"]["errors"]) == {"icon"}
    assert client.get(api(world, f"/documents/{lang['id']}")).json()["data"]["icon"]["id"] == second["id"]

    removed = client.delete(base).json()["data"]
    assert removed["icon"] is None and not any(files.iterdir())


def test_files_are_served_only_by_generated_name(client, world):
    lang = create(client, world).json()
    for name in ("..%2Fworld.json", "cover.png", "abc.exe", "0123456789ab.png"):
        assert client.get(f"/worlds/{world['id']}/languages/{lang['id']}/files/{name}").status_code in (400, 404)


def test_languages_cannot_be_duplicated(client, world):
    lang = create(client, world).json()
    response = client.post(api(world, f"/documents/{lang['id']}/duplicate"))
    assert response.status_code == 422


def test_delete_language_takes_its_words_files_and_links_in(client, world, data_dir):
    keep = create(client, world, name="Keeplang").json()
    gone = create(client, world, name="Gonelang", script="font",
                  files={"font": ("f.ttf", build_font(), "font/ttf"), "icon": ("i.png", build_png(), "image/png")}).json()

    def word(lang, spelling):
        return client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": spelling}).json()["word"]

    kept, other = word(keep, "zub"), word(keep, "zubzub")
    doomed = word(gone, "plok")
    for target in (doomed["id"], other["id"]):
        client.post(api(world, f"/languages/{keep['id']}/words/{kept['id']}/relations"),
                    json={"type": "related_to", "target_word_id": target})
    client.post(api(world, f"/languages/{gone['id']}/words/{doomed['id']}/relations"),
                json={"type": "derived_from", "target_word_id": kept["id"]})

    assert client.delete(api(world, f"/documents/{gone['id']}")).status_code == 200  # moved to the trash (B3)
    assert not (data_dir / world["id"] / "languages" / gone["id"]).exists()
    assert not (data_dir / world["id"] / "documents" / f"{gone['id']}.json").exists()
    left = client.get(api(world, f"/languages/{keep['id']}/words/{kept['id']}")).json()
    assert left["word"]["relations"] == [{"type": "related_to", "target_word_id": other["id"]}]
    assert left["incoming"] == []  # the deleted word's "derived from" went with it
    assert sorted(w["spelling"] for w in client.get(api(world, "/words")).json()) == ["zub", "zubzub"]
    assert client.get(api(world, f"/languages/{gone['id']}/words")).status_code == 404


def test_a_language_deleted_part_way_no_longer_counts(client, world):
    lang = create(client, world).json()
    client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "zub"})
    # As if the app stopped right after removing the document.
    paths.document_file(world["id"], lang["id"]).unlink()
    assert client.get(api(world, "/words")).json() == []
