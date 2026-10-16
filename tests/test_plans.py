import json
import threading

from app import plans
from app.storage import paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def setup(client, world):
    client.put(api(world, "/calendar"), json={"eras": [
        {"id": "year", "name": "First Age", "short": "FA", "length": 1200},
        {"name": "Second Age", "short": "SA"}], "months": [{"name": "Thawmonth", "days": 30}]})
    plan = client.post(api(world, "/documents"), json={
        "kind": "plan", "title": "Book one",
        "data": {"chapters": [{"id": "x", "scenes": []}], "statuses": ["Sneaky"]}}).json()
    cards = [client.post(api(world, "/cards"), json={"type": "place", "title": t}).json()["id"] for t in ("Ada", "Varn", "Ilan")]
    return plan, api(world, f"/documents/{plan['id']}"), cards


def chapter(client, url, **fields):
    response = client.post(url + "/chapters", json=fields)
    assert response.status_code == 201, response.text
    return response.json()["chapter_id"]


def scene(client, url, chapter_id, **fields):
    response = client.post(url + "/scenes", json={"chapter_id": chapter_id, **fields})
    assert response.status_code == 201, response.text
    return response.json()["scene_id"]


def layout(doc):
    """[[scene title, ...] per chapter]"""
    return [[s["title"] for s in c["scenes"]] for c in doc["data"]["chapters"]]


def test_a_plan_starts_empty_with_the_default_statuses(client, world):
    plan, url, _ = setup(client, world)
    assert plan["kind"] == "plan"
    assert plan["data"] == {"statuses": ["Idea", "Outlined", "Drafted", "Revised", "Done"], "chapters": [],
                            "view": "board", "order": "telling", "hidden_statuses": [], "matrix_type": "", "matrix_tag": "",
                            "matrix_filter": "", "matrix_sort": "first", "matrix_gaps": False,
                            "matrix_written": True}
    # The planner's settings change through the ordinary PATCH.
    changed = client.patch(url, json={"data": {"view": "outline", "order": "story", "hidden_statuses": ["Done", ""]}})
    assert changed.status_code == 200 and changed.json()["data"]["order"] == "story"
    assert client.patch(url, json={"data": {"view": "spreadsheet"}}).status_code == 422
    # Chapters and statuses change only through their endpoints.
    assert client.patch(url, json={"data": {"chapters": []}}).status_code == 422
    assert client.patch(url, json={"data": {"statuses": ["A"]}}).status_code == 422
    assert client.patch(url, json={"title": "Book 1"}).json()["title"] == "Book 1"
    listed = [d for d in client.get(api(world, "/documents")).json() if d["kind"] == "plan"]
    assert [d["title"] for d in listed] == ["Book 1"]
    hits = client.get(api(world, "/search"), params={"q": "book 1"}).json()["hits"]
    assert [(h["kind"], h["doc_kind"], h["subtitle"]) for h in hits] == [("doc", "plan", "Story plan")]
    # Several plans per world.
    client.post(api(world, "/documents"), json={"kind": "plan", "title": "Book two"})
    assert len([d for d in client.get(api(world, "/documents")).json() if d["kind"] == "plan"]) == 2
    # Plan endpoints on another kind of document are 404.
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "T"}).json()
    assert client.post(api(world, f"/documents/{timeline['id']}/chapters"), json={}).status_code == 404


