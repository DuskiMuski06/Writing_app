"""Words: fields and limits, revisions, links with inverses, deletion sweeps,
"Paste a list", the list and picker payloads, and the detection index.
Placeholder strings only."""

import pytest

from app.storage import lexicon as store
from app.storage import paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


@pytest.fixture
def lang(client, world):
    return client.post(api(world, "/languages"), data={"name": "Testlang", "script": "vellum"}).json()


def words_url(world, lang, path=""):
    return api(world, f"/languages/{lang['id']}/words{path}")


def new_word(client, world, lang, spelling="zub", **fields):
    response = client.post(words_url(world, lang), json={"spelling": spelling, **fields})
    assert response.status_code == 201, response.text
    return response.json()["word"]


def test_create_and_read_a_word(client, world, lang, data_dir):
    word = new_word(client, world, lang, " Zúb \n x ", pronunciation="zz", part_of_speech="noun",
                    senses=[{"definition": "first", "example": "eg one",
                             "subsenses": [{"definition": "inner", "subsenses": [{"definition": "too deep"}]}]},
                            {"definition": "second"}],
                    sections=[{"heading": "Origin", "body": "line one\r\nline two"}])
    assert word["spelling"] == "Zúb x"  # one line, trimmed, NFC
    assert word["id"].startswith("zub-x-")  # accents folded for a readable file name
    assert word["language_id"] == lang["id"] and word["revision"] == 1
    assert word["senses"][0]["subsenses"] == [{"id": word["senses"][0]["subsenses"][0]["id"], "definition": "inner", "example": ""}]
    assert word["sections"][0]["body"] == "line one\nline two"
    assert (data_dir / world["id"] / "languages" / lang["id"] / "words" / f"{word['id']}.json").is_file()

    payload = client.get(words_url(world, lang, f"/{word['id']}")).json()
    assert payload["word"] == word and payload["targets"] == {} and payload["incoming"] == []
    # The URL's language must be the word's own.
    other = client.post(api(world, "/languages"), data={"name": "Otherlang"}).json()
    assert client.get(words_url(world, other, f"/{word['id']}")).status_code == 404


def test_word_validation(client, world, lang):
    def refused(payload):
        response = client.post(words_url(world, lang), json=payload)
        assert response.status_code == 422, payload
        return response.json()["detail"]["errors"]

    assert refused({}) == {"spelling": "A word needs a spelling."}
    assert refused({"spelling": "   "}) == {"spelling": "A word needs a spelling."}
    assert "spelling" in refused({"spelling": "z" * 101})
    assert "pronunciation" in refused({"spelling": "zub", "pronunciation": "z" * 101})
    assert "part_of_speech" in refused({"spelling": "zub", "part_of_speech": "z" * 41})
    assert "senses" in refused({"spelling": "zub", "senses": [{}] * 51})
    assert "senses" in refused({"spelling": "zub", "senses": [{"subsenses": [{}] * 21}]})
    assert "senses" in refused({"spelling": "zub", "senses": [{"definition": "z" * 2001}]})
    assert "senses" in refused({"spelling": "zub", "senses": [{"example": "z" * 1001}]})
    assert "senses" in refused({"spelling": "zub", "senses": "nope"})
    assert "sections" in refused({"spelling": "zub", "sections": [{}] * 31})
    assert "sections" in refused({"spelling": "zub", "sections": [{"heading": "z" * 121}]})
    assert "sections" in refused({"spelling": "zub", "sections": [{"body": "z" * 20001}]})
    assert refused({"spelling": "zub", "relations": []}) == {"relations": "'relations' can't be set here."}


