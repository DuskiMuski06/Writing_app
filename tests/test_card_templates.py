"""Templates (spec 14, app/card_templates.py): saved from a card's structure only,
applied additively with one-step undo, and used for new cards of their type when
exactly one is marked. The app ships none. Placeholder text only."""
from blocks import text_row
from conftest import build_png


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def get(client, world, cid):
    return client.get(api(world, f"/cards/{cid}")).json()["card"]


def blocks_of(card):
    return [b for r in card["body"] for b in r["blocks"]]


def full_card(client, world):
    """A card with every kind of block, written in, and its own properties filled."""
    card = client.post(api(world, "/cards"), json={"type": "character", "title": "Zub full", "body": []}).json()
    picture = client.post(api(world, f"/cards/{card['id']}/images"), files={"file": ("p.png", build_png(), "image/png")}).json()
    canvas = client.post(api(world, "/documents"), json={"kind": "canvas", "title": "Plok canvas", "data": {}}).json()
    row = lambda bid, kind, title, data, **rest: {"id": f"r{bid}", "widths": [1], "blocks": [  # noqa: E731
        {"id": bid, "kind": kind, "title": title, "show_title": rest.get("show_title", True), "title_size": rest.get("size", 2), "collapsed": False, "data": data}]}
    body = [
        {"id": "rside", "widths": [0.6, 0.4], "blocks": [
            {"id": "b1", "kind": "text", "title": "Zub heading", "show_title": True, "title_size": 1, "collapsed": False, "data": {"body": "vend plok"}},
            {"id": "b2", "kind": "note", "title": "", "show_title": False, "title_size": 2, "collapsed": True, "data": {"body": "zub note", "tone": "tone-3"}}]},
        row("b3", "stats", "Plok stats", {"rows": [{"id": "s1", "label": "zub", "value": "3", "max": 5}], "tone": "tone-1"}),
        row("b4", "conversation", "Vend talk", {"lines": [{"id": "l1", "speaker_card_id": "", "speaker_name": "plok", "text": "zub"}]}),
        row("b5", "media", "Pictures", {"images": [{"image_id": picture["id"], "caption": "vend"}], "show_captions": False}),
        row("b6", "embed", "Plok canvas", {"doc_kind": "canvas", "doc_id": canvas["id"], "view": {"x": 1, "y": 2, "k": 1}, "height": 300}),
        row("b7", "later-kind", "", {"zub": "plok"}),
    ]
    customs = [{"id": "c1", "label": "Vend", "kind": "text", "value": "zub value"},
               {"id": "c2", "label": "Rank", "kind": "select", "options": ["plok", "zub"], "option_colors": {"plok": "tone-2"}, "value": "plok"}]
    saved = client.patch(api(world, f"/cards/{card['id']}"), json={
        "base_revision": get(client, world, card["id"])["revision"], "body": body, "custom_properties": customs,
        "property_columns": {"c:c2": 1}})
    assert saved.status_code == 200, saved.text
    return saved.json()


def save_template(client, world, card, name="Zub template", type_id="character"):
    answer = client.post(api(world, "/templates"), json={"card_id": card["id"], "name": name, "type_id": type_id})
    assert answer.status_code == 201, answer.text
    return answer.json()


def test_a_new_world_has_no_templates(client, world):
    assert client.get(api(world, "/workspace")).json()["templates"] == []


def test_a_template_keeps_structure_and_no_content(client, world):
    card = full_card(client, world)
    answer = save_template(client, world, card)
    template = answer["template"]
    assert answer["skipped"] == 1  # the block of a kind this version doesn't know
    assert answer["world"]["templates"][0]["id"] == template["id"]
    rows = template["body"]
    assert [[b["kind"] for b in r["blocks"]] for r in rows] == [["text", "note"], ["stats"], ["conversation"], ["media"], ["embed"]]
    assert rows[0]["widths"] == [0.6, 0.4]
    text, note = rows[0]["blocks"]
    assert (text["title"], text["title_size"], text["data"]) == ("Zub heading", 1, {"body": ""})
    assert (note["show_title"], note["collapsed"], note["data"]) == (False, True, {"body": "", "tone": "tone-3"})
    stats = rows[1]["blocks"][0]["data"]
    assert [(r["label"], r["value"], r["max"]) for r in stats["rows"]] == [("zub", "", 5)] and stats["tone"] == "tone-1"
    assert rows[2]["blocks"][0]["data"] == {"lines": []}
    assert rows[3]["blocks"][0]["data"] == {"images": [], "show_captions": False}
    assert rows[4]["blocks"][0]["data"] == {"doc_kind": "canvas", "doc_id": "", "view": None, "height": 300}
    # Fresh ids, never the card's.
    assert not {b["id"] for r in rows for b in r["blocks"]} & {b["id"] for b in blocks_of(card)}
    shapes = {p["label"]: p for p in template["custom_properties"]}
    assert set(shapes) == {"Vend", "Rank"} and shapes["Rank"]["options"] == ["plok", "zub"] and shapes["Rank"]["column"] == 1
    assert "value" not in shapes["Vend"]
    text_anywhere = str(template)
    for content in ("vend plok", "zub note", "zub value", "'3'"):
        assert content not in text_anywhere, content


