"""Global search (Ctrl+K): one in-memory index per world, built lazily.

What's indexed:
- cards: title, aliases, tags, section headings and bodies, text-like field
  values, custom properties, and the type's name;
- dictionary words: spelling, pronunciation, definitions and examples (senses
  and sub-senses), sections, and the language's name;
- timeline entries ("events"): title and note;
- story plans' chapters and scenes ("scene"): title and note;
- notes on canvases ("note"): their text, named by their first line;
- other documents (relation trees, timelines, canvases, languages, saved
  filters, story plans): their titles;
- labels, and named pins, regions and paths on maps ("mapitem"): their text or
  name, from the map index (app/map_index.py, which re-reads a map's overlays
  when that file changes);
- chapters' written text ("chapter"), from the manuscript's own index
  (app/manuscript_index.py, kept up to date chapter by chapter): the chapter's
  label and its whole text; a title match ranks as a title, the rest as text.

Matching folds case and accents (textmatch.fold). Every whitespace-separated
term must occur somewhere in the item, as a word prefix or a substring; there is
no fuzzy matching. A `#word` term is a tag filter (cards only). Ranking tiers,
best first: exact title, title prefix, every term a word prefix in the title,
alias, title substring, tag, section heading, anything else (body). Within a
tier the most recently updated comes first.

Freshness: the index is keyed on the world's change signals (storage/changes.py
generation plus stat sweeps, snapshot.version for cards, lexicon.words_version
for words, the documents folder and world.json). Any change rebuilds what it
touched before the next query is answered: card and word entries are reused
while the snapshot and the dictionary index hand out the same objects.
"""

import re
import threading
from dataclasses import dataclass, field as dc_field
from typing import Any

from app import cardrefs, cardtext, canvases, manuscript_index, map_index, plans, textmatch
from app.models import Card, Document, FieldKind, Word, World
from app.storage import changes, docs as doc_store, lexicon as lexicon_store, paths, snapshot, worlds

DEFAULT_LIMIT = 40
MAX_LIMIT = 100
KINDS = ("card", "word", "event", "scene", "chapter", "note", "doc", "mapitem")
DOC_LABELS = {"tree": "Relation tree", "timeline": "Timeline", "canvas": "Canvas", "language": "Language", "filter": "Saved filter", "plan": "Story plan", "map": "Map"}

# Ranking tiers (lower is better).
EXACT, PREFIX, WORD_PREFIX, ALIAS, TITLE_SUB, TAG, HEADING, BODY = range(8)
TIER_NAMES = ["exact title", "title prefix", "title word", "alias", "title", "tag", "heading", "text"]

_WORD_SPLIT = re.compile(r"[^\w]+")


@dataclass(slots=True)
class Entry:
    kind: str                 # card, word, event, scene, doc
    id: str
    title: str
    ftitle: str
    title_words: list[str]
    fields: list[tuple[int, str, str, str]]  # (tier, label, text, folded)
    all_f: str                # folded title and fields, for a quick "is every term here?"
    updated: str
    source: Any = None        # the Card or Word it was built from (reused while unchanged)
    type: str = ""            # card type
    folder: str = ""
    tags_f: frozenset = frozenset()
    ranked: tuple = ()        # (tier, field index) of alias, tag and heading fields
    language: str = ""        # word's language id
    doc_id: str = ""          # event's timeline, scene's plan
    doc_kind: str = ""        # doc's kind
    extra: dict = dc_field(default_factory=dict)


def _entry(kind: str, id: str, title: str, fields: list[tuple[int, str, str]], updated: str, **rest) -> Entry:
    ftitle = textmatch.fold(title)
    folded = [(tier, label, text, textmatch.fold(text)) for tier, label, text in fields if text]
    ranked = tuple(sorted((tier, i) for i, (tier, *_rest) in enumerate(folded) if tier != BODY))
    return Entry(kind=kind, id=id, title=title, ftitle=ftitle, title_words=[w for w in _WORD_SPLIT.split(ftitle) if w],
                 fields=folded, all_f="\n".join([ftitle] + [f for *_, f in folded]), updated=updated, ranked=ranked, **rest)


