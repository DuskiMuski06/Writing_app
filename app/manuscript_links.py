"""Explicit links in a chapter's text (manuscript, M3): what a [[link]] says and
what it points at. Mirrored exactly by static/js/manuscript/links.js; both are
checked on one table of cases by tests/test_manuscript_links.py.

Forms: [[Name]], [[Name|shown text]], [[card:Name]], [[chapter:Name]],
[[card:@id|shown]], [[chapter:@id|shown]] and [[#tag]]. The prefixes ignore case.
Inside the brackets: 1 to MAX_INNER characters, no brackets and no line break;
the first "|" starts the shown text.

Resolution compares names as mentions and tags do (mentions.name_key: trimmed,
inner spaces collapsed, case and accents ignored). A card's title beats its
aliases; a card and a chapter both matching, or several of either, is
"ambiguous"; nothing is "missing". Explicit links reach every card, "Find
mentions" on or off. Chapters are this plan's, by title (untitled ones only by id).

Offsets are Python's (code points); the JS twin counts UTF-16 units, which
differ only after characters outside the Basic Multilingual Plane.
"""

import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from app.mentions import name_key

MAX_INNER = 200
LINK = re.compile(r"\[\[([^\[\]\n]{1,%d})\]\]" % MAX_INNER)
_PREFIX = re.compile(r"^(card|chapter):", re.IGNORECASE | re.ASCII)
# Whitespace as JavaScript's trim() sees it, spelled out (links.js uses the same class).
_SPACE = r"\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_TRIM = re.compile(f"^[{_SPACE}]+|[{_SPACE}]+$")


def _trim(text: str) -> str:
    return _TRIM.sub("", text)


@dataclass(frozen=True)
class Link:
    kind: str   # "any", "card", "chapter" or "tag"
    name: str
    id: str
    shown: str
    start: int = 0
    end: int = 0
    raw: str = ""


def parse_inner(inner: str) -> Link | None:
    bar = inner.find("|")
    target = _trim(inner if bar < 0 else inner[:bar])
    shown = "" if bar < 0 else _trim(inner[bar + 1:])
    kind = "any"
    if target.startswith("#"):
        name = _trim(target[1:])
        return Link("tag", name, "", shown) if name else None
    prefix = _PREFIX.match(target)
    if prefix:
        kind = prefix.group(1).lower()
        target = _trim(target[prefix.end():])
    if kind != "any" and target.startswith("@"):
        link_id = _trim(target[1:])
        return Link(kind, "", link_id, shown) if link_id else None
    return Link(kind, target, "", shown) if target else None


def parse_links(text: str) -> list[Link]:
    out = []
    for match in LINK.finditer(text):
        link = parse_inner(match.group(1))
        if link:
            out.append(Link(link.kind, link.name, link.id, link.shown, match.start(), match.end(), match.group(0)))
    return out


def _push(table: dict[str, list[str]], key: str, value: str) -> None:
    if key and value not in table.setdefault(key, []):
        table[key].append(value)


