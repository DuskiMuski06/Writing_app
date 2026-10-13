"""S3: where a card appears (app/appearances.py), GET /cards/{id}/appearances and
the saved-filter conditions. Placeholder names only."""
import json

from app.storage import paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def card(client, world, title, type_="character"):
    return client.post(api(world, "/cards"), json={"type": type_, "title": title}).json()["id"]


def plan(client, world, title):
    doc = client.post(api(world, "/documents"), json={"kind": "plan", "title": title}).json()
    return doc["id"], api(world, f"/documents/{doc['id']}")


def chapter(client, url, **fields):
    return client.post(url + "/chapters", json=fields).json()["chapter_id"]


def scene(client, url, chapter_id, **fields):
    response = client.post(url + "/scenes", json={"chapter_id": chapter_id, **fields})
    assert response.status_code == 201, response.text
    return response.json()["scene_id"]


def appears(client, world, card_id):
    response = client.get(api(world, f"/cards/{card_id}/appearances"))
    assert response.status_code == 200, response.text
    return response.json()


def year(n):
    return {"era": "year", "year": n}


def setup(client, world):
    ada, varn, ilan = card(client, world, "Ada"), card(client, world, "Varn", "place"), card(client, world, "Ilan")
    plan_id, url = plan(client, world, "Book one")
    one, two, three = chapter(client, url, title="Arrival"), chapter(client, url), chapter(client, url, title="Road")
    s = {
        "a": scene(client, url, one, title="Gate", pov=ada, cards=[ada, ilan], start=year(40)),
        "b": scene(client, url, one, title="Bridge", place=varn, cards=[ilan], start=year(12)),
        "c": scene(client, url, two, title="Inn", place=ada),
        "d": scene(client, url, three, title="Ford", cards=[ada], start=year(5), end=year(6)),
    }
    return {"ada": ada, "varn": varn, "ilan": ilan, "plan": plan_id, "url": url, "chapters": [one, two, three], "s": s}


def test_roles_order_first_and_last(client, world):
    w = setup(client, world)
    found = appears(client, world, w["ada"])
    assert found["card_id"] == w["ada"] and found["timelines"] == []
    [book] = found["plans"]
    assert (book["doc_id"], book["title"], book["chapter_count"], book["scene_count"]) == (w["plan"], "Book one", 3, 4)
    assert [(x["number"], x["title"], x["roles"]) for x in book["scenes"]] == [
        ("1.1", "Gate", ["pov", "present"]),  # several roles in one scene
        ("2.1", "Inn", ["place"]),             # a card can be a place too
        ("3.1", "Ford", ["present"])]
    assert book["scenes"][0]["chapter_label"] == "Chapter 1: Arrival" and book["scenes"][1]["chapter_label"] == "Chapter 2"
    assert (book["count"], book["chapters_with"]) == (3, 3)
    assert book["presence"] == [{"roles": ["pov", "present"], "scenes": 1}, {"roles": ["place"], "scenes": 1},
                                {"roles": ["present"], "scenes": 1}]
    assert (book["first"]["title"], book["last"]["title"]) == ("Gate", "Ford")
    # Story time: by start date (Ford in year 5, Gate in year 40); Inn is undated.
    assert (book["first_story"]["title"], book["last_story"]["title"], book["undated"]) == ("Ford", "Gate", 1)

    ilan = appears(client, world, w["ilan"])["plans"][0]
    assert [x["title"] for x in ilan["scenes"]] == ["Gate", "Bridge"] and ilan["presence"][1:] == [None, None]
    assert ilan["presence"][0] == {"roles": ["present"], "scenes": 2} and ilan["chapters_with"] == 1
    assert (ilan["first_story"]["title"], ilan["last_story"]["title"]) == ("Bridge", "Gate")
    varn = appears(client, world, w["varn"])["plans"][0]
    assert [(x["title"], x["roles"]) for x in varn["scenes"]] == [("Bridge", ["place"])]
    # No dated scene: no first or last in story time.
    client.patch(w["url"] + f"/scenes/{w['s']['b']}", json={"start": None})
    varn = appears(client, world, w["varn"])["plans"][0]
    assert varn["first_story"] is None and varn["last_story"] is None and varn["undated"] == 1


def test_several_plans_and_nothing(client, world):
    w = setup(client, world)
    other_id, other = plan(client, world, "A prequel")  # sorts first
    scene(client, other, chapter(client, other), title="Before", cards=[w["ada"]])
    assert [p["title"] for p in appears(client, world, w["ada"])["plans"]] == ["A prequel", "Book one"]
    alone = card(client, world, "Kalud", "place")
    assert appears(client, world, alone) == {"card_id": alone, "plans": [], "timelines": []}
    assert client.get(api(world, "/cards/nope/appearances")).status_code == 404


