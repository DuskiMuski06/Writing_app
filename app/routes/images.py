"""Serving and managing a card's images from the HTML pages."""

from urllib.parse import quote

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, RedirectResponse

from app.storage import images as image_store

router = APIRouter()

# Upload errors come back to the card page as a code in the URL, never free text, so a
# crafted link can't make the page display arbitrary messages.
ERROR_MESSAGES = {
    "too_large": f"Images must be {image_store.MAX_BYTES // (1024 * 1024)} MB or smaller.",
    "too_many_pixels": "That image's dimensions are too large.",
    "not_image": "That file isn't a readable image.",
    "unsupported": "Only PNG, JPEG, WebP and GIF images are supported.",
    "no_file": "Choose an image to upload.",
}


def _card_url(world_id: str, card_id: str, error: str = "", anchor: str = "") -> str:
    url = f"/worlds/{world_id}/cards/{card_id}"
    if error:
        url += f"?image_error={quote(error)}"
    return url + (f"#{anchor}" if anchor else "")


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


@router.post("/worlds/{world_id}/cards/{card_id}/images")
async def upload_images(
    world_id: str,
    card_id: str,
    files: list[UploadFile] = File(default=[]),
    as_hero: bool = Form(False),
):
    uploads = [f for f in files if f.filename]
    if not uploads:
        return RedirectResponse(_card_url(world_id, card_id, "no_file"), status_code=303)

    error = ""
    for upload in uploads:
        try:
            image_store.add_image(
                world_id, card_id, await read_upload(upload), upload.filename or "", as_hero
            )
        except image_store.InvalidImage as exc:
            error = error or exc.code  # keep going: one bad file shouldn't drop the rest
    # The error shows at the top of the page, so don't jump down to the gallery past it.
    anchor = "" if as_hero or error else "images"
    return RedirectResponse(_card_url(world_id, card_id, error, anchor), status_code=303)


@router.post("/worlds/{world_id}/cards/{card_id}/hero")
async def set_hero(world_id: str, card_id: str, image_id: str = Form("")):
    image_store.set_hero(world_id, card_id, image_id)
    return RedirectResponse(_card_url(world_id, card_id), status_code=303)


@router.post("/worlds/{world_id}/cards/{card_id}/images/{image_id}/caption")
async def set_caption(world_id: str, card_id: str, image_id: str, caption: str = Form("")):
    image_store.set_caption(world_id, card_id, image_id, caption)
    return RedirectResponse(_card_url(world_id, card_id, anchor="images"), status_code=303)


@router.post("/worlds/{world_id}/cards/{card_id}/images/{image_id}/delete")
async def delete_image(world_id: str, card_id: str, image_id: str):
    image_store.delete_image(world_id, card_id, image_id)
    return RedirectResponse(_card_url(world_id, card_id, anchor="images"), status_code=303)
