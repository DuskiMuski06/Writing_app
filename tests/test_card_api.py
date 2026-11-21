from blocks import block_ids, body_of, text_row


def card_url(world, card):
    return f"/api/worlds/{world['id']}/cards/{card['id']}"


def new_card(client, world, **extra):
    response = client.post(f"/api/worlds/{world['id']}/cards", json={"type": "character", "title": "Ada", **extra})
    assert response.status_code == 201, response.text
    return response.json()


def test_patch_saves_body_and_bumps_revision(client, world):
    card = new_card(client, world)
    body = [text_row("Early life", "Line one\r\nLine two  ", id="s1")]
    response = client.patch(card_url(world, card), json={"base_revision": card["revision"], "body": body})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["revision"] == card["revision"] + 1
    assert body_of(saved) == [("Early life", "Line one\nLine two  ")]
    assert block_ids(saved) == ["s1"]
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
    saved = client.patch(card_url(world, card), json={"body": [text_row("<i>h</i>", body)]}).json()
    assert body_of(saved)[0] == ("<i>h</i>", body)  # stored verbatim; the client renders it as text


def test_duplicate_copies_body_with_new_id(client, world):
    card = new_card(client, world)
    client.patch(card_url(world, card), json={"body": [text_row("H", "B")]})
    copy = client.post(card_url(world, card) + "/duplicate").json()
    assert copy["id"] != card["id"] and copy["title"] == "Copy of Ada"
    assert body_of(copy) == [("H", "B")]


def test_patch_with_sections_is_refused(client, world):
    card = new_card(client, world)
    response = client.patch(card_url(world, card), json={"sections": [{"heading": "H", "body": "B"}]})
    assert response.status_code == 422
    # POST too: refused, never a card made silently without the text it was sent.
    created = client.post(f"/api/worlds/{world['id']}/cards", json={"type": "character", "title": "Zub", "sections": [{"heading": "H", "body": "B"}]})
    assert created.status_code == 422


def test_card_link_page_opens_workspace(client, world):
    card = new_card(client, world)
    page = client.get(f"/worlds/{world['id']}/cards/{card['id']}")
    assert page.status_code == 200 and '"open": "' + card["id"] in page.text.replace("\\u0022", '"')
    assert client.get(f"/worlds/{world['id']}/cards/missing-card").status_code == 404


def test_type_change_hides_but_keeps_old_values(client, world):
    card = new_card(client, world, fields={"species": "Human"})
    client.patch(card_url(world, card), json={"properties": ["species"]})
    moved = client.patch(card_url(world, card), json={"type": "place"})
    assert moved.status_code == 200, moved.text
    saved = moved.json()
    assert saved["type"] == "place" and saved["properties"] == []
    assert saved["fields"]["species"] == "Human"  # kept, just not shown
    back = client.patch(card_url(world, card), json={"type": "character", "properties": ["species"]}).json()
    assert back["properties"] == ["species"] and back["fields"]["species"] == "Human"
    assert client.patch(card_url(world, card), json={"type": "dragon"}).status_code == 422


def test_fields_are_checked_against_the_new_type(client, world):
    card = new_card(client, world)
    ok = client.patch(card_url(world, card), json={"type": "place", "fields": {"place_kind": "City"}})
    assert ok.status_code == 200 and ok.json()["fields"]["place_kind"] == "City"
    bad = client.patch(card_url(world, card), json={"type": "item", "fields": {"place_kind": "City"}})
    assert bad.status_code == 422


def test_visible_and_custom_properties(client, world):
    card = new_card(client, world)
    saved = client.patch(card_url(world, card), json={
        "visible": False,
        "custom_properties": [{"id": "p1", "label": " Motto ", "value": "Ever upward"}],
    }).json()
    assert saved["visible"] is False
    assert saved["custom_properties"] == [{"id": "p1", "label": "Motto", "kind": "text", "options": [], "option_colors": {}, "ref_types": [],
                                        "value": "Ever upward"}]
    assert client.patch(card_url(world, card), json={"visible": "no"}).status_code == 422


def test_links_add_remove_and_backlinks(client, world):
    ada = new_card(client, world)
    house = client.post(f"/api/worlds/{world['id']}/cards", json={"type": "faction", "title": "House"}).json()
    added = client.post(card_url(world, ada) + "/links", json={"target_card_id": house["id"], "relation": "member-of"})
    assert added.status_code == 200
    assert added.json()["links"] == [{"target_card_id": house["id"], "relation": "member-of"}]
    assert added.json()["revision"] > ada["revision"]
    back = client.get(card_url(world, house)).json()["backlinks"]
    assert back == [{"card_id": ada["id"], "title": "Ada", "relation": "member-of", "origin": "link"}]

    assert client.post(card_url(world, ada) + "/links", json={"target_card_id": ada["id"]}).status_code == 422
    assert client.post(card_url(world, ada) + "/links", json={"target_card_id": "no-such-card"}).status_code == 422

    removed = client.request("DELETE", card_url(world, ada) + "/links",
                             json={"target_card_id": house["id"], "relation": "member-of"})
    assert removed.status_code == 200 and removed.json()["links"] == []


# --- a card's images: captions, order and delete with Undo (P1) ---

