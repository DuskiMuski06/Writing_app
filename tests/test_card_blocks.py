"""Card schema 3: the body (rows of blocks), the upgrade from schema 1 and 2, the
body's validation, typed custom properties and card_refs through a delete and a
restore. Placeholder strings only."""

import json
from pathlib import Path

import pytest
from blocks import block_ids, body_of

from app import schema_upgrade, validation
from app.models import Card, CardType
from app.schema_upgrade import upgrade_card
from app.storage import types as type_store

ROOT = Path(__file__).resolve().parent


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def make_card(client, world, title="Testcard", type="character", **extra):
    response = client.post(api(world, "/cards"), json={"type": type, "title": title, **extra})
    assert response.status_code == 201, response.text
    return response.json()


# --- the upgrade ---

SECTIONS = [{"id": "sa", "heading": "Zub", "body": "plok\nvend"}, {"id": "sb", "heading": "", "body": "plok two"}]


def schema2(**extra):
    return {"id": "t-1", "type": "character", "title": "Testcard", "schema_version": 2, "sections": SECTIONS,
            "custom_properties": [{"id": "p1", "label": "Zub", "value": "plok"}], **extra}


def test_schema2_card_upgrades_to_rows_with_the_same_text():
    up = upgrade_card(schema2())
    assert up["schema_version"] == 3 and "sections" not in up
    assert [r["id"] for r in up["body"]] == ["rsa", "rsb"]
    first, second = (r["blocks"][0] for r in up["body"])
    assert (first["id"], first["kind"], first["title"], first["show_title"]) == ("sa", "text", "Zub", True)
    assert (second["id"], second["title"], second["show_title"]) == ("sb", "", False)
    assert first["data"]["body"] == "plok\nvend"
    assert [r["widths"] for r in up["body"]] == [[1.0], [1.0]]
    assert body_of(up) == [("Zub", "plok\nvend"), ("", "plok two")]
    assert block_ids(up) == ["sa", "sb"]


def test_custom_properties_gain_kind_and_keep_their_value():
    up = upgrade_card(schema2())
    [prop] = up["custom_properties"]
    assert prop["kind"] == "text" and prop["value"] == "plok" and prop["label"] == "Zub"
    assert up["property_columns"] == {}


def test_a_card_with_no_sections_has_an_empty_body():
    up = upgrade_card({"id": "t-2", "type": "character", "title": "Testcard", "schema_version": 2})
    assert up["body"] == [] and up["schema_version"] == 3


def test_schema1_description_becomes_rows():
    text = "Zub\nplok vend\n\nvend plok"
    up = upgrade_card({"id": "t-3", "type": "character", "title": "Testcard", "description": text})
    assert "description" not in up and up["schema_version"] == 3
    before = schema_upgrade.split_sections(text)
    assert body_of(up) == [(s["heading"], s["body"]) for s in before]
    assert all(b["show_title"] == bool(b["title"]) for r in up["body"] for b in r["blocks"])


def test_upgrading_twice_changes_nothing():
    once = upgrade_card(schema2())
    assert upgrade_card(once) == once
    card = Card.model_validate(once)
    assert upgrade_card(card.model_dump(mode="json")) == card.model_dump(mode="json")


def test_model_round_trips():
    card = Card.model_validate(upgrade_card(schema2()))
    dumped = card.model_dump()
    assert Card.model_validate(dumped).model_dump() == dumped


def test_a_schema2_file_on_disk_loads_as_blocks(client, world, data_dir):
    from app.storage import atomic, cards, paths
    card = make_card(client, world)
    path = paths.card_file(world["id"], card["id"])
    old = {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k not in ("body", "property_columns")}
    atomic.write_json(path, {**old, "schema_version": 2, "sections": SECTIONS})
    loaded = cards.get_card(world["id"], card["id"])
    assert body_of(loaded) == [("Zub", "plok\nvend"), ("", "plok two")]


# --- every fixture card ---

def fixture_cards():
    found = []
    for path in sorted((ROOT / "fixtures").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("cards"), list):
            found += [(path.name, c) for c in data["cards"] if isinstance(c, dict)]
    return found


def test_fixture_cards_upgrade_with_the_same_text_in_order():
    found = fixture_cards()
    assert found, "expected card JSON in tests/fixtures"
    for name, card in found:
        raw = {"id": "x", "type": "t", "title": "T", **card}
        before = [(s.get("heading", ""), s.get("body", "").replace("\r\n", "\n")) for s in raw.get("sections", [])]
        if "description" in raw:
            before += [(s["heading"], s["body"]) for s in schema_upgrade.split_sections(raw["description"])]
        assert body_of(upgrade_card(raw)) == before, name