def _card_entry(card: Card, world: World) -> Entry:
    fields: list[tuple[int, str, str]] = [(ALIAS, "Alias", a) for a in card.aliases]
    fields += [(TAG, "Tag", t) for t in card.tags]
    for part in cardtext.text_parts(card):
        fields.append((HEADING if part.heading else BODY, part.label, part.text))
    card_type = world.card_type(card.type)
    for key, value in card.fields.items():
        definition = card_type.field(key) if card_type else None
        if definition is not None and definition.kind in (FieldKind.CARD_REF, FieldKind.CARD_REFS, FieldKind.WORLD_DATE):
            continue
        if isinstance(value, bool) or value is None or isinstance(value, dict):
            continue
        text = ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
        fields.append((BODY, definition.label if definition else key, text))
    for prop in card.custom_properties:
        if prop.kind in (FieldKind.TEXT, FieldKind.LONGTEXT):
            text = f"{prop.label} {prop.value}".strip()
        elif cardrefs.is_ref(prop.kind) or prop.kind is FieldKind.WORLD_DATE:
            continue
        else:
            text = f"{prop.label} {cardtext.value_text(prop.kind, prop.value)}".strip()
        fields.append((BODY, prop.label or "Property", text))
    return _entry("card", card.id, card.title, fields, card.updated_at, source=card, type=card.type,
                  folder=card.folder_id, tags_f=frozenset(textmatch.fold(t) for t in card.tags))


def _word_entry(word: Word) -> Entry:
    fields: list[tuple[int, str, str]] = [(BODY, "Pronunciation", word.pronunciation)]
    for n, sense in enumerate(word.senses, 1):
        fields += [(BODY, f"Definition {n}", sense.definition), (BODY, f"Example {n}", sense.example)]
        for sub in sense.subsenses:
            fields += [(BODY, f"Definition {n}", sub.definition), (BODY, f"Example {n}", sub.example)]
    for section in word.sections:
        if section.heading:
            fields.append((HEADING, section.heading, section.heading))
        fields.append((BODY, section.heading or "Section", section.body))
    return _entry("word", word.id, word.spelling, fields, word.updated_at, source=word, language=word.language_id,
                  extra={"part_of_speech": word.part_of_speech})


ITEM_LABELS = {"label": "Label", "pin": "Pin", "region": "Region", "path": "Path"}


def _mapitem_entries(world_id: str) -> list[Entry]:
    return [_entry("mapitem", p["item_id"], p["name"], [], "", doc_id=p["map_id"],
                   extra={"layer_id": p["layer_id"], "item_kind": p["kind"], "x": p["x"], "y": p["y"], "map_title": p["map_title"]})
            for p in map_index.places(world_id) if p["name"]]


def _doc_entries(doc: Document) -> list[Entry]:
    out = [_entry("doc", doc.id, doc.title, [], doc.updated_at, folder=doc.folder_id, doc_kind=doc.kind)]
    if doc.kind == "timeline":
        for item in doc.data.get("entries", []):
            out.append(_entry("event", item["id"], item.get("title") or "Untitled", [(BODY, "Note", item.get("note") or "")],
                              doc.updated_at, doc_id=doc.id, extra={"card_id": item.get("card_id") or ""}))
    elif doc.kind == "plan":
        for item in plans.writing(doc.data):
            out.append(_entry("scene", item["id"], item["title"], [(BODY, "Note", item["note"])], doc.updated_at,
                              doc_id=doc.id, extra={"target": item["target"], "number": item["number"]}))
    elif doc.kind == "canvas":
        for item in canvases.notes(doc.data):
            out.append(_entry("note", item["id"], canvases.note_title(item["text"]), [(BODY, "Note", item["text"])],
                              doc.updated_at, doc_id=doc.id))
        # Named frames, found under Notes (§25): a place on the board, like a note.
        for item in canvases.frames(doc.data):
            out.append(_entry("frame", item["id"], item["title"], [], doc.updated_at, doc_id=doc.id))
        for item in canvases.checklists(doc.data):  # P5: found with the notes too
            out.append(_entry("checklist", item["id"], item.get("title", "").strip() or "Untitled checklist",
                              [(BODY, "Lines", canvases.checklist_text(item))], doc.updated_at, doc_id=doc.id))
    return out