def test_chapters_are_added_edited_moved_and_deleted(client, world, monkeypatch):
    _, url, _ = setup(client, world)
    first = chapter(client, url, title="  The   start ")
    last = chapter(client, url)  # a title is optional
    middle = chapter(client, url, title="Middle", index=1)
    doc = client.get(url).json()
    assert [c["title"] for c in doc["data"]["chapters"]] == ["The start", "Middle", ""]

    edited = client.patch(url + f"/chapters/{last}", json={"title": "End", "note": "line\r\nline  "})
    assert edited.status_code == 200 and edited.json()["chapter_id"] == last
    assert edited.json()["document"]["data"]["chapters"][2] == {"id": last, "title": "End", "note": "line\nline", "scenes": []}
    refused = client.patch(url + f"/chapters/{last}", json={"title": "x" * 201, "colour": "red"})
    assert set(refused.json()["detail"]["errors"]) == {"title", "colour"}
    assert client.get(url).json()["data"]["chapters"][2]["title"] == "End"  # nothing saved

    moved = client.post(url + f"/chapters/{last}/move", json={"index": 0}).json()["document"]
    assert [c["id"] for c in moved["data"]["chapters"]] == [last, first, middle]
    assert client.post(url + f"/chapters/{last}/move", json={}).status_code == 422
    assert client.post(url + f"/chapters/{last}/move", json={"index": 99}).json()["document"]["data"]["chapters"][-1]["id"] == last

    scene(client, url, middle, title="Kept with its chapter")
    gone = client.delete(url + f"/chapters/{middle}").json()
    assert gone["removed"]["id"] == middle and [s["title"] for s in gone["removed"]["scenes"]] == ["Kept with its chapter"]
    assert [c["id"] for c in gone["document"]["data"]["chapters"]] == [first, last]
    assert client.delete(url + f"/chapters/{middle}").status_code == 404
    assert client.patch(url + f"/chapters/{middle}", json={"title": "x"}).status_code == 404

    monkeypatch.setattr(plans, "MAX_CHAPTERS", 2)
    full = client.post(url + "/chapters", json={})
    assert full.status_code == 422 and "chapters" in full.json()["detail"]["errors"]


def test_scenes_are_checked(client, world, monkeypatch):
    _, url, (ada, varn, ilan) = setup(client, world)
    c = chapter(client, url)
    added = client.post(url + "/scenes", json={
        "chapter_id": c, "title": "Arrival", "pov": ada, "place": varn, "cards": [ada, ilan, ilan, ""],
        "start": {"era": "year", "year": "112"}, "end": {"era": "year", "year": 113}, "note": " a\r\nb "})
    assert added.status_code == 201, added.text
    stored = added.json()["document"]["data"]["chapters"][0]["scenes"][0]
    assert stored == {"id": added.json()["scene_id"], "title": "Arrival", "note": "a\nb", "status": "Idea",
                      "pov": ada, "place": varn, "cards": [ada, ilan],  # duplicates and blanks dropped
                      "start": {"era": "year", "year": 112}, "end": {"era": "year", "year": 113}}
    assert added.json()["problems"] == []
    assert scene(client, url, c)  # every field is optional

    def errors(**fields):
        response = client.post(url + "/scenes", json={"chapter_id": c, **fields})
        assert response.status_code == 422, response.text
        return response.json()["detail"]["errors"]

    assert errors(pov="nope", place="nope", cards=[ada, "nope"]) == {
        "pov": "That card doesn't exist.", "place": "That card doesn't exist.", "cards": "That card doesn't exist."}
    assert errors(pov=3)["pov"] == "The point of view must be a card id."
    assert errors(cards="x")["cards"] == "Cards present must be a list of card ids."
    assert errors(status="Nope")["status"] == "That status isn't in this plan's list."
    assert errors(colour="red") == {"colour": "'colour' isn't part of a scene."}
    assert errors(title="x" * 201, note="x" * 20_001).keys() == {"title", "note"}
    # Dates follow the timeline's rules exactly (timelines.clean_span).
    assert errors(start={"era": "year", "year": 1300})["start"].startswith("Start: the First Age only lasts")
    assert errors(end={"era": "year", "year": 3})["end"] == "An end needs a start."
    assert errors(start={"era": "second-age", "year": 9}, end={"era": "year", "year": 9})["end"] == "The end comes before the start."
    assert errors(start={"era": "year", "year": 1, "day": 3})["start"] == "Start: a day needs a month."
    monkeypatch.setattr(plans, "MAX_PRESENT", 2)
    assert errors(cards=[ada, varn, ilan])["cards"] == "A scene can list at most 2 cards present."

    assert client.post(url + "/scenes", json={"title": "x"}).json()["detail"]["errors"] == {"chapter_id": "A scene needs a chapter."}
    assert client.post(url + "/scenes", json={"chapter_id": "nope"}).status_code == 404
    assert len(client.get(url).json()["data"]["chapters"][0]["scenes"]) == 2  # refusals saved nothing


