"""Property changes across cards (app/storage/props.py, app/routes/properties.py): a
field's kind or label changed, option operations, a custom property made a type
field, undo, and the option lists. Placeholder strings only."""

import pytest


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def make_type(client, world, name="Zubtype", fields=None):
    answer = client.post(api(world, "/card-types"), json={"name": name, "fields": fields or []})
    assert answer.status_code == 201, answer.text
    return answer.json()


def key_of(ctype, label):
    return next(f["key"] for f in ctype["fields"] if f["label"] == label)


def patch(client, world, card, body):
    answer = client.patch(api(world, f"/cards/{card['id']}"), json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def make_card(client, world, ctype, title="Plok", fields=None, **extra):
    answer = client.post(api(world, "/cards"), json={"type": ctype["id"], "title": title, **extra})
    assert answer.status_code == 201, answer.text
    card = answer.json()
    if fields is not None:
        card = patch(client, world, card, {"fields": fields})
    return card


def get_card(client, world, card):
    return client.get(api(world, f"/cards/{card['id']}")).json()["card"]


def get_type(client, world, ctype):
    return next(t for t in client.get(api(world, "/card-types")).json() if t["id"] == ctype["id"])


def field_of(client, world, ctype, key):
    return next(f for f in get_type(client, world, ctype)["fields"] if f["key"] == key)


def change(client, world, ctype, key, body):
    return client.post(api(world, f"/card-types/{ctype['id']}/fields/{key}/change"), json=body)


def options_op(client, world, ctype, key, body):
    return client.post(api(world, f"/card-types/{ctype['id']}/fields/{key}/options"), json=body)


def undo(client, world, record):
    return client.post(api(world, "/properties/undo"), json={"undo": record})


@pytest.fixture
def text_setup(client, world):
    ctype = make_type(client, world, fields=[{"label": "Zub", "kind": "text"}, {"label": "Vend", "kind": "text"}])
    key = key_of(ctype, "Zub")
    values = ["12", "plok", "", "1,5"]
    cards = [make_card(client, world, ctype, f"Card{i}", {key: v}) for i, v in enumerate(values)]
    other = make_type(client, world, "Othertype", [{"label": "Zub", "kind": "text"}])
    stranger = make_card(client, world, other, "Stranger", {key_of(other, "Zub"): "99"})
    return ctype, key, cards, stranger


# --- change_field ---

def test_dry_run_counts_and_changes_nothing(client, world, text_setup):
    ctype, key, cards, stranger = text_setup
    answer = change(client, world, ctype, key, {"kind": "number", "dry_run": True})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["cards"], body["values"]) == (4, 3)
    assert (body["kept"], body["confirm"], body["lost"]) == (1, 0, 2)
    assert "undo" not in body and "cards_changed" not in body
    assert field_of(client, world, ctype, key)["kind"] == "text"
    assert [get_card(client, world, c)["fields"][key] for c in cards] == ["12", "plok", "", "1,5"]


def test_change_kind_converts_every_card_and_empties_lost_values(client, world, text_setup):
    ctype, key, cards, stranger = text_setup
    answer = change(client, world, ctype, key, {"kind": "number", "label": "Zubnum"})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["field"]["kind"] == "number" and body["field"]["label"] == "Zubnum"
    assert {c["id"] for c in body["cards_changed"]} == {c["id"] for c in cards}  # "" becomes None too
    field = field_of(client, world, ctype, key)
    assert (field["kind"], field["label"]) == ("number", "Zubnum")
    assert [get_card(client, world, c)["fields"].get(key) for c in cards] == [12, None, None, None]
    assert list(get_card(client, world, stranger)["fields"].values()) == ["99"]