class WorldIndex:
    def __init__(self, world_id: str):
        self.world_id = world_id
        self.key: Any = None
        self.world: World | None = None
        self.cards: dict[str, Entry] = {}
        self.words: dict[str, Entry] = {}
        self.docs: list[Entry] = []
        self.docs_key: Any = None
        self.mapitems: list[Entry] = []
        self.languages: dict[str, str] = {}   # language id -> name
        self.doc_titles: dict[str, str] = {}

    def current_key(self) -> tuple:
        w = self.world_id
        return (
            changes.generation(w),
            snapshot.version(w),
            lexicon_store.words_version(w),
            changes.folder_stamp(paths.documents_dir(w)),
            changes.stamp(paths.world_file(w)),
            map_index.version(w),   # overlays files change outside the documents folder
        )

    def refresh(self) -> None:
        key = self.current_key()
        if key == self.key:
            return
        world = worlds.get_world(self.world_id)
        labels_changed = self.world is None or _labels(world) != _labels(self.world)
        self.world = world

        cards = snapshot.cards(self.world_id)
        fresh: dict[str, Entry] = {}
        for card in cards:
            old = self.cards.get(card.id)
            fresh[card.id] = old if old is not None and old.source is card and not labels_changed else _card_entry(card, world)
        self.cards = fresh

        words = lexicon_store.all_words(self.world_id)
        fresh_words: dict[str, Entry] = {}
        for word in words:
            old = self.words.get(word.id)
            fresh_words[word.id] = old if old is not None and old.source is word else _word_entry(word)
        self.words = fresh_words

        docs_key = key[3]
        if docs_key != self.docs_key:
            documents = doc_store.all_docs(self.world_id)
            self.docs = [entry for doc in documents for entry in _doc_entries(doc)]
            self.languages = {d.id: d.title for d in documents if d.kind == "language"}
            self.doc_titles = {d.id: d.title for d in documents}
            self.docs_key = docs_key
        if self.key is None or key[5] != self.key[5]:
            self.mapitems = _mapitem_entries(self.world_id)
        self.key = key

    def entries(self):
        yield from self.cards.values()
        yield from self.words.values()
        yield from self.docs
        yield from self.mapitems


def _labels(world: World) -> Any:
    return tuple((t.id, tuple((f.key, f.label, f.kind) for f in t.fields)) for t in world.card_types)


_indexes: dict[str, WorldIndex] = {}
_build_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def index_for(world_id: str) -> WorldIndex:
    """The world's index, brought up to date. Concurrent callers wait for one
    refresh rather than each doing their own."""
    with _guard:
        index = _indexes.setdefault(world_id, WorldIndex(world_id))
        lock = _build_locks.setdefault(world_id, threading.Lock())
    with lock:
        index.refresh()
    return index


def reset() -> None:
    with _guard:
        _indexes.clear()
        _build_locks.clear()


# --- querying ---

def parse(query: str) -> tuple[list[str], list[str]]:
    """(folded terms, folded #tags)."""
    terms, tags = [], []
    for raw in query.split():
        if raw.startswith("#") and len(raw) > 1:
            tags.append(textmatch.fold(raw[1:]))
        elif raw != "#":
            terms.append(textmatch.fold(raw))
    return terms, tags


def _tier(entry: Entry, terms: list[str], phrase: str) -> tuple[int, int | None]:
    """(tier, index of the field that earned it: -1 for the title, None for a
    body match, whose field is chosen only if the hit is shown)."""
    ftitle = entry.ftitle
    if ftitle == phrase:
        return EXACT, -1
    if ftitle.startswith(phrase):
        return PREFIX, -1
    if all(any(word.startswith(t) for word in entry.title_words) for t in terms):
        return WORD_PREFIX, -1
    title_sub = all(t in ftitle for t in terms)
    for tier, i in entry.ranked:  # aliases, then tags, then headings
        if tier > ALIAS and title_sub:
            return TITLE_SUB, -1
        folded = entry.fields[i][3]
        if all(term in folded for term in terms):
            return tier, i
    if title_sub:
        return TITLE_SUB, -1
    return BODY, None


def _body_field(entry: Entry, terms: list[str]) -> int:
    """The field holding the most terms (the first such), or -1."""
    best, most = -1, 0
    for i, (*_rest, folded) in enumerate(entry.fields):
        count = sum(term in folded for term in terms)
        if count > most:
            best, most = i, count
    return best


