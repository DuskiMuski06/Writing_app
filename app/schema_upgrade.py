"""Upgrade stored JSON from older shapes to the current one.

Plain dict-in, dict-out functions with no app imports, so the models can run them
on every load (an old file anywhere still reads correctly) and the migration can
run them once to rewrite the files on disk.

Card schema history:
  1  free-text `description`, no sections
  2  `description` becomes ordered `sections`; adds aliases, visible, properties,
     custom_properties, folder_id and revision

World additions (no version number; detected by the missing key):
  relation_types  seeded with DEFAULT_RELATION_TYPES when a world has none yet.
                  An empty list is kept as it is: the user removed them all.
  calendar        DEFAULT_CALENDAR (one open-ended era, no months) when missing.
  style           "classic" when missing, so a world made before styles existed keeps
                  its look until the user picks another; new worlds get NEW_WORLD_STYLE.
"""

import copy

import uuid
import zlib
from typing import Any

CARD_SCHEMA = 2

TONE_COUNT = 6

# World styles (theme.css :root[data-style]). Classic is the original look.
STYLES = ("classic", "ember-tide", "mirage-dusk", "weathered-folio", "clearing", "firefly-hollow")
NEW_WORLD_STYLE = "ember-tide"
BUILTIN_TONES = {"character": 1, "place": 2, "item": 3, "faction": 6}

# A heading line is short and reads like a title rather than a sentence.
HEADING_MAX = 80
_SENTENCE_END = (".", "!", "?", ":", ";", ",", "…", '"', "'", "”", "’", ")")

# Ids match the relation text links already store ("located-in"). Reverse readings
# such as "child of" are inverses rather than types of their own, so "B child of A"
# and "A parent of B" are recognised as the same relationship.
DEFAULT_RELATION_TYPES = [
    {"id": "located-in", "label": "located in", "inverse": "contains", "symmetric": False},
    {"id": "member-of", "label": "member of", "inverse": "has member", "symmetric": False},
    {"id": "parent-of", "label": "parent of", "inverse": "child of", "symmetric": False},
    {"id": "sibling-of", "label": "sibling of", "inverse": "", "symmetric": True},
    {"id": "ally-of", "label": "ally of", "inverse": "", "symmetric": True},
    {"id": "enemy-of", "label": "enemy of", "inverse": "", "symmetric": True},
    {"id": "owns", "label": "owns", "inverse": "owned by", "symmetric": False},
    {"id": "created-by", "label": "created by", "inverse": "creator of", "symmetric": False},
    {"id": "related-to", "label": "related to", "inverse": "", "symmetric": True},
]


# A world's calendar starts as plain numbered years; GREGORIAN_CALENDAR is the
# preset offered on the calendar page. See app/world_calendar.py.
DEFAULT_CALENDAR = {
    "eras": [{"id": "year", "name": "Year", "short": "", "length": None, "counts": "up"}],
    "months": [],
}

GREGORIAN_CALENDAR = {
    "eras": [
        # Counting down: 1 BCE is the year right before 1 CE. The length only has
        # to be long enough to hold every BCE date the world needs.
        {"id": "bce", "name": "Before Common Era", "short": "BCE", "length": 10000, "counts": "down"},
        {"id": "ce", "name": "Common Era", "short": "CE", "length": None, "counts": "up"},
    ],
    "months": [
        {"name": name, "days": days}
        for name, days in [
            ("January", 31), ("February", 28), ("March", 31), ("April", 30), ("May", 31), ("June", 30),
            ("July", 31), ("August", 31), ("September", 30), ("October", 31), ("November", 30), ("December", 31),
        ]
    ],
}


def new_section_id() -> str:
    return uuid.uuid4().hex[:10]


def default_tone(type_id: str) -> int:
    tone = BUILTIN_TONES.get(type_id)
    if tone is None:
        # crc32 rather than hash(): Python salts str hashes per process.
        tone = zlib.crc32(type_id.encode()) % TONE_COUNT + 1
    return tone


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _is_heading(line: str) -> bool:
    return (
        0 < len(line) <= HEADING_MAX
        and line == line.strip()
        and not line.endswith(_SENTENCE_END)
    )


