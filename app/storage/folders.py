"""Sidebar folders: named groups of a world's documents, one level deep.

Folders live in world.json; a card or saved document names its folder in
`folder_id` ("" for none). Deleting a folder never deletes what's in it: it all
moves back to the top level.
"""

from app.models import Folder, utcnow
from app.storage import cards, docs, history, worlds
from app.storage.worlds import NotFound

MAX_NAME = 80


class InvalidFolderName(ValueError):
    pass


def _clean_name(name: str) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise InvalidFolderName("A folder needs a name.")
    if len(name) > MAX_NAME:
        raise InvalidFolderName(f"Folder names can be at most {MAX_NAME} characters.")
    return name


def create_folder(world_id: str, name: str = "New folder") -> Folder:
    folder = Folder(name=_clean_name(name))
    with worlds.world_lock(world_id):
        world = worlds.get_world(world_id)
        world.folders.append(folder)
        world.updated_at = utcnow()
        worlds._save(world)
    return folder


def rename_folder(world_id: str, folder_id: str, name: str) -> Folder:
    name = _clean_name(name)
    with worlds.world_lock(world_id):
        world = worlds.get_world(world_id)
        folder = next((f for f in world.folders if f.id == folder_id), None)
        if folder is None:
            raise NotFound(f"folder {folder_id!r} not found")
        folder.name = name
        world.updated_at = utcnow()
        worlds._save(world)
    return folder


def delete_folder(world_id: str, folder_id: str) -> list[str]:
    """Remove the folder; its cards move to the top level. Returns their ids."""
    with worlds.world_lock(world_id):
        world = worlds.get_world(world_id)
        if not any(f.id == folder_id for f in world.folders):
            raise NotFound(f"folder {folder_id!r} not found")
        # Cards first: if this fails part-way, the folder still exists and the
        # cards that did move are simply at the top level.
        with history.forced("sweep"):
            moved = [c.id for c in cards.all_cards(world_id) if c.folder_id == folder_id]
            for card_id in moved:
                cards.patch_card(world_id, card_id, {"folder_id": ""})
            moved_docs = [d.id for d in docs.all_docs(world_id) if d.folder_id == folder_id]
            for doc_id in moved_docs:
                docs.patch_doc(world_id, doc_id, {"folder_id": ""})
        moved += moved_docs
        world = worlds.get_world(world_id)
        world.folders = [f for f in world.folders if f.id != folder_id]
        world.updated_at = utcnow()
        worlds._save(world)
    return moved