def test_undo_restores_type_and_values(client, world, text_setup):
    ctype, key, cards, _ = text_setup
    done = change(client, world, ctype, key, {"kind": "number", "label": "Zubnum"}).json()
    answer = undo(client, world, done["undo"])
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["skipped"] == [] and body["restored"] == 4
    field = field_of(client, world, ctype, key)
    assert (field["kind"], field["label"]) == ("text", "Zub")
    assert [get_card(client, world, c)["fields"][key] for c in cards] == ["12", "plok", "", "1,5"]


def test_undo_skips_a_card_saved_since(client, world, text_setup):
    ctype, key, cards, _ = text_setup
    done = change(client, world, ctype, key, {"kind": "number"}).json()
    patch(client, world, cards[1], {"title": "Renamed"})
    body = undo(client, world, done["undo"]).json()
    assert body["skipped"] == ["Renamed"]
    assert get_card(client, world, cards[1])["fields"].get(key) is None
    assert get_card(client, world, cards[0])["fields"][key] == "12"
    assert get_card(client, world, cards[3])["fields"][key] == "1,5"


def test_undo_with_nothing_is_422(client, world):
    assert undo(client, world, None).status_code == 422
    assert undo(client, world, {"type": {}, "cards": {}}).status_code == 422


def test_rename_to_another_fields_label_is_422(client, world, text_setup):
    ctype, key, _, _ = text_setup
    assert change(client, world, ctype, key, {"label": "vend"}).status_code == 422
    assert change(client, world, ctype, key, {"label": "Vend", "dry_run": True}).status_code == 422
    assert field_of(client, world, ctype, key)["label"] == "Zub"


def test_empty_label_is_422(client, world, text_setup):
    ctype, key, _, _ = text_setup
    for label in ("", "   "):
        assert change(client, world, ctype, key, {"label": label}).status_code == 422


def test_rename_to_its_own_label_in_other_case_is_fine(client, world, text_setup):
    ctype, key, _, _ = text_setup
    assert change(client, world, ctype, key, {"label": "ZUB"}).status_code == 200


def test_bad_kind_and_missing_field(client, world, text_setup):
    ctype, key, _, _ = text_setup
    assert change(client, world, ctype, key, {"kind": "plok"}).status_code == 422
    assert change(client, world, ctype, "nokey", {"label": "Plok"}).status_code == 404


def test_text_to_select_seeds_options_and_keeps_every_value(client, world):
    ctype = make_type(client, world, fields=[{"label": "Zub", "kind": "text"}])
    key = key_of(ctype, "Zub")
    cards = [make_card(client, world, ctype, f"C{i}", {key: v}) for i, v in enumerate(["zub", "plok", "zub", "", "vend"])]
    dry = change(client, world, ctype, key, {"kind": "select", "dry_run": True}).json()
    assert (dry["kept"], dry["lost"]) == (4, 0)
    body = change(client, world, ctype, key, {"kind": "select"}).json()
    assert body["field"]["options"] == ["zub", "plok", "vend"]
    assert field_of(client, world, ctype, key)["options"] == ["zub", "plok", "vend"]
    assert [get_card(client, world, c)["fields"][key] for c in cards] == ["zub", "plok", "zub", "", "vend"]


def test_multiselect_to_select_confirm_counts(client, world):
    ctype = make_type(client, world, fields=[{"label": "Zub", "kind": "multiselect", "options": ["a", "b"]}])
    key = key_of(ctype, "Zub")
    one = make_card(client, world, ctype, "One", {key: ["a"]})
    two = make_card(client, world, ctype, "Two", {key: ["b", "a"]})
    dry = change(client, world, ctype, key, {"kind": "select", "dry_run": True}).json()
    assert (dry["kept"], dry["confirm"], dry["lost"]) == (1, 1, 0)
    change(client, world, ctype, key, {"kind": "select"})
    assert get_card(client, world, one)["fields"][key] == "a"
    assert get_card(client, world, two)["fields"][key] == "b"


# --- option_op ---

