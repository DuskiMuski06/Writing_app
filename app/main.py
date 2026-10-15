from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import migrations
from app.routes import api, backups as backup_routes, images, lexicon, pages, plans, types
from app.storage import backups, paths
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
    migrations.migrate()  # backs up every world first if anything needs rewriting
    backups.start_scheduler()  # automatic backups, in the background (startup isn't held up)
    yield
    backups.stop_scheduler()


app = FastAPI(title="Worldbuilder", lifespan=lifespan)
app.mount("/static", RevalidatedStaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(pages.router)
app.include_router(types.router)
app.include_router(images.router)
app.include_router(api.router)
app.include_router(lexicon.router)
app.include_router(plans.router)
app.include_router(backup_routes.router)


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


@app.exception_handler(InvalidId)
async def handle_invalid_id(request: Request, exc: InvalidId):
    return _error(request, str(exc), 400)
