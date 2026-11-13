"""The map region file and chunk pack formats (app/map_format.py), and that the
JavaScript twin (app/static/js/map/format.js, run under Node by
tests/js/map_format_test.mjs) reads and writes the same bytes."""
import json
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from app import map_format as mf
from app.map_format import FormatError

SCRIPTS = Path(__file__).resolve().parent / "js"


def raw_ground(seed=0):
    return mf.ground_raw(
        bytes((i * 7 + 3 + seed) % 256 for i in range(mf.CELLS)),
        bytes((i * 5 + seed) % 256 for i in range(mf.CELLS)),
    )


def raw_political(seed=0):
    return b"".join(struct.pack("<H", (i * 31 + seed) % 65536) for i in range(mf.CELLS))


def sample_region(kind=mf.GROUND, side=8, indexes=(0, 5, 9)):
    make = raw_ground if kind == mf.GROUND else raw_political
    raws = {i: make(i) for i in indexes}
    payloads = {i: mf.pack_chunk(r) for i, r in raws.items()}
    return raws, payloads, mf.write_region(kind, payloads, side)


def test_pack_unpack_round_trip():
    for raw in (raw_ground(), raw_political()):
        assert mf.unpack_chunk(mf.pack_chunk(raw)) == raw
    with pytest.raises(FormatError):
        mf.pack_chunk(b"\0" * 10)


def test_ground_split_and_defaults():
    t, e = bytes(range(256)) * 16, bytes(reversed(range(256))) * 16
    assert mf.split_ground(mf.ground_raw(t, e)) == (t, e)
    with pytest.raises(FormatError):
        mf.ground_raw(t[:-1], e)
    with pytest.raises(FormatError):
        mf.split_ground(b"x")
    g = mf.default_raw(mf.GROUND, 7)
    assert len(g) == mf.RAW_SIZE and g[:mf.CELLS] == bytes(mf.CELLS) and g[mf.CELLS:] == b"\x07" * mf.CELLS
    assert mf.default_raw(mf.POLITICAL) == bytes(mf.RAW_SIZE)
    assert mf.is_default(mf.GROUND, g, 7) and not mf.is_default(mf.GROUND, g, 0)
    assert mf.is_default(mf.POLITICAL, bytes(mf.RAW_SIZE))
    assert not mf.is_default(mf.POLITICAL, raw_political(1))
    with pytest.raises(FormatError):
        mf.default_raw(9)


@pytest.mark.parametrize("kind", [mf.GROUND, mf.POLITICAL])
def test_region_round_trip_with_absent_chunks(kind):
    raws, payloads, data = sample_region(kind)
    region = mf.read_region(data)
    assert (region.kind, region.side, region.corrupt) == (kind, 8, [])
    assert sorted(region.chunks) == [0, 5, 9]
    for i, raw in raws.items():
        assert mf.unpack_chunk(region.chunks[i]) == raw
    # Empty payloads and missing indexes are both written as absent.
    assert mf.write_region(kind, {**payloads, 20: b""}) == data


def test_other_side_and_determinism():
    raws, payloads, data = sample_region(side=4, indexes=(0, 15))
    region = mf.read_region(data)
    assert region.side == 4 and sorted(region.chunks) == [0, 15]
    assert mf.write_region(mf.GROUND, payloads, 4) == data
    with pytest.raises(FormatError):
        mf.write_region(mf.GROUND, {16: payloads[0]}, 4)
    with pytest.raises(FormatError):
        mf.write_region(mf.GROUND, {-1: payloads[0]}, 4)
    assert mf.read_region(mf.write_region(mf.GROUND, {}, 16)).side == 16


def header(version=1, chunk=64, side=8, kind=1, magic=b"WMRG"):
    return struct.pack("<4sHHBB", magic, version, chunk, side, kind)


