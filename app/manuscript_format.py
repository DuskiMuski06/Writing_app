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

Line markers and passages (P2). A line may start {center}, {right}, {justify},
{first}, {indent} or {indent 2} (levels 1 to 4), several in one: {justify first}.
Passages are ::: center ... ::: with the same words. They don't nest: a fence inside
a passage is plain text, and so is one that's never closed. Left is no marker.

The stored text is never changed by anything here.
"""

import html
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


# --- line markers and passages ---

_WORD = r"(?:center|right|justify|first|indent(?: [1-4])?)"
_MARKER = re.compile(rf"^\{{({_WORD}(?: {_WORD})*)\}}(?:{_SP}|$)")
_FENCE_OPEN = re.compile(f"^{_SP}*:::{_SP}+({_WORD}(?:{_SP}+{_WORD})*){_SP}*$")
_FENCE_CLOSE = re.compile(f"^{_SP}*:::{_SP}*$")
_LAYOUT_WORD = re.compile(r"center|right|justify|first|indent(?: ([1-4]))?")


def _layout_of(words: str) -> dict[str, Any]:
    layout: dict[str, Any] = {}
    for match in _LAYOUT_WORD.finditer(words):
        word = match.group(0)
        if word == "first":
            layout["first"] = True
        elif word.startswith("indent"):
            layout["indent"] = int(match.group(1) or 1)
        else:
            layout["align"] = word
    return layout


def _parse_marker(line: str) -> tuple[int, dict[str, Any]] | None:
    match = _MARKER.match(line)
    return (match.end(), _layout_of(match.group(1))) if match else None


def passages(lines: list[str]) -> list[dict[str, Any]]:
    """The passages in these lines, with both their fences: [{open, close, layout}]."""
    out = []
    i = 0
    while i < len(lines):
        opening = _FENCE_OPEN.match(lines[i])
        if opening:
            close = i + 1
            while close < len(lines) and not _FENCE_CLOSE.match(lines[close]):
                close += 1
            if close < len(lines):  # never closed: plain text, and so are later openings
                out.append({"open": i, "close": close, "layout": _layout_of(opening.group(1))})
                i = close
        i += 1
    return out


def _blocks_in(lines: list[str], start: int, end: int, opening: dict[int, dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    listing: dict[str, Any] | None = None
    i = start
    while i < end:
        passage = opening.get(i) if opening else None
        if passage:
            listing = None
            out.append({"k": "passage", "layout": passage["layout"], "blocks": _blocks_in(lines, i + 1, passage["close"], None)})
            i = passage["close"] + 1
            continue
        whole = lines[i].replace("\r", "")
        i += 1
        marker = _parse_marker(whole)
        line = whole[marker[0]:] if marker else whole
        own = {"layout": marker[1]} if marker else {}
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
            listing["items"].append({"kids": parse_inline((bullet or numbered).group(1)), **own})
            continue
        listing = None
        heading = _HEADING.match(line)
        if heading:
            out.append({"k": "h", "level": len(heading.group(1)), "kids": parse_inline(heading.group(2)), **own})
        elif line.startswith(">"):
            out.append({"k": "quote", "kids": parse_inline(_QUOTE_START.sub("", line)), **own})
        elif _NOT_BLANK.search(line):
            out.append({"k": "p", "kids": parse_inline(line), **own})
    return out


def parse_blocks(text: str) -> list[dict[str, Any]]:
    """The text as blocks: {k: "p"|"quote", kids, layout?}, {k: "h", level, kids, layout?},
    {k: "list", ordered, items: [{kids, layout?}]}, {k: "break"}, {k: "passage", layout, blocks}."""
    lines = str(text or "").split("\n")
    return _blocks_in(lines, 0, len(lines), {p["open"]: p for p in passages(lines)})


# --- the word count ---

# What's only markup on a line. A fence-shaped line never counts, closed or not, so the
# total doesn't jump while a passage is being typed; verse, epigraph and document format from P3.
_FENCE_WORD = rf"(?:{_WORD}|verse|epigraph|document)"
_FENCE = re.compile(f"^{_SP}*:::(?:{_SP}+{_FENCE_WORD}(?:{_SP}+{_FENCE_WORD})*)?{_SP}*$")
_LINE_MARKER = re.compile(rf"^\{{{_WORD}(?: {_WORD})*\}}(?={_SP}|$)")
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


_HTML_TAGS = {"b": "strong", "i": "em", "u": "u"}


def _html_inline(nodes: list[Node], words: Label) -> str:
    """Inline formatting as tags and text escaped: CommonMark doesn't read Markdown
    inside an HTML block, so inside a <p align> or a heading it has to be HTML."""
    parts = []
    for node in nodes:
        if isinstance(node, str):
            parts.append(html.escape(node, quote=False))
        elif node["k"] == "link":
            parts.append(html.escape(words(node["raw"]), quote=False))
        else:
            tag = _HTML_TAGS[node["k"]]
            parts.append(f"<{tag}>{_html_inline(node['kids'], words)}</{tag}>")
    return "".join(parts)


def _margin(level: int) -> str:
    return f"margin-left:{level * 2}em"


def _markdown_marked(line: str, marker: tuple[int, dict[str, Any]], words: Label, in_passage: bool) -> list[str]:
    """A line with its own marker, as Markdown lines. A marker on a list item or a
    quote can't be carried: it stays a plain Markdown line."""
    rest = line[marker[0]:]
    layout = marker[1]
    if not rest.strip():
        return []
    if _BULLET.match(rest) or _NUMBERED.match(rest) or rest.startswith(">"):
        return [markdown_line(rest, words)]
    align, first, indent = layout.get("align"), layout.get("first"), layout.get("indent")
    lead = "&emsp;" if first else ""
    heading = _HEADING.match(rest)
    if heading:
        level = len(heading.group(1))
        attribute = f' align="{align}"' if align else ""
        body = [f"<h{level}{attribute}>{_html_inline(parse_inline(heading.group(2)), words)}</h{level}>"] if align else [markdown_line(rest, words)]
    elif align:
        body = [f'<p align="{align}">{lead}{_html_inline(parse_inline(rest), words)}</p>']
    else:
        body = [lead + markdown_line(rest, words)]
    if indent:
        return [f'<div style="{_margin(indent)}">', "", *body, "", "</div>"]
    return body


