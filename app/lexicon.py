"""The dictionary's rules that don't touch disk: scripts, letter-map defaults,
relation types, spelling normalisation, summaries and the "Paste a list" parser.

A language is a saved document (doc_kinds.LanguageData); its words are separate
files (storage/lexicon.py). Nothing here ever invents words or text: defaults are
structural only (a-z onto glyph slots, a-z onto themselves for fonts).
"""

import unicodedata
from typing import Any

from app.models import Word, new_id

# Built-in scripts drawn by the client's glyph engine (static/js/scripts/). Adding a
# script is its JS module plus its id here.
BUILTIN_SCRIPTS = ("vellum", "dune", "maya", "aztec")
SCRIPTS = BUILTIN_SCRIPTS + ("none", "font")  # none = Latin letters only
SLOT_COUNT = 30  # glyph slots per built-in script; a-z use 0-25, 26-29 are spare

ALPHABET = "abcdefghijklmnopqrstuvwxyz"

# Stored once, on the word that holds the link. `inverse` is how the other word
# reads it; symmetric types read the same from both ends.
RELATION_TYPES: dict[str, dict[str, Any]] = {
    "derived_from": {"label": "Derived from", "inverse": "Derives", "symmetric": False},
    "related_to": {"label": "Related to", "inverse": "Related to", "symmetric": True},
    "opposite_of": {"label": "Opposite of", "inverse": "Opposite of", "symmetric": True},
}


def default_glyph_map() -> list[dict[str, Any]]:
    return [{"seq": letter, "slot": index} for index, letter in enumerate(ALPHABET)]


def default_font_map() -> list[dict[str, Any]]:
    # Identity: suits fonts that put their glyphs on ordinary keys.
    return [{"seq": letter, "out": letter} for letter in ALPHABET]


def normalize_spelling(text: Any) -> str:
    """One line, trimmed, in NFC (the composed form keyboards produce), so the same
    word typed two ways is stored, compared and detected the same way."""
    text = unicodedata.normalize("NFC", str(text or ""))
    return " ".join(text.split())


def spelling_key(text: str) -> str:
    """What two spellings must share to count as the same word (paste duplicates)."""
    return normalize_spelling(text).casefold()


def fold(text: str) -> str:
    """Accents dropped and lower-cased: mirrors dom.js fold(), used for ids only."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def new_word_id(spelling: str) -> str:
    # Accents are folded first so "kíslaha" gets a readable "kislaha-…" filename.
    return new_id(fold(spelling))


def definitions(word: Word) -> list[str]:
    """Every definition in reading order: each sense, then its sub-senses."""
    found: list[str] = []
    for sense in word.senses:
        if sense.definition:
            found.append(sense.definition)
        found.extend(sub.definition for sub in sense.subsenses if sub.definition)
    return found


def gloss(word: Word) -> str:
    """The first sense's definition (or the first definition anywhere)."""
    return next((s.definition for s in word.senses if s.definition), "") or next(iter(definitions(word)), "")


def summary(word: Word) -> dict[str, Any]:
    """A word-list row. All definitions travel with it because search matches them;
    part of speech and gloss tell same-spelled words apart."""
    return {
        "id": word.id,
        "language_id": word.language_id,
        "spelling": word.spelling,
        "part_of_speech": word.part_of_speech,
        "gloss": gloss(word),
        "definitions": definitions(word),
        "revision": word.revision,
        "updated_at": word.updated_at,
    }


def light(word: Word, language_title: str = "") -> dict[str, Any]:
    """The smallest useful description of a word: link pickers and link lists."""
    return {
        "id": word.id,
        "language_id": word.language_id,
        "language": language_title,
        "spelling": word.spelling,
        "part_of_speech": word.part_of_speech,
        "gloss": gloss(word),
    }


def parse_paste(text: str) -> list[dict[str, Any]]:
    """Split "word = meaning" lines. Blank lines are ignored. Each row is
    {line, spelling, meaning, error}; checking spellings is the caller's job."""
    rows = []
    for number, raw in enumerate(str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"), start=1):
        if not raw.strip():
            continue
        if "=" not in raw:
            rows.append({"line": number, "spelling": raw.strip(), "meaning": "", "error": "No “=” on this line."})
            continue
        left, right = raw.split("=", 1)
        row = {"line": number, "spelling": normalize_spelling(left), "meaning": " ".join(right.split()), "error": ""}
        if not row["spelling"]:
            row["error"] = "Nothing before the “=”."
        elif not row["meaning"]:
            row["error"] = "Nothing after the “=”."
        rows.append(row)
    return rows
