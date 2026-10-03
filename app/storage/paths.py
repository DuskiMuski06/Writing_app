import os
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = Path(
    os.environ.get("WORLDBUILDER_DATA") or PROJECT_ROOT / "data" / "worlds"
).resolve()

_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,80}$")


class InvalidId(ValueError):
    pass


def check_id(value: str) -> str:
    # Ids reach here straight from the URL and are used as path segments, so anything
    # that could escape the data directory has to be rejected before it touches disk.
    if not isinstance(value, str) or not _ID_PATTERN.match(value):
        raise InvalidId(f"invalid id: {value!r}")
    return value


def worlds_dir() -> Path:
    return DATA_DIR


def world_dir(world_id: str) -> Path:
    return DATA_DIR / check_id(world_id)


def world_file(world_id: str) -> Path:
    return world_dir(world_id) / "world.json"


def cards_dir(world_id: str) -> Path:
    return world_dir(world_id) / "cards"


def card_file(world_id: str, card_id: str) -> Path:
    return cards_dir(world_id) / f"{check_id(card_id)}.json"


def documents_dir(world_id: str) -> Path:
    return world_dir(world_id) / "documents"


def document_file(world_id: str, doc_id: str) -> Path:
    return documents_dir(world_id) / f"{check_id(doc_id)}.json"


def card_images_dir(world_id: str, card_id: str) -> Path:
    return world_dir(world_id) / "images" / check_id(card_id)


_IMAGE_FILE = re.compile(r"^[a-f0-9]{12}(\.thumb\.webp|\.(png|jpg|webp|gif))$")


def image_file(world_id: str, card_id: str, filename: str) -> Path:
    # Filenames come from card JSON, which is hand-editable; only names this app
    # generates are allowed, so a doctored "file" value can't read outside the folder.
    if not _IMAGE_FILE.match(filename):
        raise InvalidId(f"invalid image file: {filename!r}")
    return card_images_dir(world_id, card_id) / filename
