"""The workspace's view of a world: every openable document, whatever its kind.

Cards, plus the saved documents in storage/docs.py (relation trees; timelines and
canvases later). The sidebar, tabs and quick-open never need to know which kinds
exist; they read `kind` and look up how to show it on the client.
"""

from typing import Any

from app.models import Card, CardType, Document, World
from app.storage import cards as card_store
from app.storage import docs as doc_store
from app.storage import lexicon as lexicon_store
from app.templating import type_tone


def card_type_payload(card_type: CardType) -> dict[str, Any]:
    data = card_type.model_dump(mode="json")
    data["tone"] = type_tone(card_type)  # resolved, never 0
    return data


def world_payload(world: World) -> dict[str, Any]:
    return {
        "id": world.id,
        "name": world.name,
        "description": world.description,
        "card_types": [card_type_payload(t) for t in world.card_types],
        "folders": [f.model_dump(mode="json") for f in world.folders],
        "relation_types": [r.model_dump(mode="json") for r in world.relation_types],
        "calendar": world.calendar.model_dump(mode="json"),
        "style": world.style,
    }


def card_summary(world_id: str, card: Card) -> dict[str, Any]:
    hero = card.hero
    return {
        "kind": "card",
        "id": card.id,
        "title": card.title,
        "type": card.type,
        "aliases": card.aliases,
        "tags": card.tags,
        "folder_id": card.folder_id,
        "visible": card.visible,
        "thumb": (
            f"/worlds/{world_id}/cards/{card.id}/images/{hero.id}?thumb=1" if hero else ""
        ),
        "updated_at": card.updated_at,
    }


def doc_summary(world_id: str, doc: Document) -> dict[str, Any]:
    summary = {
        "kind": doc.kind,
        "id": doc.id,
        "title": doc.title,
        "folder_id": doc.folder_id,
        "updated_at": doc.updated_at,
    }
    if doc.kind == "language":
        icon = doc.data.get("icon")
        summary["thumb"] = f"/worlds/{world_id}/languages/{doc.id}/files/{icon['thumb_file']}" if icon else ""
        summary["word_count"] = lexicon_store.word_count(world_id, doc.id)
    return summary


def list_documents(world_id: str) -> list[dict[str, Any]]:
    # Cards first; other kinds after them, each in its own sidebar group.
    return [card_summary(world_id, card) for card in card_store.all_cards(world_id)] + [
        doc_summary(world_id, doc) for doc in doc_store.all_docs(world_id)
    ]
