def card_url(world, card):
    return f"/api/worlds/{world['id']}/cards/{card['id']}"


def new_card(client, world, **extra):
    response = client.post(f"/api/worlds/{world['id']}/cards", json={"type": "character", "title": "Ada", **extra})
    assert response.status_code == 201, response.text
    return response.json()


def test_patch_saves_sections_and_bumps_revision(client, world):
    card = new_card(client, world)
    sections = [{"id": "s1", "heading": "Early life", "body": "Line one\r\nLine two  "}]
    response = client.patch(card_url(world, card), json={"base_revision": card["revision"], "sections": sections})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["revision"] == card["revision"] + 1
    assert saved["sections"] == [{"id": "s1", "heading": "Early life", "body": "Line one\nLine two  "}]
    assert saved["title"] == "Ada"  # untouched keys stay as they were


def test_stale_revision_is_refused_with_current_card(client, world):
    card = new_card(client, world)
    first = client.patch(card_url(world, card), json={"base_revision": card["revision"], "title": "Ada L."})
    assert first.status_code == 200
    stale = client.patch(card_url(world, card), json={"base_revision": card["revision"], "title": "Overwrite"})
    assert stale.status_code == 409
    assert stale.json()["detail"]["card"]["title"] == "Ada L."
    assert client.get(card_url(world, card)).json()["card"]["title"] == "Ada L."


def test_empty_title_and_unknown_keys_are_rejected(client, world):
    card = new_card(client, world)
    assert client.patch(card_url(world, card), json={"title": "   "}).status_code == 422
    assert client.patch(card_url(world, card), json={"images": []}).status_code == 422
    assert client.patch(card_url(world, card), json={"base_revision": "1", "title": "B"}).status_code == 422


def test_partial_fields_merge_and_validate(client, world):
    card = new_card(client, world, fields={"species": "Human"})
    ok = client.patch(card_url(world, card), json={"fields": {"status": "Alive"}})
    assert ok.status_code == 200
    assert ok.json()["fields"]["species"] == "Human" and ok.json()["fields"]["status"] == "Alive"
    bad = client.patch(card_url(world, card), json={"fields": {"status": "Sleeping"}})
    assert bad.status_code == 422 and "fields.status" in bad.json()["detail"]["errors"]


def test_aliases_are_trimmed_and_deduplicated(client, world):
    card = new_card(client, world)
    saved = client.patch(card_url(world, card), json={"aliases": [" The Countess ", "the countess", "", "Ada"]}).json()
    assert saved["aliases"] == ["The Countess", "Ada"]


def test_markup_is_stored_as_text(client, world):
    card = new_card(client, world)
    body = "<script>alert(1)</script> & <b>bold</b>"
    saved = client.patch(card_url(world, card), json={"sections": [{"heading": "<i>h</i>", "body": body}]}).json()
    assert saved["sections"][0]["body"] == body  # stored verbatim; the client renders it as text


def test_duplicate_copies_sections_with_new_id(client, world):
    card = new_card(client, world)
    client.patch(card_url(world, card), json={"sections": [{"heading": "H", "body": "B"}]})
    copy = client.post(card_url(world, card) + "/duplicate").json()
    assert copy["id"] != card["id"] and copy["title"] == "Copy of Ada"
    assert copy["sections"][0]["body"] == "B"


def test_card_link_page_opens_workspace(client, world):
    card = new_card(client, world)
    page = client.get(f"/worlds/{world['id']}/cards/{card['id']}")
    assert page.status_code == 200 and '"open": "' + card["id"] in page.text.replace("\\u0022", '"')
    assert client.get(f"/worlds/{world['id']}/cards/missing-card").status_code == 404