def test_timeline_entries_about_or_placed_at_the_card(client, world, data_dir):
    w = setup(client, world)
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "History"}).json()
    turl = api(world, f"/documents/{timeline['id']}")
    entry = client.post(turl + "/entries", json={"card_id": w["ada"], "start": year(3)}).json()["entry_id"]
    found = appears(client, world, w["ada"])["timelines"]
    assert [(t["doc_title"], t["title"], t["roles"]) for t in found] == [("History", "Ada", ["about"])]
    # place_id (added to entries in S4) counts too: written here by hand.
    path = paths.document_file(world["id"], timeline["id"])
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["data"]["entries"][0]["place_id"] = w["varn"]
    path.write_text(json.dumps(stored), encoding="utf-8")
    assert [t["roles"] for t in appears(client, world, w["varn"])["timelines"]] == [["place"]]
    assert entry


def test_the_answer_follows_every_change(client, world, data_dir):
    w = setup(client, world)
    assert len(appears(client, world, w["ilan"])["plans"][0]["scenes"]) == 2
    # A scene edit through the app.
    client.patch(w["url"] + f"/scenes/{w['s']['c']}", json={"pov": w["ilan"]})
    assert [x["title"] for x in appears(client, world, w["ilan"])["plans"][0]["scenes"]] == ["Gate", "Bridge", "Inn"]
    # A move changes the order and the numbers.
    client.post(w["url"] + f"/scenes/{w['s']['b']}/move", json={"chapter_id": w["chapters"][2], "index": 0})
    assert [x["number"] for x in appears(client, world, w["ilan"])["plans"][0]["scenes"]] == ["1.1", "2.1", "3.1"]
    # A hand-edited plan file, with an id that doesn't exist.
    path = paths.document_file(world["id"], w["plan"])
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["data"]["chapters"][0]["scenes"][0]["cards"] = ["ghost", w["varn"]]
    stored["data"]["chapters"][0]["scenes"][0]["pov"] = ""
    path.write_text(json.dumps(stored), encoding="utf-8")
    assert [x["title"] for x in appears(client, world, w["varn"])["plans"][0]["scenes"]] == ["Gate", "Bridge"]
    assert [x["title"] for x in appears(client, world, w["ada"])["plans"][0]["scenes"]] == ["Inn", "Ford"]
    assert client.get(api(world, "/cards/ghost/appearances")).status_code == 404
    # The calendar: positions follow it (a new first era puts the old one later).
    client.put(api(world, "/calendar"), json={"eras": [{"id": "dawn", "name": "Dawn", "length": 100}, {"id": "year", "name": "Year"}]})
    ada = appears(client, world, w["ada"])["plans"][0]
    assert ada["first_story"]["title"] == "Ford"
    client.patch(w["url"] + f"/scenes/{w['s']['c']}", json={"start": {"era": "dawn", "year": 50}})
    assert appears(client, world, w["ada"])["plans"][0]["first_story"]["title"] == "Inn"
    # Deleting a card: gone from the answer, and the card's own is a 404.
    client.delete(api(world, f"/cards/{w['ilan']}"))
    assert client.get(api(world, f"/cards/{w['ilan']}/appearances")).status_code == 404
    # Deleting the plan.
    client.delete(w["url"])
    assert appears(client, world, w["ada"])["plans"] == []


def test_filter_conditions(client, world):
    w = setup(client, world)
    alone = card(client, world, "Kalud", "place")
    other_id, other = plan(client, world, "Book two")
    scene(client, other, chapter(client, other), cards=[w["varn"]])

    def ids(**spec):
        answer = client.post(api(world, "/filter"), json={"spec": spec}).json()
        return {row["id"] for row in answer["rows"]}, answer["problems"]

    assert ids(plans="none") == ({alone}, [])
    assert ids(plans="in", plan_id=w["plan"])[0] == {w["ada"], w["ilan"], w["varn"]}
    assert ids(plans="in", plan_id=other_id)[0] == {w["varn"]}
    rows, problems = ids(plans="in", plan_id="gone-plan")
    assert len(rows) == 4 and problems == [{"key": "plan_id", "id": "gone-plan", "message": "That story plan no longer exists."}]
    # Saved, the filter keeps the condition.
    saved = client.post(api(world, "/documents"), json={"kind": "filter", "title": "Unused", "data": {"plans": "none"}}).json()
    assert saved["data"]["plans"] == "none" and saved["data"]["plan_id"] == ""
    assert {r["id"] for r in client.get(api(world, f"/documents/{saved['id']}/results")).json()["rows"]} == {alone}
    assert client.post(api(world, "/filter"), json={"spec": {"plans": "maybe"}}).status_code == 422