def test_region_header_errors():
    _, _, good = sample_region()
    bad = [
        b"",
        good[:9],
        b"XXXX" + good[4:],
        header(version=2) + good[10:],
        header(chunk=32) + good[10:],
        header(side=0) + good[10:],
        header(side=17) + good[10:],
        header(kind=3) + good[10:],
        header(kind=0) + good[10:],
        good[:10 + 12 * 64 - 1],
    ]
    for data in bad:
        with pytest.raises(FormatError):
            mf.read_region(data)


def test_flipped_byte_marks_only_that_chunk():
    _, payloads, data = sample_region()
    region = mf.read_region(data)
    offset = struct.unpack_from("<I", data, 10 + 5 * 12)[0]
    broken = bytearray(data)
    broken[offset + 3] ^= 0xFF
    region = mf.read_region(bytes(broken))
    assert region.corrupt == [5]
    assert sorted(region.chunks) == [0, 9] and 5 not in region.chunks
    assert region.chunks[0] == payloads[0]


def test_bad_table_entries_are_corrupt_not_fatal():
    _, payloads, data = sample_region()

    def patched(index, offset, length, crc):
        b = bytearray(data)
        struct.pack_into("<III", b, 10 + index * 12, offset, length, crc)
        return mf.read_region(bytes(b))

    ok = struct.unpack_from("<III", data, 10 + 5 * 12)
    assert patched(5, len(data) - 2, ok[1], ok[2]).corrupt == [5]      # runs past the end
    assert patched(5, len(data) + 100, ok[1], ok[2]).corrupt == [5]    # starts past the end
    assert patched(5, 4, ok[1], ok[2]).corrupt == [5]                  # inside the header
    assert patched(5, 10 + 12 * 64 - 1, ok[1], ok[2]).corrupt == [5]  # inside the table
    assert patched(5, ok[0], mf.MAX_PAYLOAD + 1, ok[2]).corrupt == [5]  # too long
    r = patched(5, 0, 0, 0)                                            # now absent
    assert r.corrupt == [] and sorted(r.chunks) == [0, 9]


def test_unpack_refusals():
    for bad in (b"", b"not zlib at all", zlib.compress(bytes(100)), zlib.compress(bytes(mf.RAW_SIZE))[:-6],
                zlib.compress(bytes(mf.RAW_SIZE)) + b"x"):
        with pytest.raises(FormatError):
            mf.unpack_chunk(bad)
    bomb = zlib.compress(bytes(1 << 20))
    assert len(bomb) < mf.MAX_PAYLOAD
    with pytest.raises(FormatError):
        mf.unpack_chunk(bomb)
    with pytest.raises(FormatError):
        mf.unpack_chunk(zlib.compress(bytes(mf.RAW_SIZE + 1)))
    assert mf.unpack_chunk(zlib.compress(bytes(mf.RAW_SIZE))) == bytes(mf.RAW_SIZE)


def test_region_of():
    assert mf.region_of(0, 0) == (0, 0, 0)
    assert mf.region_of(9, 17) == (1, 2, 9)
    assert mf.region_of(63, 63) == (7, 7, 63)
    assert mf.region_of(7, 0) == (0, 0, 7)
    assert mf.region_of(0, 7) == (0, 0, 56)
    assert mf.region_of(5, 6, side=4) == (1, 1, 9)


def pack_head(magic=b"WMCH", version=1, kind=1, reserved=0, count=0):
    return struct.pack("<4sHBBI", magic, version, kind, reserved, count)


def pack_item(cx, cy, payload):
    return struct.pack("<HHI", cx, cy, len(payload)) + payload


def test_chunk_pack_round_trip():
    p = mf.pack_chunk(raw_political(2))
    items = [(0, 0, p), (63, 63, b""), (10, 3, mf.pack_chunk(raw_political(3)))]
    data = mf.write_chunk_pack(mf.POLITICAL, items)
    assert mf.read_chunk_pack(data) == (mf.POLITICAL, items)
    assert mf.read_chunk_pack(mf.write_chunk_pack(mf.GROUND, [])) == (mf.GROUND, [])