def test_scenes_are_edited_and_deleted(client, world):
    _, url, (ada, varn, _) = setup(client, world)
    c = chapter(client, url)
    s = scene(client, url, c, title="One", pov=ada)
    edited = client.patch(url + f"/scenes/{s}", json={"status": "Drafted", "place": varn, "pov": None})
    assert edited.status_code == 200
    stored = edited.json()["document"]["data"]["chapters"][0]["scenes"][0]
    assert (stored["title"], stored["status"], stored["pov"], stored["place"]) == ("One", "Drafted", "", varn)
    assert client.patch(url + f"/scenes/{s}", json={"pov": "nope"}).status_code == 422
    assert client.patch(url + "/scenes/nope", json={"title": "x"}).status_code == 404
    gone = client.delete(url + f"/scenes/{s}").json()
    assert (gone["removed"]["id"], gone["chapter_id"], gone["index"]) == (s, c, 0)
    assert layout(gone["document"]) == [[]]
    assert client.delete(url + f"/scenes/{s}").status_code == 404


def test_scenes_move_within_and_across_chapters(client, world):
    _, url, _ = setup(client, world)
    one, two = chapter(client, url), chapter(client, url)
    a, b, c = (scene(client, url, one, title=t) for t in "ABC")
    d = scene(client, url, two, title="D")
    e = scene(client, url, one, title="E", index=0)
    assert layout(client.get(url).json()) == [["E", "A", "B", "C"], ["D"]]

    def move(scene_id, **body):
        response = client.post(url + f"/scenes/{scene_id}/move", json=body)
        assert response.status_code == 200, response.text
        return layout(response.json()["document"])

    assert move(c, index=0) == [["C", "E", "A", "B"], ["D"]]                    # its own chapter by default
    assert move(e, index=3) == [["C", "A", "B", "E"], ["D"]]                    # the index counts without it
    assert move(a, chapter_id=two, index=0) == [["C", "B", "E"], ["A", "D"]]
    assert move(b, chapter_id=two, index=99) == [["C", "E"], ["A", "D", "B"]]   # clamped to the end
    assert move(d, chapter_id=one, index=-5) == [["D", "C", "E"], ["A", "B"]]  # clamped to the start
    assert client.post(url + f"/scenes/{d}/move", json={"chapter_id": "nope", "index": 0}).status_code == 404
    assert client.post(url + f"/scenes/{d}/move", json={"chapter_id": two}).status_code == 422
    assert client.post(url + f"/scenes/{d}/move", json={"index": True}).status_code == 422
    assert layout(client.get(url).json()) == [["D", "C", "E"], ["A", "B"]]


def test_a_scene_is_duplicated_just_after_itself(client, world, monkeypatch):
    _, url, (ada, varn, _) = setup(client, world)
    c = chapter(client, url)
    first = scene(client, url, c, title="One", cards=[ada, varn], start={"era": "year", "year": 5}, status="Revised")
    scene(client, url, c, title="Two")
    copied = client.post(url + f"/scenes/{first}/duplicate")
    assert copied.status_code == 201
    scenes = copied.json()["document"]["data"]["chapters"][0]["scenes"]
    assert [s["title"] for s in scenes] == ["One", "One", "Two"]
    assert copied.json()["scene_id"] == scenes[1]["id"] != first
    assert {k: v for k, v in scenes[1].items() if k != "id"} == {k: v for k, v in scenes[0].items() if k != "id"}
    client.patch(url + f"/scenes/{scenes[1]['id']}", json={"cards": [ada]})
    assert client.get(url).json()["data"]["chapters"][0]["scenes"][0]["cards"] == [ada, varn]  # not shared

    monkeypatch.setattr(plans, "MAX_SCENES", 3)
    assert client.post(url + f"/scenes/{first}/duplicate").status_code == 422
    assert client.post(url + "/scenes", json={"chapter_id": c}).status_code == 422


