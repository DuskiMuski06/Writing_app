import json

from app import migrations
from app.schema_upgrade import DEFAULT_RELATION_TYPES


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def new_card(client, world, title, type_="character", **extra):
    response = client.post(api(world, "/cards"), json={"type": type_, "title": title, **extra})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def link(client, world, source, target, relation):
    response = client.post(api(world, f"/cards/{source}/links"), json={"target_card_id": target, "relation": relation})
    assert response.status_code == 200, response.text
    return response.json()["links"]


def edges(client, world):
    graph = client.get(api(world, "/relations")).json()
    return {(e["type"], e["source"], e["target"], e["origin"]) for e in graph["edges"]}, graph


def test_new_world_has_default_relation_types(client, world):
    types = client.get(api(world, "/relation-types")).json()
    assert [t["id"] for t in types] == [t["id"] for t in DEFAULT_RELATION_TYPES]
    workspace = client.get(api(world, "/workspace")).json()
    assert workspace["relation_types"] == types


def test_one_way_relation_points_from_the_card_that_holds_it(client, world):
    varn = new_card(client, world, "Varn", "place")
    kalud = new_card(client, world, "Kalud", "place")
    link(client, world, varn, kalud, "located-in")
    found, _ = edges(client, world)
    assert found == {("located-in", varn, kalud, "link")}


def test_inverse_reading_is_the_same_relationship(client, world):
    parent = new_card(client, world, "Mother")
    child = new_card(client, world, "Daughter")
    link(client, world, child, parent, "child-of")  # stored on the child, read backwards
    found, _ = edges(client, world)
    assert found == {("parent-of", parent, child, "link")}
    # Saying it again from the other end stores nothing new.
    assert link(client, world, parent, child, "parent-of") == []
    assert link(client, world, parent, child, "Parent of") == []


def test_symmetric_relation_is_stored_once(client, world):
    a = new_card(client, world, "Ada")
    b = new_card(client, world, "Bea")
    assert len(link(client, world, a, b, "ally-of")) == 1
    assert link(client, world, b, a, "ally of") == []
    found, _ = edges(client, world)
    assert found == {("ally-of", min(a, b), max(a, b), "link")}


def test_card_reference_fields_are_relations_and_links_win_duplicates(client, world):
    kalud = new_card(client, world, "Kalud", "place")
    varn = new_card(client, world, "Varn", "place", fields={"within": kalud})
    guild = new_card(client, world, "Guild", "faction")
    ada = new_card(client, world, "Ada", fields={"faction": guild})
    found, graph = edges(client, world)
    # "Located in" names the located-in type, so the field edge uses it.
    assert ("located-in", varn, kalud, "field") in found
    assert ("faction", ada, guild, "field") in found
    faction = next(t for t in graph["relation_types"] if t["id"] == "faction")
    assert faction["registered"] is False and faction["label"] == "Faction"

    link(client, world, varn, kalud, "located-in")
    found, _ = edges(client, world)
    assert ("located-in", varn, kalud, "link") in found
    assert ("located-in", varn, kalud, "field") not in found


def test_one_off_relation_reads_as_written(client, world):
    a = new_card(client, world, "Ada")
    b = new_card(client, world, "Bea")
    link(client, world, a, b, "sworn to")
    found, graph = edges(client, world)
    assert found == {("sworn-to", a, b, "link")}
    custom = next(t for t in graph["relation_types"] if t["id"] == "sworn-to")
    assert custom == {"id": "sworn-to", "label": "sworn to", "inverse": "", "symmetric": False, "registered": False}


def test_deleted_card_leaves_no_edges(client, world):
    a = new_card(client, world, "Ada")
    b = new_card(client, world, "Bea")
    link(client, world, a, b, "owns")
    client.delete(api(world, f"/cards/{b}"))
    assert edges(client, world)[0] == set()


