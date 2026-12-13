"""Export (app/export.py): the Markdown zip, one item as Markdown, and printable
pages. Names Windows accepts and keeps short, links that resolve inside the zip,
cards hidden from readers left out on request, text exactly as typed, nothing
outside the zip and nothing written to the data folder. Placeholder strings
only, in throwaway folders."""

import io
import posixpath
import re
import zipfile

import pytest
from conftest import build_png

from blocks import text_row
from app import export
from app.storage import docs as doc_store, maps as map_store, paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def download(client, worlds, hidden=True):
    answer = client.get("/api/export/markdown", params={"world": [w["id"] for w in worlds], "hidden": str(hidden).lower()})
    assert answer.status_code == 200, answer.text
    return zipfile.ZipFile(io.BytesIO(answer.content)), answer


def texts(archive):
    return {n: archive.read(n).decode("utf-8") for n in archive.namelist() if n.endswith(".md")}


LINK = re.compile(r"\]\(<([^>]*)>\)")
ANCHOR = re.compile(r'<a id="([^"]+)"></a>')


def broken_links(archive):
    """Every relative link in every Markdown file: its file must be in the zip, and
    its anchor in that file."""
    names = set(archive.namelist())
    files = texts(archive)
    broken = []
    for name, text in files.items():
        for target in LINK.findall(text):
            path, _, anchor = target.partition("#")
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), path)) if path else name
            if resolved not in names:
                broken.append((name, target, "no such file"))
            elif anchor and anchor not in ANCHOR.findall(files.get(resolved, "")):
                broken.append((name, target, "no such anchor"))
    return broken


def rich_world(client, world):
    """Cards in a folder and not, linked both ways, a card property, a picture, a
    plan naming cards, a timeline, a language with linked words."""
    folder = client.post(api(world, "/folders"), json={"name": "Shelf"}).json()["id"]
    types = client.get(api(world, "/card-types")).json()
    character = next(t for t in types if t["id"] == "character")
    fields = list(character["fields"]) + [{"label": "Leader", "kind": "card_ref"}]
    leader = next(f["key"] for f in client.put(api(world, "/card-types/character"), json={
        "name": character["name"], "icon": character["icon"], "fields": fields}).json()["fields"] if f["label"] == "Leader")
    a = client.post(api(world, "/cards"), json={"type": "character", "title": "Card A",
                                                "body": [text_row("One", "Placeholder *text*\nsecond line | pipe")]}).json()
    b = client.post(api(world, "/cards"), json={"type": "character", "title": "Card B"}).json()
    client.patch(api(world, f"/cards/{b['id']}"), json={"folder_id": folder, "fields": {leader: a["id"]}})
    client.post(api(world, f"/cards/{a['id']}/links"), json={"target_card_id": b["id"], "relation": "ally-of"})
    up = client.post(api(world, f"/cards/{a['id']}/images"), files={"file": ("p.png", build_png(), "image/png")}, data={"as_hero": "true"})
    assert up.status_code == 201, up.text
    plan = client.post(api(world, "/documents"), json={"kind": "plan", "title": "Plan"}).json()
    chapter = client.post(api(world, f"/documents/{plan['id']}/chapters"), json={"title": "One"}).json()["chapter_id"]
    client.post(api(world, f"/documents/{plan['id']}/scenes"), json={"chapter_id": chapter, "title": "Scene", "pov": a["id"],
                                                                    "place": b["id"], "cards": [a["id"], b["id"]], "note": "Note text"})
    timeline = client.post(api(world, "/documents"), json={"kind": "timeline", "title": "History"}).json()
    client.post(api(world, f"/documents/{timeline['id']}/entries"), json={"title": "Event", "card_id": a["id"], "place_id": b["id"],
                                                                           "start": {"era": "year", "year": 3}})
    client.post(api(world, f"/documents/{timeline['id']}/entries"), json={"title": "Undated event"})
    lang = client.post(api(world, "/languages"), data={"name": "Testlang", "script": "vellum"}).json()
    w1 = client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "zub", "senses": [{"definition": "p1", "example": "e1"}]}).json()["word"]
    w2 = client.post(api(world, f"/languages/{lang['id']}/words"), json={"spelling": "plok"}).json()["word"]
    client.post(api(world, f"/languages/{lang['id']}/words/{w2['id']}/relations"), json={"type": "derived_from", "target_word_id": w1["id"]})
    return {"a": a, "b": b, "plan": plan, "timeline": timeline, "lang": lang, "folder": folder}


