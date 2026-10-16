"""Export (app/export.py): worlds as a Markdown zip, one item as Markdown, and the
printable page of a card, plan, timeline or dictionary.

Plain functions, run in the threadpool: an export reads every file of a world.
"""

from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse

from app import export
from app.storage import worlds
from app.storage.worlds import NotFound
from app.templating import templates

router = APIRouter()


def _attachment(name: str) -> str:
    """Content-Disposition for any file name: an ASCII fallback, and the real one."""
    plain = "".join(c if 32 <= ord(c) < 127 and c not in '"\\' else "_" for c in name)
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"


@router.get("/api/export/markdown")
def export_worlds(world: list[str] = Query(default=[]), hidden: bool = True):
    """A zip of the chosen worlds. `hidden`: include cards hidden from readers."""
    for world_id in world:
        worlds.get_world(world_id)  # 404 before anything is read
    try:
        out, problems, name = export.world_zip(world, include_hidden=hidden)
    except export.ExportError as error:
        raise HTTPException(status_code=error.status, detail=str(error))

    def chunks():
        try:
            while block := out.read(1024 * 1024):
                yield block
        finally:
            out.close()
    return StreamingResponse(chunks(), media_type="application/zip", headers={
        "Content-Disposition": _attachment(name),
        "X-Export-Problems": str(len(problems)),  # each is named in the world's README.md
    })


@router.get("/api/worlds/{world_id}/export/{kind}/{item_id}")
def export_item(world_id: str, kind: str, item_id: str):
    try:
        name, text = export.item_markdown(world_id, kind, item_id)
    except export.ExportError as error:
        raise HTTPException(status_code=error.status, detail=str(error))
    return Response(text.encode("utf-8"), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": _attachment(name)})


@router.get("/worlds/{world_id}/print/{kind}/{item_id}", response_class=HTMLResponse)
def print_item(request: Request, world_id: str, kind: str, item_id: str):
    if kind not in ("card", "plan", "timeline", "language"):
        raise NotFound("Only cards, plans, timelines and dictionaries are printed.")
    world, title, body = export.print_page(world_id, kind, item_id)
    return templates.TemplateResponse(request, "print.html", {"world": world, "title": title, "body": body})
