"""The binary formats for painted maps: region files on disk and chunk packs on the wire.

A map is a grid of cells; a chunk is 64 x 64 cells; a region file packs side x side
chunks (8 x 8 when written). Each chunk is stored as its own zlib stream with its own
CRC, so one bad chunk can be dropped without losing the rest of the file, and the
browser can fetch and save single chunks. The JavaScript twin is
app/static/js/map/format.js; both must produce and accept the same bytes.

Layout (all integers little-endian):
  region file: b"WMRG", u16 version, u16 chunk size, u8 side, u8 kind, then a table of
    side*side entries (u32 offset from the file start, u32 length, u32 crc32 of the
    stored bytes; length 0 means the chunk is absent), then the payloads in table order.
  chunk pack:  b"WMCH", u16 version, u8 kind, u8 reserved, u32 count, then count items
    of (u16 cx, u16 cy, u32 length, payload); length 0 means "make this chunk absent".
"""
import struct
import zlib
from dataclasses import dataclass, field

MAGIC = b"WMRG"
PACK_MAGIC = b"WMCH"
VERSION = 1
CHUNK = 64  # cells per chunk side
CELLS = CHUNK * CHUNK  # 4096
RAW_SIZE = 2 * CELLS  # 8192, for both kinds
REGION_SIDE = 8  # chunks per region side, as written
GROUND, POLITICAL = 1, 2
# zlib's worst case on 8192 bytes is about 8.2 KB, so anything bigger is not a chunk.
MAX_PAYLOAD = 16 * 1024
MAX_PACK_ITEMS = 4096  # 64 x 64 chunks, the whole map
MAP_CHUNKS = 64  # chunks per map side

_HEADER = struct.Struct("<4sHHBB")
_ENTRY = struct.Struct("<III")
_PACK_HEADER = struct.Struct("<4sHBBI")
_PACK_ITEM = struct.Struct("<HHI")


class FormatError(ValueError):
    pass


@dataclass
class Region:
    kind: int
    side: int
    chunks: dict[int, bytes] = field(default_factory=dict)  # local index -> payload, present and CRC-clean only
    corrupt: list[int] = field(default_factory=list)  # sorted; never also in chunks


def read_region(data: bytes) -> Region:
    if len(data) < _HEADER.size:
        raise FormatError("This region file is too short to be a map region.")
    magic, version, chunk, side, kind = _HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise FormatError("This isn't a map region file.")
    if version != VERSION:
        raise FormatError("This region file was written by a different version of the app.")
    if chunk != CHUNK:
        raise FormatError("This region file uses a chunk size the app doesn't support.")
    if not 1 <= side <= 16:
        raise FormatError("This region file has an unsupported size.")
    if kind not in (GROUND, POLITICAL):
        raise FormatError("This region file holds an unknown kind of map layer.")
    table_end = _HEADER.size + side * side * _ENTRY.size
    if len(data) < table_end:
        raise FormatError("This region file is cut short in its chunk table.")
    region = Region(kind, side)
    for index in range(side * side):
        offset, length, crc = _ENTRY.unpack_from(data, _HEADER.size + index * _ENTRY.size)
        if length == 0:
            continue
        # An entry that points into the header or table, or outside the file, is damage
        # to that one chunk, not a reason to refuse the whole file.
        if length > MAX_PAYLOAD or offset < table_end or offset + length > len(data):
            region.corrupt.append(index)
            continue
        payload = bytes(data[offset:offset + length])
        if zlib.crc32(payload) != crc:
            region.corrupt.append(index)
            continue
        region.chunks[index] = payload
    return region


def write_region(kind: int, chunks: dict[int, bytes], side: int = REGION_SIDE) -> bytes:
    if kind not in (GROUND, POLITICAL):
        raise FormatError("Unknown kind of map layer.")
    if not 1 <= side <= 16:
        raise FormatError("A region must be 1 to 16 chunks on a side.")
    count = side * side
    for index in chunks:
        if not 0 <= index < count:
            raise FormatError("A chunk index is outside the region.")
    table = bytearray()
    body = bytearray()
    body_start = _HEADER.size + count * _ENTRY.size
    for index in range(count):
        payload = chunks.get(index) or b""
        if payload:
            table += _ENTRY.pack(body_start + len(body), len(payload), zlib.crc32(payload))
            body += payload
        else:
            table += _ENTRY.pack(0, 0, 0)
    return _HEADER.pack(MAGIC, VERSION, CHUNK, side, kind) + bytes(table) + bytes(body)


