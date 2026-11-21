"""Images attached to cards.

Files live in data/worlds/<world>/images/<card>/ under random ids; the card's JSON
lists them and names which one is the hero. Originals are kept byte-for-byte, and a
small 4:5 WebP thumbnail is generated for card tiles and the gallery.
"""

import hashlib
import io
import uuid

from PIL import Image, ImageOps, UnidentifiedImageError

from app.models import Card, CardImage, utcnow
from app.storage import cards, paths
from app.storage.worlds import NotFound
from app.uploads import MAX_IMAGE_BYTES as MAX_BYTES
# Header-only check before decoding, so a small file that claims enormous dimensions
# (a "decompression bomb") is rejected without allocating the memory.
MAX_PIXELS = 50_000_000

FORMAT_EXTENSIONS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp", "GIF": "gif"}
MEDIA_TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}

THUMB_SIZE = (320, 400)  # 4:5, the hero box shape
MAX_CAPTION = 300  # characters; a longer one is refused, never cut


class InvalidImage(ValueError):
    """`code` is stable for the UI to map to a message; str(exc) is for the API."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class CaptionTooLong(ValueError):
    pass


class OrderOutOfDate(Exception):
    """A new order that doesn't list exactly the card's images: it changed meanwhile."""

    def __init__(self, card: Card):
        super().__init__("The card's images have changed.")
        self.card = card


def inspect_image(data: bytes) -> tuple[str, Image.Image]:
    if len(data) > MAX_BYTES:
        raise InvalidImage("too_large", f"Images must be {MAX_BYTES // (1024 * 1024)} MB or smaller.")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            if probe.width * probe.height > MAX_PIXELS:
                raise InvalidImage("too_many_pixels", "That image's dimensions are too large.")
            probe.verify()  # structural check; the image can't be used after this
        image = Image.open(io.BytesIO(data))
        image.load()
    except InvalidImage:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise InvalidImage("not_image", "That file isn't a readable image.")

    if fmt not in FORMAT_EXTENSIONS:
        raise InvalidImage("unsupported", "Only PNG, JPEG, WebP and GIF images are supported.")
    return fmt, image


def thumbnail(upright: Image.Image) -> Image.Image:
    return ImageOps.fit(upright.convert("RGBA"), THUMB_SIZE, Image.Resampling.LANCZOS)


def prepare_image(data: bytes) -> tuple[str, Image.Image, bytes]:
    """Check an uploaded picture and make its thumbnail, before anything is written.

    Returns (file extension, the upright image, the thumbnail as WebP bytes).
    Raises InvalidImage. Shared by card pictures and language icons.
    """
    fmt, image = inspect_image(data)
    upright = ImageOps.exif_transpose(image)
    out = io.BytesIO()
    thumbnail(upright).save(out, "WEBP", quality=82)
    return FORMAT_EXTENSIONS[fmt], upright, out.getvalue()


def add_image(
    world_id: str, card_id: str, data: bytes, original_name: str = "", as_hero: bool = False
) -> CardImage:
    card = cards.get_card(world_id, card_id)
    fmt, image = inspect_image(data)
    # Phone photos store rotation in EXIF; browsers apply it when displaying the
    # original, so the thumbnail and recorded size have to match.
    upright = ImageOps.exif_transpose(image)

    image_id = uuid.uuid4().hex[:12]
    record = CardImage(
        id=image_id,
        file=f"{image_id}.{FORMAT_EXTENSIONS[fmt]}",
        original_name=original_name[:200],
        width=upright.width,
        height=upright.height,
    )

    folder = paths.card_images_dir(world_id, card_id)
    folder.mkdir(parents=True, exist_ok=True)
    paths.image_file(world_id, card_id, record.file).write_bytes(data)
    thumbnail(upright).save(
        paths.image_file(world_id, card_id, record.thumb_file), "WEBP", quality=82
    )

    with cards.card_lock(world_id, card_id):
        card = cards.get_card(world_id, card_id)  # re-read: it may have changed while decoding
        card.images.append(record)
        if as_hero or not card.hero_image:
            card.hero_image = record.id
        _save(world_id, card)
    return record


def _digest(path) -> str:
    """A file's content hash, for telling identical pictures apart from new ones."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_image(world_id: str, card_id: str, from_world_id: str, from_card_id: str, image_id: str) -> tuple[CardImage, bool]:
    """Put another card's picture on this card (spec 12), so each card keeps files
    of its own: the copy gets a new id and its own files in this card's folder, and
    deleting, restoring, exporting or backing up either card never touches the
    other's. When this card already holds an identical file (same content hash),
    that image is used and nothing is written. A picture of this same card is
    itself. Returns (the image on this card, whether a copy was made). As with an
    upload, the image becomes the main image only on a card that has none."""
    source = cards.get_card(from_world_id, from_card_id)
    record = _get_image(source, image_id)
    if from_world_id == world_id and from_card_id == card_id:
        return record, False
    source_file = paths.image_file(from_world_id, from_card_id, record.file)
    if not source_file.is_file():
        raise NotFound(f"image file {record.file!r} is missing")
    data = source_file.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    with cards.card_lock(world_id, card_id):
        card = cards.get_card(world_id, card_id)
        for mine in card.images:
            path = paths.image_file(world_id, card_id, mine.file)
            if path.is_file() and path.stat().st_size == len(data) and _digest(path) == digest:
                return mine, False
        new_id = uuid.uuid4().hex[:12]
        while card.image(new_id) is not None:  # never two images of one card under one id
            new_id = uuid.uuid4().hex[:12]
        copy = record.model_copy(update={"id": new_id, "file": f"{new_id}.{record.file.rsplit('.', 1)[1]}", "added_at": utcnow()})
        folder = paths.card_images_dir(world_id, card_id)
        folder.mkdir(parents=True, exist_ok=True)
        written = [paths.image_file(world_id, card_id, copy.file), paths.image_file(world_id, card_id, copy.thumb_file)]
        try:
            written[0].write_bytes(data)
            thumb = paths.image_file(from_world_id, from_card_id, record.thumb_file)
            if thumb.is_file():
                written[1].write_bytes(thumb.read_bytes())
            else:
                with Image.open(io.BytesIO(data)) as image:
                    image.load()
                    thumbnail(ImageOps.exif_transpose(image)).save(written[1], "WEBP", quality=82)
            card.images.append(copy)
            if not card.hero_image:
                card.hero_image = copy.id
            _save(world_id, card)
        except Exception:
            for path in written:
                path.unlink(missing_ok=True)
            raise
    return copy, True


