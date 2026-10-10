"""F6: the relations graph's data. GET /relations (now from the card snapshot, with
an optional mentions layer) and saved trees' settings. Placeholder strings only."""
import json

from app import relations
from app.storage import cards as card_store
from app.storage import paths, worlds


def make(client, world, title, type_="character", **extra):
    made = client.post(f"/api/worlds/{world['id']}/cards", json={"type": type_, "title": title}).json()
    if extra:
        made = client.patch(f"/api/worlds/{world['id']}/cards/{made['id']}", json=extra).json()
    return made


def test_relations_payload_is_unchanged_without_the_mentions_layer(client, world):
    w = world["id"]
    a = make(client, world, "Varn", "place")
    b = make(client, world, "Ada")
    client.post(f"/api/worlds/{w}/cards/{b['id']}/links", json={"target_card_id": a["id"], "relation": "located-in"})
    client.patch(f"/api/worlds/{w}/cards/{b['id']}", json={"fields": {"home": a["id"]}})
    got = client.get(f"/api/worlds/{w}/relations").json()
    expected = json.loads(json.dumps(relations.graph(worlds.get_world(w), card_store.all_cards(w))))
    assert got == expected and "mentions" not in got
    assert len(got["edges"]) >= 1


def test_mentions_layer_counts_text_and_tags_apart(client, world):
    w = world["id"]
    varn = make(client, world, "Varn", "place")
    holder = make(client, world, "Holder", sections=[{"heading": "", "body": "Varn, Varn and Varn."}])
    stored = card_store.get_card(w, holder["id"])
    stored.tags = ["varn"]
    card_store.save_card(w, stored)
    other = make(client, world, "Other", sections=[{"heading": "", "body": "Holder knows Varn."}])
    got = client.get(f"/api/worlds/{w}/relations", params={"mentions": 1}).json()
    pairs = {(m["source"], m["target"]): (m["text"], m["tag"]) for m in got["mentions"]}
    assert pairs[(holder["id"], varn["id"])] == (3, 1)
    assert pairs[(other["id"], varn["id"])] == (1, 0) and pairs[(other["id"], holder["id"])] == (1, 0)
    assert all(m["source"] != m["target"] for m in got["mentions"])


def test_an_old_saved_tree_reads_with_defaults_that_change_nothing(client, world, data_dir):
    """A tree saved before F6 has none of the new keys; reading it gives defaults
    under which it draws exactly as before (checked in Edge by f6_graph.py)."""
    w = world["id"]
    old = {"mode": "graph", "focus": "", "depth": 2, "hidden_relations": ["ally-of"], "hidden_types": ["item"],
           "fields": False, "view": {"x": 12, "y": -40, "k": 0.8}}
    doc_id = "old-tree-000001"
    path = paths.document_file(w, doc_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"id": doc_id, "kind": "tree", "title": "Old tree", "data": old, "revision": 3,
                                "schema_version": 1, "created_at": "2026-10-03T00:00:00+00:00",
                                "updated_at": "2026-10-03T00:00:00+00:00"}), encoding="utf-8")
    from app import doc_kinds
    # Served as stored; the model's defaults (what the client also assumes) fill the rest.
    assert client.get(f"/api/worlds/{w}/documents/{doc_id}").json()["data"] == old
    data = doc_kinds.clean_data("tree", old)
    assert {k: data[k] for k in old} == old
    assert data["size_by_degree"] is None and data["show_isolated"] is False and data["mentions"] is False
    assert data["group"] == "" and data["tags"] == [] and data["scope_filter"] == ""
    # And the file isn't rewritten by reading it.
    assert json.loads(path.read_text(encoding="utf-8"))["data"] == old


def test_new_tree_settings_save_and_validate(client, world):
    w = world["id"]
    doc = client.post(f"/api/worlds/{w}/documents", json={"kind": "tree", "title": "T"}).json()
    changes = {"size_by_degree": True, "show_isolated": True, "mentions": True, "group": "abc", "tags": ["Sea"], "scope_filter": "f1"}
    data = client.patch(f"/api/worlds/{w}/documents/{doc['id']}", json={"data": changes}).json()["data"]
    assert {k: data[k] for k in changes} == changes
    assert client.patch(f"/api/worlds/{w}/documents/{doc['id']}", json={"data": {"show_isolated": "maybe"}}).status_code == 422
