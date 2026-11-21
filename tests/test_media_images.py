"""Media blocks' pictures (spec 12): copying another card's picture gives this card
a file of its own, so no picture is ever shared between two cards, through
deleting, the trash, export and backups. Identical files aren't copied twice (a
content hash). A picture deleted from the gallery stays named by its block, so the
card can still be saved, and works again once it's back. Placeholder text only."""
import hashlib
import io
import zipfile

from blocks import text_row
from conftest import build_png

from app.storage import backups, paths


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


def new_card(client, world, title):
    answer = client.post(api(world, "/cards"), json={"type": "character", "title": title})
    assert answer.status_code == 201, answer.text
    return answer.json()


def upload(client, world, card, size=40, name="p.png"):
    answer = client.post(api(world, f"/cards/{card['id']}/images"), files={"file": (name, build_png(size), "image/png")})
    assert answer.status_code == 201, answer.text
    return answer.json()


def get(client, world, card):
    return client.get(api(world, f"/cards/{card['id']}")).json()["card"]


def copy(client, world, card, source, image_id):
    return client.post(api(world, f"/cards/{card['id']}/images/copy"), json={"from_card_id": source["id"], "image_id": image_id})


def media_row(*image_ids, captions=None):
    captions = captions or [""] * len(image_ids)
    return {"id": "rm", "widths": [1.0], "blocks": [{"id": "bm", "kind": "media", "title": "", "show_title": True, "title_size": 2,
            "collapsed": False, "data": {"images": [{"image_id": i, "caption": c} for i, c in zip(image_ids, captions)], "show_captions": True}}]}


def folder_files(world, card):
    folder = paths.card_images_dir(world["id"], card["id"])
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def digest(world, card, image):
    return hashlib.sha256(paths.image_file(world["id"], card["id"], image["file"]).read_bytes()).hexdigest()


def test_a_copy_is_a_file_of_its_own_on_the_other_card(client, world):
    a, b = new_card(client, world, "zub"), new_card(client, world, "plok")
    picture = upload(client, world, a)
    answer = copy(client, world, b, a, picture["id"])
    assert answer.status_code == 200, answer.text
    made = answer.json()
    assert made["copied"] is True and made["image"]["id"] != picture["id"]
    assert made["image"]["width"] == picture["width"] and made["image"]["original_name"] == picture["original_name"]
    a_now, b_now = get(client, world, a), get(client, world, b)
    assert [i["id"] for i in a_now["images"]] == [picture["id"]]  # the source card is untouched
    assert [i["id"] for i in b_now["images"]] == [made["image"]["id"]]
    assert b_now["hero_image"] == made["image"]["id"]  # as an upload: the main image of a card that had none
    copy_file = paths.image_file(world["id"], b["id"], made["image"]["file"])
    source_file = paths.image_file(world["id"], a["id"], picture["file"])
    assert copy_file != source_file and copy_file.read_bytes() == source_file.read_bytes()
    assert paths.image_file(world["id"], b["id"], f"{made['image']['id']}.thumb.webp").is_file()
    served = client.get(f"/worlds/{world['id']}/cards/{b['id']}/images/{made['image']['id']}")
    assert served.status_code == 200 and served.content == source_file.read_bytes()


def test_an_identical_file_is_used_again_not_copied_twice(client, world):
    a, b = new_card(client, world, "zub"), new_card(client, world, "plok")
    picture = upload(client, world, a)
    first = copy(client, world, b, a, picture["id"]).json()
    files = folder_files(world, b)
    again = copy(client, world, b, a, picture["id"]).json()
    assert again == {"image": first["image"], "copied": False}
    assert folder_files(world, b) == files and len(get(client, world, b)["images"]) == 1
    # The same bytes uploaded to the card before: that one is used.
    c = new_card(client, world, "vend")
    own = upload(client, world, c)
    assert copy(client, world, c, a, picture["id"]).json() == {"image": own, "copied": False}
    # Different bytes: a copy.
    other = upload(client, world, a, size=50)
    assert copy(client, world, c, a, other["id"]).json()["copied"] is True
    # A picture of the card itself is itself.
    assert copy(client, world, a, a, picture["id"]).json() == {"image": picture, "copied": False}


def test_a_duplicate_cards_pictures_are_its_own_and_match_by_content(client, world):
    a = new_card(client, world, "zub")
    picture = upload(client, world, a)
    dup = client.post(api(world, f"/cards/{a['id']}/duplicate")).json()
    assert [i["id"] for i in dup["images"]] == [picture["id"]]  # same ids, its own folder
    assert copy(client, world, dup, a, picture["id"]).json() == {"image": dup["images"][0], "copied": False}
    assert paths.image_file(world["id"], dup["id"], picture["file"]) != paths.image_file(world["id"], a["id"], picture["file"])


