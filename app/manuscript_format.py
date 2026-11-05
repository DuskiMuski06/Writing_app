"""A chapter's formatting markers (expression, section 18): what the text says, for
the printable page and the Markdown export (app/compile.py) and the word count.
Mirrored by static/js/manuscript/format.js; both are checked on one table of cases
by tests/test_manuscript_format.py.

Inline markers never cross a line, and follow the printable page's rules in its
order, each stage seeing what earlier ones made as a single object:
  **bold**       no rule about what's outside; may hold a *pair* of italic stars
  *italic*       opens before a non-space; no letter, digit, _ or * outside
  _italic_       the same, with _
  ++underline++  hugs its text on both sides; no letter, digit, _ or + outside
A [[link]] is one object, so markers inside it are never formatting.

The stored text is never changed by anything here.
"""

import re
from typing import Any, Callable

_LINK = re.compile(r"\[\[([^\[\]\n]{1,200})\]\]")  # manuscript_links.LINK, checked by the tests
_OBJECT = "￼"  # stands for an object in the text a stage's pattern reads
_STAGES = (
    ("b", 2, re.compile(r"\*\*((?:[^*\n]|\*[^*\s][^*\n]*\*)+?)\*\*")),
    ("i", 1, re.compile(r"(?<![\w*])\*[^*\s][^*\n]*\*(?![\w*])")),
    ("i", 1, re.compile(r"(?<!\w)_[^_\s][^_\n]*_(?!\w)")),
    ("u", 2, re.compile(r"(?<![\w+])\+\+[^+\s](?:[^+\n]*[^+\s])?\+\+(?![\w+])")),
)
_MAY_HAVE_MARKER = re.compile(r"[*_+]")

Node = str | dict[str, Any]


def _atoms(line: str) -> list[Any]:
    atoms: list[Any] = []
    last = 0
    for match in _LINK.finditer(line):
        atoms.extend(line[last:match.start()])
        atoms.append({"k": "link", "raw": match.group(0)})
        last = match.end()
    atoms.extend(line[last:])
    return atoms


def _merged(atoms: list[Any]) -> list[Node]:
    out: list[Node] = []
    text = ""
    for atom in atoms:
        if isinstance(atom, str):
            text += atom
        else:
            if text:
                out.append(text)
            text = ""
            out.append(atom)
    if text:
        out.append(text)
    return out


def _parse(atoms: list[Any], stage: int) -> list[Node]:
    if stage >= len(_STAGES):
        return _merged(atoms)
    kind, size, pattern = _STAGES[stage]
    view = "".join(atom if isinstance(atom, str) else _OBJECT for atom in atoms)
    out: list[Any] = []
    last = 0
    for match in pattern.finditer(view):
        out.extend(atoms[last:match.start()])
        out.append({"k": kind, "open": match.group(0)[:size], "close": match.group(0)[-size:],
                    "kids": _parse(atoms[match.start() + size:match.end() - size], stage + 1)})
        last = match.end()
    out.extend(atoms[last:])
    return _parse(out, stage + 1)


def parse_inline(line: str) -> list[Node]:
    """A line's inline formatting: strings, {k: "link", raw} and {k: "b"|"i"|"u", open, close, kids}."""
    text = str(line or "")
    if not text:
        return []
    return _parse(_atoms(text), 0) if _MAY_HAVE_MARKER.search(text) or "[[" in text else [text]


# --- blocks: what print draws, as Reading mode does ---

# Whitespace as JavaScript's trim() sees it, spelled out (format.js uses the same class).
_SPACE = r"\t\n\v\f\r    -     　﻿"
_SP = f"[{_SPACE}]"
BREAK = re.compile(f"^{_SP}*(-{{3,}}|\\*{{3,}}){_SP}*$")
_HEADING = re.compile(f"^(#{{1,6}}){_SP}+(.*)$", re.DOTALL)
_BULLET = re.compile(f"^{_SP}*[-*]{_SP}+(.*)$", re.DOTALL)
_NUMBERED = re.compile(f"^{_SP}*[0-9]+[.)]{_SP}+(.*)$", re.DOTALL)
_QUOTE_START = re.compile(f"^>{_SP}*")
_NOT_BLANK = re.compile(f"[^{_SPACE}]")


