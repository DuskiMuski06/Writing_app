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


# A language (a document of kind "language") keeps its words and uploaded files in
# its own folder, so deleting the language is one folder removal.
def languages_dir(world_id: str) -> Path:
    return world_dir(world_id) / "languages"


def language_dir(world_id: str, language_id: str) -> Path:
    return languages_dir(world_id) / check_id(language_id)


def words_dir(world_id: str, language_id: str) -> Path:
    return language_dir(world_id, language_id) / "words"


def word_file(world_id: str, language_id: str, word_id: str) -> Path:
    return words_dir(world_id, language_id) / f"{check_id(word_id)}.json"


def language_files_dir(world_id: str, language_id: str) -> Path:
    return language_dir(world_id, language_id) / "files"


def manuscript_dir(world_id: str) -> Path:
    """Story plans' written chapters: <world>/manuscript/<plan id>/<chapter id>.json."""
    return world_dir(world_id) / "manuscript"


def plan_manuscript_dir(world_id: str, plan_id: str) -> Path:
    return manuscript_dir(world_id) / check_id(plan_id)


def chapter_text_file(world_id: str, plan_id: str, chapter_id: str) -> Path:
    return plan_manuscript_dir(world_id, plan_id) / f"{check_id(chapter_id)}.json"


# A map (a document of kind "map") keeps its painted cells and its overlays in its
# own folder, as a language keeps its words: <world>/maps/<map id>/. The cells are
# in region files (app/map_format.py), one folder per layer.
def maps_dir(world_id: str) -> Path:
    return world_dir(world_id) / "maps"


def map_dir(world_id: str, map_id: str) -> Path:
    return maps_dir(world_id) / check_id(map_id)


def map_overlays_file(world_id: str, map_id: str) -> Path:
    return map_dir(world_id, map_id) / "overlays.json"


MAP_LAYERS = ("ground", "political")
REGION_FILE = re.compile(r"^r\.(\d{1,2})\.(\d{1,2})\.bin$")


def map_layer_rel(layer: str, keyframe: str = "base") -> str:
    """A layer's folder inside the map's folder: "ground", or "political/<keyframe>"
    (the base layer, or a timeline keyframe's changed chunks)."""
    if layer == "ground":
        return "ground"
    if layer == "political":
        return f"political/{check_id(keyframe)}"
    raise InvalidId(f"invalid map layer: {layer!r}")


def map_layer_dir(world_id: str, map_id: str, layer: str, keyframe: str = "base") -> Path:
    return map_dir(world_id, map_id) / map_layer_rel(layer, keyframe)


def region_file(world_id: str, map_id: str, layer: str, rx: int, ry: int, keyframe: str = "base") -> Path:
    # Region numbers reach here from the URL: whole numbers in the range a 4096-cell
    # map can have, so the name is always one this app writes.
    if isinstance(rx, bool) or isinstance(ry, bool) or not isinstance(rx, int) or not isinstance(ry, int) \
            or not (0 <= rx < 64 and 0 <= ry < 64):
        raise InvalidId(f"invalid map region: {rx!r}, {ry!r}")
    return map_layer_dir(world_id, map_id, layer, keyframe) / f"r.{rx}.{ry}.bin"


# Each world's libraries, shared by all its maps: terrains, and later stamps, pin
# icons and patterns.
def map_library_dir(world_id: str) -> Path:
    return world_dir(world_id) / "map_library"


def map_terrains_file(world_id: str) -> Path:
    return map_library_dir(world_id) / "terrains.json"


def map_stamps_file(world_id: str) -> Path:
    return map_library_dir(world_id) / "stamps.json"


def map_pin_icons_file(world_id: str) -> Path:
    return map_library_dir(world_id) / "pin_icons.json"


def map_travel_file(world_id: str) -> Path:
    return map_library_dir(world_id) / "travel.json"


MAP_PICTURE_FOLDERS = ("patterns", "stamps", "pin_icons")
_MAP_PICTURE = re.compile(r"^[a-f0-9]{12}\.png$")


def map_library_picture(world_id: str, folder: str, filename: str) -> Path:
    """An uploaded pattern, stamp or pin icon. As with card images: only names this app
    generates, in the folders it keeps them in."""
    if folder not in MAP_PICTURE_FOLDERS or not isinstance(filename, str) or not _MAP_PICTURE.match(filename):
        raise InvalidId(f"invalid map library picture: {folder!r}/{filename!r}")
    return map_library_dir(world_id) / folder / filename


_LANGUAGE_FILE = re.compile(
    r"^[a-f0-9]{12}(\.thumb\.webp|\.chars\.json|\.(png|jpg|webp|gif|ttf|otf|woff|woff2))$"
)


def language_file(world_id: str, language_id: str, filename: str) -> Path:
    # As with card images: only names this app generates, never the uploaded name.
    if not _LANGUAGE_FILE.match(filename):
        raise InvalidId(f"invalid language file: {filename!r}")
    return language_files_dir(world_id, language_id) / filename
