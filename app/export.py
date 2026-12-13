"""Export (B5): worlds as Markdown in a zip, one item as Markdown, and printable
pages. Read-only: nothing here writes to the data folder.

The zip holds a folder per world:

    <World>/README.md          what's inside, with a link to every file, and
                               anything that couldn't be exported
    <World>/Reference.md       the calendar, card types and relation types
    <World>/Cards/<folder>/<title>.md
    <World>/Plans/<folder>/<title>.md        outlines
    <World>/Timelines/<folder>/<title>.md    dated tables
    <World>/Canvases/<folder>/<title>.md     a canvas's notes, only if it has any
    <World>/Dictionaries/<folder>/<title>.md
    <World>/Maps/<folder>/<title>.md         a map's size, parent and pins (no picture)
    <World>/Manuscripts/<plan title>.md      each plan's written chapters, compiled
                                             (app/compile.py: titles, "* * *" breaks)
    <World>/images/<card>/<picture>

organised by the world's folders. Links between files are relative, so the
folder can be moved or opened in any Markdown reader; scenes, entries and words
carry anchors (<a id="…">) that links point at. Text is written exactly as it
was typed (Markdown readers may show characters like * or # as formatting).

Names are made safe for Windows: no characters it refuses, no device names
(CON, PRN, NUL, COM1…), no trailing dots or spaces, unique ignoring case, and
short, so that every path inside the zip stays under MAX_PATH characters (the
folder it's unzipped into may be deep, and Windows stops at 260). Every name is built here,
never taken from a path, so nothing can point outside the zip.

`include_hidden` (default on) keeps cards hidden from readers; off, they're left
out, and so is every reference to them (links, properties, scenes, entries).
"""

import html
import json
import posixpath
import re
import tempfile
import unicodedata
import zipfile
from urllib.parse import quote
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from app import canvases, cardrefs, cardtext, compile as compile_text
from app import maps as map_rules
from app import plans as plan_rules
from app import relations as relation_rules
from app import world_calendar
from app.lexicon import RELATION_TYPES as WORD_RELATIONS
from app.models import Card, Document, FieldKind, Word, World
from app.storage import atomic, cards as card_store, docs as doc_store, lexicon, paths, worlds

# Paths are kept short for Windows' 260-character limit, counting the folder the
# zip is unzipped into: the project folder is 67 characters deep, and Windows'
# Extract All adds a folder named after the zip (at most 50 here), which leaves
# 260 - 67 - 50 - 2 = 141 for a path inside the zip.
MAX_PATH = 130      # characters, for any path inside the zip
MAX_SEGMENT = 60    # characters, for a file or folder name
MAX_WORLD = 30      # characters, for a world's folder (and the zip's name)
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
EXPORTED_KINDS = ("plan", "timeline", "language", "map")
KIND_DIRS = {"card": "Cards", "plan": "Plans", "timeline": "Timelines", "language": "Dictionaries", "map": "Maps", "canvas": "Canvases"}
ROLE_NAMES = {"pov": "point of view", "place": "place", "cards": "present", "card_id": "card", "place_id": "place"}


class ExportError(Exception):
    status = 422


# --- names ---

def safe_name(text: Any, limit: int = MAX_SEGMENT, fallback: str = "Untitled") -> str:
    """A file or folder name Windows accepts, at most `limit` characters."""
    name = unicodedata.normalize("NFC", str(text or ""))
    name = " ".join(_BAD.sub(" ", name).split()).strip(" .")
    if len(name) > limit:
        name = name[:limit].rstrip(" .")
    if not name:
        name = fallback
    if name.split(".")[0].strip().upper() in RESERVED:
        name = f"_{name}"
    return name


class Names:
    """Unique, safe names in each folder of the zip (ignoring case, as Windows does)."""

    def __init__(self):
        self.taken: dict[str, set[str]] = defaultdict(set)

    def add(self, folder: str, wanted: Any, ext: str = "", limit: int = MAX_SEGMENT, fallback: str = "Untitled") -> str:
        room = MAX_PATH - len(folder) - 1 - len(ext) - 5  # " (99)"
        stem = safe_name(wanted, max(8, min(limit, room)), fallback)
        name, n = stem, 1
        while f"{name}{ext}".casefold() in self.taken[folder]:
            n += 1
            name = f"{stem} ({n})"
        self.taken[folder].add(f"{name}{ext}".casefold())
        return f"{folder}/{name}{ext}" if folder else f"{name}{ext}"


# --- Markdown pieces ---

def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _inline(text: Any) -> str:
    """Text inside a link or a heading: one line, brackets escaped."""
    return " ".join(_text(text).split()).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _cell(text: Any) -> str:
    return _text(text).replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def _quoted(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _anchor(prefix: str, item_id: str) -> str:
    return f"{prefix}-{re.sub(r'[^a-z0-9-]', '-', item_id.lower())}"


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(row) + " |" for row in rows]
    return out


# --- what's exported, and where ---

@dataclass
class Item:
    kind: str           # card, plan, timeline, language, map
    id: str
    title: str
    path: str           # inside the zip
    obj: Any