def markdown_text(text: str, words: Label, scene_break: str) -> list[str]:
    """The chapter as Markdown lines: unmarked lines as typed, a marked line or a passage
    as HTML with blank lines round it, which is what lets Markdown inside <div> be read."""
    lines = text.split("\n")
    opening = {p["open"]: p for p in passages(lines)}
    out: list[str] = []

    def apart(block: list[str]) -> None:
        if not block:
            return
        if out and out[-1] != "":
            out.append("")
        out.extend(block)
        out.append("")

    def one(line: str, in_passage: bool) -> list[str]:
        if BREAK.match(line):
            return [scene_break]
        marker = _parse_marker(line)
        if marker and BREAK.match(line[marker[0]:]):
            return [scene_break]
        return _markdown_marked(line, marker, words, in_passage) if marker else [markdown_line(line, words)]

    i = 0
    while i < len(lines):
        passage = opening.get(i)
        if not passage:
            line = lines[i]
            i += 1
            if _parse_marker(line):
                apart(one(line, False))
            else:
                out.extend(one(line, False))
            continue
        layout = passage["layout"]
        inner: list[str] = []
        for line in lines[i + 1:passage["close"]]:
            if not line.strip():
                continue
            marked = _parse_marker(line)
            own_first = marked[1].get("first") if marked else False
            piece = one(line, True)
            # The passage's first-line indent, on what isn't HTML with a place for it already.
            if layout.get("first") and not own_first and piece and not piece[0].startswith("<") and not _BREAK_OR_LIST(line):
                piece = ["&emsp;" + piece[0], *piece[1:]]
            if inner:
                inner.append("")  # each line its own paragraph, as Reading mode and print show it
            inner.extend(piece)
        attributes = (f' align="{layout["align"]}"' if layout.get("align") else "") + (f' style="{_margin(layout["indent"])}"' if layout.get("indent") else "")
        apart([f"<div{attributes}>", "", *inner, "", "</div>"] if attributes else inner)
        i = passage["close"] + 1
    return out


def _BREAK_OR_LIST(line: str) -> bool:
    return bool(BREAK.match(line) or _BULLET.match(line) or _NUMBERED.match(line) or _HEADING.match(line) or line.startswith(">"))


def mask_layout(text: str) -> str:
    """The text with line markers and fences blanked, every offset unchanged: their
    words ({right}, {first}) aren't the writer's, for names, search and snippets."""
    out = []
    for line in str(text or "").split("\n"):
        if _FENCE.match(line):
            out.append(" " * len(line))
        else:
            match = _LINE_MARKER.match(line) if line[:1] == "{" else None
            out.append(" " * match.end() + line[match.end():] if match else line)
    return "\n".join(out)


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