def a_map(world_id, title, pins=(), stamps=0, parent="", size=64):
    doc = map_store.create_map(world_id, title, size, size)
    if parent:
        doc_store.edit_data(world_id, doc.id, lambda data: data.update(parent_map_id=parent))
    layers = [{"id": "layer-0001", "name": "Layer 01", "pins": list(pins)}] if pins else []
    map_store.save_overlays(world_id, doc.id, {"layers": layers, "stamps": [
        {"id": f"stamp-{n:04d}", "stamp": "stamp-a", "x": n, "y": n} for n in range(1, stamps + 1)]})
    return doc


# --- maps ---

def test_the_readme_lists_maps_and_each_has_its_size_parent_pins_and_stamp_count(client, world):
    a = client.post(api(world, "/cards"), json={"type": "character", "title": "Card 0001"}).json()
    parent = a_map(world["id"], "Map 01", size=128)
    a_map(world["id"], "Map 02", parent=parent.id, stamps=3, pins=[
        {"id": "pin-0001", "x": 10.4, "y": 20.6, "card_id": a["id"]},
        {"id": "pin-0002", "x": 5, "y": 6, "map_id": parent.id},
        {"id": "pin-0003", "x": 7, "y": 8}])
    archive, answer = download(client, [world])
    root = "Testworld"
    assert answer.headers["x-export-problems"] == "0"
    files = texts(archive)
    readme = files[f"{root}/README.md"]
    assert "## Maps (2)" in readme and "[Map 01](<Maps/Map 01.md>)" in readme and "[Map 02](<Maps/Map 02.md>)" in readme
    assert files[f"{root}/Maps/Map 01.md"] == "# Map 01\n\nSize: 128 x 128 cells\n\nStamps: 0\n"
    text = files[f"{root}/Maps/Map 02.md"]
    assert "Size: 64 x 64 cells" in text and "Parent map: [Map 01](<Map 01.md>)" in text
    assert "## Pins: Layer 01" in text and "- [Card 0001](<../Cards/Card 0001.md>) (10, 21)" in text
    assert "- [Map 01](<Map 01.md>) (5, 6)" in text and "- (not linked) (7, 8)" in text and text.rstrip().endswith("Stamps: 3")
    assert broken_links(archive) == []
    assert not [n for n in archive.namelist() if n.endswith((".png", ".bin"))]


def test_two_maps_with_one_title_get_distinct_files(client, world):
    a_map(world["id"], "Map 01")
    a_map(world["id"], "Map 01")
    archive, _ = download(client, [world])
    found = sorted(n for n in archive.namelist() if "/Maps/" in n)
    assert found == ["Testworld/Maps/Map 01 (2).md", "Testworld/Maps/Map 01.md"]
    assert broken_links(archive) == []


# --- names ---

@pytest.mark.parametrize("given, expected", [
    ("CON", "_CON"), ("con.md", "_con.md"), ("Lpt1", "_Lpt1"), ("COM9.txt", "_COM9.txt"), ("NUL ", "_NUL"),
    ('a<b>c:d"e/f\\g|h?i*j', "a b c d e f g h i j"), ("name.", "name"), ("  spaced  ", "spaced"), ("...", "Untitled"),
    ("", "Untitled"), ("tab\there", "tab here"), ("Cafe\u0301", "Café"), ("..\\..\\escape", "escape"),
])
def test_names_are_safe_on_windows(given, expected):
    assert export.safe_name(given) == expected


def test_names_are_unique_ignoring_case_and_kept_short():
    names = export.Names()
    first = names.add("W/Cards", "Title", ".md")
    assert names.add("W/Cards", "title", ".md") == "W/Cards/title (2).md" and first == "W/Cards/Title.md"
    long = names.add("W/Cards/" + "f" * 60, "x" * 300, ".md")
    assert len(long) <= export.MAX_PATH and long.endswith(".md")
    assert names.add("W/Cards/" + "f" * 60, "x" * 300, ".md") != long  # still unique when cut short


