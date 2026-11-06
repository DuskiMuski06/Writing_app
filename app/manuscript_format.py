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

Blocks (P3). A fence may also hold one of verse, epigraph or document. In a verse every
line stands as typed (a line starting "- " is just that line), though a line marker, a
scene break or a page break on a line of its own still works. In an epigraph, the last
line with text on it is the attribution, if it starts "-- " or "— " and quote comes
before it. {pagebreak} on a line of its own is a page break, in print only.

Script spans (P4). {{script:<language id>|letters}} on one line: one object, like a
link, with nothing inside it formatted. The letters can't hold { } | [ or ]. A span
that stops being valid is plain text.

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
_MAY_HAVE_MARKER = re.compile(r"[*_+]|\{\{script:")
_SCRIPT_SOURCE = r"\{\{script:([^{}|\s]+)\|([^{}|\[\]\n]+)\}\}"
_SCRIPT = re.compile(_SCRIPT_SOURCE)
# Whichever starts first holds the other: a link's shown text may look like a span.
_ATOM = re.compile(_LINK.pattern + "|" + _SCRIPT_SOURCE)

Node = str | dict[str, Any]


def _atoms(line: str) -> list[Any]:
    atoms: list[Any] = []
    last = 0
    for match in _ATOM.finditer(line):
        atoms.extend(line[last:match.start()])
        atoms.append({"k": "script", "language": match.group(2), "letters": match.group(3)} if match.group(2) else {"k": "link", "raw": match.group(0)})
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
    """A line's inline formatting: strings, {k: "link", raw}, {k: "script", language, letters} and {k: "b"|"i"|"u", open, close, kids}."""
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
_BLOCK_WORD = r"(?:verse|epigraph|document)"
_FENCE_SHAPE = re.compile(f"^{_SP}*:::((?:{_SP}+(?:{_WORD}|{_BLOCK_WORD}))*){_SP}*$")
_ONE_BLOCK = re.compile(r"verse|epigraph|document")
_PAGE_BREAK = re.compile(rf"^{_SP}*\{{pagebreak\}}{_SP}*$")
_ATTRIBUTION = re.compile(f"^(?:--|—){_SP}+(.*)$", re.DOTALL)


def _fence_words(line: str) -> str | None:
    match = _FENCE_SHAPE.match(line)
    return match.group(1) if match and len(_ONE_BLOCK.findall(match.group(1))) <= 1 else None
_FENCE_CLOSE = re.compile(f"^{_SP}*:::{_SP}*$")
_LAYOUT_WORD = re.compile(r"center|right|justify|first|verse|epigraph|document|indent(?: ([1-4]))?")


def _layout_of(words: str) -> dict[str, Any]:
    layout: dict[str, Any] = {}
    for match in _LAYOUT_WORD.finditer(words):
        word = match.group(0)
        if word == "first":
            layout["first"] = True
        elif word.startswith("indent"):
            layout["indent"] = int(match.group(1) or 1)
        elif word in ("verse", "epigraph", "document"):
            layout["block"] = word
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
        words = _fence_words(lines[i])
        if words:
            close = i + 1
            while close < len(lines) and not _FENCE_CLOSE.match(lines[close]):
                close += 1
            if close < len(lines):  # never closed: plain text, and so are later openings
                out.append({"open": i, "close": close, "layout": _layout_of(words)})
                i = close
        i += 1
    return out


def attribution_line(lines: list[str], passage: dict[str, Any]) -> int:
    """An epigraph's attribution line, or -1: the last line with text, if it starts "-- " or "— " and quote comes before it."""
    last = passage["close"] - 1
    while last > passage["open"] and not _NOT_BLANK.search(lines[last]):
        last -= 1
    first = passage["open"] + 1
    while first < last and not _NOT_BLANK.search(lines[first]):
        first += 1
    return last if first < last and _ATTRIBUTION.match(lines[last]) else -1


