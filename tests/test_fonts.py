"""Uploaded fonts: the checks before storing (type, first bytes, size, compressed
blocks, a full parse), replace and remove, serving, the cached character list, and
deletion with the language. The fonts are placeholder boxes built in conftest."""

import struct
import zlib

import brotli
import pytest
from conftest import build_font

from app import fonts
from app.uploads import MAX_FONT_BYTES


def api(world, path=""):
    return f"/api/worlds/{world['id']}{path}"


@pytest.fixture
def lang(client, world):
    return client.post(api(world, "/languages"), data={"name": "Testlang"}).json()


def upload(client, world, lang, name, data):
    return client.post(api(world, f"/languages/{lang['id']}/font"), files={"file": (name, data, "application/octet-stream")})


@pytest.mark.parametrize("name, kwargs, fmt, media", [
    ("a.ttf", {}, "ttf", "font/ttf"),
    ("a.otf", {"cff": True}, "otf", "font/otf"),
    ("a.woff", {"flavor": "woff"}, "woff", "font/woff"),
    ("a.woff2", {"flavor": "woff2"}, "woff2", "font/woff2"),
    ("a.woff2", {"cff": True, "flavor": "woff2"}, "woff2", "font/woff2"),
])
def test_each_format_is_stored_and_served(client, world, lang, data_dir, name, kwargs, fmt, media):
    data = build_font(**kwargs)
    response = upload(client, world, lang, name, data)
    assert response.status_code == 200, response.text
    font = response.json()["data"]["font"]
    assert font["format"] == fmt and font["size"] == len(data) and font["original_name"] == name
    assert font["file"] == f"{font['id']}.{fmt}"  # a generated name, never the uploaded one
    assert font["glyph_count"] == 5 and font["char_count"] == 4

    served = client.get(f"/worlds/{world['id']}/languages/{lang['id']}/files/{font['file']}")
    assert served.status_code == 200 and served.content == data
    assert served.headers["content-type"] == media
    assert served.headers["x-content-type-options"] == "nosniff"
    assert "immutable" in served.headers["cache-control"]
    # The cached character list is not itself a served file.
    assert client.get(f"/worlds/{world['id']}/languages/{lang['id']}/files/{font['id']}.chars.json").status_code == 404


def test_a_ttf_named_otf_is_accepted_as_what_it_is(client, world, lang):
    font = upload(client, world, lang, "mislabelled.otf", build_font()).json()["data"]["font"]
    assert font["format"] == "ttf"


def test_character_list_grouped_by_block(client, world, lang):
    upload(client, world, lang, "a.ttf", build_font(chars="abczé"))
    chars = client.get(api(world, f"/languages/{lang['id']}/font/chars")).json()
    assert chars["blocks"] == [
        {"block": "Basic Latin", "count": 4, "ranges": [[97, 99], [122, 122]]},
        {"block": "Latin-1 Supplement", "count": 1, "ranges": [[233, 233]]},
        {"block": "Private Use Area", "count": 2, "ranges": [[0xE000, 0xE001]]},
    ]
    other = client.post(api(world, "/languages"), data={"name": "Fontless"}).json()
    assert client.get(api(world, f"/languages/{other['id']}/font/chars")).status_code == 404


def refused(client, world, lang, name, data):
    response = upload(client, world, lang, name, data)
    assert response.status_code == 422, (name, response.text)
    detail = response.json()["detail"]
    assert set(detail["errors"]) == {"font"}
    return detail["code"]


def test_wrong_type_wrong_bytes_and_oversize(client, world, lang):
    ttf = build_font()
    assert refused(client, world, lang, "a.svg", ttf) == "unsupported"
    assert refused(client, world, lang, "noextension", ttf) == "unsupported"
    assert refused(client, world, lang, "a.ttf", b"<svg>not a font</svg>") == "not_font"
    assert refused(client, world, lang, "a.woff", ttf) == "mismatch"  # sfnt bytes, .woff name
    assert refused(client, world, lang, "a.ttf", build_font(flavor="woff2")) == "mismatch"
    assert refused(client, world, lang, "a.ttf", b"ttcf" + bytes(60)) == "collection"
    assert refused(client, world, lang, "a.ttf", ttf[:300]) == "unreadable"
    assert refused(client, world, lang, "a.ttf", ttf + bytes(MAX_FONT_BYTES)) == "too_large"
    assert client.get(api(world, f"/documents/{lang['id']}")).json()["data"]["font"] is None


