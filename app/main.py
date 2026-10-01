from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import migrations
from app.routes import api, images, pages, types
from app.storage import paths
from app.storage.paths import InvalidId
from app.storage.worlds import NotFound
from app.templating import templates

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    paths.worlds_dir().mkdir(parents=True, exist_ok=True)
    migrations.migrate()  # backs up data/worlds first if anything needs rewriting
    yield


app = FastAPI(title="Worldbuilder", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(pages.router)
app.include_router(types.router)
app.include_router(images.router)
app.include_router(api.router)


def _error(request: Request, message: str, status: int):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": message}, status_code=status)
    return templates.TemplateResponse(
        request, "error.html", {"message": message, "status": status}, status_code=status
    )


@app.exception_handler(NotFound)
async def handle_not_found(request: Request, exc: NotFound):
    return _error(request, str(exc), 404)


@app.exception_handler(InvalidId)
async def handle_invalid_id(request: Request, exc: InvalidId):
    return _error(request, str(exc), 400)
