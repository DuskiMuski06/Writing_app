"""The card type form's "Subtype of" picker and the types list grouping subtypes."""
import html
import re


def _form(name, parent=None):
    data = {"name": name, "icon": "", "description": "", "tone": "0", "color": ""}
    if parent is not None:
        data["parent"] = parent
    return data


def _types(client, world):
    return {t["name"]: t for t in client.get(f"/api/worlds/{world['id']}/card-types").json()}


def _make(client, world, name, parent=None):
    r = client.post(f"/worlds/{world['id']}/types", data=_form(name, parent), follow_redirects=False)
    assert r.status_code == 303, r.text
    return _types(client, world)[name]


def _select(page):
    m = re.search(r'<select id="parent".*?</select>', page, re.S)
    return m.group(0) if m else None


def test_create_with_parent_is_stored(client, world):
    zub = _make(client, world, "Zub")
    plok = _make(client, world, "Plok", zub["id"])
    assert plok["parent"] == zub["id"]


def test_form_lists_only_other_top_level_types(client, world):
    zub = _make(client, world, "Zub")
    plok = _make(client, world, "Plok", zub["id"])
    page = client.get(f"/worlds/{world['id']}/types/{plok['id']}").text
    values = re.findall(r'<option value="([^"]*)"', _select(page))
    assert values[0] == "" and "None (a top-level type)" in page
    assert zub["id"] in values and plok["id"] not in values
    assert "character" in values
    assert re.search(rf'<option value="{zub["id"]}"\s+selected', page)


def test_type_with_subtypes_shows_disabled_select_and_keeps_parent(client, world):
    zub = _make(client, world, "Zub")
    _make(client, world, "Plok", zub["id"])
    page = client.get(f"/worlds/{world['id']}/types/{zub['id']}").text
    assert re.search(r"<select[^>]*\sdisabled", _select(page))
    assert "This type has subtypes, so it can&#39;t be one." in page or "This type has subtypes, so it can't be one." in page
    r = client.post(f"/worlds/{world['id']}/types/{zub['id']}", data=_form("Zub"), follow_redirects=False)
    assert r.status_code == 303
    assert not _types(client, world)["Zub"]["parent"]


def test_parent_that_is_a_subtype_is_refused(client, world):
    zub = _make(client, world, "Zub")
    plok = _make(client, world, "Plok", zub["id"])
    r = client.post(f"/worlds/{world['id']}/types", data=_form("Wex", plok["id"]))
    assert r.status_code == 422
    assert "itself a subtype" in html.unescape(r.text)


def test_built_in_type_cannot_have_a_parent(client, world):
    zub = _make(client, world, "Zub")
    page = client.get(f"/worlds/{world['id']}/types/character").text
    assert _select(page) is None
    r = client.post(f"/worlds/{world['id']}/types/character", data=_form("Character", zub["id"]))
    assert r.status_code == 422
    assert "A built-in type can&#39;t be a subtype." in r.text or "A built-in type can't be a subtype." in r.text


def test_list_page_nests_subtype_under_parent(client, world):
    zub = _make(client, world, "Zub")
    plok = _make(client, world, "Plok", zub["id"])
    page = client.get(f"/worlds/{world['id']}/types").text
    zub_at = page.index(f'id="type-{zub["id"]}"')
    plok_at = page.index(f'id="type-{plok["id"]}"')
    nested = page.index('class="type-list subtype-list"')
    assert zub_at < nested < plok_at
    assert "Subtype of Zub" in page
    assert page.count("Subtype of Zub") == 1
