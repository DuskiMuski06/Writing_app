"""Checking an uploaded font before it's stored, and reading its character list.

A font is untrusted input. In order:
  1. the extension must be one we serve, and the file within MAX_FONT_BYTES;
  2. its first bytes must say the same format as the extension (a collection,
     "ttcf", is refused: the browser can't pick a face out of one);
  3. WOFF and WOFF2 are compressed, so every compressed block is unpacked here
     with a cap first. A small file can't expand into gigabytes when fontTools
     (which unpacks without a limit) reads it next;
  4. fontTools must parse it, with a character map and glyphs.
Only then is anything written. Browsers also sanitise every web font they load.
"""

import io
import struct
import zlib
from typing import Any

import brotli
from fontTools import unicodedata as font_unicodedata
from fontTools.ttLib import TTFont

from app.uploads import MAX_FONT_BYTES

# Uncompressed size a WOFF/WOFF2 may unpack to. Generous for any real font.
MAX_UNPACKED_BYTES = 64 * 1024 * 1024

EXTENSIONS = {"ttf", "otf", "woff", "woff2"}
MEDIA_TYPES = {"ttf": "font/ttf", "otf": "font/otf", "woff": "font/woff", "woff2": "font/woff2"}

_SFNT = {b"\x00\x01\x00\x00": "ttf", b"true": "ttf", b"OTTO": "otf"}


class InvalidFont(ValueError):
    """`code` is stable for the UI to map to a message; str(exc) is for the API."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _sniff(data: bytes) -> str:
    """The format the file's first bytes announce: ttf, otf, woff, woff2 or ''."""
    magic = data[:4]
    if magic in _SFNT:
        return _SFNT[magic]
    return {b"wOFF": "woff", b"wOF2": "woff2", b"ttcf": "collection"}.get(magic, "")


def _unpack_zlib(block: bytes, expected: int) -> None:
    unpacker = zlib.decompressobj()
    out = unpacker.decompress(block, expected + 1)
    if len(out) != expected or unpacker.unconsumed_tail:
        raise ValueError("a compressed table doesn't match its stated size")


def _unpack_brotli(block: bytes, expected: int) -> None:
    unpacker = brotli.Decompressor()
    out = unpacker.process(block, output_buffer_limit=expected + 1)
    if len(out) != expected or not unpacker.is_finished():
        raise ValueError("compressed data doesn't match its stated size")


def _check_woff(data: bytes) -> None:
    # Header (44 bytes), then 20-byte table entries: tag, offset, compLength, origLength, checksum.
    length, num_tables, _, total = struct.unpack(">IHHI", data[8:20])
    meta_offset, meta_length, meta_orig = struct.unpack(">III", data[24:36])
    if length != len(data) or total > MAX_UNPACKED_BYTES:
        raise ValueError("bad WOFF header")
    unpacked = 0
    for index in range(num_tables):
        _, offset, comp, orig, _ = struct.unpack(">4sIIII", data[44 + 20 * index: 64 + 20 * index])
        if offset + comp > len(data):
            raise ValueError("table outside the file")
        unpacked += orig
        if unpacked > MAX_UNPACKED_BYTES:
            raise ValueError("unpacks too large")
        if comp < orig:
            _unpack_zlib(data[offset:offset + comp], orig)
    if meta_length:
        if meta_orig > MAX_UNPACKED_BYTES or meta_offset + meta_length > len(data):
            raise ValueError("bad WOFF metadata")
        _unpack_zlib(data[meta_offset:meta_offset + meta_length], meta_orig)


