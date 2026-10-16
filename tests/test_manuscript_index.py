"""The manuscript's index (M4): "Written in chapters" on a card, "Linked from" on
a chapter, chapters in Ctrl+K, and renames that never rewrite the text unless
asked (then with a history copy and one Undo). Synthetic filler only, in
throwaway folders."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import manuscript_index
from app.storage import paths

MARKS_JS = (Path(__file__).resolve().parents[1] / "app/static/js/marks.js").as_uri()


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def card(client, world, title, type_="character", **extra):
    made = client.post(api(world, "/cards"), json={"type": type_, "title": title}).json()
    if extra:
        made = client.patch(api(world, f"/cards/{made['id']}"), json=extra).json()
    return made["id"]


def plan(client, world, titles, title="Plan"):
    made = client.post(api(world, "/documents"), json={"kind": "plan", "title": title}).json()
    return made["id"], [client.post(api(world, f"/documents/{made['id']}/chapters"), json={"title": t}).json()["chapter_id"] for t in titles]


def write(client, world, plan_id, chapter, text):
    url = api(world, f"/documents/{plan_id}/chapters/{chapter}/text")
    current = client.get(url).json()
    saved = client.put(url, json={"text": text, "base_revision": current["revision"]})
    assert saved.status_code == 200, saved.text
    return saved.json()


def text_of(client, world, plan_id, chapter):
    return client.get(api(world, f"/documents/{plan_id}/chapters/{chapter}/text")).json()["text"]


def written(client, world, card_id):
    got = client.get(api(world, f"/cards/{card_id}/written"))
    assert got.status_code == 200, got.text
    return got.json()


# --- written in chapters ---

def test_a_card_written_in_chapters_by_name_as_spelled_and_by_link(client, world):
    varn = card(client, world, "Varn", aliases=["Old Man"])
    card(client, world, "Varn City", "place")
    p, (one, two, three) = plan(client, world, ["One", "Two", "Three"])
    write(client, world, p, one, "Varn walked. varn lower. The Old Man came.\n[[Varn]] and [[Old Man|him]] by Varn City.")
    write(client, world, p, two, "Nothing here but kaveroli.")
    write(client, world, p, three, "Then Varn.")
    got = written(client, world, varn)
    assert [c["chapter_label"] for c in got["chapters"]] == ["Chapter 1: One", "Chapter 3: Three"]  # in plan order
    first = got["chapters"][0]
    # Names as spelled (not "varn"), aliases, never inside a link, and "Varn City" is another card's.
    assert (first["count"], first["links"], first["names"]) == (4, 2, 2)
    assert [row["via"] for row in first["rows"]] == ["name", "name", "link", "link"]
    text = text_of(client, world, p, one)
    assert [text[r["at"]:r["at"] + r["length"]] for r in first["rows"]] == ["Varn", "Old Man", "[[Varn]]", "[[Old Man|him]]"]
    assert first["plan_title"] == "Plan" and got["count"] == 5
    snippet = first["rows"][0]
    assert snippet["snippet"][snippet["ranges"][0][0]:snippet["ranges"][0][1]] == "Varn"


def test_positions_are_the_pages_utf16_units(client, world):
    varn = card(client, world, "Varn")
    p, (one,) = plan(client, world, ["One"])
    write(client, world, p, one, "🌊 ¿Varn? 🌊🌊 [[Varn]]")
    rows = written(client, world, varn)["chapters"][0]["rows"]
    assert [(r["at"], r["length"]) for r in rows] == [(4, 4), (15, 8)]  # each 🌊 is two UTF-16 units


def test_find_mentions_off_counts_links_but_not_names(client, world):
    quiet = card(client, world, "Hidden One", track_mentions=False)
    p, (one,) = plan(client, world, ["One"])
    write(client, world, p, one, "Hidden One stood. [[Hidden One]] too.")
    chapter = written(client, world, quiet)["chapters"][0]
    assert (chapter["links"], chapter["names"]) == (1, 0)


def test_a_save_re_indexes_only_its_chapter_and_hand_edits_are_found(client, world, monkeypatch):
    varn = card(client, world, "Varn")
    p, chapters = plan(client, world, ["A", "B", "C"])
    for c in chapters:
        write(client, world, p, c, "Varn once.")
    assert written(client, world, varn)["count"] == 3  # built
    reads = []
    original = manuscript_index.ManuscriptIndex._read
    monkeypatch.setattr(manuscript_index.ManuscriptIndex, "_read", lambda self, *a: reads.append(a[:2]) or original(self, *a))
    write(client, world, p, chapters[0], "Varn twice, Varn.")
    assert written(client, world, varn)["count"] == 4
    assert reads == []  # the save indexed its chapter; nothing was read again
    # A file changed by other means (a restore, a hand edit) is found by its new time,
    # at the next sweep (at most a second away; none here).
    monkeypatch.setattr(manuscript_index, "SWEEP_EVERY", 0)
    target = paths.chapter_text_file(world["id"], p, chapters[1])
    data = json.loads(target.read_text(encoding="utf-8"))
    data["text"] = "No names."
    target.write_text(json.dumps(data), encoding="utf-8")
    assert written(client, world, varn)["count"] == 3
    assert reads == [(p, chapters[1])]


def test_a_card_renamed_is_found_by_its_new_name(client, world):
    varn = card(client, world, "Varn")
    p, (one,) = plan(client, world, ["One"])
    write(client, world, p, one, "Varn and Varno met.")
    assert written(client, world, varn)["count"] == 1
    client.patch(api(world, f"/cards/{varn}"), json={"title": "Varno"})
    rows = written(client, world, varn)["chapters"][0]["rows"]
    assert [r["at"] for r in rows] == [9]


def test_chapters_out_of_their_plan_are_not_listed(client, world):
    varn = card(client, world, "Varn")
    p, (one, two) = plan(client, world, ["One", "Two"])
    write(client, world, p, one, "Varn.")
    write(client, world, p, two, "Varn.")
    client.delete(api(world, f"/documents/{p}/chapters/{two}"))  # its text goes to the trash
    assert [c["chapter_id"] for c in written(client, world, varn)["chapters"]] == [one]


# --- linked from ---

def test_linked_from_other_chapters_of_the_plan_and_planner_notes(client, world):
    p, (one, two, three) = plan(client, world, ["The Crossing", "Two", "Three"])
    other, (elsewhere,) = plan(client, world, ["Elsewhere"], title="Other")
    write(client, world, p, two, "See [[The Crossing]] and [[the crossing|there]].")
    write(client, world, p, three, f"Back to [[chapter:@{one}|it]]. Not [[Two]].")
    write(client, world, other, elsewhere, "[[The Crossing]] in another plan reaches nothing there.")
    client.patch(api(world, f"/documents/{p}/chapters/{three}"), json={"note": "Echo [[The Crossing]] here."})
    got = client.get(api(world, f"/documents/{p}/chapters/{one}/linked-from")).json()
    assert [(c["chapter_label"], c["count"]) for c in got["chapters"]] == [("Chapter 2: Two", 2), ("Chapter 3: Three", 1)]
    assert got["chapters"][0]["rows"][0]["at"] == 4
    assert [(n["target"], n["id"], n["count"]) for n in got["notes"]] == [("chapter", three, 1)]


# --- Ctrl+K ---

def test_search_finds_chapter_text_with_a_snippet_and_where_it_is(client, world):
    p, (one, two) = plan(client, world, ["Harbour", "Inland"])
    write(client, world, p, one, "Kaveroli dal tor.\nThe lighthouse keeper sang.")
    write(client, world, p, two, "Dal ma Lighthöuse.")
    hits = client.get(api(world, "/search"), params={"q": "lighthouse", "kinds": "chapter"}).json()["hits"]
    assert [h["kind"] for h in hits] == ["chapter"] * 2
    first = next(h for h in hits if h["id"] == one)
    assert first["title"] == "Chapter 1: Harbour" and first["subtitle"] == "Plan" and first["doc_id"] == p
    text = text_of(client, world, p, one)
    assert text[first["at"]:first["at"] + first["length"]] == "lighthouse"
    assert "lighthouse keeper" in first["snippet"]["text"]
    assert any(h["id"] == two for h in hits)  # accents folded
    title_first = client.get(api(world, "/search"), params={"q": "inland dal", "kinds": "chapter"}).json()["hits"]
    assert title_first[0]["id"] == two
    assert client.get(api(world, "/search"), params={"q": "lighthouse", "kinds": "card"}).json()["hits"] == []
    assert client.get(api(world, "/search"), params={"q": "lighthouse", "tag": "x"}).json()["hits"] == []  # a tag means cards


# --- renames: never rewritten unless asked ---

def test_a_card_rename_leaves_the_text_and_counts_what_it_left_behind(client, world):
    varn = card(client, world, "Varn", aliases=["Old Man"])
    p, (one, two) = plan(client, world, ["One", "Two"])
    write(client, world, p, one, f"[[Varn]] and [[Varn|him]] and [[card:Varn]] and [[card:@{varn}|V]] and [[Old Man]].")
    write(client, world, p, two, "Only [[Varn]].")
    before = {"title": "Varn", "aliases": ["Old Man"]}
    client.patch(api(world, f"/cards/{varn}"), json={"title": "Varno"})
    assert text_of(client, world, p, one).startswith("[[Varn]] and")  # never rewritten by the rename
    found = client.post(api(world, "/manuscript/renamed"), json={"kind": "card", "id": varn, "before": before}).json()
    assert found == {"chapters": 2, "links": 4, "names": ["Varn"]}  # the id form and the alias still reach it


def test_updating_links_keeps_their_words_kept_in_history_and_one_undo(client, world):
    varn = card(client, world, "Varn")
    p, (one, two) = plan(client, world, ["One", "Two"])
    one_text = f"[[Varn]] and [[Varn|him]] and [[card:Varn]] and [[card:@{varn}|V]]."
    write(client, world, p, one, one_text)
    write(client, world, p, two, "Only [[Varn]].")
    client.patch(api(world, f"/cards/{varn}"), json={"title": "Varno"})
    body = {"kind": "card", "id": varn, "before": {"title": "Varn", "aliases": []}}
    done = client.post(api(world, "/manuscript/relink"), json=body).json()
    assert (done["chapters"], done["links"]) == (2, 4) and done["undo"]
    assert text_of(client, world, p, one) == f"[[Varno|Varn]] and [[Varno|him]] and [[Varno|Varn]] and [[card:@{varn}|V]]."
    assert [c["revision"] for c in done["changed"]] == [2, 2]
    kept = client.get(api(world, f"/history/chapter/{p}/{one}")).json()["versions"]
    assert any(v.get("note") == "Before updating links to “Varno”" for v in kept)
    assert client.post(api(world, "/manuscript/renamed"), json=body).json()["links"] == 0
    # One Undo puts every chapter back, unless written in since.
    write(client, world, p, two, "Only [[Varno|Varn]], and more.")
    undone = client.post(api(world, "/manuscript/relink/undo"), json={"undo": done["undo"]}).json()
    assert undone["skipped"] == 1 and [c["chapter_id"] for c in undone["changed"]] == [one]
    assert text_of(client, world, p, one) == one_text
    assert text_of(client, world, p, two) == "Only [[Varno|Varn]], and more."
    gone = client.post(api(world, "/manuscript/relink/undo"), json={"undo": done["undo"]})
    assert gone.status_code == 410 and "version history" in gone.json()["detail"]


def test_a_new_name_others_share_gets_a_link_that_reaches_only_it(client, world):
    varn = card(client, world, "Varn")
    card(client, world, "Kel")
    p, (one,) = plan(client, world, ["One"])
    write(client, world, p, one, "[[Varn]] said.")
    client.patch(api(world, f"/cards/{varn}"), json={"title": "Kel"})
    client.post(api(world, "/manuscript/relink"), json={"kind": "card", "id": varn, "before": {"title": "Varn", "aliases": []}})
    assert text_of(client, world, p, one) == f"[[card:@{varn}|Varn]] said."


def test_a_chapter_rename_updates_links_in_its_own_plan_only(client, world):
    p, (one, two) = plan(client, world, ["The Crossing", "Two"])
    other, (elsewhere,) = plan(client, world, ["The Crossing"], title="Other")
    write(client, world, p, two, "Back at [[The Crossing]].")
    write(client, world, other, elsewhere, "Its own [[The Crossing]].")
    client.patch(api(world, f"/documents/{p}/chapters/{one}"), json={"title": "The Ford"})
    body = {"kind": "chapter", "id": one, "plan_id": p, "before": {"title": "The Crossing"}}
    assert client.post(api(world, "/manuscript/renamed"), json=body).json()["links"] == 1
    client.post(api(world, "/manuscript/relink"), json=body)
    assert text_of(client, world, p, two) == "Back at [[The Ford|The Crossing]]."
    assert text_of(client, world, other, elsewhere) == "Its own [[The Crossing]]."


def test_bad_rename_requests_are_refused(client, world):
    assert client.post(api(world, "/manuscript/renamed"), json={"kind": "word", "id": "x", "before": {}}).status_code == 422
    assert client.post(api(world, "/manuscript/renamed"), json={"kind": "card", "id": "", "before": {}}).status_code == 422
    assert client.post(api(world, "/manuscript/relink/undo"), json={"undo": "nope"}).status_code == 410


# --- the page and the server agree on where a link is ---

LINES = ["a [[b c]] d", "[[x]] y", "e [[f", "g ]] h [[i]]", "[[j]] [[k", "m]] n", "[[ok|shown text]] after", "]] [[ z ]]"]


def test_inside_a_link_is_the_same_on_the_page_and_the_server():
    cases = [(line, i) for line in LINES for i in range(len(line)) if line[i].isalnum()]
    from_python = [manuscript_index.inside_link(line, i) for line, i in cases]
    if not shutil.which("node"):
        pytest.skip("Node isn't installed")
    code = (f"import {{ insideLink }} from {json.dumps(MARKS_JS)};\n"
            f"console.log(JSON.stringify({json.dumps(cases)}.map(([line, i]) => insideLink(line, i))));")
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=60, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == from_python
    # Several lines: each line is its own.
    assert manuscript_index.inside_link("[[a\nb]]", 4) is False