def _rebuild(sections: list[dict[str, str]]) -> str:
    return "\n\n".join(
        f"{s['heading']}\n{s['body']}" if s["heading"] else s["body"] for s in sections
    )


def split_sections(text: str) -> list[dict[str, str]]:
    """Turn free text into sections without changing a single character of it.

    Paragraphs (separated by blank lines) whose first line looks like a heading
    start a new section; other paragraphs stay in the section above them. The
    result is accepted only if joining it back reproduces the text exactly
    (apart from \\r\\n line endings); otherwise everything goes into one
    "Overview" section, so nothing can be lost either way.
    """
    text = normalize_newlines(text)
    if not text.strip():
        return []

    sections: list[dict[str, str]] = []
    for block in text.split("\n\n"):
        lines = block.split("\n")
        if len(lines) >= 2 and _is_heading(lines[0]) and lines[1].strip():
            sections.append({"id": new_section_id(), "heading": lines[0], "body": "\n".join(lines[1:])})
        elif sections:
            sections[-1]["body"] += "\n\n" + block
        else:
            sections.append({"id": new_section_id(), "heading": "", "body": block})

    found_headings = any(s["heading"] for s in sections)
    if found_headings and _rebuild(sections) == text:
        return sections
    return [{"id": new_section_id(), "heading": "Overview", "body": text}]


def _filled(value: Any) -> bool:
    return not (value is None or value == "" or value == [] or value is False)


def upgrade_card(data: Any) -> Any:
    if not isinstance(data, dict) or data.get("schema_version", 1) >= CARD_SCHEMA:
        return data
    data = dict(data)

    description = data.pop("description", "") or ""
    sections = list(data.get("sections") or [])
    if description.strip():
        sections.extend(split_sections(description))
    data["sections"] = sections

    fields = data.get("fields") or {}
    data.setdefault("properties", [key for key, value in fields.items() if _filled(value)])
    data.setdefault("aliases", [])
    data.setdefault("visible", True)
    data.setdefault("custom_properties", [])
    data.setdefault("folder_id", "")
    data.setdefault("revision", 0)
    data["schema_version"] = CARD_SCHEMA
    return data


# Schema 1 types used a punctuation glyph as their icon.
_GLYPH_ICONS = {"@": "user", "#": "map-pin", "*": "gem", "&": "shield"}


def is_schema1_type(data: Any) -> bool:
    # Schema 1 stored a hex `color` and no `tone`. Today's types always carry `tone`,
    # and may carry a custom `color` of their own.
    return isinstance(data, dict) and "color" in data and "tone" not in data


def upgrade_card_type(data: Any) -> Any:
    """Schema 1 types: hex `color` becomes a palette `tone`, glyph icons become named icons."""
    if not is_schema1_type(data):
        return data
    data = dict(data)
    data.pop("color")
    data.setdefault("tone", default_tone(str(data.get("id", ""))))
    data["icon"] = _GLYPH_ICONS.get(data.get("icon", ""), data.get("icon", ""))
    return data


def upgrade_world(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    types = data.get("card_types")
    if isinstance(types, list) and any(is_schema1_type(t) for t in types):
        data = dict(data)
        data["card_types"] = [upgrade_card_type(t) for t in types]
    if "relation_types" not in data:
        data = dict(data)
        data["relation_types"] = copy.deepcopy(DEFAULT_RELATION_TYPES)
    if "calendar" not in data:
        data = dict(data)
        data["calendar"] = copy.deepcopy(DEFAULT_CALENDAR)
    if "style" not in data:
        data = dict(data)
        data["style"] = "classic"
    return data


def card_needs_upgrade(data: Any) -> bool:
    return isinstance(data, dict) and data.get("schema_version", 1) < CARD_SCHEMA


def world_needs_upgrade(data: Any) -> bool:
    return isinstance(data, dict) and (
        "relation_types" not in data
        or "calendar" not in data
        or "style" not in data
        or any(is_schema1_type(t) for t in data.get("card_types") or [])
    )