def _base128(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    for step in range(5):
        byte = data[pos + step]
        if step == 0 and byte == 0x80:
            raise ValueError("bad number")
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, pos + step + 1
    raise ValueError("bad number")


def _check_woff2(data: bytes) -> None:
    # Header (48 bytes), then a variable-length table directory, then one brotli
    # stream holding every table.
    length, num_tables, _, total, compressed = struct.unpack(">IHHII", data[8:24])
    meta_offset, meta_length, meta_orig = struct.unpack(">III", data[28:40])
    if length != len(data) or total > MAX_UNPACKED_BYTES:
        raise ValueError("bad WOFF2 header")
    pos, unpacked = 48, 0
    for _ in range(num_tables):
        flags = data[pos]
        pos += 1 + (4 if flags & 0x3F == 0x3F else 0)  # an arbitrary tag follows flag 63
        orig, pos = _base128(data, pos)
        version = flags >> 6
        tag_index = flags & 0x3F
        # glyf (10) and loca (11) are transformed at version 0; other tables at 1-3.
        transformed = version == 0 if tag_index in (10, 11) else version != 0
        if transformed:
            orig, pos = _base128(data, pos)  # the transformed length is what's stored
        unpacked += orig
    if unpacked > MAX_UNPACKED_BYTES or pos + compressed > len(data):
        raise ValueError("bad WOFF2 tables")
    _unpack_brotli(data[pos:pos + compressed], unpacked)
    if meta_length:
        if meta_orig > MAX_UNPACKED_BYTES or meta_offset + meta_length > len(data):
            raise ValueError("bad WOFF2 metadata")
        _unpack_brotli(data[meta_offset:meta_offset + meta_length], meta_orig)


def _ranges(codepoints: list[int]) -> list[list[int]]:
    ranges: list[list[int]] = []
    for cp in codepoints:
        if ranges and cp == ranges[-1][1] + 1:
            ranges[-1][1] = cp
        else:
            ranges.append([cp, cp])
    return ranges


def _by_block(codepoints: list[int]) -> list[dict[str, Any]]:
    """The character list grouped by Unicode block, in code-point order, for the
    picker. Control characters are left out: they can never be drawn."""
    blocks: list[dict[str, Any]] = []
    for cp in codepoints:
        if cp < 0x20 or 0x7F <= cp < 0xA0:
            continue
        name = font_unicodedata.block(chr(cp))
        if not blocks or blocks[-1]["block"] != name:
            blocks.append({"block": name, "codepoints": []})
        blocks[-1]["codepoints"].append(cp)
    return [{"block": b["block"], "count": len(b["codepoints"]), "ranges": _ranges(b["codepoints"])} for b in blocks]


def inspect_font(data: bytes, filename: str) -> dict[str, Any]:
    """Check an upload. Returns {format, family_name, glyph_count, chars}, where
    `chars` is the block-grouped character list; raises InvalidFont."""
    extension = _extension(filename)
    if extension not in EXTENSIONS:
        raise InvalidFont("unsupported", "Only .ttf, .otf, .woff and .woff2 fonts are supported.")
    if len(data) > MAX_FONT_BYTES:
        raise InvalidFont("too_large", f"Fonts must be {MAX_FONT_BYTES // (1024 * 1024)} MB or smaller.")

    sniffed = _sniff(data)
    if sniffed == "collection":
        raise InvalidFont("collection", "Font collections (.ttc) aren't supported. Upload a single font.")
    if not sniffed:
        raise InvalidFont("not_font", "That file isn't a font.")
    # .ttf and .otf hold the same container; files labelled one way but built the
    # other are common and harmless, so only the container family must agree.
    if (sniffed in ("ttf", "otf")) != (extension in ("ttf", "otf")) or (
        sniffed in ("woff", "woff2") and sniffed != extension
    ):
        raise InvalidFont("mismatch", f"The file's contents don't match its .{extension} extension.")

    try:
        if sniffed == "woff":
            _check_woff(data)
        elif sniffed == "woff2":
            _check_woff2(data)
        font = TTFont(io.BytesIO(data))
        font.ensureDecompiled()  # every table, so damage shows now rather than in the browser
        cmap = font.getBestCmap() or {}
        glyph_count = font["maxp"].numGlyphs
        family = (font["name"].getBestFamilyName() or "") if "name" in font else ""
    except Exception:  # fontTools raises many kinds of errors on bad input
        raise InvalidFont("unreadable", "That font can't be read. It may be damaged.")
    if not cmap or glyph_count < 2:  # glyph 0 is always the "missing" box
        raise InvalidFont("empty", "That font has no characters to draw.")

    codepoints = sorted(cmap)
    return {
        "format": sniffed,  # what the bytes are; served with its own media type
        "family_name": str(family)[:120],
        "glyph_count": glyph_count,
        "char_count": len(codepoints),
        "chars": _by_block(codepoints),
    }