@pytest.fixture
def select_setup(client, world):
    ctype = make_type(client, world, "Seltype", fields=[
        {"label": "Zub", "kind": "select", "options": ["a", "b", "c"], "option_colors": {"a": "tone-1"}},
        {"label": "Plok", "kind": "multiselect", "options": ["a", "b", "c"]}])
    sel, multi = key_of(ctype, "Zub"), key_of(ctype, "Plok")
    cards = [make_card(client, world, ctype, "Ca", {sel: "a", multi: ["a", "b"]}),
             make_card(client, world, ctype, "Cb", {sel: "b", multi: ["c"]}),
             make_card(client, world, ctype, "Cc", {sel: "", multi: []})]
    return ctype, sel, multi, cards


def test_option_add_with_color(client, world, select_setup):
    ctype, sel, _, _ = select_setup
    answer = options_op(client, world, ctype, sel, {"op": "add", "option": "vend", "color": "tone-2"})
    assert answer.status_code == 200, answer.text
    field = field_of(client, world, ctype, sel)
    assert field["options"] == ["a", "b", "c", "vend"]
    assert field["option_colors"] == {"a": "tone-1", "vend": "tone-2"}


def test_option_add_existing_or_empty_is_422(client, world, select_setup):
    ctype, sel, _, _ = select_setup
    assert options_op(client, world, ctype, sel, {"op": "add", "option": "a"}).status_code == 422
    assert options_op(client, world, ctype, sel, {"op": "add", "option": " "}).status_code == 422


def test_option_color_set_and_clear(client, world, select_setup):
    ctype, sel, _, _ = select_setup
    options_op(client, world, ctype, sel, {"op": "color", "option": "b", "color": "tone-3"})
    assert field_of(client, world, ctype, sel)["option_colors"] == {"a": "tone-1", "b": "tone-3"}
    options_op(client, world, ctype, sel, {"op": "color", "option": "a", "color": ""})
    assert field_of(client, world, ctype, sel)["option_colors"] == {"b": "tone-3"}


def test_invalid_color_is_422(client, world, select_setup):
    ctype, sel, _, _ = select_setup
    for color in ("red", "tone-9", "#12345"):
        assert options_op(client, world, ctype, sel, {"op": "color", "option": "a", "color": color}).status_code == 422, color
        assert options_op(client, world, ctype, sel, {"op": "add", "option": "vend", "color": color}).status_code == 422, color
    assert field_of(client, world, ctype, sel)["option_colors"] == {"a": "tone-1"}


def test_option_rename_follows_on_every_card(client, world, select_setup):
    ctype, sel, multi, cards = select_setup
    for key in (sel, multi):
        body = options_op(client, world, ctype, key, {"op": "rename", "option": "a", "to": "zub"})
        assert body.status_code == 200, body.text
        assert body.json()["cards_using"] == 1
    field = field_of(client, world, ctype, sel)
    assert field["options"] == ["zub", "b", "c"] and field["option_colors"] == {"zub": "tone-1"}
    assert get_card(client, world, cards[0])["fields"] == {sel: "zub", multi: ["zub", "b"]}
    assert get_card(client, world, cards[1])["fields"][sel] == "b"


def test_option_rename_errors_are_422(client, world, select_setup):
    ctype, sel, _, _ = select_setup
    assert options_op(client, world, ctype, sel, {"op": "rename", "option": "a", "to": "b"}).status_code == 422
    assert options_op(client, world, ctype, sel, {"op": "rename", "option": "a", "to": ""}).status_code == 422
    assert options_op(client, world, ctype, sel, {"op": "rename", "option": "zzz", "to": "q"}).status_code == 422


