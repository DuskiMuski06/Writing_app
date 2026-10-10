"""HTML pages: the workspace shell. Everything inside it talks to /api."""

import re
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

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


# Plain `def`s: building the page reads the world's documents (the card
# snapshot), which FastAPI then does in its threadpool, off the event loop.
@router.get("/", response_class=HTMLResponse)
def index(request: Request):
    worlds = world_store.list_worlds()  # most recently updated first
    if worlds:
        return RedirectResponse(f"/worlds/{worlds[0].id}", status_code=303)
    return _workspace_response(request, None)


@router.get("/worlds/{world_id}", response_class=HTMLResponse)
def workspace(request: Request, world_id: str, open: str = Query("")):
    return _workspace_response(request, world_store.get_world(world_id), open)


@router.get("/worlds/{world_id}/cards/{card_id}", response_class=HTMLResponse)
def card_link(request: Request, world_id: str, card_id: str):
    """A shareable link to one card: the workspace with that card open."""
    world = world_store.get_world(world_id)
    card_store.get_card(world_id, card_id)  # 404 for a card that doesn't exist
    return _workspace_response(request, world, card_id)


THEME_CSS = Path(__file__).resolve().parents[1] / "static" / "css" / "theme.css"


@lru_cache(maxsize=1)
def _favicon_svg() -> str:
    # Colours are read from theme.css so the palette stays defined in one place.
    theme = THEME_CSS.read_text(encoding="utf-8")
    colour = lambda name: re.search(rf"--{name}:\s*(#[0-9A-Fa-f]{{6}})", theme).group(1)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        f'<rect width="32" height="32" rx="7" fill="{colour("accent")}"/>'
        f'<path d="M9 10h14M9 16h14M9 22h9" stroke="{colour("bg")}" stroke-width="3" stroke-linecap="round"/>'
        "</svg>"
    )


@router.get("/favicon.svg", include_in_schema=False)
async def favicon():
    return Response(_favicon_svg(), media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    return RedirectResponse("/favicon.svg", status_code=301)