def test_status_list_renames_and_removals(client, world):
    _, url, _ = setup(client, world)
    c = chapter(client, url)
    idea = scene(client, url, c, title="I")
    drafted = scene(client, url, c, title="D", status="Drafted")
    done = scene(client, url, c, title="X", status="Done")

    answer = client.put(url + "/statuses", json={"statuses": ["Seed", "Outlined", "Drafted", "Finished"],
                                                 "renames": {"Idea": "Seed", "Revised": "Finished"}})
    assert answer.status_code == 200, answer.text
    assert answer.json()["renamed"] == 1  # only the Idea scene; nothing was Revised
    data = answer.json()["document"]["data"]
    assert data["statuses"] == ["Seed", "Outlined", "Drafted", "Finished"]
    assert [s["status"] for s in data["chapters"][0]["scenes"]] == ["Seed", "Drafted", "Done"]  # "Done" removed, kept

    # A scene keeps a removed status through other edits, but can't take it up anew.
    assert client.patch(url + f"/scenes/{done}", json={"title": "X2", "status": "Done"}).status_code == 200
    assert client.patch(url + f"/scenes/{drafted}", json={"status": "Done"}).status_code == 422
    assert client.patch(url + f"/scenes/{done}", json={"status": "Finished"}).status_code == 200
    assert client.patch(url + f"/scenes/{done}", json={"status": "Done"}).status_code == 422  # now gone for it too
    assert scene(client, url, c) and client.get(url).json()["data"]["chapters"][0]["scenes"][-1]["status"] == "Seed"

    def errors(body):
        response = client.put(url + "/statuses", json=body)
        assert response.status_code == 422, response.text
        return response.json()["detail"]["errors"]

    assert errors({"statuses": []}) == {"statuses": "A plan needs at least one status."}
    assert errors({"statuses": ["Seed", "  ", "séed", "x" * 41]}) == {
        "statuses.1": "A status needs a name.", "statuses.2": "That status is already in the list.",
        "statuses.3": "Statuses can be at most 40 characters."}
    assert errors({"statuses": [f"S{i}" for i in range(21)]}) == {"statuses": "At most 20 statuses."}
    assert errors({"statuses": ["A"], "renames": {"Seed": "B"}}) == {"renames": "A status can only be renamed to one in the list."}
    assert errors({"statuses": ["A"], "colour": 1}) == {"colour": "'colour' can't be changed here."}
    assert client.get(url).json()["data"]["statuses"] == ["Seed", "Outlined", "Drafted", "Finished"]
    assert idea  # (used above through the rename)


def test_deleting_a_card_takes_it_out_of_every_scene(client, world):
    plan, url, (ada, varn, ilan) = setup(client, world)
    c = chapter(client, url)
    scene(client, url, c, title="Both", pov=ada, place=ada, cards=[varn, ada, ilan])
    scene(client, url, c, title="Other", pov=varn, cards=[ilan])
    other = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Book two"}).json()
    untouched = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Book three"}).json()
    other_url = api(world, f"/documents/{other['id']}")
    scene(client, other_url, chapter(client, other_url), cards=[ada])
    revision = client.get(api(world, f"/documents/{untouched['id']}")).json()["revision"]

    assert client.delete(api(world, f"/cards/{ada}")).status_code == 200  # moved to the trash (B3)
    scenes = client.get(url).json()["data"]["chapters"][0]["scenes"]
    assert [(s["title"], s["pov"], s["place"], s["cards"]) for s in scenes] == [
        ("Both", "", "", [varn, ilan]), ("Other", varn, "", [ilan])]
    assert client.get(other_url).json()["data"]["chapters"][0]["scenes"][0]["cards"] == []
    # A plan that never named the card isn't rewritten.
    assert client.get(api(world, f"/documents/{untouched['id']}")).json()["revision"] == revision