class LinkResolver:
    """cards: objects or dicts with id, title, aliases; chapters: id and title, in plan order; tags: spellings."""

    def __init__(self, cards: Iterable[Any] = (), chapters: Iterable[Any] = (), tags: Iterable[str] = ()):
        get = lambda item, key, default=None: item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)  # noqa: E731
        self.cards = {get(c, "id"): c for c in cards}
        chapter_list = list(chapters)
        self.chapters = {get(c, "id"): c for c in chapter_list}
        self.order = [get(c, "id") for c in chapter_list]
        self.titles: dict[str, list[str]] = {}
        self.aliases: dict[str, list[str]] = {}
        self.chapter_titles: dict[str, list[str]] = {}
        self.tags: dict[str, str] = {}
        for card in self.cards.values():
            _push(self.titles, name_key(get(card, "title", "")), get(card, "id"))
            for alias in get(card, "aliases", None) or []:
                _push(self.aliases, name_key(alias), get(card, "id"))
        for chapter in chapter_list:
            _push(self.chapter_titles, name_key(get(chapter, "title", "") or ""), get(chapter, "id"))
        for tag in tags:
            if name_key(tag):
                self.tags.setdefault(name_key(tag), tag)

    def cards_named(self, name: str) -> list[str]:
        key = name_key(name)
        return sorted(self.titles.get(key) or self.aliases.get(key) or [])

    def chapters_named(self, name: str) -> list[str]:
        ids = self.chapter_titles.get(name_key(name), [])
        return [i for i in self.order if i in ids]

    def link_to(self, kind: str, target_id: str, typed: str = "", label: str = "", words: str = "") -> str:
        """The text of a link to this target: the shortest form that reaches only
        it (LinkResolver.linkTo in links.js). With `words`, the link reads them
        (its shown text) unless they're what it already says."""
        base = self._link_to(kind, target_id, typed, label)
        if not words:
            return base
        inner = base[2:-2]
        reach = inner.split("|", 1)[0]
        clean = _trim(re.sub(r"[\[\]|\n]", " ", words))
        return f"[[{reach}|{clean}]]" if clean and clean != reach else f"[[{reach}]]"

    def _link_to(self, kind: str, target_id: str, typed: str, label: str) -> str:
        if kind == "tag":
            return f"[[#{target_id}]]"
        get = lambda item, key, default=None: item.get(key, default) if isinstance(item, dict) else getattr(item, key, default)  # noqa: E731
        target = {"kind": kind, "id": target_id}

        def reaches(inner: str) -> bool:
            link = parse_inner(inner)
            if link is None:
                return False
            found = self.resolve(link)
            return found["state"] == "ok" and found["targets"][0] == target

        item = (self.cards if kind == "card" else self.chapters).get(target_id)
        title = _trim(str(get(item, "title", "") or "")) if item is not None else ""
        names = [alias for alias in (get(item, "aliases", None) or []) if name_key(alias) == name_key(typed)] \
            if typed and kind == "card" and name_key(typed) != name_key(title) else []
        for name in [n for n in [*names, title] if n]:
            if any(c in name for c in "|[]\n"):
                continue
            if reaches(name) and not _PREFIX.match(name) and not name.startswith("#") and not name.startswith("@"):
                return f"[[{name}]]"
            if reaches(f"{kind}:{name}") and not name.startswith("@"):
                return f"[[{kind}:{name}]]"
        shown = _trim(re.sub(r"[\[\]|\n]", " ", title or label or ""))
        return f"[[{kind}:@{target_id}{'|' + shown if shown else ''}]]"

    def resolve(self, link: Link) -> dict[str, Any]:
        targets: list[dict[str, str]] = []
        if link.kind == "tag":
            tag = self.tags.get(name_key(link.name))
            targets = [{"kind": "tag", "id": tag}] if tag else []
        elif link.id:
            there = link.id in (self.cards if link.kind == "card" else self.chapters)
            targets = [{"kind": link.kind, "id": link.id}] if there else []
        else:
            if link.kind != "chapter":
                targets += [{"kind": "card", "id": i} for i in self.cards_named(link.name)]
            if link.kind != "card":
                targets += [{"kind": "chapter", "id": i} for i in self.chapters_named(link.name)]
        state = "ok" if len(targets) == 1 else "ambiguous" if targets else "missing"
        return {"state": state, "targets": targets}


def flatten(text: str, label: Callable[[str, str], str] = lambda kind, link_id: "") -> str:
    """Each link as words: its shown text, else its name (a tag without "#"),
    else label(kind, id) for an id form (the id when there's no label)."""
    def words(match: re.Match) -> str:
        link = parse_inner(match.group(1))
        if not link:
            return match.group(0)
        return link.shown or link.name or label(link.kind, link.id) or link.id
    return LINK.sub(words, text)
