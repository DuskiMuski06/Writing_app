import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import auth, migrations
from app.routes import api, backups as backup_routes, export as export_routes, history as history_routes, images, manuscript as manuscript_routes, lexicon, maps as map_routes, pages, plans, properties as property_routes, trash as trash_routes, types
from app.storage import atomic, backups, maps as map_store, paths, restore
from app.storage.paths import InvalidId
from app.storage.worlds import NotFound
from app.templating import templates

STATIC_DIR = Path(__file__).resolve().parent / "static"


class RevalidatedStaticFiles(StaticFiles):
    """Static files the browser must check before reusing ("no-cache").

    Without it a browser may reuse an old copy of a script for a while after an
    update, and a mix of old and new modules breaks the page. Checking costs a
    304 per file, which is nothing on a local app.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


@asynccontextmanager
async def lifespan(_: FastAPI):
    paths.worlds_dir().mkdir(parents=True, exist_ok=True)
    restore.recover_interrupted()  # a replace a crash stopped half-way: the original goes back
    map_store.recover_interrupted()  # a map resize a crash stopped: finished or undone
    migrations.migrate()  # backs up every world first if anything needs rewriting
    backups.start_scheduler()  # automatic backups, in the background (startup isn't held up)
    yield
    backups.stop_scheduler()


_WORLD_PATH = re.compile(r"^/(?:api/)?worlds/([^/]+)")


class WorldGate:
    """While a world is being replaced from a backup (storage/restore.py), its
    requests get 503 "being restored" instead of half-swapped files. Requests
    already running are counted, and the replace waits for them to finish."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        match = _WORLD_PATH.match(scope.get("path", "")) if scope["type"] == "http" else None
        if not match:
            return await self.app(scope, receive, send)
        world = match.group(1)
        if not restore.enter(world):
            message = "This world is being restored from a backup. Try again in a moment."
            if scope["path"].startswith("/api/"):
                response = JSONResponse({"detail": message}, status_code=503, headers={"Retry-After": "2"})
            else:
                response = templates.TemplateResponse(Request(scope), "error.html", {"message": message, "status": 503},
                                                      status_code=503, headers={"Retry-After": "2"})
            return await response(scope, receive, send)
        try:
            await self.app(scope, receive, send)
        finally:
            restore.leave(world)


app = FastAPI(title="Worldbuilder", lifespan=lifespan)
app.add_middleware(WorldGate)
app.add_middleware(auth.LoginGate)  # added last, so it runs first: nothing is reached without signing in
app.include_router(auth.router)
app.mount("/static", RevalidatedStaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(pages.router)
app.include_router(types.router)
app.include_router(images.router)
app.include_router(api.router)
app.include_router(property_routes.router)
app.include_router(lexicon.router)
app.include_router(plans.router)
app.include_router(map_routes.router)
app.include_router(backup_routes.router)
app.include_router(backup_routes.recover_router)
app.include_router(trash_routes.router)
app.include_router(manuscript_routes.router)  # before history: its /history/chapter/{plan}/{chapter}
app.include_router(history_routes.router)
app.include_router(export_routes.router)


def _error(request: Request, message: str, status: int):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": message}, status_code=status)
    return templates.TemplateResponse(
        request, "error.html", {"message": message, "status": status}, status_code=status
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException):
    # API callers get JSON as before; people in a browser get the themed page.
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))
    message = "That page doesn't exist." if exc.status_code == 404 else str(exc.detail)
    return _error(request, message, exc.status_code)


@app.exception_handler(NotFound)
async def handle_not_found(request: Request, exc: NotFound):
    return _error(request, str(exc), 404)


@app.exception_handler(atomic.WorldGone)
async def handle_world_gone(request: Request, exc: atomic.WorldGone):
    return _error(request, str(exc), 404)


@app.exception_handler(InvalidId)
async def handle_invalid_id(request: Request, exc: InvalidId):
    return _error(request, str(exc), 400)
