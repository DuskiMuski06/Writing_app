def folders_url(world):
    return f"/api/worlds/{world['id']}/folders"


def test_folder_lifecycle_moves_cards_back_on_delete(client, world):
    folder = client.post(folders_url(world), json={"name": "  Great   Houses "}).json()
    assert folder["name"] == "Great Houses" and folder["id"]
    card = client.post(f"/api/worlds/{world['id']}/cards", json={"type": "faction", "title": "Ksum"}).json()
    card_url = f"/api/worlds/{world['id']}/cards/{card['id']}"

    moved = client.patch(card_url, json={"folder_id": folder["id"]})
    assert moved.status_code == 200 and moved.json()["folder_id"] == folder["id"]
    assert client.patch(card_url, json={"folder_id": "nope"}).status_code == 422

    renamed = client.patch(f"{folders_url(world)}/{folder['id']}", json={"name": "Houses"})
    assert renamed.json()["name"] == "Houses"
    assert client.patch(f"{folders_url(world)}/{folder['id']}", json={"name": "  "}).status_code == 422
    assert client.get(f"/api/worlds/{world['id']}/workspace").json()["folders"] == [{"id": folder["id"], "name": "Houses"}]

    deleted = client.delete(f"{folders_url(world)}/{folder['id']}")
    assert deleted.json() == {"moved": [card["id"]]}
    assert client.get(card_url).json()["card"]["folder_id"] == ""  # the card survives, unfiled
    assert client.get(f"/api/worlds/{world['id']}").json()["folders"] == []
    assert client.delete(f"{folders_url(world)}/{folder['id']}").status_code == 404
