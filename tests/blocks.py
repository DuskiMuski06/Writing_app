"""Test helpers for card bodies (card schema 3: rows of blocks). Placeholder text only.

    text_row("Heading", "body")      -> one row holding one text block (a section, as was)
    body_of(card dict or Card)       -> [(title, body)] of its text blocks, in reading order
"""

from typing import Any

from app.schema_upgrade import new_section_id


def text_block(title: str = "", body: str = "", id: str | None = None, **rest: Any) -> dict[str, Any]:
    return {"id": id or new_section_id(), "kind": "text", "title": title, "show_title": bool(title) if "show_title" not in rest else rest.pop("show_title"),
            "title_size": 2, "collapsed": False, "data": {"body": body}, **rest}


def text_row(title: str = "", body: str = "", id: str | None = None, **rest: Any) -> dict[str, Any]:
    """A row with one text block; the block takes `id` (as a section's id became its block's)."""
    block = text_block(title, body, id, **rest)
    return {"id": f"r{block['id']}"[:32], "widths": [1.0], "blocks": [block]}


def body_of(card: Any) -> list[tuple[str, str]]:
    data = card if isinstance(card, dict) else card.model_dump(mode="json")
    return [(b["title"], b["data"].get("body", "")) for r in data["body"] for b in r["blocks"] if b["kind"] == "text"]


def block_ids(card: Any) -> list[str]:
    data = card if isinstance(card, dict) else card.model_dump(mode="json")
    return [b["id"] for r in data["body"] for b in r["blocks"]]