def search(world_id: str, query: str, kinds: list[str] | None = None, type_id: str = "", tag: str = "",
           folder: str = "", limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    index = index_for(world_id)
    world = index.world
    terms, tags = parse(query)
    if tag:
        tags.append(textmatch.fold(tag))
    if not terms and not tags:
        return {"hits": [], "total": 0}
    wanted = set(kinds or KINDS)
    if "note" in wanted:
        wanted.update(("frame", "checklist"))  # frames and checklists are found with the notes
    cards_only = bool(tags or type_id)
    type_names = {t.id: textmatch.fold(t.name) for t in world.card_types}
    language_names = {k: textmatch.fold(v) for k, v in index.languages.items()}
    phrase = " ".join(terms)

    found: list[tuple[int, str, Entry, int]] = []
    for entry in index.entries():
        if entry.kind not in wanted or (cards_only and entry.kind != "card"):
            continue
        if type_id and entry.type != type_id:
            continue
        if folder and entry.kind not in ("card", "doc"):
            continue
        if folder and entry.folder != folder:
            continue
        if tags and not all(t in entry.tags_f for t in tags):
            continue
        extra = type_names.get(entry.type, "") if entry.kind == "card" else language_names.get(entry.language, "") if entry.kind == "word" else ""
        if not all(t in entry.all_f or t in extra for t in terms):
            continue
        tier, where = _tier(entry, terms, phrase) if terms else (BODY, -1)
        if not terms:
            tier = TAG  # a tag filter alone
        found.append((tier, entry.updated, entry, where))

    # Chapters' text: their own index, never a card filter or a folder.
    if terms and "chapter" in wanted and not cards_only and not folder:
        for hit in manuscript_index.search(world_id, terms):
            tier = TITLE_SUB if hit.pop("tier") == "title" else BODY
            found.append((tier, hit.pop("updated"), None, hit))

    found.sort(key=lambda item: item[1], reverse=True)  # recency breaks ties
    found.sort(key=lambda item: item[0])
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    return {"hits": [_hit(index, world, entry, tier, where, terms) if entry is not None
                     else {**manuscript_index.finish(world_id, where, terms), "score": round(100 - tier * 10, 1), "tier": TIER_NAMES[tier]}
                     for tier, _, entry, where in found[:limit]],
            "total": len(found)}


def _hit(index: WorldIndex, world: World, entry: Entry, tier: int, where: int, terms: list[str]) -> dict[str, Any]:
    if where is None:
        where = _body_field(entry, terms)
    hit: dict[str, Any] = {
        "kind": entry.kind, "id": entry.id, "title": entry.title,
        "title_ranges": textmatch.all_ranges(entry.title, terms),
        "score": round(100 - tier * 10, 1), "tier": TIER_NAMES[tier],
        "field": "Title" if where < 0 else entry.fields[where][1],
        "snippet": None,
    }
    if where >= 0:
        _, label, text, _ = entry.fields[where]
        first = min((span for span in (textmatch.find(text, t) for t in terms) if span), default=None)
        if first:
            piece = textmatch.snippet(text, *first)
            piece["ranges"] = textmatch.all_ranges(piece["text"], terms)
            hit["snippet"] = piece
        elif text:
            hit["snippet"] = {"text": text[:textmatch.SNIPPET], "ranges": []}
    folders = {f.id: f.name for f in world.folders}
    if entry.kind == "card":
        card_type = world.card_type(entry.type)
        parts = [card_type.name if card_type else entry.type]
        if entry.folder in folders:
            parts.append(folders[entry.folder])
        hit.update(subtitle=" · ".join(parts), type=entry.type, tags=list(entry.source.tags))
    elif entry.kind == "word":
        parts = [index.languages.get(entry.language, "")]
        if entry.extra.get("part_of_speech"):
            parts.append(entry.extra["part_of_speech"])
        hit.update(subtitle=" · ".join(p for p in parts if p), language_id=entry.language)
    elif entry.kind == "event":
        hit.update(subtitle=index.doc_titles.get(entry.doc_id, "Timeline"), doc_id=entry.doc_id, card_id=entry.extra.get("card_id", ""))
    elif entry.kind == "scene":
        plan = index.doc_titles.get(entry.doc_id, "Story plan")
        where = plan if entry.extra["target"] == "chapter" else f"{plan} · {entry.extra['number']}"
        hit.update(subtitle=where, doc_id=entry.doc_id, target=entry.extra["target"])
    elif entry.kind == "note":
        hit.update(subtitle=f"Note on the canvas “{index.doc_titles.get(entry.doc_id, 'Canvas')}”", doc_id=entry.doc_id)
    elif entry.kind == "frame":
        hit.update(subtitle=f"Frame on the canvas “{index.doc_titles.get(entry.doc_id, 'Canvas')}”", doc_id=entry.doc_id)
    elif entry.kind == "checklist":
        hit.update(subtitle=f"Checklist on the canvas “{index.doc_titles.get(entry.doc_id, 'Canvas')}”", doc_id=entry.doc_id)
    elif entry.kind == "mapitem":
        hit.update(subtitle=f"{ITEM_LABELS[entry.extra['item_kind']]} on “{entry.extra['map_title']}”", doc_id=entry.doc_id,
                   layer_id=entry.extra["layer_id"], item_kind=entry.extra["item_kind"], x=entry.extra["x"], y=entry.extra["y"])
    else:
        parts = [DOC_LABELS.get(entry.doc_kind, entry.doc_kind)]
        if entry.folder in folders:
            parts.append(folders[entry.folder])
        hit.update(subtitle=" · ".join(parts), doc_kind=entry.doc_kind)
    return hit