# --- the 2,000-card synthetic world, as schema 2 ---

@pytest.mark.slow
def test_synthetic_world_upgrades_with_identical_text(tmp_path, data_dir):
    from tests import synthetic_world
    world_id = synthetic_world.build(data_dir)
    count = 0
    for path in (data_dir / world_id / "cards").glob("*.json"):
        card = json.loads(path.read_text(encoding="utf-8"))
        old = {k: v for k, v in card.items() if k not in ("body", "property_columns")}
        old["schema_version"] = 2
        old["sections"] = [{"id": b["id"], "heading": b["title"], "body": b["data"]["body"]}
                           for r in card["body"] for b in r["blocks"] if b["kind"] == "text"]
        up = upgrade_card(old)
        strip = lambda body: [(r["blocks"], r["widths"]) for r in body]  # row ids are free; blocks and widths must match
        assert strip(up["body"]) == strip(card["body"]), path.name
        count += 1
    assert count >= 2000


# --- validation.clean_body ---

def blk(kind="text", **data):
    return {"kind": kind, "data": data}


def row(*blocks, **rest):
    return {"blocks": list(blocks), **rest}


def test_at_most_three_blocks_in_a_row():
    assert validation.clean_body([row(*[blk()] * 3)])[1] is None
    assert validation.clean_body([row(*[blk()] * 4)])[1]


def test_a_narrow_block_is_refused():
    assert validation.clean_body([row(blk(), blk(), widths=[0.1, 0.9])])[1]
    rows, error = validation.clean_body([row(blk(), blk(), widths=[0.2, 0.8])])
    assert error is None and rows[0]["widths"] == [0.2, 0.8]


def test_widths_are_normalised_or_made_equal():
    rows, _ = validation.clean_body([row(blk(), blk(), widths=[1, 3]), row(blk(), blk(), widths=[1]),
                                     row(blk(), blk(), blk(), widths=["x", 1, 1]), row(blk(), widths=[5])])
    assert rows[0]["widths"] == [0.25, 0.75]
    assert rows[1]["widths"] == [0.5, 0.5]
    assert rows[2]["widths"] == [round(1 / 3, 4)] * 3
    assert rows[3]["widths"] == [1.0]


def test_an_empty_row_is_dropped():
    rows, error = validation.clean_body([row(), row(blk(body="zub")), {"blocks": []}])
    assert error is None and len(rows) == 1


def test_bad_shapes_are_errors():
    assert validation.clean_body("zub")[1]
    assert validation.clean_body([{"id": "r"}])[1]
    assert validation.clean_body([row("zub")])[1]
    assert validation.clean_body([row({"data": {}})])[1]  # no kind


def test_unknown_kinds_are_kept_with_extra_keys():
    odd = {"id": "u1", "kind": "plok", "extra": {"a": [1, 2]}, "data": {"vend": 1}}
    rows, error = validation.clean_body([row(odd)])
    assert error is None and rows[0]["blocks"][0] == odd


def test_ids_are_made_unique():
    rows, _ = validation.clean_body([
        {"id": "r1", "blocks": [{"id": "b1", "kind": "text"}, {"id": "b1", "kind": "text"}]},
        {"id": "r1", "blocks": [{"id": "b1", "kind": "note"}]},
    ])
    ids = [b["id"] for r in rows for b in r["blocks"]]
    assert len(set(ids)) == 3 and ids[0] == "b1"
    assert len({r["id"] for r in rows}) == 2


def test_titles_are_one_line():
    rows, _ = validation.clean_body([row({"kind": "text", "title": "zub\n plok\r\nvend", "data": {}})])
    title = rows[0]["blocks"][0]["title"]
    assert "\n" not in title and "\r" not in title and title.startswith("zub") and title.endswith("vend")


def test_block_fields_get_defaults():
    [r], _ = validation.clean_body([row({"kind": "text", "title_size": 9, "collapsed": "yes", "show_title": False})])
    b = r["blocks"][0]
    assert (b["title_size"], b["collapsed"], b["show_title"]) == (2, False, False) and b["data"] == {"body": ""}


def test_text_and_note_data():
    [r], _ = validation.clean_body([row(blk(body="zub\r\nplok", junk=1), blk("note", body="vend", tone="tone-2"),
                                        blk("note", body="x", tone="bad"))])
    text, note, bad = r["blocks"]
    assert text["data"] == {"body": "zub\nplok"}
    assert note["data"] == {"body": "vend", "tone": "tone-2"} and bad["data"]["tone"] == ""


