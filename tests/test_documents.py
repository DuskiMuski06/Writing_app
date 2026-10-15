def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def new_tree(client, world, **extra):
    response = client.post(api(world, "/documents"), json={"kind": "tree", "title": "Ksum family", **extra})
    assert response.status_code == 201, response.text
    return response.json()


def test_create_fills_defaults_and_lists_with_cards(client, world):
    doc = new_tree(client, world, data={"mode": "tree", "focus": "x-1", "nonsense": 1})
    assert doc["kind"] == "tree" and doc["revision"] == 1
    assert doc["data"]["mode"] == "tree" and doc["data"]["depth"] == 2 and "nonsense" not in doc["data"]
    client.post(api(world, "/cards"), json={"type": "character", "title": "Ada"})
    listed = client.get(api(world, "/documents")).json()
    assert [d["kind"] for d in listed] == ["card", "tree"]
    assert listed[1] == {"kind": "tree", "id": doc["id"], "title": "Ksum family", "folder_id": "", "updated_at": doc["updated_at"]}


def test_bad_kind_title_and_data_are_rejected(client, world):
    assert client.post(api(world, "/documents"), json={"kind": "spreadsheet", "title": "X"}).status_code == 422
    assert client.post(api(world, "/documents"), json={"kind": "tree", "title": "   "}).status_code == 422
    bad = client.post(api(world, "/documents"), json={"kind": "tree", "title": "X", "data": {"depth": 9}})
    assert bad.status_code == 422 and "data.depth" in bad.json()["detail"]["errors"]


def test_patch_merges_data_and_checks_revision(client, world):
    doc = new_tree(client, world)
    url = api(world, f"/documents/{doc['id']}")
    saved = client.patch(url, json={"base_revision": doc["revision"], "data": {"depth": 3}, "title": " Ksum  line "})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["title"] == "Ksum line" and body["data"]["depth"] == 3 and body["data"]["mode"] == "graph"
    stale = client.patch(url, json={"base_revision": doc["revision"], "data": {"depth": 1}})
    assert stale.status_code == 409 and stale.json()["detail"]["document"]["data"]["depth"] == 3
    assert client.patch(url, json={"kind": "timeline"}).status_code == 422
    assert client.patch(url, json={"folder_id": "nope"}).status_code == 422


def test_duplicate_and_delete(client, world):
    doc = new_tree(client, world, data={"depth": 1})
    copy = client.post(api(world, f"/documents/{doc['id']}/duplicate")).json()
    assert copy["id"] != doc["id"] and copy["title"] == "Copy of Ksum family" and copy["data"]["depth"] == 1
    assert client.delete(api(world, f"/documents/{doc['id']}")).status_code == 200  # moved to the trash (B3)
    assert client.get(api(world, f"/documents/{doc['id']}")).status_code == 404
    assert [d["id"] for d in client.get(api(world, "/documents")).json()] == [copy["id"]]


def test_deleting_a_folder_moves_documents_out(client, world):
    folder = client.post(api(world, "/folders"), json={"name": "Houses"}).json()
    doc = new_tree(client, world, folder_id=folder["id"])
    assert doc["folder_id"] == folder["id"]
    moved = client.delete(api(world, f"/folders/{folder['id']}")).json()["moved"]
    assert moved == [doc["id"]]
    assert client.get(api(world, f"/documents/{doc['id']}")).json()["folder_id"] == ""


def test_static_files_must_be_revalidated(client):
    # Browsers reusing an old script after an update left saved trees stuck on "Loading…".
    response = client.get("/static/js/store.js")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-cache"
    assert response.headers.get("etag")  # so revalidating is a cheap 304