@dataclass
class WorldExport:
    world: World
    root: str
    include_hidden: bool
    single: bool = False   # one item on its own: links to others are plain names
    cards: dict[str, Card] = field(default_factory=dict)
    items: dict[tuple[str, str], Item] = field(default_factory=dict)
    words: dict[str, Word] = field(default_factory=dict)
    images: list[tuple[str, str, str]] = field(default_factory=list)   # (card id, file, zip path)
    image_paths: dict[tuple[str, str], str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    docs: list[Document] = field(default_factory=list)
    _incoming: dict[str, list] | None = None
    _appears: dict[str, list] | None = None

    def incoming(self) -> dict[str, list[tuple[Card, str, str]]]:
        """Card id → (source card, relation or field label, "link" or "field"), built
        once for the whole world."""
        if self._incoming is None:
            found: dict[str, list] = defaultdict(list)
            for source in self.cards.values():
                for link in source.links:
                    found[link.target_card_id].append((source, link.relation, "link"))
                for ref in cardrefs.world_references(self.world, source):
                    found[ref.target].append((source, ref.label, "field"))
            self._incoming = found
        return self._incoming

    def appearances(self) -> dict[str, list[tuple[Document, str, dict, str, list[str]]]]:
        """Card id → (document, "scene" or "entry", the scene or entry, its number, roles),
        built once for the whole world."""
        if self._appears is None:
            found: dict[str, list] = defaultdict(list)
            for doc in self.docs:
                if doc.kind == "plan":
                    for c_index, _, s_index, scene in plan_rules.scenes(doc.data):
                        roles: dict[str, list[str]] = defaultdict(list)
                        for role in ("pov", "place"):
                            if scene.get(role):
                                roles[scene[role]].append(ROLE_NAMES[role])
                        for card_id in scene.get("cards") or []:
                            roles[card_id].append("present")
                        for card_id, held in roles.items():
                            found[card_id].append((doc, "scene", scene, f"{c_index + 1}.{s_index + 1}", held))
                elif doc.kind == "timeline":
                    for entry in doc.data.get("entries", []):
                        roles = defaultdict(list)
                        for key in ("card_id", "place_id"):
                            if entry.get(key):
                                roles[entry[key]].append(ROLE_NAMES[key])
                        for card_id, held in roles.items():
                            found[card_id].append((doc, "entry", entry, "", held))
            self._appears = found
        return self._appears

    def path_of(self, kind: str, item_id: str) -> str | None:
        item = self.items.get((kind, item_id))
        return item.path if item else None

    def link(self, here: str, kind: str, item_id: str, text: str, anchor: str = "") -> str:
        """A relative link to an exported item, or the plain name when it isn't exported."""
        target = self.path_of(kind, item_id)
        if not target or self.single:
            return _inline(text)
        rel = posixpath.relpath(target, posixpath.dirname(here)) if target != here else ""
        return f"[{_inline(text)}](<{rel}{'#' + anchor if anchor else ''}>)"

    def card_title(self, card_id: str) -> str | None:
        card = self.cards.get(card_id)
        return card.title if card else None


def plan_world(world_id: str, include_hidden: bool, names: Names, root_name: str | None = None) -> WorldExport:
    """Read a world and lay out every file it exports."""
    world = worlds.get_world(world_id)
    root = names.add("", root_name or world.name, limit=MAX_WORLD, fallback="World")
    out = WorldExport(world=world, root=root, include_hidden=include_hidden)
    all_cards = card_store.all_cards(world_id)
    out.cards = {c.id: c for c in all_cards if include_hidden or c.visible}
    out.docs = [d for d in doc_store.all_docs(world_id) if d.kind in EXPORTED_KINDS]
    folder_names: dict[tuple[str, str], str] = {}
    folders = {f.id: f.name for f in world.folders}

    def folder_of(kind: str, folder_id: str) -> str:
        base = f"{root}/{KIND_DIRS[kind]}"
        if not folder_id or folder_id not in folders:
            return base
        key = (kind, folder_id)
        if key not in folder_names:
            folder_names[key] = names.add(base, folders[folder_id], fallback="Folder")
        return folder_names[key]

    for card in sorted(out.cards.values(), key=lambda c: (c.title.casefold(), c.id)):
        path = names.add(folder_of("card", card.folder_id), card.title, ".md")
        out.items[("card", card.id)] = Item("card", card.id, card.title, path, card)
    for doc in sorted(out.docs, key=lambda d: (d.title.casefold(), d.id)):
        path = names.add(folder_of(doc.kind, doc.folder_id), doc.title, ".md")
        out.items[(doc.kind, doc.id)] = Item(doc.kind, doc.id, doc.title, path, doc)
    # A canvas only if it has notes or checklists: without them it's a layout, which Markdown can't hold.
    with_notes = [d for d in doc_store.all_docs(world_id) if d.kind == "canvas" and (canvases.notes(d.data) or canvases.checklists(d.data))]
    for doc in sorted(with_notes, key=lambda d: (d.title.casefold(), d.id)):
        path = names.add(folder_of("canvas", doc.folder_id), doc.title, ".md")
        out.items[("canvas", doc.id)] = Item("canvas", doc.id, doc.title, path, doc)
    for word in lexicon.all_words(world_id):
        out.words[word.id] = word
    # Pictures: images/<card>/<name>, in the order the card lists them.
    image_root = f"{root}/images"
    for card in out.cards.values():
        if not card.images:
            continue
        folder = names.add(image_root, card.title)
        for image in card.images:
            ext = posixpath.splitext(image.file)[1].lower()
            wanted = posixpath.splitext(image.original_name)[0] if image.original_name else image.id
            target = names.add(folder, wanted, ext, fallback=image.id)
            out.images.append((card.id, image.file, target))
            out.image_paths[(card.id, image.id)] = target
    return out


# --- collecting what an item says, for Markdown and for print alike ---

def _field_text(ex: WorldExport, here: str, kind: FieldKind | None, value: Any, *, md: bool) -> str | None:
    """A property's value as text: for Markdown, ready for a table cell (a card as a
    link); None when it names a card that's left out."""
    if value in (None, "", []):
        return ""
    if kind is FieldKind.CARD_REF:
        title = ex.card_title(value)
        if title is None:
            return None
        return ex.link(here, "card", value, title).replace("|", "\\|") if md else title
    if kind is FieldKind.CARD_REFS:
        shown = []
        for target in cardrefs.ids(kind, value):
            title = ex.card_title(target)
            if title is not None:
                shown.append(ex.link(here, "card", target, title).replace("|", "\\|") if md else title)
        return ", ".join(shown)
    if kind is FieldKind.WORLD_DATE and isinstance(value, dict):
        text = world_calendar.format_date(ex.world.calendar, value)
    elif isinstance(value, bool):
        text = "Yes" if value else "No"
    elif isinstance(value, list):
        text = ", ".join(_text(v) for v in value)
    else:
        text = _text(value)
    return _cell(text) if md else text


def _reading(world: World, relation: str) -> str:
    rtype, backwards = relation_rules.resolve(world, relation)
    if backwards and rtype.inverse:
        return rtype.inverse
    return rtype.label


def _incoming_reading(world: World, relation: str) -> str:
    """How a link reads from the card it points at."""
    rtype, backwards = relation_rules.resolve(world, relation)
    if rtype.symmetric:
        return rtype.label
    if backwards:
        return rtype.label
    return rtype.inverse or f"{rtype.label} (from)"


def card_parts(ex: WorldExport, card: Card, here: str, *, md: bool) -> dict[str, Any]:
    world = ex.world
    card_type = world.card_type(card.type)
    labels = {f.key: f for f in card_type.fields} if card_type else {}
    fields = []
    order = [k for k in card.properties if k in card.fields] + [k for k in card.fields if k not in card.properties]
    for key in order:
        definition = labels.get(key)
        value = _field_text(ex, here, definition.kind if definition else None, card.fields.get(key), md=md)
        if value:
            fields.append((definition.label if definition else key, value))
    for prop in card.custom_properties:
        value = _field_text(ex, here, prop.kind, prop.value, md=md)
        if value:
            fields.append((prop.label or "Property", value))
    links = []
    for link in card.links:
        title = ex.card_title(link.target_card_id)
        if title is not None:
            links.append((_reading(world, link.relation), ex.link(here, "card", link.target_card_id, title) if md else title))
    linked_from = []
    for source, relation, origin in ex.incoming().get(card.id, []):
        if source.id == card.id:
            continue
        name = ex.link(here, "card", source.id, source.title) if md else source.title
        linked_from.append((name, _incoming_reading(world, relation) if origin == "link" else relation))
    appears = []
    for doc, sort, item, number, roles in ex.appearances().get(card.id, []):
        if sort == "scene":
            label = f"{number} “{item.get('title') or 'Untitled scene'}”"
            target = ex.link(here, "plan", doc.id, doc.title, _anchor("s", item["id"])) if md else doc.title
        else:
            when = world_calendar.format_date(world.calendar, item.get("start")) if item.get("start") else "undated"
            label = f"{when} “{item.get('title') or 'Untitled entry'}”"
            target = ex.link(here, "timeline", doc.id, doc.title, _anchor("e", item["id"])) if md else doc.title
        appears.append((target, f"{label} ({', '.join(roles)})"))
    pictures = []
    for image in card.images:
        target = ex.image_paths.get((card.id, image.id))
        pictures.append((image, posixpath.relpath(target, posixpath.dirname(here)) if target else None))
    if card.hero_image:
        pictures.sort(key=lambda p: p[0].id != card.hero_image)
    return {"type": card_type.name if card_type else card.type, "fields": fields, "links": links,
            "linked_from": linked_from, "appears": appears, "pictures": pictures}


def _caption_line(image: Any) -> list[str]:
    """A picture's caption as a line of its own under it: alt text alone isn't shown."""
    if not image.caption:
        return []
    return ["*" + _inline(image.caption).replace("*", "\\*") + "*", ""]


def card_markdown(ex: WorldExport, card: Card, here: str) -> str:
    parts = card_parts(ex, card, here, md=True)
    lines = ["---", f"id: {_quoted(card.id)}", f"type: {_quoted(parts['type'])}",
             f"tags: {_quoted(card.tags)}", f"aliases: {_quoted(card.aliases)}"]
    if not card.visible:
        lines.append("hidden_from_readers: true")
    lines += ["---", "", f"# {_inline(card.title)}", ""]
    pictures = parts["pictures"]
    if pictures and not ex.single and pictures[0][1]:
        image, rel = pictures[0]
        lines += [f"![{_inline(image.caption or card.title)}](<{rel}>)", ""] + _caption_line(image)
    if parts["fields"]:
        lines += _table(["Property", "Value"], [[_cell(label), value] for label, value in parts["fields"]]) + [""]
    for index, block in enumerate(card.blocks()):
        if block.title:
            lines += [f"## {_inline(block.title)}", ""]
        elif index:
            lines += ["---", ""]
        if block.kind == "media" and not ex.single:
            # A media block's pictures where it is, each with its caption under it.
            for image in (block.data or {}).get("images") or []:
                target = ex.image_paths.get((card.id, image.get("image_id", "")))
                caption = image.get("caption") or ""
                if target:
                    lines += [f"![{_inline(caption or card.title)}](<{posixpath.relpath(target, posixpath.dirname(here))}>)", ""]
                    if caption:
                        lines += ["*" + _inline(caption).replace("*", "\\*") + "*", ""]
                elif caption:
                    lines += [caption, ""]
            continue
        for part in cardtext.block_parts(block):
            if part.text and not part.heading:
                lines += [part.text, ""]
    if parts["links"]:
        lines += ["## Links", ""] + [f"- {reading} {target}" for reading, target in parts["links"]] + [""]
    if parts["linked_from"]:
        lines += ["## Linked from", ""] + [f"- {source}: {reading}" for source, reading in parts["linked_from"]] + [""]
    if parts["appears"]:
        lines += ["## Appears in", ""] + [f"- {target}: {where}" for target, where in parts["appears"]] + [""]
    rest = pictures[1:] if pictures and not ex.single and pictures[0][1] else pictures
    if rest:
        lines += ["## Pictures", ""]
        for image, rel in rest:
            if rel and not ex.single:
                lines += [f"![{_inline(image.caption or image.original_name or card.title)}](<{rel}>)", ""] + _caption_line(image)
            else:
                lines += [f"- {_inline(image.caption or image.original_name or image.file)} (picture not included)", ""]
    return "\n".join(lines).rstrip() + "\n"


def canvas_markdown(ex: WorldExport, doc: Document, here: str) -> str:
    """A canvas's notes, as typed, in reading order, and the cards on it. Positions
    aren't written: only the order they give. A card hidden and left out isn't
    listed; a note's text is never changed, as with all other text."""
    lines = [f"# {_inline(doc.title)}", "", "A canvas: its notes from top to bottom, then left to right.", ""]
    written = canvases.notes(doc.data)
    if written or not canvases.checklists(doc.data):
        lines += [f"## Notes ({len(written)})", ""]
    for index, note in enumerate(written):
        if index:
            lines += ["---", ""]
        lines += [note["text"].strip("\n"), ""]
    lists = canvases.checklists(doc.data)  # §25, P5: each with its lines ticked or not
    if lists:
        lines += [f"## Checklists ({len(lists)})", ""]
        for item in lists:
            lines += [f"### {_inline(item.get('title', '').strip() or 'Untitled checklist')}", ""]
            lines += [f"- [{'x' if line.get('done') else ' '}] {_inline(line.get('text', ''))}" for line in item.get("lines", []) if line.get("text", "").strip()] + [""]
    cards = [ex.cards[i["card_id"]] for i in doc.data.get("items", []) if i.get("card_id") in ex.cards]
    if cards:
        lines += [f"## Cards on it ({len(cards)})", ""]
        lines += [f"- {ex.link(here, 'card', c.id, c.title)}" for c in sorted(cards, key=lambda c: (c.title.casefold(), c.id))] + [""]
    return "\n".join(lines).rstrip() + "\n"


def map_markdown(ex: WorldExport, doc: Document, here: str) -> str:
    """A map's size, its scale and parent, and the pins, regions, paths and labels
    of each overlay layer with what they lead to; stamps are only counted. The
    picture isn't part of this."""
    lines = [f"# {_inline(doc.title)}", "", f"Size: {doc.data.get('width')} x {doc.data.get('height')} cells", ""]
    scale = doc.data.get("scale")
    if scale:
        lines += [f"Scale: {_number(scale['cells'])} cells = {_number(scale['distance'])} {_inline(scale['unit'])}", ""]
    parent = ex.items.get(("map", doc.data.get("parent_map_id") or ""))   # a parent that's gone reads as none
    if parent:
        lines += [f"Parent map: {ex.link(here, 'map', parent.id, parent.title)}", ""]
    overlays = map_rules.clean_overlays(atomic.read_json(paths.map_overlays_file(ex.world.id, doc.id)) or {})

    def leads_to(item: dict) -> str:
        card = ex.cards.get(item.get("card_id", ""))
        target = ex.items.get(("map", item.get("map_id", "")))
        if card:
            return ex.link(here, "card", card.id, card.title)
        if target:
            return ex.link(here, "map", target.id, target.title)
        return "(not linked)"

    def named(item: dict) -> str:
        what = leads_to(item)
        name = item.get("name")
        return f"{_inline(name)}: {what}" if name and what != "(not linked)" else _inline(name) if name else what

    for layer in overlays["layers"]:
        name = _inline(layer["name"] or layer["id"])
        if layer["pins"]:
            lines += [f"## Pins: {name}", ""]
            for pin in layer["pins"]:
                lines.append(f"- {leads_to(pin)} ({round(pin['x'])}, {round(pin['y'])})")
            lines.append("")
        if layer["regions"]:
            lines += [f"## Regions: {name}", ""]
            lines += [f"- {named(r)} ({len(r['points'])} corners)" for r in layer["regions"]]
            lines.append("")
        if layer["paths"]:
            lines += [f"## Paths: {name}", ""]
            lines += [f"- {named(p)} ({len(p['points'])} points)" for p in layer["paths"]]
            lines.append("")
        if layer["labels"]:
            lines += [f"## Labels: {name}", ""]
            lines += [f"- {_inline(label['text'])} ({round(label['x'])}, {round(label['y'])})" for label in layer["labels"]]
            lines.append("")
    lines += [f"Stamps: {len(overlays['stamps'])}", ""]
    territories = doc.data.get("territories", [])
    if territories:
        lines += ["## Territories", ""]
        for territory in territories:
            card = ex.cards.get(territory.get("card_id", ""))
            what = ex.link(here, "card", card.id, card.title) if card else "(not linked)"
            lines.append(f"- {territory['id']}: {what}")
        lines.append("")
    keyframes = map_rules.keyframe_order(doc.data.get("keyframes", []),
                                         lambda date: world_calendar.position(ex.world.calendar, date))
    if keyframes:
        lines += ["## Keyframes", "", "Dates at which the territories change.", ""]
        lines += [f"- {_inline(world_calendar.format_date(ex.world.calendar, k['date']))}" for k in keyframes] + [""]
    return "\n".join(lines).rstrip() + "\n"


def _number(value: Any) -> str:
    """A number as a person writes it: 10 rather than 10.0."""
    return f"{value:g}"


def _when(world: World, start: Any, end: Any) -> str:
    if not start and not end:
        return ""
    text = world_calendar.format_date(world.calendar, start) if start else "?"
    return f"{text} – {world_calendar.format_date(world.calendar, end)}" if end else text


def plan_parts(ex: WorldExport, doc: Document, here: str, *, md: bool) -> list[dict[str, Any]]:
    chapters = []

    def name(card_id: str) -> str | None:
        title = ex.card_title(card_id)
        if title is None:
            return None
        return ex.link(here, "card", card_id, title) if md else title

    for c_index, chapter in enumerate(doc.data.get("chapters", [])):
        scenes = []
        for s_index, scene in enumerate(chapter.get("scenes", [])):
            present = [n for n in (name(c) for c in scene.get("cards") or []) if n]
            scenes.append({
                "id": scene["id"], "number": f"{c_index + 1}.{s_index + 1}", "title": scene.get("title") or "Untitled scene",
                "status": scene.get("status", ""), "when": _when(ex.world, scene.get("start"), scene.get("end")),
                "pov": name(scene["pov"]) if scene.get("pov") else None, "place": name(scene["place"]) if scene.get("place") else None,
                "present": present, "note": scene.get("note", ""),
            })
        chapters.append({"label": plan_rules.chapter_label(chapter, c_index), "note": chapter.get("note", ""), "scenes": scenes})
    return chapters


def plan_markdown(ex: WorldExport, doc: Document, here: str) -> str:
    lines = [f"# {_inline(doc.title)}", ""]
    chapters = plan_parts(ex, doc, here, md=True)
    if not chapters:
        lines.append("No chapters yet.")
    for chapter in chapters:
        lines += [f"## {_inline(chapter['label'])}", ""]
        if chapter["note"]:
            lines += [chapter["note"], ""]
        for scene in chapter["scenes"]:
            lines += [f"### <a id=\"{_anchor('s', scene['id'])}\"></a>{scene['number']} {_inline(scene['title'])}", ""]
            facts = [("Status", scene["status"]), ("When", scene["when"]), ("Point of view", scene["pov"]),
                     ("Place", scene["place"]), ("Cards present", ", ".join(scene["present"]))]
            lines += [f"- {label}: {value}" for label, value in facts if value]
            lines.append("")
            if scene["note"]:
                lines += [scene["note"], ""]
    return "\n".join(lines).rstrip() + "\n"


def timeline_rows(ex: WorldExport, doc: Document, here: str, *, md: bool) -> tuple[list[dict], list[dict], bool]:
    """(placed entries in order, undated ones, whether it's a sequence)."""
    sequence = doc.data.get("mode") == "sequence"
    rows = []
    for index, entry in enumerate(doc.data.get("entries", [])):
        def name(card_id):
            title = ex.card_title(card_id) if card_id else None
            return (ex.link(here, "card", card_id, title) if md else title) if title else ""
        rows.append({
            "id": entry["id"], "index": index, "title": entry.get("title") or "Untitled entry",
            "start": world_calendar.format_date(ex.world.calendar, entry.get("start")) if entry.get("start") else "",
            "end": world_calendar.format_date(ex.world.calendar, entry.get("end")) if entry.get("end") else "",
            "card": name(entry.get("card_id")), "place": name(entry.get("place_id")), "note": entry.get("note", ""),
            "at": world_calendar.position(ex.world.calendar, entry.get("start")) if entry.get("start") else None,
        })
    if sequence:
        return rows, [], True
    placed = sorted((r for r in rows if r["at"] is not None), key=lambda r: (r["at"], r["index"]))
    return placed, [r for r in rows if r["at"] is None], False


def timeline_markdown(ex: WorldExport, doc: Document, here: str) -> str:
    placed, undated, sequence = timeline_rows(ex, doc, here, md=True)
    lines = [f"# {_inline(doc.title)}", ""]

    def table(rows, first):
        return _table([first, "Until", "Entry", "Card", "Place", "Note"], [[
            (f"<a id=\"{_anchor('e', r['id'])}\"></a>" + (str(r["index"] + 1) if first == "Step" else _cell(r["start"] or "—"))),
            _cell(r["end"]), _cell(r["title"]), r["card"].replace("|", "\\|"), r["place"].replace("|", "\\|"), _cell(r["note"]),
        ] for r in rows])

    if not placed and not undated:
        lines.append("No entries yet.")
    if placed:
        lines += table(placed, "Step" if sequence else "Date") + [""]
    if undated:
        lines += ["## Undated", ""] + table(undated, "Date") + [""]
    return "\n".join(lines).rstrip() + "\n"


def dictionary_parts(ex: WorldExport, doc: Document, here: str, *, md: bool) -> list[dict[str, Any]]:
    words = sorted((w for w in ex.words.values() if w.language_id == doc.id), key=lambda w: (w.spelling.casefold(), w.id))
    out = []
    for word in words:
        links = []
        for relation in word.relations:
            target = ex.words.get(relation.target_word_id)
            if not target:
                continue
            label = WORD_RELATIONS.get(relation.type, {}).get("label", relation.type.replace("_", " "))
            if md:
                text = ex.link(here, "language", target.language_id, target.spelling, _anchor("w", target.id))
            else:
                text = target.spelling
            links.append((label, text))
        out.append({"id": word.id, "spelling": word.spelling, "pronunciation": word.pronunciation,
                    "pos": word.part_of_speech, "senses": [s.model_dump() for s in word.senses],
                    "sections": [s.model_dump() for s in word.sections], "links": links})
    return out


def dictionary_markdown(ex: WorldExport, doc: Document, here: str) -> str:
    lines = [f"# {_inline(doc.title)}", ""]
    words = dictionary_parts(ex, doc, here, md=True)
    if not words:
        lines.append("No words yet.")
    for word in words:
        lines += [f"## <a id=\"{_anchor('w', word['id'])}\"></a>{_inline(word['spelling'])}", ""]
        facts = " · ".join(x for x in (f"/{word['pronunciation']}/" if word["pronunciation"] else "", word["pos"]) if x)
        if facts:
            lines += [facts, ""]
        for n, sense in enumerate(word["senses"], 1):
            lines.append(f"{n}. {sense['definition']}".rstrip())
            if sense.get("example"):
                lines.append(f"   Example: {sense['example']}")
            for k, sub in enumerate(sense.get("subsenses") or [], 1):
                lines.append(f"   {n}.{k} {sub.get('definition', '')}".rstrip())
                if sub.get("example"):
                    lines.append(f"      Example: {sub['example']}")
        if word["senses"]:
            lines.append("")
        for section in word["sections"]:
            if section.get("heading"):
                lines += [f"### {_inline(section['heading'])}", ""]
            if section.get("body"):
                lines += [section["body"], ""]
        if word["links"]:
            lines += [f"- {label}: {text}" for label, text in word["links"]] + [""]
    return "\n".join(lines).rstrip() + "\n"


def reference_markdown(ex: WorldExport) -> str:
    world = ex.world
    lines = [f"# {_inline(world.name)}: reference", "", "## Calendar", ""]
    if world.calendar.eras:
        lines += _table(["Era", "Short", "Years", "Counts"], [[_cell(e.name), _cell(e.short), str(e.length or "runs on"), e.counts]
                                                             for e in world.calendar.eras]) + [""]
    if world.calendar.months:
        lines += _table(["Month", "Days"], [[_cell(m.name), str(m.days)] for m in world.calendar.months]) + [""]
    if not world.calendar.eras and not world.calendar.months:
        lines += ["No calendar set.", ""]
    lines += ["## Card types", ""]
    for card_type in world.card_types:
        lines += [f"### {_inline(card_type.name)}", ""]
        if card_type.description:
            lines += [card_type.description, ""]
        if card_type.fields:
            lines += _table(["Property", "Kind", "Options"], [[_cell(f.label), f.kind.value, _cell(", ".join(f.options))]
                                                             for f in card_type.fields]) + [""]
    if world.relation_types:
        lines += ["## Relation types", ""] + _table(["Relation", "Read backwards", "Both ways"], [
            [_cell(r.label), _cell(r.inverse), "yes" if r.symmetric else ""] for r in world.relation_types]) + [""]
    return "\n".join(lines).rstrip() + "\n"


def readme_markdown(ex: WorldExport, when: str, files: list[Item], manuscripts: list[tuple[str, str]] = ()) -> str:
    here = f"{ex.root}/README.md"
    lines = [f"# {_inline(ex.world.name)}", ""]
    if ex.world.description:
        lines += [ex.world.description, ""]
    lines += [f"Exported from Worldbuilder on {when}. Cards hidden from readers: "
              f"{'included' if ex.include_hidden else 'left out, with every reference to them'}. "
              "A canvas is exported only if it has notes or checklists, as text; its frames, connectors, status labels and drawings aren't exported.", ""]
    lines += ["- [Reference: calendar, card types, relation types](<Reference.md>)", ""]
    for kind, heading in (("card", "Cards"), ("plan", "Plans"), ("timeline", "Timelines"), ("canvas", "Canvases"), ("language", "Dictionaries"), ("map", "Maps")):
        listed = [i for i in files if i.kind == kind]
        if listed:
            lines += [f"## {heading} ({len(listed)})", ""] + [f"- {ex.link(here, kind, i.id, i.title)}" for i in listed] + [""]
    if manuscripts:
        lines += [f"## Manuscripts ({len(manuscripts)})", ""]
        lines += [f"- [{_inline(title)}](<{posixpath.relpath(path, posixpath.dirname(here))}>)" for title, path in manuscripts] + [""]
    if ex.problems:
        lines += ["## Not exported", ""] + [f"- {p}" for p in ex.problems] + [""]
    return "\n".join(lines).rstrip() + "\n"


def render(ex: WorldExport, item: Item) -> str:
    if item.kind == "card":
        return card_markdown(ex, item.obj, item.path)
    if item.kind == "plan":
        return plan_markdown(ex, item.obj, item.path)
    if item.kind == "timeline":
        return timeline_markdown(ex, item.obj, item.path)
    if item.kind == "canvas":
        return canvas_markdown(ex, item.obj, item.path)
    if item.kind == "map":
        return map_markdown(ex, item.obj, item.path)
    return dictionary_markdown(ex, item.obj, item.path)


# --- the zip ---

def world_zip(world_ids: list[str], include_hidden: bool = True) -> tuple[Any, list[str], str]:
    """A zip of the worlds, in a temp file outside the data folder (spooled in
    memory while small). Returns (file, problems, suggested name)."""
    if not world_ids:
        raise ExportError("Choose at least one world.")
    names = Names()
    exports = [plan_world(w, include_hidden, names) for w in dict.fromkeys(world_ids)]
    when = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    out = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
    problems: list[str] = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for ex in exports:
            files = list(ex.items.values())
            for item in files:
                try:
                    _put(archive, item.path, render(ex, item))
                except Exception as error:  # noqa: BLE001 - named in README, never silent
                    ex.problems.append(f"{item.kind} “{item.title}”: {error}")
            # Each plan's manuscript, compiled (M5): its written chapters in order.
            manuscripts: list[tuple[str, str]] = []
            for item in files:
                if item.kind != "plan":
                    continue
                try:
                    folder = f"{ex.root}/Manuscripts"

                    def picture(card_id: str, image_id: str, folder: str = folder) -> str | None:
                        target = ex.image_paths.get((card_id, image_id))
                        return posixpath.relpath(target, folder) if target else None
                    text = compile_text.markdown_for(ex.world.id, item.obj, compile_text.options(), picture)
                    chosen = compile_text.ornament_of(ex.world.id, item.obj)
                    if (item.obj.data or {}).get("ornament") and text is not None and not (chosen and picture(chosen["card_id"], chosen["image_id"])):
                        ex.problems.append(f"the scene-break ornament of “{item.title}”: its picture isn't in this export, so the text marker is used")
                    if text is None:
                        continue
                    path = names.add(f"{ex.root}/Manuscripts", item.title, ".md")
                    _put(archive, path, text)
                    manuscripts.append((item.title, path))
                except Exception as error:  # noqa: BLE001 - named in README, never silent
                    ex.problems.append(f"the manuscript of “{item.title}”: {error}")
            for card_id, file, target in ex.images:
                try:
                    data = atomic.read_bytes(paths.image_file(ex.world.id, card_id, file))
                except (OSError, paths.InvalidId) as error:
                    ex.problems.append(f"the picture {file} of “{ex.cards[card_id].title}” couldn't be read ({error})")
                    continue
                _put_bytes(archive, target, data)
            _put(archive, f"{ex.root}/Reference.md", reference_markdown(ex))
            _put(archive, f"{ex.root}/README.md", readme_markdown(ex, when, files, manuscripts))
            problems += [f"{ex.world.name}: {p}" for p in ex.problems]
    out.seek(0)
    name = (exports[0].root if len(exports) == 1 else "Worlds") + f" Markdown {datetime.now():%Y-%m-%d}.zip"  # at most 50 before .zip
    return out, problems, name


def _check_name(name: str) -> None:
    parts = name.split("/")
    if (name.startswith("/") or "\\" in name or ":" in name or len(name) > MAX_PATH
            or any(p in ("", ".", "..") for p in parts)):
        raise ExportError(f"Refused a path that isn't safe: {name!r}")


def _put(archive: zipfile.ZipFile, name: str, text: str) -> None:
    _put_bytes(archive, name, text.encode("utf-8"))


def _put_bytes(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    _check_name(name)
    archive.writestr(name, data)


# --- one item ---

def item_markdown(world_id: str, kind: str, item_id: str) -> tuple[str, str]:
    """(file name, Markdown) for one card, plan or language; links to other items
    are their plain names, and pictures aren't included."""
    if kind not in ("card", "plan", "language", "timeline"):
        raise ExportError("Only cards, plans, timelines and languages are exported on their own.")
    names = Names()
    ex = plan_world(world_id, True, names)
    ex.single = True
    item = ex.items.get((kind, item_id))
    if item is None:
        from app.storage.worlds import NotFound
        raise NotFound(f"{kind} {item_id!r} not found")
    return f"{safe_name(item.title)}.md", render(ex, item)


# --- printable pages ---

def _e(text: Any) -> str:
    return html.escape(_text(text), quote=True)


def _para(text: Any, cls: str = "pr-text") -> str:
    return f'<div class="{cls}">{_e(text)}</div>' if text else ""


def _print_figure(world: World, card: Card, image: Any) -> str:
    """A picture on a printed card: the original, with its caption under it, or its
    name in words when the file is gone."""
    if not paths.image_file(world.id, card.id, image.file).is_file():
        return f'<p class="pr-note">{_e(image.caption or image.original_name or image.file)} (picture not available)</p>'
    url = f"/worlds/{quote(world.id)}/cards/{quote(card.id)}/images/{quote(image.id)}"
    size = f' width="{image.width}" height="{image.height}"' if image.width and image.height else ""
    alt = image.caption or image.original_name or card.title
    caption = f"<figcaption>{_e(image.caption)}</figcaption>" if image.caption else ""
    return f'<figure class="pr-figure"><img src="{_e(url)}" alt="{_e(alt)}"{size}>{caption}</figure>'


def print_page(world_id: str, kind: str, item_id: str) -> tuple[World, str, str]:
    """(world, title, body HTML) for printing a card, plan (outline), timeline (as a
    list) or dictionary. Every value is escaped here; nothing is taken as HTML."""
    names = Names()
    ex = plan_world(world_id, True, names)
    ex.single = True
    item = ex.items.get((kind, item_id))
    if item is None or kind == "canvas":  # a canvas is only in the zip
        from app.storage.worlds import NotFound
        raise NotFound(f"{kind} {item_id!r} not found")
    world = ex.world
    out: list[str] = [f'<header class="pr-head"><p class="pr-world">{_e(world.name)}</p><h1>{_e(item.title)}</h1></header>']
    if kind == "card":
        card = item.obj
        parts = card_parts(ex, card, item.path, md=False)
        out.append(f'<p class="pr-meta">{_e(parts["type"])}'
                   + (f' · {_e(", ".join(card.tags))}' if card.tags else "")
                   + (f' · also {_e(", ".join(card.aliases))}' if card.aliases else "") + "</p>")
        # As in the Markdown: the main picture under the title, any others at the end.
        figures = [_print_figure(world, card, image) for image, _ in parts["pictures"]]
        out += figures[:1]
        if parts["fields"]:
            out.append('<table class="pr-table"><tbody>' + "".join(
                f'<tr><th scope="row">{_e(label)}</th><td>{_e(value)}</td></tr>' for label, value in parts["fields"]) + "</tbody></table>")
        for block in card.blocks():
            out.append('<section class="pr-section">' + (f"<h2>{_e(block.title)}</h2>" if block.title else "")
                       + "".join(_para(p.text) for p in cardtext.block_parts(block) if not p.heading) + "</section>")
        for heading, rows in (("Links", [f"{_e(r)} {_e(t)}" for r, t in parts["links"]]),
                              ("Linked from", [f"{_e(s)}: {_e(r)}" for s, r in parts["linked_from"]]),
                              ("Appears in", [f"{_e(t)}: {_e(w)}" for t, w in parts["appears"]])):
            if rows:
                out.append(f'<section class="pr-section"><h2>{heading}</h2><ul>' + "".join(f"<li>{r}</li>" for r in rows) + "</ul></section>")
        if figures[1:]:
            out.append('<section class="pr-section"><h2>Pictures</h2>' + "".join(figures[1:]) + "</section>")
    elif kind == "plan":
        for chapter in plan_parts(ex, item.obj, item.path, md=False):
            out.append(f'<section class="pr-chapter"><h2>{_e(chapter["label"])}</h2>' + _para(chapter["note"]))
            for scene in chapter["scenes"]:
                facts = [("Status", scene["status"]), ("When", scene["when"]), ("Point of view", scene["pov"]),
                         ("Place", scene["place"]), ("Cards present", ", ".join(scene["present"]))]
                out.append(f'<article class="pr-scene"><h3>{_e(scene["number"])} {_e(scene["title"])}</h3>'
                           + ('<dl class="pr-facts">' + "".join(f"<dt>{_e(k)}</dt><dd>{_e(v)}</dd>" for k, v in facts if v) + "</dl>")
                           + _para(scene["note"]) + "</article>")
            out.append("</section>")
    elif kind == "timeline":
        placed, undated, sequence = timeline_rows(ex, item.obj, item.path, md=False)

        def table(rows, first, caption=""):
            # Columns empty for every entry are left out, so the rest have room.
            columns = [("Until", "end"), ("Card", "card"), ("Place", "place"), ("Note", "note")]
            columns = [(head, key) for head, key in columns if any(r[key] for r in rows)]
            return (f'<table class="pr-table pr-list">{f"<caption>{_e(caption)}</caption>" if caption else ""}<thead><tr>'
                    + "".join(f'<th scope="col">{h}</th>' for h in (first, "Entry", *(head for head, _ in columns)))
                    + "</tr></thead><tbody>" + "".join(
                        f'<tr><td class="pr-date">{_e(r["index"] + 1 if first == "Step" else r["start"] or "—")}</td>'
                        f'<th scope="row">{_e(r["title"])}</th>'
                        + "".join(f'<td class="{"pr-note" if key == "note" else "pr-date" if key == "end" else ""}">{_e(r[key])}</td>'
                                  for _, key in columns) + "</tr>" for r in rows) + "</tbody></table>")
        if placed:
            out.append(table(placed, "Step" if sequence else "Date"))
        if undated:
            out.append(table(undated, "Date", "Undated"))
        if not placed and not undated:
            out.append('<p class="pr-meta">No entries yet.</p>')
    else:
        for word in dictionary_parts(ex, item.obj, item.path, md=False):
            facts = " · ".join(x for x in (f"/{word['pronunciation']}/" if word["pronunciation"] else "", word["pos"]) if x)
            body = [f'<article class="pr-word"><h2>{_e(word["spelling"])}</h2>', f'<p class="pr-meta">{_e(facts)}</p>' if facts else ""]
            if word["senses"]:
                body.append("<ol>" + "".join(
                    f"<li>{_e(s['definition'])}" + (f'<div class="pr-example">{_e(s["example"])}</div>' if s.get("example") else "")
                    + ("<ol>" + "".join(f"<li>{_e(sub.get('definition', ''))}"
                                        + (f'<div class="pr-example">{_e(sub["example"])}</div>' if sub.get("example") else "") + "</li>"
                                        for sub in s.get("subsenses") or []) + "</ol>" if s.get("subsenses") else "")
                    + "</li>" for s in word["senses"]) + "</ol>")
            for section in word["sections"]:
                body.append((f"<h3>{_e(section.get('heading'))}</h3>" if section.get("heading") else "") + _para(section.get("body")))
            if word["links"]:
                body.append('<p class="pr-meta">' + "; ".join(f"{_e(l)}: {_e(t)}" for l, t in word["links"]) + "</p>")
            body.append("</article>")
            out.append("".join(body))
    return world, item.title, "\n".join(out)


def items_of(world_id: str) -> Iterable[tuple[str, str]]:
    """(kind, id) of everything a world's export holds, for tests and the dialog."""
    ex = plan_world(world_id, True, Names())
    return list(ex.items.keys())