def world_images(world_id: str) -> list[dict]:
    """Every card that holds pictures, with them, for the asset browser's "This
    world": [{card_id, title, type, images: [CardImage]}], in the cards' order."""
    return [{"card_id": card.id, "title": card.title, "type": card.type,
             "images": [image.model_dump(mode="json") for image in card.images]}
            for card in cards.all_cards(world_id) if card.images]


def _save(world_id: str, card: Card) -> None:
    cards.save_card(world_id, card)


def _get_image(card: Card, image_id: str) -> CardImage:
    record = card.image(image_id)
    if record is None:
        raise NotFound(f"image {image_id!r} not found")
    return record


def set_hero(world_id: str, card_id: str, image_id: str) -> Card:
    """Make an attached image the hero; an empty id clears the hero but keeps the image."""
    with cards.card_lock(world_id, card_id):
        card = cards.get_card(world_id, card_id)
        if image_id:
            _get_image(card, image_id)
        card.hero_image = image_id
        _save(world_id, card)
    return card


def set_caption(world_id: str, card_id: str, image_id: str, caption: str) -> Card:
    """A caption over MAX_CAPTION is refused and nothing changes: it's the writer's
    text, so it's never cut. Saving a caption as it already is changes nothing either."""
    text = caption.strip()
    with cards.card_lock(world_id, card_id):
        card = cards.get_card(world_id, card_id)
        record = _get_image(card, image_id)
        if text == record.caption:
            return card
        if len(text) > MAX_CAPTION:
            raise CaptionTooLong(f"Captions can be up to {MAX_CAPTION} characters, and this one has {len(text)}. It wasn't saved.")
        record.caption = text
        _save(world_id, card)
    return card


def set_order(world_id: str, card_id: str, image_ids: list[str]) -> Card:
    with cards.card_lock(world_id, card_id):
        card = cards.get_card(world_id, card_id)
        if sorted(image_ids) != sorted(i.id for i in card.images):
            raise OrderOutOfDate(card)
        if image_ids != [i.id for i in card.images]:
            by_id = {i.id: i for i in card.images}
            card.images = [by_id[i] for i in image_ids]
            _save(world_id, card)
    return card


def delete_image(world_id: str, card_id: str, image_id: str) -> tuple[Card, str]:
    """To the trash: the image's files and what the card said about it (its caption,
    place and whether it was the hero), for Undo and for the trash's retention. The
    files move first, as a chapter's text does; if the card then can't be saved they
    go back and nothing changes. Returns (card, trash entry's name)."""
    from app.storage import history, trash
    with cards.card_lock(world_id, card_id):
        card = cards.get_card(world_id, card_id)
        record = _get_image(card, image_id)
        entry = trash.open_entry(
            world_id, "image", image_id, record.caption or record.original_name or "Image",
            card_id=card_id, card_title=card.title, image=record.model_dump(mode="json"),
            index=card.images.index(record), was_hero=card.hero_image == image_id)
        rels = [f"images/{card_id}/{name}" for name in (record.file, record.thumb_file)]
        try:
            for rel in rels:
                entry.move_in(rel)
            card.images = [i for i in card.images if i.id != image_id]
            if card.hero_image == image_id:
                card.hero_image = ""
            with history.forced("removed"):  # the version naming this image and its caption
                _save(world_id, card)
        except Exception:
            trash.undo_move_in(entry, rels)
            raise
        name = entry.close([])
    return card, name


def file_for(world_id: str, card_id: str, image_id: str, thumb: bool = False):
    """(path, media type) of an attached image, for serving."""
    card = cards.get_card(world_id, card_id)
    record = _get_image(card, image_id)
    name = record.thumb_file if thumb else record.file
    path = paths.image_file(world_id, card_id, name)
    if not path.is_file():
        raise NotFound(f"image file {name!r} is missing")
    return path, MEDIA_TYPES[name.rsplit(".", 1)[1]]
