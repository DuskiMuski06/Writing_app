"""Seed card types copied into each new World.

These are data, not code: once a world exists its types live in its own world.json
and can be edited per-world without touching this file.
"""

from app.models import CardType, FieldDef, FieldKind

CHARACTER = CardType(
    id="character",
    tone=1,
    name="Character",
    icon="user",
    description="A person, creature, or being.",
    fields=[
        FieldDef(key="species", label="Species", kind=FieldKind.TEXT),
        FieldDef(key="age", label="Age", kind=FieldKind.TEXT),
        FieldDef(key="role", label="Role", kind=FieldKind.TEXT),
        FieldDef(
            key="status",
            label="Status",
            kind=FieldKind.SELECT,
            options=["Alive", "Dead", "Missing", "Unknown"],
        ),
        FieldDef(key="faction", label="Faction", kind=FieldKind.CARD_REF, ref_types=["faction"]),
        FieldDef(key="home", label="Home", kind=FieldKind.CARD_REF, ref_types=["place"]),
        FieldDef(key="appearance", label="Appearance", kind=FieldKind.LONGTEXT),
        FieldDef(key="personality", label="Personality", kind=FieldKind.LONGTEXT),
        FieldDef(key="goals", label="Goals", kind=FieldKind.LONGTEXT),
    ],
)

PLACE = CardType(
    id="place",
    tone=2,
    name="Place",
    icon="map-pin",
    description="A location of any scale.",
    fields=[
        FieldDef(
            key="place_kind",
            label="Kind",
            kind=FieldKind.SELECT,
            options=["Realm", "Region", "City", "Town", "Village", "Building", "Landmark"],
        ),
        FieldDef(
            key="within",
            label="Located in",
            kind=FieldKind.CARD_REF,
            ref_types=["place"],
            help="The larger place that contains this one.",
        ),
        FieldDef(key="population", label="Population", kind=FieldKind.TEXT),
        FieldDef(key="climate", label="Climate / terrain", kind=FieldKind.TEXT),
        FieldDef(key="features", label="Notable features", kind=FieldKind.LONGTEXT),
    ],
)

ITEM = CardType(
    id="item",
    tone=3,
    name="Item",
    icon="gem",
    description="An object, artifact, or document.",
    fields=[
        FieldDef(
            key="item_kind",
            label="Kind",
            kind=FieldKind.SELECT,
            options=["Weapon", "Armour", "Artifact", "Document", "Tool", "Other"],
        ),
        FieldDef(
            key="rarity",
            label="Rarity",
            kind=FieldKind.SELECT,
            options=["Common", "Uncommon", "Rare", "Legendary", "Unique"],
        ),
        FieldDef(key="owner", label="Owner", kind=FieldKind.CARD_REF, ref_types=["character"]),
        FieldDef(key="origin", label="Origin", kind=FieldKind.TEXT),
        FieldDef(key="powers", label="Powers / properties", kind=FieldKind.LONGTEXT),
    ],
)

FACTION = CardType(
    id="faction",
    tone=6,
    name="Faction",
    icon="shield",
    description="An organised group with shared interests.",
    fields=[
        FieldDef(
            key="faction_kind",
            label="Kind",
            kind=FieldKind.SELECT,
            options=["Kingdom", "Guild", "Order", "Cult", "Company", "Tribe", "Other"],
        ),
        FieldDef(key="leader", label="Leader", kind=FieldKind.CARD_REF, ref_types=["character"]),
        FieldDef(
            key="headquarters",
            label="Headquarters",
            kind=FieldKind.CARD_REF,
            ref_types=["place"],
        ),
        FieldDef(key="ideology", label="Ideology", kind=FieldKind.LONGTEXT),
        FieldDef(key="history", label="History", kind=FieldKind.LONGTEXT),
    ],
)

BUILTIN_CARD_TYPES: list[CardType] = [CHARACTER, PLACE, ITEM, FACTION]

# Quick-pick tones a card type can use (the --tone-N variables in theme.css). Each
# style has its own six; these are their names, Classic's first. 0 means "pick one
# from the type's id". A type can also carry a custom colour instead.
TONE_NAMES = {
    "classic": {1: "Amber", 2: "Gold", 3: "Dusk violet", 4: "Light amber", 5: "Olive", 6: "Lavender"},
    "ember-tide": {1: "Amber", 2: "Teal", 3: "Rose", 4: "Periwinkle", 5: "Ember", 6: "Sage"},
    "mirage-dusk": {1: "Spice", 2: "Sky", 3: "Sand", 4: "Rust", 5: "Dusk violet", 6: "Oasis"},
    "weathered-folio": {1: "Oxblood", 2: "Blue-black", 3: "Iron green", 4: "Sepia", 5: "Ochre", 6: "Plum"},
    "clearing": {1: "Spring", 2: "Gold", 3: "Moss", 4: "Water", 5: "Fern", 6: "Bark"},
    "firefly-hollow": {1: "Firefly", 2: "Glow teal", 3: "Violet", 4: "Moonlight", 5: "Ember", 6: "Moss"},
}
TONES = TONE_NAMES["classic"]

# Icons a type can show (names in templates/partials/icons.html).
TYPE_ICONS = ["user", "map-pin", "gem", "shield", "flag", "crown", "book", "star", "shapes",
              "leaf", "paw", "users", "castle", "mountain", "sword", "scroll", "flask", "hourglass", "sun", "ship", "coins"]

KIND_LABELS = {
    FieldKind.TEXT: "Short text",
    FieldKind.LONGTEXT: "Long text",
    FieldKind.NUMBER: "Number",
    FieldKind.DATE: "Date",
    FieldKind.BOOLEAN: "Yes / no",
    FieldKind.SELECT: "Dropdown",
    FieldKind.MULTISELECT: "Multiple choice",
    FieldKind.CARD_REF: "Link to card",
    FieldKind.CARD_REFS: "Links to cards",
    FieldKind.WORLD_DATE: "World date",
}

def default_card_types() -> list[CardType]:
    return [t.model_copy(deep=True) for t in BUILTIN_CARD_TYPES]
