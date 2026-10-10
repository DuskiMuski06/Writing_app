"""Text matching shared by tags, filters and search: folding, finding, snippets.

Everything compares folded text (NFD, combining marks dropped, lower case: the
same as fold() in static/js/dom.js), so "Mágic" matches "magic". Positions found
in folded text are mapped back to the original string, and snippets report their
highlight ranges in UTF-16 code units, which is what the browser counts in. The
client builds the emphasis from those ranges; no markup ever leaves the server.
"""

import sys
import unicodedata
from typing import Any

SNIPPET = 120  # characters of context, about

_marks: dict[int, None] | None = None


def _mark_table() -> dict[int, None]:
    # Every combining mark, for str.translate (C speed, unlike a Python loop).
    global _marks
    if _marks is None:
        _marks = {cp: None for cp in range(sys.maxunicode + 1) if unicodedata.category(chr(cp)).startswith("M")}
    return _marks


def fold(text: Any) -> str:
    text = str(text or "")
    if text.isascii():
        return text.lower()
    return unicodedata.normalize("NFD", text).translate(_mark_table()).lower()


def fold_map(text: str) -> tuple[str, list[int]]:
    """The folded text, and for each of its characters the index in `text` it came
    from (plus one entry past the end), so folded positions map back."""
    out: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        for part in unicodedata.normalize("NFD", char):
            if unicodedata.category(part).startswith("M"):
                continue
            for lowered in part.lower():
                out.append(lowered)
                origin.append(index)
    origin.append(len(text))
    return "".join(out), origin


def find(text: str, needle: str) -> tuple[int, int] | None:
    """Where the folded `needle` occurs in `text`, as (start, end) in `text`."""
    if not needle or not text:
        return None
    if text.isascii():  # folding is just lower case: positions don't move
        at = text.lower().find(needle)
        return (at, at + len(needle)) if at >= 0 else None
    folded, origin = fold_map(text)
    at = folded.find(needle)
    if at < 0:
        return None
    end = origin[at + len(needle) - 1] + 1
    while end < len(text) and unicodedata.category(text[end]).startswith("M"):
        end += 1  # keep accents with their letter
    return origin[at], end


def all_ranges(text: str, needles: list[str]) -> list[list[int]]:
    """Every occurrence of any folded needle in `text`, merged, as UTF-16 ranges."""
    needles = [n for n in needles if n]
    if not needles or not text:
        return []
    if text.isascii():
        folded, origin = text.lower(), None
    else:
        folded, origin = fold_map(text)
    spans = []
    for needle in needles:
        at = folded.find(needle)
        while at >= 0:
            if origin is None:
                spans.append((at, at + len(needle)))
            else:
                end = origin[at + len(needle) - 1] + 1
                while end < len(text) and unicodedata.category(text[end]).startswith("M"):
                    end += 1
                spans.append((origin[at], end))
            at = folded.find(needle, at + len(needle))
    spans.sort()
    merged: list[list[int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    if text.isascii():
        return merged
    return [[utf16(text, s), utf16(text, e)] for s, e in merged]


def utf16(text: str, index: int) -> int:
    """`index` (code points into text) in UTF-16 code units."""
    return len(text[:index].encode("utf-16-le")) // 2


def snippet(text: str, start: int, end: int, width: int = SNIPPET) -> dict[str, Any]:
    """About `width` characters of `text` around [start, end), on one line, cut at
    word boundaries, with "…" where it was cut. Ranges are UTF-16 offsets into
    the snippet's own text."""
    room = max(0, width - (end - start))
    left = max(0, start - room // 3)
    right = min(len(text), end + room - (start - left))
    if left > 0:
        space = text.rfind(" ", left, start)
        left = space + 1 if space >= 0 and start - space < room else left
    if right < len(text):
        space = text.find(" ", end, right)
        right = space if space > 0 and right - space < room else right
    piece = text[left:right].replace("\r", " ").replace("\n", " ").replace("\t", " ")
    prefix = "…" if left > 0 else ""
    suffix = "…" if right < len(text) else ""
    shown = prefix + piece + suffix
    s = len(prefix) + start - left
    e = len(prefix) + end - left
    return {"text": shown, "ranges": [[utf16(shown, s), utf16(shown, e)]]}
