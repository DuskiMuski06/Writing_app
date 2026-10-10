"""F1: tag rules (app/tags.py), tags on cards, the tag manager endpoints."""
from unittest import mock

from app import tags
from app.storage import cards as card_store


def make(client, world, title, tag_list):
    response = client.post(f"/api/worlds/{world['id']}/cards", json={"type": "character", "title": title, "tags": tag_list})
    assert response.status_code == 201, response.text
    return response.json()


def seed(client, world, title, tag_list):
    """A card whose tags are stored exactly as given, as older data might be
    (the API would clean them and adopt the world's spelling)."""
    card = make(client, world, title, [])
    stored = card_store.get_card(world["id"], card["id"])
    stored.tags = list(tag_list)
    return card_store.save_card(world["id"], stored).model_dump(mode="json")


def patch(client, world, card, **changes):
    return client.patch(f"/api/worlds/{world['id']}/cards/{card['id']}", json=changes)


def test_clean_and_fold():
    assert tags.clean_tag("  #Old   Kingdom ") == "Old Kingdom"
    assert tags.clean_tag("# spaced") == "spaced"
    assert tags.clean_tag("##two") == "#two"  # only one leading # goes
    assert tags.fold("Mágic") == tags.fold("MAGIC") == "magic"
    assert tags.fold("Ærø") == "ærø"  # no decomposition: letters stay
    assert tags.clean_tag("Cafe\u0301") == "Café"  # stored NFC


def test_groups_put_variants_together_most_used_first():
    groups = tags.groups([["Magic", "lore"], ["magic"], ["Magic"], ["Mágic", "Magic"]])
    assert [g["key"] for g in groups] == ["magic", "lore"]
    magic = groups[0]
    assert magic["tag"] == "Magic" and magic["count"] == 4
    assert magic["spellings"] == [{"tag": "Magic", "count": 3}, {"tag": "Mágic", "count": 1}, {"tag": "magic", "count": 1}]


def test_new_tags_are_cleaned_deduplicated_and_adopt_the_world_spelling(client, world):
    make(client, world, "A", ["Magic"])
    make(client, world, "B", ["Magic", "Sea"])
    card = make(client, world, "C", ["#magic", "  sea  ", "MAGIC", "New  one"])
    assert card["tags"] == ["Magic", "Sea", "New one"]
    response = patch(client, world, card, tags=["New one", "mágic", "x" * 41])
    assert response.status_code == 422 and "40" in response.json()["detail"]["errors"]["tags"]
    assert patch(client, world, card, tags=["New one", "#" + "x" * 40]).json()["tags"] == ["New one", "x" * 40]


def test_stored_spellings_are_never_rewritten(client, world, data_dir):
    card = make(client, world, "Legacy", ["Placeholder"])
    # Old data with variants on one card, and a tag too long for today's rule.
    stored = card_store.get_card(world["id"], card["id"])
    stored.tags = ["Lore", "lore", "y" * 50]
    card_store.save_card(world["id"], stored)
    response = patch(client, world, card, tags=["Lore", "lore", "y" * 50, "LORE", "extra"])
    assert response.status_code == 200, response.text
    assert response.json()["tags"] == ["Lore", "lore", "y" * 50, "extra"]


def test_world_spellings_are_read_only_when_a_new_tag_appears(client, world):
    card = make(client, world, "A", ["One"])
    with mock.patch.object(card_store, "known_tags", wraps=card_store.known_tags) as spy:
        assert patch(client, world, card, tags=[]).status_code == 200
        assert patch(client, world, card, title="Renamed").status_code == 200
        assert spy.call_count == 0
        patch(client, world, card, tags=["Two"])
        assert spy.call_count == 1


def test_summaries_carry_tags_and_list_filter_folds(client, world):
    make(client, world, "A", ["Mágic"])
    summaries = client.get(f"/api/worlds/{world['id']}/documents").json()
    assert next(d for d in summaries if d["title"] == "A")["tags"] == ["Mágic"]
    found = client.get(f"/api/worlds/{world['id']}/cards", params={"tag": "MAGIC"}).json()
    assert [c["title"] for c in found] == ["A"]