def parse_blocks(text: str) -> list[dict[str, Any]]:
    """The text as blocks: {k: "p"|"quote", kids}, {k: "h", level, kids}, {k: "list", ordered, items}, {k: "break"}."""
    out: list[dict[str, Any]] = []
    listing: dict[str, Any] | None = None
    for raw in str(text or "").split("\n"):
        line = raw.replace("\r", "")
        if BREAK.match(line):
            listing = None
            out.append({"k": "break"})
            continue
        bullet = _BULLET.match(line)
        numbered = None if bullet else _NUMBERED.match(line)
        if bullet or numbered:
            ordered = bool(numbered)
            if listing is None or listing["ordered"] != ordered:
                listing = {"k": "list", "ordered": ordered, "items": []}
                out.append(listing)
            listing["items"].append(parse_inline((bullet or numbered).group(1)))
            continue
        listing = None
        heading = _HEADING.match(line)
        if heading:
            out.append({"k": "h", "level": len(heading.group(1)), "kids": parse_inline(heading.group(2))})
        elif line.startswith(">"):
            out.append({"k": "quote", "kids": parse_inline(_QUOTE_START.sub("", line))})
        elif _NOT_BLANK.search(line):
            out.append({"k": "p", "kids": parse_inline(line)})
    return out


# --- the word count ---

# The words a line marker or fence may use (they format from P2 on; never counted as words from now).
_LAYOUT = r"(?:center|right|justify|first|indent(?: [1-9])?|verse|epigraph|document)"
_FENCE = re.compile(f"^{_SP}*:::(?:{_SP}+{_LAYOUT}(?:{_SP}+{_LAYOUT})*)?{_SP}*$")
_LINE_MARKER = re.compile(rf"^\{{{_LAYOUT}(?: {_LAYOUT})*\}}(?={_SP}|$)")
_PAGE_BREAK = re.compile(rf"^{_SP}*\{{pagebreak\}}{_SP}*$")
_HEADING_TOKEN = re.compile(r"^#{1,6}$")
_LIST_TOKEN = re.compile(r"^(?:[-*]|[0-9]+[.)])$")
_ONLY_MARKER = re.compile(r"^(?:\*{2,}|\+{2,})$")
_WORDS = re.compile(f"[^{_SPACE}]+")


def count_words(text: str) -> int:
    """Words: runs of non-space characters, as the page counts them, leaving out what is only markup."""
    total = 0
    for line in str(text or "").split("\n"):
        if BREAK.match(line) or _FENCE.match(line) or _PAGE_BREAK.match(line):
            continue
        tokens = _WORDS.findall(_LINE_MARKER.sub("", line))
        if not tokens:
            continue
        count = sum(1 for token in tokens if not _ONLY_MARKER.match(token))
        first = tokens[0]
        if (_HEADING_TOKEN.match(first) and len(tokens) > 1) or first == ">" \
                or (_LIST_TOKEN.match(first) and len(tokens) > 1 and not _ONLY_MARKER.match(first)):
            count -= 1
        total += max(0, count)
    return total


# --- writing it out ---

Label = Callable[[str], str]  # a link's raw text -> its words


def markdown_line(line: str, words: Label) -> str:
    """A line for the Markdown export: bold and italic stay as typed, links read as
    words, and underline, which Markdown doesn't have, is written <u>...</u>."""
    def out(nodes: list[Node]) -> str:
        parts = []
        for node in nodes:
            if isinstance(node, str):
                parts.append(node)
            elif node["k"] == "link":
                parts.append(words(node["raw"]))
            elif node["k"] == "u":
                parts.append(f"<u>{out(node['kids'])}</u>")
            else:
                parts.append(node["open"] + out(node["kids"]) + node["close"])
        return "".join(parts)
    return out(parse_inline(line))


def plain_snippet(piece: dict[str, Any], utf16: Callable[[str, int], int]) -> dict[str, Any]:
    """A snippet ({text, ranges} in UTF-16 units) with complete inline markers left
    out, the ranges still on the same words. A marker the cut left in half stays."""
    text = piece["text"]
    if not _MAY_HAVE_MARKER.search(text):
        return piece
    removed: list[tuple[int, int]] = []  # [start, end) in code points

    def walk(nodes: list[Node], at: int) -> int:
        for node in nodes:
            if isinstance(node, str):
                at += len(node)
            elif node["k"] == "link":
                at += len(node["raw"])
            else:
                removed.append((at, at + len(node["open"])))
                at = walk(node["kids"], at + len(node["open"]))
                removed.append((at, at + len(node["close"])))
                at += len(node["close"])
        return at
    walk(parse_inline(text), 0)
    if not removed:
        return piece
    removed.sort()
    kept, last = [], 0
    for start, end in removed:
        kept.append(text[last:start])
        last = end
    kept.append(text[last:])
    spans = [(utf16(text, start), utf16(text, end)) for start, end in removed]

    def moved(offset: int) -> int:
        return offset - sum(min(offset, end) - start for start, end in spans if start < offset)
    return {**piece, "text": "".join(kept), "ranges": [[moved(a), moved(b)] for a, b in piece.get("ranges", [])]}