def test_option_remove_dry_run_applied_and_undo(client, world, select_setup):
    ctype, sel, multi, cards = select_setup
    dry = options_op(client, world, ctype, sel, {"op": "remove", "option": "a", "dry_run": True}).json()
    assert dry["cards_using"] == 1 and "undo" not in dry
    assert field_of(client, world, ctype, sel)["options"] == ["a", "b", "c"]
    done_sel = options_op(client, world, ctype, sel, {"op": "remove", "option": "a"}).json()
    done_multi = options_op(client, world, ctype, multi, {"op": "remove", "option": "b"}).json()
    assert done_sel["cards_using"] == 1 and done_multi["cards_using"] == 1
    field = field_of(client, world, ctype, sel)
    assert field["options"] == ["b", "c"] and field["option_colors"] == {}
    assert get_card(client, world, cards[0])["fields"] == {sel: "", multi: ["a"]}
    assert undo(client, world, done_multi["undo"]).json()["restored"] == 1
    assert get_card(client, world, cards[0])["fields"][multi] == ["a", "b"]
    assert get_card(client, world, cards[0])["fields"][sel] == ""
    assert field_of(client, world, ctype, multi)["options"] == ["a", "b", "c"]


def test_option_undo_restores_removed_option_and_value(client, world, select_setup):
    ctype, sel, _, cards = select_setup
    done = options_op(client, world, ctype, sel, {"op": "remove", "option": "b"}).json()
    assert get_card(client, world, cards[1])["fields"][sel] == ""
    assert undo(client, world, done["undo"]).status_code == 200
    assert get_card(client, world, cards[1])["fields"][sel] == "b"
    assert field_of(client, world, ctype, sel)["options"] == ["a", "b", "c"]


def test_option_op_on_a_non_select_or_unknown_op_is_422(client, world, select_setup, text_setup):
    ctype, sel, _, _ = select_setup
    assert options_op(client, world, ctype, sel, {"op": "plok", "option": "a"}).status_code == 422
    tctype, tkey, _, _ = text_setup
    assert options_op(client, world, tctype, tkey, {"op": "add", "option": "a"}).status_code == 422


# --- custom_to_type ---

@pytest.fixture
def custom_setup(client, world):
    ctype = make_type(client, world, fields=[{"label": "Zub", "kind": "text"}])
    holder = make_card(client, world, ctype, "Holder")
    others = [make_card(client, world, ctype, "Other1"), make_card(client, world, ctype, "Other2")]
    stranger_type = make_type(client, world, "Strangertype")
    stranger = make_card(client, world, stranger_type, "Stranger")
    saved = patch(client, world, holder, {
        "custom_properties": [{"id": "p1", "label": "Vend", "kind": "select", "options": ["a", "b"],
                               "option_colors": {"a": "tone-2"}, "value": "b"},
                              {"id": "p2", "label": "Keep", "kind": "text", "value": "zub"}],
        "property_columns": {"c:p1": 1}})
    assert saved["property_columns"] == {"c:p1": 1}
    return ctype, holder, others, stranger


def to_type(client, world, card, prop, **body):
    return client.post(api(world, f"/cards/{card['id']}/custom/{prop}/to-type"), json=body)


def test_custom_to_type_dry_run_changes_nothing(client, world, custom_setup):
    ctype, holder, others, _ = custom_setup
    answer = to_type(client, world, holder, "p1", dry_run=True)
    assert answer.status_code == 200, answer.text
    assert answer.json()["cards"] == 3 and "undo" not in answer.json()
    assert len(get_type(client, world, ctype)["fields"]) == 1
    assert [p["id"] for p in get_card(client, world, holder)["custom_properties"]] == ["p1", "p2"]


def test_custom_to_type_moves_the_property(client, world, custom_setup):
    ctype, holder, others, stranger = custom_setup
    before = {c["id"]: get_card(client, world, c)["properties"] for c in others}
    answer = to_type(client, world, holder, "p1")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    key = body["key"]
    field = field_of(client, world, ctype, key)
    assert (field["label"], field["kind"], field["options"], field["option_colors"]) == \
        ("Vend", "select", ["a", "b"], {"a": "tone-2"})
    card = get_card(client, world, holder)
    assert card["fields"][key] == "b"
    assert [p["id"] for p in card["custom_properties"]] == ["p2"]
    assert card["property_columns"] == {f"f:{key}": 1}
    assert key in card["properties"]
    for other in others:
        now = get_card(client, world, other)
        assert key in now["properties"] and now["properties"][:-1] == before[other["id"]]
    assert key not in get_card(client, world, stranger)["properties"]
    assert {c["id"] for c in body["cards_changed"]} == {holder["id"], others[0]["id"], others[1]["id"]}