def test_patch_with_revisions(client, world, lang):
    word = new_word(client, world, lang)
    url = words_url(world, lang, f"/{word['id']}")
    saved = client.patch(url, json={"base_revision": 1, "pronunciation": "zz", "senses": [{"definition": "one"}]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["revision"] == 2 and saved.json()["senses"][0]["definition"] == "one"

    stale = client.patch(url, json={"base_revision": 1, "pronunciation": "qq"})
    assert stale.status_code == 409 and stale.json()["detail"]["word"]["pronunciation"] == "zz"

    # One bad key is reported by name; nothing is saved.
    bad = client.patch(url, json={"spelling": "", "pronunciation": "ok"})
    assert bad.status_code == 422 and set(bad.json()["detail"]["errors"]) == {"spelling"}
    assert client.get(url).json()["word"]["pronunciation"] == "zz"
    for payload in ({"relations": []}, {"language_id": "x"}, {"base_revision": "1"}):
        assert client.patch(url, json=payload).status_code == 422


def test_ids_stay_unique_and_kept(client, world, lang):
    word = new_word(client, world, lang, senses=[{"id": "abc", "definition": "a"}, {"id": "abc", "definition": "b"},
                                                 {"id": "../x", "definition": "c"}])
    ids = [s["id"] for s in word["senses"]]
    assert ids[0] == "abc" and len(set(ids)) == 3 and all(i.isalnum() for i in ids)


def test_links_and_their_inverses(client, world, lang):
    other_lang = client.post(api(world, "/languages"), data={"name": "Otherlang"}).json()
    root = new_word(client, world, lang, "zub", senses=[{"definition": "root sense"}])
    child = new_word(client, world, other_lang, "plok")
    twin = new_word(client, world, lang, "zubzub")

    def link(word, kind, target, language=None):
        return client.post(api(world, f"/languages/{(language or lang)['id']}/words/{word['id']}/relations"),
                           json={"type": kind, "target_word_id": target["id"]})

    assert link(child, "derived_from", root, other_lang).json()["added"] is True  # across languages
    assert link(root, "related_to", twin).json()["added"] is True
    # The same link again, or a two-way link seen from its other end, adds nothing.
    assert link(child, "derived_from", root, other_lang).json() == {"words": [], "added": False}
    assert link(twin, "related_to", root).json()["added"] is False
    # One-way types are directional: the reverse is a different statement.
    assert link(root, "derived_from", child).json()["added"] is True

    for kind, target, message in (("sibling_of", twin, "Choose"), ("related_to", root, "itself")):
        refused = link(root, kind, target)
        assert refused.status_code == 422 and message in refused.json()["detail"]["errors"]["relation"]
    assert client.post(api(world, f"/languages/{lang['id']}/words/{root['id']}/relations"),
                       json={"type": "related_to", "target_word_id": "nope-123456"}).status_code == 422

    payload = client.get(words_url(world, lang, f"/{root['id']}")).json()
    assert payload["targets"][twin["id"]] == {"id": twin["id"], "language_id": lang["id"], "language": "Testlang",
                                              "spelling": "zubzub", "part_of_speech": "", "gloss": ""}
    assert payload["incoming"] == [{"type": "derived_from", "word": {
        "id": child["id"], "language_id": other_lang["id"], "language": "Otherlang",
        "spelling": "plok", "part_of_speech": "", "gloss": ""}}]
    # The two-way link is stored once, on the word that made it.
    twin_payload = client.get(words_url(world, lang, f"/{twin['id']}")).json()
    assert twin_payload["word"]["relations"] == [] and twin_payload["incoming"][0]["type"] == "related_to"


def test_links_can_be_removed_from_either_end(client, world, lang):
    a, b, c = (new_word(client, world, lang, s) for s in ("zub", "plok", "qux"))

    def url(word):
        return words_url(world, lang, f"/{word['id']}/relations")

    client.post(url(a), json={"type": "opposite_of", "target_word_id": b["id"]})
    client.post(url(c), json={"type": "derived_from", "target_word_id": a["id"]})

    # A two-way link removed from the end that doesn't store it.
    removed = client.request("DELETE", url(b), json={"type": "opposite_of", "target_word_id": a["id"]}).json()
    assert [w["id"] for w in removed["words"]] == [a["id"]] and removed["words"][0]["relations"] == []

    # "Derives" (held by c) removed from a's side needs `incoming`; without it nothing changes.
    assert client.request("DELETE", url(a), json={"type": "derived_from", "target_word_id": c["id"]}).json() == {"words": []}
    removed = client.request("DELETE", url(a), json={"type": "derived_from", "target_word_id": c["id"], "incoming": True}).json()
    assert [w["id"] for w in removed["words"]] == [c["id"]]
    assert client.get(words_url(world, lang, f"/{a['id']}")).json()["incoming"] == []


def test_deleting_a_word_removes_links_to_it(client, world, lang):
    a, b, c = (new_word(client, world, lang, s) for s in ("zub", "plok", "qux"))
    client.post(words_url(world, lang, f"/{a['id']}/relations"), json={"type": "related_to", "target_word_id": b["id"]})
    client.post(words_url(world, lang, f"/{c['id']}/relations"), json={"type": "derived_from", "target_word_id": b["id"]})
    client.post(words_url(world, lang, f"/{c['id']}/relations"), json={"type": "related_to", "target_word_id": a["id"]})

    response = client.delete(words_url(world, lang, f"/{b['id']}"))
    assert response.status_code == 200 and sorted(response.json()["changed"]) == sorted([a["id"], c["id"]])
    assert sorted(w["id"] for w in response.json()["words"]) == sorted([a["id"], c["id"]])
    assert all(b["id"] not in [r["target_word_id"] for r in w["relations"]] for w in response.json()["words"])
    assert client.get(words_url(world, lang, f"/{b['id']}")).status_code == 404
    assert client.get(words_url(world, lang, f"/{c['id']}")).json()["word"]["relations"] == [
        {"type": "related_to", "target_word_id": a["id"]}]
    assert client.get(words_url(world, lang, f"/{a['id']}")).json()["word"]["relations"] == []
    assert client.delete(words_url(world, lang, f"/{b['id']}")).status_code == 404


def test_word_list_carries_every_definition_and_tells_homographs_apart(client, world, lang):
    new_word(client, world, lang, "zub", part_of_speech="noun",
             senses=[{"definition": "", "subsenses": [{"definition": "only inner"}]}, {"definition": "outer"}])
    new_word(client, world, lang, "zub", part_of_speech="verb", senses=[{"definition": "other"}])
    rows = client.get(words_url(world, lang)).json()
    assert len(rows) == 2
    noun = next(r for r in rows if r["part_of_speech"] == "noun")
    assert noun["definitions"] == ["only inner", "outer"] and noun["gloss"] == "outer"
    assert {r["gloss"] for r in rows} == {"outer", "other"}
    count = next(d for d in client.get(api(world, "/documents")).json() if d["kind"] == "language")["word_count"]
    assert count == 2


def test_paste_a_list(client, world, lang):
    new_word(client, world, lang, "Zub")
    url = words_url(world, lang, "/import")
    text = "zub = taken\nplok = one\n\n  qux=two = still two \nno equals here\n = nothing\nPLOK = again\nlong = " + "z" * 2001
    preview = client.post(url, json={"text": text})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert [(r["line"], r["status"]) for r in body["rows"]] == [
        (1, "duplicate"), (2, "new"), (4, "new"), (5, "invalid"), (6, "invalid"), (7, "duplicate"), (8, "invalid")]
    assert body["rows"][2]["spelling"] == "qux" and body["rows"][2]["meaning"] == "two = still two"
    assert body["counts"] == {"new": 2, "duplicate": 2, "invalid": 3} and body["created"] == []
    assert len(client.get(words_url(world, lang)).json()) == 1  # the preview wrote nothing

    done = client.post(url, json={"text": text, "dry_run": False}).json()
    assert len(done["created"]) == 2
    rows = {r["spelling"]: r for r in client.get(words_url(world, lang)).json()}
    assert set(rows) == {"Zub", "plok", "qux"} and rows["plok"]["definitions"] == ["one"]
    # Importing again finds them all already there.
    assert client.post(url, json={"text": "plok = one\nqux = two", "dry_run": False}).json()["counts"]["duplicate"] == 2

    assert client.post(url, json={"text": 5}).status_code == 422
    assert client.post(url, json={"text": "z = y\n" * 1001}).status_code == 422
    assert client.post(url, json={"text": "z" * 200_001}).status_code == 422


def test_the_index_sees_outside_changes(client, world, lang):
    word = new_word(client, world, lang)
    assert [w.spelling for w in store.all_words(world["id"])] == ["zub"]
    # Edited by hand outside the app: picked up because the file's size changed.
    path = paths.word_file(world["id"], lang["id"], word["id"])
    path.write_text(path.read_text(encoding="utf-8").replace('"zub"', '"zubby"'), encoding="utf-8")
    assert [w.spelling for w in store.all_words(world["id"])] == ["zubby"]
    path.unlink()
    assert store.all_words(world["id"]) == []


def test_picker_and_detection_payloads(client, world, lang):
    other = client.post(api(world, "/languages"), data={"name": "Otherlang"}).json()
    new_word(client, world, lang, "zub", pronunciation="zz", part_of_speech="noun",
             senses=[{"definition": "one"}, {"definition": "two"}, {"definition": "three"}])
    new_word(client, world, other, "plok")

    picker = sorted(client.get(api(world, "/words")).json(), key=lambda w: w["spelling"])
    assert [(w["spelling"], w["language"]) for w in picker] == [("plok", "Otherlang"), ("zub", "Testlang")]

    assert client.get(api(world, "/lexicon")).json() == {"languages": [], "words": []}  # detection is off by default
    client.patch(api(world, f"/documents/{lang['id']}"), json={"data": {"detect": True}})
    index = client.get(api(world, "/lexicon")).json()
    assert [l["id"] for l in index["languages"]] == [lang["id"]]
    assert set(index["languages"][0]) == {"id", "title", "script", "letter_maps", "fused_pairs", "font"}
    assert index["words"] == [{"id": index["words"][0]["id"], "language_id": lang["id"], "spelling": "zub",
                               "pronunciation": "zz", "part_of_speech": "noun", "glosses": ["one", "two"]}]


def test_words_need_an_existing_language(client, world):
    tree = client.post(api(world, "/documents"), json={"kind": "tree", "title": "Notalang"}).json()
    assert client.post(api(world, f"/languages/{tree['id']}/words"), json={"spelling": "zub"}).status_code == 404
    assert client.post(api(world, "/languages/nope-123456/words"), json={"spelling": "zub"}).status_code == 404
    assert client.get(api(world, "/languages/nope-123456/words")).status_code == 404
