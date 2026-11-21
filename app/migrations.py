"""Rewrite stored worlds and cards in the current schema.

Runs at startup. The models already upgrade old JSON as it's read (see
schema_upgrade), so this only makes the files on disk match, and it does so once:
files already current are left alone. Before the first write every world goes into
a verified pre-migration backup (storage/backups.py), so the original files
survive whatever happens. If that backup can't be made, nothing is migrated: the
app still reads the old files, and the Data dialog shows why.

(Before 2026-10, this copied the folder to data/backups/worlds-<timestamp>/. Those
copies are kept, and listed read-only in the Data dialog.)

    python -m app.migrations --dry-run   # show what would change, write nothing
    python -m app.migrations             # back up, then migrate
"""

import argparse
import logging
from pathlib import Path

from app.models import Card, World
from app.schema_upgrade import card_needs_upgrade, world_needs_upgrade
from app.storage import backups, paths
from app.storage.atomic import read_json, write_json

log = logging.getLogger("worldbuilder.migrations")


def backups_dir() -> Path:
    return paths.worlds_dir().parent / "backups"


def pending() -> list[tuple[str, Path]]:
    """[(kind, path)] of every file still in an older schema."""
    found: list[tuple[str, Path]] = []
    root = paths.worlds_dir()
    if not root.is_dir():
        return found
    for world_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        world_file = world_dir / "world.json"
        if world_needs_upgrade(read_json(world_file)):
            found.append(("world", world_file))
        for card_file in sorted((world_dir / "cards").glob("*.json")):
            if card_needs_upgrade(read_json(card_file)):
                found.append(("card", card_file))
    return found


def backup() -> Path:
    """A verified pre-migration backup of every world. Raises BackupError."""
    record = backups.create("pre-migration")
    return backups_dir() / record["name"]


def _upgraded(kind: str, path: Path) -> dict:
    data = read_json(path)
    model = World if kind == "world" else Card
    return model.model_validate(data).model_dump(mode="json")


def migrate(dry_run: bool = False) -> list[tuple[str, Path]]:
    todo = pending()
    if not todo:
        return []
    if dry_run:
        for kind, path in todo:
            describe(kind, path)
        return todo

    try:
        target = backup()
    except Exception as error:  # no backup, no migration
        message = f"The data wasn't migrated, because the backup before it couldn't be made: {error}"
        log.error(message)
        backups.note_failure(message)
        return []
    log.warning("Migrating %d file(s); original data backed up to %s", len(todo), target)
    for kind, path in todo:
        # write_json is atomic (temp file + rename), so a crash mid-way leaves each
        # file either fully old or fully new; old ones are picked up next start.
        write_json(path, _upgraded(kind, path))
    return todo


def describe(kind: str, path: Path) -> None:
    upgraded = _upgraded(kind, path)
    print(f"{kind}: {path}")
    if kind == "card":
        for row in upgraded["body"]:
            for block in row["blocks"]:
                preview = str(block.get("data", {}).get("body", ""))[:60].replace("\n", " / ")
                print(f"    {block['kind']} block {block.get('title') or '(no title)'!r}: {preview}…")
        print(f"    properties: {upgraded['properties']}")
    else:
        for card_type in upgraded["card_types"]:
            print(f"    type {card_type['name']}: tone {card_type['tone']}, icon {card_type['icon']!r}")
        if "relation_types" not in read_json(path):
            print(f"    adds relation types: {', '.join(r['label'] for r in upgraded['relation_types'])}")
        if "calendar" not in read_json(path):
            print("    adds a calendar: one era (Year), no months; edit it on the Calendar page")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="show what would change without writing")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    done = migrate(dry_run=args.dry_run)
    if not done:
        print("Everything is already up to date.")
    elif not args.dry_run:
        print(f"Migrated {len(done)} file(s). Backup in {backups_dir()}")


if __name__ == "__main__":
    main()