def test_stats_rows_and_max():
    [r], error = validation.clean_body([row(blk("stats", rows=[
        {"label": "zub", "value": "3", "max": "10"}, {"label": "plok", "value": "x", "max": "no"},
        {"label": "vend", "value": "1", "max": 2.5}, "junk"], tone="tone-1"))])
    assert error is None
    rows = r["blocks"][0]["data"]["rows"]
    assert [x["max"] for x in rows] == [10, None, 2.5, None]
    assert [x["label"] for x in rows] == ["zub", "plok", "vend", ""]
    assert len({x["id"] for x in rows}) == 4
    assert validation.clean_body([row(blk("stats", rows="no"))])[1]


def test_conversation_lines():
    [r], error = validation.clean_body([row(blk("conversation", lines=[
        {"speaker_name": "Zub\nPlok", "text": "vend\r\nvend", "speaker_card_id": "c1"}, {"text": "plok", "speaker_card_id": 5}]))])
    assert error is None
    lines = r["blocks"][0]["data"]["lines"]
    assert "\n" not in lines[0]["speaker_name"] and lines[0]["speaker_name"].startswith("Zub")
    assert lines[0]["text"] == "vend\nvend" and lines[0]["speaker_card_id"] == "c1"
    assert lines[1]["speaker_card_id"] == ""


def test_media_images_are_checked_against_the_given_set():
    good = row(blk("media", images=[{"image_id": "i1", "caption": " zub "}]))
    [r], error = validation.clean_body([good], {"i1"})
    assert error is None and r["blocks"][0]["data"]["images"] == [{"image_id": "i1", "caption": "zub"}]
    assert r["blocks"][0]["data"]["show_captions"] is True
    assert validation.clean_body([good], {"other"})[1]
    assert validation.clean_body([good])[1] is None  # no set given: not checked


def test_embed_clamps_and_checks():
    [r], error = validation.clean_body([row(blk("embed", doc_kind="map", doc_id="d1", height=99999, view={"x": 1, "y": 2, "k": 0.5}),
                                            blk("embed", doc_kind="canvas", height=5, view={"x": 1, "y": 2, "k": 0}),
                                            blk("embed", doc_kind="tree"))])
    assert error is None
    a, b, c = (x["data"] for x in r["blocks"])
    low, high, default = validation.EMBED_HEIGHT
    assert a["height"] == high and a["view"] == {"x": 1, "y": 2, "k": 0.5} and a["doc_id"] == "d1"
    assert b["height"] == low and b["view"] is None
    assert c["height"] == default
    assert validation.clean_body([row(blk("embed", doc_kind="plok"))])[1]


# --- typed custom properties through the API ---

def patch_props(client, world, card, props):
    return client.patch(api(world, f"/cards/{card['id']}"), json={"custom_properties": props})


def test_text_property_is_as_before(client, world):
    card = make_card(client, world)
    saved = patch_props(client, world, card, [{"id": "p1", "label": " Zub ", "value": " plok\r\nvend "}]).json()
    prop = saved["custom_properties"][0]
    assert prop["kind"] == "text" and prop["value"] == "plok\nvend" and prop["label"] == "Zub"


def test_number_select_and_bad_values(client, world):
    card = make_card(client, world)
    saved = patch_props(client, world, card, [
        {"id": "n", "label": "Zub", "kind": "number", "value": "4.0"},
        {"id": "s", "label": "Plok", "kind": "select", "options": ["vend", "zub"], "value": "vend"}])
    assert saved.status_code == 200, saved.text
    props = saved.json()["custom_properties"]
    assert props[0]["value"] == 4 and props[1]["value"] == "vend"
    assert patch_props(client, world, card, [{"id": "n", "label": "Zub", "kind": "number", "value": "plok"}]).status_code == 422
    assert patch_props(client, world, card, [{"id": "s", "label": "P", "kind": "select", "options": ["vend"], "value": "zub"}]).status_code == 422
    assert patch_props(client, world, card, [{"id": "s", "label": "P", "kind": "plok", "value": "x"}]).status_code == 422
    assert client.get(api(world, f"/cards/{card['id']}")).json()["card"]["custom_properties"][0]["value"] == 4