def test_chunk_pack_refusals():
    p = mf.pack_chunk(raw_ground())
    good = pack_head(count=1) + pack_item(1, 2, p)
    assert mf.read_chunk_pack(good)[1] == [(1, 2, p)]
    bad = [
        b"",
        good[:11],
        b"XXXX" + good[4:],
        pack_head(version=2, count=1) + pack_item(1, 2, p),
        pack_head(kind=0, count=1) + pack_item(1, 2, p),
        pack_head(kind=3, count=1) + pack_item(1, 2, p),
        pack_head(reserved=1, count=1) + pack_item(1, 2, p),
        pack_head(count=4097),
        pack_head(count=1) + pack_item(64, 0, p),
        pack_head(count=1) + pack_item(0, 64, p),
        good[:-1],
        good[:14],
        pack_head(count=2) + pack_item(1, 2, p),
        good + b"\0",
        pack_head(count=2) + pack_item(1, 2, p) + pack_item(1, 2, b""),
        pack_head(count=1) + struct.pack("<HHI", 0, 0, mf.MAX_PAYLOAD + 1) + bytes(mf.MAX_PAYLOAD + 1),
        pack_head(count=1) + pack_item(0, 0, b"not zlib"),
        pack_head(count=1) + pack_item(0, 0, zlib.compress(bytes(100))),
        pack_head(count=1) + pack_item(0, 0, zlib.compress(bytes(1 << 20))),
    ]
    for data in bad:
        with pytest.raises(FormatError):
            mf.read_chunk_pack(data)


def test_javascript_twin(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node isn't installed")
    raws, payloads, data = sample_region(mf.GROUND, indexes=(0, 3, 5, 9, 63))
    # Damage chunk 3 (a flipped byte) and chunk 9 (an entry pointing past the end).
    broken = bytearray(data)
    broken[struct.unpack_from("<I", data, 10 + 3 * 12)[0] + 2] ^= 0x55
    struct.pack_into("<I", broken, 10 + 9 * 12, len(data) + 50)
    (tmp_path / "region.bin").write_bytes(bytes(broken))
    region = mf.read_region(bytes(broken))
    assert region.corrupt == [3, 9]

    in_items = [(0, 0, mf.pack_chunk(raw_political(1))), (5, 7, b""), (63, 63, mf.pack_chunk(raw_political(2)))]
    (tmp_path / "pack_in.bin").write_bytes(mf.write_chunk_pack(mf.POLITICAL, in_items))
    out_raws = {(2, 3): raw_ground(4), (40, 41): None, (63, 0): raw_ground(5)}
    expect = {
        "kind": mf.GROUND,
        "side": 8,
        "corrupt": region.corrupt,
        "raw": {str(i): raws[i].hex() for i in region.chunks},
        "pack": {"kind": mf.POLITICAL, "items": [
            {"cx": cx, "cy": cy, "raw": mf.unpack_chunk(p).hex() if p else None} for cx, cy, p in in_items]},
        "out_pack": {"kind": mf.GROUND, "items": [
            {"cx": cx, "cy": cy, "raw": r.hex() if r else None} for (cx, cy), r in out_raws.items()]},
    }
    (tmp_path / "expect.json").write_text(json.dumps(expect))

    out = subprocess.run([node, str(SCRIPTS / "map_format_test.mjs"), str(tmp_path)],
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr or out.stdout

    # (b) JS rebuilt the region byte for byte the way Python writes it.
    assert (tmp_path / "region_out.bin").read_bytes() == mf.write_region(mf.GROUND, region.chunks, region.side)
    # (c) JS's chunk pack is accepted and carries the same raw bytes.
    kind, items = mf.read_chunk_pack((tmp_path / "pack_out.bin").read_bytes())
    assert kind == mf.GROUND
    got = {(cx, cy): (mf.unpack_chunk(p) if p else None) for cx, cy, p in items}
    assert got == out_raws
