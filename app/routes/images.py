"""Serving a card's image files. Uploads and edits go through /api."""

from fastapi import APIRouter, UploadFile
from fastapi.responses import FileResponse

from app.storage import images as image_store

router = APIRouter()


async def read_upload(upload: UploadFile) -> bytes:
    # Reads one byte past the limit so an oversized file is detected without
    # buffering the whole thing.
    return await upload.read(image_store.MAX_BYTES + 1)


@router.get("/worlds/{world_id}/cards/{card_id}/images/{image_id}")
async def serve_image(world_id: str, card_id: str, image_id: str, thumb: bool = False):
    path, media_type = image_store.file_for(world_id, card_id, image_id, thumb=thumb)
    # Image ids are never reused, so a URL's bytes never change.
    return FileResponse(path, media_type=media_type,
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})