def test_message_style_matches_images():
    with pytest.raises(fonts.InvalidFont) as caught:
        fonts.inspect_font(bytes(MAX_FONT_BYTES + 1), "a.ttf")
    assert str(caught.value) == "Fonts must be 10 MB or smaller."


def _woff_bomb() -> bytes:
    """A WOFF whose one table says it unpacks to 1 MB but expands to 50 MB of zeros."""
    payload = zlib.compress(bytes(50 * 1024 * 1024), 9)
    header = b"wOFF" + struct.pack(">IIHHIHHIIIII", 0x00010000, 44 + 20 + len(payload), 1, 0, 1_000_012, 1, 0, 0, 0, 0, 0, 0)
    entry = struct.pack(">4sIIII", b"cmap", 64, len(payload), 1_000_000, 0)
    return header + entry + payload


def _woff2_bomb() -> bytes:
    """The same trick for WOFF2: one "cmap" table of 1 MB, a brotli stream of 50 MB."""
    payload = brotli.compress(bytes(50 * 1024 * 1024), quality=1)
    directory = bytes([0]) + bytes([0x80 | (1_000_000 >> 14), 0x80 | ((1_000_000 >> 7) & 0x7F), 1_000_000 & 0x7F])
    length = 48 + len(directory) + len(payload)
    header = b"wOF2" + struct.pack(">IIHHIIHHIIIII", 0x00010000, length, 1, 0, 1_000_012, len(payload), 1, 0, 0, 0, 0, 0, 0)
    return header + directory + payload


def test_compressed_blocks_are_unpacked_with_a_cap(client, world, lang):
    # The cap itself refuses them (fontTools would unpack all 50 MB first).
    for check, bomb in ((fonts._check_woff, _woff_bomb()), (fonts._check_woff2, _woff2_bomb())):
        assert len(bomb) < 1_000_000
        with pytest.raises(ValueError, match="stated size"):
            check(bomb)
    assert refused(client, world, lang, "a.woff", _woff_bomb()) == "unreadable"
    assert refused(client, world, lang, "a.woff2", _woff2_bomb()) == "unreadable"

    # A WOFF2 header claiming more than the cap is refused before any unpacking.
    woff2 = bytearray(build_font(flavor="woff2"))
    woff2[16:20] = struct.pack(">I", fonts.MAX_UNPACKED_BYTES + 1)
    with pytest.raises(ValueError, match="header"):
        fonts._check_woff2(bytes(woff2))
    # So is one whose stated length isn't the file's.
    woff2 = bytearray(build_font(flavor="woff2"))
    woff2[8:12] = struct.pack(">I", len(woff2) + 5)
    with pytest.raises(ValueError, match="header"):
        fonts._check_woff2(bytes(woff2))
    assert refused(client, world, lang, "a.woff2", bytes(woff2)) == "unreadable"


def test_replace_and_remove(client, world, lang, data_dir):
    files = data_dir / world["id"] / "languages" / lang["id"] / "files"
    first = upload(client, world, lang, "a.ttf", build_font()).json()["data"]["font"]
    url = api(world, f"/documents/{lang['id']}")
    client.patch(url, json={"data": {"script": "font", "letter_maps": {"font": [{"seq": "ng", "out": ""}]}}})

    second = upload(client, world, lang, "b.woff", build_font(flavor="woff")).json()["data"]
    assert second["font"]["id"] != first["id"] and second["script"] == "font"
    assert sorted(p.name for p in files.iterdir()) == sorted([second["font"]["file"], f"{second['font']['id']}.chars.json"])

    # A refused replacement leaves the current font in place.
    assert refused(client, world, lang, "c.ttf", b"nope") == "not_font"
    assert client.get(url).json()["data"]["font"]["id"] == second["font"]["id"]

    removed = client.delete(api(world, f"/languages/{lang['id']}/font")).json()["data"]
    assert removed["font"] is None
    assert removed["script"] == "none"  # it can't stay "font" with no font
    assert removed["letter_maps"]["font"] == [{"seq": "ng", "out": ""}]  # the font map waits for the next one
    assert not any(files.iterdir())


def test_deleting_the_language_deletes_the_font(client, world, lang, data_dir):
    upload(client, world, lang, "a.ttf", build_font())
    assert client.delete(api(world, f"/documents/{lang['id']}")).status_code == 200  # moved to the trash (B3)
    assert not (data_dir / world["id"] / "languages" / lang["id"]).exists()