def test_deleting_and_restoring_either_card_or_picture_never_touches_the_other(client, world):
    a, b = new_card(client, world, "zub"), new_card(client, world, "plok")
    picture = upload(client, world, a)
    made = copy(client, world, b, a, picture["id"]).json()["image"]
    url_b = f"/worlds/{world['id']}/cards/{b['id']}/images/{made['id']}"
    # The source's picture to the trash: the copy still shows, and the other way round.
    entry = client.delete(api(world, f"/cards/{a['id']}/images/{picture['id']}")).json()["trash"]
    assert client.get(url_b).status_code == 200
    assert client.post(api(world, f"/trash/{entry}/restore")).status_code == 200
    assert [i["id"] for i in get(client, world, a)["images"]] == [picture["id"]]
    entry = client.delete(api(world, f"/cards/{b['id']}/images/{made['id']}")).json()["trash"]
    assert client.get(f"/worlds/{world['id']}/cards/{a['id']}/images/{picture['id']}").status_code == 200
    client.post(api(world, f"/trash/{entry}/restore"))
    # The whole source card to the trash and back.
    entry = client.delete(api(world, f"/cards/{a['id']}")).json()["trash"]
    assert client.get(url_b).status_code == 200 and digest(world, b, made) == hashlib.sha256(build_png()).hexdigest()
    assert client.post(api(world, f"/trash/{entry}/restore")).status_code == 200
    assert client.get(f"/worlds/{world['id']}/cards/{a['id']}/images/{picture['id']}").status_code == 200
    assert client.get(url_b).status_code == 200


def test_a_media_block_may_keep_naming_a_picture_deleted_from_the_gallery(client, world):
    a, b = new_card(client, world, "zub"), new_card(client, world, "plok")
    picture = upload(client, world, a)
    card = get(client, world, a)
    saved = client.patch(api(world, f"/cards/{a['id']}"), json={"base_revision": card["revision"], "body": [media_row(picture["id"], captions=["vend"])]})
    assert saved.status_code == 200, saved.text
    entry = client.delete(api(world, f"/cards/{a['id']}/images/{picture['id']}")).json()["trash"]
    card = get(client, world, a)
    assert card["images"] == [] and card["body"][0]["blocks"][0]["data"]["images"][0]["image_id"] == picture["id"]
    # Still saved with the block naming it; its caption kept.
    body = [media_row(picture["id"], captions=["vend plok"]), text_row("", "zub")]
    again = client.patch(api(world, f"/cards/{a['id']}"), json={"base_revision": card["revision"], "body": body})
    assert again.status_code == 200, again.text
    assert again.json()["body"][0]["blocks"][0]["data"]["images"] == [{"image_id": picture["id"], "caption": "vend plok"}]
    # A picture of another card, never on this one, is refused.
    other = upload(client, world, b)
    refused = client.patch(api(world, f"/cards/{a['id']}"), json={"base_revision": again.json()["revision"], "body": [media_row(picture["id"], other["id"])]})
    assert refused.status_code == 422
    # Back from the trash: the block shows it again, unchanged.
    client.post(api(world, f"/trash/{entry}/restore"))
    card = get(client, world, a)
    assert [i["id"] for i in card["images"]] == [picture["id"]]
    assert card["body"][0]["blocks"][0]["data"]["images"][0]["image_id"] == picture["id"]


def test_removing_a_picture_from_a_block_leaves_it_on_the_card(client, world):
    a = new_card(client, world, "zub")
    first, second = upload(client, world, a), upload(client, world, a, size=50)
    card = get(client, world, a)
    card = client.patch(api(world, f"/cards/{a['id']}"), json={"base_revision": card["revision"], "body": [media_row(first["id"], second["id"])]}).json()
    card = client.patch(api(world, f"/cards/{a['id']}"), json={"base_revision": card["revision"], "body": [media_row(second["id"])]}).json()
    assert [i["id"] for i in card["images"]] == [first["id"], second["id"]]
    assert len(folder_files(world, a)) == 4  # both pictures and their thumbnails


def test_the_world_listing_has_every_card_with_pictures(client, world):
    a, b = new_card(client, world, "zub"), new_card(client, world, "plok")
    new_card(client, world, "vend")
    picture = upload(client, world, a)
    listed = client.get(api(world, "/images")).json()["cards"]
    assert [(c["card_id"], [i["id"] for i in c["images"]]) for c in listed] == [(a["id"], [picture["id"]])]
    copy(client, world, b, a, picture["id"])
    assert {c["card_id"] for c in client.get(api(world, "/images")).json()["cards"]} == {a["id"], b["id"]}


def test_export_and_backups_hold_each_cards_own_file(client, world):
    a, b = new_card(client, world, "zub"), new_card(client, world, "plok")
    picture = upload(client, world, a)
    made = copy(client, world, b, a, picture["id"]).json()["image"]
    card = get(client, world, b)
    client.patch(api(world, f"/cards/{b['id']}"), json={"base_revision": card["revision"], "body": [media_row(made["id"], captions=["vend"])]})
    answer = client.get("/api/export/markdown", params={"world": [world["id"]]})
    archive = zipfile.ZipFile(io.BytesIO(answer.content))
    pngs = [n for n in archive.namelist() if n.endswith(".png")]
    assert len(pngs) == 2 and len({n.rsplit("/", 2)[-2] for n in pngs}) == 2  # one in each card's folder
    page = next(archive.read(n).decode() for n in archive.namelist() if n.endswith("plok.md"))
    block_picture = page.split("](<", 1)[1].split(">)", 1)[0]
    assert "plok" in block_picture and "*vend*" in page  # the block's picture is this card's own file
    record = backups.create("manual", "")
    with zipfile.ZipFile(backups.backups_dir() / record["name"]) as zipped:
        names = zipped.namelist()
        a_file = f"worlds/{world['id']}/images/{a['id']}/{picture['file']}"
        b_file = f"worlds/{world['id']}/images/{b['id']}/{made['file']}"
        assert a_file in names and b_file in names and zipped.read(a_file) == zipped.read(b_file)