def test_unsafe_paths_never_reach_the_zip():
    for bad in ("../x.md", "/abs.md", "C:/x.md", "a//b.md", "a/./b.md", "a\\b.md", "x" * 200):
        with pytest.raises(export.ExportError):
            export._check_name(bad)


# --- the zip ---

def test_a_world_with_images_and_languages_and_every_link_resolves(client, world, data_dir):
    made = rich_world(client, world)
    archive, answer = download(client, [world])
    names = archive.namelist()
    root = names[0].split("/")[0]
    assert root == "Testworld" and answer.headers["x-export-problems"] == "0"
    zip_name = re.search(r'filename="([^"]+)"', answer.headers["content-disposition"]).group(1)
    assert zip_name.startswith("Testworld Markdown ") and len(zip_name) - len(".zip") <= 50
    assert f"{root}/Cards/Card A.md" in names and f"{root}/Cards/Shelf/Card B.md" in names  # by folder
    assert {f"{root}/Plans/Plan.md", f"{root}/Timelines/History.md", f"{root}/Dictionaries/Testlang.md",
            f"{root}/Reference.md", f"{root}/README.md"} <= set(names)
    picture = [n for n in names if n.startswith(f"{root}/images/")]
    stored = paths.card_images_dir(world["id"], made["a"]["id"])
    originals = {p.read_bytes() for p in stored.iterdir() if not p.name.endswith(".thumb.webp")}
    assert len(picture) == 1 and archive.read(picture[0]) in originals  # the picture itself, not a thumbnail
    assert broken_links(archive) == []
    files = texts(archive)
    card = files[f"{root}/Cards/Card A.md"]
    assert card.startswith(f'---\nid: "{made["a"]["id"]}"\ntype: "Character"\ntags: []\naliases: []\n---\n')
    assert "Placeholder *text*\nsecond line | pipe" in card  # the text exactly as typed
    assert "## Links" in card and "ally of [Card B](<Shelf/Card B.md>)" in card
    assert "## Linked from" in card and "Leader" in card and "## Appears in" in card
    assert "Scene" in card and "point of view" in card and "Event" in card
    other = files[f"{root}/Cards/Shelf/Card B.md"]
    assert "| Leader | [Card A](<../Card A.md>) |" in other
    plan = files[f"{root}/Plans/Plan.md"]
    assert "## Chapter 1: One" in plan and "1.1 Scene" in plan and "- Point of view: [Card A](<../Cards/Card A.md>)" in plan and "Note text" in plan
    timeline = files[f"{root}/Timelines/History.md"]
    assert "| Date | Until | Entry | Card | Place | Note |" in timeline and "## Undated" in timeline and "Undated event" in timeline
    dictionary = files[f"{root}/Dictionaries/Testlang.md"]
    assert dictionary.index("plok") < dictionary.index("zub") and "1. p1" in dictionary and "Example: e1" in dictionary
    assert "Derived from: [zub](<#w-" in dictionary  # a word in the same dictionary: the same file
    reference = files[f"{root}/Reference.md"]
    assert "## Calendar" in reference and "## Card types" in reference and "| Leader | card_ref |" in reference


def test_cards_hidden_from_readers_are_kept_by_default_and_left_out_on_request(client, world):
    made = rich_world(client, world)
    client.patch(api(world, f"/cards/{made['b']['id']}"), json={"visible": False})
    archive, _ = download(client, [world])
    files = texts(archive)
    assert "hidden_from_readers: true" in files["Testworld/Cards/Shelf/Card B.md"]
    archive, _ = download(client, [world], hidden=False)
    files = texts(archive)
    assert not [n for n in archive.namelist() if "Card B" in n]
    everything = "\n".join(files.values())
    assert "Card B" not in everything  # no link, property, scene, entry or list names it
    assert "left out" in files["Testworld/README.md"] and broken_links(archive) == []


