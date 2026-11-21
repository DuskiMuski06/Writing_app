import json
import zipfile

from app import migrations
from app.models import Card
from app.schema_upgrade import split_sections, upgrade_card
from blocks import body_of

HEADED = (
    "Founding\r\nThe city was built on a river delta.\r\n\r\n"
    "Trade and Wealth\r\nGrain moved downstream; silver moved up.\r\nTaxes followed both.\r\n\r\n"
    "A second paragraph about trade, with no heading of its own.\r\n\r\n"
    "Present Day\r\nThe delta is silting up."
)


def rebuild(sections):
    return "\n\n".join(f"{s['heading']}\n{s['body']}" if s["heading"] else s["body"] for s in sections)


def test_split_on_heading_lines_keeps_text_exactly():
    sections = split_sections(HEADED)
    assert [s["heading"] for s in sections] == ["Founding", "Trade and Wealth", "Present Day"]
    # The heading-less paragraph stays with the section above it.
    assert sections[1]["body"].endswith("with no heading of its own.")
    assert rebuild(sections) == HEADED.replace("\r\n", "\n")


def test_prose_without_headings_becomes_one_overview_section():
    text = "Just a paragraph of prose.\n\nAnd another one, still prose."
    [section] = split_sections(text)
    assert section["heading"] == "Overview" and section["body"] == text


def test_irregular_spacing_still_rebuilds_exactly():
    text = "Heading One\nBody.\n\n\nHeading Two\nMore body."
    sections = split_sections(text)
    assert rebuild(sections) == text or (len(sections) == 1 and sections[0]["body"] == text)


def test_empty_description_gives_no_sections():
    assert split_sections("  \n ") == []


def rebuild_body(card):
    return rebuild([{"heading": t, "body": b} for t, b in body_of(card)])


def test_old_card_loads_with_body_and_properties():
    card = Card.model_validate({
        "id": "x-1", "type": "faction", "title": "X", "description": HEADED,
        "fields": {"faction_kind": "Guild", "leader": "", "history": ""},
    })
    assert [t for t, _ in body_of(card)][0] == "Founding"
    assert card.schema_version == 3
    assert card.properties == ["faction_kind"]
    assert card.aliases == [] and card.visible is True and card.revision == 0


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_migrate_backs_up_then_rewrites_once(data_dir):
    world_dir = data_dir / "w-1"
    write(world_dir / "world.json", {
        "id": "w-1", "name": "W",
        "card_types": [{"id": "faction", "name": "Faction", "icon": "&", "color": "#e06c75", "fields": []}],
    })
    write(world_dir / "cards" / "c-1.json", {"id": "c-1", "type": "faction", "title": "C", "description": HEADED})

    assert len(migrations.migrate(dry_run=True)) == 2
    assert not migrations.backups_dir().exists()  # a dry run writes nothing

    before = (world_dir / "cards" / "c-1.json").read_bytes()
    assert len(migrations.migrate()) == 2
    backups = list(migrations.backups_dir().iterdir())
    assert len(backups) == 1 and backups[0].name.endswith("-pre-migration.zip")  # a verified zip, since 2026-10
    with zipfile.ZipFile(backups[0]) as archive:
        assert archive.read("worlds/w-1/cards/c-1.json") == before  # backup is byte-for-byte the old data
        assert json.loads(archive.read("manifest.json"))["kind"] == "pre-migration"
    original = json.loads(before)
    assert original["description"] == HEADED

    card = json.loads((world_dir / "cards" / "c-1.json").read_text(encoding="utf-8"))
    assert "description" not in card and card["schema_version"] == 3 and "sections" not in card
    assert rebuild_body(card) == HEADED.replace("\r\n", "\n")
    world = json.loads((world_dir / "world.json").read_text(encoding="utf-8"))
    # The schema-1 hex became a tone; it isn't kept as a custom colour.
    assert world["card_types"][0]["tone"] == 6 and world["card_types"][0].get("color") is None
    assert world["card_types"][0]["icon"] == "shield"

    assert migrations.migrate() == []  # second run: nothing to do, no second backup
    assert len(list(migrations.backups_dir().iterdir())) == 1