def test_relation_types_are_validated_and_keep_their_ids(client, world):
    url = api(world, "/relation-types")
    types = client.get(url).json()
    located = next(t for t in types if t["id"] == "located-in")
    located["label"] = "found in"  # renaming keeps the id, so existing links still match
    types.append({"label": "Sworn to", "inverse": "sworn by"})
    types.append({"label": "Rival of", "inverse": "should vanish", "symmetric": True})
    saved = client.put(url, json=types)
    assert saved.status_code == 200, saved.text
    by_id = {t["id"]: t for t in saved.json()}
    assert by_id["located-in"]["label"] == "found in"
    assert by_id["sworn-to"]["inverse"] == "sworn by"
    assert by_id["rival-of"]["inverse"] == ""

    clash = client.put(url, json=saved.json() + [{"label": "Contains"}])
    assert clash.status_code == 422
    assert list(clash.json()["detail"]["errors"]) == [f"relation_types.{len(saved.json())}.label"]
    blank = client.put(url, json=[{"label": "  "}])
    assert blank.status_code == 422 and "relation_types.0.label" in blank.json()["detail"]["errors"]
    same = client.put(url, json=[{"label": "Twin of", "inverse": "twin of"}])
    assert "relation_types.0.inverse" in same.json()["detail"]["errors"]

    assert client.put(url, json=[]).json() == []  # an emptied list stays empty
    assert client.get(url).json() == []


def test_migration_seeds_relation_types_once(data_dir):
    world_dir = data_dir / "w-1"
    world_dir.joinpath("cards").mkdir(parents=True)
    (world_dir / "world.json").write_text(json.dumps({"id": "w-1", "name": "W", "card_types": []}), encoding="utf-8")
    assert len(migrations.migrate()) == 1
    world = json.loads((world_dir / "world.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in world["relation_types"]] == [t["id"] for t in DEFAULT_RELATION_TYPES]
    assert migrations.migrate() == []


def test_links_store_the_type_id_or_inverse_slug(client, world):
    a = new_card(client, world, "Ada")
    b = new_card(client, world, "Bea")
    c = new_card(client, world, "Cy")
    assert link(client, world, a, b, "Located In")[-1]["relation"] == "located-in"
    assert link(client, world, a, c, "Child of")[-1]["relation"] == "child-of"
    assert link(client, world, b, c, "  sworn   to ")[-1]["relation"] == "sworn to"


def test_backlinks_say_whether_they_come_from_a_field(client, world):
    kalud = new_card(client, world, "Kalud", "place")
    varn = new_card(client, world, "Varn", "place", fields={"within": kalud})
    ada = new_card(client, world, "Ada")
    link(client, world, ada, kalud, "located-in")
    backlinks = client.get(api(world, f"/cards/{kalud}")).json()["backlinks"]
    assert {(b["card_id"], b["relation"], b["origin"]) for b in backlinks} == {
        (varn, "Located in", "field"), (ada, "located-in", "link"),
    }


def test_relation_types_page_saves_and_rerenders_errors(client, world):
    page = f"/worlds/{world['id']}/relation-types"
    assert "located in" in client.get(page).text
    form = {
        "rows": ["a", "b"],
        "rel-a-id": "located-in", "rel-a-label": "found in", "rel-a-inverse": "holds",
        "rel-b-id": "", "rel-b-label": "Sworn to", "rel-b-inverse": "", "rel-b-symmetric": "on",
    }
    saved = client.post(page, data=form, follow_redirects=False)
    assert saved.status_code == 303 and saved.headers["location"].endswith("?saved=relations#relation-types")
    types = client.get(api(world, "/relation-types")).json()
    assert [(t["id"], t["label"], t["inverse"], t["symmetric"]) for t in types] == [
        ("located-in", "found in", "holds", False), ("sworn-to", "Sworn to", "", True),
    ]
    listing = client.get(f"/worlds/{world['id']}/types?saved=relations").text
    assert "found in" in listing and "BroadcastChannel" in listing

    clash = client.post(page, data={"rows": ["a", "b"], "rel-a-label": "Rules", "rel-b-label": "rules"})
    assert clash.status_code == 422 and "already used" in clash.text and 'value="rules"' in clash.text


def test_a_card_in_a_card_refs_list_is_linked_like_a_card_ref_target(client, world):
    holder = new_card(client, world, "Holder")
    a = new_card(client, world, "Zub")
    b = new_card(client, world, "Plok")
    response = client.patch(api(world, f"/cards/{holder}"), json={"custom_properties": [
        {"id": "p1", "label": "Vend", "kind": "card_refs", "value": [a, b]}]})
    assert response.status_code == 200, response.text
    graph = client.get(api(world, "/relations")).json()
    fields = {(e["owner"], e["source"], e["target"], e["origin"]) for e in graph["edges"]}
    assert fields == {(holder, holder, a, "field"), (holder, holder, b, "field")}
    back = client.get(api(world, f"/cards/{a}")).json()["backlinks"]
    assert {(x["card_id"], x["relation"], x["origin"]) for x in back} == {(holder, "Vend", "field")}
