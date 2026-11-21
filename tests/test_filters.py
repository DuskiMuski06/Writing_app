"""F2: the filter engine (app/filters.py), saved filters, the results endpoints,
the card snapshot and text matching. Placeholder strings only."""
import json
import os
import time

from blocks import text_row
from app import textmatch
from app.storage import cards as card_store
from app.storage import snapshot


def make(client, world, title, type_="character", **extra):
    response = client.post(f"/api/worlds/{world['id']}/cards", json={"type": type_, "title": title, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def patch(client, world, card, **changes):
    response = client.patch(f"/api/worlds/{world['id']}/cards/{card['id']}", json=changes)
    assert response.status_code == 200, response.text
    return response.json()


def run(client, world, **spec):
    response = client.post(f"/api/worlds/{world['id']}/filter", json={"spec": spec})
    assert response.status_code == 200, response.text
    return response.json()


def titles(result):
    return [row["title"] for row in result["rows"]]


# --- text matching ---

def test_fold_and_find_map_back_to_the_original():
    assert textmatch.fold("Ærø Mágic") == "ærø magic"
    text = "The Mágic of Varn"
    assert textmatch.find(text, "magic") == (4, 9)
    assert textmatch.find("plain ascii here", "ascii") == (6, 11)
    assert textmatch.find("Cafe\u0301 au lait", "cafe") == (0, 5)  # the combining accent belongs to the match


def test_snippet_ranges_are_utf16_offsets():
    text = "😀 " * 5 + "find me" + " filler" * 40
    start, end = textmatch.find(text, "find")
    snip = textmatch.snippet(text, start, end)
    s, e = snip["ranges"][0]
    assert snip["text"].encode("utf-16-le")[s * 2:e * 2].decode("utf-16-le") == "find"
    assert snip["text"].endswith("…") and len(snip["text"]) < 160


# --- the predicate ---

def test_types_tags_visibility_folder_image_relations(client, world):
    w = world["id"]
    folder = client.post(f"/api/worlds/{w}/folders", json={"name": "Shelf"}).json()
    a = make(client, world, "Alpha", tags=["Sea", "Magic"])
    b = make(client, world, "Beta", "place", tags=["sea"])
    c = make(client, world, "Gamma", tags=["Lore"])
    patch(client, world, c, visible=False, folder_id=folder["id"])
    client.post(f"/api/worlds/{w}/cards/{a['id']}/links", json={"target_card_id": b["id"], "relation": "ally-of"})

    assert titles(run(client, world, types=["place"])) == ["Beta"]
    assert titles(run(client, world, tags=["SEA"])) == ["Alpha", "Beta"]
    assert titles(run(client, world, tags=["Sea", "Magic"], tag_mode="all")) == ["Alpha"]
    assert titles(run(client, world, visibility="hidden")) == ["Gamma"]
    assert titles(run(client, world, folder=folder["id"])) == ["Gamma"]
    assert titles(run(client, world, folder="none")) == ["Alpha", "Beta"]
    assert titles(run(client, world, relations="has")) == ["Alpha", "Beta"]  # either end counts
    assert titles(run(client, world, relations="none")) == ["Gamma"]
    assert titles(run(client, world, image="has")) == []
    assert titles(run(client, world, image="none")) == ["Alpha", "Beta", "Gamma"]


def test_updated_within(client, world):
    old = make(client, world, "Old")
    make(client, world, "New")
    stored = card_store.get_card(world["id"], old["id"])
    stored.updated_at = "2020-01-01T00:00:00+00:00"
    card_store.save_card(world["id"], stored, bump=False)
    assert titles(run(client, world, updated_within=7)) == ["New"]


def test_text_query_reads_every_text_place_and_returns_a_snippet(client, world):
    make(client, world, "Mágic Tower")
    make(client, world, "Plain", body=[text_row("History", "Long ago the magic faded.")])
    make(client, world, "Other", aliases=[])
    card = make(client, world, "Fielded")
    patch(client, world, card, fields={"role": "magic user"}, properties=["role"])
    result = run(client, world, query="MAGIC")
    assert titles(result) == ["Fielded", "Mágic Tower", "Plain"]
    rows = {row["title"]: row for row in result["rows"]}
    assert rows["Mágic Tower"]["title_ranges"] == [[0, 5]] and rows["Mágic Tower"]["snippet"] is None
    assert rows["Plain"]["snippet"]["where"] == "History"
    s, e = rows["Plain"]["snippet"]["ranges"][0]
    assert rows["Plain"]["snippet"]["text"][s:e] == "magic"
    assert rows["Fielded"]["snippet"]["where"] == "Role"


def test_card_references_and_dates_are_not_text(client, world):
    target = make(client, world, "Zed Keep", "place")
    card = make(client, world, "Holder")
    patch(client, world, card, fields={"home": target["id"]}, properties=["home"])
    assert titles(run(client, world, query=target["id"][:5])) == []


def test_conditions_on_each_kind(client, world):
    w = world["id"]
    keep = make(client, world, "Keep", "place")
    a = make(client, world, "A")
    b = make(client, world, "B")
    patch(client, world, a, fields={"status": "Alive", "role": "Night Watch", "home": keep["id"]})
    patch(client, world, b, fields={"status": "Dead", "role": "smith"})
    one = {"types": ["character"]}

    def cond(*conds):
        return titles(run(client, world, **one, conditions=[dict(zip(("field", "op", "value"), c)) for c in conds]))

    assert cond(("role", "contains", "watch")) == ["A"]
    assert cond(("role", "equals", "SMITH")) == ["B"]
    assert cond(("status", "is", "Alive")) == ["A"]
    assert cond(("status", "is_not", "Alive")) == ["B"]
    assert cond(("status", "is_any", ["Alive", "Dead"])) == ["A", "B"]
    assert cond(("home", "is", keep["id"])) == ["A"]
    assert cond(("home", "is_type", "place")) == ["A"]
    assert cond(("home", "empty", None)) == ["B"]
    assert cond(("home", "not_empty", None), ("status", "is", "Alive")) == ["A"]  # ANDed
    assert cond(("role", "contains", "")) == ["A", "B"]  # unfinished: skipped quietly
    # Two types chosen: conditions don't apply, and the pane is told.
    result = run(client, world, types=["character", "place"], conditions=[{"field": "status", "op": "is", "value": "Alive"}])
    assert titles(result) == ["A", "B", "Keep"]
    assert result["problems"][0]["key"] == "conditions"


def test_number_boolean_multiselect_and_date_conditions(client, world):
    w = world["id"]
    from app.models import CardType, FieldDef, FieldKind
    from app.storage import types as type_store
    kind = CardType(id="", name="Gadget", fields=[
        FieldDef(key="size", label="Size", kind=FieldKind.NUMBER),
        FieldDef(key="ok", label="Ok", kind=FieldKind.BOOLEAN),
        FieldDef(key="moods", label="Moods", kind=FieldKind.MULTISELECT, options=["x", "y", "z"]),
        FieldDef(key="made", label="Made", kind=FieldKind.DATE),
    ])
    gadget = type_store.save_card_type(w, kind)
    small = make(client, world, "Small", gadget.id)
    big = make(client, world, "Big", gadget.id)
    patch(client, world, small, fields={"size": 2, "ok": True, "moods": ["x", "y"], "made": "2020-01-01"})
    patch(client, world, big, fields={"size": 9, "ok": False, "moods": ["z"]})

    def cond(field, op, value=None):
        return titles(run(client, world, types=[gadget.id], conditions=[{"field": field, "op": op, "value": value}]))

    assert cond("size", "lt", 5) == ["Small"] and cond("size", "gt", 5) == ["Big"] and cond("size", "eq", "9") == ["Big"]
    assert cond("ok", "is", True) == ["Small"] and cond("ok", "is", False) == ["Big"]
    assert cond("moods", "is", "y") == ["Small"] and cond("moods", "is_not", "y") == ["Big"]
    assert cond("moods", "is_any", ["y", "z"]) == ["Big", "Small"]
    assert cond("made", "not_empty") == ["Small"] and cond("made", "empty") == ["Big"]
    wrong = run(client, world, types=[gadget.id], conditions=[{"field": "made", "op": "contains", "value": "2020"}])
    assert titles(wrong) == ["Big", "Small"] and "doesn't apply" in wrong["problems"][0]["message"]


def test_unknown_ids_are_ignored_reported_and_kept(client, world):
    w = world["id"]
    make(client, world, "A", tags=["Sea"])
    make(client, world, "B", "place")
    spec = {"types": ["character", "gone-type"], "tags": ["Sea", "Nowhere"], "folder": "deadbeef00",
            "conditions": [{"field": "vanished", "op": "contains", "value": "x"}]}
    result = run(client, world, **spec)
    assert titles(result) == ["A"]
    keys = sorted((p["key"], p["id"]) for p in result["problems"])
    assert keys == [("conditions", "vanished"), ("folder", "deadbeef00"), ("tags", "Nowhere"), ("types", "gone-type")]
    # Saved, the unknown ids stay in the data.
    doc = client.post(f"/api/worlds/{w}/documents", json={"kind": "filter", "title": "F", "data": spec}).json()
    assert doc["data"]["types"] == ["character", "gone-type"] and doc["data"]["tags"] == ["Sea", "Nowhere"]


def test_saved_filter_results_match_the_preview(client, world):
    w = world["id"]
    for n, title in enumerate(("Charlie", "alpha", "Bravo")):
        card = make(client, world, title, tags=["Sea"])
        stored = card_store.get_card(w, card["id"])
        stored.created_at = f"2026-01-0{n + 1}T00:00:00+00:00"
        card_store.save_card(w, stored, bump=False)
    spec = {"tags": ["sea"], "sort": "title"}
    doc = client.post(f"/api/worlds/{w}/documents", json={"kind": "filter", "title": "Sea cards", "data": spec}).json()
    saved = client.get(f"/api/worlds/{w}/documents/{doc['id']}/results").json()
    assert saved == run(client, world, **spec)
    assert titles(saved) == ["alpha", "Bravo", "Charlie"]
    newest = client.get(f"/api/worlds/{w}/documents/{doc['id']}/results", params={"sort": "created"}).json()
    assert titles(newest)[0] == "Bravo"
    assert client.get(f"/api/worlds/{w}/documents/{doc['id']}/results", params={"sort": "nope"}).status_code == 422
    tree = client.post(f"/api/worlds/{w}/documents", json={"kind": "tree", "title": "T"}).json()
    assert client.get(f"/api/worlds/{w}/documents/{tree['id']}/results").status_code == 404


def test_filter_documents_clean_their_data(client, world):
    w = world["id"]
    doc = client.post(f"/api/worlds/{w}/documents", json={"kind": "filter", "title": "F", "data": {"query": "x", "junk": 1}}).json()
    assert doc["data"]["query"] == "x" and "junk" not in doc["data"] and doc["data"]["tag_mode"] == "any"
    bad = client.patch(f"/api/worlds/{w}/documents/{doc['id']}", json={"data": {"conditions": [{"field": "a", "op": "nope"}]}})
    assert bad.status_code == 422
    too_many = client.patch(f"/api/worlds/{w}/documents/{doc['id']}", json={"data": {"conditions": [{}] * 7}})
    assert too_many.status_code == 422
    assert client.post(f"/api/worlds/{w}/filter", json={"spec": {"visibility": "sometimes"}}).status_code == 422
    summary = next(d for d in client.get(f"/api/worlds/{w}/documents").json() if d["id"] == doc["id"])
    assert summary["kind"] == "filter"


# --- the snapshot ---

def test_snapshot_sees_every_write_and_hand_edits(client, world, data_dir):
    w = world["id"]
    a = make(client, world, "Alpha")
    assert [c.title for c in snapshot.cards(w)] == ["Alpha"]
    version = snapshot.version(w)
    patch(client, world, a, title="Alpha two")
    assert [c.title for c in snapshot.cards(w)] == ["Alpha two"] and snapshot.version(w) > version
    # A file changed by hand (same size, so only the time differs) is noticed.
    path = data_dir / w / "cards" / f"{a['id']}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["title"] = "Alpha one"
    path.write_text(json.dumps(data), encoding="utf-8")
    later = time.time() + 5
    os.utime(path, (later, later))
    assert [c.title for c in snapshot.cards(w)] == ["Alpha one"]
    client.delete(f"/api/worlds/{w}/cards/{a['id']}")
    assert snapshot.cards(w) == []


def test_snapshot_reuses_parsed_cards(client, world):
    w = world["id"]
    make(client, world, "A")
    make(client, world, "B")
    first = {c.id: c for c in snapshot.cards(w)}
    again = {c.id: c for c in snapshot.cards(w)}
    assert all(first[k] is again[k] for k in first)
    assert snapshot.version(w) == snapshot.version(w)


def test_card_refs_conditions_and_subtypes(client, world):
    w = world["id"]
    from app.models import CardType, FieldDef, FieldKind
    from app.storage import types as type_store
    sub = type_store.save_card_type(w, CardType(id="", name="Plok Keep", parent="place"))
    kind = type_store.save_card_type(w, CardType(id="", name="Gadget", fields=[
        FieldDef(key="kin", label="Kin", kind=FieldKind.CARD_REFS)]))
    zub = make(client, world, "Zub", "place")
    vend = make(client, world, "Vend", sub.id)
    one = make(client, world, "One", kind.id)
    two = make(client, world, "Two", kind.id)
    make(client, world, "Three", kind.id)
    patch(client, world, one, fields={"kin": [zub["id"]]})
    patch(client, world, two, fields={"kin": [vend["id"]]})

    def cond(op, value=None):
        return titles(run(client, world, types=[kind.id], conditions=[{"field": "kin", "op": op, "value": value}]))

    assert cond("is", zub["id"]) == ["One"] and cond("is", vend["id"]) == ["Two"]
    assert cond("is_type", "place") == ["One", "Two"]  # a subtype counts as its parent
    assert cond("is_type", sub.id) == ["Two"]
    assert cond("empty") == ["Three"] and cond("not_empty") == ["One", "Two"]
    # The same rule on a single card reference.
    holder = make(client, world, "Holder")
    patch(client, world, holder, fields={"home": vend["id"]}, properties=["home"])
    assert titles(run(client, world, types=["character"], conditions=[{"field": "home", "op": "is_type", "value": "place"}])) == ["Holder"]
