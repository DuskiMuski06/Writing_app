import json

from app import migrations
from app.models import Calendar
from app.schema_upgrade import DEFAULT_CALENDAR, GREGORIAN_CALENDAR
from app.world_calendar import clean_date, format_date, position

AGES = Calendar.model_validate({
    "eras": [
        {"id": "fa", "name": "First Age", "short": "FA", "length": 1200, "counts": "up"},
        {"id": "sa", "name": "Second Age", "short": "", "length": None, "counts": "up"},
    ],
    "months": [{"name": "Thawmonth", "days": 30}, {"name": "Highsun", "days": 60}],
})
GREGORIAN = Calendar.model_validate(GREGORIAN_CALENDAR)


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def test_positions_follow_eras_months_and_counting_down():
    assert position(AGES, {"era": "fa", "year": 1}) == 0
    assert position(AGES, {"era": "sa", "year": 1}) == 1200
    assert position(AGES, {"era": "sa", "year": 340, "month": 2, "day": 1}) == 1200 + 339 + 30 / 90
    # 1 BCE comes right before 1 CE; 2 BCE before that.
    assert position(GREGORIAN, {"era": "bce", "year": 2}) < position(GREGORIAN, {"era": "bce", "year": 1}) < position(GREGORIAN, {"era": "ce", "year": 1})
    assert position(AGES, {"era": "gone", "year": 5}) is None


def test_formatting():
    assert format_date(AGES, {"era": "fa", "year": 12}) == "12 FA"
    assert format_date(AGES, {"era": "sa", "year": 340, "month": 1, "day": 12, "approx": True}) == "c. 12 Thawmonth 340, Second Age"
    single = Calendar.model_validate(DEFAULT_CALENDAR)
    assert format_date(single, {"era": "year", "year": 340}) == "Year 340"
    assert format_date(AGES, {"era": "gone", "year": 5}) == "5 (unknown era)"


def test_date_checks():
    assert clean_date(AGES, {"era": "sa", "year": "340", "month": 2, "day": 60, "approx": 1}) == (
        {"era": "sa", "year": 340, "month": 2, "day": 60, "approx": True}, None)
    assert clean_date(AGES, None) == (None, None)
    assert "only lasts 1200 years" in clean_date(AGES, {"era": "fa", "year": 1201}, "Born")[1]
    assert "Highsun has 60 days" in clean_date(AGES, {"era": "sa", "year": 3, "month": 2, "day": 61})[1]
    assert "needs a month" in clean_date(AGES, {"era": "sa", "year": 3, "day": 4})[1]
    assert "whole number" in clean_date(AGES, {"era": "sa", "year": 0})[1]
    assert "isn't in this world's calendar" in clean_date(AGES, {"era": "x", "year": 3})[1]


def test_new_world_has_default_calendar_and_old_worlds_get_one(client, world, data_dir):
    assert client.get(api(world, "/calendar")).json() == DEFAULT_CALENDAR
    assert client.get(api(world, "/workspace")).json()["calendar"] == DEFAULT_CALENDAR
    old = data_dir / "w-old"
    (old / "cards").mkdir(parents=True)
    (old / "world.json").write_text(json.dumps({"id": "w-old", "name": "Old", "card_types": [], "relation_types": []}), encoding="utf-8")
    assert len(migrations.migrate()) == 1
    assert json.loads((old / "world.json").read_text(encoding="utf-8"))["calendar"] == DEFAULT_CALENDAR


def test_calendar_put_validates_and_keeps_era_ids(client, world):
    url = api(world, "/calendar")
    saved = client.put(url, json={"eras": [
        {"id": "year", "name": "First Age", "short": "FA", "length": 1200},
        {"name": "Second Age", "short": "SA"},
    ], "months": [{"name": "Thawmonth", "days": 30}]})
    assert saved.status_code == 200, saved.text
    assert [e["id"] for e in saved.json()["eras"]] == ["year", "second-age"]  # the renamed era keeps its id
    bad = client.put(url, json={"eras": [{"name": "Open", "short": ""}, {"name": "After", "length": 5}], "months": [{"name": "", "days": 0}]})
    assert bad.status_code == 422
    errors = bad.json()["detail"]["errors"]
    assert {"eras.0.length", "months.0.name", "months.0.days"} <= set(errors)
    down = client.put(url, json={"eras": [{"name": "Before", "counts": "down"}]})
    assert "eras.0.length" in down.json()["detail"]["errors"]
    assert "eras" in client.put(url, json={"eras": []}).json()["detail"]["errors"]


def _dated_card(client, world):
    response = client.post(api(world, "/card-types"), json={
        "name": "Hero", "fields": [{"label": "Born", "kind": "world_date"}]})
    assert response.status_code == 201, response.text
    card = client.post(api(world, "/cards"), json={"type": response.json()["id"], "title": "Ada"}).json()
    return card, response.json()["fields"][0]["key"]


def test_world_date_field_is_checked_against_the_calendar(client, world):
    card, key = _dated_card(client, world)
    url = api(world, f"/cards/{card['id']}")
    ok = client.patch(url, json={"fields": {key: {"era": "year", "year": "340", "approx": True}}})
    assert ok.status_code == 200, ok.text
    assert ok.json()["fields"][key] == {"era": "year", "year": 340, "approx": True}
    bad = client.patch(url, json={"fields": {key: {"era": "year", "year": 3, "month": 1}}})
    assert bad.status_code == 422 and "no month 1" in bad.json()["detail"]["errors"][f"fields.{key}"]
    cleared = client.patch(url, json={"fields": {key: None}})
    assert cleared.status_code == 200 and cleared.json()["fields"][key] is None


def test_calendar_page_preset_and_broken_date_warning(client, world):
    card, key = _dated_card(client, world)
    client.patch(api(world, f"/cards/{card['id']}"), json={"fields": {key: {"era": "year", "year": 900}}})
    page = f"/worlds/{world['id']}/calendar"
    assert "Used by 1 date" in client.get(page).text
    preset = client.post(page, data={"preset": "gregorian"})
    assert preset.status_code == 200 and "January" in preset.text and "Gregorian calendar loaded" in preset.text
    assert client.get(api(world, "/calendar")).json() == DEFAULT_CALENDAR  # loading a preset saves nothing

    shorter = {"era_rows": ["a"], "era-a-id": "year", "era-a-name": "Year", "era-a-length": "", "era-a-counts": "up",
               "month_rows": ["m"], "month-m-name": "Thawmonth", "month-m-days": "30"}
    fine = client.post(page, data=shorter, follow_redirects=False)
    assert fine.status_code == 303 and fine.headers["location"].endswith("?saved=calendar#calendar")

    capped = {**shorter, "era-a-length": "500"}
    warned = client.post(page, data=capped)
    assert warned.status_code == 409 and "1 date wouldn't fit" in warned.text and "Ada" in warned.text
    assert client.get(api(world, "/calendar")).json()["eras"][0]["length"] is None  # not saved yet
    confirmed = client.post(page, data={**capped, "confirm": "1"}, follow_redirects=False)
    assert confirmed.status_code == 303
    assert client.get(api(world, "/calendar")).json()["eras"][0]["length"] == 500
    listing = client.get(f"/worlds/{world['id']}/types").text
    assert "500 years" in listing and "Dates look like" in listing