def test_card_refs_property_points_at_allowed_cards(client, world, data_dir):
    parent = type_store.save_card_type(world["id"], CardType(id="", name="Zubtype", icon="user"))
    sub = type_store.save_card_type(world["id"], CardType(id="", name="Plokkind", icon="user", parent=parent.id))
    assert sub.parent == parent.id
    holder = make_card(client, world, "Holder")
    zub = make_card(client, world, "Zubcard", type=parent.id)
    child = make_card(client, world, "Plokcard", type=sub.id)
    other = make_card(client, world, "Vendcard", type="faction")

    def prop(value, types):
        return patch_props(client, world, holder, [{"id": "r", "label": "Refs", "kind": "card_refs", "ref_types": types, "value": value}])

    ok = prop([zub["id"], child["id"]], [parent.id])  # a subtype's card is allowed where its parent is listed
    assert ok.status_code == 200, ok.text
    assert ok.json()["custom_properties"][0]["value"] == [zub["id"], child["id"]]
    assert prop([child["id"]], [sub.id]).status_code == 200
    assert prop([zub["id"]], [sub.id]).status_code == 422  # the parent's card is not a subtype's
    assert prop([other["id"]], [parent.id]).status_code == 422
    assert prop(["nope-1"], []).status_code == 422
    assert prop([other["id"], zub["id"]], []).status_code == 200  # no types listed: any card
    assert prop([zub["id"], zub["id"]], []).json()["custom_properties"][0]["value"] == [zub["id"]]


def test_property_columns_keep_only_column_one(client, world):
    card = make_card(client, world)
    saved = client.patch(api(world, f"/cards/{card['id']}"), json={"property_columns": {"c:p1": 1, "f:role": 0, "c:p2": 1}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["property_columns"] == {"c:p1": 1, "c:p2": 1}
    for bad in ({"c:p1": 2}, {"c:p1": True}, {"zub": 1}, {"c:p1": "1"}, [1], "plok"):
        assert client.patch(api(world, f"/cards/{card['id']}"), json={"property_columns": bad}).status_code == 422, bad


# --- deleting a referenced card ---

def test_delete_removes_references_and_restore_puts_them_back_in_place(client, world, data_dir):
    character = next(t for t in client.get(api(world, "/card-types")).json() if t["id"] == "character")
    fields = [*character["fields"], {"label": "Zubs", "kind": "card_refs"}]
    answer = client.put(api(world, "/card-types/character"), json={"name": character["name"], "icon": character["icon"], "fields": fields})
    assert answer.status_code == 200, answer.text
    key = next(f["key"] for f in answer.json()["fields"] if f["label"] == "Zubs")
    a, b, c, holder = (make_card(client, world, t) for t in ("Acard", "Bcard", "Ccard", "Holder"))
    ids = [a["id"], b["id"], c["id"]]
    saved = client.patch(api(world, f"/cards/{holder['id']}"), json={
        "fields": {key: ids},
        "custom_properties": [{"id": "r", "label": "Refs", "kind": "card_refs", "value": ids}]})
    assert saved.status_code == 200, saved.text

    def current():
        card = client.get(api(world, f"/cards/{holder['id']}")).json()["card"]
        return card["fields"][key], card["custom_properties"][0]["value"]

    assert current() == (ids, ids)
    entry = client.delete(api(world, f"/cards/{b['id']}")).json()["trash"]
    assert current() == ([ids[0], ids[2]], [ids[0], ids[2]])
    result = client.post(api(world, f"/trash/{entry}/restore")).json()
    assert result["missed"] == [] and result["restored"] >= 2
    assert current() == (ids, ids)


# --- "Referenced by" on the read path: the cached index equals a full scan ---

def test_backlinks_index_matches_a_scan_after_every_kind_of_change(client, world):
    from app.storage import cards as card_store, snapshot

    a, b, c = (make_card(client, world, title=t) for t in ("Zub", "Plok", "Vend"))
    wid = world["id"]

    def same():
        for card in (a, b, c):
            cached = [(o.id, r, k) for o, r, k in card_store.backlinks(wid, card["id"], snapshot.cards(wid))]
            scanned = [(o.id, r, k) for o, r, k in card_store.backlinks(wid, card["id"])]
            assert cached == scanned, (card["title"], cached, scanned)

    same()
    client.post(api(world, f"/cards/{a['id']}/links"), json={"target_card_id": b["id"], "relation": "ally-of"})
    same()
    props = [{"id": "p1", "label": "Zubs", "kind": "card_refs", "value": [b["id"], c["id"]]},
             {"id": "p2", "label": "One", "kind": "card_ref", "value": c["id"]}]
    assert client.patch(api(world, f"/cards/{a['id']}"), json={"custom_properties": props}).status_code == 200
    same()
    assert {r for _, r, _ in card_store.backlinks(wid, c["id"], snapshot.cards(wid))} == {"Zubs", "One"}
    props[0]["label"] = "Renamed"
    props[0]["value"] = [c["id"]]
    assert client.patch(api(world, f"/cards/{a['id']}"), json={"custom_properties": props}).status_code == 200
    same()
    assert [r for _, r, _ in card_store.backlinks(wid, b["id"], snapshot.cards(wid))] == ["ally-of"]
    client.delete(api(world, f"/cards/{c['id']}"))
    same()
