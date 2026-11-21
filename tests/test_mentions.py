"""F4: mentions (app/mentions.py): tags that name a card, text that names it, the
API, and parity between the Python and JavaScript tag rule. Placeholder names."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from blocks import text_row
from app import mentions
from app.models import Card
from app.storage import cards as card_store

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests" / "tag_cases.json").read_text(encoding="utf-8"))
TAGREFS_JS = (ROOT / "app" / "static" / "js" / "tagrefs.js").as_uri()


def make(client, world, title, type_="character", **extra):
    response = client.post(f"/api/worlds/{world['id']}/cards", json={"type": type_, "title": title, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def patch(client, world, card, **changes):
    response = client.patch(f"/api/worlds/{world['id']}/cards/{card['id']}", json=changes)
    assert response.status_code == 200, response.text
    return response.json()


def store_tags(world, card, tags):
    """Tags written as stored data (the API would adopt the world's spelling)."""
    stored = card_store.get_card(world["id"], card["id"])
    stored.tags = tags
    card_store.save_card(world["id"], stored)


def refs(client, world, card):
    response = client.get(f"/api/worlds/{world['id']}/cards/{card['id']}/mentions")
    assert response.status_code == 200, response.text
    return response.json()


# --- the tag rule: one table, both implementations ---

def table_cards():
    return [Card(type="character", **{"aliases": [], **c}) for c in CASES["cards"]]


def test_tag_rule_in_python():
    resolver = mentions.TagResolver(table_cards())
    wrong = [(c["tag"], c["source"], resolver.resolve(c["tag"], c["source"]), c["expect"]) for c in CASES["cases"]
             if resolver.resolve(c["tag"], c["source"]) != c["expect"]]
    assert not wrong


def test_tag_rule_is_the_same_in_javascript():
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    code = (f"import {{ TagResolver }} from {json.dumps(TAGREFS_JS)};\n"
            f"const data = {json.dumps(CASES)};\n"
            "const r = new TagResolver(data.cards);\n"
            "console.log(JSON.stringify(data.cases.map((c) => r.resolve(c.tag, c.source))));")
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    from_js = json.loads(out.stdout)
    resolver = mentions.TagResolver(table_cards())
    from_python = [resolver.resolve(c["tag"], c["source"]) for c in CASES["cases"]]
    assert from_js == from_python == [c["expect"] for c in CASES["cases"]]


# --- tags through the API ---

def test_tag_rows(client, world):
    varn = make(client, world, "Varn", "place")
    city = make(client, world, "Varn City", "place")
    holder = make(client, world, "Holder")
    alias_card = make(client, world, "Dockside", "place")
    patch(client, world, alias_card, aliases=["Port"])
    store_tags(world, holder, ["varn", "Port", "Unrelated"])
    rows = refs(client, world, varn)["tagged"]
    assert [(r["source_title"], r["tag"], r["via"], r["where"], r["snippet"]) for r in rows] == [("Holder", "varn", "tag", "Tag", "varn")]
    assert rows[0]["ranges"] == [[0, 4]] and rows[0]["related"] is False and rows[0]["ambiguous"] is False
    assert refs(client, world, city)["tagged"] == []  # never partial
    assert [r["tag"] for r in refs(client, world, alias_card)["tagged"]] == ["Port"]
    assert refs(client, world, varn)["counts"]["tag"] == 1


def test_tag_ambiguity_self_and_tracking(client, world):
    a = make(client, world, "Keep")
    b = make(client, world, "keep")
    holder = make(client, world, "Holder")
    store_tags(world, holder, ["KEEP"])
    assert [r["ambiguous"] for r in refs(client, world, a)["tagged"]] == [True]
    assert [r["ambiguous"] for r in refs(client, world, b)["tagged"]] == [True]
    store_tags(world, a, ["Keep"])  # its own tag: names b only, never itself
    assert [r["source_title"] for r in refs(client, world, a)["tagged"]] == ["Holder"]
    assert sorted(r["source_title"] for r in refs(client, world, b)["tagged"]) == ["Holder", "Keep"]
    patch(client, world, b, track_mentions=False)
    assert refs(client, world, b)["tagged"] == [] and refs(client, world, b)["track_mentions"] is False
    assert [r["ambiguous"] for r in refs(client, world, a)["tagged"]] == [False]


def test_tags_follow_renames_and_deletes(client, world):
    w = world["id"]
    target = make(client, world, "Varn")
    holder = make(client, world, "Holder")
    store_tags(world, holder, ["Varn"])
    assert len(refs(client, world, target)["tagged"]) == 1
    patch(client, world, target, title="Varn City")  # the cache must notice the title edit
    assert refs(client, world, target)["tagged"] == []
    patch(client, world, target, aliases=["Varn"])
    assert len(refs(client, world, target)["tagged"]) == 1
    patch(client, world, holder, tags=["Other"])  # and a tag edit
    assert refs(client, world, target)["tagged"] == []
    patch(client, world, holder, tags=["Varn"])
    other = make(client, world, "Varn")  # a title beats the alias
    assert refs(client, world, target)["tagged"] == [] and len(refs(client, world, other)["tagged"]) == 1
    client.delete(f"/api/worlds/{w}/cards/{other['id']}")
    assert len(refs(client, world, target)["tagged"]) == 1  # back to the alias; nothing stored changed
    assert card_store.get_card(w, holder["id"]).tags == ["Varn"]


def test_hand_edited_file_is_noticed(client, world, data_dir):
    target = make(client, world, "Varn")
    holder = make(client, world, "Holder", body=[text_row("", "nothing here")])
    assert refs(client, world, target)["counts"] == {"text": 0, "tag": 0, "text_sources": 0}
    path = data_dir / world["id"] / "cards" / f"{holder['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["tags"] = ["varn"]
    data.pop("body")  # a schema-2 file, as an older version wrote it
    data["schema_version"] = 2
    data["sections"] = [{"id": "s1", "heading": "", "body": "We sailed to Varn."}]
    path.write_text(json.dumps(data), encoding="utf-8")
    later = time.time() + 5
    os.utime(path, (later, later))
    assert refs(client, world, target)["counts"] == {"text": 1, "tag": 1, "text_sources": 1}


# --- text mentions ---

def body(client, world, title, text, **extra):
    return make(client, world, title, body=[text_row("", text)], **extra)


def test_whole_words_case_and_longest_first(client, world):
    varn = make(client, world, "Varn")
    city = make(client, world, "Varn City")
    body(client, world, "Note", "VARN is old. Varnish peels. Varn City, and varn's walls; xVarn.")
    rows = refs(client, world, varn)["text"]
    assert rows[0]["count"] == 2  # "VARN" and "varn's"; not Varnish, not xVarn, not the Varn in Varn City
    assert all(r["via"] == "text" and r["where"] == "Section" for r in rows[0]["rows"])
    assert refs(client, world, city)["counts"]["text"] == 1
    first = rows[0]["rows"][0]
    s, e = first["ranges"][0]
    assert first["snippet"][s:e] == "VARN"


def test_accents_and_normalisation(client, world):
    aela = make(client, world, "Aëla")
    body(client, world, "A", "Ae\u0308la sings.")  # the same letters, decomposed
    body(client, world, "B", "Aela sings.")       # a different spelling: not her name
    body(client, world, "C", "zAëla, Aëlax.")       # not whole words
    assert [g["source_title"] for g in refs(client, world, aela)["text"]] == ["A"]


def test_aliases_shared_strings_short_strings_and_self(client, world):
    a = make(client, world, "Alpha")
    b = make(client, world, "Beta")
    patch(client, world, a, aliases=["Twin", "Al"])
    patch(client, world, b, aliases=["Twin"])
    body(client, world, "Note", "The Twin and Al went out.")
    assert refs(client, world, a)["counts"]["text"] == 1  # "Twin" (shared); "Al" is too short
    assert refs(client, world, b)["counts"]["text"] == 1
    patch(client, world, a, body=[text_row("", "Alpha talks of Alpha and Beta.")])
    assert [g["source_title"] for g in refs(client, world, a)["text"]] == ["Note"]  # its own text doesn't count
    assert refs(client, world, b)["counts"]["text"] == 1 + 1


def test_what_is_scanned(client, world):
    w = world["id"]
    target = make(client, world, "Varn", "place")
    card = make(client, world, "Holder", aliases=[], tags=[])
    patch(client, world, card, aliases=["Varn"], fields={"role": "Varn guard", "appearance": "Varn colours"},
          properties=["role", "appearance"], custom_properties=[{"label": "Seen", "value": "near Varn"}])
    language = client.post(f"/api/worlds/{w}/languages", data={"name": "Testlang", "script": "none"}).json()
    client.post(f"/api/worlds/{w}/languages/{language['id']}/words", json={
        "spelling": "zub", "senses": [{"definition": "a stone of Varn", "example": "Varn zub"}],
        "sections": [{"heading": "Notes", "body": "Varn"}]})
    timeline = client.post(f"/api/worlds/{w}/documents", json={"kind": "timeline", "title": "T"}).json()
    client.post(f"/api/worlds/{w}/documents/{timeline['id']}/entries", json={"title": "Founding of Varn", "note": "Varn rises."})
    result = refs(client, world, target)
    places = sorted((g["source_kind"], r["where"]) for g in result["text"] for r in g["rows"])
    assert places == [("card", "Appearance"), ("card", "Role"), ("card", "Seen"),
                      ("event", "Note"), ("word", "Definition 1"), ("word", "Example 1"), ("word", "Notes")]
    event = next(g for g in result["text"] if g["source_kind"] == "event")
    word = next(g for g in result["text"] if g["source_kind"] == "word")
    assert event["doc_id"] == timeline["id"] and word["language_id"] == language["id"]


def test_related_rows_and_deleted_cards(client, world):
    w = world["id"]
    target = make(client, world, "Varn")
    source = body(client, world, "Holder", "Off to Varn.")
    assert refs(client, world, target)["text"][0]["related"] is False
    client.post(f"/api/worlds/{w}/cards/{target['id']}/links", json={"target_card_id": source["id"], "relation": "ally-of"})
    assert refs(client, world, target)["text"][0]["related"] is True  # either direction counts
    client.delete(f"/api/worlds/{w}/cards/{source['id']}")
    assert refs(client, world, target)["text"] == []
    client.delete(f"/api/worlds/{w}/cards/{target['id']}")
    assert client.get(f"/api/worlds/{w}/cards/{target['id']}/mentions").status_code == 404


def test_track_mentions_off_and_patchable(client, world):
    target = make(client, world, "Rose")
    body(client, world, "Garden", "A rose by any other name.")
    assert refs(client, world, target)["counts"]["text"] == 1
    patch(client, world, target, track_mentions=False)
    assert refs(client, world, target)["counts"]["text"] == 0
    response = client.patch(f"/api/worlds/{world['id']}/cards/{target['id']}", json={"track_mentions": "no"})
    assert response.status_code == 422
    listed = next(d for d in client.get(f"/api/worlds/{world['id']}/documents").json() if d["id"] == target["id"])
    assert listed["track_mentions"] is False


def test_stale_cache_after_text_and_title_edits(client, world):
    target = make(client, world, "Varn")
    source = body(client, world, "Holder", "nothing yet")
    assert refs(client, world, target)["counts"]["text"] == 0
    patch(client, world, source, body=[text_row("", "now Varn")])
    assert refs(client, world, target)["counts"]["text"] == 1
    patch(client, world, target, title="Kalud")
    assert refs(client, world, target)["counts"]["text"] == 0
    patch(client, world, source, body=[text_row("", "now Kalud")])
    assert refs(client, world, target)["counts"]["text"] == 1


def test_isnt_referenced_anywhere_filter(client, world):
    w = world["id"]
    by_text = make(client, world, "Varn")
    by_tag = make(client, world, "Kalud")
    alone = make(client, world, "Lonely")
    holder = body(client, world, "Holder", "Off to Varn.")
    store_tags(world, holder, ["kalud"])

    def run(value):
        result = client.post(f"/api/worlds/{w}/filter", json={"spec": {"references": value}}).json()
        return sorted(r["title"] for r in result["rows"])

    assert run("none") == ["Holder", "Lonely"]
    assert run("has") == ["Kalud", "Varn"]
    assert run("any") == ["Holder", "Kalud", "Lonely", "Varn"]
    assert alone and by_text and by_tag


def test_pair_counts_keep_tags_separate(client, world):
    target = make(client, world, "Varn")
    holder = body(client, world, "Holder", "Varn and Varn again.")
    store_tags(world, holder, ["Varn"])
    counts = mentions.index_for(world["id"]).pair_counts()
    assert counts[(holder["id"], target["id"])] == {"text": 2, "tag": 1}


# --- notes on a canvas (P2) ---

def test_a_card_named_in_a_note_lists_it_under_mentioned_in_and_a_cleared_note_goes(client, world):
    card = client.post(f"/api/worlds/{world['id']}/cards", json={"type": "character", "title": "Varnholt"}).json()
    canvas = client.post(f"/api/worlds/{world['id']}/documents", json={"kind": "canvas", "title": "Board"}).json()
    url = f"/api/worlds/{world['id']}/documents/{canvas['id']}"
    item = client.post(url + "/notes", json={"notes": [{"text": "Ask Varnholt twice. varnholt again.", "x": 0, "y": 0}]}).json()["item_ids"][0]
    found = client.get(f"/api/worlds/{world['id']}/cards/{card['id']}/mentions").json()
    source = next(s for s in found["text"] if s["source_kind"] == "note")
    assert source["source_id"] == item and source["doc_id"] == canvas["id"] and source["count"] == 2
    assert source["source_title"].startswith("Board · Ask Varnholt") and source["rows"][0]["where"] == "Note"

    client.patch(f"{url}/notes/{item}", json={"text": ""})
    assert not client.get(f"/api/worlds/{world['id']}/cards/{card['id']}/mentions").json()["text"]