def test_an_empty_world(client, world):
    archive, answer = download(client, [world])
    assert sorted(archive.namelist()) == ["Testworld/README.md", "Testworld/Reference.md"]
    assert answer.headers["x-export-problems"] == "0"


def test_a_very_long_title_and_clashing_names(client, world):
    long_title = "Placeholder " * 30
    for title in (long_title, long_title, "Same", "same", "CON", "a/b:c"):
        client.post(api(world, "/cards"), json={"type": "character", "title": title.strip()})
    archive, _ = download(client, [world])
    names = archive.namelist()
    assert all(len(n) <= export.MAX_PATH for n in names) and len(names) == len(set(n.casefold() for n in names))
    cards = [n for n in names if "/Cards/" in n]
    assert len(cards) == 6 and "Testworld/Cards/_CON.md" in cards and "Testworld/Cards/a b c.md" in cards
    assert broken_links(archive) == []


def test_the_zip_and_its_paths_fit_windows_from_a_deep_folder(client, world):
    """Unzipped beside the project (67 characters deep) into a folder named after the
    zip, the longest world name and title still stay under 260."""
    long = client.post("/api/worlds", json={"name": "W" * 120}).json()
    client.post(f"/api/worlds/{long['id']}/cards", json={"type": "character", "title": "T" * 300})
    archive, answer = download(client, [long])
    stem = re.search(r'filename="([^"]+)"', answer.headers["content-disposition"]).group(1)[:-len(".zip")]
    deepest = max(len(n) for n in archive.namelist())
    assert 67 + 1 + len(stem) + 1 + deepest < 260, (len(stem), deepest)


def test_two_worlds_of_the_same_name_get_their_own_folders(client, world):
    other = client.post("/api/worlds", json={"name": "Testworld"}).json()
    archive, _ = download(client, [world, other])
    assert {n.split("/")[0] for n in archive.namelist()} == {"Testworld", "Testworld (2)"}


def test_a_picture_that_cant_be_read_is_named_not_skipped(client, world):
    made = rich_world(client, world)
    for picture in paths.card_images_dir(world["id"], made["a"]["id"]).iterdir():
        if not picture.name.endswith(".thumb.webp"):
            picture.unlink()
    archive, answer = download(client, [world])
    assert answer.headers["x-export-problems"] == "1"
    assert "## Not exported" in texts(archive)["Testworld/README.md"] and "Card A" in texts(archive)["Testworld/README.md"]


def test_exporting_writes_nothing_in_the_data_folder_and_leaves_out_trash_and_history(client, world, data_dir):
    made = rich_world(client, world)
    client.patch(api(world, f"/cards/{made['a']['id']}"), json={"title": "Card A"})  # a version kept in history
    gone = client.post(api(world, "/cards"), json={"type": "character", "title": "Deleted"}).json()
    client.delete(api(world, f"/cards/{gone['id']}"))
    before = sorted((str(p), p.stat().st_mtime_ns) for p in data_dir.parent.rglob("*"))
    archive, _ = download(client, [world])
    assert sorted((str(p), p.stat().st_mtime_ns) for p in data_dir.parent.rglob("*")) == before
    assert not [n for n in archive.namelist() if "/history/" in n or "/trash/" in n or "Deleted" in n]


# --- one item, and printing ---

def test_one_item_as_markdown_names_others_without_links(client, world):
    made = rich_world(client, world)
    answer = client.get(api(world, f"/export/card/{made['a']['id']}"))
    assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/markdown")
    assert 'filename="Card A.md"' in answer.headers["content-disposition"]
    assert "](<" not in answer.text and "ally of Card B" in answer.text and "picture not included" in answer.text
    for kind, key in (("plan", "plan"), ("timeline", "timeline"), ("language", "lang")):
        one = client.get(api(world, f"/export/{kind}/{made[key]['id']}"))
        assert one.status_code == 200 and "](<" not in one.text, kind
    assert client.get(api(world, f"/export/canvas/{made['a']['id']}")).status_code == 422
    assert client.get(api(world, "/export/card/no-such-card")).status_code == 404