def pack_chunk(raw: bytes, level: int = 6) -> bytes:
    if len(raw) != RAW_SIZE:
        raise FormatError("A chunk must be exactly %d bytes." % RAW_SIZE)
    return zlib.compress(raw, level)


def unpack_chunk(payload: bytes) -> bytes:
    # Inflate with a ceiling so a tiny stream that expands enormously can't eat memory.
    d = zlib.decompressobj()
    try:
        raw = d.decompress(payload, RAW_SIZE + 1)
    except zlib.error:
        raise FormatError("A map chunk isn't a valid compressed block.") from None
    if len(raw) != RAW_SIZE or d.unconsumed_tail or not d.eof or d.unused_data:
        raise FormatError("A map chunk doesn't have the expected size.")
    return raw


def ground_raw(terrain: bytes, elevation: bytes) -> bytes:
    if len(terrain) != CELLS or len(elevation) != CELLS:
        raise FormatError("Terrain and elevation must each have %d cells." % CELLS)
    return bytes(terrain) + bytes(elevation)


def split_ground(raw: bytes) -> tuple[bytes, bytes]:
    if len(raw) != RAW_SIZE:
        raise FormatError("A chunk must be exactly %d bytes." % RAW_SIZE)
    return raw[:CELLS], raw[CELLS:]


def default_raw(kind: int, default_elevation: int = 0) -> bytes:
    """What an absent chunk reads as."""
    if kind == GROUND:
        return bytes(CELLS) + bytes([default_elevation]) * CELLS
    if kind == POLITICAL:
        return bytes(RAW_SIZE)
    raise FormatError("Unknown kind of map layer.")


def is_default(kind: int, raw: bytes, default_elevation: int = 0) -> bool:
    return raw == default_raw(kind, default_elevation)


def region_of(cx: int, cy: int, side: int = REGION_SIDE) -> tuple[int, int, int]:
    return cx // side, cy // side, (cy % side) * side + (cx % side)


def write_chunk_pack(kind: int, items: list[tuple[int, int, bytes]]) -> bytes:
    out = bytearray(_PACK_HEADER.pack(PACK_MAGIC, VERSION, kind, 0, len(items)))
    for cx, cy, payload in items:
        out += _PACK_ITEM.pack(cx, cy, len(payload)) + payload
    return bytes(out)


def read_chunk_pack(data: bytes) -> tuple[int, list[tuple[int, int, bytes]]]:
    if len(data) < _PACK_HEADER.size:
        raise FormatError("This chunk upload is too short.")
    magic, version, kind, reserved, count = _PACK_HEADER.unpack_from(data, 0)
    if magic != PACK_MAGIC:
        raise FormatError("This isn't a map chunk upload.")
    if version != VERSION:
        raise FormatError("This chunk upload was written by a different version of the app.")
    if kind not in (GROUND, POLITICAL):
        raise FormatError("This chunk upload holds an unknown kind of map layer.")
    if reserved != 0:
        raise FormatError("This chunk upload has unexpected header bytes.")
    if count > MAX_PACK_ITEMS:
        raise FormatError("This chunk upload has too many chunks.")
    pos = _PACK_HEADER.size
    seen = set()
    items = []
    for _ in range(count):
        if pos + _PACK_ITEM.size > len(data):
            raise FormatError("This chunk upload is cut short.")
        cx, cy, length = _PACK_ITEM.unpack_from(data, pos)
        pos += _PACK_ITEM.size
        if cx >= MAP_CHUNKS or cy >= MAP_CHUNKS:
            raise FormatError("A chunk in this upload is outside the map.")
        if (cx, cy) in seen:
            raise FormatError("This chunk upload names the same chunk twice.")
        seen.add((cx, cy))
        if length > MAX_PAYLOAD:
            raise FormatError("A chunk in this upload is too large.")
        if pos + length > len(data):
            raise FormatError("This chunk upload is cut short.")
        payload = bytes(data[pos:pos + length])
        pos += length
        if payload:
            unpack_chunk(payload)
        items.append((cx, cy, payload))
    if pos != len(data):
        raise FormatError("This chunk upload has extra bytes at the end.")
    return kind, items
