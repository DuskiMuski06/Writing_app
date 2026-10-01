"""Upgrade stored JSON from older shapes to the current one.

Plain dict-in, dict-out functions with no app imports, so the models can run them
on every load (an old file anywhere still reads correctly) and the migration can
run them once to rewrite the files on disk.

Card schema history:
  1  free-text `description`, no sections
  2  `description` becomes ordered `sections`; adds aliases, visible, properties,
     custom_properties, folder_id and revision
"""

import uuid
import zlib
from typing import Any

CARD_SCHEMA = 2

TONE_COUNT = 6
BUILTIN_TONES = {"character": 1, "place": 2, "item": 3, "faction": 6}

# A heading line is short and reads like a title rather than a sentence.
HEADING_MAX = 80
_SENTENCE_END = (".", "!", "?", ":", ";", ",", "…", '"', "'", "”", "’", ")")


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


def upgrade_card_type(data: Any) -> Any:
    """Schema 1 types: hex `color` becomes a palette `tone`, glyph icons become named icons."""
    if not isinstance(data, dict) or "color" not in data:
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
    if isinstance(types, list) and any(isinstance(t, dict) and "color" in t for t in types):
        data = dict(data)
        data["card_types"] = [upgrade_card_type(t) for t in types]
    return data


def card_needs_upgrade(data: Any) -> bool:
    return isinstance(data, dict) and data.get("schema_version", 1) < CARD_SCHEMA


def world_needs_upgrade(data: Any) -> bool:
    return isinstance(data, dict) and any(
        isinstance(t, dict) and "color" in t for t in data.get("card_types") or []
    )