def test_printable_pages_for_each_kind_with_everything_escaped(client, world):
    made = rich_world(client, world)
    client.patch(api(world, f"/cards/{made['a']['id']}"), json={"title": "<script>alert(1)</script>"})
    page = client.get(f"/worlds/{world['id']}/print/card/{made['a']['id']}")
    assert page.status_code == 200 and "<script>alert" not in page.text and "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text
    assert "/static/css/print.css" in page.text and 'data-style="' in page.text
    assert "Placeholder *text*\nsecond line | pipe" in page.text.replace("&#x27;", "'")
    for kind, key, expect in (("plan", "plan", "pr-scene"), ("timeline", "timeline", "pr-list"), ("language", "lang", "pr-word")):
        printed = client.get(f"/worlds/{world['id']}/print/{kind}/{made[key]['id']}")
        assert printed.status_code == 200 and expect in printed.text, kind
    assert client.get(f"/worlds/{world['id']}/print/canvas/{made['a']['id']}").status_code == 404


# --- captions and the order of images (P1) ---

def _pictured(client, world, title="Holder", visible=True):
    card = client.post(api(world, "/cards"), json={"type": "character", "title": title, "visible": visible}).json()
    url = api(world, f"/cards/{card['id']}")
    for name in ("one.png", "two.png", "three.png"):
        client.post(f"{url}/images", files={"file": (name, build_png(), "image/png")})
    ids = [i["id"] for i in client.get(url).json()["card"]["images"]]
    client.patch(f"{url}/images/{ids[0]}", json={"caption": "first *caption* [x]"})
    client.patch(f"{url}/images/{ids[2]}", json={"caption": "third caption"})
    client.put(f"{url}/images/order", json={"ids": [ids[0], ids[2], ids[1]]})
    return card, ids, url


def test_markdown_shows_captions_as_text_in_the_cards_order(client, world):
    card, ids, _ = _pictured(client, world)
    archive, _ = download(client, [world])
    md = next(t for n, t in texts(archive).items() if n.endswith("Holder.md"))
    assert md.index("images/Holder/one.png") < md.index("images/Holder/three.png") < md.index("images/Holder/two.png")
    assert "\n*first \\*caption\\* \\[x\\]*\n" in md and "\n*third caption*\n" in md
    assert not broken_links(archive)


def test_hidden_cards_images_and_captions_stay_out_when_hidden_cards_do(client, world):
    hidden, _, _ = _pictured(client, world, "Secret", visible=False)
    client.patch(api(world, f"/cards/{hidden['id']}"), json={"visible": False})
    shown, ids, url = _pictured(client, world, "Open")
    client.patch(f"{url}/images/{ids[1]}", json={"caption": "open words"})
    secret = client.get(api(world, f"/cards/{hidden['id']}")).json()["card"]
    client.patch(api(world, f"/cards/{hidden['id']}/images/{secret['images'][1]['id']}"), json={"caption": "secret words"})

    archive, _ = download(client, [world], hidden=False)
    names = archive.namelist()
    assert not [n for n in names if "/images/Secret" in n] and [n for n in names if "/images/Open" in n]
    all_text = "".join(texts(archive).values())
    assert "open words" in all_text and "secret words" not in all_text

    archive, _ = download(client, [world], hidden=True)
    assert [n for n in archive.namelist() if "/images/Secret" in n]
    assert "secret words" in "".join(texts(archive).values())


def test_a_printed_card_shows_its_images_with_captions_escaped_and_names_a_missing_file(client, world):
    card, ids, url = _pictured(client, world)
    client.patch(f"{url}/images/{ids[1]}", json={"caption": "<b>not markup</b>"})
    page = client.get(f"/worlds/{world['id']}/print/card/{card['id']}")
    assert page.status_code == 200
    body = page.text
    for image in ids:
        assert f'/cards/{card["id"]}/images/{image}"' in body
    assert body.index(ids[0]) < body.index(ids[2]) < body.index(ids[1])  # the card's order, hero first
    assert "<figcaption>first *caption* [x]</figcaption>" in body
    assert "&lt;b&gt;not markup&lt;/b&gt;" in body and "<b>not markup" not in body

    stored = client.get(url).json()["card"]["images"][1]
    paths.image_file(world["id"], card["id"], stored["file"]).unlink()
    assert "third caption (picture not available)" in client.get(f"/worlds/{world['id']}/print/card/{card['id']}").text


