"""HTML pages: the workspace shell. Everything inside it talks to /api."""

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.documents import list_documents, world_payload
from app.models import World
from app.storage import cards as card_store
from app.storage import worlds as world_store
from app.templating import templates

router = APIRouter()


def _workspace_response(request: Request, world: World | None, open_card: str = ""):
    context = {"world": world, "bootstrap": {
        "world": world_payload(world) if world else None,
        "worlds": [w.model_dump(mode="json") for w in world_store.list_worlds()],
        "documents": list_documents(world.id) if world else [],
        "open": open_card,
    }}
    return templates.TemplateResponse(request, "workspace.html", context)


@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    worlds = world_store.list_worlds()  # most recently updated first
    if worlds:
        return RedirectResponse(f"/worlds/{worlds[0].id}", status_code=303)
    return _workspace_response(request, None)


@router.get("/worlds/{world_id}", response_class=HTMLResponse)
async def workspace(request: Request, world_id: str, open: str = Query("")):
    return _workspace_response(request, world_store.get_world(world_id), open)


@router.get("/worlds/{world_id}/cards/{card_id}", response_class=HTMLResponse)
async def card_link(request: Request, world_id: str, card_id: str):
    """A shareable link to one card: the workspace with that card open."""
    world = world_store.get_world(world_id)
    card_store.get_card(world_id, card_id)  # 404 for a card that doesn't exist
    return _workspace_response(request, world, card_id)
