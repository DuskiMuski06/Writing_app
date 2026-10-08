"""Size limits for uploaded files, kept together so they're easy to compare.

Every upload is read with `read_upload`, which stops one byte past its limit, so an
oversized file is detected without buffering the whole thing.
"""

from fastapi import UploadFile

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # card pictures and language icons
MAX_FONT_BYTES = 10 * 1024 * 1024   # a language's own font


async def read_upload(upload: UploadFile, limit: int = MAX_IMAGE_BYTES) -> bytes:
    return await upload.read(limit + 1)