def test_a_printed_card_without_images_is_as_it_was(client, world):
    card = client.post(api(world, "/cards"), json={"type": "character", "title": "Plain"}).json()
    body = client.get(f"/worlds/{world['id']}/print/card/{card['id']}").text
    assert "pr-figure" not in body and "Pictures" not in body


# --- notes on a canvas (P2) ---

def _canvas(client, world, title, notes=(), folder=""):
    canvas = client.post(api(world, "/documents"), json={"kind": "canvas", "title": title}).json()
    url = api(world, f"/documents/{canvas['id']}")
    if notes:
        client.post(url + "/notes", json={"notes": [{"text": t, "x": x, "y": y} for t, x, y in notes]})
    return canvas, url


def test_a_canvas_is_exported_only_if_it_has_notes_and_the_readme_says_so(client, world):
    _canvas(client, world, "Only cards")
    emptied, url = _canvas(client, world, "Emptied", [("gone soon", 0, 0)])
    item = client.get(url).json()["data"]["items"][0]["id"]
    client.patch(f"{url}/notes/{item}", json={"text": "   "})
    _canvas(client, world, "With notes", [("placeholder", 0, 0)])

    archive, _ = download(client, [world])
    names = archive.namelist()
    canvases = [n for n in names if "/Canvases/" in n]
    assert canvases == ["Testworld/Canvases/With notes.md"]
    readme = texts(archive)["Testworld/README.md"]
    assert "A canvas is exported only if it has notes or checklists, as text; its frames, connectors, status labels and drawings aren't exported." in readme
    assert "## Canvases (1)" in readme and "With notes.md" in readme
    assert not broken_links(archive)


def test_a_world_with_no_canvas_notes_still_says_so_and_has_no_canvases_folder(client, world):
    _canvas(client, world, "Only cards")
    archive, _ = download(client, [world])
    assert not [n for n in archive.namelist() if "/Canvases/" in n]
    readme = texts(archive)["Testworld/README.md"]
    assert "A canvas is exported only if it has notes or checklists, as text; its frames, connectors, status labels and drawings aren't exported." in readme and "## Canvases" not in readme


def test_a_canvas_file_holds_its_notes_as_typed_in_reading_order_and_its_cards(client, world):
    shown = client.post(api(world, "/cards"), json={"type": "character", "title": "Shown"}).json()
    hidden = client.post(api(world, "/cards"), json={"type": "character", "title": "Hidden one"}).json()
    client.patch(api(world, f"/cards/{hidden['id']}"), json={"visible": False})
    canvas, url = _canvas(client, world, "Board", [
        ("lowest", 0, 900), ("right of top", 500, 10), ("top *as typed*\n\n# not a heading\nHidden one", 10, 10)])
    client.post(url + "/items", json={"cards": [{"card_id": shown["id"], "x": 0, "y": 0}, {"card_id": hidden["id"], "x": 200, "y": 0}]})

    archive, _ = download(client, [world], hidden=False)
    md = texts(archive)["Testworld/Canvases/Board.md"]
    assert md.index("top *as typed*") < md.index("right of top") < md.index("lowest")
    assert "top *as typed*\n\n# not a heading\nHidden one\n" in md  # the text is never changed
    assert "## Notes (3)" in md and "## Cards on it (1)" in md and "Shown" in md
    assert "Hidden one](" not in md and "- Hidden one" not in md and not broken_links(archive)
    assert "\"x\"" not in md and "900" not in md  # positions give the order only

    archive, _ = download(client, [world], hidden=True)
    assert "## Cards on it (2)" in texts(archive)["Testworld/Canvases/Board.md"]


def test_a_canvas_still_cant_be_printed_or_exported_on_its_own(client, world):
    canvas, _ = _canvas(client, world, "Board", [("placeholder", 0, 0)])
    assert client.get(api(world, f"/export/canvas/{canvas['id']}")).status_code == 422
    assert client.get(f"/worlds/{world['id']}/print/canvas/{canvas['id']}").status_code == 404


