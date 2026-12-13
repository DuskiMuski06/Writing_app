"""The workspace's view of a world: every openable document, whatever its kind.

Cards, plus the saved documents in storage/docs.py (relation trees; timelines and
canvases later). The sidebar, tabs and quick-open never need to know which kinds
exist; they read `kind` and look up how to show it on the client.
"""

from typing import Any

from app import map_index
from app.models import Card, CardType, Document, World
from app.storage import cards as card_store
from app.storage import docs as doc_store
from app.storage import lexicon as lexicon_store
from app.storage import docsnapshot, snapshot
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
        "manuscript_language": world.manuscript_language,  # chapters' default (spellcheck)
        "templates": [t.model_dump(mode="json") for t in world.templates],  # spec 14: the user's, none shipped
        "status_labels": [s.model_dump(mode="json") for s in world.status_labels],  # §25: the user's, none built in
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
        "track_mentions": card.track_mentions,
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


def list_documents(world_id: str, cached: bool = True) -> list[dict[str, Any]]:
    """Every document's summary: cards first, then other kinds, each in its own
    sidebar group. Cards come from the snapshot (storage/snapshot.py), which
    notices every change, the app's or by hand; `cached=False` reads every card
    file instead (the tests compare the two). Other documents likewise come from
    storage/docsnapshot.py, or from every document file with `cached=False`."""
    cards = snapshot.cards(world_id) if cached else card_store.all_cards(world_id)
    documents = docsnapshot.docs(world_id) if cached else doc_store.all_docs(world_id)
    return [card_summary(world_id, card) for card in cards] + [
        doc_summary(world_id, doc) for doc in documents
    ]


def card_payload(world_id: str, card_id: str, cached: bool = True) -> dict[str, Any]:
    """GET /cards/{id}: the card, the timeline entries about it or placed at it,
    the pins, regions and paths on maps that link to it, and its backlinks. The card itself is read from its file; only the scan for
    backlinks and the scan of timelines use the snapshots (or every file, with
    `cached=False`)."""
    card = card_store.get_card(world_id, card_id)
    documents = docsnapshot.docs(world_id) if cached else doc_store.all_docs(world_id)
    on_timelines = [
        {"doc_id": doc.id, "doc_title": doc.title, "entry_id": entry["id"], "title": entry["title"],
         "role": "about" if entry.get("card_id") == card_id else "place"}
        for doc in documents if doc.kind == "timeline"
        for entry in doc.data.get("entries", []) if card_id in (entry.get("card_id"), entry.get("place_id"))
    ]
    others = snapshot.cards(world_id) if cached else None
    return {
        "card": card.model_dump(mode="json"),
        "timelines": on_timelines,
        "maps": map_index.for_card(world_id, card_id),
        "backlinks": [
            {"card_id": other.id, "title": other.title, "relation": relation, "origin": origin}
            for other, relation, origin in card_store.backlinks(world_id, card_id, others)
        ],
    }
