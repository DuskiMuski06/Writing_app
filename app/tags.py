"""Tag rules, shared by card validation, the tag manager and the filters.

A tag is trimmed, loses one leading "#", has its inner whitespace collapsed and
is at most MAX_TAG characters. Tags compare ignoring case and accents (`fold`,
the same folding as the sidebar's fold() in dom.js), so "Magic", "magic" and
"Mágic" are spellings of one tag. Spellings already stored are never rewritten
behind the user's back: only tags new to a card are cleaned, and they adopt the
spelling the world already uses most.
"""

import unicodedata
from collections import Counter
from typing import Any, Callable, Iterable

MAX_TAG = 40
MAX_TAGS = 100


def fold(text: str) -> str:
    """Case- and accent-insensitive key: NFD, combining marks dropped, lower case."""
    decomposed = unicodedata.normalize("NFD", str(text or ""))
    return "".join(c for c in decomposed if not unicodedata.category(c).startswith("M")).lower()


def clean_tag(raw: Any) -> str:
    text = unicodedata.normalize("NFC", " ".join(str(raw or "").split()))
    if text.startswith("#"):
        text = text[1:].strip()
    return text


def spelling_counts(tag_lists: Iterable[Iterable[str]]) -> Counter:
    """How many cards use each exact spelling (a card counts once per spelling)."""
    counts: Counter = Counter()
    for tags in tag_lists:
        counts.update(set(tags))
    return counts


def preferred(counts: Counter) -> dict[str, str]:
    """For each folded key, the most-used spelling (ties: the first in code-point order)."""
    best: dict[str, tuple[int, str]] = {}
    for tag, count in counts.items():
        key = fold(tag)
        current = best.get(key)
        if current is None or (-count, tag) < (-current[0], current[1]):
            best[key] = (count, tag)
    return {key: tag for key, (count, tag) in best.items()}


def groups(tag_lists: Iterable[Iterable[str]]) -> list[dict[str, Any]]:
    """Every tag in use, variants that differ only by case or accents together.

    [{key, tag (the most-used spelling), count (cards with any spelling),
      spellings: [{tag, count}] most used first}], most used first.
    """
    tag_lists = [list(tags) for tags in tag_lists]
    counts = spelling_counts(tag_lists)
    cards_per_key: Counter = Counter()
    for tags in tag_lists:
        cards_per_key.update({fold(tag) for tag in tags})
    best = preferred(counts)
    by_key: dict[str, list[dict[str, Any]]] = {}
    for tag, count in counts.items():
        by_key.setdefault(fold(tag), []).append({"tag": tag, "count": count})
    out = [
        {
            "key": key,
            "tag": best[key],
            "count": cards_per_key[key],
            "spellings": sorted(spellings, key=lambda s: (-s["count"], s["tag"])),
        }
        for key, spellings in by_key.items()
    ]
    out.sort(key=lambda g: (-g["count"], g["key"]))
    return out


def clean_tags(
    raw: Any, existing: Iterable[str] = (), known: Callable[[], dict[str, str]] | None = None
) -> tuple[list[str], str | None]:
    """A card's tag list as sent by the client. Returns (tags, error).

    Tags already on the card are kept exactly as stored. New ones are cleaned,
    dropped if they repeat a tag already in the list (ignoring case and accents),
    and given the world's spelling when the world already has that tag. `known`
    returns {folded key: preferred spelling}; it's only called when a new tag
    appears, because it reads every card.
    """
    if not isinstance(raw, list):
        return [], "Tags must be a list."
    stored = set(existing)
    out: list[str] = []
    keys: set[str] = set()
    spellings: dict[str, str] | None = None
    for item in raw:
        if not isinstance(item, str):
            return [], "Each tag must be text."
        if item in stored:
            if item not in out:
                out.append(item)
                keys.add(fold(item))
            continue
        tag = clean_tag(item)
        if not tag:
            continue
        if len(tag) > MAX_TAG:
            return [], f"A tag can be at most {MAX_TAG} characters."
        key = fold(tag)
        if key in keys:
            continue
        if known is not None:
            if spellings is None:
                spellings = known()
            tag = spellings.get(key, tag)
        out.append(tag)
        keys.add(key)
    if len(out) > MAX_TAGS:
        return [], f"A card can have at most {MAX_TAGS} tags."
    return out, None


def retagged(tags: list[str], changes: dict[str, str | None]) -> list[str]:
    """Apply a rename/merge/delete map ({exact spelling: new spelling or None}).

    A renamed tag that lands on one the card already has (ignoring case and
    accents) merges into it. Tags the map doesn't name stay exactly as they are.
    """
    renamed_keys = {fold(new) for old, new in changes.items() if new and old in tags}
    out: list[str] = []
    keys: set[str] = set()
    for tag in tags:
        if tag in changes:
            new = changes[tag]
            if new is None:
                continue
            if fold(new) in keys:
                continue
            out.append(new)
            keys.add(fold(new))
            continue
        if tag in out:
            continue
        if fold(tag) in keys and fold(tag) in renamed_keys:
            continue  # the renamed tag already stands for it
        out.append(tag)
        keys.add(fold(tag))
    return out


def clean_changes(raw: Any) -> tuple[dict[str, str | None], dict[str, str]]:
    """Check a tag-manager request: {old spelling: new spelling or null}."""
    errors: dict[str, str] = {}
    if not isinstance(raw, dict) or not raw:
        return {}, {"changes": "Say which tags to change."}
    changes: dict[str, str | None] = {}
    for old, new in raw.items():
        if not isinstance(old, str) or not old:
            errors["changes"] = "Each tag to change must be text."
            continue
        if new is None:
            changes[old] = None
            continue
        tag = clean_tag(new) if isinstance(new, str) else ""
        if not tag:
            errors["changes"] = "A tag can't be empty."
        elif len(tag) > MAX_TAG:
            errors["changes"] = f"A tag can be at most {MAX_TAG} characters."
        else:
            changes[old] = tag
    return changes, errors