def _verse_lines(lines: list[str], passage: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in lines[passage["open"] + 1:passage["close"]]:
        whole = raw.replace("\r", "")
        marker = _parse_marker(whole)
        line = whole[marker[0]:] if marker else whole
        if _PAGE_BREAK.match(line):
            out.append({"k": "pagebreak"})
        elif BREAK.match(line):
            out.append({"k": "break"})
        else:
            out.append({"kids": parse_inline(line), **({"layout": marker[1]} if marker else {})})
    return out


def _passage_block(lines: list[str], passage: dict[str, Any]) -> dict[str, Any]:
    layout, start, close = passage["layout"], passage["open"], passage["close"]
    if layout.get("block") == "verse":
        return {"k": "passage", "layout": layout, "lines": _verse_lines(lines, passage)}
    by = attribution_line(lines, passage) if layout.get("block") == "epigraph" else -1
    if by < 0:
        return {"k": "passage", "layout": layout, "blocks": _blocks_in(lines, start + 1, close, None)}
    return {"k": "passage", "layout": layout, "blocks": _blocks_in(lines, start + 1, by, None),
            "by": parse_inline(_ATTRIBUTION.match(lines[by].replace("\r", "")).group(1))}


def first_paragraph(blocks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The block that gets a drop cap: the first paragraph, inside a layout passage or not; never in verse, an epigraph or a document."""
    for block in blocks:
        if block["k"] == "p":
            return block
        if block["k"] == "passage" and not block["layout"].get("block"):
            found = first_paragraph(block["blocks"])
            if found:
                return found
    return None


def _blocks_in(lines: list[str], start: int, end: int, opening: dict[int, dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    listing: dict[str, Any] | None = None
    i = start
    while i < end:
        passage = opening.get(i) if opening else None
        if passage:
            listing = None
            out.append(_passage_block(lines, passage))
            i = passage["close"] + 1
            continue
        whole = lines[i].replace("\r", "")
        i += 1
        marker = _parse_marker(whole)
        line = whole[marker[0]:] if marker else whole
        own = {"layout": marker[1]} if marker else {}
        if _PAGE_BREAK.match(line):
            listing = None
            out.append({"k": "pagebreak"})
            continue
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
    {k: "list", ordered, items: [{kids, layout?}]}, {k: "break"}, {k: "pagebreak"},
    {k: "passage", layout, blocks, by?} and, for a verse, {k: "passage", layout, lines}."""
    lines = str(text or "").split("\n")
    return _blocks_in(lines, 0, len(lines), {p["open"]: p for p in passages(lines)})


# --- the word count ---

# What's only markup on a line. A fence-shaped line never counts, closed or not, so the
# total doesn't jump while a passage is being typed.
_LINE_MARKER = re.compile(rf"^\{{{_WORD}(?: {_WORD})*\}}(?={_SP}|$)")
_HEADING_TOKEN = re.compile(r"^#{1,6}$")
_LIST_TOKEN = re.compile(r"^(?:[-*]|[0-9]+[.)])$")
_ONLY_MARKER = re.compile(r"^(?:\*{2,}|\+{2,})$")
_WORDS = re.compile(f"[^{_SPACE}]+")


def count_words(text: str) -> int:
    """Words: runs of non-space characters, as the page counts them, leaving out what is only markup."""
    total = 0
    lines = str(text or "").split("\n")
    # An attribution's leading dash is markup too, though only there.
    if "epigraph" in str(text or ""):
        total -= sum(1 for p in passages(lines) if p["layout"].get("block") == "epigraph" and attribution_line(lines, p) >= 0)
    for line in lines:
        if BREAK.match(line) or _fence_words(line) is not None or _PAGE_BREAK.match(line):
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
    return max(0, total)


# --- writing it out ---

Label = Callable[[str], str]  # a link's raw text -> its words; may have .title(language id) -> its name


# Inside inline HTML, Markdown is still read: letters must stay letters.
_MD_LETTERS = re.compile(r"([\\`*_~\[\]])")


def _script_markdown(node: dict[str, Any], words: Label) -> str:
    """Markdown can't draw glyphs: the Latin letters, saying what they're written in."""
    title = getattr(words, "title", lambda _: "")(node["language"])
    letters = _MD_LETTERS.sub(r"\\\1", html.escape(node["letters"], quote=False))
    return f'<span title="{html.escape("Written in " + title, quote=True)}">{letters}</span>' if title else letters


_MD_PREFIX = re.compile(f"^(?:#{{1,6}}{_SP}+|>{_SP}*|{_SP}*[-*]{_SP}+|{_SP}*[0-9]+[.)]{_SP}+)")


def _nodes_of(line: str, words: Label) -> list[Node]:
    """A piece of text as nodes, with smart punctuation when the chapter has it on."""
    smart = getattr(words, "smart", None)
    return smart(parse_inline(line)) if smart else parse_inline(line)


def markdown_line(line: str, words: Label) -> str:
    """A line for the Markdown export: bold and italic stay as typed, links read as
    words, and underline, which Markdown doesn't have, is written <u>...</u>."""
    def out(nodes: list[Node]) -> str:
        parts = []
        for node in nodes:
            if isinstance(node, str):
                parts.append(node)
            elif node["k"] == "link":
                parts.append(node.get("text", words(node["raw"])))
            elif node["k"] == "script":
                parts.append(_script_markdown(node, words))
            elif node["k"] == "u":
                parts.append(f"<u>{out(node['kids'])}</u>")
            else:
                parts.append(node["open"] + out(node["kids"]) + node["close"])
        return "".join(parts)
    # With smart punctuation a quote must read what Reading mode and print read: the text
    # after a line's "> " or "- ", not the prefix itself.
    if getattr(words, "smart", None):
        prefix = _MD_PREFIX.match(line)
        cut = prefix.end() if prefix else 0
        return line[:cut] + out(_nodes_of(line[cut:], words))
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
            parts.append(html.escape(node.get("text", words(node["raw"])), quote=False))
        elif node["k"] == "script":
            title = getattr(words, "title", lambda _: "")(node["language"])
            letters = html.escape(node["letters"], quote=False)
            parts.append(f'<span title="{html.escape("Written in " + title, quote=True)}">{letters}</span>' if title else letters)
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
        body = [f"<h{level}{attribute}>{_html_inline(_nodes_of(heading.group(2), words), words)}</h{level}>"] if align else [markdown_line(rest, words)]
    elif align:
        body = [f'<p align="{align}">{lead}{_html_inline(_nodes_of(rest, words), words)}</p>']
    else:
        body = [lead + markdown_line(rest, words)]
    if indent:
        return [f'<div style="{_margin(indent)}">', "", *body, "", "</div>"]
    return body


_PAGE_BREAK_HTML = '<div style="break-after: page"></div>'
_VERSE_LEAD = re.compile(r"^[ \t ]*")
_VERSE_BLOCK = re.compile(r"^(?:[-+*][ \t]|#{1,6}[ \t]|>|=+[ \t]*$)")
_VERSE_NUMBER = re.compile(r"^(\d+)([.)])([ \t])")


def _verse_markdown(line: str, words: Label) -> str:
    """A verse line, exactly: leading spaces kept, and what Markdown would read as a
    list, heading, quote or underline escaped. A blank line stays a line."""
    if not line.strip():
        return "&nbsp;"
    lead = _VERSE_LEAD.match(line).group(0)
    body = markdown_line(line[len(lead):], words)
    if _VERSE_BLOCK.match(body):
        body = "\\" + body
    else:
        body = _VERSE_NUMBER.sub(lambda m: f"{m.group(1)}\\{m.group(2)}{m.group(3)}", body)
    return "".join("&nbsp;&nbsp;&nbsp;&nbsp;" if c == "\t" else "&nbsp;" for c in lead) + body


def markdown_text(text: str, words: Label, scene_break: str, scene_apart: bool = False) -> list[str]:
    """The chapter as Markdown lines: unmarked lines as typed, a marked line or a passage
    as HTML with blank lines round it, which is what lets Markdown inside <div> be read,
    and lets what follows an HTML line be read at all. `scene_apart`: the scene break is
    HTML itself (an ornament's <img>)."""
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
        if _PAGE_BREAK.match(line):
            return [_PAGE_BREAK_HTML]
        marker = _parse_marker(line)
        if marker and (BREAK.match(line[marker[0]:])):
            return [scene_break]
        if marker and _PAGE_BREAK.match(line[marker[0]:]):
            return [_PAGE_BREAK_HTML]
        return _markdown_marked(line, marker, words, in_passage) if marker else [markdown_line(line, words)]

    def verse(passage: dict[str, Any]) -> list[str]:
        block: list[str] = []
        stanza: list[str] = []

        def close() -> None:
            if stanza:
                if block:
                    block.append("")
                block.extend(f"{piece}\\" for piece in stanza[:-1])
                block.append(stanza[-1])
                stanza.clear()
        for raw in lines[passage["open"] + 1:passage["close"]]:
            marker = _parse_marker(raw)
            line = raw[marker[0]:] if marker else raw
            if BREAK.match(line) or _PAGE_BREAK.match(line):
                close()
                if block:
                    block.append("")
                block.append(scene_break if BREAK.match(line) else _PAGE_BREAK_HTML)
            else:
                stanza.append(_verse_markdown(line, words))
        close()
        return block

    i = 0
    while i < len(lines):
        passage = opening.get(i)
        if not passage:
            line = lines[i]
            i += 1
            if _parse_marker(line) or _PAGE_BREAK.match(line) or (scene_apart and BREAK.match(line)):
                apart(one(line, False))
            else:
                out.extend(one(line, False))
            continue
        layout = passage["layout"]
        block_kind = layout.get("block")
        close_at = passage["close"]
        i = close_at + 1
        attributes = (f' align="{layout["align"]}"' if layout.get("align") else "")
        styles = [_margin(layout["indent"])] if layout.get("indent") else []
        if block_kind == "document":
            styles += ["border:1px solid", "padding:1em"]
        if styles:
            attributes += f' style="{";".join(styles)}"'
        if block_kind == "verse":
            inner = verse(passage)
        else:
            by = attribution_line(lines, passage) if block_kind == "epigraph" else -1
            inner = []
            for line in lines[passage["open"] + 1:by if by >= 0 else close_at]:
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
            if block_kind == "epigraph":
                if by >= 0:
                    who = _ATTRIBUTION.match(lines[by]).group(1)
                    inner += ["", "— " + markdown_line(who, words)]
                apart([f"> {piece}".rstrip() for piece in inner])
                continue
        apart([f"<div{attributes}>", "", *inner, "", "</div>"] if attributes else inner)
    return out


def _BREAK_OR_LIST(line: str) -> bool:
    return bool(BREAK.match(line) or _BULLET.match(line) or _NUMBERED.match(line) or _HEADING.match(line) or line.startswith(">"))


def mask_layout(text: str) -> str:
    """The text with line markers and fences blanked, every offset unchanged: their
    words ({right}, {first}) aren't the writer's, for names, search and snippets."""
    out = []
    for line in str(text or "").split("\n"):
        if _fence_words(line) is not None or _PAGE_BREAK.match(line):
            out.append(" " * len(line))
        else:
            match = _LINE_MARKER.match(line) if line[:1] == "{" else None
            kept = " " * match.end() + line[match.end():] if match else line
            if "{{script:" in kept:
                kept = _SCRIPT.sub(lambda m: " " * (m.end() - m.start() - len(m.group(2)) - 2) + m.group(2) + "  ", kept)
            out.append(kept)
    return "\n".join(out)


def scripts_used(text: str) -> set[str]:
    """The language ids of the script spans in a text."""
    return {match.group(2) for match in _ATOM.finditer(text) if match.group(2)}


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
            elif node["k"] == "script":
                start = at + len(node["language"]) + len("{{script:|")
                removed.append((at, start))
                at = start + len(node["letters"])
                removed.append((at, at + 2))
                at += 2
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

# --- smart punctuation (P5): shown in Reading mode, print and export, never stored ---

_QUOTES_GUILLEMETS = ("«", "»", "‘", "’")
_QUOTES_DE = ("„", "“", "‚", "‘")
_QUOTES_PLAIN = ("“", "”", "‘", "’")
_OPENING_AFTER = set("([{¿¡«“‘„‚—–-\"'")
_IS_SPACE = re.compile(f"[{_SPACE}]")
_DASHES = re.compile(r"(?<![-<])-{2,3}(?![->])")
_ELLIPSIS = re.compile(r"(?<!\.)\.{3}(?!\.)")


def _quotes_for(language: str) -> tuple[str, str, str, str]:
    """The quote marks for a language tag, by its first part and ignoring case; pt-PT apart from pt."""
    tag = str(language or "").lower()
    if tag == "pt-pt":
        return _QUOTES_GUILLEMETS
    first = tag.split("-")[0]
    if first in ("es", "ca", "it", "fr"):
        return _QUOTES_GUILLEMETS
    return _QUOTES_DE if first == "de" else _QUOTES_PLAIN


def _letter(ch: str) -> bool:
    return bool(ch) and ch.isalnum()


def _smart_text(text: str, start: int, flat: str, quotes: tuple[str, str, str, str]) -> str:
    out = []
    for i, ch in enumerate(text):
        if ch not in "\"'":
            out.append(ch)
            continue
        at = start + i
        prev = flat[at - 1] if at > 0 else ""
        following = flat[at + 1] if at + 1 < len(flat) else ""
        if ch == "'" and _letter(prev) and _letter(following):
            out.append("’")
            continue
        # Followed by nothing or a space, it closes, whatever's before it: "Espera--"
        opens = following != "" and not _IS_SPACE.match(following) and (prev == "" or bool(_IS_SPACE.match(prev)) or prev in _OPENING_AFTER)
        out.append(quotes[(2 if ch == "'" else 0) + (0 if opens else 1)])
    return _ELLIPSIS.sub("…", _DASHES.sub("—", "".join(out)))


def smart_nodes(nodes: list[Node], language: str, words: Callable[[str], str]) -> list[Node]:
    """Inline nodes with smart punctuation. A quote reads what's around it across formatting and
    link words; a span's letters stay as they are. A link gets `text`, what it now reads as."""
    quotes = _quotes_for(language)
    pieces: list[str] = []

    def collect(items: list[Node]) -> None:
        for node in items:
            if isinstance(node, str):
                pieces.append(node)
            elif node["k"] == "link":
                pieces.append(words(node["raw"]))
            elif node["k"] == "script":
                pieces.append(_OBJECT)
            else:
                collect(node["kids"])
    collect(nodes)
    flat = "".join(pieces)
    at = [0]

    def convert(text: str) -> str:
        done = _smart_text(text, at[0], flat, quotes)
        at[0] += len(text)
        return done

    def build(items: list[Node]) -> list[Node]:
        out: list[Node] = []
        for node in items:
            if isinstance(node, str):
                out.append(convert(node))
            elif node["k"] == "link":
                out.append({**node, "text": convert(words(node["raw"]))})
            elif node["k"] == "script":
                at[0] += 1
                out.append(node)
            else:
                out.append({**node, "kids": build(node["kids"])})
        return out
    return build(nodes)


def smart_blocks(blocks: list[dict[str, Any]], language: str, words: Callable[[str], str]) -> list[dict[str, Any]]:
    """The blocks from parse_blocks, the same blocks with smart punctuation. Each block is its own context."""
    def kids(nodes: list[Node]) -> list[Node]:
        return smart_nodes(nodes, language, words)
    out = []
    for block in blocks:
        if block["k"] == "list":
            out.append({**block, "items": [{**item, "kids": kids(item["kids"])} for item in block["items"]]})
        elif block["k"] == "passage" and "lines" in block:
            out.append({**block, "lines": [line if line.get("k") else {**line, "kids": kids(line["kids"])} for line in block["lines"]]})
        elif block["k"] == "passage":
            done = {**block, "blocks": smart_blocks(block["blocks"], language, words)}
            if "by" in block:
                done["by"] = kids(block["by"])
            out.append(done)
        elif "kids" in block:
            out.append({**block, "kids": kids(block["kids"])})
        else:
            out.append(block)
    return out
