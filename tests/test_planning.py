"""The planning layouts (§24): the "partner of" relation type for new worlds only,
the saved tree's new optional keys, the World dates the family layout orders
siblings by, and the layouts themselves under Node (tests/js/familylayout_test.mjs,
tests/js/hierarchylayout_test.mjs)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import migrations

SCRIPTS = Path(__file__).resolve().parent / "js"


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def run_node(script):
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    out = subprocess.run(["node", str(SCRIPTS / script)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr or out.stdout


def test_family_layout():
    run_node("familylayout_test.mjs")


def test_hierarchy_layout():
    run_node("hierarchylayout_test.mjs")


def test_new_worlds_have_partner_of_and_existing_worlds_are_left_alone(client, world, data_dir):
    types = client.get(api(world, "/relation-types")).json()
    partner = next(t for t in types if t["id"] == "partner-of")
    assert partner == {"id": "partner-of", "label": "partner of", "inverse": "", "symmetric": True}
    # A world that already has its relation types keeps them as they are: no
    # migration adds the new type (the family layout offers it instead).
    old = data_dir / "w-old"
    old.joinpath("cards").mkdir(parents=True)
    kept = [{"id": "parent-of", "label": "parent of", "inverse": "child of", "symmetric": False}]
    (old / "world.json").write_text(json.dumps({"id": "w-old", "name": "Old", "card_types": [], "relation_types": kept,
                                               "calendar": {"eras": [{"id": "year", "name": "Year"}], "months": []},
                                               "style": "classic", "templates": []}), encoding="utf-8")
    migrations.migrate()
    assert json.loads((old / "world.json").read_text(encoding="utf-8"))["relation_types"] == kept
    assert [t["id"] for t in client.get("/api/worlds/w-old/relation-types").json()] == ["parent-of"]


def test_tree_documents_take_the_planning_keys_and_old_ones_read_as_before(client, world):
    url = api(world, "/documents")
    old = client.post(url, json={"kind": "tree", "title": "Old", "data": {"mode": "tree", "focus": "x", "depth": 3}}).json()
    assert old["data"]["family_up"] == 2 and old["data"]["family_down"] == 2 and old["data"]["family_parent"] == ""
    assert old["data"]["outline_of"] == "" and old["data"]["depth"] == 3
    assert (old["data"]["hierarchy_relation"], old["data"]["hierarchy_flip"], old["data"]["hierarchy_collapsed"]) == ("", False, [])
    made = client.post(url, json={"kind": "tree", "title": "Family", "data": {
        "mode": "family", "focus": "x", "family_parent": "mother-of", "family_partner": "wed-to",
        "family_up": 6, "family_down": 1, "outline_of": "family"}})
    assert made.status_code == 201, made.text
    data = made.json()["data"]
    assert (data["mode"], data["family_parent"], data["family_partner"], data["family_up"], data["family_down"], data["outline_of"]) \
        == ("family", "mother-of", "wed-to", 6, 1, "family")
    for bad in ({"family_up": 7}, {"family_down": 0}, {"mode": "pedigree"}, {"outline_of": "graph"}):
        response = client.patch(f"{url}/{made.json()['id']}", json={"data": bad})
        assert response.status_code == 422, bad
    org = client.patch(f"{url}/{made.json()['id']}", json={"data": {
        "mode": "hierarchy", "hierarchy_relation": "located-in", "hierarchy_flip": True, "hierarchy_collapsed": ["a", "b"],
        "outline_of": "hierarchy"}}).json()["data"]
    assert (org["mode"], org["hierarchy_relation"], org["hierarchy_flip"], org["hierarchy_collapsed"], org["outline_of"])         == ("hierarchy", "located-in", True, ["a", "b"], "hierarchy")
    assert client.patch(f"{url}/{made.json()['id']}", json={"data": {"hierarchy_collapsed": "a"}}).status_code == 422


def test_relations_can_carry_each_cards_first_world_date(client, world):
    born = client.post(api(world, "/card-types"), json={
        "name": "Person", "fields": [{"label": "Born", "kind": "world_date"}, {"label": "Died", "kind": "world_date"}]}).json()
    keys = [f["key"] for f in born["fields"]]
    ids = {}
    for title, fields in (("Ada", {keys[0]: {"era": "year", "year": 40}, keys[1]: {"era": "year", "year": 90}}),
                          ("Bea", {keys[1]: {"era": "year", "year": 12}}),   # no Born: the first date it has
                          ("Cy", {})):
        ids[title] = client.post(api(world, "/cards"), json={"type": born["id"], "title": title, "fields": fields}).json()["id"]
    assert "dates" not in client.get(api(world, "/relations")).json()
    dates = client.get(api(world, "/relations?dates=1")).json()["dates"]
    assert dates == {ids["Ada"]: 39.0, ids["Bea"]: 11.0}