def test_unknown_card_ids_on_disk_are_kept_flagged_and_never_crash(client, world, data_dir):
    plan, url, (ada, varn, _) = setup(client, world)
    c = chapter(client, url)
    s = scene(client, url, c, title="One")
    path = paths.document_file(world["id"], plan["id"])
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["data"]["chapters"][0]["scenes"][0].update(pov="ghost", place=varn, cards=["ghost", ada, "shade"])
    path.write_text(json.dumps(stored), encoding="utf-8")

    assert client.get(url).status_code == 200
    answer = client.patch(url + f"/scenes/{s}", json={"title": "One, edited"})
    assert answer.status_code == 200
    assert answer.json()["problems"] == [
        {"chapter_id": c, "scene_id": s, "role": "pov", "card_id": "ghost"},
        {"chapter_id": c, "scene_id": s, "role": "cards", "card_id": "ghost"},
        {"chapter_id": c, "scene_id": s, "role": "cards", "card_id": "shade"}]
    # Ids already there may stay; a new unknown id can't be added.
    assert client.patch(url + f"/scenes/{s}", json={"cards": ["ghost", ada]}).status_code == 200
    assert client.patch(url + f"/scenes/{s}", json={"cards": ["ghost", "shade"]}).status_code == 422  # shade was dropped
    assert client.patch(url + f"/scenes/{s}", json={"pov": "ghost"}).status_code == 200
    assert client.patch(url + f"/scenes/{s}", json={"place": "ghost"}).status_code == 422
    # Other writes and the card sweep go through as usual.
    assert client.post(url + f"/scenes/{s}/duplicate").status_code == 201
    assert client.delete(api(world, f"/cards/{ada}")).status_code == 200  # moved to the trash (B3)
    scenes = client.get(url).json()["data"]["chapters"][0]["scenes"]
    assert [x["cards"] for x in scenes] == [["ghost"], ["ghost"]] and scenes[0]["pov"] == "ghost"
    assert client.get(api(world, "/documents")).status_code == 200


def test_duplicating_a_plan_copies_everything(client, world):
    plan, url, (ada, _, _) = setup(client, world)
    c = chapter(client, url, title="One")
    scene(client, url, c, title="A", pov=ada)
    client.put(url + "/statuses", json={"statuses": ["Raw", "Done"]})
    copy = client.post(url + "/duplicate").json()
    assert copy["kind"] == "plan" and copy["title"] == "Copy of Book one" and copy["id"] != plan["id"]
    assert copy["data"] == client.get(url).json()["data"]
    copy_url = api(world, f"/documents/{copy['id']}")
    client.post(copy_url + "/chapters", json={"title": "Only in the copy"})
    assert [ch["title"] for ch in client.get(url).json()["data"]["chapters"]] == ["One"]


def test_two_windows_adding_at_once_lose_nothing(client, world):
    _, url, _ = setup(client, world)
    c = chapter(client, url)
    results = []

    def add(n):
        results.append(client.post(url + "/scenes", json={"chapter_id": c, "title": f"S{n}"}).status_code)

    threads = [threading.Thread(target=add, args=(n,)) for n in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [201] * 12
    assert sorted(layout(client.get(url).json())[0]) == sorted(f"S{n}" for n in range(12))


def test_a_world_without_plans_is_unaffected(client, world, data_dir):
    # A world as it was before plans: a timeline, a canvas, a tree and cards.
    ada = client.post(api(world, "/cards"), json={"type": "character", "title": "Ada"}).json()["id"]
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "T"}).json()
    client.post(api(world, f"/documents/{timeline['id']}/entries"), json={"card_id": ada})
    canvas = client.post(api(world, "/documents"), json={"kind": "canvas", "title": "C"}).json()
    tree = client.post(api(world, "/documents"), json={"kind": "tree", "title": "R"}).json()
    before = {d["id"]: d for d in client.get(api(world, "/documents")).json()}
    assert {d["kind"] for d in before.values()} == {"card", "timeline", "canvas", "tree"}
    files = {p.name: p.read_bytes() for p in paths.documents_dir(world["id"]).iterdir()}
    client.get(api(world, f"/cards/{ada}"))
    assert {p.name: p.read_bytes() for p in paths.documents_dir(world["id"]).iterdir()} == files  # reading changes nothing
    client.delete(api(world, f"/cards/{ada}"))
    entry = client.get(api(world, f"/documents/{timeline['id']}")).json()["data"]["entries"][0]
    assert entry["card_id"] == "" and entry["title"] == "Ada"  # the timeline sweep as before
    assert client.get(api(world, f"/documents/{canvas['id']}")).json()["revision"] == canvas["revision"]
    assert client.get(api(world, f"/documents/{tree['id']}")).json()["revision"] == tree["revision"]


