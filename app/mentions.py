"""Mentions: where a card is named in other text, and which tags name it.

Two ways another document can refer to a card, both display only (nothing here
ever writes to anyone's text):

Text mentions. The card's title and aliases, matched the way static/js/detect.js
matches dictionary words: whole words with Unicode boundaries (not next to a
letter, number or combining mark), ignoring case, on NFC text, the longest
string first ("Varn City" claims its span before "Varn"). Strings shorter than
MIN_LENGTH are ignored. If two cards share a string, both get the mention.
Scanned: card sections (heading and body), text and long-text fields and custom
property values; dictionary words' definitions, examples and sections; timeline
entries' notes; story plans' chapter and scene notes; notes on canvases. Never titles, aliases or
tags, and never a card's own text.

Tag references (resolve_tag, mirrored exactly by static/js/tagrefs.js). A tag
refers to a card when, compared the way tags are (tags.fold of the trimmed text,
so case and accents are ignored), it equals the card's title or one of its
aliases, as a whole string. The tag's own card never counts; a title match beats
an alias match; several equal matches make the tag ambiguous (it refers to all
of them). No minimum length: a tag is deliberate.

Cards with track_mentions off are never the target of either.

The index is per world and refreshed from the same change signals as search
(storage/changes.py, snapshot.version, lexicon.words_version, the documents
folder, world.json). When the set of names changes every source is scanned again;
otherwise only sources whose object changed (the snapshot and the dictionary index
hand out the same objects while a file is unchanged).
"""

import re
import threading
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable

from app import canvases, cardtext, plans, relations, textmatch
from app.models import Card, FieldKind, Word, World
from app.storage import changes, docs as doc_store, lexicon as lexicon_store, paths, snapshot, worlds
from app.tags import fold

MIN_LENGTH = 3
ROWS_PER_SOURCE = 20  # snippets returned per mentioning document (the count is always complete)

# A "word" character for boundaries: a letter or number (Python's \w without "_")
# or a combining mark; detect.js uses (?<![\p{L}\p{M}\p{N}]).
_MARKS = "\u0300-\u036f\u0483-\u0489\u0591-\u05bd\u0610-\u061a\u064b-\u065f\u0900-\u0903\u093a-\u094f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f"
_WORDCHAR = f"(?:[^\\W_]|[{_MARKS}])"


# --- tags ---

# Whitespace as JavaScript's \s sees it (static/js/tagrefs.js uses the same class;
# Python's str.split() would also split on a few control characters JS keeps).
_SPACE = re.compile(r"[\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+")


def name_key(text: str) -> str:
    """How tags compare with titles and aliases: trimmed, inner spaces collapsed,
    case and accents ignored (as F1 compares tags with each other)."""
    return fold(" ".join(part for part in _SPACE.split(str(text or "")) if part))


class TagResolver:
    """Tag text -> the card ids it refers to."""

    def __init__(self, cards: Iterable[Card]):
        self.titles: dict[str, list[str]] = {}
        self.aliases: dict[str, list[str]] = {}
        for card in cards:
            if not card.track_mentions:
                continue
            self.titles.setdefault(name_key(card.title), []).append(card.id)
            for alias in card.aliases:
                ids = self.aliases.setdefault(name_key(alias), [])
                if card.id not in ids:
                    ids.append(card.id)

    def resolve(self, tag: str, source_id: str = "") -> list[str]:
        key = name_key(tag)
        if not key:
            return []
        by_title = [i for i in self.titles.get(key, []) if i != source_id]
        if by_title:
            return sorted(by_title)
        return sorted(i for i in self.aliases.get(key, []) if i != source_id)


def resolve_tag(tag: str, cards: Iterable[Card], source_id: str = "") -> list[str]:
    return TagResolver(cards).resolve(tag, source_id)


# --- text ---