# --- regions, paths, labels, scale and nesting on a map's page ---

def test_a_map_page_lists_regions_paths_labels_and_the_scale(client, world):
    a = client.post(api(world, "/cards"), json={"type": "character", "title": "Card 0001"}).json()
    parent = a_map(world["id"], "Map 01", size=128)
    doc = a_map(world["id"], "Map 02", parent=parent.id)
    doc_store.patch_doc(world["id"], doc.id, {"data": {"scale": {"cells": 10, "distance": 25.5, "unit": "km"}}})
    layers = [{"id": "layer-0001", "name": "Layer 01",
               "regions": [{"id": "r1", "points": [[0, 0], [5, 0], [5, 5]], "name": "Region A", "card_id": a["id"]},
                           {"id": "r2", "points": [[0, 0], [5, 0], [5, 5]], "map_id": parent.id},
                           {"id": "r3", "points": [[0, 0], [5, 0], [5, 5], [0, 5]]}],
               "paths": [{"id": "p1", "points": [[0, 0], [5, 5], [9, 9]], "name": "Path A"}, {"id": "p2", "points": [[1, 1], [2, 2]], "card_id": a["id"]}],
               "labels": [{"id": "l1", "x": 10.4, "y": 20.6, "text": "Label A"}]},
              {"id": "layer-0002", "name": "Layer 02", "pins": [{"id": "pin-1", "x": 1, "y": 2, "card_id": a["id"]}]}]
    map_store.save_overlays(world["id"], doc.id, {"layers": layers})
    archive, answer = download(client, [world])
    assert answer.headers["x-export-problems"] == "0"
    text = texts(archive)["Testworld/Maps/Map 02.md"]
    assert text.startswith("# Map 02\n\nSize: 64 x 64 cells\n\nScale: 10 cells = 25.5 km\n\nParent map: [Map 01](<Map 01.md>)\n")
    assert "## Regions: Layer 01\n\n- Region A: [Card 0001](<../Cards/Card 0001.md>) (3 corners)\n- [Map 01](<Map 01.md>) (3 corners)\n- (not linked) (4 corners)\n" in text
    assert "## Paths: Layer 01\n\n- Path A (3 points)\n- [Card 0001](<../Cards/Card 0001.md>) (2 points)\n" in text
    assert "## Labels: Layer 01\n\n- Label A (10, 21)\n" in text
    assert "## Pins: Layer 02\n\n- [Card 0001](<../Cards/Card 0001.md>) (1, 2)\n" in text
    assert text.rstrip().endswith("Stamps: 0")
    assert broken_links(archive) == []


def test_a_parent_that_was_deleted_reads_as_no_parent_in_the_export(client, world):
    parent = a_map(world["id"], "Map 01")
    a_map(world["id"], "Map 02", parent=parent.id)
    doc_store.delete_doc(world["id"], parent.id)
    archive, _ = download(client, [world])
    assert "Parent map" not in texts(archive)["Testworld/Maps/Map 02.md"] and broken_links(archive) == []


def test_card_refs_are_written_as_links_and_linked_from(client, world):
    holder = client.post(api(world, "/cards"), json={"type": "character", "title": "Holder"}).json()
    zub = client.post(api(world, "/cards"), json={"type": "character", "title": "Zub"}).json()
    plok = client.post(api(world, "/cards"), json={"type": "character", "title": "Plok"}).json()
    answer = client.patch(api(world, f"/cards/{holder['id']}"), json={"custom_properties": [
        {"id": "p1", "label": "Vend", "kind": "card_refs", "value": [zub["id"], plok["id"]]}]})
    assert answer.status_code == 200, answer.text
    archive, _ = download(client, [world])
    pages = texts(archive)
    mine = next(t for t in pages.values() if "# Holder" in t)
    assert "| Vend |" in mine and "[Zub]" in mine and "[Plok]" in mine and ", " in mine
    zub_page = next(t for t in pages.values() if "# Zub" in t)
    assert "## Linked from" in zub_page and "[Holder](<Holder.md>): Vend" in zub_page