def test_tag_list_endpoint(client, world):
    make(client, world, "A", ["Magic"])
    seed(client, world, "B", ["magic", "Sea"])
    data = client.get(f"/api/worlds/{world['id']}/tags").json()["tags"]
    assert [(g["tag"], g["count"]) for g in data] == [("Magic", 2), ("Sea", 1)]
    assert len(data[0]["spellings"]) == 2


def test_rename_merge_delete_and_tidy(client, world):
    w = world["id"]
    a = make(client, world, "A", ["Magic", "Sea"])
    b = seed(client, world, "B", ["magic"])
    c = seed(client, world, "C", ["Mágic", "Lore"])

    # Tidy: every variant to the most-used spelling.
    result = client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"magic": "Magic", "Mágic": "Magic"}}).json()
    assert sorted(card["title"] for card in result["changed"]) == ["B", "C"] and result["skipped"] == []
    assert card_store.get_card(w, c["id"]).tags == ["Magic", "Lore"]

    # Merge Lore into Magic: C already has Magic, so it ends with one.
    client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"Lore": "Magic"}})
    assert card_store.get_card(w, c["id"]).tags == ["Magic"]

    # Rename keeps the position; delete removes.
    client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"Magic": "Arcana"}})
    assert card_store.get_card(w, a["id"]).tags == ["Arcana", "Sea"]
    client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"Sea": None}})
    assert card_store.get_card(w, a["id"]).tags == ["Arcana"]
    assert card_store.get_card(w, b["id"]).tags == ["Arcana"]
    assert card_store.get_card(w, a["id"]).revision > a["revision"]


def test_apply_refuses_bad_requests(client, world):
    w = world["id"]
    assert client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {}}).status_code == 422
    assert client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"a": "  "}}).status_code == 422
    assert client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"a": "z" * 41}}).status_code == 422


def test_a_failing_card_is_skipped_and_a_rerun_finishes(client, world):
    w = world["id"]
    make(client, world, "A", ["Old"])
    bad = make(client, world, "B", ["Old"])
    real_save = card_store.save_card

    def flaky(world_id, card, bump=True):
        if card.id == bad["id"]:
            raise OSError("disk full")
        return real_save(world_id, card, bump)

    with mock.patch.object(card_store, "save_card", flaky):
        result = client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"Old": "New"}}).json()
    assert [card["title"] for card in result["changed"]] == ["A"]
    assert result["skipped"] == [{"card_id": bad["id"], "title": "B", "error": "disk full"}]
    assert card_store.get_card(w, bad["id"]).tags == ["Old"]

    again = client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"Old": "New"}}).json()
    assert [card["title"] for card in again["changed"]] == ["B"]
    assert card_store.get_card(w, bad["id"]).tags == ["New"]


def test_each_card_is_reread_under_its_lock(client, world):
    """An edit saved between the scan and the write isn't lost."""
    w = world["id"]
    card = make(client, world, "A", ["Old"])
    real_get = card_store.get_card
    calls = {"n": 0}

    def get_then_edit(world_id, card_id):
        calls["n"] += 1
        fresh = real_get(world_id, card_id)
        if calls["n"] == 1:  # the locked re-read: simulate a save that landed just before
            fresh.title = "Edited meanwhile"
        return fresh

    with mock.patch.object(card_store, "get_card", get_then_edit):
        client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"Old": "New"}})
    saved = card_store.get_card(w, card["id"])
    assert saved.tags == ["New"] and saved.title == "Edited meanwhile"


def test_undo_restores_only_untouched_cards(client, world):
    w = world["id"]
    a = make(client, world, "A", ["Old", "Keep"])
    b = make(client, world, "B", ["Old"])
    result = client.post(f"/api/worlds/{w}/tags/apply", json={"changes": {"Old": None}}).json()
    assert len(result["undo"]) == 2
    patch(client, world, b, tags=["Changed"])  # B moved on since
    undone = client.post(f"/api/worlds/{w}/tags/undo", json={"undo": result["undo"]}).json()
    assert [card["title"] for card in undone["changed"]] == ["A"]
    assert undone["skipped"][0]["card_id"] == b["id"]
    assert card_store.get_card(w, a["id"]).tags == ["Old", "Keep"]
    assert card_store.get_card(w, b["id"]).tags == ["Changed"]
    assert client.post(f"/api/worlds/{w}/tags/undo", json={"undo": [{"card_id": 3}]}).status_code == 422