def _images(client, world, card, names=("a.png", "b.png", "c.png")):
    from conftest import build_png
    for name in names:
        up = client.post(f"{card_url(world, card)}/images", files={"file": (name, build_png(), "image/png")})
        assert up.status_code == 201, up.text
    return client.get(card_url(world, card)).json()["card"]


def test_a_caption_is_saved_and_one_over_the_limit_is_refused_with_nothing_changed(client, world):
    card = _images(client, world, new_card(client, world), ["a.png"])
    url = f"{card_url(world, card)}/images/{card['images'][0]['id']}"
    saved = client.patch(url, json={"caption": "  placeholder caption  "})
    assert saved.status_code == 200 and saved.json()["images"][0]["caption"] == "placeholder caption"
    exactly = client.patch(url, json={"caption": "x" * 300})
    assert exactly.status_code == 200 and exactly.json()["images"][0]["caption"] == "x" * 300

    revision = exactly.json()["revision"]
    refused = client.patch(url, json={"caption": "y" * 301})
    assert refused.status_code == 422 and "up to 300" in refused.json()["detail"]["errors"]["caption"] and "301" in refused.json()["detail"]["errors"]["caption"]
    after = client.get(card_url(world, card)).json()["card"]
    assert after["images"][0]["caption"] == "x" * 300 and after["revision"] == revision  # never cut, nothing written


def test_an_older_long_caption_loads_whole_and_saving_it_unchanged_is_not_refused(client, world, data_dir):
    import json
    card = _images(client, world, new_card(client, world), ["a.png"])
    path = data_dir / world["id"] / "cards" / f"{card['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["images"][0]["caption"] = "z" * 400
    path.write_text(json.dumps(data), encoding="utf-8")
    url = f"{card_url(world, card)}/images/{card['images'][0]['id']}"
    answer = client.patch(url, json={"caption": "z" * 400})
    assert answer.status_code == 200 and answer.json()["images"][0]["caption"] == "z" * 400
    assert answer.json()["revision"] == card["revision"]


def test_reordering_images_refuses_a_list_that_isnt_the_cards_own(client, world):
    card = _images(client, world, new_card(client, world))
    ids = [i["id"] for i in card["images"]]
    url = f"{card_url(world, card)}/images/order"
    moved = client.put(url, json={"ids": ids[::-1]})
    assert moved.status_code == 200 and [i["id"] for i in moved.json()["images"]] == ids[::-1]
    assert moved.json()["revision"] == card["revision"] + 1
    same = client.put(url, json={"ids": ids[::-1]})
    assert same.json()["revision"] == moved.json()["revision"]  # the order it has: nothing written
    for wrong in (ids[:2], ids + ["other"], [ids[0], ids[0], ids[1]]):
        stale = client.put(url, json={"ids": wrong})
        assert stale.status_code == 409 and [i["id"] for i in stale.json()["detail"]["card"]["images"]] == ids[::-1]


def test_deleting_an_image_goes_to_the_trash_and_undo_puts_back_place_caption_and_hero(client, world, data_dir):
    card = _images(client, world, new_card(client, world))
    first, second, third = [i["id"] for i in card["images"]]
    assert card["hero_image"] == first
    client.patch(f"{card_url(world, card)}/images/{first}", json={"caption": "placeholder"})
    before = client.get(card_url(world, card)).json()["card"]
    folder = data_dir / world["id"] / "images" / card["id"]
    files = sorted(p.name for p in folder.iterdir())
    assert len(files) == 6  # each file and its thumbnail

    gone = client.delete(f"{card_url(world, card)}/images/{first}")
    assert gone.status_code == 200
    answer = gone.json()
    assert [i["id"] for i in answer["card"]["images"]] == [second, third] and answer["card"]["hero_image"] == ""
    assert len(list(folder.iterdir())) == 4
    assert client.get(f"/worlds/{world['id']}/cards/{card['id']}/images/{first}").status_code == 404

    listed = client.get(f"/api/worlds/{world['id']}/trash").json()["items"]
    assert [(i["kind"], i["title"], i["card_title"]) for i in listed] == [("image", "placeholder", "Ada")]
    back = client.post(f"/api/worlds/{world['id']}/trash/{answer['trash']}/restore").json()
    assert back["kind"] == "image" and back["card_id"] == card["id"] and back["missed"] == []
    after = client.get(card_url(world, card)).json()["card"]
    assert after["images"] == before["images"] and after["hero_image"] == first
    assert sorted(p.name for p in folder.iterdir()) == files
    assert client.get(f"/worlds/{world['id']}/cards/{card['id']}/images/{first}").status_code == 200
    assert client.get(f"/api/worlds/{world['id']}/trash").json()["items"] == []


def test_a_hero_chosen_after_the_delete_stays_and_the_undo_says_so(client, world):
    card = _images(client, world, new_card(client, world))
    first, second, _ = [i["id"] for i in card["images"]]
    entry = client.delete(f"{card_url(world, card)}/images/{first}").json()["trash"]
    client.put(f"{card_url(world, card)}/hero", json={"image_id": second})
    back = client.post(f"/api/worlds/{world['id']}/trash/{entry}/restore").json()
    assert any("main image" in n for n in back["notes"])
    assert client.get(card_url(world, card)).json()["card"]["hero_image"] == second