def test_custom_to_type_errors(client, world, custom_setup):
    ctype, holder, _, _ = custom_setup
    patch(client, world, holder, {"custom_properties": [
        {"id": "p1", "label": "", "kind": "text", "value": "x"},
        {"id": "p2", "label": "zub", "kind": "text", "value": "y"}]})
    assert to_type(client, world, holder, "p1").status_code == 422
    assert to_type(client, world, holder, "p2").status_code == 422
    assert to_type(client, world, holder, "p2", dry_run=True).status_code == 422
    assert to_type(client, world, holder, "nope").status_code == 404
    assert len(get_type(client, world, ctype)["fields"]) == 1


def test_custom_to_type_undo(client, world, custom_setup):
    ctype, holder, others, _ = custom_setup
    original = get_card(client, world, holder)
    before = {c["id"]: get_card(client, world, c)["properties"] for c in others}
    done = to_type(client, world, holder, "p1").json()
    answer = undo(client, world, done["undo"])
    assert answer.status_code == 200, answer.text
    assert answer.json()["restored"] == 3 and answer.json()["skipped"] == []
    assert len(get_type(client, world, ctype)["fields"]) == 1
    card = get_card(client, world, holder)
    assert [p["id"] for p in card["custom_properties"]] == ["p1", "p2"]
    assert card["custom_properties"][0]["value"] == "b"
    assert card["property_columns"] == {"c:p1": 1}
    assert card["properties"] == original["properties"]
    for other in others:
        assert get_card(client, world, other)["properties"] == before[other["id"]]


# --- option lists ---

def test_option_lists(client, world):
    ctype = make_type(client, world, fields=[
        {"label": "Zub", "kind": "select", "options": ["a", "b"], "option_colors": {"a": "tone-1"}},
        {"label": "Plok", "kind": "multiselect", "options": ["c"]},
        {"label": "Text", "kind": "text"}])
    card = make_card(client, world, ctype, "Holder")
    patch(client, world, card, {"custom_properties": [
        {"id": "p1", "label": "Mine", "kind": "select", "options": ["x", "y"], "option_colors": {"x": "tone-4"}, "value": ""},
        {"id": "p2", "label": "Dup", "kind": "select", "options": ["a", "b"], "value": ""},
        {"id": "p3", "label": "Mine2", "kind": "multiselect", "options": ["x", "y"], "value": []},
        {"id": "p4", "label": "", "kind": "select", "options": ["q"], "value": ""},
        {"id": "p5", "label": "Plain", "kind": "text", "value": ""}]})
    answer = client.get(api(world, "/option-lists"))
    assert answer.status_code == 200, answer.text
    lists = [l for l in answer.json()["lists"] if l["source"] in ("Zubtype", "Holder")]
    assert lists[0] == {"label": "Zub", "source": "Zubtype", "options": ["a", "b"], "option_colors": {"a": "tone-1"}}
    assert lists[1]["label"] == "Plok" and lists[1]["options"] == ["c"]
    rest = lists[2:]
    assert [(l["label"], l["source"], l["options"]) for l in rest] == [("Mine", "Holder", ["x", "y"]), ("Property", "Holder", ["q"])]
    assert rest[0]["option_colors"] == {"x": "tone-4"}
    assert len({tuple(l["options"]) for l in lists}) == len(lists)


def test_custom_to_type_undo_removes_the_new_field_value(client, world, custom_setup):
    ctype, holder, others, _ = custom_setup
    done = to_type(client, world, holder, "p1").json()
    undo(client, world, done["undo"])
    assert done["key"] not in get_card(client, world, holder)["fields"]