def _trie_pattern(words: Iterable[str]) -> str:
    """A regex alternation shaped like a trie, so each position tries only the
    branches its next character allows. A string that's also the start of a
    longer one makes the rest optional (greedy), so the longest match wins and,
    if its boundary fails, the shorter one is tried."""
    trie: dict = {}
    for word in words:
        node = trie
        for char in word:
            node = node.setdefault(char, {})
        node[""] = True

    def emit(node: dict) -> str:
        alts = [re.escape(char) + emit(child) for char, child in sorted((k, v) for k, v in node.items() if k)]
        if not alts:
            return ""
        body = alts[0] if len(alts) == 1 else "(?:" + "|".join(alts) + ")"
        return f"(?:{body})?" if "" in node else body

    return emit(trie)


def _key(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()


class Matcher:
    """Finds the names of tracked cards in text."""

    def __init__(self, cards: Iterable[Card]):
        self.names: dict[str, set[str]] = {}
        for card in cards:
            if not card.track_mentions:
                continue
            for name in [card.title, *card.aliases]:
                key = _key(name.strip())
                if len(key) >= MIN_LENGTH:
                    self.names.setdefault(key, set()).add(card.id)
        self.signature = tuple(sorted((k, tuple(sorted(v))) for k, v in self.names.items()))
        core = _trie_pattern(self.names)
        self.regex = re.compile(f"(?<!{_WORDCHAR})(?:{core})(?!{_WORDCHAR})", re.IGNORECASE) if core else None

    def find(self, text: str) -> tuple[str, list[tuple[int, int, str]]]:
        """(the NFC text, [(start, end, name key)])."""
        text = unicodedata.normalize("NFC", text or "")
        if not self.regex or not text:
            return text, []
        found = []
        for m in self.regex.finditer(text):
            key = m.group(0).lower()
            if key in self.names:
                found.append((m.start(), m.end(), key))
        return text, found


# --- sources ---

@dataclass(slots=True)
class Source:
    kind: str            # card, word, event, scene (a plan's chapter or scene), note (on a canvas)
    id: str
    title: str
    obj: Any = None      # the Card or Word scanned (reused while unchanged)
    doc_id: str = ""     # an event's timeline, a scene's plan, a note's canvas
    target: str = ""     # a scene source: "scene" or "chapter"
    language_id: str = ""
    places: list[tuple[str, str]] = field(default_factory=list)              # (where, NFC text)
    hits: list[tuple[int, int, int, str]] = field(default_factory=list)      # (place index, start, end, name key)


def card_places(world: World, card: Card) -> list[tuple[str, str]]:
    places: list[tuple[str, str]] = list(cardtext.places(card))
    card_type = world.card_type(card.type)
    for key, value in card.fields.items():
        definition = card_type.field(key) if card_type else None
        if definition is None or definition.kind not in (FieldKind.TEXT, FieldKind.LONGTEXT) or not isinstance(value, str):
            continue
        places.append((definition.label, value))
    for prop in card.custom_properties:
        if prop.kind in (FieldKind.TEXT, FieldKind.LONGTEXT):
            places.append((prop.label or "Property", prop.value))
        else:
            places.append((prop.label or "Property", cardtext.value_text(prop.kind, prop.value)))
    return [(where, text) for where, text in places if text]


def word_places(word: Word) -> list[tuple[str, str]]:
    places: list[tuple[str, str]] = []
    for n, sense in enumerate(word.senses, 1):
        places += [(f"Definition {n}", sense.definition), (f"Example {n}", sense.example)]
        for sub in sense.subsenses:
            places += [(f"Definition {n}", sub.definition), (f"Example {n}", sub.example)]
    for section in word.sections:
        label = section.heading or "Section"
        if section.heading:
            places.append((label, section.heading))
        places.append((label, section.body))
    return [(where, text) for where, text in places if text]


def _scan(source: Source, matcher: Matcher) -> None:
    hits = []
    places = []
    for index, (where, text) in enumerate(source.places):
        nfc, found = matcher.find(text)
        places.append((where, nfc))
        hits += [(index, start, end, key) for start, end, key in found]
    source.places = places
    source.hits = hits


class WorldMentions:
    def __init__(self, world_id: str):
        self.world_id = world_id
        self.key: Any = None
        self.world: World | None = None
        self.matcher: Matcher | None = None
        self.labels: Any = None
        self.cards: dict[str, Source] = {}
        self.words: dict[str, Source] = {}
        self.events: list[Source] = []   # timeline entries and plans' chapters and scenes
        self.docs_key: Any = None
        self.card_list: list[Card] = []
        self.resolver: TagResolver | None = None
        # Derived:
        self.text_refs: dict[str, list[tuple[Source, int]]] = {}    # target -> [(source, hit index)]
        self.tag_refs: dict[str, list[tuple[Card, str, list[str]]]] = {}  # target -> [(card, tag, all targets)]
        self.related: set[frozenset] = set()

    def current_key(self) -> tuple:
        w = self.world_id
        return (changes.generation(w), snapshot.version(w), lexicon_store.words_version(w),
                changes.folder_stamp(paths.documents_dir(w)), changes.stamp(paths.world_file(w)))

    def refresh(self) -> None:
        key = self.current_key()
        if key == self.key:
            return
        world = worlds.get_world(self.world_id)
        cards = snapshot.cards(self.world_id)
        matcher = Matcher(cards)
        labels = tuple((t.id, tuple((f.key, f.label, f.kind) for f in t.fields)) for t in world.card_types)
        rescan = self.matcher is None or matcher.signature != self.matcher.signature or labels != self.labels
        if not rescan:
            matcher = self.matcher  # same names: keep the compiled pattern
        self.world, self.matcher, self.labels, self.card_list = world, matcher, labels, cards

        fresh: dict[str, Source] = {}
        for card in cards:
            old = self.cards.get(card.id)
            if old is not None and old.obj is card and not rescan:
                fresh[card.id] = old
                continue
            source = Source("card", card.id, card.title, obj=card, places=card_places(world, card))
            _scan(source, matcher)
            fresh[card.id] = source
        self.cards = fresh

        words = lexicon_store.all_words(self.world_id)
        fresh_words: dict[str, Source] = {}
        for word in words:
            old = self.words.get(word.id)
            if old is not None and old.obj is word and not rescan:
                fresh_words[word.id] = old
                continue
            source = Source("word", word.id, word.spelling, obj=word, language_id=word.language_id, places=word_places(word))
            _scan(source, matcher)
            fresh_words[word.id] = source
        self.words = fresh_words

        docs_key = key[3]
        if docs_key != self.docs_key or rescan:
            events = []
            for doc in doc_store.all_docs(self.world_id):
                if doc.kind == "plan":
                    for item in plans.writing(doc.data):
                        if not item["note"]:
                            continue
                        source = Source("scene", item["id"], f"{doc.title} · {item['label']}", doc_id=doc.id,
                                        target=item["target"], places=[("Note", item["note"])])
                        _scan(source, matcher)
                        events.append(source)
                if doc.kind == "canvas":
                    for note in canvases.notes(doc.data):
                        source = Source("note", note["id"], f"{doc.title} · {canvases.note_title(note['text'])}",
                                        doc_id=doc.id, places=[("Note", note["text"])])
                        _scan(source, matcher)
                        events.append(source)
                if doc.kind != "timeline":
                    continue
                for entry in doc.data.get("entries", []):
                    if not entry.get("note"):
                        continue
                    source = Source("event", entry["id"], entry.get("title") or "Untitled", doc_id=doc.id,
                                    places=[("Note", entry["note"])])
                    _scan(source, matcher)
                    events.append(source)
            self.events = events
            self.docs_key = docs_key

        self._derive()
        self.key = key

    def _derive(self) -> None:
        text_refs: dict[str, list[tuple[Source, int]]] = {}
        names = self.matcher.names
        for source in [*self.cards.values(), *self.words.values(), *self.events]:
            for n, (_, _, _, key) in enumerate(source.hits):
                for target in names.get(key, ()):
                    if source.kind == "card" and source.id == target:
                        continue  # a card's own text never counts for itself
                    text_refs.setdefault(target, []).append((source, n))
        self.text_refs = text_refs

        resolver = TagResolver(self.card_list)
        tag_refs: dict[str, list[tuple[Card, str, list[str]]]] = {}
        for card in self.card_list:
            for tag in card.tags:
                targets = resolver.resolve(tag, card.id)
                for target in targets:
                    tag_refs.setdefault(target, []).append((card, tag, targets))
        self.resolver = resolver
        self.tag_refs = tag_refs

        related: set[frozenset] = set()
        for edge in relations.graph(self.world, self.card_list)["edges"]:
            related.add(frozenset((edge["source"], edge["target"])))
        self.related = related

    # --- answers ---

    def referenced(self) -> set[str]:
        """Cards referred to anywhere: by a text mention or a tag."""
        return set(self.text_refs) | set(self.tag_refs)

    def pair_counts(self) -> dict[tuple[str, str], dict[str, int]]:
        """(mentioning card, mentioned card) -> {"text": n, "tag": m}, cards only."""
        counts: dict[tuple[str, str], dict[str, int]] = {}
        for target, refs in self.text_refs.items():
            for source, _ in refs:
                if source.kind == "card":
                    counts.setdefault((source.id, target), {"text": 0, "tag": 0})["text"] += 1
        for target, refs in self.tag_refs.items():
            for card, _, _ in refs:
                counts.setdefault((card.id, target), {"text": 0, "tag": 0})["tag"] += 1
        return counts

    def for_card(self, card_id: str) -> dict[str, Any]:
        def related(kind: str, source_id: str) -> bool:
            return kind == "card" and frozenset((source_id, card_id)) in self.related

        tagged = []
        for card, tag, targets in self.tag_refs.get(card_id, []):
            tagged.append({
                "via": "tag", "source_kind": "card", "source_id": card.id, "source_title": card.title,
                "where": "Tag", "snippet": tag, "ranges": [[0, textmatch.utf16(tag, len(tag))]],
                "related": related("card", card.id), "tag": tag, "ambiguous": len(targets) > 1,
                "count": 1,
            })
        tagged.sort(key=lambda row: (row["source_title"].casefold(), row["source_id"]))

        groups: dict[tuple[str, str], dict[str, Any]] = {}
        total = 0
        for source, n in self.text_refs.get(card_id, []):
            total += 1
            group = groups.get((source.kind, source.id))
            if group is None:
                group = groups[(source.kind, source.id)] = {
                    "via": "text", "source_kind": source.kind, "source_id": source.id, "source_title": source.title,
                    "related": related(source.kind, source.id), "count": 0, "rows": [],
                    **({"doc_id": source.doc_id} if source.doc_id else {}),
                    **({"target": source.target} if source.target else {}),
                    **({"language_id": source.language_id} if source.language_id else {}),
                }
            group["count"] += 1
            if len(group["rows"]) < ROWS_PER_SOURCE:
                index, start, end, _ = source.hits[n]
                where, text = source.places[index]
                piece = textmatch.snippet(text, start, end)
                group["rows"].append({
                    "via": "text", "source_kind": source.kind, "source_id": source.id, "source_title": source.title,
                    "where": where, "snippet": piece["text"], "ranges": piece["ranges"], "related": group["related"],
                })
        text = sorted(groups.values(), key=lambda g: (-g["count"], g["source_title"].casefold(), g["source_id"]))
        return {
            "card_id": card_id,
            "tagged": tagged,
            "text": text,
            "counts": {"text": total, "tag": len(tagged), "text_sources": len(text)},
        }


_indexes: dict[str, WorldMentions] = {}
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def index_for(world_id: str) -> WorldMentions:
    """The world's mention index, brought up to date; concurrent callers wait for
    one refresh. Read-only: it takes no card locks."""
    with _guard:
        index = _indexes.setdefault(world_id, WorldMentions(world_id))
        lock = _locks.setdefault(world_id, threading.Lock())
    with lock:
        index.refresh()
    return index


def reset() -> None:
    with _guard:
        _indexes.clear()
        _locks.clear()