def test_scene_and_chapter_notes_are_searched(client, world):
    plan, url, (ada, _, _) = setup(client, world)
    c = chapter(client, url, title="Arrival", note="the quarry at dusk")
    s = scene(client, url, c, title="Gate", note="A slow plokwind crossing.")
    untitled = scene(client, url, c, note="Plokwind again")

    def hits(q, kinds="scene"):
        return client.get(api(world, "/search"), params={"q": q, "kinds": kinds}).json()["hits"]

    found = hits("plokwind")
    assert [(h["kind"], h["id"], h["title"], h["subtitle"], h["target"], h["doc_id"]) for h in found] == [
        ("scene", s, "Gate", "Book one · 1.1", "scene", plan["id"]),  # same tier and time: plan order
        ("scene", untitled, "Untitled scene", "Book one · 1.2", "scene", plan["id"])]
    assert found[0]["field"] == "Note" and found[0]["snippet"]["text"] == "A slow plokwind crossing."
    assert [(h["title"], h["subtitle"], h["target"]) for h in hits("quarry")] == [("Chapter 1: Arrival", "Book one", "chapter")]
    assert [h["id"] for h in hits("gate")] == [s]  # titles too
    # Every edit is seen by the next query, numbers included.
    client.post(url + f"/scenes/{untitled}/move", json={"index": 0})
    assert [h["subtitle"] for h in hits("plokwind")][:2] == ["Book one · 1.1", "Book one · 1.2"]
    client.patch(url + f"/scenes/{s}", json={"note": "nothing here"})
    assert [h["id"] for h in hits("plokwind")] == [untitled]
    client.delete(url + f"/scenes/{untitled}")
    assert hits("plokwind") == []
    # Scenes are their own kind: left out unless asked for.
    assert all(h["kind"] != "scene" for h in hits("gate", "card,doc"))
    assert client.get(api(world, "/search"), params={"q": "gate", "kinds": "scene,nope"}).status_code == 422


def test_scene_and_chapter_notes_are_mention_sources(client, world):
    plan, url, (ada, varn, _) = setup(client, world)
    c = chapter(client, url, title="Arrival", note="Ada waits.")
    s = scene(client, url, c, title="Gate", note="Ada meets someone at Varn. Ada leaves.")
    groups = client.get(api(world, f"/cards/{ada}/mentions")).json()["text"]
    assert [(g["source_kind"], g["source_id"], g["source_title"], g["target"], g["doc_id"], g["count"]) for g in groups] == [
        ("scene", s, "Book one · 1.1 Gate", "scene", plan["id"], 2),
        ("scene", c, "Book one · Chapter 1: Arrival", "chapter", plan["id"], 1)]
    assert groups[0]["rows"][0]["where"] == "Note" and groups[0]["related"] is False
    varn_groups = client.get(api(world, f"/cards/{varn}/mentions")).json()
    assert [g["source_id"] for g in varn_groups["text"]] == [s] and varn_groups["counts"]["text"] == 1
    # The F2 condition counts it: Varn is "referenced".
    referenced = client.post(api(world, "/filter"), json={"spec": {"references": "has"}}).json()
    assert {row["id"] for row in referenced["rows"]} == {ada, varn}
    client.patch(url + f"/scenes/{s}", json={"note": ""})
    assert [g["source_id"] for g in client.get(api(world, f"/cards/{ada}/mentions")).json()["text"]] == [c]
    client.delete(url + f"/chapters/{c}")
    assert client.get(api(world, f"/cards/{ada}/mentions")).json()["text"] == []