def test_applying_adds_after_the_cards_own_and_undo_puts_it_back(client, world):
    source = full_card(client, world)
    template = save_template(client, world, source)["template"]
    target = client.post(api(world, "/cards"), json={"type": "character", "title": "Plok target",
                                                     "body": [text_row("Mine", "zub mine")], "use_template": False}).json()
    target = client.patch(api(world, f"/cards/{target['id']}"), json={"custom_properties": [{"id": "own", "label": "vend", "kind": "text", "value": "kept"}]}).json()
    before = get(client, world, target["id"])
    answer = client.post(api(world, f"/cards/{target['id']}/apply-template"), json={"template_id": template["id"], "base_revision": before["revision"]})
    assert answer.status_code == 200, answer.text
    after = answer.json()["card"]
    assert [b["kind"] for b in blocks_of(after)] == ["text", "text", "note", "stats", "conversation", "media", "embed"]
    assert blocks_of(after)[0]["data"]["body"] == "zub mine"  # nothing of its own touched
    labels = [(p["label"], p["value"]) for p in after["custom_properties"]]
    assert labels[0] == ("vend", "kept") and ("Rank", "") in [(l, v or "") for l, v in labels]
    assert len([l for l, _ in labels if l.casefold() == "vend"]) == 1  # same label and kind: not added twice
    rank = next(p for p in after["custom_properties"] if p["label"] == "Rank")
    assert after["property_columns"].get(f"c:{rank['id']}") == 1
    # Applied twice: the rows come again, with new ids.
    twice = client.post(api(world, f"/cards/{target['id']}/apply-template"), json={"template_id": template["id"]}).json()["card"]
    assert len(blocks_of(twice)) == 13 and len({b["id"] for b in blocks_of(twice)}) == 13
    # Undo of the first application: exactly as it was.
    undo = answer.json()["undo"]
    back = client.patch(api(world, f"/cards/{target['id']}"), json=undo).json()
    for key in ("body", "custom_properties", "property_columns", "properties"):
        assert back[key] == before[key], key


def test_a_stale_apply_is_refused_with_the_card(client, world):
    source = full_card(client, world)
    template = save_template(client, world, source)["template"]
    answer = client.post(api(world, f"/cards/{source['id']}/apply-template"), json={"template_id": template["id"], "base_revision": 0})
    assert answer.status_code == 409 and answer.json()["detail"]["card"]["id"] == source["id"]


def test_new_cards_start_with_the_one_template_marked_for_their_type(client, world):
    source = full_card(client, world)
    first = save_template(client, world, source, "Zub one")["template"]
    second = save_template(client, world, source, "Plok two")["template"]
    anytype = save_template(client, world, source, "Vend any", "")["template"]
    plain = client.post(api(world, "/cards"), json={"type": "character", "title": "Plain zub", "body": [text_row()]}).json()
    assert [b["kind"] for b in blocks_of(plain)] == ["text"]  # none marked: as before
    client.patch(api(world, f"/templates/{first['id']}"), json={"use_for_new": True})
    world_now = client.patch(api(world, f"/templates/{second['id']}"), json={"use_for_new": True}).json()["world"]
    marked = {t["name"]: t["use_for_new"] for t in world_now["templates"]}
    assert marked == {"Zub one": False, "Plok two": True, "Vend any": False}  # one a type: marking one unmarks the other
    assert client.patch(api(world, f"/templates/{anytype['id']}"), json={"use_for_new": True}).json()["world"]["templates"][2]["use_for_new"] is False
    made = client.post(api(world, "/cards"), json={"type": "character", "title": "New plok", "body": [text_row()]}).json()
    assert [b["kind"] for b in blocks_of(made)] == ["text", "note", "stats", "conversation", "media", "embed"]  # the empty text row replaced
    assert blocks_of(made)[0]["title"] == "Zub heading" and blocks_of(made)[0]["data"]["body"] == ""
    written = client.post(api(world, "/cards"), json={"type": "character", "title": "Written vend", "body": [text_row("", "zub mine")]}).json()
    assert blocks_of(written)[0]["data"]["body"] == "zub mine" and len(blocks_of(written)) == 7  # written text kept, the template after it
    skipped = client.post(api(world, "/cards"), json={"type": "character", "title": "No template", "body": [], "use_template": False}).json()
    assert skipped["body"] == []


def test_rename_delete_and_names(client, world):
    source = full_card(client, world)
    template = save_template(client, world, source)["template"]
    assert client.post(api(world, "/templates"), json={"card_id": source["id"], "name": "  ", "type_id": ""}).status_code == 422
    assert client.post(api(world, "/templates"), json={"card_id": source["id"], "name": "zub", "type_id": "no-such-type"}).status_code == 422
    renamed = client.patch(api(world, f"/templates/{template['id']}"), json={"name": "  Plok   renamed "}).json()["world"]
    assert renamed["templates"][0]["name"] == "Plok   renamed"  # as typed, only its ends trimmed
    assert client.patch(api(world, "/templates/nope"), json={"name": "zub"}).status_code == 404
    assert client.delete(api(world, f"/templates/{template['id']}")).json()["world"]["templates"] == []
